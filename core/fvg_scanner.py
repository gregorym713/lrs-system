from __future__ import annotations
import uuid
from datetime import datetime
from typing import Literal
from zoneinfo import ZoneInfo

EST = ZoneInfo("America/New_York")

Timeframe = Literal["15m", "4H", "1W"]
Direction = Literal["bull", "bear"]
FVGStatus = Literal["active", "mitigated", "invalidated"]


class FVGScanner:
    """
    Detects Fair Value Gaps on 15m, 4H, and 1W candles.

    Three-candle pattern:
      Bullish FVG: candle[i-2].low > candle[i].high  → gap zone = (candle[i].high, candle[i-2].low)
      Bearish FVG: candle[i-2].high < candle[i].low  → gap zone = (candle[i-2].high, candle[i].low)

    Invalidation: candle CLOSES beyond the gap (not just a wick).
    Mitigation: price touches the midpoint (FVG still "active" until invalidated).
    """

    def __init__(self):
        # { timeframe: [fvg_dict, ...] }
        self._fvgs: dict[Timeframe, list[dict]] = {"15m": [], "4H": [], "1W": []}
        # Rolling candle buffer per timeframe (keep last 3 minimum)
        self._buffers: dict[Timeframe, list[dict]] = {"15m": [], "4H": [], "1W": []}

    # ------------------------------------------------------------------
    # Public: ingest a confirmed (closed) candle
    # ------------------------------------------------------------------

    def on_candle_close(self, candle: dict, timeframe: Timeframe) -> list[dict]:
        """
        Call on every candle CLOSE (not tick).
        Returns list of newly created FVG objects (may be empty).
        candle = {open, high, low, close, timestamp (ms)}
        """
        buf = self._buffers[timeframe]
        buf.append(candle)
        if len(buf) > 200:
            buf.pop(0)

        # Update existing FVG statuses BEFORE detecting new ones so that
        # the forming candle cannot immediately invalidate the FVG it just created.
        self._update_statuses(candle, timeframe)

        new_fvgs = []
        if len(buf) >= 3:
            c1, c2, c3 = buf[-3], buf[-2], buf[-1]  # oldest → newest
            fvg = self._detect(c1, c2, c3, timeframe)
            if fvg:
                self._fvgs[timeframe].append(fvg)
                new_fvgs.append(fvg)

        return new_fvgs

    # ------------------------------------------------------------------
    # Internal: detect pattern in three consecutive candles
    # ------------------------------------------------------------------

    def _detect(self, c1: dict, c2: dict, c3: dict, tf: Timeframe) -> dict | None:
        """
        c1 = candle[i-2], c2 = candle[i-1] (impulse), c3 = candle[i]
        Bullish: c1.low > c3.high  →  gap between c3.high and c1.low
        Bearish: c1.high < c3.low  →  gap between c1.high and c3.low
        """
        if c1["low"] > c3["high"]:
            bottom   = c3["high"]
            top      = c1["low"]
            midpoint = (top + bottom) / 2
            return self._make_fvg(tf, "bull", top, bottom, midpoint, c2)

        if c1["high"] < c3["low"]:
            top      = c3["low"]
            bottom   = c1["high"]
            midpoint = (top + bottom) / 2
            return self._make_fvg(tf, "bear", top, bottom, midpoint, c2)

        return None

    @staticmethod
    def _make_fvg(tf: Timeframe, direction: Direction,
                  top: float, bottom: float, midpoint: float,
                  impulse_candle: dict) -> dict:
        return {
            "id":                str(uuid.uuid4())[:8],
            "timeframe":         tf,
            "direction":         direction,
            "top":               top,
            "bottom":            bottom,
            "midpoint":          midpoint,
            "formed_at":         datetime.fromtimestamp(
                                     impulse_candle["timestamp"] / 1000, tz=EST
                                 ).isoformat(),
            "status":            "active",
            "candle_that_formed": impulse_candle,
        }

    # ------------------------------------------------------------------
    # Internal: update existing FVG statuses on new candle close
    # ------------------------------------------------------------------

    def _update_statuses(self, candle: dict, tf: Timeframe) -> None:
        close = candle["close"]
        high  = candle["high"]
        low   = candle["low"]

        for fvg in self._fvgs[tf]:
            if fvg["status"] == "invalidated":
                continue

            # Invalidation: candle CLOSES beyond the gap
            if fvg["direction"] == "bull" and close < fvg["bottom"]:
                fvg["status"] = "invalidated"
                continue
            if fvg["direction"] == "bear" and close > fvg["top"]:
                fvg["status"] = "invalidated"
                continue

            # Mitigation: price touches midpoint (wick counts)
            if fvg["status"] == "active":
                if fvg["direction"] == "bull" and low <= fvg["midpoint"]:
                    fvg["status"] = "mitigated"
                elif fvg["direction"] == "bear" and high >= fvg["midpoint"]:
                    fvg["status"] = "mitigated"

    # ------------------------------------------------------------------
    # Public: read state
    # ------------------------------------------------------------------

    def get_active(self, timeframe: Timeframe | None = None) -> list[dict]:
        """Return all non-invalidated FVGs, optionally filtered by timeframe."""
        result = []
        tfs = [timeframe] if timeframe else ["15m", "4H", "1W"]
        for tf in tfs:
            result.extend([f for f in self._fvgs[tf] if f["status"] != "invalidated"])
        return result

    def get_all(self, timeframe: Timeframe | None = None) -> list[dict]:
        tfs = [timeframe] if timeframe else ["15m", "4H", "1W"]
        result = []
        for tf in tfs:
            result.extend(self._fvgs[tf])
        return result

    def price_inside_fvg(self, price: float, timeframe: Timeframe | None = None) -> list[dict]:
        """Return active FVGs that contain the given price."""
        return [
            f for f in self.get_active(timeframe)
            if f["bottom"] <= price <= f["top"]
        ]

    def seed_candles(self, candles: list[dict], timeframe: Timeframe) -> None:
        """Backfill historical candles to warm up the scanner."""
        for c in candles:
            self.on_candle_close(c, timeframe)
