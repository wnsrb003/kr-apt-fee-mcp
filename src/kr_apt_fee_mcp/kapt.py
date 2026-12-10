"""K-apt (공동주택관리정보시스템) Open API client.

Endpoints are grouped by the data.go.kr 주택건설운영과 services the tools need:

    AptListService4                     단지 목록      (5 operations)
    AptBasisInfoServiceV5               단지 기본정보   (2 operations)
    AptCmnuseManageCostServiceV3        공용관리비      (10 operations)
    AptIndvdlzManageCostServiceV3       개별사용료      (4 operations)
    AptRepairsCostServiceV3             장기수선충당금   (4 operations)

There is no single "관리비" endpoint: each cost category is its own operation, so a
month's bill is one call per category. The operation names in ``COMMON_OPS`` /
``INDIVIDUAL_OPS`` / ``REPAIR_OPS`` were verified against the data.go.kr gateway —
calling a name that does not exist answers ``returnReasonCode 12`` while a real
but unapproved operation answers ``30`` — so the registry is evidence, not a guess.

Parsing notes that matter for correctness:
  * amounts arrive as strings; ``""`` means *not reported*, which is not 0.
  * ``items.item`` is an object for one row and a list for many.
  * a failed request is HTTP 400/403 with an XML or JSON error body, so the body
    is parsed for the provider's own ``returnReasonCode``.
"""

from __future__ import annotations

import asyncio
import json
import logging
import xml.etree.ElementTree as ET
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from typing import Any

from .cache import TTLCache
from .calc import to_number
from .config import API_BASE, Settings
from .http import HttpClient, UpstreamError

log = logging.getLogger(__name__)

#: Pause between list pages. One page is ~0.3s of latency, so this keeps a
#: 개발계정 key under the gateway's per-second quota (see ``_get_parsed_polite``).
PAGE_PAUSE_SECONDS = 0.08


# --------------------------------------------------------------------------- specs
@dataclass(frozen=True)
class OpSpec:
    """One cost category = one data.go.kr operation."""

    key: str
    label_ko: str
    label_en: str
    op: str
    fields: tuple[str, ...]
    note: str = ""
    is_rate: bool = False


COMMON_OPS: tuple[OpSpec, ...] = (
    OpSpec(
        "labor",
        "인건비",
        "Personnel",
        "getHsmpLaborCostInfoV3",
        (
            "pay",
            "sundryCost",
            "bonus",
            "pension",
            "accidentPremium",
            "employPremium",
            "nationalPension",
            "healthPremium",
            "welfareBenefit",
        ),
        "급여·제수당·상여·퇴직금·4대보험·복리후생비 합",
    ),
    OpSpec(
        "office",
        "제사무비",
        "Office expenses",
        "getHsmpOfcrkCostInfoV3",
        ("officeSupply", "bookSupply", "transportCost"),
        "사무용품·도서인쇄·여비교통비",
    ),
    OpSpec(
        "tax",
        "제세공과금",
        "Taxes & public dues",
        "getHsmpTaxdueInfoV3",
        ("electCost", "telCost", "postageCost", "taxrestCost"),
        "단지 공용 전기·통신·우편·세금",
    ),
    OpSpec("clothing", "피복비", "Uniforms", "getHsmpClothingCostInfoV3", ("clothesCost", "clothingCost")),
    OpSpec(
        "vehicle",
        "차량유지비",
        "Vehicle upkeep",
        "getHsmpVhcleMntncCostInfoV3",
        ("fuelCost", "refairCost", "carInsurance", "carEtc"),
        "연료·수리·보험·기타",
    ),
    OpSpec(
        "other",
        "그 밖의 부대비용",
        "Other operating",
        "getHsmpEtcCostInfoV3",
        ("careItemCost", "accountingCost", "hiddenCost"),
        "관리용품·전문가자문·잡비",
    ),
    OpSpec("cleaning", "청소비", "Cleaning", "getHsmpCleaningCostInfoV3", ("cleaningCost", "cleanCost")),
    OpSpec("guard", "경비비", "Security", "getHsmpGuardCostInfoV3", ("guardCost", "securityCost")),
    OpSpec(
        "disinfection", "소독비", "Disinfection", "getHsmpDisinfectionCostInfoV3", ("disinfectionCost", "disinfectCost")
    ),
    OpSpec(
        "elevator",
        "승강기유지비",
        "Elevator upkeep",
        "getHsmpElevatorMntncCostInfoV3",
        ("elevatorMntncCost", "elevatorCost", "elevCost"),
    ),
)

