from __future__ import annotations
import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest
from datetime import datetime

from agents.trigger_engine import TriggerEngine, TriggerType, CLAUDE_TRIGGERS, LOCAL_TRIGGERS


# ── Helpers ───────────────────────────────────────────────────────────

def base_snapshot(**overrides) -> dict:
    snap = {
        "timestamp":       "2026-04-29T19:00:00-04:00",
        "price":           21000.0,
        "direction":       "none",
        "phase":           "ACCUMULATION",
        "killzone_window": None,
        "is_killzone":     False,
        "amd_8_candle":    {},
        "swing_highs":     [],
        "swing_lows":      [],
        "displacement":    {"detected": False},
        "liquidity_levels": {},
        "sweep_log":       [],
        "fvgs_15m":        [],
        "fvgs_4h":         [],
        "ote_levels":      None,
        "stdev_levels":    None,
        "confluence": {
            "score": 0, "grade": "C",
            "fingerprint": "no_confluence",
            "ote": False,
        },
        "risk":         {"available": False},
        "tradeable":    False,
        "active_setup": None,
        "agent_context": "",
    }
    snap.update(overrides)
    return snap


def grade_a_setup(setup_id: str = "setup-001") -> dict:
    return {
        "id":           setup_id,
        "grade":        "A",
        "score":        80,
        "direction":    "bear",
        "stop_loss":    21200.0,
        "primary_target": 20700.0,
        "invalidated":  False,
    }


# ── Trigger type routing ──────────────────────────────────────────────

def test_claude_triggers_set():
    assert TriggerType.SETUP_FORMED     in CLAUDE_TRIGGERS
    assert TriggerType.OTE_ENTERED      in CLAUDE_TRIGGERS
    assert TriggerType.STDEV_REACHED    in CLAUDE_TRIGGERS
    assert TriggerType.SETUP_INVALIDATED in CLAUDE_TRIGGERS
    assert TriggerType.MANUAL_PROMPT    in CLAUDE_TRIGGERS
    assert TriggerType.NIGHTLY_SYNC     in CLAUDE_TRIGGERS


def test_local_triggers_set():
    assert TriggerType.SESSION_OPEN   in LOCAL_TRIGGERS
    assert TriggerType.KILLZONE_WINDOW in LOCAL_TRIGGERS


# ── No-op on quiet candle ─────────────────────────────────────────────

def test_quiet_candle_returns_empty():
    te = TriggerEngine()
    # Feed one snapshot to prime _last_snapshot
    te.evaluate(base_snapshot(phase="DISTRIBUTION"))
    # Feed another identical snapshot — nothing should change
    result = te.evaluate(base_snapshot(phase="DISTRIBUTION"))
    assert result == []


# ── Session open ──────────────────────────────────────────────────────

def test_session_open_fires_on_accumulation_new_date():
    te = TriggerEngine()
    snap = base_snapshot(phase="ACCUMULATION", timestamp="2026-04-29T19:00:00-04:00")
    triggers = te.evaluate(snap)
    session_triggers = [t for t in triggers if t.type == TriggerType.SESSION_OPEN]
    assert len(session_triggers) == 1


def test_session_open_does_not_refire_same_date():
    te = TriggerEngine()
    snap = base_snapshot(phase="ACCUMULATION", timestamp="2026-04-29T19:00:00-04:00")
    te.evaluate(snap)
    # Second evaluation on same date — should not fire SESSION_OPEN again
    result = te.evaluate(snap)
    session_triggers = [t for t in result if t.type == TriggerType.SESSION_OPEN]
    assert len(session_triggers) == 0


def test_session_open_uses_local_model():
    te = TriggerEngine()
    snap = base_snapshot(phase="ACCUMULATION", timestamp="2026-04-29T19:00:00-04:00")
    triggers = te.evaluate(snap)
    for t in triggers:
        if t.type == TriggerType.SESSION_OPEN:
            assert t.use_claude is False


