from __future__ import annotations
"""
vault_importer.py — converts journal/trades.json → journal/vault.csv

Each closed trade becomes one row. Open trades are skipped.
Running this multiple times is safe — it overwrites vault.csv in full
from the canonical source (trades.json).

Fields written:
    id, date, symbol, direction, grade, entry_price, stop_loss,
    exit_price, r_multiple, outcome, session_phase, killzone_window,
    confluence_fingerprint, exit_reason, notes
"""

import csv
import json
from datetime import datetime, timezone
from pathlib import Path

JOURNAL_PATH = Path(__file__).parent.parent / "journal" / "trades.json"
VAULT_PATH   = Path(__file__).parent.parent / "journal" / "vault.csv"

COLUMNS = [
    "id",
    "date",
    "symbol",
    "direction",
    "grade",
    "entry_price",
    "stop_loss",
    "exit_price",
    "r_multiple",
    "outcome",
    "session_phase",
    "killzone_window",
    "confluence_fingerprint",
    "exit_reason",
    "notes",
]


def import_to_vault() -> dict:
    """
    Reads all closed trades from trades.json and writes vault.csv.
    Returns a summary dict.
    """
    if not JOURNAL_PATH.exists():
        return {"status": "no_journal", "rows_written": 0}

    with open(JOURNAL_PATH) as f:
        data = json.load(f)

    trades  = data.get("trades", data) if isinstance(data, dict) else data
    closed  = [t for t in trades if t.get("status") == "closed"]
    skipped = len(trades) - len(closed)

    VAULT_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(VAULT_PATH, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=COLUMNS, extrasaction="ignore")
        writer.writeheader()
        for trade in closed:
            row = _to_row(trade)
            writer.writerow(row)

    summary = {
        "status":       "ok",
        "rows_written": len(closed),
        "skipped_open": skipped,
        "vault_path":   str(VAULT_PATH),
        "timestamp":    datetime.now(timezone.utc).isoformat(),
    }
    print(f"[VAULT IMPORT] {len(closed)} trades written to vault.csv ({skipped} open trades skipped)")
    return summary


def _to_row(trade: dict) -> dict:
    row = {col: trade.get(col, "") for col in COLUMNS}

    # Derive date from exit_time or entry_time if not set
    if not row["date"]:
        ts = trade.get("exit_time") or trade.get("entry_time") or ""
        row["date"] = ts[:10] if ts else ""

    # Stringify floats to consistent precision
    for field in ("entry_price", "stop_loss", "exit_price", "r_multiple"):
        v = row[field]
        if v != "" and v is not None:
            try:
                row[field] = f"{float(v):.4f}"
            except (TypeError, ValueError):
                pass

    return row


if __name__ == "__main__":
    result = import_to_vault()
    print(result)