INDIVIDUAL_OPS: tuple[OpSpec, ...] = (
    OpSpec("heating", "난방비", "Heating", "getHsmpHeatCostInfoV3", ("heatC", "heatP"), "공용+전용 합"),
    OpSpec("hot_water", "급탕비", "Hot water", "getHsmpHotWaterCostInfoV3", ("waterHotC", "waterHotP"), "공용+전용 합"),
    OpSpec("water", "수도료", "Water", "getHsmpWaterCostInfoV3", ("waterCoolC", "waterCoolP"), "상수도+하수도 합"),
    OpSpec(
        "electricity", "전기료", "Electricity", "getHsmpElectricityCostInfoV3", ("electC", "electP"), "공용+전용 합"
    ),
)

REPAIR_OPS: tuple[OpSpec, ...] = (
    OpSpec("monthly_levy", "월부과액", "Monthly levy", "getHsmpMonthFeeInfoV3", ("sLevy", "levy", "monthlyLevy")),
    OpSpec("monthly_spent", "월사용액", "Monthly spent", "getHsmpMonthRetalFeeInfoV3", ("sUse", "use", "monthlyUse")),
    OpSpec("balance", "충당금잔액", "Reserve balance", "getHsmpReserveBalanceInfoV3", ("sTot", "total", "balance")),
    OpSpec(
        "rate_percent",
        "적립요율",
        "Accumulation rate (%)",
        "getHsmpAccumulationTariffInfoV3",
        ("sPer", "per", "rate"),
        "부과액 대비 적립 비율",
        is_rate=True,
    ),
)

COMMON_SERVICE = f"{API_BASE}/AptCmnuseManageCostServiceV3"
INDIVIDUAL_SERVICE = f"{API_BASE}/AptIndvdlzManageCostServiceV3"
REPAIR_SERVICE = f"{API_BASE}/AptRepairsCostServiceV3"
BASIS_SERVICE = f"{API_BASE}/AptBasisInfoServiceV5"
LIST_SERVICE = f"{API_BASE}/AptListService4"

LIST_OPS = {
    "sido": f"{LIST_SERVICE}/getSidoAptList4",
    "sigungu": f"{LIST_SERVICE}/getSigunguAptList4",
    "legaldong": f"{LIST_SERVICE}/getLegaldongAptList4",
    "roadname": f"{LIST_SERVICE}/getRoadnameAptList4",
    "total": f"{LIST_SERVICE}/getTotalAptList4",
}
BASIS_BASE_OP = f"{BASIS_SERVICE}/getAphusBassInfoV5"
BASIS_DETAIL_OP = f"{BASIS_SERVICE}/getAphusDtlInfoV5"

#: data.go.kr 시도코드 (법정동코드 앞 2자리)
SIDO_CODES: dict[str, str] = {
    "서울": "11",
    "서울특별시": "11",
    "부산": "26",
    "부산광역시": "26",
    "대구": "27",
    "대구광역시": "27",
    "인천": "28",
    "인천광역시": "28",
    "광주": "29",
    "광주광역시": "29",
    "대전": "30",
    "대전광역시": "30",
    "울산": "31",
    "울산광역시": "31",
    "세종": "36",
    "세종특별자치시": "36",
    "경기": "41",
    "경기도": "41",
    "강원": "42",
    "강원특별자치도": "42",
    "강원도": "42",
    "충북": "43",
    "충청북도": "43",
    "충남": "44",
    "충청남도": "44",
    "전북": "45",
    "전북특별자치도": "45",
    "전라북도": "45",
    "전남": "46",
    "전라남도": "46",
    "경북": "47",
    "경상북도": "47",
    "경남": "48",
    "경상남도": "48",
    "제주": "50",
    "제주특별자치도": "50",
}

