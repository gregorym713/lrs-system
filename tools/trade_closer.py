from __future__ import annotations
"""
trade_closer.py — closes an open trade and writes the result to trades.json.

Usage (CLI):
    python -m tools.trade_closer --id TRADE_ID --exit 21050.25 --reason "target hit"

The exit_price and reason are the only two required inputs. R-multiple and
outcome (win/loss/breakeven) are calculated automatically from the stored entry
and stop-loss price.

R-multiple formula:
    R = (exit_price - entry_price) / abs(entry_price - stop_loss)
    (sign is flipped for short trades)

Outcome rules:
    R >=  0.1  → win
    R <= -0.1  → loss
    otherwise  → breakeven
"""

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

JOURNAL_PATH = Path(__file__).parent.parent / "journal" / "trades.json"


# ── Public API ────────────────────────────────────────────────────────

def close_trade(
    trade_id: str,
    exit_price: float,
    exit_reason: str,
) -> dict:
    """
    Closes the trade with the given ID in trades.json.
    Returns the updated trade dict.
    Raises ValueError if trade not found or already closed.
    """
    trades_data = _load()
    trades      = trades_data.get("trades", [])

    idx = next((i for i, t in enumerate(trades) if t.get("id") == trade_id), None)
    if idx is None:
        raise ValueError(f"Trade '{trade_id}' not found in trades.json")

    trade = trades[idx]
    if trade.get("status") == "closed":
        raise ValueError(f"Trade '{trade_id}' is already closed")

    entry_price = float(trade["entry_price"])
    stop_loss   = float(trade["stop_loss"])
    direction   = trade.get("direction", "long").lower()

    r_multiple = _calc_r(entry_price, stop_loss, exit_price, direction)

    if r_multiple >= 0.1:
        outcome = "win"
    elif r_multiple <= -0.1:
        outcome = "loss"
    else:
        outcome = "breakeven"

    trade.update(
        exit_price   = exit_price,
        exit_reason  = exit_reason,
        exit_time    = datetime.now(timezone.utc).isoformat(),
        r_multiple   = round(r_multiple, 2),
        outcome      = outcome,
        status       = "closed",
    )

    trades[idx]            = trade
    trades_data["trades"]  = trades
    trades_data["last_updated"] = datetime.now(timezone.utc).isoformat()
    _save(trades_data)

    print(f"[TRADE CLOSED] {trade_id} | {outcome.upper()} | {r_multiple:+.2f}R | exit={exit_price}")
    return trade


def get_open_trades() -> list[dict]:
    """Returns all trades with status='open'."""
    return [t for t in _load().get("trades", []) if t.get("status") == "open"]


def get_trade_history(limit: int = 50) -> list[dict]:
    """Returns the most recent N closed trades, newest first."""
    closed = [t for t in _load().get("trades", []) if t.get("status") == "closed"]
    return sorted(closed, key=lambda t: t.get("exit_time", ""), reverse=True)[:limit]


# ── Internal helpers ──────────────────────────────────────────────────

def _calc_r(entry: float, stop: float, exit_p: float, direction: str) -> float:
    risk = abs(entry - stop)
    if risk == 0:
        return 0.0
    if direction == "short":
        return (entry - exit_p) / risk
    return (exit_p - entry) / risk


def _load() -> dict:
    if JOURNAL_PATH.exists():
        with open(JOURNAL_PATH) as f:
            return json.load(f)
    return {"trades": [], "total_count": 0, "last_updated": None}


def _save(data: dict) -> None:
    JOURNAL_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(JOURNAL_PATH, "w") as f:
        json.dump(data, f, indent=2)


# ── CLI ───────────────────────────────────────────────────────────────

def _cli() -> None:
    parser = argparse.ArgumentParser(description="Close an open LRS trade")
    parser.add_argument("--id",     required=True,  help="Trade ID to close")
    parser.add_argument("--exit",   required=True,  type=float, help="Exit price")
    parser.add_argument("--reason", required=True,  help="Exit reason (e.g. 'target hit', 'stop hit', 'manual')")
    args = parser.parse_args()

    try:
        trade = close_trade(args.id, args.exit, args.reason)
        print(json.dumps(trade, indent=2))
    except ValueError as e:
        print(f"ERROR: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    _cli()
