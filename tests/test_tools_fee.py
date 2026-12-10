"""get_apt_maintenance_fee — totals, unit prices, trends and estimates."""

from __future__ import annotations

from kr_apt_fee_mcp import tools

from .conftest import make_handler, runtime_with


class TestLiveNumbers:
    async def test_verdict_and_mode(self, live_runtime):
        result = await tools.get_apt_maintenance_fee(kapt_code="A10021295", month="202610")
        assert result["verdict"] == "ok"
        assert result["data_mode"] == "live"

    async def test_common_total(self, live_runtime):
        result = await tools.get_apt_maintenance_fee(kapt_code="A10021295", month="202610")
        assert result["result"]["latest"]["common_cost_total_krw"] == 231_000_000

    async def test_individual_total(self, live_runtime):
        result = await tools.get_apt_maintenance_fee(kapt_code="A10021295", month="202610")
        assert result["result"]["latest"]["individual_use_total_krw"] == 69_000_000

    async def test_repair_levy(self, live_runtime):
        result = await tools.get_apt_maintenance_fee(kapt_code="A10021295", month="202610")
        assert result["result"]["latest"]["repair_reserve"]["monthly_levy"] == 7_000_000

    async def test_total_fee(self, live_runtime):
        result = await tools.get_apt_maintenance_fee(kapt_code="A10021295", month="202610")
        assert result["result"]["latest"]["total_fee_krw"] == 307_000_000

    async def test_per_m2_uses_exclusive_area(self, live_runtime):
        result = await tools.get_apt_maintenance_fee(kapt_code="A10021295", month="202610")
        assert result["result"]["latest"]["per_m2"]["common_cost_exclusive_area"] == 3300.0

    async def test_per_m2_also_reports_billed_area(self, live_runtime):
        result = await tools.get_apt_maintenance_fee(kapt_code="A10021295", month="202610")
        assert result["result"]["latest"]["per_m2"]["common_cost_billed_area"] == 2310.0

    async def test_per_household(self, live_runtime):
        result = await tools.get_apt_maintenance_fee(kapt_code="A10021295", month="202610")
        latest = result["result"]["latest"]
        assert latest["per_household"]["total_fee_krw"] == 307_000.0
        assert latest["per_household"]["common_cost_krw"] == 231_000.0

    async def test_shares(self, live_runtime):
        result = await tools.get_apt_maintenance_fee(kapt_code="A10021295", month="202610")
        shares = result["result"]["latest"]["shares_percent"]
        assert shares["common_cost"] == 75.2
        assert shares["individual_use"] == 22.5

    async def test_complex_block(self, live_runtime):
        result = await tools.get_apt_maintenance_fee(kapt_code="A10021295", month="202610")
        assert result["result"]["complex"]["kapt_name"] == "테스트아파트"
        assert result["result"]["complex"]["households"] == 1000

    async def test_labels_translate_keys(self, live_runtime):
        result = await tools.get_apt_maintenance_fee(kapt_code="A10021295", month="202610")
        assert result["result"]["labels"]["common_cost"]["labor"] == "인건비"
        assert result["result"]["labels"]["repair_reserve"]["monthly_levy"] == "월부과액"

    async def test_summary_has_money(self, live_runtime):
        result = await tools.get_apt_maintenance_fee(kapt_code="A10021295", month="202610")
        assert "231,000,000" in result["summary_ko"]
        assert "307,000,000" in result["summary_ko"]


class TestEstimate:
    async def test_household_estimate(self, live_runtime):
        result = await tools.get_apt_maintenance_fee(kapt_code="A10021295", month="202610", exclusive_area_m2=84.97)
        estimate = result["result"]["latest"]["estimate"]
        assert estimate["common_cost_share_krw"] == 196_281
        assert estimate["repair_reserve_share_krw"] == 5_948
        assert estimate["individual_use_reference_krw"] == 69_000
        assert estimate["estimated_monthly_total_krw"] == 271_229

    async def test_no_estimate_without_area(self, live_runtime):
        result = await tools.get_apt_maintenance_fee(kapt_code="A10021295", month="202610")
        assert "estimate" not in result["result"]["latest"]


