from __future__ import annotations
from dataclasses import dataclass
from typing import Optional


@dataclass
class SwingPoint:
    type: str           # "high" | "low"
    price: float
    timestamp: int      # Unix ms from candle
    candle_index: int
    confirmed: bool     # True once the next candle has closed


@dataclass
class DisplacementLeg:
    direction: str      # "bull" | "bear"
    swing_low: float
    swing_high: float
    start_price: float  # open of displacement candle
    end_price: float    # close of displacement candle
    body_pct: float     # candle body / total range (must be >= 0.60)
    broke_swing: bool   # True if close broke a prior confirmed swing point
    formed_at: int      # timestamp ms
    session_phase: str  # filled by caller / AMD tracker
    valid: bool         # body_pct >= 0.60 AND broke_swing


MIN_BODY_PCT = 0.60


class SwingDetector:
    """
    Detects swing highs and lows using the confirmed 3-candle rule:

      Swing High: candle[i].high > candle[i-1].high AND candle[i].high > candle[i+1].high
      Swing Low:  candle[i].low  < candle[i-1].low  AND candle[i].low  < candle[i+1].low

    A swing is only confirmed when candle[i+1] has closed.
    Never signals a swing on an open candle.

    Displacement detection runs on the most recently closed candle only:
      - Body >= 60% of total range
      - Close breaks a prior confirmed swing point
    """

    def __init__(self, lookback: int = 20):
        self.lookback = lookback
        self.swing_highs: list[SwingPoint] = []
        self.swing_lows:  list[SwingPoint] = []
        self.last_displacement: Optional[DisplacementLeg] = None

    def update(self, candles: list[dict]) -> dict:
        """
        Called on every candle CLOSE with the most recent N candles (oldest first).
        Returns detected swing points and the latest valid displacement leg.
        """
        if len(candles) < 3:
            return {
                "swing_highs":  self.swing_highs,
                "swing_lows":   self.swing_lows,
                "displacement": None,
            }

        window = candles[-self.lookback:] if len(candles) > self.lookback else candles
        self._detect_swings(window)

        displacement = self._detect_displacement(candles)
        if displacement and displacement.valid:
            self.last_displacement = displacement

        return {
            "swing_highs":  self.swing_highs,
            "swing_lows":   self.swing_lows,
            "displacement": self.last_displacement,
        }

    # ------------------------------------------------------------------
    # Swing detection
    # ------------------------------------------------------------------

    def _detect_swings(self, candles: list[dict]) -> None:
        new_highs: list[SwingPoint] = []
        new_lows:  list[SwingPoint] = []

        # i runs from 1 to len-2 so every candle has both neighbours
        for i in range(1, len(candles) - 1):
            c_prev = candles[i - 1]
            c_curr = candles[i]
            c_next = candles[i + 1]

            if c_curr["high"] > c_prev["high"] and c_curr["high"] > c_next["high"]:
                new_highs.append(SwingPoint(
                    type="high",
                    price=c_curr["high"],
                    timestamp=c_curr["timestamp"],
                    candle_index=i,
                    confirmed=True,
                ))

            if c_curr["low"] < c_prev["low"] and c_curr["low"] < c_next["low"]:
                new_lows.append(SwingPoint(
                    type="low",
                    price=c_curr["low"],
                    timestamp=c_curr["timestamp"],
                    candle_index=i,
                    confirmed=True,
                ))

        self.swing_highs = new_highs
        self.swing_lows  = new_lows

    # ------------------------------------------------------------------
    # Displacement detection
    # ------------------------------------------------------------------

    def _detect_displacement(self, candles: list[dict]) -> Optional[DisplacementLeg]:
        """Examines the most recent closed candle for displacement characteristics."""
        if len(candles) < 2:
            return None

        c = candles[-1]

        total_range = c["high"] - c["low"]
        if total_range == 0:
            return None

        body     = abs(c["close"] - c["open"])
        body_pct = body / total_range
        direction = "bull" if c["close"] > c["open"] else "bear"

        broke_swing = self._broke_prior_swing(c["close"], direction)

        return DisplacementLeg(
            direction   = direction,
            swing_low   = c["low"],
            swing_high  = c["high"],
            start_price = c["open"],
            end_price   = c["close"],
            body_pct    = round(body_pct, 3),
            broke_swing = broke_swing,
            formed_at   = c.get("timestamp", 0),
            session_phase = "",  # caller fills via AMD tracker
            valid       = (body_pct >= MIN_BODY_PCT and broke_swing),
        )

    def _broke_prior_swing(self, close: float, direction: str) -> bool:
        """Returns True if `close` exceeds the most recent confirmed swing in the given direction."""
        if direction == "bull":
            # Must close above a prior swing high (excluding the most recent one
            # which may have been set by this very candle)
            prior_highs = self.swing_highs[:-1] if len(self.swing_highs) > 1 else []
            if not prior_highs:
                return False
            return close > max(s.price for s in prior_highs)

        if direction == "bear":
            prior_lows = self.swing_lows[:-1] if len(self.swing_lows) > 1 else []
            if not prior_lows:
                return False
            return close < min(s.price for s in prior_lows)

        return False

    # ------------------------------------------------------------------
    # Convenience accessors
    # ------------------------------------------------------------------

    def get_most_recent_swing_high(self) -> Optional[float]:
        return max((s.price for s in self.swing_highs), default=None)

    def get_most_recent_swing_low(self) -> Optional[float]:
        return min((s.price for s in self.swing_lows), default=None)

    def to_dict(self) -> dict:
        return {
            "swing_highs": [
                {"price": s.price, "timestamp": s.timestamp, "confirmed": s.confirmed}
                for s in self.swing_highs
            ],
            "swing_lows": [
                {"price": s.price, "timestamp": s.timestamp, "confirmed": s.confirmed}
                for s in self.swing_lows
            ],
            "last_displacement": _displacement_to_dict(self.last_displacement),
        }


def _displacement_to_dict(d: Optional[DisplacementLeg]) -> dict:
    if d is None:
        return {"detected": False}
    return {
        "detected":      True,
        "direction":     d.direction,
        "swing_low":     d.swing_low,
        "swing_high":    d.swing_high,
        "start_price":   d.start_price,
        "end_price":     d.end_price,
        "body_pct":      d.body_pct,
        "broke_swing":   d.broke_swing,
        "formed_at":     d.formed_at,
        "session_phase": d.session_phase,
        "valid":         d.valid,
    }