# ── Killzone window ───────────────────────────────────────────────────

def test_killzone_fires_on_window_change():
    te = TriggerEngine()
    te.evaluate(base_snapshot(phase="DISTRIBUTION", killzone_window=None))
    result = te.evaluate(base_snapshot(phase="DISTRIBUTION", killzone_window="0800"))
    kz_triggers = [t for t in result if t.type == TriggerType.KILLZONE_WINDOW]
    assert len(kz_triggers) == 1
    assert kz_triggers[0].payload["window"] == "0800"


def test_killzone_does_not_refire_same_window():
    te = TriggerEngine()
    te.evaluate(base_snapshot(phase="DISTRIBUTION", killzone_window=None))
    te.evaluate(base_snapshot(phase="DISTRIBUTION", killzone_window="0800"))
    result = te.evaluate(base_snapshot(phase="DISTRIBUTION", killzone_window="0800"))
    kz_triggers = [t for t in result if t.type == TriggerType.KILLZONE_WINDOW]
    assert len(kz_triggers) == 0


def test_killzone_fires_for_each_new_window():
    te = TriggerEngine()
    te.evaluate(base_snapshot(phase="DISTRIBUTION", killzone_window=None))
    te.evaluate(base_snapshot(phase="DISTRIBUTION", killzone_window="0800"))
    result = te.evaluate(base_snapshot(phase="DISTRIBUTION", killzone_window="0830"))
    kz_triggers = [t for t in result if t.type == TriggerType.KILLZONE_WINDOW]
    assert len(kz_triggers) == 1
    assert kz_triggers[0].payload["window"] == "0830"


# ── Setup formed ──────────────────────────────────────────────────────

def test_setup_formed_fires_for_grade_a():
    te = TriggerEngine()
    te.evaluate(base_snapshot())
    snap = base_snapshot(active_setup=grade_a_setup(), confluence={"score": 80, "grade": "A", "ote": False})
    result = te.evaluate(snap)
    sf_triggers = [t for t in result if t.type == TriggerType.SETUP_FORMED]
    assert len(sf_triggers) == 1
    assert sf_triggers[0].grade == "A"
    assert sf_triggers[0].use_claude is True


def test_setup_formed_fires_for_grade_b():
    te = TriggerEngine()
    te.evaluate(base_snapshot())
    setup = grade_a_setup()
    setup["grade"] = "B"
    snap = base_snapshot(active_setup=setup, confluence={"score": 55, "grade": "B", "ote": False})
    result = te.evaluate(snap)
    sf_triggers = [t for t in result if t.type == TriggerType.SETUP_FORMED]
    assert len(sf_triggers) == 1
    assert sf_triggers[0].grade == "B"


def test_setup_formed_does_not_fire_for_grade_c():
    te = TriggerEngine()
    te.evaluate(base_snapshot())
    setup = grade_a_setup()
    setup["grade"] = "C"
    snap = base_snapshot(active_setup=setup, confluence={"score": 30, "grade": "C", "ote": False})
    result = te.evaluate(snap)
    sf_triggers = [t for t in result if t.type == TriggerType.SETUP_FORMED]
    assert len(sf_triggers) == 0


def test_setup_formed_does_not_refire_same_setup():
    te = TriggerEngine()
    te.evaluate(base_snapshot())
    setup = grade_a_setup("setup-unique")
    snap = base_snapshot(active_setup=setup, confluence={"score": 80, "grade": "A", "ote": False})
    te.evaluate(snap)
    result = te.evaluate(snap)   # same setup, same id
    sf_triggers = [t for t in result if t.type == TriggerType.SETUP_FORMED]
    assert len(sf_triggers) == 0


