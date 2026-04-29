from __future__ import annotations
from datetime import datetime, time
from zoneinfo import ZoneInfo

EST = ZoneInfo("America/New_York")

# ── Phase boundaries (EST) ────────────────────────────────────────────
# ACCUMULATION spans midnight: 6 PM → 1 AM  (detected separately)
_PHASE_MAP = [
    ("MANIPULATION",      time(1,  0),  time(7,  0)),
    ("DISTRIBUTION",      time(7,  0),  time(13, 0)),
    ("POST_DISTRIBUTION", time(13, 0),  time(17, 0)),
    ("PRE_SESSION",       time(17, 0),  time(18, 0)),
]

# ── Killzone windows inside DISTRIBUTION ─────────────────────────────
KILLZONE_WINDOWS = {
    "0800": (time(8,  0),  time(8,  29, 59)),
    "0830": (time(8,  30), time(8,  59, 59)),
    "0900": (time(9,  0),  time(9,  29, 59)),
    "0930": (time(9,  30), time(12, 59, 59)),
}

_EMPTY_8_CANDLE = lambda: {
    "reference_high":         None,
    "reference_low":          None,
    "manipulation_side":      None,  # "high" | "low"
    "manipulation_candle":    None,
    "distribution_expected":  None,  # "high" | "low"
    "distribution_confirmed": False,
    "distribution_direction": None,
    "next_window":            "0800",
}


class AMDTracker:
    """
    Real-time AMD phase detection and killzone window tracking.
    Maintains the 8:00 candle reference logic for manipulation/distribution timing.

    Resets daily at 6:00 PM EST (ACCUMULATION start = session open).
    """

    def __init__(self):
        self.current_phase    = "ACCUMULATION"
        self.current_killzone: str | None = None
        self._8_candle = _EMPTY_8_CANDLE()
        self._last_session_date: str | None = None

    def update(self, dt: datetime | None = None) -> dict:
        """Call on every candle close. Returns current phase/window dict."""
        now = (dt or datetime.now(EST)).astimezone(EST)
        t   = now.time()

        # Session reset at 6:00 PM
        date_str = now.date().isoformat()
        if t >= time(18, 0) and self._last_session_date != date_str:
            self._reset_daily()
            self._last_session_date = date_str

        self.current_phase    = self._get_phase(t)
        self.current_killzone = self._get_killzone(t) if self.current_phase == "DISTRIBUTION" else None

        return {
            "phase":           self.current_phase,
            "killzone_window": self.current_killzone,
            "is_killzone":     self.current_killzone is not None,
            "8_candle_logic":  dict(self._8_candle),
        }

    def update_8_candle(self, candle: dict, window: str) -> None:
        """
        Call when a killzone candle closes.

        8:00  → sets reference range
        8:30  → checks if reference was swept → sets manipulation/distribution sides
        9:00  → cascades if 8:30 didn't distribute
        9:30  → final cascade
        """
        if window == "0800":
            self._8_candle["reference_high"] = candle["high"]
            self._8_candle["reference_low"]  = candle["low"]
            self._8_candle["next_window"]    = "0830"

        elif window == "0830":
            ref_h = self._8_candle["reference_high"]
            ref_l = self._8_candle["reference_low"]
            if ref_h is None or ref_l is None:
                return

            swept_high = candle["high"] > ref_h
            swept_low  = candle["low"]  < ref_l

            if swept_high and not swept_low:
                self._8_candle["manipulation_side"]     = "high"
                self._8_candle["manipulation_candle"]   = "0830"
                self._8_candle["distribution_expected"] = "low"
                self._8_candle["next_window"]           = "0900_if_needed"

            elif swept_low and not swept_high:
                self._8_candle["manipulation_side"]     = "low"
                self._8_candle["manipulation_candle"]   = "0830"
                self._8_candle["distribution_expected"] = "high"
                self._8_candle["next_window"]           = "0900_if_needed"

            elif swept_high and swept_low:
                # Double sweep — indecisive; wait for 9:00
                self._8_candle["next_window"] = "0900_if_needed"

        elif window == "0900":
            if not self._8_candle["distribution_confirmed"]:
                self._8_candle["next_window"] = "0930_if_needed"

        elif window == "0930":
            if not self._8_candle["distribution_confirmed"]:
                self._8_candle["next_window"] = "watch_carefully"

    def confirm_distribution(self, direction: str) -> None:
        """Call when price expands past the reference range in the expected direction."""
        self._8_candle["distribution_confirmed"]  = True
        self._8_candle["distribution_direction"]  = direction

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _get_phase(self, t: time) -> str:
        # ACCUMULATION spans midnight (6 PM – 1 AM)
        if t >= time(18, 0) or t < time(1, 0):
            return "ACCUMULATION"
        for phase, start, end in _PHASE_MAP:
            if start <= t < end:
                return phase
        return "UNKNOWN"

    def _get_killzone(self, t: time) -> str | None:
        for window, (start, end) in KILLZONE_WINDOWS.items():
            if start <= t <= end:
                return window
        return None

    def _reset_daily(self) -> None:
        self._8_candle = _EMPTY_8_CANDLE()
