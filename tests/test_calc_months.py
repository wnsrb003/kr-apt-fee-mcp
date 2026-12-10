"""Month / date helpers — the window logic every fee answer depends on."""

from __future__ import annotations

from datetime import date, datetime

import pytest

from kr_apt_fee_mcp.calc import (
    days_in_month,
    month_add,
    month_first_day,
    month_last_day,
    parse_date,
    parse_month,
    recent_months,
    season_of,
)


class TestParseMonth:
    def test_plain(self):
        assert parse_month("202610") == "202610"

    def test_dash(self):
        assert parse_month("2026-10") == "202610"

    def test_dot(self):
        assert parse_month("2026.10") == "202610"

    def test_slash(self):
        with pytest.raises(ValueError):
            parse_month("2026/1")

    def test_slash_full(self):
        assert parse_month("2026/10") == "202610"

    def test_default_used_when_missing(self):
        assert parse_month(None, default="202601") == "202601"

    def test_missing_without_default_raises(self):
        with pytest.raises(ValueError, match="YYYYMM"):
            parse_month(None)

    def test_too_short_raises(self):
        with pytest.raises(ValueError):
            parse_month("20261")

    def test_month_13_raises(self):
        with pytest.raises(ValueError):
            parse_month("202613")

    def test_month_00_raises(self):
        with pytest.raises(ValueError):
            parse_month("202600")

    def test_out_of_range_year(self):
        with pytest.raises(ValueError):
            parse_month("199901")

    def test_non_numeric(self):
        with pytest.raises(ValueError):
            parse_month("2026ab")


class TestMonthAdd:
    def test_backwards_over_year(self):
        assert month_add("202601", -1) == "202512"

    def test_forwards_over_year(self):
        assert month_add("202512", 1) == "202601"

    def test_add_year(self):
        assert month_add("202601", 12) == "202701"

    def test_negative_years(self):
        assert month_add("202001", -13) == "201812"


class TestRecentMonths:
    def test_window_ends_at_anchor(self):
        assert recent_months("202610", 3) == ["202608", "202609", "202610"]

    def test_single_month(self):
        assert recent_months("202610", 1) == ["202610"]

    def test_defaults_to_previous_month(self):
        assert recent_months(None, 1, today=datetime(2026, 12, 10)) == ["202611"]

    def test_defaults_across_year_boundary(self):
        assert recent_months(None, 2, today=datetime(2026, 1, 5)) == ["202511", "202512"]

    def test_zero_count_rejected(self):
        with pytest.raises(ValueError):
            recent_months("202610", 0)

    def test_huge_count_rejected(self):
        with pytest.raises(ValueError):
            recent_months("202610", 121)

    def test_twelve_months(self):
        window = recent_months("202610", 12)
        assert window[0] == "202511" and window[-1] == "202610" and len(window) == 12


class TestCalendar:
    def test_february_leap(self):
        assert days_in_month("202402") == 29

    def test_february_common(self):
        assert days_in_month("202302") == 28

    def test_december(self):
        assert days_in_month("202612") == 31

    def test_first_and_last_day(self):
        assert month_first_day("202602") == date(2026, 2, 1)
        assert month_last_day("202602") == date(2026, 2, 28)


class TestParseDate:
    def test_iso(self):
        assert parse_date("2024-03-15") == date(2024, 3, 15)

    def test_dots(self):
        assert parse_date("2024.03.15") == date(2024, 3, 15)

    def test_compact(self):
        assert parse_date("20240315") == date(2024, 3, 15)

    def test_date_passthrough(self):
        value = date(2024, 3, 15)
        assert parse_date(value) is value

    def test_empty_is_none(self):
        assert parse_date("") is None
        assert parse_date(None) is None

    def test_bad_format_raises(self):
        with pytest.raises(ValueError, match="YYYY-MM-DD"):
            parse_date("15/03/2024")


class TestSeason:
    @pytest.mark.parametrize(
        "month,season",
        [
            ("202612", "winter"),
            ("202601", "winter"),
            ("202602", "winter"),
            ("202603", "spring"),
            ("202605", "spring"),
            ("202606", "summer"),
            ("202608", "summer"),
            ("202609", "autumn"),
            ("202611", "autumn"),
        ],
    )
    def test_season_of(self, month, season):
        assert season_of(month) == season
