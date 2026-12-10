"""search_apartment_complex — sample, live and fallback paths."""

from __future__ import annotations

import pytest

from kr_apt_fee_mcp import tools

from .conftest import make_handler, runtime_with


class TestSampleMode:
    async def test_finds_a_sample_complex(self, sample_runtime):
        result = await tools.search_apartment_complex(query="래미안")
        assert result["verdict"] == "found"
        assert result["data_mode"] == "sample"
        assert result["result"]["candidates"][0]["kapt_code"] == "S10001"

    async def test_sample_answer_is_labelled(self, sample_runtime):
        result = await tools.search_apartment_complex(query="래미안")
        assert result["fallback_reason"]
        assert any("합성" in warning for warning in result["warnings"])

    async def test_no_match(self, sample_runtime):
        result = await tools.search_apartment_complex(query="없는단지")
        assert result["verdict"] == "not_found"
        assert result["result"]["count"] == 0

    async def test_envelope_keys(self, sample_runtime):
        result = await tools.search_apartment_complex(query="래미안")
        for key in (
            "tool",
            "query",
            "verdict",
            "data_mode",
            "as_of",
            "summary",
            "summary_ko",
            "result",
            "next_steps",
            "warnings",
            "sources",
            "disclaimer",
        ):
            assert key in result

    async def test_tool_name(self, sample_runtime):
        assert (await tools.search_apartment_complex(query="래미안"))["tool"] == "search_apartment_complex"


class TestLiveMode:
    async def test_matches_by_name(self, live_runtime):
        result = await tools.search_apartment_complex(query="테스트")
        codes = [c["kapt_code"] for c in result["result"]["candidates"]]
        assert codes == ["A10021295", "A10021652"]
        assert result["data_mode"] == "live"

    async def test_list_block_reports_scan(self, live_runtime):
        result = await tools.search_apartment_complex(query="테스트")
        block = result["sources"]["apartment_list"]
        assert block["status"] == "live"
        assert block["scanned_rows"] == 3

    async def test_include_details_enriches_households(self, live_runtime):
        result = await tools.search_apartment_complex(query="테스트", include_details=True)
        first = result["result"]["candidates"][0]
        assert first["households"] == 1000
        assert first["approval_date"] == "20040517"

    async def test_without_details_households_unknown(self, live_runtime):
        result = await tools.search_apartment_complex(query="테스트")
        assert result["result"]["candidates"][0]["households"] is None

    async def test_no_match(self, live_runtime):
        result = await tools.search_apartment_complex(query="없는단지")
        assert result["verdict"] == "not_found"

    async def test_bjd_code_selects_legaldong(self, live_runtime):
        result = await tools.search_apartment_complex(bjd_code="1111011800")
        assert result["result"]["count"] == 3

    async def test_sido_name_is_mapped_to_code(self, live_runtime):
        result = await tools.search_apartment_complex(sido="서울특별시")
        assert result["verdict"] == "found"

    async def test_limit_is_clamped(self, live_runtime):
        result = await tools.search_apartment_complex(query="테스트", limit=1)
        assert result["result"]["count"] == 1


class TestFallbacks:
    async def test_unapproved_key_falls_back_to_sample(self, auto_runtime):
        result = await tools.search_apartment_complex(query="래미안")
        assert result["data_mode"] == "sample"
        assert result["verdict"] == "found"
        assert "K-apt" in result["fallback_reason"] or "활용신청" in result["fallback_reason"]

    async def test_strict_live_mode_reports_unavailable(self):
        rt = runtime_with(make_handler(error_code="30"), data_mode="live")
        from kr_apt_fee_mcp.deps import set_runtime

        set_runtime(rt)
        try:
            result = await tools.search_apartment_complex(query="래미안")
        finally:
            set_runtime(None)
        assert result["verdict"] == "unavailable"
        assert result["sources"]["apartment_list"]["error_code"] == "30"


class TestValidation:
    async def test_negative_limit_is_clamped_not_crashing(self, sample_runtime):
        result = await tools.search_apartment_complex(query="래미안", limit=-3)
        assert result["result"]["count"] == 1

    async def test_sigungu_name_without_code_warns(self, live_runtime):
        result = await tools.search_apartment_complex(sigungu="강남구")
        assert result["verdict"] == "found"

    @pytest.mark.parametrize("query", [None, "", "  "])
    async def test_blank_query_lists_area(self, live_runtime, query):
        result = await tools.search_apartment_complex(query=query)
        assert result["result"]["count"] == 3