def test_setup_formed_fires_for_new_setup_id():
    te = TriggerEngine()
    te.evaluate(base_snapshot())
    snap1 = base_snapshot(active_setup=grade_a_setup("setup-001"), confluence={"score": 80, "grade": "A", "ote": False})
    te.evaluate(snap1)
    snap2 = base_snapshot(active_setup=grade_a_setup("setup-002"), confluence={"score": 80, "grade": "A", "ote": False})
    result = te.evaluate(snap2)
    sf_triggers = [t for t in result if t.type == TriggerType.SETUP_FORMED]
    assert len(sf_triggers) == 1


def test_setup_formed_skips_invalidated():
    te = TriggerEngine()
    te.evaluate(base_snapshot())
    setup = grade_a_setup()
    setup["invalidated"] = True
    snap = base_snapshot(active_setup=setup, confluence={"score": 80, "grade": "A", "ote": False})
    result = te.evaluate(snap)
    sf_triggers = [t for t in result if t.type == TriggerType.SETUP_FORMED]
    assert len(sf_triggers) == 0


# ── OTE entered ───────────────────────────────────────────────────────

def test_ote_entered_fires_when_price_enters_zone():
    te = TriggerEngine()
    setup = grade_a_setup()
    # Prime: OTE not hit
    te.evaluate(base_snapshot(active_setup=setup, confluence={"score": 80, "grade": "A", "ote": False}))
    # Now OTE hit
    result = te.evaluate(base_snapshot(active_setup=setup, confluence={"score": 85, "grade": "A", "ote": True}))
    ote_triggers = [t for t in result if t.type == TriggerType.OTE_ENTERED]
    assert len(ote_triggers) == 1
    assert ote_triggers[0].use_claude is True


def test_ote_entered_does_not_refire():
    te = TriggerEngine()
    setup = grade_a_setup()
    te.evaluate(base_snapshot(active_setup=setup, confluence={"score": 80, "grade": "A", "ote": False}))
    te.evaluate(base_snapshot(active_setup=setup, confluence={"score": 85, "grade": "A", "ote": True}))
    result = te.evaluate(base_snapshot(active_setup=setup, confluence={"score": 85, "grade": "A", "ote": True}))
    ote_triggers = [t for t in result if t.type == TriggerType.OTE_ENTERED]
    assert len(ote_triggers) == 0


# ── STDEV reached ─────────────────────────────────────────────────────

def test_stdev_reached_fires_bear_when_price_at_target():
    te = TriggerEngine()
    setup = grade_a_setup()
    stdev = {"minus_1": 20900, "minus_2": 20700, "minus_2_5": 20600, "minus_4": 20300}
    te.evaluate(base_snapshot(active_setup=setup, direction="bear",
                               stdev_levels=stdev, price=21000.0))
    # Price drops to -2 level
    result = te.evaluate(base_snapshot(active_setup=setup, direction="bear",
                                        stdev_levels=stdev, price=20700.0))
    st_triggers = [t for t in result if t.type == TriggerType.STDEV_REACHED]
    assert len(st_triggers) == 1


def test_stdev_reached_does_not_refire():
    te = TriggerEngine()
    setup = grade_a_setup()
    stdev = {"minus_1": 20900, "minus_2": 20700, "minus_2_5": 20600, "minus_4": 20300}
    te.evaluate(base_snapshot(active_setup=setup, direction="bear",
                               stdev_levels=stdev, price=21000.0))
    te.evaluate(base_snapshot(active_setup=setup, direction="bear",
                               stdev_levels=stdev, price=20700.0))
    result = te.evaluate(base_snapshot(active_setup=setup, direction="bear",
                                        stdev_levels=stdev, price=20650.0))
    st_triggers = [t for t in result if t.type == TriggerType.STDEV_REACHED]
    assert len(st_triggers) == 0


# ── Setup invalidated ─────────────────────────────────────────────────

def test_setup_invalidated_fires_when_setup_flips():
    te = TriggerEngine()
    setup = grade_a_setup()
    te.evaluate(base_snapshot(active_setup=setup))
    invalidated = {**setup, "invalidated": True, "invalidation_reason": "stop hit"}
    result = te.evaluate(base_snapshot(active_setup=invalidated))
    inv_triggers = [t for t in result if t.type == TriggerType.SETUP_INVALIDATED]
    assert len(inv_triggers) == 1
    assert inv_triggers[0].use_claude is True


