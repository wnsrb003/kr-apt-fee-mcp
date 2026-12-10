"""MCP server entry point.

Transport: Streamable HTTP at ``/mcp`` (MCPize default), health at ``/health``.
Set ``KAFMCP_TRANSPORT=stdio`` to run over stdio for a local MCP client.
"""

from __future__ import annotations

import contextlib
import logging
import os
import signal
from typing import Any

from fastmcp import FastMCP
from starlette.requests import Request
from starlette.responses import JSONResponse

from . import __version__
from .config import get_settings
from .tools import (
    calculate_long_term_repair_refund,
    compare_apt_maintenance_fees,
    get_apt_maintenance_fee,
    get_fee_item_glossary,
    search_apartment_complex,
)

logging.basicConfig(
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    level=os.getenv("LOG_LEVEL", "INFO"),
)
logging.getLogger("httpx").setLevel(logging.WARNING)
log = logging.getLogger("kr_apt_fee_mcp")

INSTRUCTIONS = r"""
Korean apartment management fees (아파트 관리비) for AI agents.

Use these tools whenever a user asks about 아파트 관리비 / 관리비 / 공용관리비 / 개별사용료 /
장기수선충당금 / ㎡당 관리비 / 전세·월세 퇴거 정산, or in English "what is the maintenance fee
for this apartment", "is this 단지 expensive for its size", "how much 장기수선충당금 do I get back".

- search_apartment_complex        단지명·지역으로 K-apt 단지코드(kaptCode) 찾기
- get_apt_maintenance_fee         단지·월별 공용관리비 항목 + 개별사용료 + 장기수선충당금, ₩/㎡, 세대당, 추이
- calculate_long_term_repair_refund  퇴거 시 임대인에게 청구할 장기수선충당금 정산액(일할) + 법적 근거·체크리스트
- compare_apt_maintenance_fees   단지 1~5개 또는 한 단지의 계절별 비교(중위값 대비 지수·순위)
- get_fee_item_glossary          관리비 항목이 무엇이고 누가 부담하는지

Every answer carries verdict, data_mode ("live" or "sample"), the source status of each data
block, and a disclaimer. K-apt publishes complex-level totals only: ㎡당·세대당 amounts are
derived, and 개별사용료 follows usage rather than area — say so instead of presenting a derived
number as an official one. If data_mode is "sample", the numbers are synthetic; tell the user
they are a demonstration and that the K-apt API application is still pending.
""".strip()


class _LazySettings:
    """Settings are read on first use so the module imports without env vars."""

    @staticmethod
    def source_status() -> dict[str, str]:
        try:
            return get_settings().source_status()
        except Exception as exc:  # pragma: no cover - config guard
            return {"config_error": str(exc)}

    @staticmethod
    def data_mode() -> str:
        try:
            return get_settings().data_mode
        except Exception:  # pragma: no cover - config guard
            return "unknown"


mcp = FastMCP("kr-apt-fee-mcp", version=__version__, instructions=INSTRUCTIONS)

_READ_ONLY = {
    "readOnlyHint": True,
    "openWorldHint": True,
    "idempotentHint": True,
    "destructiveHint": False,
}

TOOL_METADATA: dict[str, dict[str, Any]] = {
    "search_apartment_complex": {
        "title": "Find a K-apt complex code (단지 검색)",
        "tags": {"kapt", "apartment", "korea", "search", "real-estate"},
    },
    "get_apt_maintenance_fee": {
        "title": "Monthly management fee (관리비 조회·㎡당 단가)",
        "tags": {"kapt", "maintenance-fee", "korea", "관리비", "real-estate"},
    },
    "calculate_long_term_repair_refund": {
        "title": "Long-term repair reserve refund (장기수선충당금 정산)",
        "tags": {"kapt", "장기수선충당금", "lease", "refund", "korea"},
    },
    "compare_apt_maintenance_fees": {
        "title": "Compare fees across complexes or seasons (단지·계절 비교)",
        "tags": {"kapt", "comparison", "maintenance-fee", "korea"},
    },
    "get_fee_item_glossary": {
        "title": "Management-fee item glossary (관리비 항목 사전)",
        "tags": {"kapt", "glossary", "관리비", "korea"},
    },
}


def _register(fn, name: str) -> None:
    metadata = TOOL_METADATA[name]
    mcp.tool(
        name=name,
        title=metadata["title"],
        description=fn.__doc__.strip() if fn.__doc__ else None,
        tags=metadata["tags"],
        annotations=_READ_ONLY,
    )(fn)


_register(search_apartment_complex, "search_apartment_complex")
_register(get_apt_maintenance_fee, "get_apt_maintenance_fee")
_register(calculate_long_term_repair_refund, "calculate_long_term_repair_refund")
_register(compare_apt_maintenance_fees, "compare_apt_maintenance_fees")
_register(get_fee_item_glossary, "get_fee_item_glossary")


@mcp.custom_route("/health", methods=["GET"])
async def health_check(request: Request) -> JSONResponse:
    return JSONResponse(
        {
            "status": "healthy",
            "service": "kr-apt-fee-mcp",
            "version": __version__,
            "data_mode": _LazySettings.data_mode(),
            "sources": _LazySettings.source_status(),
        }
    )


@mcp.custom_route("/", methods=["GET"])
async def root(request: Request) -> JSONResponse:
    return JSONResponse(
        {
            "service": "kr-apt-fee-mcp",
            "mcp_endpoint": "/mcp",
            "tools": list(TOOL_METADATA),
            "docs": "https://github.com/wnsrb003/kr-apt-fee-mcp",
        }
    )


@mcp.custom_route("/.well-known/mcp/server-card.json", methods=["GET"])
async def server_card(request: Request) -> JSONResponse:
    """Static Smithery/MCP registry card (tools are also discoverable via initialize)."""
    tools = []
    for name, metadata in TOOL_METADATA.items():
        schema: dict[str, Any] = {"type": "object"}
        try:
            tool = await mcp.local_provider.get_tool(name)  # type: ignore[attr-defined]
            schema = getattr(tool, "parameters", None) or schema
        except Exception:  # pragma: no cover - registry introspection is best effort
            pass
        tools.append({"name": name, "title": metadata["title"], "inputSchema": schema})
    return JSONResponse(
        {
            "serverInfo": {"name": "kr-apt-fee-mcp", "version": __version__},
            "authentication": {"required": False, "schemes": []},
            "tools": tools,
            "resources": [],
            "prompts": [],
        }
    )


def main() -> None:
    transport = os.getenv("KAFMCP_TRANSPORT", os.getenv("MCP_TRANSPORT", "http")).strip().lower()
    log.info(
        "starting kr-apt-fee-mcp %s (transport=%s) sources=%s",
        __version__,
        transport,
        _LazySettings.source_status(),
    )

    def handle_sigterm(*_: object) -> None:
        raise SystemExit(0)

    with contextlib.suppress(ValueError):  # not in the main thread
        signal.signal(signal.SIGTERM, handle_sigterm)

    if transport == "stdio":
        mcp.run(transport="stdio", show_banner=False)
    else:
        mcp.run(
            transport="http",
            host="0.0.0.0",
            port=int(os.getenv("PORT", "8080")),
            show_banner=False,
        )


if __name__ == "__main__":
    main()
