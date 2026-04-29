from __future__ import annotations
import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest
from unittest.mock import patch, MagicMock

from core.state_snapshot import StateSnapshot, _swing_to_dict, _displacement_to_dict, _risk_to_dict
from core.risk_calculator import RiskResult


def make_candle(open_, high, low, close, ts=0, volume=1000):
    return {"open": open_, "high": high, "low": low, "close": close,
            "timestamp": ts, "volume": volume}


# ── Helper serialisers ────────────────────────────────────────────────

def test_swing_to_dict_from_dict():
    d = {"type": "high", "price": 100.0, "timestamp": 1, "candle_index": 0, "confirmed": True}
    assert _swing_to_dict(d) == d


def test_swing_to_dict_from_dataclass():
    from core.swing_detector import SwingPoint
    sp = SwingPoint(type="high", price=100.0, timestamp=1, candle_index=0, confirmed=True)
    result = _swing_to_dict(sp)
    assert result["price"] == 100.0
    assert result["confirmed"] is True


def test_displacement_to_dict_none():
    assert _displacement_to_dict(None) == {"detected": False}


def test_displacement_to_dict_dict():
    d = {"direction": "bull", "valid": True}
    result = _displacement_to_dict(d)
    assert result["detected"] is True
    assert result["direction"] == "bull"


def test_risk_to_dict_none():
    assert _risk_to_dict(None) == {"available": False}


def test_risk_to_dict_populated():
    r = RiskResult(
        entry_price=21000, stop_price=21100, target_price=20800,
        stop_points=100, target_points=200, risk_reward=2.0,
        meets_min_rr=True, contracts_a=5, contracts_b=2,
        dollar_risk_a=1000.0, dollar_risk_b=400.0, dollar_target_a=2000.0,
        direction="bear", valid=True,
    )
    result = _risk_to_dict(r)
    assert result["available"] is True
    assert result["risk_reward"] == 2.0
    assert result["valid"] is True


# ── StateSnapshot.build() ─────────────────────────────────────────────

@pytest.fixture
def ss():
    with patch("core.state_snapshot.build_agent_context", return_value="[mocked]"):
        return StateSnapshot()


def test_build_returns_required_keys(ss):
    candle = make_candle(21000, 21050, 20980, 21020)
    snapshot = ss.build(candle, timeframe="15m", price=21020.0)

    required = [
        "timestamp", "price", "direction", "phase", "killzone_window", "is_killzone",
        "swing_highs", "swing_lows", "displacement", "liquidity_levels", "sweep_log",
        "fvgs_15m", "fvgs_4h", "ote_levels", "stdev_levels", "confluence", "risk",
        "tradeable", "agent_context",
    ]
    for key in required:
        assert key in snapshot, f"Missing key: {key}"


def test_build_price_defaults_to_candle_close(ss):
    candle = make_candle(21000, 21050, 20980, 21020)
    snapshot = ss.build(candle, timeframe="15m")
    assert snapshot["price"] == 21020


def test_build_accumulates_candles(ss):
    candle = make_candle(21000, 21050, 20980, 21020)
    ss.build(candle, timeframe="15m")
    assert len(ss._candles["15m"]) == 1
    ss.build(candle, timeframe="15m")
    assert len(ss._candles["15m"]) == 2


def test_build_different_timeframes(ss):
    candle = make_candle(21000, 21050, 20980, 21020)
    ss.build(candle, timeframe="4h")
    assert len(ss._candles["4h"]) == 1
    assert len(ss._candles["15m"]) == 0


def test_confluence_keys_present(ss):
    candle = make_candle(21000, 21050, 20980, 21020)
    snapshot = ss.build(candle, timeframe="15m")
    c = snapshot["confluence"]
    for key in ["score", "grade", "fingerprint", "htf_structure", "liquidity_swept",
                "displacement", "fvg_15m", "fvg_4h", "ote", "stdev", "killzone",
                "brain_win_rate", "brain_trade_count", "is_quarantined", "brain_status"]:
        assert key in c, f"Missing confluence key: {key}"


def test_tradeable_false_for_grade_c(ss):
    candle = make_candle(21000, 21050, 20980, 21020)
    snapshot = ss.build(candle, timeframe="15m")
    # With a single candle, no confluence → grade C → not tradeable
    assert snapshot["tradeable"] is False


def test_on_killzone_candle_delegates_to_amd(ss):
    candle = {"high": 21100, "low": 21000, "open": 21050, "close": 21050}
    ss.on_killzone_candle(candle, "0800")
    assert ss.amd._8_candle["reference_high"] == 21100


def test_confirm_distribution_delegates(ss):
    ss.confirm_distribution("bear")
    assert ss.amd._8_candle["distribution_confirmed"] is True
    assert ss.amd._8_candle["distribution_direction"] == "bear"


def test_unknown_timeframe_ignored(ss):
    candle = make_candle(21000, 21050, 20980, 21020)
    snapshot = ss.build(candle, timeframe="unknown")
    assert "phase" in snapshot  # should not crash


def test_build_with_multiple_candles_builds_swings(ss):
    # Feed enough 15m candles to trigger swing detection
    candles = [
        make_candle(100, 105, 99, 104, ts=i) for i in range(5)
    ]
    for c in candles:
        ss.build(c, timeframe="15m")
    # Just verify it doesn't error; swing detection correctness is in test_swing_detector.py
    assert isinstance(ss._candles["15m"], list)
    assert len(ss._candles["15m"]) == 5
