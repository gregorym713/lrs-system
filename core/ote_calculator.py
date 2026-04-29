from typing import Literal
from zoneinfo import ZoneInfo

EST = ZoneInfo("America/New_York")

Direction = Literal["bull", "bear"]

# Displacement: candle body must be >= this fraction of total candle range
MIN_BODY_RATIO = 0.60


class OTECalculator:
    """
    Optimal Trade Entry — Fibonacci retracement zone (0.62 – 0.79).
    A displacement leg must be confirmed before OTE levels are valid.

    Bullish: draw from Swing Low → Swing High, enter retracement at 0.62–0.79
    Bearish: draw from Swing High → Swing Low, enter retracement at 0.62–0.79
    Stop: just beyond the 1.0 level (origin of the displacement)
    Target: 0.0 level (end of the displacement) or Fib extensions
    """

    @staticmethod
    def calculate(swing_low: float, swing_high: float, direction: Direction) -> dict:
        """
        Returns all OTE levels for the given displacement leg.
        Does NOT check displacement validity here — caller must confirm via is_displacement().
        """
        r = swing_high - swing_low  # range size

        if direction == "bull":
            return {
                "direction":    "bull",
                "swing_low":    swing_low,
                "swing_high":   swing_high,
                "range":        r,
                "equilibrium":  round(swing_high - r * 0.50,  2),
                "ote_top":      round(swing_high - r * 0.62,  2),  # 0.62 retracement
                "ote_mid":      round(swing_high - r * 0.705, 2),  # highest sensitivity
                "ote_bottom":   round(swing_high - r * 0.79,  2),  # deep boundary
                "stop_level":   round(swing_low,               2),  # 1.0 = origin
                "target":       round(swing_high,              2),  # 0.0
                "ext_neg_0_62": round(swing_high + r * 0.62,  2),  # first extension
                "ext_neg_1_0":  round(swing_high + r * 1.0,   2),  # full extension
            }

        if direction == "bear":
            return {
                "direction":    "bear",
                "swing_low":    swing_low,
                "swing_high":   swing_high,
                "range":        r,
                "equilibrium":  round(swing_low + r * 0.50,   2),
                "ote_top":      round(swing_low + r * 0.62,   2),
                "ote_mid":      round(swing_low + r * 0.705,  2),
                "ote_bottom":   round(swing_low + r * 0.79,   2),
                "stop_level":   round(swing_high,              2),
                "target":       round(swing_low,               2),
                "ext_neg_0_62": round(swing_low - r * 0.62,   2),
                "ext_neg_1_0":  round(swing_low - r * 1.0,    2),
            }

        raise ValueError(f"direction must be 'bull' or 'bear', got: {direction!r}")

    @staticmethod
    def is_displacement(candle: dict, recent_swings: list[float], direction: Direction) -> bool:
        """
        Returns True when a candle qualifies as a displacement candle:
          1. Body >= 60% of total candle range
          2. Candle close breaks the most recent opposing swing

        candle = {open, high, low, close}
        recent_swings = list of recent swing highs (bull) or swing lows (bear)
                        sorted from most recent to oldest
        """
        if direction not in ("bull", "bear"):
            raise ValueError(f"direction must be 'bull' or 'bear', got: {direction!r}")

        body  = abs(candle["close"] - candle["open"])
        range_ = candle["high"] - candle["low"]

        if range_ == 0:
            return False

        body_ratio = body / range_
        if body_ratio < MIN_BODY_RATIO:
            return False

        if not recent_swings:
            return False

        last_swing = recent_swings[0]

        if direction == "bull":
            return candle["close"] > last_swing  # closes above recent swing high

        return candle["close"] < last_swing  # closes below recent swing low

    @staticmethod
    def price_in_ote_zone(price: float, ote_levels: dict) -> bool:
        """Returns True if price is inside the 0.62–0.79 OTE zone."""
        direction = ote_levels["direction"]
        if direction == "bull":
            return ote_levels["ote_bottom"] <= price <= ote_levels["ote_top"]
        if direction == "bear":
            return ote_levels["ote_top"] <= price <= ote_levels["ote_bottom"]
        return False