ERROR_HINTS: dict[str, tuple[str, str]] = {
    "30": (
        "이 인증키로 해당 API 활용신청이 승인되지 않았습니다. data.go.kr에서 5개 K-apt API 활용신청을 승인받으세요.",
        "The key is not approved for this API — apply for the K-apt datasets on data.go.kr.",
    ),
    "20": (
        "인증키가 없거나 권한이 없습니다. DATA_GO_KR_API_KEY 설정을 확인하세요.",
        "Missing key or permission denied — check DATA_GO_KR_API_KEY.",
    ),
    "12": (
        "해당 오퍼레이션이 없거나 폐기되었습니다(서비스 버전 변경 가능).",
        "The operation does not exist — the service version may have changed.",
    ),
    "22": ("일일 호출 한도를 초과했습니다.", "Daily call quota exceeded."),
    "23": ("초당 호출 한도를 초과했습니다. 잠시 후 다시 시도하세요.", "Per-second quota exceeded."),
    "10": ("요청 파라미터가 올바르지 않습니다.", "Invalid request parameter."),
    "05": ("기관 서버 응답 지연입니다.", "Upstream timed out."),
}


def explain_error(code: str | None, message: str | None = None) -> str:
    """Provider code → an actionable Korean sentence (with the raw message appended)."""
    if code is None:
        return message or "알 수 없는 오류"
    hint_ko, _ = ERROR_HINTS.get(str(code), ("공공데이터포털 오류입니다.", ""))
    if message:
        return f"{hint_ko} (code={code}, {message})"
    return f"{hint_ko} (code={code})"


# --------------------------------------------------------------------------- parsing
def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _xml_to_obj(element: ET.Element) -> Any:
    children = list(element)
    if not children:
        return (element.text or "").strip()
    grouped: dict[str, Any] = {}
    for child in children:
        name = _local(child.tag)
        value = _xml_to_obj(child)
        if name in grouped:
            if not isinstance(grouped[name], list):
                grouped[name] = [grouped[name]]
            grouped[name].append(value)
        else:
            grouped[name] = value
    return grouped


def parse_response(text: str) -> dict[str, Any]:
    """Turn a data.go.kr body into ``{"items", "error", "format", "total_count"}``.

    Handles the four shapes the gateway actually returns: JSON success, JSON
    error envelope, XML success, XML error envelope.
    """
    text = (text or "").strip()
    payload: Any = None
    fmt = "json"
    if text.startswith("<"):
        fmt = "xml"
        try:
            root = ET.fromstring(text)
            payload = {_local(root.tag): _xml_to_obj(root)}
        except ET.ParseError:
            return {"items": [], "error": (None, "unparseable XML body"), "format": fmt, "total_count": None}
    else:
        try:
            payload = json.loads(text)
        except json.JSONDecodeError:
            return {"items": [], "error": (None, "unparseable JSON body"), "format": fmt, "total_count": None}

    if not isinstance(payload, dict):
        return {"items": [], "error": (None, "unexpected body"), "format": fmt, "total_count": None}

    error = _extract_error(payload)
    items = _extract_items(payload)
    total = _extract_total(payload)
    return {"items": items, "error": error, "format": fmt, "total_count": total}


def _extract_error(payload: dict[str, Any]) -> tuple[str | None, str | None] | None:
    envelope = payload.get("OpenAPI_ServiceResponse")
    if isinstance(envelope, dict):
        header = envelope.get("cmmMsgHeader") or {}
        if isinstance(header, list):  # XML repeated node
            header = header[0] if header else {}
        code = header.get("returnReasonCode")
        message = header.get("returnAuthMsg") or header.get("errMsg")
        return (str(code) if code else None, message)
    response = payload.get("response")
    if isinstance(response, dict):
        header = response.get("header") or {}
        if isinstance(header, list):
            header = header[0] if header else {}
        code = header.get("resultCode")
        if code is not None and str(code) not in {"00", "0"}:
            return (str(code), header.get("resultMsg"))
    return None


def _extract_items(payload: dict[str, Any]) -> list[dict[str, Any]]:
    response = payload.get("response")
    body = response.get("body") if isinstance(response, dict) else None
    if not isinstance(body, dict):
        return []
    items = body.get("items")
    if items is None:
        # XML gives body.items = {"item": [...]} or body.item = ...
        items = {"item": body.get("item")} if body.get("item") is not None else None
    if isinstance(items, dict):
        row = items.get("item")
        if row is None:
            return []
        if isinstance(row, dict):
            return [row]
        if isinstance(row, list):
            return [r for r in row if isinstance(r, dict)]
        return []
    if isinstance(items, list):
        return [r for r in items if isinstance(r, dict)]
    return []


