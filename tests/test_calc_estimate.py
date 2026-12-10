"""Household-level estimates from complex-level K-apt totals."""

from __future__ import annotations

import pytest

from kr_apt_fee_mcp.calc import estimate_monthly_fee


def estimate(**overrides):
    kwargs = dict(
        common_total=231_000_000,
        repair_levy_total=7_000_000,
        individual_total=69_000_000,
        households=1000,
        billed_area_m2=100_000.0,
        exclusive_area_m2=84.97,
    )
    kwargs.update(overrides)
    return estimate_monthly_fee(**kwargs)


class TestAreaApportionment:
    def test_common_share_follows_area(self):
        result = estimate()
        # 231,000,000 × 84.97 / 100,000 = 196,280.7
        assert result.common_share == 196_281

    def test_repair_share_follows_area(self):
        result = estimate()
        assert result.repair_share == 5_948

    def test_individual_is_household_average_not_area(self):
        result = estimate()
        assert result.individual_reference == 69_000

    def test_total_sums_three_parts(self):
        result = estimate()
        assert result.total == 196_281 + 5_948 + 69_000

    def test_area_basis_reported(self):
        assert estimate().area_basis == "billed_area_proportional"

    def test_common_per_m2(self):
        assert estimate().common_per_m2 == 2310.0

    def test_notes_explain_individual_use(self):
        notes = " ".join(estimate().notes)
        assert "개별사용료" in notes
        assert "usage" in notes

    def test_zero_area_rejected(self):
        with pytest.raises(ValueError, match="전용면적"):
            estimate(exclusive_area_m2=0)

    def test_negative_area_rejected(self):
        with pytest.raises(ValueError):
            estimate(exclusive_area_m2=-10)


class TestHouseholdFallback:
    def test_uses_household_average_without_area(self):
        result = estimate(billed_area_m2=None)
        assert result.area_basis == "household_average"
        assert result.common_share == 231_000
        assert result.repair_share == 7_000

    def test_warns_about_average(self):
        result = estimate(billed_area_m2=None)
        assert any("세대 평균" in note for note in result.notes)


class TestMissingInputs:
    def test_no_area_no_households(self):
        result = estimate(billed_area_m2=None, households=None)
        assert result.common_share is None
        assert result.repair_share is None
        assert result.area_basis == "unavailable"

    def test_individual_missing(self):
        result = estimate(individual_total=None)
        assert result.individual_reference is None
        assert result.total == 196_281 + 5_948

    def test_no_common_no_repair_no_individual(self):
        result = estimate(common_total=None, repair_levy_total=None, individual_total=None)
        assert result.total is None

    def test_to_dict_shape(self):
        payload = estimate().to_dict()
        assert payload["estimated_monthly_total_krw"] == 271_229
        assert payload["exclusive_area_m2"] == 84.97
        assert payload["individual_use_known"] is True
