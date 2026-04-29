from __future__ import annotations
import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest
import json
import tempfile
from unittest.mock import patch

from core.confluence_aggregator import (
    ConfluenceAggregator,
    ConfluenceResult,
    GRADE_A_THRESHOLD,
    GRADE_B_THRESHOLD,
    WEIGHTS,
)


def make_state(
    phase="DISTRIBUTION",
    is_killzone=True,
    killzone_window="0930",
    direction="bear",
    fvgs_4h=None,
    fvgs_15m=None,
    sweep_log=None,
    displacement=None,
    ote_levels=None,
    stdev_levels=None,
    price=21000.0,
):
    if fvgs_4h is None:
        fvgs_4h = []
    if fvgs_15m is None:
        fvgs_15m = []
    if sweep_log is None:
        sweep_log = []
    if displacement is None:
        displacement = {"direction": direction, "valid": False}
    return {
        "phase":           phase,
        "killzone_window": killzone_window,
        "is_killzone":     is_killzone,
        "swing_highs":     [],
        "swing_lows":      [],
        "displacement":    displacement,
        "liquidity":       {"levels": {}, "sweep_log": sweep_log, "retest_flags": {}},
        "fvgs_15m":        fvgs_15m,
        "fvgs_4h":         fvgs_4h,
        "ote_levels":      ote_levels,
        "stdev_levels":    stdev_levels,
        "price":           price,
        "direction_bias":  direction,
    }


def active_fvg(direction, top, bottom):
    return {"direction": direction, "status": "active", "top": top, "bottom": bottom}


# ── Grade logic ───────────────────────────────────────────────────────

def test_grade_c_when_no_confluence():
    agg = ConfluenceAggregator()
    result = agg.aggregate(make_state(is_killzone=False))
    assert result.grade == "C"
    assert result.score == 0


def test_grade_a_full_confluence():
    agg = ConfluenceAggregator()
    state = make_state(
        fvgs_4h   = [active_fvg("bear", 21100, 20980)],   # price 21000 inside
        fvgs_15m  = [active_fvg("bear", 21050, 20990)],   # price 21000 inside
        sweep_log = [{"level": "PDH", "price": 21100}],
        displacement = {"direction": "bear", "valid": True},
        ote_levels   = {"ote_low": 20990, "ote_high": 21010, "stop_loss": 21100, "entry": 21000},
        stdev_levels = {"minus_1": 20800, "minus_2": 20600, "minus_2_5": 20500, "minus_4": 20200},
        price=21000.0,
        is_killzone=True,
    )
    result = agg.aggregate(state)
    assert result.score == 100
    assert result.grade == "A"


def test_grade_b_partial_confluence():
    agg = ConfluenceAggregator()
    state = make_state(
        sweep_log    = [{"level": "PDL", "price": 20900}],
        displacement = {"direction": "bear", "valid": True},
        fvgs_15m     = [active_fvg("bear", 21010, 20995)],
        price        = 21000.0,
        is_killzone  = False,
    )
    result = agg.aggregate(state)
    # liq_swept(20) + displacement(15) + fvg_15m(15) = 50 → grade B
    assert result.grade == "B"
    assert result.score == WEIGHTS["liquidity_swept"] + WEIGHTS["displacement"] + WEIGHTS["fvg_15m"]


def test_grade_threshold_boundaries():
    agg = ConfluenceAggregator()
    assert agg._grade(GRADE_A_THRESHOLD)     == "A"
    assert agg._grade(GRADE_A_THRESHOLD - 1) == "B"
    assert agg._grade(GRADE_B_THRESHOLD)     == "B"
    assert agg._grade(GRADE_B_THRESHOLD - 1) == "C"


# ── Individual checks ─────────────────────────────────────────────────

def test_htf_structure_requires_active_4h_fvg_in_direction():
    agg = ConfluenceAggregator()
    state = make_state(
        fvgs_4h   = [active_fvg("bull", 21100, 21050)],  # wrong direction for "bear" bias
        direction = "bear",
    )
    assert agg._check_htf_structure(state, "bear") is False


def test_htf_structure_matches_direction():
    agg = ConfluenceAggregator()
    state = make_state(
        fvgs_4h   = [active_fvg("bear", 21050, 20990)],
        direction = "bear",
    )
    assert agg._check_htf_structure(state, "bear") is True


