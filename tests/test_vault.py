from __future__ import annotations
import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import csv
import json
import pytest
import tempfile
from pathlib import Path
from unittest.mock import patch
from datetime import datetime, timezone

from tools.trade_closer  import close_trade, get_open_trades, get_trade_history, _load, _save
from tools.vault_importer import import_to_vault, _to_row
from tools.vault_stats   import (
    calculate_live_stats, get_overall_stats, get_beta_language,
    PatternStats, QUARANTINE_MIN_TRADES, QUARANTINE_WIN_RATE,
)


# ── Fixtures ──────────────────────────────────────────────────────────

def make_open_trade(tid="T001", direction="long", entry=21000.0, stop=20950.0) -> dict:
    return {
        "id":         tid,
        "status":     "open",
        "direction":  direction,
        "entry_price": entry,
        "stop_loss":   stop,
        "symbol":     "MNQ",
        "grade":      "A",
        "confluence_fingerprint": "sweep_fvg_ote_kz",
        "session_phase": "DISTRIBUTION",
    }


def make_closed_trade(tid="T002", outcome="win", r=2.0, fp="sweep_fvg_ote_kz") -> dict:
    t = make_open_trade(tid=tid)
    t.update(
        status      = "closed",
        exit_price  = 21100.0,
        exit_reason = "target hit",
        exit_time   = "2026-04-29T14:00:00+00:00",
        r_multiple  = r,
        outcome     = outcome,
        confluence_fingerprint = fp,
        date        = "2026-04-29",
    )
    return t


def patched_journal(tmp_path, trades: list[dict]):
    """Returns context manager that patches JOURNAL_PATH to a temp file."""
    jp = tmp_path / "trades.json"
    jp.write_text(json.dumps({"trades": trades, "total_count": len(trades), "last_updated": None}))
    return jp


_VAULT_COLUMNS = [
    "id","date","symbol","direction","grade","entry_price","stop_loss",
    "exit_price","r_multiple","outcome","session_phase","killzone_window",
    "confluence_fingerprint","exit_reason","notes",
]

