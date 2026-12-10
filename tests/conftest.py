"""Shared pytest fixtures.

Two worlds are exercised:

* ``sample_runtime`` — no network at all (``KR_APT_DATA_MODE=sample``), exactly
  what a deployment without an approved K-apt key serves.
* ``live_runtime`` — a fake data.go.kr behind ``httpx.MockTransport`` that returns
  the real response shapes (JSON envelope, one row per operation), so the live
  path is tested without a key.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from kr_apt_fee_mcp.config import Settings  # noqa: E402
from kr_apt_fee_mcp.deps import build_runtime, get_runtime, set_runtime  # noqa: E402

BASE = "https://apis.data.go.kr/1613000"

# --------------------------------------------------------------------------- fixtures data
BASIS_ROW: dict[str, Any] = {
    "kaptCode": "A10021295",
    "kaptName": "테스트아파트",
    "kaptAddr": "서울특별시 종로구 내수동 73-테스트아파트",
    "doroJuso": "서울특별시 종로구 새문안로3길 23",
    "bjdCode": "1111011800",
    "codeMgrNm": "위탁관리",
    "codeHeatNm": "개별난방",
    "codeSaleNm": "분양",
    "kaptdaCnt": "1000",
    "kaptDongCnt": "8",
    "hoCnt": "1000",
    "kaptUsedate": "20040517",
    "kaptMarea": "100000.0",
    "privArea": "70000.0",
    "kaptTarea": "150000.0",
    "kaptdEcnt": "12",
    "kaptdPcntu": "900",
}

LIST_ROWS: list[dict[str, Any]] = [
    {
        "kaptCode": "A10021295",
        "kaptName": "테스트아파트",
        "bjdCode": "1111011800",
        "as1": "서울특별시",
        "as2": "종로구",
        "as3": "내수동",
    },
    {
        "kaptCode": "A10021652",
        "kaptName": "테스트파크팰리스",
        "bjdCode": "1111011800",
        "as1": "서울특별시",
        "as2": "종로구",
        "as3": "내수동",
    },
    {
        "kaptCode": "A10030000",
        "kaptName": "다른단지",
        "bjdCode": "1168010600",
        "as1": "서울특별시",
        "as2": "강남구",
        "as3": "대치동",
    },
]

COMMON_ROWS: dict[str, dict[str, Any]] = {
    "getHsmpLaborCostInfoV3": {
        "kaptCode": "A10021295",
        "kaptName": "테스트아파트",
        "pay": "100000000",
        "sundryCost": "10000000",
        "bonus": "0",
        "pension": "8000000",
        "accidentPremium": "1000000",
        "employPremium": "1000000",
        "nationalPension": "4000000",
        "healthPremium": "3000000",
        "welfareBenefit": "2000000",
    },
    "getHsmpOfcrkCostInfoV3": {
        "kaptCode": "A10021295",
        "officeSupply": "6000000",
        "bookSupply": "2000000",
        "transportCost": "1000000",
    },
    "getHsmpTaxdueInfoV3": {
        "kaptCode": "A10021295",
        "electCost": "10000000",
        "telCost": "1000000",
        "postageCost": "500000",
        "taxrestCost": "3000000",
    },
    "getHsmpClothingCostInfoV3": {"kaptCode": "A10021295", "clothesCost": "500000"},
    "getHsmpVhcleMntncCostInfoV3": {
        "kaptCode": "A10021295",
        "fuelCost": "2000000",
        "refairCost": "1000000",
        "carInsurance": "500000",
        "carEtc": "200000",
    },
    "getHsmpEtcCostInfoV3": {
        "kaptCode": "A10021295",
        "careItemCost": "1500000",
        "accountingCost": "2000000",
        "hiddenCost": "800000",
    },
    "getHsmpCleaningCostInfoV3": {"kaptCode": "A10021295", "cleaningCost": "20000000"},
    "getHsmpGuardCostInfoV3": {"kaptCode": "A10021295", "guardCost": "40000000"},
    "getHsmpDisinfectionCostInfoV3": {"kaptCode": "A10021295", "disinfectionCost": "2000000"},
    "getHsmpElevatorMntncCostInfoV3": {"kaptCode": "A10021295", "elevatorMntncCost": "8000000"},
}

INDIVIDUAL_ROWS: dict[str, dict[str, Any]] = {
    "getHsmpHeatCostInfoV3": {"kaptCode": "A10021295", "heatC": "30000000", "heatP": "5000000"},
    "getHsmpHotWaterCostInfoV3": {"kaptCode": "A10021295", "waterHotC": "8000000", "waterHotP": "0"},
    "getHsmpWaterCostInfoV3": {"kaptCode": "A10021295", "waterCoolC": "6000000", "waterCoolP": "0"},
    "getHsmpElectricityCostInfoV3": {"kaptCode": "A10021295", "electC": "20000000", "electP": "0"},
}

REPAIR_ROWS: dict[str, dict[str, Any]] = {
    "getHsmpMonthFeeInfoV3": {"kaptCode": "A10021295", "kaptName": "테스트아파트", "sLevy": 7000000},
    "getHsmpMonthRetalFeeInfoV3": {"kaptCode": "A10021295", "sUse": 2000000},
    "getHsmpReserveBalanceInfoV3": {"kaptCode": "A10021295", "sTot": 300000000},
    "getHsmpAccumulationTariffInfoV3": {"kaptCode": "A10021295", "sPer": 2.5},
}


def envelope(items: list[dict[str, Any]] | dict[str, Any], *, total: int | None = None) -> dict[str, Any]:
    rows = items if isinstance(items, list) else [items]
    return {
        "response": {
            "header": {"resultCode": "00", "resultMsg": "NORMAL SERVICE."},
            "body": {
                "items": {"item": rows} if rows else "",
                "numOfRows": len(rows),
                "pageNo": 1,
                "totalCount": total if total is not None else len(rows),
            },
        }
    }


def error_body(code: str = "30", message: str = "등록되지 않은 서비스키") -> dict[str, Any]:
    return {
        "OpenAPI_ServiceResponse": {
            "cmmMsgHeader": {
                "errMsg": "SERVICE_KEY_IS_NOT_REGISTERED_ERROR",
                "returnAuthMsg": message,
                "returnReasonCode": code,
            }
        }
    }


def make_handler(
    *,
    error_code: str | None = None,
    fail_ops: set[str] | None = None,
    list_pages: dict[int, list[dict[str, Any]]] | None = None,
    calls: list[str] | None = None,
):
    """A fake K-apt gateway that answers exactly like data.go.kr."""

    fail_ops = fail_ops or set()
    served = calls if calls is not None else []

    def handler(request: httpx.Request) -> httpx.Response:
        op = request.url.path.rsplit("/", 1)[-1]
        served.append(op)
        if error_code:
            return httpx.Response(400, json=error_body(error_code), headers={"content-type": "application/json"})
        if op in fail_ops:
            return httpx.Response(500, text="upstream boom")
        if op in {"getSigunguAptList4", "getTotalAptList4", "getSidoAptList4", "getLegaldongAptList4"}:
            page = int(request.url.params.get("pageNo", "1"))
            rows = (list_pages or {1: LIST_ROWS}).get(page, [])
            total = sum(len(v) for v in (list_pages or {1: LIST_ROWS}).values())
            return httpx.Response(200, json=envelope(rows, total=total))
        if op == "getAphusBassInfoV5":
            return httpx.Response(200, json=envelope([BASIS_ROW]))
        if op in COMMON_ROWS:
            return httpx.Response(200, json=envelope([{**COMMON_ROWS[op], "searchDate": "202610"}]))
        if op in INDIVIDUAL_ROWS:
            return httpx.Response(200, json=envelope([{**INDIVIDUAL_ROWS[op], "searchDate": "202610"}]))
        if op in REPAIR_ROWS:
            return httpx.Response(200, json=envelope([{**REPAIR_ROWS[op], "searchDate": "202610"}]))
        return httpx.Response(400, json=error_body("12", "해당 오픈API 서비스가 없거나 폐기됨"))

    return httpx.MockTransport(handler)


# --------------------------------------------------------------------------- fixtures
@pytest.fixture
def sample_settings() -> Settings:
    return Settings(data_mode="sample")


@pytest.fixture
def sample_runtime(sample_settings):
    rt = build_runtime(sample_settings)
    set_runtime(rt)
    try:
        yield rt
    finally:
        set_runtime(None)


@pytest.fixture
def live_runtime():
    calls: list[str] = []
    rt = build_runtime(
        Settings(data_mode="live", data_go_kr_api_key="test-key", cache_ttl_seconds=0),
        transport=make_handler(calls=calls),
    )
    rt.calls = calls  # type: ignore[attr-defined]
    set_runtime(rt)
    try:
        yield rt
    finally:
        set_runtime(None)


@pytest.fixture
def auto_runtime():
    """auto + a key the K-apt datasets do not know yet (code 30) → sample fallback."""
    rt = build_runtime(
        Settings(data_mode="auto", data_go_kr_api_key="unapproved-key", cache_ttl_seconds=0),
        transport=make_handler(error_code="30"),
    )
    set_runtime(rt)
    try:
        yield rt
    finally:
        set_runtime(None)


@pytest.fixture
def runtime(live_runtime):
    return live_runtime


def json_text(payload: dict[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False)


def runtime_with(transport: httpx.MockTransport, **overrides) -> Any:
    cache_ttl = overrides.pop("cache_ttl_seconds", 0)
    settings = Settings(
        data_mode=overrides.pop("data_mode", "live"),
        data_go_kr_api_key=overrides.pop("data_go_kr_api_key", "test-key"),
        cache_ttl_seconds=cache_ttl,
        **overrides,
    )
    return build_runtime(settings, transport=transport)


__all__ = [
    "BASE",
    "BASIS_ROW",
    "LIST_ROWS",
    "COMMON_ROWS",
    "INDIVIDUAL_ROWS",
    "REPAIR_ROWS",
    "envelope",
    "error_body",
    "make_handler",
    "json_text",
    "runtime_with",
    "get_runtime",
]
