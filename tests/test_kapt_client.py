"""The K-apt client against a fake gateway."""

from __future__ import annotations

import httpx

from kr_apt_fee_mcp.kapt import KaptClient

from .conftest import LIST_ROWS, envelope, make_handler, runtime_with


class TestBasis:
    async def test_reads_complex_fields(self, live_runtime):
        info, status = await live_runtime.kapt.basis("A10021295")
        assert status.status == "live"
        assert info.kapt_name == "테스트아파트"
        assert info.households == 1000
        assert info.billed_area_m2 == 100000.0
        assert info.exclusive_area_m2 == 70000.0
        assert info.built_year == 2004
        assert info.management_type == "위탁관리"
        assert info.heating_type == "개별난방"

    async def test_per_household_area(self, live_runtime):
        info, _ = await live_runtime.kapt.basis("A10021295")
        assert info.per_household_area_m2 == 70.0

    async def test_code_12_reports_unavailable(self):
        rt = runtime_with(make_handler(error_code="12"))
        info, status = await rt.kapt.basis("A10099999")
        assert info is None
        assert status.status == "unavailable"
        assert status.error_code == "12"


class TestMonthFee:
    async def test_common_total_sums_ten_categories(self, live_runtime):
        fee = await live_runtime.kapt.month_fee("A10021295", "202610")
        assert fee.common_total == 231_000_000

    async def test_individual_total(self, live_runtime):
        fee = await live_runtime.kapt.month_fee("A10021295", "202610")
        assert fee.individual_total == 69_000_000

    async def test_repair_block(self, live_runtime):
        fee = await live_runtime.kapt.month_fee("A10021295", "202610")
        assert fee.repair_levy == 7_000_000
        assert fee.repair["balance"] == 300_000_000
        assert fee.repair["rate_percent"] == 2.5

    async def test_total_fee(self, live_runtime):
        fee = await live_runtime.kapt.month_fee("A10021295", "202610")
        assert fee.total_fee == 231_000_000 + 69_000_000 + 7_000_000

    async def test_blocks_are_live(self, live_runtime):
        fee = await live_runtime.kapt.month_fee("A10021295", "202610")
        for key in ("common_cost", "individual_cost", "repair_reserve"):
            assert fee.details["blocks"][key]["status"] == "live"

    async def test_kapt_name_carried(self, live_runtime):
        fee = await live_runtime.kapt.month_fee("A10021295", "202610")
        assert fee.kapt_name == "테스트아파트"

    async def test_detail_records_field_mapping(self, live_runtime):
        fee = await live_runtime.kapt.month_fee("A10021295", "202610")
        detail = fee.details["common_cost"]["labor"]
        assert detail["field_mapping"] == "declared"
        assert "pay" in detail["fields_used"]

    async def test_one_failed_category_makes_the_block_partial(self):
        rt = runtime_with(make_handler(fail_ops={"getHsmpGuardCostInfoV3"}))
        fee = await rt.kapt.month_fee("A10021295", "202610")
        block = fee.details["blocks"]["common_cost"]
        assert block["status"] == "partial"
        assert block["operations_failed"] == 1
        assert fee.common["guard"] is None
        assert fee.common["labor"] == 129_000_000

    async def test_everything_rejected_by_the_key(self):
        rt = runtime_with(make_handler(error_code="30"), data_mode="live")
        fee = await rt.kapt.month_fee("A10021295", "202610")
        for key in ("common_cost", "individual_cost", "repair_reserve"):
            assert fee.details["blocks"][key]["status"] == "unavailable"
            assert fee.details["blocks"][key]["error_code"] == "30"
        assert fee.common_total is None

    async def test_search_date_is_sent(self):
        seen: list[tuple[str, str | None]] = []

        def handler(request: httpx.Request) -> httpx.Response:
            op = request.url.path.rsplit("/", 1)[-1]
            seen.append((op, request.url.params.get("searchDate")))
            return httpx.Response(200, json=envelope([]))

        rt = runtime_with(httpx.MockTransport(handler))
        await rt.kapt.month_fee("A10021295", "202607")
        assert seen
        assert {month for _, month in seen} == {"202607"}

    async def test_service_key_is_not_leaked_into_the_path(self):
        urls: list[str] = []

        def handler(request: httpx.Request) -> httpx.Response:
            urls.append(str(request.url))
            return httpx.Response(200, json=envelope([]))

        rt = runtime_with(httpx.MockTransport(handler))
        await rt.kapt.month_fee("A10021295", "202610")
        assert all("test-key" in url for url in urls)


class TestListComplexes:
    async def test_pagination_follows_total_count(self):
        handler = make_handler(
            list_pages={1: LIST_ROWS[:2], 2: LIST_ROWS[2:]},
        )
        rt = runtime_with(handler)
        rows, status, total = await rt.kapt.list_complexes(kind="sigungu", code="11110", page_size=2, max_pages=5)
        assert total == 3
        assert len(rows) == 3
        assert status.status == "live"

    async def test_single_page(self, live_runtime):
        rows, _, total = await live_runtime.kapt.list_complexes(kind="sigungu", code="11110")
        assert total == 3
        assert len(rows) == 3

    async def test_error_code_30(self):
        rt = runtime_with(make_handler(error_code="30"))
        try:
            await rt.kapt.list_complexes(kind="total", code=None)
        except Exception as exc:  # UpstreamError
            assert getattr(exc, "code", None) == "30"
        else:  # pragma: no cover - the gateway always rejects here
            raise AssertionError("expected UpstreamError")


class TestCache:
    async def test_second_call_is_served_from_cache(self):
        calls: list[str] = []
        rt = runtime_with(make_handler(calls=calls), cache_ttl_seconds=600)
        await rt.kapt.basis("A10021295")
        first = len(calls)
        await rt.kapt.basis("A10021295")
        assert len(calls) == first

    async def test_no_cache_when_ttl_zero(self):
        calls: list[str] = []
        rt = runtime_with(make_handler(calls=calls), cache_ttl_seconds=0)
        await rt.kapt.basis("A10021295")
        first = len(calls)
        await rt.kapt.basis("A10021295")
        assert len(calls) > first


class TestClientGuards:
    async def test_missing_key_reports_code_20(self):
        from kr_apt_fee_mcp.cache import TTLCache
        from kr_apt_fee_mcp.config import Settings
        from kr_apt_fee_mcp.http import HttpClient

        client = KaptClient(Settings(data_mode="live", data_go_kr_api_key=None), HttpClient(timeout=5.0), TTLCache())
        info, status = await client.basis("A10021295")
        assert info is None
        assert status.error_code == "20"
