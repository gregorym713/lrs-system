from __future__ import annotations
import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import json
import tempfile
import pytest
from pathlib import Path
from unittest.mock import patch

from agents.session_context import SessionContext


def test_build_returns_string():
    ctx = SessionContext()
    result = ctx.build()
    assert isinstance(result, str)
    assert len(result) > 0


def test_build_caches_result():
    ctx = SessionContext()
    first  = ctx.build()
    second = ctx.build()
    assert first is second  # same object — not rebuilt


def test_build_force_rebuilds():
    ctx = SessionContext()
    first  = ctx.build()
    second = ctx.build(force=True)
    # Should be equal content but rebuilt (new string object)
    assert first == second


def test_get_builds_if_empty():
    ctx = SessionContext()
    result = ctx.get()
    assert len(result) > 0


def test_get_returns_cached():
    ctx = SessionContext()
    ctx.build()
    cached = ctx._context
    assert ctx.get() == cached


def test_context_contains_memory_placeholder():
    ctx = SessionContext()
    result = ctx.build()
    # Either the real file content (contains Identity/session data) or the placeholder
    assert any(phrase in result for phrase in [
        "PERSISTENT MEMORY", "LRS PERSISTENT", "Identity", "first session", "PERSISTENT_MEMORY"
    ])


def test_context_contains_constraints_placeholder():
    ctx = SessionContext()
    result = ctx.build()
    assert "CONSTRAINT" in result or "LRS_SYSTEM_CONSTRAINTS" in result or "first session" in result


def test_context_contains_carry_phrase():
    ctx = SessionContext()
    result = ctx.build()
    assert "You carry it" in result or "carry" in result


def test_session_date_set_after_build():
    ctx = SessionContext()
    ctx.build()
    assert ctx._session_date is not None


def test_brain_summary_no_brain_file():
    ctx = SessionContext()
    # Point to a temp dir with no brain.json
    import agents.session_context as sc_module
    original = sc_module.BASE_DIR
    with tempfile.TemporaryDirectory() as tmpdir:
        sc_module.BASE_DIR = Path(tmpdir)
        result = ctx._read_brain_summary()
    sc_module.BASE_DIR = original
    assert "First session" in result or "no historical" in result


def test_brain_summary_reads_patterns():
    ctx = SessionContext()
    import agents.session_context as sc_module
    original = sc_module.BASE_DIR

    brain = {
        "session_count": 5,
        "pattern_memory": {
            "strongest_confluences": [
                {"pattern": "liq_sweep_15m_fvg", "win_rate": 0.71, "trades": 34}
            ]
        },
        "edge_decay_monitoring": {
            "flagged_patterns": []
        }
    }
    with tempfile.TemporaryDirectory() as tmpdir:
        sc_module.BASE_DIR = Path(tmpdir)
        Path(tmpdir, "brain.json").write_text(json.dumps(brain))
        result = ctx._read_brain_summary()

    sc_module.BASE_DIR = original
    assert "71.0%" in result or "0.71" in result or "71" in result
    assert "34" in result
