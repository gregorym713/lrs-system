from __future__ import annotations
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal
from zoneinfo import ZoneInfo

EST = ZoneInfo("America/New_York")

Grade = Literal["A", "B", "C", "NO_TRADE"]
Direction = Literal["bull", "bear"]


@dataclass(frozen=True)
class SetupObject:
    """
    Immutable setup record. Created ONLY on candle CLOSE. Never mutated after creation.
    The only exception: invalidation fields — handled by returning a NEW object via
    SetupBuilder.invalidate(), which copies all fields and sets invalidated=True.

    frozen=True enforces immutability at the Python level.
    """
    id:                       str
    created_at:               str          # ISO datetime EST
    candle_close_timestamp:   str          # candle that triggered setup creation
    direction:                Direction

    # Confluence checklist — evaluated at candle close, then locked
    htf_structure_confirmed:  bool         # 4H bias confirmed
    liquidity_swept:          bool
    swept_level:              str          # e.g. "PDL", "AH"
    displacement_confirmed:   bool         # body >= 60%, broke swing
    fvg_aligned_15m:          bool
    fvg_aligned_4h:           bool
    ote_zone_reached:         bool         # price in 0.62–0.79
    stdev_level_reached:      bool         # -2.0 or -2.5 reached
    equilibrium_reached:      bool         # 0.5 of displacement leg touched
    killzone_timing:          bool         # within 7 AM–1 PM EST

    # Levels
    ote_levels:               dict
    stdev_levels:             dict
    target_liquidity:         str          # nearest unswept pool name
    stop_loss:                float
    primary_target:           float

    # Grade — assigned once, never changes
    grade:                    Grade
    score:                    int

    # Invalidation (only these fields can be "set" — via a new frozen copy)
    invalidated:              bool         = False
    invalidated_at:           str | None   = None
    invalidation_reason:      str | None   = None


def _score_setup(flags: dict) -> tuple[Grade, int]:
    score = 0
    if flags.get("htf_structure_confirmed"): score += 20
    if flags.get("liquidity_swept"):         score += 20
    if flags.get("displacement_confirmed"):  score += 15
    if flags.get("fvg_aligned_15m"):        score += 15
    if flags.get("fvg_aligned_4h"):         score += 10
    if flags.get("ote_zone_reached"):       score += 10
    if flags.get("stdev_level_reached"):    score += 5
    if flags.get("killzone_timing"):        score += 5

    if score >= 75:   return "A",        score
    if score >= 50:   return "B",        score
    if score >= 1:    return "C",        score
    return "NO_TRADE", score


class SetupBuilder:
    """
    Constructs and optionally invalidates SetupObject instances.
    All methods are stateless — the builder holds no setup state itself.
    """

    @staticmethod
    def build(
        candle_close_timestamp: datetime,
        direction:              Direction,
        htf_structure_confirmed: bool,
        liquidity_swept:        bool,
        swept_level:            str,
        displacement_confirmed: bool,
        fvg_aligned_15m:        bool,
        fvg_aligned_4h:         bool,
        ote_zone_reached:       bool,
        stdev_level_reached:    bool,
        equilibrium_reached:    bool,
        killzone_timing:        bool,
        ote_levels:             dict,
        stdev_levels:           dict,
        target_liquidity:       str,
        stop_loss:              float,
        primary_target:         float,
    ) -> SetupObject:
        flags = {
            "htf_structure_confirmed": htf_structure_confirmed,
            "liquidity_swept":         liquidity_swept,
            "displacement_confirmed":  displacement_confirmed,
            "fvg_aligned_15m":        fvg_aligned_15m,
            "fvg_aligned_4h":         fvg_aligned_4h,
            "ote_zone_reached":       ote_zone_reached,
            "stdev_level_reached":    stdev_level_reached,
            "killzone_timing":        killzone_timing,
        }
        grade, score = _score_setup(flags)

        now_est = datetime.now(EST).isoformat()
        ts_iso  = (
            candle_close_timestamp.astimezone(EST).isoformat()
            if candle_close_timestamp.tzinfo
            else candle_close_timestamp.isoformat()
        )

        return SetupObject(
            id                      = str(uuid.uuid4())[:12],
            created_at              = now_est,
            candle_close_timestamp  = ts_iso,
            direction               = direction,
            htf_structure_confirmed = htf_structure_confirmed,
            liquidity_swept         = liquidity_swept,
            swept_level             = swept_level,
            displacement_confirmed  = displacement_confirmed,
            fvg_aligned_15m         = fvg_aligned_15m,
            fvg_aligned_4h          = fvg_aligned_4h,
            ote_zone_reached        = ote_zone_reached,
            stdev_level_reached     = stdev_level_reached,
            equilibrium_reached     = equilibrium_reached,
            killzone_timing         = killzone_timing,
            ote_levels              = ote_levels,
            stdev_levels            = stdev_levels,
            target_liquidity        = target_liquidity,
            stop_loss               = stop_loss,
            primary_target          = primary_target,
            grade                   = grade,
            score                   = score,
        )

    @staticmethod
    def invalidate(setup: SetupObject, reason: str) -> SetupObject:
        """
        Returns a new frozen SetupObject with invalidated=True.
        The original object is untouched (frozen=True prevents in-place mutation).
        Only triggered when price CLOSES beyond stop_loss (the 1.0 level).
        """
        # dataclasses.replace() works on frozen dataclasses
        from dataclasses import replace
        return replace(
            setup,
            invalidated       = True,
            invalidated_at    = datetime.now(EST).isoformat(),
            invalidation_reason = reason,
        )

    @staticmethod
    def to_dict(setup: SetupObject) -> dict:
        from dataclasses import asdict
        return asdict(setup)


def calculate_position_size(
    account_balance:      float,
    grade:                Grade,
    stop_distance_ticks:  int,
    tick_value:           float = 0.50,   # MNQ tick value ($0.50/tick)
    max_risk_pct:         float = 0.01,   # 1% max risk per trade
) -> int:
    base_risk = account_balance * max_risk_pct
    multiplier = {"A": 1.0, "B": 0.5, "C": 0.0, "NO_TRADE": 0.0}.get(grade, 0.0)
    risk_dollars = base_risk * multiplier
    stop_value   = stop_distance_ticks * tick_value

    if stop_value == 0:
        return 0

    contracts = int(risk_dollars / stop_value)
    return max(0, min(contracts, 5))  # hard cap at 5 contracts