def _extract_total(payload: dict[str, Any]) -> int | None:
    response = payload.get("response")
    body = response.get("body") if isinstance(response, dict) else None
    if not isinstance(body, dict):
        return None
    total = to_number(body.get("totalCount"))
    return int(total) if total is not None else None


_RESERVED_FIELDS = {
    "kaptCode",
    "kaptName",
    "searchDate",
    "pageNo",
    "numOfRows",
    "resultCode",
    "resultMsg",
    "doroJuso",
    "bjdCode",
    "as1",
    "as2",
    "as3",
    "as4",
    "codeMgrNm",
}


def amount_from_row(row: dict[str, Any], fields: Sequence[str]) -> tuple[float | None, list[str], bool]:
    """Sum the declared amount fields of one row.

    Returns ``(amount, used_fields, heuristic)``. When none of the declared field
    names exist — the service version was renamed — every numeric field except the
    identity ones is summed and ``heuristic`` is True, so the answer can say its
    field mapping was inferred instead of implied to be authoritative.
    """
    used: list[str] = []
    total = 0.0
    for name in fields:
        if name in row:
            value = to_number(row[name])
            if value is not None:
                used.append(name)
                total += value
    if used:
        return round(total, 2), used, False

    for name, raw in row.items():
        if name in _RESERVED_FIELDS:
            continue
        value = to_number(raw)
        if value is not None:
            used.append(name)
            total += value
    if used:
        return round(total, 2), used, True
    return None, [], False


# --------------------------------------------------------------------------- statuses
@dataclass
class SourceStatus:
    """How one data block was obtained — live, sample, partial or unavailable."""

    source: str
    status: str
    endpoint: str | None = None
    rows: int = 0
    error_code: str | None = None
    error_message: str | None = None
    operations_ok: int = 0
    operations_failed: int = 0

    def ok(self) -> bool:
        return self.status in {"live", "sample"}

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "source": self.source,
            "status": self.status,
            "endpoint": self.endpoint,
            "rows": self.rows,
            "operations_ok": self.operations_ok,
            "operations_failed": self.operations_failed,
        }
        if self.error_code:
            out["error_code"] = self.error_code
            out["error_message"] = self.error_message
            out["hint"] = explain_error(self.error_code, self.error_message)
        return out


@dataclass
class ComplexInfo:
    kapt_code: str
    kapt_name: str | None = None
    address: str | None = None
    road_address: str | None = None
    bjd_code: str | None = None
    households: int | None = None
    dong_count: int | None = None
    ho_count: int | None = None
    approval_date: str | None = None
    management_type: str | None = None
    heating_type: str | None = None
    sale_type: str | None = None
    built_year: int | None = None
    billed_area_m2: float | None = None
    exclusive_area_m2: float | None = None
    total_floor_area_m2: float | None = None
    elevator_count: int | None = None
    parking_underground: int | None = None
    sido: str | None = None
    sigungu: str | None = None
    dong: str | None = None
    sample: bool = False

    @property
    def per_household_area_m2(self) -> float | None:
        if self.exclusive_area_m2 and self.households:
            return round(self.exclusive_area_m2 / self.households, 2)
        return None

    def to_dict(self) -> dict[str, Any]:
        return {
            "kapt_code": self.kapt_code,
            "kapt_name": self.kapt_name,
            "address": self.address,
            "road_address": self.road_address,
            "bjd_code": self.bjd_code,
            "sido": self.sido,
            "sigungu": self.sigungu,
            "dong": self.dong,
            "households": self.households,
            "dong_count": self.dong_count,
            "ho_count": self.ho_count,
            "approval_date": self.approval_date,
            "built_year": self.built_year,
            "management_type": self.management_type,
            "heating_type": self.heating_type,
            "sale_type": self.sale_type,
            "billed_area_m2": self.billed_area_m2,
            "exclusive_area_m2": self.exclusive_area_m2,
            "total_floor_area_m2": self.total_floor_area_m2,
            "per_household_exclusive_area_m2": self.per_household_area_m2,
            "elevator_count": self.elevator_count,
            "parking_underground": self.parking_underground,
            "sample": self.sample,
        }