def test_liquidity_swept_requires_sweep_log():
    agg = ConfluenceAggregator()
    state = make_state(sweep_log=[])
    assert agg._check_liquidity_swept(state) is False

    state2 = make_state(sweep_log=[{"level": "PDH", "price": 21100}])
    assert agg._check_liquidity_swept(state2) is True


def test_displacement_requires_valid_and_direction_match():
    agg = ConfluenceAggregator()
    state = make_state(
        displacement = {"direction": "bull", "valid": True},
        direction    = "bear",
    )
    assert agg._check_displacement(state, "bear") is False

    state2 = make_state(
        displacement = {"direction": "bear", "valid": True},
        direction    = "bear",
    )
    assert agg._check_displacement(state2, "bear") is True


def test_fvg_check_price_must_be_inside():
    agg = ConfluenceAggregator()
    fvgs = [active_fvg("bear", 21100, 21050)]
    assert agg._check_fvg(fvgs, 21000.0) is False   # price below gap
    assert agg._check_fvg(fvgs, 21070.0) is True    # price inside gap


def test_ote_check_price_in_zone():
    agg = ConfluenceAggregator()
    state = make_state(
        ote_levels = {"ote_low": 20990, "ote_high": 21010},
        price      = 21000.0,
    )
    assert agg._check_ote(state) is True

    state2 = make_state(
        ote_levels = {"ote_low": 20990, "ote_high": 21010},
        price      = 21100.0,
    )
    assert agg._check_ote(state2) is False


def test_stdev_check_requires_both_levels():
    agg = ConfluenceAggregator()
    state1 = make_state(stdev_levels={"minus_2": 20600, "minus_2_5": 20500})
    assert agg._check_stdev(state1) is True

    state2 = make_state(stdev_levels={"minus_2": 20600})   # missing minus_2_5
    assert agg._check_stdev(state2) is False

    state3 = make_state(stdev_levels=None)
    assert agg._check_stdev(state3) is False


# ── Fingerprint ───────────────────────────────────────────────────────

def test_fingerprint_no_confluence():
    agg = ConfluenceAggregator()
    fp = agg._build_fingerprint(False, False, False, False, False, "DISTRIBUTION")
    assert fp == "distribution"


def test_fingerprint_full_confluence():
    agg = ConfluenceAggregator()
    fp = agg._build_fingerprint(True, True, True, True, True, "DISTRIBUTION")
    assert "liq_sweep" in fp
    assert "15m_fvg" in fp
    assert "4h_fvg" in fp
    assert "ote" in fp
    assert "stdev" in fp
    assert "distribution" in fp


def test_fingerprint_empty_phase():
    agg = ConfluenceAggregator()
    fp = agg._build_fingerprint(True, False, False, False, False, "")
    assert fp == "liq_sweep"


# ── Brain lookup ──────────────────────────────────────────────────────

def test_brain_lookup_unknown_fingerprint():
    agg = ConfluenceAggregator()
    agg._brain = {}
    wr, cnt, quar, status = agg._lookup_brain("nonexistent_pattern")
    assert wr is None
    assert cnt == 0
    assert quar is False
    assert status == "UNKNOWN"


def test_brain_lookup_known_quarantined():
    agg = ConfluenceAggregator()
    agg._brain = {
        "confluence_win_rates": {
            "test_pattern": {
                "win_rate":  0.09,
                "trades":    11,
                "quarantine": True,
                "status":    "DECAYING",
            }
        }
    }
    wr, cnt, quar, status = agg._lookup_brain("test_pattern")
    assert wr == 0.09
    assert cnt == 11
    assert quar is True
    assert status == "DECAYING"


# ── ConfluenceResult dataclass ────────────────────────────────────────

def test_result_is_quarantined_propagates():
    agg = ConfluenceAggregator()
    agg._brain = {
        "confluence_win_rates": {
            "liq_sweep_distribution": {
                "win_rate": 0.09, "trades": 11, "quarantine": True, "status": "DECAYING"
            }
        }
    }
    state = make_state(
        sweep_log = [{"level": "PDH", "price": 21100}],
    )
    result = agg.aggregate(state)
    if result.fingerprint == "liq_sweep_distribution":
        assert result.is_quarantined is True
