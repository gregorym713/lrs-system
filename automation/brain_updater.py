from __future__ import annotations
import json
from datetime import datetime, date
from pathlib import Path

from automation.pattern_analyst import analyze_today
from tools.vault_stats import calculate_live_stats, get_overall_stats

BRAIN_PATH       = Path(__file__).parent.parent / "brain.json"
MEMORY_PATH      = Path(__file__).parent.parent / "PERSISTENT_MEMORY.md"
CONSTRAINTS_PATH = Path(__file__).parent.parent / "LRS_SYSTEM_CONSTRAINTS.md"
JOURNAL_PATH     = Path(__file__).parent.parent / "journal" / "trades.json"


def run_brain_update() -> dict:
    """
    Called at 5:00 PM EST by the scheduler.
    Full sequence:
      1. Load current brain
      2. Analyze today's trades
      3. Update confluence win rates (all fingerprints, rolling 20)
      4. Flag decaying/quarantined patterns
      5. Sort strongest / weakest patterns
      6. Increment session count, write brain.json
      7. Generate PERSISTENT_MEMORY.md
      8. Append auto-constraints from worst trades
    """
    print(f"[BRAIN UPDATE] Starting — {datetime.now().isoformat()}")

    brain    = _load_brain()
    analysis = analyze_today()

    # ── 3. Refresh all pattern win rates (rolling 20) ───────────────
    live_stats = calculate_live_stats(window=20)
    brain["confluence_win_rates"] = {
        fp: {
            "win_rate":  s.win_rate,
            "trades":    s.trades,
            "avg_r":     s.avg_r,
            "tier":      s.tier,
            "quarantine": s.quarantine,
        }
        for fp, s in live_stats.items()
    }

    # ── 3b. Overall performance ──────────────────────────────────────
    overall = get_overall_stats()
    brain["overall_performance"] = {
        "total_trades": overall.total_trades,
        "win_rate":     overall.win_rate,
        "avg_r":        overall.avg_r,
        "total_r":      overall.total_r,
        "tier":         overall.tier,
        "by_grade":     overall.by_grade,
        "by_phase":     overall.by_phase,
    }

    # ── 4. Edge decay flags ──────────────────────────────────────────
    decay_flags = [
        {
            "pattern":    fp,
            "win_rate":   s.win_rate,
            "trades":     s.trades,
            "flagged_at": date.today().isoformat(),
            "reason":     f"Win rate {s.win_rate:.1%} over {s.trades} trades",
        }
        for fp, s in live_stats.items()
        if s.quarantine
    ]
    brain["edge_decay_monitoring"]["flagged_patterns"] = decay_flags
    brain["edge_decay_monitoring"]["last_decay_check"] = datetime.now().isoformat()

    # ── 5. Strongest / weakest (min 10 trades, win_rate not None) ───
    valid = {
        fp: s for fp, s in live_stats.items()
        if s.trades >= 10 and s.win_rate is not None
    }
    ranked = sorted(valid.items(), key=lambda x: x[1].win_rate, reverse=True)

    brain["pattern_memory"]["strongest_confluences"] = [
        {"pattern": fp, "win_rate": s.win_rate, "trades": s.trades, "avg_r": s.avg_r}
        for fp, s in ranked[:5]
    ]
    brain["pattern_memory"]["weakest_confluences"] = [
        {"pattern": fp, "win_rate": s.win_rate, "trades": s.trades, "avg_r": s.avg_r}
        for fp, s in ranked[-5:]
    ]

    # ── 6. Counters ──────────────────────────────────────────────────
    brain["session_count"] += 1
    brain["last_updated"]   = date.today().isoformat()

    # Update total setups from journal
    if JOURNAL_PATH.exists():
        with open(JOURNAL_PATH) as f:
            j = json.load(f)
        trades = j.get("trades", j) if isinstance(j, dict) else j
        brain["total_setups_logged"] = len(trades)

    _save_brain(brain)
    print(f"[BRAIN UPDATE] brain.json written. {len(decay_flags)} decay flags.")

    # ── 7. Persistent memory ─────────────────────────────────────────
    write_persistent_memory(brain, analysis)

    # ── 8. Constraint updates from worst trades ──────────────────────
    if analysis.get("worst_trades"):
        _update_constraints(analysis["worst_trades"])

    print(f"[BRAIN UPDATE] Complete. Session {brain['session_count']}.")
    return brain