@dataclass
class MonthFee:
    """One complex, one month: 공용관리비 + 개별사용료 + 장기수선충당금."""

    kapt_code: str
    month: str
    kapt_name: str | None = None
    common: dict[str, int | None] = field(default_factory=dict)
    individual: dict[str, int | None] = field(default_factory=dict)
    repair: dict[str, int | float | None] = field(default_factory=dict)
    details: dict[str, Any] = field(default_factory=dict)

    @property
    def common_total(self) -> int | None:
        values = [v for v in self.common.values() if v is not None]
        return sum(values) if values else None

    @property
    def individual_total(self) -> int | None:
        values = [v for v in self.individual.values() if v is not None]
        return sum(values) if values else None

    @property
    def repair_levy(self) -> int | None:
        value = self.repair.get("monthly_levy")
        return int(value) if isinstance(value, (int, float)) else None

    @property
    def total_fee(self) -> int | None:
        parts = [p for p in (self.common_total, self.individual_total, self.repair_levy) if p is not None]
        return sum(parts) if parts else None

    def to_dict(self) -> dict[str, Any]:
        return {
            "month": self.month,
            "kapt_code": self.kapt_code,
            "kapt_name": self.kapt_name,
            "common_cost": {k: v for k, v in self.common.items()},
            "common_cost_total_krw": self.common_total,
            "individual_use": dict(self.individual),
            "individual_use_total_krw": self.individual_total,
            "repair_reserve": dict(self.repair),
            "total_fee_krw": self.total_fee,
        }


def _label_map(specs: Iterable[OpSpec]) -> dict[str, dict[str, str]]:
    return {spec.key: {"label_ko": spec.label_ko, "label_en": spec.label_en, "op": spec.op} for spec in specs}


COMMON_LABELS = _label_map(COMMON_OPS)
INDIVIDUAL_LABELS = _label_map(INDIVIDUAL_OPS)
REPAIR_LABELS = _label_map(REPAIR_OPS)


