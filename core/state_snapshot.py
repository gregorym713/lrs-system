from __future__ import annotations
from datetime import datetime
from zoneinfo import ZoneInfo
from typing import Optional

from core.session_manager      import SessionManager
from core.liquidity_tracker    import LiquidityTracker
from core.fvg_scanner          import FVGScanner
from core.ote_calculator       import OTECalculator
from core.stdev_projector      import STDEVProjector
from core.swing_detector       import SwingDetector
from core.amd_tracker          import AMDTracker
from core.confluence_aggregator import ConfluenceAggregator, ConfluenceResult
from core.risk_calculator      import RiskCalculator, RiskResult
from core.agent_context        import build_agent_context

EST = ZoneInfo("America/New_York")

# Timeframe string labels matching FVGScanner keys
TF_15M = "15m"
TF_4H  = "4H"
TF_1W  = "1W"


class StateSnapshot:
    """
    Master state assembler.  Every analysis cycle calls build() and reads the
    returned snapshot dict.  Owns all sub-components and wires them together.

    Usage:
        ss = StateSnapshot()
        snapshot = ss.build(candle_15m, candle_4h=None, price=21000.0)
    """

    def __init__(self):
        self.session   = SessionManager()
        self.liquidity = LiquidityTracker()
        self.fvg       = FVGScanner()
        self.swing     = SwingDetector(lookback=20)
        self.amd       = AMDTracker()
        self.confluence = ConfluenceAggregator()

        # Rolling candle buffers keyed by timeframe label
        self._candles: dict[str, list[dict]] = {
            "15m": [],
            "4h":  [],
            "1w":  [],
        }

    # ------------------------------------------------------------------
    # Primary API
    # ------------------------------------------------------------------

    def build(
        self,
        candle: dict,
        timeframe: str = "15m",
        price: Optional[float] = None,
        dt: Optional[datetime] = None,
    ) -> dict:
        """
        Called on every candle CLOSE.  Updates all sub-systems and returns a
        fully assembled snapshot dict.

        candle   dict with keys: open, high, low, close, volume, timestamp
        timeframe  "15m" | "4h" | "1w"
        price    current mid-price (defaults to candle close)
        dt       override datetime for AMD phase (defaults to now EST)
        """
        price = price if price is not None else candle["close"]
        now   = (dt or datetime.now(EST)).astimezone(EST)

        # 1. Accumulate candles per timeframe
        tf_key = timeframe.lower()
        if tf_key in self._candles:
            self._candles[tf_key].append(candle)

        # 2. AMD phase
        amd_state = self.amd.update(dt=now)

        # 3. Liquidity sweep detection (15m candles drive intraday sweeps)
        if tf_key == "15m":
            self.liquidity.update(candle)
        liq_state = self.liquidity.get_levels()

        # 4. FVG scanning — map string label to FVGScanner key
        tf_str = self._tf_str(tf_key)
        if tf_str:
            self.fvg.on_candle_close(candle, tf_str)
        fvgs_15m = self.fvg.get_active(TF_15M)
        fvgs_4h  = self.fvg.get_active(TF_4H)

        # 5. Swing detection (15m drives structural analysis)
        swing_state = {"swing_highs": [], "swing_lows": [], "displacement": None}
        if tf_key == "15m" and len(self._candles["15m"]) >= 3:
            swing_state = self.swing.update(self._candles["15m"])

        # 6. Determine directional bias from displacement
        direction = self._resolve_direction(swing_state)

        # 7. OTE levels (requires at least one displacement to define swing range)
        ote_levels  = self._compute_ote(swing_state, direction)

        # 8. STDEV projections (requires a manipulation leg)
        stdev_levels = self._compute_stdev(swing_state, direction)

        # 9. Build preliminary state for confluence aggregator
        preliminary = {
            "phase":          amd_state["phase"],
            "killzone_window": amd_state["killzone_window"],
            "is_killzone":    amd_state["is_killzone"],
            "swing_highs":    swing_state["swing_highs"],
            "swing_lows":     swing_state["swing_lows"],
            "displacement":   swing_state["displacement"],
            "liquidity":      liq_state,
            "fvgs_15m":       fvgs_15m,
            "fvgs_4h":        fvgs_4h,
            "ote_levels":     ote_levels,
            "stdev_levels":   stdev_levels,
            "price":          price,
            "direction_bias": direction,
        }

        # 10. Confluence score
        confluence: ConfluenceResult = self.confluence.aggregate(preliminary)

        # 11. Risk calculation (only when grade A or B)
        risk: Optional[RiskResult] = None
        if confluence.grade in ("A", "B") and ote_levels and stdev_levels:
            risk = RiskCalculator.from_ote_and_stdev(
                price        = price,
                ote_levels   = ote_levels,
                stdev_levels = stdev_levels,
                direction    = direction,
                grade        = confluence.grade,
            )

        # 12. Agent context (brain + constraints)
        agent_ctx = build_agent_context()

        return {
            # Market context
            "timestamp":       now.isoformat(),
            "price":           price,
            "direction":       direction,

            # AMD
            "phase":           amd_state["phase"],
            "killzone_window": amd_state["killzone_window"],
            "is_killzone":     amd_state["is_killzone"],
            "amd_8_candle":    amd_state["8_candle_logic"],

            # Structure
            "swing_highs":     [_swing_to_dict(s) for s in swing_state["swing_highs"]],
            "swing_lows":      [_swing_to_dict(s) for s in swing_state["swing_lows"]],
            "displacement":    _displacement_to_dict(swing_state["displacement"]),

            # Liquidity
            "liquidity_levels": liq_state.get("levels", {}),
            "sweep_log":        liq_state.get("sweep_log", []),
            "retest_flags":     liq_state.get("retest_flags", {}),

            # FVGs
            "fvgs_15m":        fvgs_15m,
            "fvgs_4h":         fvgs_4h,

            # OTE & STDEV
            "ote_levels":      ote_levels,
            "stdev_levels":    stdev_levels,

            # Confluence
            "confluence": {
                "score":               confluence.score,
                "grade":               confluence.grade,
                "fingerprint":         confluence.fingerprint,
                "htf_structure":       confluence.htf_structure_aligned,
                "liquidity_swept":     confluence.liquidity_swept,
                "displacement":        confluence.displacement_valid,
                "fvg_15m":             confluence.fvg_15m_present,
                "fvg_4h":             confluence.fvg_4h_present,
                "ote":                 confluence.ote_zone_hit,
                "stdev":               confluence.stdev_confluence,
                "killzone":            confluence.killzone_active,
                "brain_win_rate":      confluence.brain_win_rate,
                "brain_trade_count":   confluence.brain_trade_count,
                "is_quarantined":      confluence.is_quarantined,
                "brain_status":        confluence.brain_status,
            },

            # Risk
            "risk": _risk_to_dict(risk),

            # Trading gate
            "tradeable": self._is_tradeable(confluence, risk, amd_state),

            # Agent context
            "agent_context": agent_ctx,
        }

    # ------------------------------------------------------------------
    # Update AMD 8-candle logic (called by caller when killzone candle closes)
    # ------------------------------------------------------------------

    def on_killzone_candle(self, candle: dict, window: str) -> None:
        self.amd.update_8_candle(candle, window)

    def confirm_distribution(self, direction: str) -> None:
        self.amd.confirm_distribution(direction)

    # ------------------------------------------------------------------
    # Internal helpers
    # ------------------------------------------------------------------

    def _tf_str(self, tf_key: str) -> Optional[str]:
        """Map normalised tf_key to the string label FVGScanner uses."""
        return {"15m": TF_15M, "4h": TF_4H, "1w": TF_1W}.get(tf_key)

    def _resolve_direction(self, swing_state: dict) -> str:
        disp = swing_state.get("displacement")
        if disp is None:
            return "none"
        direction = getattr(disp, "direction", None) or \
                    (disp.get("direction") if isinstance(disp, dict) else None)
        valid = getattr(disp, "valid", None)
        if valid is None and isinstance(disp, dict):
            valid = disp.get("valid", False)
        return direction if valid else "none"

    def _compute_ote(self, swing_state: dict, direction: str) -> Optional[dict]:
        if direction == "none":
            return None
        highs = swing_state.get("swing_highs", [])
        lows  = swing_state.get("swing_lows",  [])
        if not highs or not lows:
            return None
        swing_high = max(s.price if hasattr(s, "price") else s["price"] for s in highs)
        swing_low  = min(s.price if hasattr(s, "price") else s["price"] for s in lows)
        try:
            return OTECalculator.calculate(swing_low, swing_high, direction)
        except Exception:
            return None

    def _compute_stdev(self, swing_state: dict, direction: str) -> Optional[dict]:
        if direction == "none":
            return None
        disp = swing_state.get("displacement")
        if disp is None:
            return None
        if isinstance(disp, dict):
            sweep = disp.get("swing_low") if direction == "bear" else disp.get("swing_high")
            end   = disp.get("end_price")
        else:
            sweep = disp.swing_low if direction == "bear" else disp.swing_high
            end   = disp.end_price
        if sweep is None or end is None:
            return None
        try:
            return STDEVProjector.project(sweep, end, direction)
        except Exception:
            return None

    def _is_tradeable(self, confluence: ConfluenceResult, risk: Optional[RiskResult],
                      amd_state: dict) -> bool:
        if confluence.grade == "C":
            return False
        if confluence.is_quarantined:
            return False
        if amd_state["phase"] == "PRE_SESSION":
            return False
        if risk is None or not risk.valid:
            return False
        return True


