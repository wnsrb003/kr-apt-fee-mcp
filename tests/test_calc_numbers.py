"""Number parsing and unit-price helpers."""

from __future__ import annotations

import pytest

from kr_apt_fee_mcp.calc import (
    mean,
    median,
    per_household,
    per_m2,
    percent_share,
    relative_index,
    round_half_up,
    safe_div,
    summarise,
    to_int,
    to_number,
)


class TestToNumber:
    def test_thousands_separator(self):
        assert to_number("1,234") == 1234.0

    def test_decimal(self):
        assert to_number("12.5") == 12.5

    def test_int(self):
        assert to_number(7) == 7.0

    def test_float(self):
        assert to_number(7.25) == 7.25

    def test_empty_is_none(self):
        """K-apt uses "" for 'not reported'; treating it as 0 would drag averages down."""
        assert to_number("") is None

    def test_dash_is_none(self):
        assert to_number("-") is None

    def test_none_is_none(self):
        assert to_number(None) is None

    def test_bool_is_none(self):
        assert to_number(True) is None

    def test_text_is_none(self):
        assert to_number("abc") is None

    def test_padded(self):
        assert to_number("  202610 ") == 202610.0


class TestToInt:
    def test_rounds(self):
        assert to_int("12.6") == 13

    def test_none(self):
        assert to_int("") is None


class TestRounding:
    def test_half_up_not_bankers(self):
        assert round_half_up(2.5) == 3
        assert round(2.5) == 2  # the builtin would say 2

    def test_half_up_one(self):
        assert round_half_up(0.5) == 1

    def test_rounds_down(self):
        assert round_half_up(2.4) == 2


class TestUnitPrices:
    def test_per_m2(self):
        assert per_m2(1_000_000, 500) == 2000.0

    def test_per_m2_one_decimal(self):
        assert per_m2(231_000_000, 70_000) == 3300.0

    def test_per_m2_zero_area(self):
        assert per_m2(1_000_000, 0) is None

    def test_per_m2_missing(self):
        assert per_m2(None, 500) is None

    def test_per_household(self):
        assert per_household(1000, 4) == 250.0

    def test_per_household_no_households(self):
        assert per_household(1000, None) is None

    def test_percent_share(self):
        assert percent_share(25, 100) == 25.0

    def test_percent_share_zero_whole(self):
        assert percent_share(25, 0) is None

    def test_safe_div(self):
        assert safe_div(10, 4) == 2.5

    def test_safe_div_zero(self):
        assert safe_div(10, 0) is None


class TestStats:
    def test_mean_skips_none(self):
        assert mean([1, None, 3]) == 2

    def test_mean_empty(self):
        assert mean([]) is None

    def test_median_odd(self):
        assert median([3, 1, 2]) == 2

    def test_median_even(self):
        assert median([4, 1, 3, 2]) == 2.5

    def test_summarise(self):
        stats = summarise([1200.4, 1300.6, None])
        assert stats["count"] == 2
        assert stats["min"] == 1200.4
        assert stats["max"] == 1300.6
        assert stats["mean"] == 1250.5

    def test_summarise_empty(self):
        assert summarise([]) == {"count": 0, "mean": None, "median": None, "min": None, "max": None}

    def test_relative_index(self):
        assert relative_index(110, 100) == 110.0

    def test_relative_index_zero_reference(self):
        assert relative_index(110, 0) is None

    @pytest.mark.parametrize("value,reference,expected", [(50, 100, 50.0), (100, 100, 100.0), (150, 100, 150.0)])
    def test_relative_index_grid(self, value, reference, expected):
        assert relative_index(value, reference) == expected
