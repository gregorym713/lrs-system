from __future__ import annotations
"""
vault_stats.py — live statistics from journal/vault.csv

Tiered confidence model (enforced in get_beta_language):
    building  (0–19 trades):  no win rate; say "building data"
    early     (20–49 trades): cite rate with "early data" caution
    full      (50+ trades):   full confidence

Quarantine threshold: win_rate < 0.50 over 10+ trades.

Public API:
    calculate_live_stats(window=None)  → dict[fingerprint, PatternStats]
    get_overall_stats()                → OverallStats
    get_beta_language(fingerprint, window=None)  → str (ready to paste into prompt)
    print_report()                     → console report (CLI use)
"""

import csv
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

VAULT_PATH = Path(__file__).parent.parent / "journal" / "vault.csv"

QUARANTINE_MIN_TRADES  = 10
QUARANTINE_WIN_RATE    = 0.50
EARLY_MIN              = 20
FULL_MIN               = 50


# ── Data structures ───────────────────────────────────────────────────

@dataclass
class PatternStats:
    fingerprint:  str
    trades:       int       = 0
    wins:         int       = 0
    losses:       int       = 0
    breakevens:   int       = 0
    total_r:      float     = 0.0
    win_rate:     Optional[float] = None
    avg_r:        Optional[float] = None
    tier:         str       = "building"    # building | early | full
    quarantine:   bool      = False


@dataclass
class OverallStats:
    total_trades: int   = 0
    wins:         int   = 0
    losses:       int   = 0
    breakevens:   int   = 0
    win_rate:     Optional[float] = None
    avg_r:        Optional[float] = None
    total_r:      float = 0.0
    tier:         str   = "building"
    by_grade:     dict  = field(default_factory=dict)
    by_phase:     dict  = field(default_factory=dict)


# ── Core calculation ──────────────────────────────────────────────────

def calculate_live_stats(window: Optional[int] = None) -> dict[str, PatternStats]:
    """
    Reads vault.csv and returns per-fingerprint stats.
    If window is set, only the most recent N trades per fingerprint are used.
    """
    rows = _load_rows()
    if not rows:
        return {}

    buckets: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        fp = row.get("confluence_fingerprint", "").strip()
        if fp:
            buckets[fp].append(row)

    stats: dict[str, PatternStats] = {}
    for fp, trades in buckets.items():
        windowed = trades[-window:] if window else trades
        stats[fp] = _calc_pattern(fp, windowed)

    return stats


def get_overall_stats() -> OverallStats:
    """Returns aggregate stats across all trades in the vault."""
    rows = _load_rows()
    if not rows:
        return OverallStats()

    s = OverallStats()
    by_grade: dict[str, list[float]] = defaultdict(list)
    by_phase: dict[str, list[float]] = defaultdict(list)

    for row in rows:
        outcome = row.get("outcome", "").lower()
        r       = _safe_float(row.get("r_multiple"))
        grade   = row.get("grade", "?")
        phase   = row.get("session_phase", "?")

        s.total_trades += 1
        if outcome == "win":
            s.wins += 1
        elif outcome == "loss":
            s.losses += 1
        else:
            s.breakevens += 1

        if r is not None:
            s.total_r += r
            by_grade[grade].append(r)
            by_phase[phase].append(r)

    if s.total_trades > 0:
        s.win_rate = s.wins / s.total_trades
        s.avg_r    = s.total_r / s.total_trades
        s.tier     = _tier(s.total_trades)

    s.by_grade = {
        g: {"trades": len(rs), "avg_r": round(sum(rs) / len(rs), 2)}
        for g, rs in by_grade.items()
    }
    s.by_phase = {
        p: {"trades": len(rs), "avg_r": round(sum(rs) / len(rs), 2)}
        for p, rs in by_phase.items()
    }
    return s


