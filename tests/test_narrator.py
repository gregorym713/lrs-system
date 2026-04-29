from __future__ import annotations
import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest
from datetime import datetime, timedelta
from unittest.mock import MagicMock, patch
from zoneinfo import ZoneInfo

from agents.narrator import Narrator, _SILENCE_MINUTES, _IDLE_SILENCE_MINS
from agents.local_model import LocalModel
from agents.conversation import Conversation

EST = ZoneInfo("America/New_York")


# ── Fixtures ──────────────────────────────────────────────────────────

def make_model(active: bool = True) -> MagicMock:
    model = MagicMock(spec=LocalModel)
    model.is_available.return_value = active
    model.narrate_exchange.return_value = {
        "trigger": "test",
        "alpha":   "Alpha narrates.",
        "beta":    "Beta confirms.",
        "used_claude": False,
    }
    return model


def make_narrator(active: bool = True) -> Narrator:
    return Narrator(make_model(active), Conversation())


def base_snapshot(**kwargs) -> dict:
    snap = {
        "phase":           "DISTRIBUTION",
        "killzone_window": None,
        "price":           21000.0,
        "liquidity_levels": {},
        "fvgs_15m":        [],
        "fvgs_4h":         [],
        "amd_8_candle":    {},
        "active_setup":    None,
    }
    snap.update(kwargs)
    return snap


# ── Guard conditions ──────────────────────────────────────────────────

def test_stays_silent_when_claude_active():
    n = make_narrator()
    n.set_claude_active(True)
    result = n.evaluate(base_snapshot(phase="ACCUMULATION"))
    assert result == {}


def test_stays_silent_when_grade_a_active():
    n = make_narrator()
    n.set_grade_a_active(True)
    result = n.evaluate(base_snapshot(phase="ACCUMULATION"))
    assert result == {}


def test_stays_silent_when_local_model_offline():
    n = make_narrator(active=False)
    result = n.evaluate(base_snapshot(phase="ACCUMULATION"))
    assert result == {}


def test_stays_silent_within_silence_window():
    n = make_narrator()
    # Set last narration to now — within the 5-min window
    n._last_narration = datetime.now(EST)
    n._last_phase     = "DISTRIBUTION"   # prevent phase trigger
    result = n.evaluate(base_snapshot())
    assert result == {}


# ── Phase transition ──────────────────────────────────────────────────

def test_fires_on_accumulation_phase():
    n = make_narrator()
    n._last_phase = "DISTRIBUTION"
    result = n.evaluate(base_snapshot(phase="ACCUMULATION"))
    assert result != {}
    assert result["alpha"] == "Alpha narrates."
    n._model.narrate_exchange.assert_called_once()


def test_fires_on_manipulation_phase():
    n = make_narrator()
    n._last_phase = "ACCUMULATION"
    result = n.evaluate(base_snapshot(phase="MANIPULATION"))
    assert result != {}


def test_fires_on_distribution_phase():
    n = make_narrator()
    n._last_phase = "MANIPULATION"
    result = n.evaluate(base_snapshot(phase="DISTRIBUTION"))
    assert result != {}


def test_does_not_refire_same_phase():
    n = make_narrator()
    n._last_phase = "ACCUMULATION"
    # First candle in ACCUMULATION — fires
    n.evaluate(base_snapshot(phase="ACCUMULATION"))
    # Second candle same phase — should not fire again (silence window)
    n._model.narrate_exchange.reset_mock()
    # Bypass silence window by resetting last_narration
    n._last_narration = datetime.now(EST) - timedelta(minutes=_SILENCE_MINUTES + 1)
    n.evaluate(base_snapshot(phase="ACCUMULATION"))
    # _last_phase is now ACCUMULATION, so no re-trigger
    n._model.narrate_exchange.assert_not_called()


# ── Killzone ──────────────────────────────────────────────────────────

def test_fires_on_new_killzone_window():
    n = make_narrator()
    n._last_phase = "DISTRIBUTION"   # prevent phase trigger
    result = n.evaluate(base_snapshot(phase="DISTRIBUTION", killzone_window="0800"))
    assert result != {}


def test_does_not_refire_same_killzone():
    n = make_narrator()
    n._last_phase  = "DISTRIBUTION"
    n._last_window = "0800"
    n._last_narration = datetime.now(EST) - timedelta(minutes=_SILENCE_MINUTES + 1)
    result = n.evaluate(base_snapshot(phase="DISTRIBUTION", killzone_window="0800"))
    assert result == {}


def test_fires_on_new_killzone_after_previous():
    n = make_narrator()
    n._last_phase  = "DISTRIBUTION"
    n._last_window = "0800"
    n._last_narration = datetime.now(EST) - timedelta(minutes=_SILENCE_MINUTES + 1)
    result = n.evaluate(base_snapshot(phase="DISTRIBUTION", killzone_window="0830"))
    assert result != {}


# ── Level swept ───────────────────────────────────────────────────────

def test_fires_on_first_sweep():
    n = make_narrator()
    n._last_phase = "DISTRIBUTION"
    snap = base_snapshot(
        liquidity_levels={"PDH": {"status": "swept", "price": 21100}}
    )
    result = n.evaluate(snap)
    assert result != {}
    assert "PDH" in n._swept_narrated


