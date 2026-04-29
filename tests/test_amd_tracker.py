from __future__ import annotations
import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest
from datetime import datetime
from zoneinfo import ZoneInfo

from core.amd_tracker import AMDTracker

EST = ZoneInfo("America/New_York")


def dt(hour, minute=0, second=0):
    return datetime(2026, 4, 29, hour, minute, second, tzinfo=EST)


# ── Phase detection ───────────────────────────────────────────────────

def test_accumulation_after_6pm():
    t = AMDTracker()
    r = t.update(dt(19, 0))
    assert r["phase"] == "ACCUMULATION"

def test_accumulation_before_1am():
    t = AMDTracker()
    r = t.update(dt(0, 30))
    assert r["phase"] == "ACCUMULATION"

def test_manipulation_phase():
    t = AMDTracker()
    r = t.update(dt(3, 0))
    assert r["phase"] == "MANIPULATION"

def test_distribution_phase():
    t = AMDTracker()
    r = t.update(dt(10, 0))
    assert r["phase"] == "DISTRIBUTION"

def test_post_distribution_phase():
    t = AMDTracker()
    r = t.update(dt(14, 0))
    assert r["phase"] == "POST_DISTRIBUTION"

def test_pre_session_phase():
    t = AMDTracker()
    r = t.update(dt(17, 30))
    assert r["phase"] == "PRE_SESSION"

def test_exact_phase_boundary_1am():
    t = AMDTracker()
    r = t.update(dt(1, 0))
    assert r["phase"] == "MANIPULATION"

def test_exact_phase_boundary_7am():
    t = AMDTracker()
    r = t.update(dt(7, 0))
    assert r["phase"] == "DISTRIBUTION"

def test_exact_phase_boundary_13h():
    t = AMDTracker()
    r = t.update(dt(13, 0))
    assert r["phase"] == "POST_DISTRIBUTION"


# ── Killzone detection ────────────────────────────────────────────────

def test_killzone_0800():
    t = AMDTracker()
    r = t.update(dt(8, 15))
    assert r["killzone_window"] == "0800"
    assert r["is_killzone"] is True

def test_killzone_0830():
    t = AMDTracker()
    r = t.update(dt(8, 45))
    assert r["killzone_window"] == "0830"

def test_killzone_0900():
    t = AMDTracker()
    r = t.update(dt(9, 15))
    assert r["killzone_window"] == "0900"

def test_killzone_0930():
    t = AMDTracker()
    r = t.update(dt(11, 0))
    assert r["killzone_window"] == "0930"

def test_no_killzone_outside_distribution():
    t = AMDTracker()
    r = t.update(dt(3, 0))   # MANIPULATION phase
    assert r["is_killzone"] is False
    assert r["killzone_window"] is None

def test_no_killzone_between_windows():
    t = AMDTracker()
    # No explicit gap in windows: 0930 covers up to 12:59:59, then nothing until 13:00 (POST_DIST)
    r = t.update(dt(13, 30))  # POST_DISTRIBUTION, no killzone
    assert r["is_killzone"] is False


# ── 8-candle logic ────────────────────────────────────────────────────

def make_candle(high, low):
    return {"open": (high + low) / 2, "high": high, "low": low, "close": (high + low) / 2}

def test_8_candle_sets_reference_at_0800():
    t = AMDTracker()
    t.update_8_candle(make_candle(21100, 21000), "0800")
    assert t._8_candle["reference_high"] == 21100
    assert t._8_candle["reference_low"]  == 21000
    assert t._8_candle["next_window"]    == "0830"

def test_8_candle_0830_sweep_high_sets_manipulation():
    t = AMDTracker()
    t.update_8_candle(make_candle(21100, 21000), "0800")
    t.update_8_candle(make_candle(21150, 21010), "0830")  # swept high only (low 21010 > ref_low 21000)
    assert t._8_candle["manipulation_side"]     == "high"
    assert t._8_candle["distribution_expected"] == "low"
    assert t._8_candle["manipulation_candle"]   == "0830"

def test_8_candle_0830_sweep_low_sets_manipulation():
    t = AMDTracker()
    t.update_8_candle(make_candle(21100, 21000), "0800")
    t.update_8_candle(make_candle(21090, 20950), "0830")  # swept low only
    assert t._8_candle["manipulation_side"]     == "low"
    assert t._8_candle["distribution_expected"] == "high"

def test_8_candle_0830_double_sweep():
    t = AMDTracker()
    t.update_8_candle(make_candle(21100, 21000), "0800")
    t.update_8_candle(make_candle(21200, 20900), "0830")  # swept both
    assert t._8_candle["manipulation_side"] is None
    assert t._8_candle["next_window"] == "0900_if_needed"

def test_8_candle_no_reference_skips_0830():
    t = AMDTracker()
    # No 0800 candle set — 0830 should be a no-op
    t.update_8_candle(make_candle(21150, 20950), "0830")
    assert t._8_candle["manipulation_side"] is None

def test_8_candle_cascade_to_0930():
    t = AMDTracker()
    t.update_8_candle(make_candle(21100, 21000), "0800")
    t.update_8_candle(make_candle(21090, 21010), "0830")  # no sweep
    t.update_8_candle(make_candle(21095, 21005), "0900")  # still unconfirmed
    assert t._8_candle["next_window"] == "0930_if_needed"

def test_confirm_distribution():
    t = AMDTracker()
    t.confirm_distribution("bear")
    assert t._8_candle["distribution_confirmed"] is True
    assert t._8_candle["distribution_direction"] == "bear"


# ── Daily reset ───────────────────────────────────────────────────────

def test_daily_reset_fires_once_at_6pm():
    t = AMDTracker()
    # Prime the tracker
    t.update_8_candle({"high": 21100, "low": 21000}, "0800")
    assert t._8_candle["reference_high"] == 21100

    # First 6PM update should reset
    t.update(dt(18, 0))
    assert t._8_candle["reference_high"] is None

def test_daily_reset_does_not_repeat_same_date():
    t = AMDTracker()
    t.update(dt(18, 0))
    # Manually set some data
    t._8_candle["reference_high"] = 99999
    # Same date — no second reset
    t.update(dt(18, 1))
    assert t._8_candle["reference_high"] == 99999