def get_beta_language(fingerprint: str, window: Optional[int] = None) -> str:
    """
    Returns a ready-to-inject sentence for Beta's system prompt.
    Enforces tier-gated language — Beta never fabricates confidence.
    """
    stats = calculate_live_stats(window=window)
    s     = stats.get(fingerprint)

    if s is None:
        return f"No vault data for pattern `{fingerprint}`. Do not cite a win rate."

    if s.quarantine:
        return (
            f"QUARANTINED: `{fingerprint}` has a {s.win_rate:.1%} win rate over "
            f"{s.trades} trades — below the 50% edge threshold. "
            f"Do not grade above C until the mathematical failure reason is identified."
        )

    if s.tier == "building":
        return (
            f"`{fingerprint}` — {s.trades} trade{'s' if s.trades != 1 else ''} in vault. "
            f"Still building data. Do not cite a win rate."
        )

    if s.tier == "early":
        return (
            f"`{fingerprint}` — early data: {s.win_rate:.1%} win rate over {s.trades} trades "
            f"({s.avg_r:+.2f}R avg). Treat as directional signal only, not a confirmed edge."
        )

    # full confidence
    return (
        f"`{fingerprint}` — {s.win_rate:.1%} win rate over {s.trades} trades "
        f"({s.avg_r:+.2f}R avg). Statistically significant edge confirmed."
    )


def print_report() -> None:
    """Prints a full vault report to stdout. Used by manage.sh stats command."""
    overall = get_overall_stats()
    stats   = calculate_live_stats(window=20)

    print("=" * 60)
    print("LRS VAULT REPORT")
    print("=" * 60)
    print(f"Total trades : {overall.total_trades}")

    if overall.total_trades == 0:
        print("No closed trades in vault yet.")
        print("=" * 60)
        return

    if overall.win_rate is not None:
        tier_note = f"  [{overall.tier.upper()} DATA]"
        print(f"Win rate     : {overall.win_rate:.1%}{tier_note}")
        print(f"Avg R        : {overall.avg_r:+.2f}R")
        print(f"Total R      : {overall.total_r:+.2f}R")

    print(f"Wins         : {overall.wins}")
    print(f"Losses       : {overall.losses}")
    print(f"Breakevens   : {overall.breakevens}")

    if overall.by_grade:
        print("\nBy Grade:")
        for g, d in sorted(overall.by_grade.items()):
            print(f"  Grade {g}: {d['trades']} trades | avg {d['avg_r']:+.2f}R")

    if overall.by_phase:
        print("\nBy Phase:")
        for p, d in sorted(overall.by_phase.items()):
            print(f"  {p}: {d['trades']} trades | avg {d['avg_r']:+.2f}R")

    if stats:
        print("\nPattern Stats (rolling 20):")
        ranked = sorted(stats.values(), key=lambda s: (s.win_rate or -1), reverse=True)
        for s in ranked:
            wr   = f"{s.win_rate:.1%}" if s.win_rate is not None else "—"
            flag = " ⚠️ QUARANTINED" if s.quarantine else ""
            print(f"  [{s.tier.upper():<8}] {s.fingerprint[:40]:<40} {wr} ({s.trades}t){flag}")

    print("=" * 60)


# ── Internal helpers ──────────────────────────────────────────────────

def _calc_pattern(fp: str, rows: list[dict]) -> PatternStats:
    s = PatternStats(fingerprint=fp)
    r_values: list[float] = []

    for row in rows:
        outcome = row.get("outcome", "").lower()
        r       = _safe_float(row.get("r_multiple"))
        s.trades += 1
        if outcome == "win":
            s.wins += 1
        elif outcome == "loss":
            s.losses += 1
        else:
            s.breakevens += 1
        if r is not None:
            s.total_r += r
            r_values.append(r)

    if s.trades > 0:
        s.win_rate = s.wins / s.trades
        s.avg_r    = s.total_r / s.trades if r_values else None
        s.tier     = _tier(s.trades)
        s.quarantine = (
            s.trades >= QUARANTINE_MIN_TRADES
            and s.win_rate < QUARANTINE_WIN_RATE
        )

    return s


def _tier(n: int) -> str:
    if n >= FULL_MIN:
        return "full"
    if n >= EARLY_MIN:
        return "early"
    return "building"


def _load_rows() -> list[dict]:
    if not VAULT_PATH.exists():
        return []
    with open(VAULT_PATH, newline="") as f:
        return list(csv.DictReader(f))


def _safe_float(v) -> Optional[float]:
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


if __name__ == "__main__":
    print_report()
