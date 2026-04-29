from __future__ import annotations
import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest
from core.fvg_scanner import FVGScanner


def make_candle(open_, high, low, close, ts=1_700_000_000_000):
    return {"open": open_, "high": high, "low": low, "close": close,
            "volume": 100, "timestamp": ts}


# ──────────────────────────────────────────────────────────────────────
# Helpers that build clean, unambiguous three-candle FVG patterns
# ──────────────────────────────────────────────────────────────────────

def bull_fvg_candles(c1_low=105, c3_high=100):
    """
    Returns (c1, c2, c3) that produce a bullish FVG.
    c1.low > c3.high guaranteed. Gap zone = (c3_high, c1_low).
    c2 impulse high >> c1 and c3 so it never accidentally creates secondary gaps.
    """
    c1 = make_candle(100, 120, c1_low, 118, ts=1_000_000_000_000)
    c2 = make_candle(118, 200, 117,    195, ts=1_000_000_060_000)   # impulse far above
    c3 = make_candle(195, c3_high, 80, 85,  ts=1_000_000_120_000)
    assert c1["low"] > c3["high"], "test data invariant failed"
    return c1, c2, c3


def bear_fvg_candles(c1_high=95, c3_low=100):
    """
    Returns (c1, c2, c3) that produce a bearish FVG.
    c1.high < c3.low guaranteed. Gap zone = (c1_high, c3_low).
    c2 impulse low << c1 and c3 so it never creates secondary gaps.
    """
    c1 = make_candle(120, c1_high, 80,  82,  ts=1_000_000_000_000)
    c2 = make_candle( 82, 83,      10,  12,  ts=1_000_000_060_000)   # impulse far below
    c3 = make_candle( 12, c3_low + 20, c3_low, 15, ts=1_000_000_120_000)
    assert c1["high"] < c3["low"], "test data invariant failed"
    return c1, c2, c3


# ──────────────────────────────────────────────────────────────────────

