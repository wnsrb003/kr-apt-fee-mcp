"""calculate_long_term_repair_refund — the settlement calculator."""

from __future__ import annotations

import pytest

from kr_apt_fee_mcp import tools


class TestExplicitAmount:
    async def test_partial_month(self, sample_runtime):
        result = await tools.calculate_long_term_repair_refund(
            monthly_levy_krw=30_000, start_date="2024-03-20", end_date="2024-03-31"
        )
        assert result["verdict"] == "ok"
        assert result["result"]["refund_krw"] == 11_613

    async def test_levy_source(self, sample_runtime):
        result = await tools.calculate_long_term_repair_refund(
            monthly_levy_krw=30_000, start_date="2024-03-01", end_date="2024-03-31"
        )
        assert result["result"]["levy_source"] == "explicit_monthly_levy"

    async def test_data_mode_is_calculation(self, sample_runtime):
        result = await tools.calculate_long_term_repair_refund(
            monthly_levy_krw=30_000, start_date="2024-03-01", end_date="2024-03-31"
        )
        assert result["data_mode"] == "calculation"

    async def test_month_count_mode(self, sample_runtime):
        result = await tools.calculate_long_term_repair_refund(monthly_levy_krw=30_000, months_stayed=3)
        assert result["result"]["refund_krw"] == 90_000
        assert result["result"]["settlement"]["method"] == "month_count"

    async def test_two_year_stay(self, sample_runtime):
        result = await tools.calculate_long_term_repair_refund(
            monthly_levy_krw=12_000, start_date="2024-01-01", end_date="2026-01-01"
        )
        assert result["result"]["refund_krw"] == pytest.approx(12_000 * 24, abs=12_000)

    async def test_negative_amount_rejected(self, sample_runtime):
        with pytest.raises(ValueError):
            await tools.calculate_long_term_repair_refund(
                monthly_levy_krw=-1, start_date="2024-01-01", end_date="2024-01-31"
            )


class TestPerM2:
    async def test_per_m2_times_area(self, sample_runtime):
        result = await tools.calculate_long_term_repair_refund(
            monthly_levy_per_m2=100.0,
            exclusive_area_m2=50.0,
            start_date="2024-01-01",
            end_date="2024-01-31",
        )
        assert result["result"]["monthly_levy_krw"] == 5_000
        assert result["result"]["refund_krw"] == 5_000

    async def test_levy_source(self, sample_runtime):
        result = await tools.calculate_long_term_repair_refund(
            monthly_levy_per_m2=100.0, exclusive_area_m2=50.0, months_stayed=1
        )
        assert result["result"]["levy_source"] == "per_m2_times_area"


class TestFromComplex:
    async def test_live_complex_yields_per_m2(self, live_runtime):
        result = await tools.calculate_long_term_repair_refund(
            kapt_code="A10021295",
            exclusive_area_m2=84.97,
            month="202610",
            start_date="2024-01-01",
            end_date="2024-01-31",
        )
        # 7,000,000 / 70,000㎡ = 100원/㎡ → 84.97㎡ = 8,497원
        assert result["result"]["levy_per_m2_krw"] == 100.0
        assert result["result"]["monthly_levy_krw"] == 8_497
        assert result["result"]["refund_krw"] == 8_497
        assert result["data_mode"] == "live"

    async def test_area_defaults_to_complex_average(self, live_runtime):
        result = await tools.calculate_long_term_repair_refund(
            kapt_code="A10021295", month="202610", start_date="2024-01-01", end_date="2024-01-31"
        )
        assert result["result"]["area_basis"] == "complex_average_exclusive_area"
        assert result["result"]["exclusive_area_m2"] == 70.0
        assert result["result"]["refund_krw"] == 7_000

    async def test_sample_complex(self, sample_runtime):
        result = await tools.calculate_long_term_repair_refund(
            kapt_code="S10001", exclusive_area_m2=84.97, start_date="2024-03-15", end_date="2026-12-10"
        )
        assert result["verdict"] == "ok"
        assert result["data_mode"] == "sample"
        assert result["result"]["refund_krw"] > 300_000

    async def test_unknown_complex_needs_input(self, sample_runtime):
        result = await tools.calculate_long_term_repair_refund(
            kapt_code="S99999", start_date="2024-01-01", end_date="2024-01-31"
        )
        assert result["verdict"] == "needs_input"


class TestNeedsInput:
    async def test_no_amount_no_period(self, sample_runtime):
        result = await tools.calculate_long_term_repair_refund()
        assert result["verdict"] == "needs_input"
        assert len(result["result"]["missing"]) == 2

    async def test_amount_without_period(self, sample_runtime):
        result = await tools.calculate_long_term_repair_refund(monthly_levy_krw=10_000)
        assert result["verdict"] == "needs_input"
        assert any("기간" in item for item in result["result"]["missing"])

    async def test_period_without_amount(self, sample_runtime):
        result = await tools.calculate_long_term_repair_refund(start_date="2024-01-01", end_date="2024-01-31")
        assert result["verdict"] == "needs_input"
        assert any("부과액" in item for item in result["result"]["missing"])

    async def test_points_at_the_high_bill(self, sample_runtime):
        result = await tools.calculate_long_term_repair_refund()
        assert any("고지서" in step for step in result["next_steps"])


class TestLegalBlock:
    async def test_law_basis_present(self, sample_runtime):
        result = await tools.calculate_long_term_repair_refund(monthly_levy_krw=10_000, months_stayed=1)
        laws = {item["law"] for item in result["result"]["legal_basis"]}
        assert "공동주택관리법" in laws
        assert "공동주택관리법 시행령" in laws

    async def test_article_30_and_31(self, sample_runtime):
        result = await tools.calculate_long_term_repair_refund(monthly_levy_krw=10_000, months_stayed=1)
        articles = {(item["law"], item["article"]) for item in result["result"]["legal_basis"]}
        assert ("공동주택관리법", "제30조") in articles
        assert ("공동주택관리법 시행령", "제31조") in articles

    async def test_checklist_is_actionable(self, sample_runtime):
        result = await tools.calculate_long_term_repair_refund(monthly_levy_krw=10_000, months_stayed=1)
        assert len(result["result"]["checklist"]) >= 5
        assert any("납부확인서" in item for item in result["result"]["checklist"])

    async def test_disclaimer_says_not_legal_advice(self, sample_runtime):
        result = await tools.calculate_long_term_repair_refund(monthly_levy_krw=10_000, months_stayed=1)
        assert "법률 자문" in result["disclaimer"]

    async def test_how_calculated_is_explained(self, sample_runtime):
        result = await tools.calculate_long_term_repair_refund(monthly_levy_krw=10_000, months_stayed=1)
        assert result["result"]["how_calculated_ko"]


class TestBreakdown:
    async def test_monthly_lines(self, sample_runtime):
        result = await tools.calculate_long_term_repair_refund(
            monthly_levy_krw=30_000, start_date="2024-01-15", end_date="2024-02-10"
        )
        breakdown = result["result"]["settlement"]["breakdown"]
        assert [line["month"] for line in breakdown] == ["202401", "202402"]
        assert sum(line["amount_krw"] for line in breakdown) == result["result"]["refund_krw"]

    async def test_summary_mentions_amount(self, sample_runtime):
        result = await tools.calculate_long_term_repair_refund(monthly_levy_krw=30_000, months_stayed=2)
        assert "60,000" in result["summary_ko"]
