from typing import Literal

Direction = Literal["bull", "bear"]


class STDEVProjector:
    """
    Standard Deviation projections anchored to the manipulation leg.
    The manipulation leg = distance from the liquidity sweep to the start of displacement.

    Bullish: sweep was a low, displacement went up
      → project ABOVE displacement_price
    Bearish: sweep was a high, displacement went down
      → project BELOW displacement_price

    Targets:
      -1.0  → first expansion
      -2.0  → primary target (low hanging fruit lower bound)
      -2.5  → primary target (low hanging fruit upper bound)
      -4.0  → max expansion

    Nested confirmation: if a larger leg's -2.5 overlaps a smaller leg's -4.0
    at the same price, that price = high-conviction target.
    """

    @staticmethod
    def project(sweep_price: float, displacement_price: float, direction: Direction) -> dict:
        leg = abs(displacement_price - sweep_price)

        if direction == "bull":
            return {
                "direction":         "bull",
                "sweep_price":       sweep_price,
                "displacement_price": displacement_price,
                "leg_size":          round(leg, 2),
                "minus_1":           round(displacement_price + leg * 1.0, 2),
                "minus_2":           round(displacement_price + leg * 2.0, 2),
                "minus_2_5":         round(displacement_price + leg * 2.5, 2),
                "minus_4":           round(displacement_price + leg * 4.0, 2),
                "primary_zone_low":  round(displacement_price + leg * 2.0, 2),
                "primary_zone_high": round(displacement_price + leg * 2.5, 2),
            }

        if direction == "bear":
            return {
                "direction":         "bear",
                "sweep_price":       sweep_price,
                "displacement_price": displacement_price,
                "leg_size":          round(leg, 2),
                "minus_1":           round(displacement_price - leg * 1.0, 2),
                "minus_2":           round(displacement_price - leg * 2.0, 2),
                "minus_2_5":         round(displacement_price - leg * 2.5, 2),
                "minus_4":           round(displacement_price - leg * 4.0, 2),
                "primary_zone_low":  round(displacement_price - leg * 2.5, 2),
                "primary_zone_high": round(displacement_price - leg * 2.0, 2),
            }

        raise ValueError(f"direction must be 'bull' or 'bear', got: {direction!r}")

    @staticmethod
    def check_nested_confluence(
        large_projection: dict,
        small_projection: dict,
        tolerance: float = 5.0,  # price distance to qualify as overlap (in points)
    ) -> dict:
        """
        Checks if large_projection's -2.5 overlaps small_projection's -4.0.
        Returns a dict describing the overlap and confidence level.
        """
        lp_2_5 = large_projection["minus_2_5"]
        sp_4   = small_projection["minus_4"]

        distance = abs(lp_2_5 - sp_4)
        is_nested = distance <= tolerance

        return {
            "nested": is_nested,
            "large_minus_2_5": lp_2_5,
            "small_minus_4":   sp_4,
            "distance":        round(distance, 2),
            "high_conviction_price": round((lp_2_5 + sp_4) / 2, 2) if is_nested else None,
        }

    @staticmethod
    def all_levels(projection: dict) -> list[float]:
        """Return all projected price levels as a sorted list."""
        keys = ["minus_1", "minus_2", "minus_2_5", "minus_4"]
        levels = [projection[k] for k in keys if k in projection]
        return sorted(levels)