def patched_vault(tmp_path, rows: list[dict]):
    """Creates a vault.csv in tmp_path."""
    vp = tmp_path / "vault.csv"
    with open(vp, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=_VAULT_COLUMNS, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow(row)
    return vp


# ── trade_closer ──────────────────────────────────────────────────────

class TestTradeCloser:

    def test_close_long_win(self, tmp_path):
        jp = patched_journal(tmp_path, [make_open_trade()])
        with patch("tools.trade_closer.JOURNAL_PATH", jp):
            trade = close_trade("T001", 21100.0, "target hit")
        assert trade["status"]    == "closed"
        assert trade["outcome"]   == "win"
        # entry=21000, stop=20950, exit=21100 → r=(21100-21000)/50 = 2.0
        assert trade["r_multiple"] == 2.0

    def test_close_long_loss(self, tmp_path):
        jp = patched_journal(tmp_path, [make_open_trade()])
        with patch("tools.trade_closer.JOURNAL_PATH", jp):
            trade = close_trade("T001", 20930.0, "stop hit")
        assert trade["outcome"]   == "loss"
        assert trade["r_multiple"] < 0

    def test_close_long_breakeven(self, tmp_path):
        jp = patched_journal(tmp_path, [make_open_trade()])
        with patch("tools.trade_closer.JOURNAL_PATH", jp):
            # exit within 0.1R of entry — pure breakeven
            trade = close_trade("T001", 21004.0, "manual")
        assert trade["outcome"] == "breakeven"

    def test_close_short_win(self, tmp_path):
        t = make_open_trade(tid="T003", direction="short", entry=21000.0, stop=21050.0)
        jp = patched_journal(tmp_path, [t])
        with patch("tools.trade_closer.JOURNAL_PATH", jp):
            # short: selling at 21000, exit at 20900 → profit
            trade = close_trade("T003", 20900.0, "target hit")
        assert trade["outcome"] == "win"
        assert trade["r_multiple"] == 2.0

    def test_raises_if_trade_not_found(self, tmp_path):
        jp = patched_journal(tmp_path, [make_open_trade()])
        with patch("tools.trade_closer.JOURNAL_PATH", jp):
            with pytest.raises(ValueError, match="not found"):
                close_trade("NONEXISTENT", 21000.0, "test")

    def test_raises_if_already_closed(self, tmp_path):
        jp = patched_journal(tmp_path, [make_closed_trade()])
        with patch("tools.trade_closer.JOURNAL_PATH", jp):
            with pytest.raises(ValueError, match="already closed"):
                close_trade("T002", 21050.0, "test")

    def test_persists_to_file(self, tmp_path):
        jp = patched_journal(tmp_path, [make_open_trade()])
        with patch("tools.trade_closer.JOURNAL_PATH", jp):
            close_trade("T001", 21100.0, "target hit")
            data = json.loads(jp.read_text())
        trade = data["trades"][0]
        assert trade["status"]     == "closed"
        assert trade["exit_price"] == 21100.0

    def test_get_open_trades_filters_correctly(self, tmp_path):
        jp = patched_journal(tmp_path, [make_open_trade("A"), make_closed_trade("B")])
        with patch("tools.trade_closer.JOURNAL_PATH", jp):
            open_trades = get_open_trades()
        assert len(open_trades) == 1
        assert open_trades[0]["id"] == "A"

    def test_get_trade_history_newest_first(self, tmp_path):
        t1 = make_closed_trade("X1"); t1["exit_time"] = "2026-04-28T10:00:00+00:00"
        t2 = make_closed_trade("X2"); t2["exit_time"] = "2026-04-29T14:00:00+00:00"
        jp = patched_journal(tmp_path, [t1, t2])
        with patch("tools.trade_closer.JOURNAL_PATH", jp):
            history = get_trade_history(limit=10)
        assert history[0]["id"] == "X2"

    def test_get_trade_history_respects_limit(self, tmp_path):
        trades = [make_closed_trade(f"T{i}") for i in range(20)]
        jp = patched_journal(tmp_path, trades)
        with patch("tools.trade_closer.JOURNAL_PATH", jp):
            history = get_trade_history(limit=5)
        assert len(history) == 5


# ── vault_importer ────────────────────────────────────────────────────

class TestVaultImporter:

    def test_writes_closed_trades_to_csv(self, tmp_path):
        jp = patched_journal(tmp_path, [make_closed_trade()])
        vp = tmp_path / "vault.csv"
        with patch("tools.vault_importer.JOURNAL_PATH", jp), \
             patch("tools.vault_importer.VAULT_PATH", vp):
            result = import_to_vault()
        assert result["rows_written"] == 1
        assert vp.exists()

    def test_skips_open_trades(self, tmp_path):
        jp = patched_journal(tmp_path, [make_open_trade(), make_closed_trade()])
        vp = tmp_path / "vault.csv"
        with patch("tools.vault_importer.JOURNAL_PATH", jp), \
             patch("tools.vault_importer.VAULT_PATH", vp):
            result = import_to_vault()
        assert result["rows_written"] == 1
        assert result["skipped_open"] == 1

    def test_idempotent_on_rerun(self, tmp_path):
        jp = patched_journal(tmp_path, [make_closed_trade()])
        vp = tmp_path / "vault.csv"
        with patch("tools.vault_importer.JOURNAL_PATH", jp), \
             patch("tools.vault_importer.VAULT_PATH", vp):
            import_to_vault()
            result2 = import_to_vault()
        assert result2["rows_written"] == 1

    def test_handles_missing_journal(self, tmp_path):
        jp = tmp_path / "nonexistent.json"
        vp = tmp_path / "vault.csv"
        with patch("tools.vault_importer.JOURNAL_PATH", jp), \
             patch("tools.vault_importer.VAULT_PATH", vp):
            result = import_to_vault()
        assert result["status"] == "no_journal"

    def test_to_row_derives_date_from_exit_time(self):
        trade = make_closed_trade()
        del trade["date"]
        row = _to_row(trade)
        assert row["date"] == "2026-04-29"

    def test_to_row_stringifies_floats(self):
        trade = make_closed_trade()
        row = _to_row(trade)
        assert "." in row["entry_price"]


# ── vault_stats ───────────────────────────────────────────────────────

class TestVaultStats:

    def _make_vault_rows(self, n_wins: int, n_losses: int, fp="sweep_fvg_ote_kz") -> list[dict]:
        rows = []
        for i in range(n_wins):
            rows.append({
                "id": f"W{i}", "date": "2026-04-29", "symbol": "MNQ",
                "direction": "long", "grade": "A",
                "entry_price": "21000", "stop_loss": "20950", "exit_price": "21100",
                "r_multiple": "2.0", "outcome": "win",
                "session_phase": "DISTRIBUTION", "killzone_window": "0900",
                "confluence_fingerprint": fp,
                "exit_reason": "target", "notes": "",
            })
        for i in range(n_losses):
            rows.append({
                "id": f"L{i}", "date": "2026-04-29", "symbol": "MNQ",
                "direction": "long", "grade": "A",
                "entry_price": "21000", "stop_loss": "20950", "exit_price": "20940",
                "r_multiple": "-1.2", "outcome": "loss",
                "session_phase": "DISTRIBUTION", "killzone_window": "0900",
                "confluence_fingerprint": fp,
                "exit_reason": "stop hit", "notes": "",
            })
        return rows

    def test_returns_empty_when_no_vault(self, tmp_path):
        vp = tmp_path / "vault.csv"
        with patch("tools.vault_stats.VAULT_PATH", vp):
            result = calculate_live_stats()
        assert result == {}

    def test_building_tier_below_20(self, tmp_path):
        rows = self._make_vault_rows(10, 5)
        vp = patched_vault(tmp_path, rows)
        with patch("tools.vault_stats.VAULT_PATH", vp):
            stats = calculate_live_stats()
        s = stats["sweep_fvg_ote_kz"]
        assert s.tier == "building"
        assert s.trades == 15

    def test_early_tier_20_to_49(self, tmp_path):
        rows = self._make_vault_rows(20, 10)
        vp = patched_vault(tmp_path, rows)
        with patch("tools.vault_stats.VAULT_PATH", vp):
            stats = calculate_live_stats()
        s = stats["sweep_fvg_ote_kz"]
        assert s.tier == "early"
        assert s.trades == 30

    def test_full_tier_50_plus(self, tmp_path):
        rows = self._make_vault_rows(35, 15)
        vp = patched_vault(tmp_path, rows)
        with patch("tools.vault_stats.VAULT_PATH", vp):
            stats = calculate_live_stats()
        s = stats["sweep_fvg_ote_kz"]
        assert s.tier == "full"
        assert s.trades == 50

    def test_quarantine_triggered_below_50pct(self, tmp_path):
        rows = self._make_vault_rows(4, 6)   # 40% win rate, 10 trades
        vp = patched_vault(tmp_path, rows)
        with patch("tools.vault_stats.VAULT_PATH", vp):
            stats = calculate_live_stats()
        s = stats["sweep_fvg_ote_kz"]
        assert s.quarantine is True

    def test_quarantine_not_triggered_above_50pct(self, tmp_path):
        rows = self._make_vault_rows(6, 4)   # 60% win rate
        vp = patched_vault(tmp_path, rows)
        with patch("tools.vault_stats.VAULT_PATH", vp):
            stats = calculate_live_stats()
        s = stats["sweep_fvg_ote_kz"]
        assert s.quarantine is False

    def test_quarantine_requires_min_trades(self, tmp_path):
        rows = self._make_vault_rows(2, 3)   # 40% but only 5 trades
        vp = patched_vault(tmp_path, rows)
        with patch("tools.vault_stats.VAULT_PATH", vp):
            stats = calculate_live_stats()
        s = stats["sweep_fvg_ote_kz"]
        assert s.quarantine is False

    def test_window_limits_trades(self, tmp_path):
        rows = self._make_vault_rows(30, 20)
        vp = patched_vault(tmp_path, rows)
        with patch("tools.vault_stats.VAULT_PATH", vp):
            stats = calculate_live_stats(window=20)
        s = stats["sweep_fvg_ote_kz"]
        assert s.trades == 20

    def test_multiple_patterns_tracked_separately(self, tmp_path):
        rows = self._make_vault_rows(10, 0, fp="FP_A") + \
               self._make_vault_rows(5,  5, fp="FP_B")
        vp = patched_vault(tmp_path, rows)
        with patch("tools.vault_stats.VAULT_PATH", vp):
            stats = calculate_live_stats()
        assert "FP_A" in stats
        assert "FP_B" in stats
        assert stats["FP_A"].trades == 10
        assert stats["FP_B"].trades == 10

    def test_overall_stats_aggregates_all(self, tmp_path):
        rows = self._make_vault_rows(6, 4)
        vp = patched_vault(tmp_path, rows)
        with patch("tools.vault_stats.VAULT_PATH", vp):
            overall = get_overall_stats()
        assert overall.total_trades == 10
        assert overall.wins  == 6
        assert overall.losses == 4
        assert abs(overall.win_rate - 0.6) < 0.001

    def test_overall_empty_vault(self, tmp_path):
        vp = tmp_path / "vault.csv"
        with patch("tools.vault_stats.VAULT_PATH", vp):
            overall = get_overall_stats()
        assert overall.total_trades == 0
        assert overall.win_rate is None


# ── get_beta_language ─────────────────────────────────────────────────

class TestBetaLanguage:

    def _stats_for(self, n_wins, n_losses, fp="test_fp", tmp_path=None):
        rows = []
        for i in range(n_wins):
            rows.append({
                "id": f"W{i}", "date": "2026-04-29", "symbol": "MNQ",
                "direction": "long", "grade": "A",
                "entry_price": "21000", "stop_loss": "20950", "exit_price": "21100",
                "r_multiple": "2.0", "outcome": "win",
                "session_phase": "DISTRIBUTION", "killzone_window": "",
                "confluence_fingerprint": fp, "exit_reason": "target", "notes": "",
            })
        for i in range(n_losses):
            rows.append({
                "id": f"L{i}", "date": "2026-04-29", "symbol": "MNQ",
                "direction": "long", "grade": "A",
                "entry_price": "21000", "stop_loss": "20950", "exit_price": "20940",
                "r_multiple": "-1.0", "outcome": "loss",
                "session_phase": "DISTRIBUTION", "killzone_window": "",
                "confluence_fingerprint": fp, "exit_reason": "stop", "notes": "",
            })
        return rows

    def test_building_language_no_win_rate(self, tmp_path):
        rows = self._stats_for(5, 3, fp="FP_X")
        vp = patched_vault(tmp_path, rows)
        with patch("tools.vault_stats.VAULT_PATH", vp):
            lang = get_beta_language("FP_X")
        # Must not cite an actual percentage win rate
        assert "%" not in lang
        assert "building" in lang.lower()

    def test_early_language_with_caution(self, tmp_path):
        rows = self._stats_for(15, 10, fp="FP_Y")
        vp = patched_vault(tmp_path, rows)
        with patch("tools.vault_stats.VAULT_PATH", vp):
            lang = get_beta_language("FP_Y")
        assert "early" in lang.lower()

    def test_full_confidence_language(self, tmp_path):
        rows = self._stats_for(35, 15, fp="FP_Z")
        vp = patched_vault(tmp_path, rows)
        with patch("tools.vault_stats.VAULT_PATH", vp):
            lang = get_beta_language("FP_Z")
        assert "confirmed" in lang.lower()

    def test_quarantine_language_flagged_immediately(self, tmp_path):
        rows = self._stats_for(3, 7, fp="BAD_FP")   # 30%, 10 trades
        vp = patched_vault(tmp_path, rows)
        with patch("tools.vault_stats.VAULT_PATH", vp):
            lang = get_beta_language("BAD_FP")
        assert "quarantine" in lang.lower()

    def test_unknown_fingerprint(self, tmp_path):
        vp = tmp_path / "vault.csv"
        with patch("tools.vault_stats.VAULT_PATH", vp):
            lang = get_beta_language("NONEXISTENT")
        assert "no vault data" in lang.lower()
