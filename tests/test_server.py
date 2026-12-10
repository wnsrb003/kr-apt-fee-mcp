"""Server wiring: tool registry, schemas, in-memory MCP calls, HTTP surface."""

from __future__ import annotations

import httpx
import pytest
from fastmcp import Client

from kr_apt_fee_mcp import server as server_module
from kr_apt_fee_mcp.config import Settings, load_settings
from kr_apt_fee_mcp.server import mcp

EXPECTED_TOOLS = {
    "search_apartment_complex",
    "get_apt_maintenance_fee",
    "calculate_long_term_repair_refund",
    "compare_apt_maintenance_fees",
    "get_fee_item_glossary",
}


@pytest.fixture
async def client(sample_runtime):
    async with Client(mcp) as mcp_client:
        yield mcp_client


class TestRegistry:
    async def test_lists_all_tools(self, client):
        tools = await client.list_tools()
        assert {tool.name for tool in tools} == EXPECTED_TOOLS

    async def test_descriptions_are_bilingual(self, client):
        for tool in await client.list_tools():
            assert tool.description, tool.name
            assert any("\uac00" <= char <= "\ud7a3" for char in tool.description), tool.name

    async def test_titles_are_bilingual(self, client):
        for tool in await client.list_tools():
            assert tool.title, tool.name
            assert any("\uac00" <= char <= "\ud7a3" for char in tool.title), tool.name

    async def test_tools_are_marked_read_only(self, client):
        for tool in await client.list_tools():
            assert tool.annotations is not None
            assert tool.annotations.readOnlyHint is True
            assert tool.annotations.destructiveHint is False

    async def test_input_schemas_are_objects(self, client):
        for tool in await client.list_tools():
            assert tool.inputSchema["type"] == "object"
            assert "properties" in tool.inputSchema

    async def test_fee_schema_requires_kapt_code(self, client):
        tool = next(tool for tool in await client.list_tools() if tool.name == "get_apt_maintenance_fee")
        assert "kapt_code" in tool.inputSchema["properties"]
        assert "kapt_code" in tool.inputSchema.get("required", [])

    async def test_compare_schema_takes_code_list(self, client):
        tool = next(tool for tool in await client.list_tools() if tool.name == "compare_apt_maintenance_fees")
        codes = tool.inputSchema["properties"]["kapt_codes"]
        assert codes["type"] == "array"
        assert "kapt_codes" in tool.inputSchema.get("required", [])

    async def test_refund_schema_has_no_required_fields(self, client):
        tool = next(tool for tool in await client.list_tools() if tool.name == "calculate_long_term_repair_refund")
        assert not tool.inputSchema.get("required")

    def test_tool_metadata_carries_tags(self):
        for name, metadata in server_module.TOOL_METADATA.items():
            assert metadata["tags"], name
            assert metadata["title"], name


class TestInMemoryCalls:
    async def test_search_call(self, client):
        result = await client.call_tool("search_apartment_complex", {"query": "래미안"})
        assert result.data["verdict"] == "found"
        assert result.data["result"]["candidates"][0]["kapt_code"] == "S10001"

    async def test_fee_call(self, client):
        result = await client.call_tool("get_apt_maintenance_fee", {"kapt_code": "S10001", "months": 2})
        assert result.data["verdict"] == "ok"
        assert len(result.data["result"]["months"]) == 2

    async def test_refund_call(self, client):
        result = await client.call_tool(
            "calculate_long_term_repair_refund",
            {"monthly_levy_krw": 12000, "months_stayed": 24},
        )
        assert result.data["result"]["refund_krw"] == 288_000

    async def test_compare_call(self, client):
        result = await client.call_tool(
            "compare_apt_maintenance_fees", {"kapt_codes": ["S10001", "S10002"], "months": 2}
        )
        assert result.data["verdict"] == "ok"

    async def test_glossary_call(self, client):
        result = await client.call_tool("get_fee_item_glossary", {"topic": "individual"})
        assert len(result.data["result"]["sections"]["individual"]) == 4

    async def test_missing_kapt_code_surfaces_as_error(self, client):
        result = await client.call_tool("get_apt_maintenance_fee", {}, raise_on_error=False)
        assert result.is_error

    async def test_empty_code_list_surfaces_as_error(self, client):
        result = await client.call_tool("compare_apt_maintenance_fees", {"kapt_codes": []}, raise_on_error=False)
        assert result.is_error

    async def test_bad_month_surfaces_as_error(self, client):
        result = await client.call_tool(
            "get_apt_maintenance_fee", {"kapt_code": "S10001", "month": "2026-13"}, raise_on_error=False
        )
        assert result.is_error


class TestHttpSurface:
    @pytest.fixture
    def app(self):
        return mcp.http_app()

    async def test_health(self, app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
            response = await http.get("/health")
        assert response.status_code == 200
        body = response.json()
        assert body["status"] == "healthy"
        assert body["service"] == "kr-apt-fee-mcp"
        assert "sources" in body
        assert "apartment_list" in body["sources"]
        assert body["data_mode"] in {"auto", "live", "sample", "fixture"}

    async def test_server_card(self, app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
            response = await http.get("/.well-known/mcp/server-card.json")
        assert response.status_code == 200
        card = response.json()
        assert card["serverInfo"]["name"] == "kr-apt-fee-mcp"
        assert {tool["name"] for tool in card["tools"]} == EXPECTED_TOOLS
        assert card["authentication"]["required"] is False

    async def test_root(self, app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
            response = await http.get("/")
        assert response.status_code == 200
        body = response.json()
        assert body["mcp_endpoint"] == "/mcp"
        assert set(body["tools"]) == EXPECTED_TOOLS


class TestConfigReporting:
    def test_sample_mode_reports_sample(self):
        status = Settings(data_mode="sample").source_status()
        assert status["common_cost"] == "sample"
        assert status["repair_reserve"] == "sample"

    def test_auto_without_key_reports_unavailable(self):
        status = Settings(data_mode="auto").source_status()
        assert status["apartment_list"] == "unavailable"

    def test_auto_with_key_reports_live(self):
        status = Settings(data_mode="auto", data_go_kr_api_key="k").source_status()
        assert status["common_cost"] == "live"

    def test_invalid_mode_rejected(self, monkeypatch):
        monkeypatch.setenv("KR_APT_DATA_MODE", "sometimes")
        with pytest.raises(ValueError):
            load_settings()

    def test_live_mode_flags(self):
        settings = Settings(data_mode="live", data_go_kr_api_key="k")
        assert settings.allow_sample_fallback is False
        assert settings.offline is False

    def test_auto_mode_allows_fallback(self):
        assert Settings(data_mode="auto").allow_sample_fallback is True

    def test_server_exposes_instructions(self):
        for name in EXPECTED_TOOLS:
            assert name in server_module.INSTRUCTIONS

    def test_instructions_warn_about_sample_mode(self):
        assert "sample" in server_module.INSTRUCTIONS

    def test_health_reports_data_mode(self):
        assert server_module._LazySettings.data_mode() in {"auto", "live", "sample", "fixture"}