def test_setup_invalidated_does_not_refire():
    te = TriggerEngine()
    setup = grade_a_setup()
    te.evaluate(base_snapshot(active_setup=setup))
    invalidated = {**setup, "invalidated": True, "invalidation_reason": "stop hit"}
    te.evaluate(base_snapshot(active_setup=invalidated))
    result = te.evaluate(base_snapshot(active_setup=invalidated))
    inv_triggers = [t for t in result if t.type == TriggerType.SETUP_INVALIDATED]
    assert len(inv_triggers) == 0


# ── Manual prompt ─────────────────────────────────────────────────────

def test_fire_manual_returns_trigger():
    te = TriggerEngine()
    snap = base_snapshot()
    trigger = te.fire_manual("What is the current bias?", snap)
    assert trigger.type == TriggerType.MANUAL_PROMPT
    assert trigger.use_claude is True
    assert trigger.payload["user_message"] == "What is the current bias?"


# ── Callback ──────────────────────────────────────────────────────────

def test_callback_fires_on_trigger():
    te = TriggerEngine()
    fired = []
    te.register_callback(lambda t: fired.append(t.type))
    te.evaluate(base_snapshot(phase="ACCUMULATION", timestamp="2026-04-29T19:00:00-04:00"))
    assert TriggerType.SESSION_OPEN in fired


# ── Full session sequence ─────────────────────────────────────────────

def test_full_session_no_duplicates():
    """
    Simulate: session open → killzone → setup → OTE → STDEV → invalidated
    Each event fires exactly once.
    """
    te = TriggerEngine()
    fired_types = []

    def record(t):
        fired_types.append(t.type)

    te.register_callback(record)

    setup = grade_a_setup()
    stdev = {"minus_1": 20900, "minus_2": 20700, "minus_2_5": 20600, "minus_4": 20300}

    # 1. Session open
    te.evaluate(base_snapshot(phase="ACCUMULATION", timestamp="2026-04-29T19:00:00-04:00"))

    # 2. Killzone
    te.evaluate(base_snapshot(phase="DISTRIBUTION", killzone_window="0800"))

    # 3. Same killzone — no repeat
    te.evaluate(base_snapshot(phase="DISTRIBUTION", killzone_window="0800"))

    # 4. Setup formed
    te.evaluate(base_snapshot(active_setup=setup, confluence={"score": 80, "grade": "A", "ote": False}))

    # 5. Same setup — no repeat
    te.evaluate(base_snapshot(active_setup=setup, confluence={"score": 80, "grade": "A", "ote": False}))

    # 6. OTE entered
    te.evaluate(base_snapshot(active_setup=setup, confluence={"score": 85, "grade": "A", "ote": True}))

    # 7. STDEV reached
    te.evaluate(base_snapshot(active_setup=setup, direction="bear",
                               stdev_levels=stdev, price=20700.0,
                               confluence={"score": 85, "grade": "A", "ote": True}))

    # 8. Invalidated
    inv = {**setup, "invalidated": True, "invalidation_reason": "stop hit"}
    te.evaluate(base_snapshot(active_setup=inv))

    # Verify each type fires exactly once
    assert fired_types.count(TriggerType.SESSION_OPEN)      == 1
    assert fired_types.count(TriggerType.KILLZONE_WINDOW)   == 1
    assert fired_types.count(TriggerType.SETUP_FORMED)      == 1
    assert fired_types.count(TriggerType.OTE_ENTERED)       == 1
    assert fired_types.count(TriggerType.STDEV_REACHED)     == 1
    assert fired_types.count(TriggerType.SETUP_INVALIDATED) == 1

    total = len(fired_types)
    assert total <= 10, f"Too many API triggers: {total}"