# --------------------------------------------------------------------------- client
class KaptClient:
    """Live data.go.kr client with a per-call TTL cache and a concurrency cap."""

    def __init__(self, settings: Settings, http: HttpClient, cache: TTLCache | None = None) -> None:
        self.settings = settings
        self.http = http
        self.cache = cache or TTLCache()
        self._sema = asyncio.Semaphore(max(1, settings.max_concurrency))

    # ---- low level -------------------------------------------------------
    async def _get_parsed(self, url: str, params: dict[str, Any], source: str) -> dict[str, Any]:
        """Cached request returning the whole parsed body (items + totalCount)."""
        key = json.dumps([url, sorted((k, str(v)) for k, v in params.items())], ensure_ascii=False)
        cached = self.cache.get(key)
        if cached is not None:
            return cached
        if not self.settings.data_go_kr_api_key:
            raise UpstreamError(source, "no DATA_GO_KR_API_KEY configured", code="20")
        query = {"serviceKey": self.settings.data_go_kr_api_key, "_type": "json", **params}
        async with self._sema:
            text = await self.http.get_text(source, url, query)
        parsed = parse_response(text)
        if parsed["error"]:
            code, message = parsed["error"]
            raise UpstreamError(source, message or "provider error", code=code)
        self.cache.set(key, parsed, self.settings.cache_ttl_seconds)
        return parsed

    async def _get_parsed_polite(
        self, url: str, params: dict[str, Any], source: str, attempts: int = 3
    ) -> dict[str, Any]:
        """``_get_parsed`` with backoff for data.go.kr's per-second limit (code 23).

        A 개발계정 key tolerates only a few calls per second, so a burst of parallel
        page requests is rejected even though the same calls succeed one at a time.
        """
        delay = 0.6
        for attempt in range(1, attempts + 1):
            try:
                return await self._get_parsed(url, params, source)
            except UpstreamError as exc:
                if exc.code != "23" or attempt == attempts:
                    raise
                log.info("%s rate limited (code 23); retrying page in %.1fs", source, delay)
                await asyncio.sleep(delay)
                delay *= 2
        raise AssertionError("unreachable")

    async def _cached_call(self, url: str, params: dict[str, Any], source: str) -> list[dict[str, Any]]:
        return (await self._get_parsed(url, params, source))["items"]

    # ---- 단지 목록/기본정보 ----------------------------------------------
    async def list_complexes(
        self,
        *,
        kind: str,
        code: str | None,
        max_pages: int = 12,
        page_size: int = 100,
    ) -> tuple[list[dict[str, Any]], SourceStatus, int]:
        """List complexes one page at a time.

        data.go.kr pages are the only way to browse 22k complexes; ``numOfRows`` is
        kept at 100 because larger values are capped by the gateway for some
        datasets, which would silently skip rows on page 2.

        Pages are fetched sequentially with a short pause: firing them together
        trips the gateway's per-second quota (returnReasonCode 23) on a 개발계정 key,
        which used to send the whole search to the synthetic sample fallback.
        """
        url = LIST_OPS.get(kind, LIST_OPS["total"])
        param_name = {"sido": "sidoCode", "sigungu": "sigunguCode", "legaldong": "bjdCode", "roadname": "roadCode"}.get(
            kind
        )

        def params_for(page: int) -> dict[str, Any]:
            params: dict[str, Any] = {"pageNo": page, "numOfRows": page_size}
            if code and param_name:
                params[param_name] = code
            return params

        first = await self._get_parsed(url, params_for(1), "apartment_list")
        total = first["total_count"]
        rows: list[dict[str, Any]] = list(first["items"])
        if total and total > len(rows):
            wanted = min(max_pages, (total + page_size - 1) // page_size)
            for page in range(2, wanted + 1):
                batch = await self._get_parsed_polite(url, params_for(page), "apartment_list")
                rows.extend(batch["items"])
                await asyncio.sleep(PAGE_PAUSE_SECONDS)
        status = SourceStatus(
            "apartment_list", "live", endpoint=url, rows=len(rows), operations_ok=1, operations_failed=0
        )
        return rows, status, total if total is not None else len(rows)

    async def basis(self, kapt_code: str) -> tuple[ComplexInfo | None, SourceStatus]:
        try:
            rows = await self._cached_call(BASIS_BASE_OP, {"kaptCode": kapt_code}, "apartment_basis")
        except UpstreamError as exc:
            return None, SourceStatus(
                "apartment_basis", "unavailable", endpoint=BASIS_BASE_OP, error_code=exc.code, error_message=exc.message
            )
        if not rows:
            return None, SourceStatus("apartment_basis", "unavailable", endpoint=BASIS_BASE_OP, rows=0)
        info = complex_from_row(rows[0], kapt_code=kapt_code)
        return info, SourceStatus("apartment_basis", "live", endpoint=BASIS_BASE_OP, rows=1, operations_ok=1)

    # ---- cost categories -------------------------------------------------
    async def _fetch_group(
        self,
        specs: Sequence[OpSpec],
        service: str,
        kapt_code: str,
        month: str,
        source: str,
    ) -> tuple[dict[str, int | float | None], dict[str, Any], SourceStatus]:
        async def one(spec: OpSpec):
            url = f"{service}/{spec.op}"
            try:
                rows = await self._cached_call(
                    url, {"kaptCode": kapt_code, "searchDate": month, "pageNo": 1, "numOfRows": 10}, source
                )
            except UpstreamError as exc:
                return spec, None, None, exc
            if not rows:
                return spec, None, [], None
            amount, used, heuristic = amount_from_row(rows[0], spec.fields)
            if amount is not None and not spec.is_rate:
                amount = int(round(amount))
            return spec, amount, (used, heuristic, rows[0].get("kaptName")), None

        results = await asyncio.gather(*(one(spec) for spec in specs))
        values: dict[str, int | float | None] = {}
        details: dict[str, Any] = {}
        ok = failed = 0
        first_error: UpstreamError | None = None
        name: str | None = None
        for spec, amount, meta, error in results:
            values[spec.key] = amount
            if error is not None:
                failed += 1
                first_error = first_error or error
                details[spec.key] = {
                    "label_ko": spec.label_ko,
                    "label_en": spec.label_en,
                    "op": spec.op,
                    "status": "unavailable",
                    "error_code": error.code,
                    "error_message": error.message,
                }
                continue
            ok += 1
            used, heuristic, row_name = meta if meta else ([], False, None)
            name = name or row_name
            details[spec.key] = {
                "label_ko": spec.label_ko,
                "label_en": spec.label_en,
                "op": spec.op,
                "status": "live",
                "fields_used": used,
                "field_mapping": "inferred" if heuristic else "declared",
            }
        if failed and ok:
            status = "partial"
        elif failed:
            status = "unavailable"
        else:
            status = "live"
        block = SourceStatus(
            source,
            status,
            endpoint=f"{service}",
            rows=ok,
            operations_ok=ok,
            operations_failed=failed,
            error_code=first_error.code if first_error else None,
            error_message=first_error.message if first_error else None,
        )
        details["_kapt_name"] = name
        return values, details, block

    async def month_fee(self, kapt_code: str, month: str) -> MonthFee:
        common_task = self._fetch_group(COMMON_OPS, COMMON_SERVICE, kapt_code, month, "common_cost")
        individual_task = self._fetch_group(INDIVIDUAL_OPS, INDIVIDUAL_SERVICE, kapt_code, month, "individual_cost")
        repair_task = self._fetch_group(REPAIR_OPS, REPAIR_SERVICE, kapt_code, month, "repair_reserve")
        (
            (common, common_details, common_status),
            (individual, individual_details, individual_status),
            (
                repair,
                repair_details,
                repair_status,
            ),
        ) = await asyncio.gather(common_task, individual_task, repair_task)

        repair_values: dict[str, int | float | None] = {
            "monthly_levy": repair.get("monthly_levy"),
            "monthly_spent": repair.get("monthly_spent"),
            "balance": repair.get("balance"),
            "rate_percent": (
                round(repair["rate_percent"], 2) if isinstance(repair.get("rate_percent"), (int, float)) else None
            ),
        }
        name = (
            common_details.get("_kapt_name") or individual_details.get("_kapt_name") or repair_details.get("_kapt_name")
        )
        for details in (common_details, individual_details, repair_details):
            details.pop("_kapt_name", None)
        return MonthFee(
            kapt_code=kapt_code,
            month=month,
            kapt_name=name,
            common=common,
            individual=individual,
            repair=repair_values,
            details={
                "common_cost": common_details,
                "individual_cost": individual_details,
                "repair_reserve": repair_details,
                "blocks": {
                    "common_cost": common_status.to_dict(),
                    "individual_cost": individual_status.to_dict(),
                    "repair_reserve": repair_status.to_dict(),
                },
            },
        )

    async def repair_detail(
        self, kapt_code: str, month: str
    ) -> tuple[dict[str, int | float | None], dict, SourceStatus]:
        values, details, status = await self._fetch_group(
            REPAIR_OPS, REPAIR_SERVICE, kapt_code, month, "repair_reserve"
        )
        details.pop("_kapt_name", None)
        return values, details, status


# --------------------------------------------------------------------------- row → object
def complex_from_row(row: dict[str, Any], *, kapt_code: str | None = None) -> ComplexInfo:
    approval = str(row.get("kaptUsedate") or "").strip()
    built_year: int | None = None
    if len(approval) >= 4 and approval[:4].isdigit():
        built_year = int(approval[:4])
    return ComplexInfo(
        kapt_code=str(row.get("kaptCode") or kapt_code or ""),
        kapt_name=row.get("kaptName"),
        address=row.get("kaptAddr"),
        road_address=row.get("doroJuso"),
        bjd_code=str(row.get("bjdCode") or "") or None,
        households=_as_int(row.get("kaptdaCnt")),
        dong_count=_as_int(row.get("kaptDongCnt")),
        ho_count=_as_int(row.get("hoCnt")),
        approval_date=approval or None,
        built_year=built_year,
        management_type=row.get("codeMgrNm") or row.get("codeMgr"),
        heating_type=row.get("codeHeatNm"),
        sale_type=row.get("codeSaleNm"),
        billed_area_m2=_as_float(row.get("kaptMarea")),
        exclusive_area_m2=_as_float(row.get("privArea")),
        total_floor_area_m2=_as_float(row.get("kaptTarea")),
        elevator_count=_as_int(row.get("kaptdEcnt")),
        parking_underground=_as_int(row.get("kaptdPcntu")),
        sido=row.get("as1"),
        sigungu=row.get("as2"),
        dong=row.get("as3"),
    )


def _as_int(value: Any) -> int | None:
    number = to_number(value)
    return int(round(number)) if number is not None else None


def _as_float(value: Any) -> float | None:
    number = to_number(value)
    return round(float(number), 2) if number is not None else None


def list_row_to_complex(row: dict[str, Any]) -> ComplexInfo:
    """A 단지 목록 row carries only identity + address."""
    return ComplexInfo(
        kapt_code=str(row.get("kaptCode") or ""),
        kapt_name=row.get("kaptName"),
        address=None,
        road_address=row.get("doroJuso"),
        bjd_code=str(row.get("bjdCode") or "") or None,
        sido=row.get("as1"),
        sigungu=row.get("as2"),
        dong=row.get("as3"),
    )
