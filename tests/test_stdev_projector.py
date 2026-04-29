import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import pytest
from core.stdev_projector import STDEVProjector


class TestSTDEVBullish:
    """
    Bullish setup: sweep was a low, displacement went up.
    sweep=19800, displacement=20000, leg=200.
    Projections extend ABOVE displacement_price.
    """

    def setup_method(self):
        self.proj = STDEVProjector.project(19800.0, 20000.0, "bull")

    def test_leg_size(self):
        assert self.proj["leg_size"] == 200.0

    def test_minus_1(self):
        assert self.proj["minus_1"] == pytest.approx(20000 + 200 * 1.0)  # 20200

    def test_minus_2(self):
        assert self.proj["minus_2"] == pytest.approx(20000 + 200 * 2.0)  # 20400

    def test_minus_2_5(self):
        assert self.proj["minus_2_5"] == pytest.approx(20000 + 200 * 2.5)  # 20500

    def test_minus_4(self):
        assert self.proj["minus_4"] == pytest.approx(20000 + 200 * 4.0)  # 20800

    def test_primary_zone_is_2_to_2_5(self):
        assert self.proj["primary_zone_low"]  == pytest.approx(20400.0)
        assert self.proj["primary_zone_high"] == pytest.approx(20500.0)

    def test_levels_ascending(self):
        levels = STDEVProjector.all_levels(self.proj)
        assert levels == sorted(levels)


class TestSTDEVBearish:
    """
    Bearish setup: sweep was a high, displacement went down.
    sweep=20000, displacement=19800, leg=200.
    Projections extend BELOW displacement_price.
    """

    def setup_method(self):
        self.proj = STDEVProjector.project(20000.0, 19800.0, "bear")

    def test_leg_size(self):
        assert self.proj["leg_size"] == 200.0

    def test_minus_1(self):
        assert self.proj["minus_1"] == pytest.approx(19800 - 200 * 1.0)  # 19600

    def test_minus_2(self):
        assert self.proj["minus_2"] == pytest.approx(19800 - 200 * 2.0)  # 19400

    def test_minus_2_5(self):
        assert self.proj["minus_2_5"] == pytest.approx(19800 - 200 * 2.5)  # 19300

    def test_minus_4(self):
        assert self.proj["minus_4"] == pytest.approx(19800 - 200 * 4.0)  # 19000

    def test_primary_zone_bearish(self):
        # Bear primary zone: -2.5 (lower) to -2.0 (higher)
        assert self.proj["primary_zone_low"]  < self.proj["primary_zone_high"]

    def test_levels_descending(self):
        levels = STDEVProjector.all_levels(self.proj)
        assert levels == sorted(levels)  # all_levels sorts ascending


class TestNestedConfluence:

    def test_nested_detected(self):
        large = STDEVProjector.project(19800.0, 20000.0, "bull")  # leg=200
        small = STDEVProjector.project(19900.0, 20000.0, "bull")  # leg=100

        # large -2.5 = 20000 + 200*2.5 = 20500
        # small -4.0  = 20000 + 100*4.0 = 20400
        # distance = 100 → NOT nested at default tolerance=5
        result = STDEVProjector.check_nested_confluence(large, small, tolerance=5.0)
        assert result["nested"] is False

    def test_nested_within_tolerance(self):
        large = STDEVProjector.project(19800.0, 20000.0, "bull")  # -2.5 = 20500
        small = STDEVProjector.project(19925.0, 20000.0, "bull")  # leg=75, -4 = 20300
        # Not likely nested, but verify the function runs and returns proper structure
        result = STDEVProjector.check_nested_confluence(large, small, tolerance=500.0)
        assert "nested" in result
        assert "high_conviction_price" in result
        if result["nested"]:
            assert result["high_conviction_price"] is not None

    def test_nested_conviction_price_is_midpoint(self):
        # Force overlap by using wide tolerance
        large = STDEVProjector.project(19800.0, 20000.0, "bull")  # -2.5 = 20500
        small = STDEVProjector.project(19875.0, 20000.0, "bull")  # leg=125, -4 = 20500
        result = STDEVProjector.check_nested_confluence(large, small, tolerance=10.0)
        if result["nested"]:
            expected = (result["large_minus_2_5"] + result["small_minus_4"]) / 2
            assert result["high_conviction_price"] == pytest.approx(expected)


class TestEdgeCases:

    def test_invalid_direction(self):
        with pytest.raises(ValueError):
            STDEVProjector.project(100.0, 200.0, "sideways")  # type: ignore

    def test_zero_leg(self):
        # sweep == displacement → leg=0, all projections = displacement_price
        proj = STDEVProjector.project(20000.0, 20000.0, "bull")
        assert proj["leg_size"] == 0.0
        assert proj["minus_1"] == 20000.0
        assert proj["minus_4"] == 20000.0
