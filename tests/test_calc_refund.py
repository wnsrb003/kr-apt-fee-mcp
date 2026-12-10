"""장기수선충당금 정산 — calendar proration, the part users check by hand."""

from __future__ import annotations

from datetime import date

import pytest

from kr_apt_fee_mcp.calc import (
    LevyChange,
    levy_per_m2_from_complex,
    monthly_levy_from_per_m2,
    prorate_levy,
    refund_by_month_count,
)


def prorate(start: str, end: str, amount: int = 30_000, changes=None):
    y1, m1, d1 = (int(part) for part in start.split("-"))
    y2, m2, d2 = (int(part) for part in end.split("-"))
    return prorate_levy(monthly_amount=amount, start=date(y1, m1, d1), end=date(y2, m2, d2), changes=changes)


class TestProration:
    def test_partial_first_month(self):
        result = prorate("2024-03-20", "2024-03-31")
        # 12 days of a 31-day month
        assert result["breakdown"][0]["days"] == 12
        assert result["total_krw"] == 11_613

    def test_full_month_is_the_full_amount(self):
        assert prorate("2024-02-01", "2024-02-29")["total_krw"] == 30_000

    def test_single_day(self):
        result = prorate("2024-01-15", "2024-01-15")
        assert result["day_count"] == 1
        assert result["total_krw"] == 968  # 30,000 / 31 = 967.7 → 968

    def test_single_day_february(self):
        result = prorate("2023-02-14", "2023-02-14")
        assert result["total_krw"] == 1_071  # 30,000 / 28 = 1,071.4

    def test_two_months(self):
        result = prorate("2024-01-15", "2024-02-10")
        assert [line["month"] for line in result["breakdown"]] == ["202401", "202402"]
        assert result["total_krw"] == 16_452 + 10_345
        assert result["day_count"] == 27

    def test_three_months_counts(self):
        result = prorate("2024-01-01", "2024-03-31")
        assert result["month_count"] == 3
        assert result["total_krw"] == 90_000

    def test_year_boundary(self):
        result = prorate("2024-12-20", "2025-01-10")
        assert [line["month"] for line in result["breakdown"]] == ["202412", "202501"]
        assert result["breakdown"][0]["days"] == 12
        assert result["breakdown"][1]["days"] == 10

    def test_end_before_start_rejected(self):
        with pytest.raises(ValueError, match="종료일"):
            prorate("2024-03-31", "2024-03-01")

    def test_negative_amount_rejected(self):
        with pytest.raises(ValueError, match="0 이상"):
            prorate("2024-01-01", "2024-01-31", amount=-1)

    def test_zero_amount(self):
        assert prorate("2024-01-01", "2024-01-31", amount=0)["total_krw"] == 0

    def test_equivalents(self):
        result = prorate("2024-01-01", "2024-02-29")
        assert result["equivalents"] == pytest.approx(2.0, abs=0.02)

    def test_breakdown_sums_to_total(self):
        result = prorate("2024-01-17", "2024-04-03")
        assert sum(line["amount_krw"] for line in result["breakdown"]) == result["total_krw"]

    def test_method_fields(self):
        result = prorate("2024-01-01", "2024-01-31")
        assert result["method"] == "calendar_proration"
        assert "일할" in result["method_ko"]
        assert result["start_date"] == "2024-01-01"
        assert result["end_date"] == "2024-01-31"


class TestRateChanges:
    def test_change_at_month_boundary(self):
        result = prorate("2024-01-01", "2024-02-29", amount=10_000, changes=[LevyChange(date(2024, 2, 1), 20_000)])
        assert result["total_krw"] == 10_000 + 20_000
        assert result["breakdown"][1]["monthly_amount_krw"] == 20_000

    def test_change_mid_month_splits_the_charge(self):
        result = prorate("2024-02-01", "2024-02-29", amount=10_000, changes=[LevyChange(date(2024, 2, 15), 20_000)])
        assert result["month_count"] == 1
        # 14 days at 10,000 (4,827.6) + 15 days at 20,000 (10,344.8) = 15,172.4 → 15,172
        assert result["total_krw"] == 15_172

    def test_change_before_period_applies_from_start(self):
        result = prorate("2024-05-01", "2024-05-31", amount=10_000, changes=[LevyChange(date(2024, 1, 1), 25_000)])
        assert result["total_krw"] == 25_000

    def test_changes_are_reported(self):
        result = prorate("2024-01-01", "2024-02-29", amount=10_000, changes=[LevyChange(date(2024, 2, 1), 20_000)])
        assert result["rate_changes"] == [{"start_date": "2024-02-01", "monthly_amount_krw": 20_000}]


class TestMonthCountMethod:
    def test_multiplies(self):
        result = refund_by_month_count(monthly_amount=12_000, months=24)
        assert result["total_krw"] == 288_000
        assert result["method"] == "month_count"

    def test_zero_months(self):
        assert refund_by_month_count(monthly_amount=12_000, months=0)["total_krw"] == 0

    def test_negative_months_rejected(self):
        with pytest.raises(ValueError, match="개월"):
            refund_by_month_count(monthly_amount=12_000, months=-1)

    def test_no_breakdown(self):
        assert refund_by_month_count(monthly_amount=1, months=3)["breakdown"] == []


class TestUnitConversion:
    def test_per_m2_from_complex_total(self):
        assert levy_per_m2_from_complex(7_000_000, 70_000) == 100.0

    def test_per_m2_missing_area(self):
        assert levy_per_m2_from_complex(7_000_000, 0) is None

    def test_monthly_from_per_m2(self):
        assert monthly_levy_from_per_m2(100.0, 84.97) == 8_497

    def test_monthly_from_per_m2_invalid_area(self):
        assert monthly_levy_from_per_m2(100.0, 0) is None

    def test_monthly_from_per_m2_missing(self):
        assert monthly_levy_from_per_m2(None, 84.97) is None
