from __future__ import annotations
from dataclasses import dataclass
from typing import Optional

# MNQ tick size = 0.25 points; each tick = $0.50
MNQ_TICK_SIZE      = 0.25
MNQ_TICK_VALUE     = 0.50
MNQ_POINT_VALUE    = MNQ_TICK_VALUE / MNQ_TICK_SIZE  # $2.00 per point

MAX_CONTRACTS      = 5
MIN_RR             = 2.0


@dataclass
class RiskResult:
    entry_price:      float
    stop_price:       float
    target_price:     float
    stop_points:      float
    target_points:    float
    risk_reward:      float
    meets_min_rr:     bool
    contracts_a:      int       # Grade A sizing (100%)
    contracts_b:      int       # Grade B sizing (50%)
    dollar_risk_a:    float     # $ risk at Grade A size
    dollar_risk_b:    float     # $ risk at Grade B size
    dollar_target_a:  float     # $ target at Grade A size
    direction:        str       # "bull" | "bear"
    valid:            bool      # meets_min_rr AND stop_points > 0


class RiskCalculator:
    """
    Calculates stop, target, R:R, and position size for a given setup.

    Stop origin: OTE 1.0 level (swing extreme beyond entry direction)
    Primary target: STDEV -2.0 level
    """

    @staticmethod
    def calculate(
        entry_price:  float,
        stop_price:   float,
        target_price: float,
        direction:    str,
        grade:        str,
        max_contracts: int = MAX_CONTRACTS,
    ) -> RiskResult:
        """
        direction: "bull" | "bear"
        grade:     "A" | "B" | "C"
        """
        stop_points   = abs(entry_price - stop_price)
        target_points = abs(target_price - entry_price)

        rr = (target_points / stop_points) if stop_points > 0 else 0.0
        meets_rr = rr >= MIN_RR

        # Sizing
        if grade == "A":
            raw_a = max_contracts
        elif grade == "B":
            raw_a = max(1, max_contracts // 2)
        else:
            raw_a = 0

        contracts_a = min(raw_a, max_contracts)
        contracts_b = min(max(1, contracts_a // 2), max_contracts)

        dollar_risk_a   = stop_points   * MNQ_POINT_VALUE * contracts_a
        dollar_risk_b   = stop_points   * MNQ_POINT_VALUE * contracts_b
        dollar_target_a = target_points * MNQ_POINT_VALUE * contracts_a

        return RiskResult(
            entry_price     = entry_price,
            stop_price      = stop_price,
            target_price    = target_price,
            stop_points     = round(stop_points, 2),
            target_points   = round(target_points, 2),
            risk_reward     = round(rr, 2),
            meets_min_rr    = meets_rr,
            contracts_a     = contracts_a,
            contracts_b     = contracts_b,
            dollar_risk_a   = round(dollar_risk_a, 2),
            dollar_risk_b   = round(dollar_risk_b, 2),
            dollar_target_a = round(dollar_target_a, 2),
            direction       = direction,
            valid           = meets_rr and stop_points > 0 and grade != "C",
        )

    @staticmethod
    def from_ote_and_stdev(
        price:      float,
        ote_levels: dict,
        stdev_levels: dict,
        direction:  str,
        grade:      str,
        max_contracts: int = MAX_CONTRACTS,
    ) -> Optional[RiskResult]:
        """
        Derives entry, stop, and target directly from OTE and STDEV level dicts.

        entry  = equilibrium (0.50 level) — conservative; caller can override
        stop   = OTE 1.0 level (swing extreme invalidation point)
        target = STDEV -2.0 level (primary zone)
        """
        if not ote_levels or not stdev_levels:
            return None

        entry  = price
        stop   = ote_levels.get("stop_loss")      # 1.0 level
        target = stdev_levels.get("minus_2")

        if stop is None or target is None:
            return None

        # Validate direction consistency
        if direction == "bull" and not (stop < entry < target):
            return None
        if direction == "bear" and not (target < entry < stop):
            return None

        return RiskCalculator.calculate(
            entry_price   = entry,
            stop_price    = stop,
            target_price  = target,
            direction     = direction,
            grade         = grade,
            max_contracts = max_contracts,
        )

    @staticmethod
    def ticks_from_points(points: float) -> float:
        return round(points / MNQ_TICK_SIZE, 1)
