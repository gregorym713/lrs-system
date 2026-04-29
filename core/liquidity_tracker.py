from __future__ import annotations
from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo
from typing import Literal

EST = ZoneInfo("America/New_York")

LevelName = Literal["PDH", "PDL", "PWH", "PWL", "AH", "AL", "LH", "LL", "PMH", "PML"]
Status = Literal["active", "swept"]

TICK_SIZE = 0.25   # MNQ minimum tick
RETEST_TICKS = 2   # within 2 ticks = retest


class LiquidityTracker:
    """
    Auto-calculates and maintains all institutional liquidity levels.
    Resets follow session boundaries (6 PM EST = new session).
    Sweep = price WICKS through the level (not required to close through).
    Retest = price returns within 2 ticks of a swept level.
    """

    def __init__(self):
        self._levels: dict[str, float | None] = {k: None for k in
            ["PDH", "PDL", "PWH", "PWL", "AH", "AL", "LH", "LL", "PMH", "PML"]}
        self._status: dict[str, Status] = {k: "active" for k in self._levels}
        self._sweep_log: dict[str, datetime | None] = {k: None for k in self._levels}
        self._retest_flags: dict[str, bool] = {k: False for k in self._levels}

        # Running accumulators (reset each session boundary)
        self._session_high: float | None = None
        self._session_low:  float | None = None

        # Asia / London / PreMarket accumulators
        self._asia_high:  float | None = None
        self._asia_low:   float | None = None
        self._london_high: float | None = None
        self._london_low:  float | None = None
        self._pm_high:    float | None = None
        self._pm_low:     float | None = None

        self._last_session_date: str | None = None
        self._last_week: int | None = None

    # ------------------------------------------------------------------
    # Public: ingest a new candle
    # ------------------------------------------------------------------

    def update(self, candle: dict) -> None:
        """
        Call on every candle (any timeframe).
        candle = {"open", "high", "low", "close", "timestamp": int ms}
        """
        ts_ms = candle["timestamp"]
        dt = datetime.fromtimestamp(ts_ms / 1000, tz=EST)
        high = candle["high"]
        low  = candle["low"]

        self._accumulate_session_ranges(dt, high, low)
        self._detect_sweeps(high, low, dt)
        self._detect_retests(high, low)
        self._check_resets(dt)

    # ------------------------------------------------------------------
    # Internal: range accumulation per sub-session
    # ------------------------------------------------------------------

    def _accumulate_session_ranges(self, dt: datetime, high: float, low: float) -> None:
        t = dt.time()

        # Asia: 6 PM – 1 AM EST
        if t >= time(18, 0) or t < time(1, 0):
            self._asia_high = max(self._asia_high, high) if self._asia_high else high
            self._asia_low  = min(self._asia_low,  low)  if self._asia_low  else low
            self._levels["AH"] = self._asia_high
            self._levels["AL"] = self._asia_low

        # London: 1 AM – 7 AM EST
        if time(1, 0) <= t < time(7, 0):
            self._london_high = max(self._london_high, high) if self._london_high else high
            self._london_low  = min(self._london_low,  low)  if self._london_low  else low
            self._levels["LH"] = self._london_high
            self._levels["LL"] = self._london_low

        # Pre-Market: 4 AM – 9:30 AM EST
        if time(4, 0) <= t < time(9, 30):
            self._pm_high = max(self._pm_high, high) if self._pm_high else high
            self._pm_low  = min(self._pm_low,  low)  if self._pm_low  else low
            self._levels["PMH"] = self._pm_high
            self._levels["PML"] = self._pm_low

        # Full session high/low (for PDH/PDL of next session)
        self._session_high = max(self._session_high, high) if self._session_high else high
        self._session_low  = min(self._session_low,  low)  if self._session_low  else low

    def _detect_sweeps(self, high: float, low: float, dt: datetime) -> None:
        for name, level in self._levels.items():
            if level is None:
                continue
            if self._status[name] == "swept":
                continue  # already swept

            swept = False
            if name in ("PDH", "PWH", "AH", "LH", "PMH"):
                if high > level:
                    swept = True
            elif name in ("PDL", "PWL", "AL", "LL", "PML"):
                if low < level:
                    swept = True

            if swept:
                self._status[name] = "swept"
                self._sweep_log[name] = dt
                self._retest_flags[name] = False  # reset on fresh sweep

    def _detect_retests(self, high: float, low: float) -> None:
        retest_distance = TICK_SIZE * RETEST_TICKS
        for name, level in self._levels.items():
            if level is None:
                continue
            if self._status[name] != "swept":
                continue
            # Retest = price returns within 2 ticks of the swept level
            if abs(high - level) <= retest_distance or abs(low - level) <= retest_distance:
                self._retest_flags[name] = True

    def _check_resets(self, dt: datetime) -> None:
        t = dt.time()
        today_str = dt.date().isoformat()
        week_num  = dt.isocalendar().week

        # Session reset at 6:00 PM EST — roll PDH/PDL, clear sub-session ranges
        if t >= time(18, 0) and self._last_session_date != today_str:
            if self._session_high is not None:
                self._levels["PDH"] = self._session_high
                self._levels["PDL"] = self._session_low
                self._status["PDH"] = "active"
                self._status["PDL"] = "active"
                self._sweep_log["PDH"] = None
                self._sweep_log["PDL"] = None

            # Clear sub-session accumulators for new session
            self._asia_high = self._asia_low = None
            self._london_high = self._london_low = None
            self._pm_high = self._pm_low = None
            self._session_high = self._session_low = None

            self._last_session_date = today_str

        # Weekly reset Sunday 6 PM EST
        if dt.weekday() == 6 and t >= time(18, 0) and self._last_week != week_num:
            # PWH/PWL will be set at next session using cumulative week data
            # TODO: confirm with user — store full-week high/low separately for PWH/PWL
            self._status["PWH"] = "active"
            self._status["PWL"] = "active"
            self._sweep_log["PWH"] = None
            self._sweep_log["PWL"] = None
            self._last_week = week_num

    # ------------------------------------------------------------------
    # Public: read state
    # ------------------------------------------------------------------

    def set_level(self, name: LevelName, value: float) -> None:
        """Manually seed a level (e.g., from historical data on startup)."""
        self._levels[name] = value
        self._status[name] = "active"

    def get_levels(self) -> dict:
        return {
            "levels": dict(self._levels),
            "status": dict(self._status),
            "sweep_log": {k: (v.isoformat() if v else None) for k, v in self._sweep_log.items()},
            "retest_flags": dict(self._retest_flags),
        }

    def is_swept(self, name: LevelName) -> bool:
        return self._status.get(name) == "swept"

    def nearest_unswept(self, price: float) -> tuple[str | None, float | None]:
        """Returns the closest active (unswept) level to current price."""
        best_name, best_dist = None, float("inf")
        for name, level in self._levels.items():
            if level is None or self._status[name] == "swept":
                continue
            dist = abs(price - level)
            if dist < best_dist:
                best_dist = dist
                best_name = name
        return best_name, self._levels.get(best_name)