class TestFVGDetection:

    def test_bullish_fvg_detected(self):
        """c1.low > c3.high → bull FVG detected."""
        scanner = FVGScanner()
        c1, c2, c3 = bull_fvg_candles(c1_low=105, c3_high=100)
        scanner.on_candle_close(c1, "15m")
        scanner.on_candle_close(c2, "15m")
        new = scanner.on_candle_close(c3, "15m")

        assert len(new) == 1
        fvg = new[0]
        assert fvg["direction"] == "bull"
        assert fvg["bottom"] == c3["high"]   # 100
        assert fvg["top"]    == c1["low"]    # 105
        assert fvg["status"] == "active"

    def test_bullish_fvg_midpoint(self):
        scanner = FVGScanner()
        c1, c2, c3 = bull_fvg_candles(c1_low=105, c3_high=100)
        scanner.on_candle_close(c1, "15m")
        scanner.on_candle_close(c2, "15m")
        new = scanner.on_candle_close(c3, "15m")

        assert new[0]["midpoint"] == pytest.approx((100 + 105) / 2)

    def test_bearish_fvg_detected(self):
        """c1.high < c3.low → bear FVG detected."""
        scanner = FVGScanner()
        c1, c2, c3 = bear_fvg_candles(c1_high=95, c3_low=100)
        scanner.on_candle_close(c1, "15m")
        scanner.on_candle_close(c2, "15m")
        new = scanner.on_candle_close(c3, "15m")

        assert len(new) == 1
        fvg = new[0]
        assert fvg["direction"] == "bear"
        assert fvg["bottom"] == c1["high"]   # 95
        assert fvg["top"]    == c3["low"]    # 100

    def test_no_gap_no_fvg(self):
        """Overlapping candles produce no FVG."""
        scanner = FVGScanner()
        c1 = make_candle(100, 110, 105, 108, ts=1_000_000_000_000)
        c2 = make_candle(108, 115, 106, 113, ts=1_000_000_060_000)
        c3 = make_candle(113, 120, 107, 118, ts=1_000_000_120_000)  # c3.high > c1.low
        scanner.on_candle_close(c1, "15m")
        scanner.on_candle_close(c2, "15m")
        new = scanner.on_candle_close(c3, "15m")
        assert new == []

    def test_fewer_than_3_candles_no_fvg(self):
        scanner = FVGScanner()
        c1, c2, _ = bull_fvg_candles()
        scanner.on_candle_close(c1, "15m")
        new = scanner.on_candle_close(c2, "15m")
        assert new == []

    def test_invalidation_on_close_below_bottom(self):
        """Bull FVG invalidated when candle CLOSES below bottom."""
        scanner = FVGScanner()
        c1, c2, c3 = bull_fvg_candles(c1_low=105, c3_high=100)
        scanner.on_candle_close(c1, "15m")
        scanner.on_candle_close(c2, "15m")
        scanner.on_candle_close(c3, "15m")

        # close=98 < bottom=100 → invalidated
        inv_candle = make_candle(200, 200, 95, 98, ts=1_000_000_180_000)
        scanner.on_candle_close(inv_candle, "15m")

        all_fvgs = scanner.get_all("15m")
        bull_fvg  = next(f for f in all_fvgs if f["direction"] == "bull")
        assert bull_fvg["status"] == "invalidated"

    def test_wick_does_not_invalidate_bull_fvg(self):
        """Wick through FVG bottom does not invalidate — only a close does."""
        scanner = FVGScanner()
        c1, c2, c3 = bull_fvg_candles(c1_low=105, c3_high=100)
        scanner.on_candle_close(c1, "15m")
        scanner.on_candle_close(c2, "15m")
        scanner.on_candle_close(c3, "15m")

        # wick goes below bottom=100, but close=200 stays well above
        # Use high >> c2.high to guarantee no secondary FVG from {c2,c3,wick}
        wick_candle = make_candle(200, 300, 95, 200, ts=1_000_000_180_000)
        scanner.on_candle_close(wick_candle, "15m")

        fvg = next(f for f in scanner.get_all("15m") if f["direction"] == "bull")
        assert fvg["status"] != "invalidated"

    def test_mitigation_on_midpoint_touch(self):
        """FVG becomes 'mitigated' when price wicks to the midpoint."""
        scanner = FVGScanner()
        c1, c2, c3 = bull_fvg_candles(c1_low=105, c3_high=100)
        scanner.on_candle_close(c1, "15m")
        scanner.on_candle_close(c2, "15m")
        new = scanner.on_candle_close(c3, "15m")

        assert new, "expected a bull FVG to be created"
        midpoint = new[0]["midpoint"]  # 102.5

        # Wick to midpoint, close above bottom; high >> c2.high avoids secondary FVG
        touch = make_candle(200, 300, midpoint - 0.25, 200, ts=1_000_000_180_000)
        scanner.on_candle_close(touch, "15m")

        fvg = next(f for f in scanner.get_all("15m") if f["direction"] == "bull")
        assert fvg["status"] == "mitigated"

    def test_mitigated_not_invalidated_until_close_breach(self):
        """A mitigated FVG stays mitigated (not invalidated) unless price closes through."""
        scanner = FVGScanner()
        c1, c2, c3 = bull_fvg_candles(c1_low=105, c3_high=100)
        scanner.on_candle_close(c1, "15m")
        scanner.on_candle_close(c2, "15m")
        scanner.on_candle_close(c3, "15m")

        # touch midpoint → mitigated
        touch = make_candle(200, 300, 101, 200, ts=1_000_000_180_000)
        scanner.on_candle_close(touch, "15m")
        fvg = next(f for f in scanner.get_all("15m") if f["direction"] == "bull")
        assert fvg["status"] == "mitigated"

        # candle above bottom → still mitigated
        above = make_candle(200, 300, 101, 200, ts=1_000_000_240_000)
        scanner.on_candle_close(above, "15m")
        fvg = next(f for f in scanner.get_all("15m") if f["direction"] == "bull")
        assert fvg["status"] == "mitigated"

    def test_bear_fvg_invalidated_on_close_above_top(self):
        """Bear FVG invalidated when candle closes ABOVE top."""
        scanner = FVGScanner()
        c1, c2, c3 = bear_fvg_candles(c1_high=95, c3_low=100)
        scanner.on_candle_close(c1, "15m")
        scanner.on_candle_close(c2, "15m")
        scanner.on_candle_close(c3, "15m")

        # close above top=100 → invalidated
        inv_candle = make_candle(5, 105, 5, 102, ts=1_000_000_180_000)
        scanner.on_candle_close(inv_candle, "15m")

        fvg = next(f for f in scanner.get_all("15m") if f["direction"] == "bear")
        assert fvg["status"] == "invalidated"


class TestFVGMultiTimeframe:

    def test_separate_buffers_per_timeframe(self):
        """FVGs on different timeframes are tracked independently."""
        scanner = FVGScanner()
        c1, c2, c3 = bull_fvg_candles()
        for c in [c1, c2, c3]:
            scanner.on_candle_close(c, "15m")
            scanner.on_candle_close(c, "4H")

        fvgs_15 = scanner.get_all("15m")
        fvgs_4h = scanner.get_all("4H")
        assert fvgs_15 is not fvgs_4h
        assert len(fvgs_15) >= 1
        assert len(fvgs_4h) >= 1

    def test_get_active_filters_invalidated(self):
        """get_active() excludes invalidated FVGs."""
        scanner = FVGScanner()
        c1, c2, c3 = bull_fvg_candles(c1_low=105, c3_high=100)
        for c in [c1, c2, c3]:
            scanner.on_candle_close(c, "15m")

        inv_candle = make_candle(200, 200, 95, 98, ts=1_000_000_180_000)
        scanner.on_candle_close(inv_candle, "15m")

        active = scanner.get_active("15m")
        assert all(f["status"] != "invalidated" for f in active)

    def test_price_inside_fvg(self):
        scanner = FVGScanner()
        c1, c2, c3 = bull_fvg_candles(c1_low=105, c3_high=100)
        for c in [c1, c2, c3]:
            scanner.on_candle_close(c, "15m")

        inside = scanner.price_inside_fvg(102.5, "15m")
        assert len(inside) >= 1

        outside = scanner.price_inside_fvg(200.0, "15m")
        assert len(outside) == 0
