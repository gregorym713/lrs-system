from __future__ import annotations
import csv
import json
from collections import defaultdict
from datetime import date
from pathlib import Path

from automation.journal_writer import get_trades, build_confluence_fingerprint

VAULT_PATH = Path(__file__).parent.parent / "journal" / "backtest_vault.csv"


def analyze_today(date_str: str | None = None) -> dict:
    """
    Runs at 5 PM EST. Compares today's setups against historical patterns.
    Returns an analysis dict that brain_updater will consume.
    """
    today = date_str or date.today().isoformat()
    todays_trades = get_trades(date_str=today)

    if not todays_trades:
        return {"status": "no_trades_today", "today": today}

    wins      = [t for t in todays_trades if t["result"] == "win"]
    losses    = [t for t in todays_trades if t["result"] == "loss"]
    win_rate  = len(wins) / len(todays_trades)
    avg_r     = sum(t["r_multiple"] for t in wins) / len(wins) if wins else 0.0

    grade_a_losses = [t for t in losses if t.get("grade") == "A"]

    by_pattern: dict[str, list] = defaultdict(list)
    for trade in todays_trades:
        by_pattern[trade["confluence_fingerprint"]].append(trade)

    vault_comparison = compare_against_vault(todays_trades) if VAULT_PATH.exists() else {}

    return {
        "status":           "complete",
        "today":            today,
        "total_trades":     len(todays_trades),
        "wins":             len(wins),
        "losses":           len(losses),
        "win_rate":         round(win_rate, 3),
        "avg_r_on_wins":    round(avg_r, 2),
        "grade_a_losses":   grade_a_losses,
        "worst_trades":     losses[:3],
        "patterns_today":   dict(by_pattern),
        "vault_comparison": vault_comparison,
    }


def compare_against_vault(todays_trades: list[dict]) -> dict:
    """
    Checks each of today's confluence fingerprints against the backtest vault.
    Returns classification per fingerprint.
    """
    if not VAULT_PATH.exists():
        return {"status": "vault_not_seeded"}

    vault_patterns: dict[str, dict] = {}
    with open(VAULT_PATH, newline="") as f:
        for row in csv.DictReader(f):
            fp = row.get("confluence_fingerprint", "")
            if fp not in vault_patterns:
                vault_patterns[fp] = {"wins": 0, "total": 0}
            vault_patterns[fp]["total"] += 1
            if row.get("result") == "win":
                vault_patterns[fp]["wins"] += 1

    results: dict[str, dict] = {}
    for trade in todays_trades:
        fp = trade["confluence_fingerprint"]
        if fp in vault_patterns:
            data  = vault_patterns[fp]
            h_wr  = data["wins"] / data["total"] if data["total"] > 0 else 0.0
            results[fp] = {
                "historical_win_rate": round(h_wr, 3),
                "historical_trades":   data["total"],
                "classification": (
                    "high_probability" if h_wr >= 0.65 else
                    "moderate"         if h_wr >= 0.50 else
                    "bull_trap_risk"
                ),
            }
        else:
            results[fp] = {"classification": "new_pattern", "historical_trades": 0}

    return results


def get_rolling_win_rate(pattern_fingerprint: str, window: int = 20) -> dict:
    """
    Returns rolling win rate for a specific confluence fingerprint.
    Used by the edge decay checker.

    Returns quarantine=True when win_rate < 0.50 over 10+ trades.
    """
    all_trades = get_trades()
    pattern_trades = [
        t for t in all_trades
        if t.get("confluence_fingerprint") == pattern_fingerprint
    ][-window:]

    if len(pattern_trades) < 5:
        return {
            "pattern":   pattern_fingerprint,
            "win_rate":  None,
            "trades":    len(pattern_trades),
            "status":    "insufficient_data",
            "quarantine": False,
        }

    wins     = sum(1 for t in pattern_trades if t["result"] == "win")
    win_rate = wins / len(pattern_trades)

    return {
        "pattern":   pattern_fingerprint,
        "win_rate":  round(win_rate, 3),
        "trades":    len(pattern_trades),
        "status":    "DECAYING" if win_rate < 0.50 else "HEALTHY",
        "quarantine": win_rate < 0.50 and len(pattern_trades) >= 10,
    }


def get_all_pattern_rates(window: int = 20) -> dict[str, dict]:
    """Returns rolling win rates for every fingerprint that appears in the journal."""
    all_trades = get_trades()
    fingerprints = {t.get("confluence_fingerprint") for t in all_trades if t.get("confluence_fingerprint")}
    return {fp: get_rolling_win_rate(fp, window) for fp in fingerprints}
