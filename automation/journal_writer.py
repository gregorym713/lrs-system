from __future__ import annotations
import json
import uuid
from datetime import datetime
from pathlib import Path

JOURNAL_PATH = Path(__file__).parent.parent / "journal" / "trades.json"


def log_setup_to_journal(setup: dict, outcome: dict) -> dict:
    """
    Called when a setup is closed (hit TP or SL).

    outcome = {
        "result":      "win" | "loss" | "breakeven",
        "exit_price":  float,
        "r_multiple":  float,   # e.g. 2.3 means 2.3R winner
        "exit_reason": "tp1" | "tp2" | "sl" | "time_exit" | "reversal"
    }
    """
    entry = {
        "trade_id":   str(uuid.uuid4())[:8],
        "logged_at":  datetime.now().isoformat(),

        # Setup identity
        "instrument":       setup.get("instrument", "MNQ"),
        "direction":        setup["direction"],
        "grade":            setup["grade"],
        "score":            setup["score"],
        "session_phase":    setup.get("session_phase", "UNKNOWN"),
        "killzone_window":  setup.get("killzone_window"),

        # Confluence fingerprint — the key used for pattern win-rate tracking
        "confluence_fingerprint": build_confluence_fingerprint(setup),

        # Levels
        "entry_price":    setup.get("entry_price"),
        "stop_loss":      setup["stop_loss"],
        "primary_target": setup["primary_target"],
        "swept_level":    setup["swept_level"],

        # Confluence checklist snapshot (frozen at setup creation)
        "htf_structure":  setup.get("htf_structure_confirmed", False),
        "fvg_15m":        setup.get("fvg_aligned_15m", False),
        "fvg_4h":         setup.get("fvg_aligned_4h", False),
        "ote_reached":    setup.get("ote_zone_reached", False),
        "stdev_reached":  setup.get("stdev_level_reached", False),
        "liquidity_swept": setup.get("liquidity_swept", False),

        # Outcome
        "result":      outcome["result"],
        "exit_price":  outcome["exit_price"],
        "r_multiple":  outcome["r_multiple"],
        "exit_reason": outcome["exit_reason"],
    }

    journal = _load_journal()
    journal["trades"].append(entry)
    journal["total_count"] = len(journal["trades"])
    journal["last_updated"] = datetime.now().isoformat()
    _save_journal(journal)

    return entry


def build_confluence_fingerprint(setup: dict) -> str:
    """
    Creates a unique string key for this pattern combination.
    Used by the brain to track win rates per pattern type.

    Example: "PDL_sweep_15m_fvg_4h_fvg_ote_distribution"
    """
    parts = []

    if setup.get("swept_level"):
        parts.append(f"{setup['swept_level']}_sweep")
    if setup.get("fvg_aligned_15m"):
        parts.append("15m_fvg")
    if setup.get("fvg_aligned_4h"):
        parts.append("4h_fvg")
    if setup.get("ote_zone_reached"):
        parts.append("ote")
    if setup.get("stdev_level_reached"):
        parts.append("stdev")
    if setup.get("session_phase"):
        parts.append(setup["session_phase"].lower())

    return "_".join(parts) if parts else "no_confluence"


def _load_journal() -> dict:
    if JOURNAL_PATH.exists():
        with open(JOURNAL_PATH) as f:
            raw = json.load(f)
        # Migrate flat list → structured format if needed
        if isinstance(raw, list):
            return {"trades": raw, "total_count": len(raw), "last_updated": None}
        return raw
    return {"trades": [], "total_count": 0, "last_updated": None}


def _save_journal(journal: dict) -> None:
    JOURNAL_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(JOURNAL_PATH, "w") as f:
        json.dump(journal, f, indent=2)


def get_trades(date_str: str | None = None) -> list[dict]:
    """Return all trades, optionally filtered to a specific date (YYYY-MM-DD)."""
    journal = _load_journal()
    trades = journal.get("trades", [])
    if date_str:
        trades = [t for t in trades if t.get("logged_at", "").startswith(date_str)]
    return trades