def write_persistent_memory(brain: dict, analysis: dict) -> None:
    """
    Generates PERSISTENT_MEMORY.md — the identity file agents read at 6 PM session open.
    Written in natural language so it can be injected directly into agent system prompts.
    """
    strongest   = brain["pattern_memory"].get("strongest_confluences", [])
    weakest     = brain["pattern_memory"].get("weakest_confluences", [])
    decay_flags = brain["edge_decay_monitoring"].get("flagged_patterns", [])
    risk        = brain["risk_parameters"]
    overall_perf = brain.get("overall_performance", {})

    # Today's summary block
    if analysis.get("status") == "complete":
        today_block = f"""
## Today's Session Summary
- Trades: {analysis['total_trades']} | Wins: {analysis['wins']} | Losses: {analysis['losses']}
- Win Rate: {analysis['win_rate']:.1%} | Avg R on Winners: {analysis['avg_r_on_wins']}R
- Grade A Losses: {len(analysis.get('grade_a_losses', []))} (review required if > 0)
"""
    else:
        today_block = f"\n## Today's Session\n- Status: {analysis.get('status', 'unknown')}\n"

    overall_text = ""
    if overall_perf.get("total_trades", 0) > 0:
        wr   = overall_perf.get("win_rate")
        avgr = overall_perf.get("avg_r")
        tier = overall_perf.get("tier", "building")
        wr_str = f"{wr:.1%}" if wr is not None else "—"
        avgr_str = f"{avgr:+.2f}R" if avgr is not None else "—"
        overall_text = (
            f"- All-time: {overall_perf['total_trades']} trades | "
            f"{wr_str} win rate | {avgr_str} avg [{tier.upper()} DATA]\n"
        )

    strongest_text = "\n".join(
        f"- `{p['pattern']}` → {p['win_rate']:.1%} over {p['trades']} trades"
        for p in strongest
    ) or "- Insufficient data (need 10+ trades per pattern to qualify)"

    weakest_text = "\n".join(
        f"- `{p['pattern']}` → {p['win_rate']:.1%} over {p['trades']} trades"
        for p in weakest
    ) or "- Insufficient data"

    decay_text = "\n".join(
        f"- ⚠️ QUARANTINED: `{d['pattern']}` — {d['reason']}"
        for d in decay_flags
    ) or "- No patterns currently quarantined"

    memory = f"""# LRS PERSISTENT MEMORY
# Auto-generated at 5:00 PM EST | Session {brain['session_count']}
# Last updated: {brain['last_updated']}
# DO NOT EDIT MANUALLY — this file is overwritten nightly by the LRS learning loop.

---

## Identity
You are Alpha and Beta, the dual-agent LRS analysis system. You do not reset.
You carry every lesson from every session before this one.
Your job is to read structure, not react to noise.
Before every session, read this file completely. It is your DNA.

---
{today_block}
## Overall Performance
{overall_text}
## Highest Probability Patterns (live trade data)
These confluence combinations have the strongest historical edge.
Weight these setups more heavily. Grade A when present.
{strongest_text}

## Weakest Patterns (approach with caution)
These have underperformed. Require additional confluence before grading A.
{weakest_text}

## Quarantined Patterns (DO NOT TRADE)
These patterns have failed the edge decay threshold (< 50% win rate, 10+ trades).
Do not grade above C until the mathematical reason for decay is identified.
{decay_text}

## Risk Parameters (always enforce)
- Max daily drawdown: {risk['max_daily_drawdown_pct']}%
- Max weekly drawdown: {risk['max_weekly_drawdown_pct']}%
- Grade A → full size | Grade B → half size | Grade C → no trade
- Minimum R:R to enter: {risk['target_risk_reward_minimum']}:1
- Max contracts per position: {risk['max_position_size_contracts']}

## Session Timing (non-negotiable)
- Session open: 6:00 PM EST
- Session close / brain sync: 5:00 PM EST
- AMD phases: Accumulation 7PM–1AM | Manipulation 1AM–7AM | Distribution 7AM–1PM
- Killzone windows: 8:00 | 8:30 | 9:00 | 9:30 AM EST

## Setup Lock Rule (never violate)
- Setups are created on CANDLE CLOSE only — never on a tick
- Once graded, a setup is immutable
- Only valid mutation: invalidated=True when price closes beyond the 1.0 level
- Checkboxes do not flicker. They are confirmed or they are not.

---
*This file was written by the LRS autonomous learning loop.*
*Session {brain['session_count']} complete. Total setups logged: {brain.get('total_setups_logged', 0)}.*
"""
    with open(MEMORY_PATH, "w") as f:
        f.write(memory)


def build_agent_context() -> str:
    """
    Reads PERSISTENT_MEMORY.md and LRS_SYSTEM_CONSTRAINTS.md and returns
    a combined string for injection at the top of agent system prompts.
    Called at session open (6:00 PM EST).
    """
    memory      = MEMORY_PATH.read_text()      if MEMORY_PATH.exists()      else "(no memory file yet)"
    constraints = CONSTRAINTS_PATH.read_text() if CONSTRAINTS_PATH.exists() else "(no constraints file yet)"

    return f"""{memory}

---

{constraints}

---

The above is your complete memory from all previous sessions.
You have read it. You carry it. You do not need to reference it aloud —
it is already part of how you think and what you see on the chart.
Now begin the session.
"""


def _load_brain() -> dict:
    if BRAIN_PATH.exists():
        with open(BRAIN_PATH) as f:
            return json.load(f)
    raise FileNotFoundError(f"brain.json not found at {BRAIN_PATH}. Run Phase 1 first.")


def _save_brain(brain: dict) -> None:
    with open(BRAIN_PATH, "w") as f:
        json.dump(brain, f, indent=2)


def _update_constraints(worst_trades: list[dict]) -> None:
    """
    Appends auto-generated constraint rules from the day's worst trades.
    These accumulate over time as a self-written rule book.
    """
    if not worst_trades:
        return

    lines = [f"\n## Auto-update {date.today().isoformat()} (5 PM EST sync)"]
    for trade in worst_trades[:3]:
        fp      = trade.get("confluence_fingerprint", "unknown")
        grade   = trade.get("grade", "?")
        session = trade.get("session_phase", "unknown")
        reason  = trade.get("exit_reason", "unknown")
        lines.append(
            f"- [{date.today().isoformat()}] CONSTRAINT: Pattern `{fp}` "
            f"(Grade {grade}, {session}) resulted in loss via {reason}. "
            f"Require additional confluence confirmation before next entry."
        )

    CONSTRAINTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(CONSTRAINTS_PATH, "a") as f:
        f.write("\n".join(lines) + "\n")

    print(f"[CONSTRAINTS] {len(worst_trades[:3])} new constraints written.")
