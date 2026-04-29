from __future__ import annotations
import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest
from core.swing_detector import SwingDetector, SwingPoint, DisplacementLeg, MIN_BODY_PCT


def make_candle(open_, high, low, close, ts=0):
    return {"open": open_, "high": high, "low": low, "close": close, "timestamp": ts}


# ── Swing high detection ──────────────────────────────────────────────

def test_detects_swing_high():
    candles = [
        make_candle(100, 105, 99, 104),
        make_candle(104, 112, 103, 111),  # swing high
        make_candle(111, 108, 106, 107),
    ]
    sd = SwingDetector()
    result = sd.update(candles)
    highs = result["swing_highs"]
    assert len(highs) == 1
    assert highs[0].price == 112


def test_detects_swing_low():
    candles = [
        make_candle(100, 105, 99,  104),
        make_candle(104, 103, 90,  91),   # swing low
        make_candle(91,  100, 92,  99),
    ]
    sd = SwingDetector()
    result = sd.update(candles)
    lows = result["swing_lows"]
    assert len(lows) == 1
    assert lows[0].price == 90


def test_no_swing_on_insufficient_candles():
    sd = SwingDetector()
    result = sd.update([make_candle(100, 105, 99, 104)])
    assert result["swing_highs"] == []
    assert result["swing_lows"]  == []
    assert result["displacement"] is None


def test_no_swing_high_if_not_highest():
    candles = [
        make_candle(100, 115, 99, 114),
        make_candle(114, 112, 103, 111),  # NOT a swing high (prev higher)
        make_candle(111, 108, 106, 107),
    ]
    sd = SwingDetector()
    result = sd.update(candles)
    assert result["swing_highs"] == []


def test_swing_confirmed_status():
    candles = [
        make_candle(100, 105, 99, 104),
        make_candle(104, 112, 103, 111),
        make_candle(111, 108, 106, 107),
    ]
    sd = SwingDetector()
    result = sd.update(candles)
    assert result["swing_highs"][0].confirmed is True


def test_multiple_swings_detected():
    candles = [
        make_candle(100, 105, 99, 104),
        make_candle(104, 112, 103, 111),  # swing high
        make_candle(111, 108, 95,  96),   # swing low candidate — need next lower high
        make_candle(96,  100, 97,  99),
    ]
    sd = SwingDetector()
    result = sd.update(candles)
    # swing low at candle[2] low=95 if candle[3].low > 95
    assert any(s.price == 95 for s in result["swing_lows"])


# ── Displacement detection ────────────────────────────────────────────

def test_displacement_bull_valid():
    # First set up prior swing high so broke_swing can fire
    prior_candles = [
        make_candle(100, 105, 99, 104),
        make_candle(104, 112, 103, 111),   # creates swing high at 112
        make_candle(111, 108, 106, 107),
        make_candle(107, 116, 103, 114),   # creates swing high at 116
        make_candle(114, 113, 110, 111),
    ]
    sd = SwingDetector()
    sd.update(prior_candles)

    # Displacement candle: bull, large body, closes above prior swing high (112)
    displacement = make_candle(105, 125, 104, 123, ts=1000)
    all_candles  = prior_candles + [displacement]
    result = sd.update(all_candles)

    d = result["displacement"]
    assert d is not None
    assert d.direction == "bull"
    assert d.body_pct >= MIN_BODY_PCT
    assert d.valid is True


def test_displacement_bear_valid():
    prior_candles = [
        make_candle(110, 115, 109, 110),
        make_candle(110, 111, 100, 101),   # swing low at 100
        make_candle(101, 110, 102, 109),
        make_candle(109, 110, 98,  99),    # swing low at 98
        make_candle(99,  108, 100, 107),
    ]
    sd = SwingDetector()
    sd.update(prior_candles)

    displacement = make_candle(105, 106, 85, 87, ts=2000)  # bear, large body, closes below 98
    all_candles  = prior_candles + [displacement]
    result = sd.update(all_candles)

    d = result["displacement"]
    assert d is not None
    assert d.direction == "bear"
    assert d.valid is True


def test_displacement_invalid_small_body():
    # Candle with small body (doji-like)
    candles = [
        make_candle(100, 110, 90, 101),   # tiny body / large range → body_pct = 1/20 = 0.05
    ]
    sd = SwingDetector()
    result = sd.update(candles)
    # Not enough candles for swing detection and no prior swings → invalid
    assert result["displacement"] is None or result["displacement"].valid is False


def test_displacement_no_broke_swing():
    # Valid large body but no prior swings to break
    candles = [
        make_candle(100, 120, 99, 118),   # bull, big body, but no prior swing highs
        make_candle(118, 119, 117, 118),
    ]
    sd = SwingDetector()
    result = sd.update(candles)
    d = result["displacement"]
    # broke_swing should be False since there are no prior confirmed swings
    if d is not None:
        assert d.valid is False


def test_last_displacement_persists():
    # Need 2 swing highs confirmed before the displacement candle so that
    # _broke_prior_swing can exclude the most recent one and still find a prior to compare.
    # Sequence: two swing high peaks, then the displacement candle.
    candles = [
        make_candle(95,  100, 94,  99),
        make_candle(99,  110, 98,  108),   # swing high at 110 (confirmed by next lower)
        make_candle(108, 106, 102, 103),
        make_candle(103, 115, 102, 113),   # swing high at 115 (confirmed by next lower)
        make_candle(113, 112, 109, 110),
    ]
    sd = SwingDetector()
    sd.update(candles)

    # Displacement: bull, big body, close 123 > prior swing high 110
    disp_candle = make_candle(108, 130, 107, 127)
    sd.update(candles + [disp_candle])
    assert sd.last_displacement is not None
    assert sd.last_displacement.valid is True

    # After a boring follow-up candle, last_displacement should still be set
    boring = make_candle(127, 128, 126, 127)
    sd.update(candles + [disp_candle, boring])
    assert sd.last_displacement is not None


# ── Convenience accessors ─────────────────────────────────────────────

def test_get_most_recent_swing_high():
    candles = [
        make_candle(100, 105, 99, 104),
        make_candle(104, 112, 103, 111),
        make_candle(111, 108, 106, 107),
    ]
    sd = SwingDetector()
    sd.update(candles)
    assert sd.get_most_recent_swing_high() == 112


def test_get_most_recent_swing_low():
    candles = [
        make_candle(110, 115, 109, 110),
        make_candle(110, 111, 100, 101),
        make_candle(101, 110, 102, 109),
    ]
    sd = SwingDetector()
    sd.update(candles)
    assert sd.get_most_recent_swing_low() == 100


def test_get_swing_high_none_when_empty():
    sd = SwingDetector()
    assert sd.get_most_recent_swing_high() is None

def test_get_swing_low_none_when_empty():
    sd = SwingDetector()
    assert sd.get_most_recent_swing_low() is None


# ── to_dict ───────────────────────────────────────────────────────────

def test_to_dict_structure():
    candles = [
        make_candle(100, 105, 99, 104, ts=1000),
        make_candle(104, 112, 103, 111, ts=2000),
        make_candle(111, 108, 106, 107, ts=3000),
    ]
    sd = SwingDetector()
    sd.update(candles)
    d = sd.to_dict()
    assert "swing_highs" in d
    assert "swing_lows" in d
    assert "last_displacement" in d
    assert isinstance(d["swing_highs"], list)
    if d["swing_highs"]:
        assert "price" in d["swing_highs"][0]
        assert "timestamp" in d["swing_highs"][0]
