import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest
from core.ote_calculator import OTECalculator


class TestOTEBullish:

    def setup_method(self):
        self.calc = OTECalculator()
        self.ote  = OTECalculator.calculate(19800.0, 20000.0, "bull")
        self.r    = 200.0  # range

    def test_equilibrium(self):
        assert self.ote["equilibrium"] == pytest.approx(20000 - 200 * 0.50)  # 19900

    def test_ote_top(self):
        assert self.ote["ote_top"] == pytest.approx(20000 - 200 * 0.62)  # 19876

    def test_ote_mid(self):
        assert self.ote["ote_mid"] == pytest.approx(20000 - 200 * 0.705)  # 19859

    def test_ote_bottom(self):
        assert self.ote["ote_bottom"] == pytest.approx(20000 - 200 * 0.79)  # 19842

    def test_stop_level(self):
        assert self.ote["stop_level"] == 19800.0  # swing low = 1.0

    def test_target(self):
        assert self.ote["target"] == 20000.0  # swing high = 0.0

    def test_ote_zone_ordering_bull(self):
        # For bull: ote_bottom < ote_mid < ote_top (descending retracements go lower)
        assert self.ote["ote_bottom"] < self.ote["ote_mid"] < self.ote["ote_top"]

    def test_price_inside_zone(self):
        # 19860 is between ote_bottom (19842) and ote_top (19876)
        assert OTECalculator.price_in_ote_zone(19860.0, self.ote)

    def test_price_above_zone(self):
        assert not OTECalculator.price_in_ote_zone(19900.0, self.ote)

    def test_price_below_zone(self):
        assert not OTECalculator.price_in_ote_zone(19830.0, self.ote)


class TestOTEBearish:

    def setup_method(self):
        self.calc = OTECalculator()
        self.ote  = OTECalculator.calculate(19800.0, 20000.0, "bear")
        self.r    = 200.0

    def test_equilibrium(self):
        assert self.ote["equilibrium"] == pytest.approx(19800 + 200 * 0.50)  # 19900

    def test_ote_top(self):
        assert self.ote["ote_top"] == pytest.approx(19800 + 200 * 0.62)  # 19924

    def test_ote_mid(self):
        assert self.ote["ote_mid"] == pytest.approx(19800 + 200 * 0.705)  # 19941

    def test_ote_bottom(self):
        assert self.ote["ote_bottom"] == pytest.approx(19800 + 200 * 0.79)  # 19958

    def test_stop_level(self):
        assert self.ote["stop_level"] == 20000.0  # swing high = 1.0

    def test_target(self):
        assert self.ote["target"] == 19800.0  # swing low = 0.0

    def test_price_inside_zone(self):
        # Bear OTE: ote_top < ote_bottom (ote_bottom = 19958, ote_top = 19924)
        # Price in zone if ote_top <= price <= ote_bottom
        assert OTECalculator.price_in_ote_zone(19940.0, self.ote)

    def test_price_below_zone(self):
        assert not OTECalculator.price_in_ote_zone(19900.0, self.ote)


class TestDisplacementDetection:

    def test_qualifies_as_displacement_bull(self):
        candle = {"open": 19800, "high": 19900, "low": 19790, "close": 19890}
        # body = 90, range = 110, ratio = 90/110 = 0.818 ≥ 0.60 ✓
        # close (19890) > last swing high (19850) ✓
        assert OTECalculator.is_displacement(candle, [19850.0], "bull")

    def test_fails_small_body(self):
        candle = {"open": 19800, "high": 19900, "low": 19790, "close": 19820}
        # body = 20, range = 110, ratio = 0.18 < 0.60 ✗
        assert not OTECalculator.is_displacement(candle, [19850.0], "bull")

    def test_fails_no_swing_break(self):
        candle = {"open": 19800, "high": 19900, "low": 19790, "close": 19890}
        # close (19890) does not exceed swing high (19900) ✗
        assert not OTECalculator.is_displacement(candle, [19900.0], "bull")

    def test_qualifies_as_displacement_bear(self):
        candle = {"open": 19900, "high": 19910, "low": 19800, "close": 19810}
        # body = 90, range = 110, ratio ≥ 0.60 ✓
        # close (19810) < last swing low (19850) ✓
        assert OTECalculator.is_displacement(candle, [19850.0], "bear")

    def test_invalid_direction(self):
        candle = {"open": 100, "high": 110, "low": 90, "close": 108}
        with pytest.raises((ValueError, KeyError)):
            OTECalculator.is_displacement(candle, [100.0], "sideways")  # type: ignore


class TestEdgeCases:

    def test_zero_range_candle(self):
        candle = {"open": 100, "high": 100, "low": 100, "close": 100}
        assert not OTECalculator.is_displacement(candle, [99.0], "bull")

    def test_invalid_direction_raises(self):
        with pytest.raises(ValueError):
            OTECalculator.calculate(100, 200, "sideways")  # type: ignore