class TestTrend:
    async def test_multi_month(self, live_runtime):
        result = await tools.get_apt_maintenance_fee(kapt_code="A10021295", month="202610", months=3)
        assert [entry["month"] for entry in result["result"]["months"]] == ["202608", "202609", "202610"]

    async def test_trend_stats(self, live_runtime):
        result = await tools.get_apt_maintenance_fee(kapt_code="A10021295", month="202610", months=3)
        trend = result["result"]["trend"]
        assert trend["stats"]["common_cost_per_m2"]["mean"] == 3300.0
        assert trend["change"]["common_cost_per_m2"]["percent"] == 0.0

    async def test_single_month_has_no_trend(self, live_runtime):
        result = await tools.get_apt_maintenance_fee(kapt_code="A10021295", month="202610")
        assert "trend" not in result["result"]

    async def test_months_are_capped(self, live_runtime):
        result = await tools.get_apt_maintenance_fee(kapt_code="A10021295", month="202612", months=99)
        assert len(result["result"]["months"]) <= 12

    async def test_many_months_warns_about_quota(self, live_runtime):
        result = await tools.get_apt_maintenance_fee(kapt_code="A10021295", month="202610", months=4)
        assert any("호출" in warning for warning in result["warnings"])


class TestSampleMode:
    async def test_sample_answer(self, sample_runtime):
        result = await tools.get_apt_maintenance_fee(kapt_code="S10001")
        assert result["verdict"] == "ok"
        assert result["data_mode"] == "sample"
        assert result["fallback_reason"]

    async def test_sample_notice(self, sample_runtime):
        result = await tools.get_apt_maintenance_fee(kapt_code="S10001")
        assert any("합성" in warning for warning in result["warnings"])

    async def test_sample_estimate(self, sample_runtime):
        result = await tools.get_apt_maintenance_fee(kapt_code="S10001", exclusive_area_m2=84.97)
        assert result["result"]["latest"]["estimate"]["estimated_monthly_total_krw"] > 0

    async def test_unknown_code_unavailable(self, sample_runtime):
        result = await tools.get_apt_maintenance_fee(kapt_code="S99999")
        assert result["verdict"] == "unavailable"

    async def test_requested_month_outside_sample_is_substituted(self, sample_runtime):
        result = await tools.get_apt_maintenance_fee(kapt_code="S10001", month="202612")
        assert result["verdict"] == "ok"
        assert any("대체" in warning for warning in result["warnings"])


class TestDegradedLive:
    async def test_partial_block_is_partial_verdict(self):
        rt = runtime_with(make_handler(fail_ops={"getHsmpCleaningCostInfoV3"}))
        from kr_apt_fee_mcp.deps import set_runtime

        set_runtime(rt)
        try:
            result = await tools.get_apt_maintenance_fee(kapt_code="A10021295", month="202610")
        finally:
            set_runtime(None)
        assert result["verdict"] == "partial"
        assert any("일부 항목" in warning for warning in result["warnings"])

    async def test_auto_falls_back_to_sample(self, auto_runtime):
        result = await tools.get_apt_maintenance_fee(kapt_code="S10005")
        assert result["data_mode"] == "sample"

    async def test_strict_live_returns_unavailable(self):
        rt = runtime_with(make_handler(error_code="30"), data_mode="live")
        from kr_apt_fee_mcp.deps import set_runtime

        set_runtime(rt)
        try:
            result = await tools.get_apt_maintenance_fee(kapt_code="A10021295", month="202610")
        finally:
            set_runtime(None)
        assert result["verdict"] == "unavailable"
        assert "활용신청" in " ".join(result["next_steps"])
