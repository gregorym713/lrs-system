from __future__ import annotations
import json
import os
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from core.session_manager import SessionManager
from core.liquidity_tracker import LiquidityTracker
from core.fvg_scanner import FVGScanner
from core.setup_builder import SetupObject, SetupBuilder, calculate_position_size

EST = ZoneInfo("America/New_York")

BRAIN_PATH   = Path(__file__).parent.parent / "brain.json"
JOURNAL_PATH = Path(__file__).parent.parent / "journal" / "trades.json"


class StateManager:
    """
    Global state hub. Owns all live data objects and provides a
    single snapshot() method that agents consume.
    """

    def __init__(self):
        self.session   = SessionManager()
        self.liquidity = LiquidityTracker()
        self.fvg       = FVGScanner()
        self.active_setups: list[SetupObject] = []
        self.invalidated_setups: list[SetupObject] = []
        self._brain: dict = self._load_brain()
        self._account_balance: float = float(os.getenv("ACCOUNT_BALANCE", 50000.0))

    # ------------------------------------------------------------------
    # Candle ingestion entry point
    # ------------------------------------------------------------------

    def on_candle(self, candle: dict, timeframe: str) -> dict:
        """
        Central handler for every incoming candle.
        Returns a summary of what changed.
        """
        changes: dict = {"new_fvgs": [], "sweeps": [], "invalidations": []}

        # Update liquidity levels
        prev_statuses = dict(self.liquidity.get_levels()["status"])
        self.liquidity.update(candle)
        curr_statuses = self.liquidity.get_levels()["status"]
        for name, status in curr_statuses.items():
            if status == "swept" and prev_statuses.get(name) == "active":
                changes["sweeps"].append(name)

        # Update FVG scanner for qualifying timeframes
        tf_map = {"15": "15m", "240": "4H", "1W": "1W"}
        if timeframe in tf_map:
            new_fvgs = self.fvg.on_candle_close(candle, tf_map[timeframe])
            changes["new_fvgs"] = new_fvgs

        # Check existing setups for invalidation (price close beyond stop)
        close = candle["close"]
        still_active = []
        for setup in self.active_setups:
            direction = setup.direction
            stop      = setup.stop_loss
            if (direction == "bull" and close < stop) or \
               (direction == "bear" and close > stop):
                invalidated = SetupBuilder.invalidate(
                    setup, f"Close {close} breached stop {stop}"
                )
                self.invalidated_setups.append(invalidated)
                changes["invalidations"].append(setup.id)
            else:
                still_active.append(setup)
        self.active_setups = still_active

        return changes

    def add_setup(self, setup: SetupObject) -> None:
        self.active_setups.append(setup)
        self._brain["total_setups_logged"] += 1

    # ------------------------------------------------------------------
    # Position sizing
    # ------------------------------------------------------------------

    def get_position_size(
        self,
        grade: str,
        stop_distance_ticks: int,
        tick_value: float = 0.50,
    ) -> int:
        return calculate_position_size(
            account_balance     = self._account_balance,
            grade               = grade,
            stop_distance_ticks = stop_distance_ticks,
            tick_value          = tick_value,
            max_risk_pct        = float(os.getenv("MAX_RISK_PCT", 0.01)),
        )

    # ------------------------------------------------------------------
    # Snapshot
    # ------------------------------------------------------------------

    def snapshot(self) -> dict:
        session_snap = self.session.state_snapshot()
        liq_snap     = self.liquidity.get_levels()
        fvg_active   = self.fvg.get_active()

        return {
            "session":         session_snap,
            "liquidity":       liq_snap,
            "fvgs":            fvg_active,
            "active_setups":   [SetupBuilder.to_dict(s) for s in self.active_setups],
            "setup_count":     len(self.active_setups),
            "account_balance": self._account_balance,
        }

    # ------------------------------------------------------------------
    # Brain persistence
    # ------------------------------------------------------------------

    def _load_brain(self) -> dict:
        if BRAIN_PATH.exists():
            with open(BRAIN_PATH) as f:
                return json.load(f)
        return {}

    def save_brain(self) -> None:
        self._brain["last_updated"] = datetime.now(EST).date().isoformat()
        with open(BRAIN_PATH, "w") as f:
            json.dump(self._brain, f, indent=2)

    def get_brain(self) -> dict:
        return self._brain

    # ------------------------------------------------------------------
    # Edge decay
    # ------------------------------------------------------------------

    def check_edge_decay(self, pattern_key: str, window: int = 20) -> dict:
        trades = self._load_trades()
        recent = [t for t in trades if t.get("pattern") == pattern_key][-window:]

        if len(recent) < 10:
            return {"status": "insufficient_data", "trades": len(recent)}

        win_rate = sum(1 for t in recent if t.get("outcome") == "win") / len(recent)
        return {
            "pattern":          pattern_key,
            "rolling_win_rate": round(win_rate, 3),
            "trade_count":      len(recent),
            "status":           "DECAYING" if win_rate < 0.50 else "HEALTHY",
            "flag":             win_rate < 0.50,
        }

    def _load_trades(self) -> list[dict]:
        if JOURNAL_PATH.exists():
            with open(JOURNAL_PATH) as f:
                return json.load(f)
        return []

    def log_trade(self, trade: dict) -> None:
        trades = self._load_trades()
        trades.append(trade)
        with open(JOURNAL_PATH, "w") as f:
            json.dump(trades, f, indent=2)
