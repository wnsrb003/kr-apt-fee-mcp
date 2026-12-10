"""compare_apt_maintenance_fees — ranking, spread and seasonal profiles."""

from __future__ import annotations

import pytest

from kr_apt_fee_mcp import tools


class TestSampleComparison:
    async def test_ranks_three_complexes(self, sample_runtime):
        result = await tools.compare_apt_maintenance_fees(kapt_codes=["S10001", "S10002", "S10005"], months=3)
        assert result["verdict"] == "ok"
        ranks = {row["kapt_code"]: row.get("rank") for row in result["result"]["rows"]}
        assert ranks == {"S10002": 1, "S10001": 2, "S10005": 3}

    async def test_reference_is_the_median(self, sample_runtime):
        result = await tools.compare_apt_maintenance_fees(kapt_codes=["S10001", "S10002", "S10005"], months=3)
        rows = result["result"]["rows"]
        assert result["result"]["reference_per_m2_common"] == pytest.approx(
            sorted(row["per_m2_common"] for row in rows)[1], abs=0.2
        )

    async def test_spread(self, sample_runtime):
        result = await tools.compare_apt_maintenance_fees(kapt_codes=["S10001", "S10002", "S10005"], months=3)
        spread = result["result"]["spread"]
        assert spread["cheapest"]["kapt_code"] == "S10002"
        assert spread["most_expensive"]["kapt_code"] == "S10005"
        assert spread["gap_percent"] > 20

    async def test_lowest_cost_has_index_below_100(self, sample_runtime):
        result = await tools.compare_apt_maintenance_fees(kapt_codes=["S10001", "S10002"], months=3)
        cheapest = next(row for row in result["result"]["rows"] if row["kapt_code"] == "S10002")
        assert cheapest["relative_index"] < 100

    async def test_single_complex_summary_names_it(self, sample_runtime):
        result = await tools.compare_apt_maintenance_fees(kapt_codes=["S10001"], months=3)
        assert "샘플 래미안대치" in result["summary_ko"]
        assert "0.0%" not in result["summary_ko"]

    async def test_sample_warning(self, sample_runtime):
        result = await tools.compare_apt_maintenance_fees(kapt_codes=["S10001", "S10002"], months=2)
        assert any("합성" in warning for warning in result["warnings"])

    async def test_fallback_reason_is_carried_when_sample(self, auto_runtime):
        result = await tools.compare_apt_maintenance_fees(kapt_codes=["S10001", "S10002"], months=2)
        assert result["data_mode"] == "sample"
        assert result["fallback_reason"]

    async def test_rows_carry_area_basis(self, sample_runtime):
        result = await tools.compare_apt_maintenance_fees(kapt_codes=["S10001"], months=1)
        row = result["result"]["rows"][0]
        assert row["exclusive_area_m2"] and row["households"]


class TestSeasons:
    async def test_ten_months_have_all_four_seasons(self, sample_runtime):
        result = await tools.compare_apt_maintenance_fees(kapt_codes=["S10001"], months=10, group_by_season=True)
        seasons = result["result"]["seasons"]["S10001"]["seasons"]
        assert set(seasons) == {"winter", "spring", "summer", "autumn"}

    async def test_winter_heating_is_the_peak(self, sample_runtime):
        result = await tools.compare_apt_maintenance_fees(kapt_codes=["S10001"], months=10, group_by_season=True)
        seasons = result["result"]["seasons"]["S10001"]["seasons"]
        assert seasons["winter"]["heating_krw"] > seasons["summer"]["heating_krw"] * 3

    async def test_short_window_is_widened(self, sample_runtime):
        result = await tools.compare_apt_maintenance_fees(kapt_codes=["S10001"], months=1, group_by_season=True)
        assert any("넓혔" in warning for warning in result["warnings"])

    async def test_no_seasons_without_flag(self, sample_runtime):
        result = await tools.compare_apt_maintenance_fees(kapt_codes=["S10001"], months=3)
        assert result["result"]["seasons"] is None


class TestLiveComparison:
    async def test_identical_mock_rows_have_zero_gap(self, live_runtime):
        result = await tools.compare_apt_maintenance_fees(kapt_codes=["A10021295", "A10021652"], month="202610")
        assert result["verdict"] == "ok"
        assert result["result"]["spread"]["gap_percent"] == 0.0

    async def test_data_mode_is_live(self, live_runtime):
        result = await tools.compare_apt_maintenance_fees(kapt_codes=["A10021295"], month="202610")
        assert result["data_mode"] == "live"


class TestValidation:
    async def test_empty_list_rejected(self, sample_runtime):
        with pytest.raises(ValueError, match="1개 이상"):
            await tools.compare_apt_maintenance_fees(kapt_codes=[])

    async def test_more_than_five_rejected(self, sample_runtime):
        codes = ["S10001", "S10002", "S10003", "S10004", "S10005", "S10006"]
        with pytest.raises(ValueError, match="최대"):
            await tools.compare_apt_maintenance_fees(kapt_codes=codes)

    async def test_unknown_codes_unavailable(self, sample_runtime):
        result = await tools.compare_apt_maintenance_fees(kapt_codes=["S99999"], months=1)
        assert result["verdict"] == "unavailable"

    async def test_mixed_known_and_unknown_is_partial(self, sample_runtime):
        result = await tools.compare_apt_maintenance_fees(kapt_codes=["S10001", "S99999"], months=1)
        assert result["verdict"] == "partial"
        assert any("자료가 없는 단지" in warning for warning in result["warnings"])

    async def test_codes_are_normalised(self, sample_runtime):
        result = await tools.compare_apt_maintenance_fees(kapt_codes=[" s10001 "], months=1)
        assert result["result"]["rows"][0]["kapt_code"] == "S10001"


class TestGlossary:
    def test_all_sections(self, sample_runtime):
        result = tools.get_fee_item_glossary()
        assert set(result["result"]["sections"]) == {"common", "individual", "repair"}

    def test_common_section(self, sample_runtime):
        result = tools.get_fee_item_glossary(topic="common")
        assert len(result["result"]["sections"]["common"]) == 10

    def test_repair_section_explains_who_pays(self, sample_runtime):
        result = tools.get_fee_item_glossary(topic="repair")
        levy = next(item for item in result["result"]["sections"]["repair"] if item["key"] == "monthly_levy")
        assert "임차인" in levy["who_pays"]

    def test_legal_topic(self, sample_runtime):
        result = tools.get_fee_item_glossary(topic="legal")
        assert len(result["result"]["legal_basis"]) >= 2

    def test_unknown_topic_falls_back_to_all(self, sample_runtime):
        result = tools.get_fee_item_glossary(topic="nonsense")
        assert "sections" in result["result"]
        assert any("all" in step for step in result["next_steps"])

    def test_no_network_marked_live_static(self, sample_runtime):
        result = tools.get_fee_item_glossary()
        assert result["data_mode"] == "live"
        assert result["sources"]["glossary"]["source"] == "static"