# ------------------------------------------------------------------
# Serialisation helpers
# ------------------------------------------------------------------

def _swing_to_dict(s) -> dict:
    if isinstance(s, dict):
        return s
    return {
        "type":         s.type,
        "price":        s.price,
        "timestamp":    s.timestamp,
        "candle_index": s.candle_index,
        "confirmed":    s.confirmed,
    }


def _displacement_to_dict(d) -> dict:
    if d is None:
        return {"detected": False}
    if isinstance(d, dict):
        return {"detected": True, **d}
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


def _risk_to_dict(r: Optional[RiskResult]) -> dict:
    if r is None:
        return {"available": False}
    return {
        "available":      True,
        "entry_price":    r.entry_price,
        "stop_price":     r.stop_price,
        "target_price":   r.target_price,
        "stop_points":    r.stop_points,
        "target_points":  r.target_points,
        "risk_reward":    r.risk_reward,
        "meets_min_rr":   r.meets_min_rr,
        "contracts_a":    r.contracts_a,
        "contracts_b":    r.contracts_b,
        "dollar_risk_a":  r.dollar_risk_a,
        "dollar_risk_b":  r.dollar_risk_b,
        "dollar_target_a": r.dollar_target_a,
        "direction":      r.direction,
        "valid":          r.valid,
    }