def test_does_not_refire_same_sweep():
    n = make_narrator()
    n._last_phase    = "DISTRIBUTION"
    n._swept_narrated = {"PDH"}
    n._last_narration = datetime.now(EST) - timedelta(minutes=_SILENCE_MINUTES + 1)
    snap = base_snapshot(
        liquidity_levels={"PDH": {"status": "swept", "price": 21100}}
    )
    result = n.evaluate(snap)
    assert result == {}


def test_fires_on_second_different_sweep():
    n = make_narrator()
    n._last_phase    = "DISTRIBUTION"
    n._swept_narrated = {"PDH"}
    n._last_narration = datetime.now(EST) - timedelta(minutes=_SILENCE_MINUTES + 1)
    snap = base_snapshot(
        liquidity_levels={
            "PDH": {"status": "swept", "price": 21100},
            "PDL": {"status": "swept", "price": 20900},
        }
    )
    result = n.evaluate(snap)
    assert result != {}
    assert "PDL" in n._swept_narrated


# ── Approaching level ─────────────────────────────────────────────────

def test_fires_when_approaching_active_level():
    n = make_narrator()
    n._last_phase = "DISTRIBUTION"
    # 1 tick away from PDL
    snap = base_snapshot(
        price=20900.25,
        liquidity_levels={"PDL": {"status": "active", "price": 20900.0}}
    )
    result = n.evaluate(snap)
    assert result != {}


def test_does_not_refire_approaching_same_level():
    n = make_narrator()
    n._last_phase    = "DISTRIBUTION"
    n._approaching   = {"approaching_PDL"}
    n._last_narration = datetime.now(EST) - timedelta(minutes=_SILENCE_MINUTES + 1)
    snap = base_snapshot(
        price=20900.25,
        liquidity_levels={"PDL": {"status": "active", "price": 20900.0}}
    )
    result = n.evaluate(snap)
    assert result == {}


def test_approaching_flag_reset_when_price_moves_away():
    n = make_narrator()
    n._approaching = {"approaching_PDL"}
    snap = base_snapshot(
        price=21050.0,
        liquidity_levels={"PDL": {"status": "active", "price": 20900.0}}
    )
    # Distance = 150 > threshold*3 (= 5*0.25*3 = 3.75) → flag should clear
    n._check_approaching_level(snap, "")
    assert "approaching_PDL" not in n._approaching


# ── Idle update ───────────────────────────────────────────────────────

def test_idle_fires_during_distribution_no_setup():
    n = make_narrator()
    n._last_phase    = "DISTRIBUTION"
    n._last_narration = datetime.now(EST) - timedelta(minutes=_IDLE_SILENCE_MINS + 1)
    snap = base_snapshot(phase="DISTRIBUTION", active_setup=None)
    result = n._check_idle(snap, "")
    assert result != {}


def test_idle_does_not_fire_with_active_setup():
    n = make_narrator()
    n._last_phase    = "DISTRIBUTION"
    n._last_narration = datetime.now(EST) - timedelta(minutes=_IDLE_SILENCE_MINS + 1)
    snap = base_snapshot(
        phase="DISTRIBUTION",
        active_setup={"id": "s1", "grade": "A", "invalidated": False}
    )
    result = n._check_idle(snap, "")
    assert result == {}


def test_idle_does_not_fire_outside_distribution():
    n = make_narrator()
    n._last_narration = datetime.now(EST) - timedelta(minutes=_IDLE_SILENCE_MINS + 1)
    result = n._check_idle(base_snapshot(phase="MANIPULATION"), "")
    assert result == {}


def test_idle_respects_30_min_window():
    n = make_narrator()
    n._last_phase    = "DISTRIBUTION"
    n._last_narration = datetime.now(EST) - timedelta(minutes=10)  # only 10 min
    result = n._check_idle(base_snapshot(phase="DISTRIBUTION"), "")
    assert result == {}


# ── Conversation recording ────────────────────────────────────────────

def test_narration_added_to_conversation():
    n = make_narrator()
    n._last_phase = "MANIPULATION"
    n.evaluate(base_snapshot(phase="ACCUMULATION"))
    assert n._conversation.message_count > 0


# ── Claude active / Grade A interplay ────────────────────────────────

def test_set_claude_active_then_clear():
    n = make_narrator()
    n.set_claude_active(True)
    assert n._claude_active is True
    n.set_claude_active(False)
    assert n._claude_active is False


def test_set_grade_a_active_then_clear():
    n = make_narrator()
    n.set_grade_a_active(True)
    assert n._active_grade_a is True
    n.set_grade_a_active(False)
    assert n._active_grade_a is False


# ── Session reset ─────────────────────────────────────────────────────

def test_reset_clears_all_state():
    n = make_narrator()
    n._last_phase     = "DISTRIBUTION"
    n._last_window    = "0800"
    n._approaching    = {"approaching_PDL"}
    n._swept_narrated = {"PDH"}
    n._claude_active  = True
    n._active_grade_a = True
    n._last_narration = datetime.now(EST)

    n.reset_session()

    assert n._last_phase     is None
    assert n._last_window    is None
    assert n._approaching    == set()
    assert n._swept_narrated == set()
    assert n._claude_active  is False
    assert n._active_grade_a is False
    assert n._last_narration is None
