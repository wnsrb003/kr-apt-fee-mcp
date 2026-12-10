"""The five MCP tools.

Every tool answers with the same envelope so an agent can branch on ``verdict``
and ``data_mode`` without parsing prose:

    tool, query, verdict, data_mode, as_of, summary, summary_ko,
    next_steps, warnings, disclaimer, sources, result

``data_mode`` is one of ``live`` / ``sample`` / ``mixed`` / ``unavailable`` and is
the honest answer to "where did these numbers come from". A sample answer always
carries ``fallback_reason`` and a warning, because a synthetic figure that looks
published is worse than no figure at all.

Verdict vocabulary
    search_apartment_complex          found | not_found | unavailable
    get_apt_maintenance_fee           ok | partial | unavailable
    calculate_long_term_repair_refund ok | needs_input | unavailable
    compare_apt_maintenance_fees      ok | partial | unavailable
    get_fee_item_glossary             ok
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Annotated, Any

from pydantic import Field

from . import calc
from .calc import (
    KST,
    compare_metrics,
    estimate_monthly_fee,
    levy_per_m2_from_complex,
    monthly_levy_from_per_m2,
    parse_date,
    parse_month,
    per_household,
    per_m2,
    percent_share,
    prorate_levy,
    recent_months,
    refund_by_month_count,
    summarise,
)
from .calc import (
    group_by_season as group_months_by_season,
)
from .deps import Runtime, get_runtime
from .http import UpstreamError
from .kapt import (
    COMMON_LABELS,
    INDIVIDUAL_LABELS,
    REPAIR_LABELS,
    SIDO_CODES,
    ComplexInfo,
    MonthFee,
    explain_error,
    list_row_to_complex,
)
from .samples import normalise

log = logging.getLogger(__name__)

DISCLAIMER = (
    "공개된 공동주택 관리비 정보를 조회·계산한 참고 자료입니다. 실제 부과액은 관리사무소 부과내역서가 기준이며, "
    "장기수선충당금 반환 청구의 법적 판단은 계약 내용과 판례에 따라 달라질 수 있습니다. 법률 자문이 아닙니다. "
    "/ Reference figures computed from published K-apt data, not an official statement or legal advice; "
    "the 관리사무소 부과내역서 and your lease decide the actual amount."
)

SOURCE_LIST = "공공데이터포털 국토교통부_공동주택 단지 목록제공 서비스 (15057332, AptListService4)"
SOURCE_BASIS = "공공데이터포털 국토교통부_공동주택 기본 정보제공 서비스 (15058453, AptBasisInfoServiceV5)"
SOURCE_COMMON = (
    "공공데이터포털 국토교통부_공동주택관리비(공용관리비)정보제공서비스 (15057937, AptCmnuseManageCostServiceV3)"
)
SOURCE_INDIVIDUAL = (
    "공공데이터포털 국토교통부_공동주택관리비(개별사용료)정보제공서비스 (15059469, AptIndvdlzManageCostServiceV3)"
)
SOURCE_REPAIR = "공공데이터포털 국토교통부_공동주택관리비(장기수선충당금)정보서비스 (15059160, AptRepairsCostServiceV3)"
SOURCE_SAMPLE = "내장 합성 샘플 데이터 (K-apt 공표값 아님 / synthetic, not published values)"
SOURCE_LAW = "공동주택관리법 제30조 · 같은 법 시행령 제31조 (장기수선충당금의 적립 및 적립기준)"
SOURCE_FEE_LAW = "공동주택관리법 시행령 제23조 (관리비 공개) · 주택법 시행령 별표 (관리비 항목)"

MAX_COMPARE = 5
SAMPLE_NOTICE = (
    "합성 샘플 데이터입니다. 실제 단지의 공표 관리비가 아니며, K-apt API 활용신청이 승인되면 실데이터로 바뀝니다. "
    "/ Synthetic sample data — not published K-apt figures."
)


# --------------------------------------------------------------------------- annotations
KaptCode = Annotated[
    str,
    Field(description="K-apt 단지코드 (예: A10021295). search_apartment_complex로 먼저 찾으세요. / K-apt complex code"),
]
MonthArg = Annotated[
    str | None,
    Field(
        description="기준월 YYYYMM (예: 202610). 생략하면 가장 최근 공개월 / reference month, defaults to the latest"
    ),
]
AreaArg = Annotated[
    float | None,
    Field(description="전용면적 ㎡ (예: 84.97). 주면 세대 예상 관리비를 계산합니다. / exclusive area in ㎡"),
]


# --------------------------------------------------------------------------- helpers
def _now() -> str:
    return datetime.now(KST).isoformat(timespec="seconds")


def _mode_of(blocks: dict[str, dict[str, Any]]) -> str:
    # "not_requested" is a neutral marker (e.g. include_details=False), not a data state.
    statuses = {str(b.get("status")) for b in blocks.values() if b and b.get("status") != "not_requested"}
    if not statuses:
        return "unavailable"
    if statuses <= {"live"}:
        return "live"
    if statuses <= {"sample"}:
        return "sample"
    if statuses <= {"unavailable"}:
        return "unavailable"
    if "live" in statuses and "sample" in statuses:
        return "mixed"
    if "live" in statuses or "sample" in statuses:
        return "partial"
    return "unavailable"


def _block_error(blocks: dict[str, dict[str, Any]]) -> dict[str, Any] | None:
    for block in blocks.values():
        if block and block.get("error_code"):
            return block
    return None


def _sample_warning(reason: str | None) -> list[str]:
    warning = SAMPLE_NOTICE
    if reason:
        warning = f"{SAMPLE_NOTICE} (사유: {reason})"
    return [warning]


def _envelope(
    *,
    tool: str,
    query: dict[str, Any],
    verdict: str,
    blocks: dict[str, dict[str, Any]],
    summary: str,
    summary_ko: str,
    result: dict[str, Any],
    next_steps: Sequence[str] | None = None,
    warnings: Sequence[str] | None = None,
    data_mode: str | None = None,
    fallback_reason: str | None = None,
) -> dict[str, Any]:
    mode = data_mode or _mode_of(blocks)
    envelope: dict[str, Any] = {
        "tool": tool,
        "query": query,
        "verdict": verdict,
        "data_mode": mode,
        "as_of": _now(),
        "summary": summary,
        "summary_ko": summary_ko,
        "result": result,
        "next_steps": list(next_steps or []),
        "warnings": [w for w in (warnings or []) if w],
        "sources": blocks,
        "disclaimer": DISCLAIMER,
    }
    if fallback_reason:
        envelope["fallback_reason"] = fallback_reason
    return envelope


def _complex_block(info: ComplexInfo | None, status: str) -> dict[str, Any]:
    return {
        "source": "apartment_basis",
        "status": status,
        "endpoint": SOURCE_BASIS if status != "sample" else SOURCE_SAMPLE,
        "rows": 1 if info else 0,
    }


# --------------------------------------------------------------------------- resolution
@dataclass
class Resolution:
    """One complex's fees plus where the numbers came from."""

    kapt_code: str
    mode: str = "unavailable"
    info: ComplexInfo | None = None
    fees: list[MonthFee] = field(default_factory=list)
    months: list[str] = field(default_factory=list)
    blocks: dict[str, dict[str, Any]] = field(default_factory=dict)
    fallback_reason: str | None = None
    missing_months: list[str] = field(default_factory=list)
    substituted: bool = False

    @property
    def has_data(self) -> bool:
        return any(fee.common_total is not None or fee.repair_levy is not None for fee in self.fees)


def _sample_resolution(runtime: Runtime, kapt_code: str, months: list[str], reason: str | None) -> Resolution:
    store = runtime.samples
    available = store.available_months(kapt_code)
    if not available:
        return Resolution(
            kapt_code=kapt_code,
            mode="unavailable",
            months=months,
            blocks={
                "common_cost": {
                    "source": "common_cost",
                    "status": "unavailable",
                    "endpoint": SOURCE_SAMPLE,
                    "error_message": "샘플 데이터에 없는 단지코드입니다.",
                },
                "individual_cost": {"source": "individual_cost", "status": "unavailable", "endpoint": SOURCE_SAMPLE},
                "repair_reserve": {"source": "repair_reserve", "status": "unavailable", "endpoint": SOURCE_SAMPLE},
            },
            fallback_reason=reason,
        )

    substituted = False
    selected = [m for m in months if m in available]
    if not selected:
        selected = available[-len(months) :] if len(months) <= len(available) else available
        substituted = True
    missing = [m for m in months if m not in available]
    fees = [fee for fee in (store.month_fee(kapt_code, m) for m in selected) if fee is not None]
    blocks: dict[str, dict[str, Any]] = {}
    if fees:
        blocks = {key: dict(value) for key, value in fees[0].details["blocks"].items()}
    return Resolution(
        kapt_code=kapt_code,
        mode="sample",
        info=store.complex(kapt_code),
        fees=fees,
        months=selected,
        blocks=blocks,
        fallback_reason=reason,
        missing_months=missing,
        substituted=substituted,
    )


async def _resolve(runtime: Runtime, kapt_code: str, months: list[str]) -> Resolution:
    """Live when possible, sample when the key cannot read K-apt, never a guess."""
    code = str(kapt_code).strip().upper()
    if runtime.settings.offline or not runtime.settings.live_possible:
        reason = "KR_APT_DATA_MODE=sample" if runtime.settings.offline else "DATA_GO_KR_API_KEY 없음"
        return _sample_resolution(runtime, code, months, reason)

    fee_tasks = [runtime.kapt.month_fee(code, month) for month in months]
    info_task = runtime.kapt.basis(code)
    fees, (info, basis_status) = await asyncio.gather(asyncio.gather(*fee_tasks), info_task)
    fees = list(fees)
    blocks: dict[str, dict[str, Any]] = {}
    if fees:
        blocks = {key: dict(value) for key, value in fees[0].details["blocks"].items()}
    if info is not None:
        blocks["apartment_basis"] = basis_status.to_dict()

    resolution = Resolution(
        kapt_code=code,
        mode="live",
        info=info,
        fees=fees,
        months=months,
        blocks=blocks,
    )
    if resolution.has_data or not runtime.settings.allow_sample_fallback:
        return resolution

    error = _block_error(blocks)
    reason = (
        f"K-apt API 호출 실패: {explain_error(error.get('error_code'), error.get('error_message'))}"
        if error
        else "K-apt API가 데이터를 반환하지 않았습니다."
    )
    return _sample_resolution(runtime, code, months, reason)


def _labels() -> dict[str, dict[str, str]]:
    return {
        "common_cost": {key: value["label_ko"] for key, value in COMMON_LABELS.items()},
        "individual_use": {key: value["label_ko"] for key, value in INDIVIDUAL_LABELS.items()},
        "repair_reserve": {key: value["label_ko"] for key, value in REPAIR_LABELS.items()},
    }


def _month_entry(fee: MonthFee, info: ComplexInfo | None, *, exclusive_area_m2: float | None = None) -> dict[str, Any]:
    billed = info.billed_area_m2 if info else None
    exclusive = info.exclusive_area_m2 if info else None
    households = info.households if info else None
    common_total = fee.common_total
    total = fee.total_fee

    entry = fee.to_dict()
    entry["per_m2"] = {
        "common_cost_billed_area": per_m2(common_total, billed),
        "common_cost_exclusive_area": per_m2(common_total, exclusive),
        "total_fee_billed_area": per_m2(total, billed),
        "total_fee_exclusive_area": per_m2(total, exclusive),
        "repair_levy_exclusive_area": per_m2(fee.repair_levy, exclusive),
    }
    entry["per_household"] = {
        "common_cost_krw": per_household(common_total, households),
        "individual_use_krw": per_household(fee.individual_total, households),
        "repair_levy_krw": per_household(fee.repair_levy, households),
        "total_fee_krw": per_household(total, households),
    }
    entry["shares_percent"] = {
        "common_cost": percent_share(common_total, total),
        "individual_use": percent_share(fee.individual_total, total),
        "repair_reserve": percent_share(fee.repair_levy, total),
    }
    if exclusive_area_m2:
        estimate = estimate_monthly_fee(
            common_total=common_total,
            repair_levy_total=fee.repair_levy,
            individual_total=fee.individual_total,
            households=households,
            billed_area_m2=billed,
            exclusive_area_m2=exclusive_area_m2,
        )
        entry["estimate"] = estimate.to_dict()
    return entry


def _trend(entries: list[dict[str, Any]]) -> dict[str, Any]:
    months = [entry["month"] for entry in entries]
    series = {
        "common_cost_per_m2": [entry["per_m2"]["common_cost_exclusive_area"] for entry in entries],
        "common_cost_total_krw": [entry["common_cost_total_krw"] for entry in entries],
        "total_fee_per_m2": [entry["per_m2"]["total_fee_exclusive_area"] for entry in entries],
        "repair_levy_per_m2": [entry["per_m2"]["repair_levy_exclusive_area"] for entry in entries],
        "per_household_total_krw": [entry["per_household"]["total_fee_krw"] for entry in entries],
    }
    trend: dict[str, Any] = {"months": months, "stats": {}}
    for name, values in series.items():
        trend["stats"][name] = summarise(values)
    if len(months) >= 2:
        trend["change"] = {}
        for name, values in series.items():
            clean = [v for v in values if v is not None]
            if len(clean) >= 2 and clean[0]:
                trend["change"][name] = {
                    "first": clean[0],
                    "last": clean[-1],
                    "percent": round((clean[-1] / clean[0] - 1) * 100, 1),
                }
    trend["by_season"] = group_months_by_season(months, series)
    return trend


def _data_caveats(res: Resolution) -> list[str]:
    caveats: list[str] = []
    if res.mode == "sample":
        caveats.extend(_sample_warning(res.fallback_reason))
    if res.missing_months:
        caveats.append(
            f"다음 월은 자료가 없습니다: {', '.join(res.missing_months)} / no data for: {', '.join(res.missing_months)}"
        )
    if res.substituted:
        caveats.append(
            f"요청한 월이 샘플 범위에 없어 샘플 최근 월({', '.join(res.months)})로 대체했습니다."
            " / Requested months are outside the sample range; the latest sample months were used."
        )
    if res.info and not res.info.exclusive_area_m2:
        caveats.append("단지 전용면적합(privArea)이 없어 ㎡당 단가는 부과면적 기준으로만 제공합니다.")
    if res.info and not res.info.households:
        caveats.append("세대수가 없어 세대당 금액을 계산하지 못했습니다.")
    if res.info is None:
        caveats.append(
            "단지 기본정보(면적·세대수)를 읽지 못해 ㎡당·세대당 금액을 계산하지 못했습니다. "
            "관리비 항목 금액은 단지 전체 기준입니다."
            " / Complex area and household count were unavailable, so unit and per-household figures are missing."
        )
    return caveats


# --------------------------------------------------------------------------- tool 1
def _score_name(name: str | None, needle: str) -> int:
    if not needle:
        return 1
    target = normalise(name)
    if not target:
        return 0
    if target == needle:
        return 100
    if target.startswith(needle):
        return 80
    if needle in target:
        return 60
    return 0


def _sido_code(value: str | None) -> str | None:
    if not value:
        return None
    text = str(value).strip()
    if text in SIDO_CODES.values():
        return text
    for name, code in SIDO_CODES.items():
        if name in text:
            return code
    return None


async def _live_search(
    runtime: Runtime,
    *,
    query: str | None,
    sido: str | None,
    sigungu: str | None,
    bjd_code: str | None,
    limit: int,
    max_pages: int | None,
) -> tuple[list[ComplexInfo], dict[str, Any], str | None]:
    kind, code = "total", None
    note: str | None = None
    if bjd_code:
        kind, code = "legaldong", str(bjd_code).strip()
    elif sigungu and str(sigungu).strip().isdigit():
        kind, code = "sigungu", str(sigungu).strip()
    elif sido:
        sido_code = _sido_code(sido)
        if sido_code:
            kind, code = "sido", sido_code
        else:
            note = f"'{sido}'를 시도명으로 인식하지 못해 전국 목록에서 검색했습니다."
    elif sigungu:
        note = "시군구는 5자리 법정동코드(예: 11680)로 지정해야 범위를 좁힐 수 있습니다. 전국 목록에서 검색했습니다."

    rows, status, total = await runtime.kapt.list_complexes(
        kind=kind, code=code, max_pages=max_pages or (30 if kind in {"total", "sido"} else 10)
    )
    needle = normalise(query)
    scored = [(row, _score_name(row.get("kaptName"), needle)) for row in rows]
    matched = [(row, score) for row, score in scored if score > 0]
    matched.sort(key=lambda item: (-item[1], str(item[0].get("kaptName") or "")))
    complexes = [list_row_to_complex(row) for row, _ in matched[:limit]]
    block = status.to_dict()
    block["scanned_rows"] = len(rows)
    block["total_count"] = total
    block["coverage_percent"] = round(len(rows) / total * 100, 1) if total else None
    block["truncated"] = len(matched) > limit or bool(total and len(rows) < total)
    if note:
        block["note"] = note
    return complexes, block, note


async def search_apartment_complex(
    query: Annotated[
        str | None,
        Field(
            description="단지명 또는 그 일부 (예: '래미안', '은마', '성복역 롯데캐슬'). "
            "생략하면 지역 조건으로만 찾습니다. / complex name or part of it"
        ),
    ] = None,
    sido: Annotated[
        str | None,
        Field(description="시도 (예: 서울특별시, 경기). / province, name or 2-digit code"),
    ] = None,
    sigungu: Annotated[
        str | None,
        Field(
            description="시군구 5자리 법정동코드 (예: 11680 = 서울 강남구). 알면 검색이 가장 정확합니다."
            " / 5-digit district code"
        ),
    ] = None,
    bjd_code: Annotated[
        str | None,
        Field(description="법정동코드 10자리 (예: 1168010600). / 10-digit legal-dong code"),
    ] = None,
    limit: Annotated[int, Field(description="최대 결과 수 (기본 10, 최대 30) / max results")] = 10,
    include_details: Annotated[
        bool,
        Field(
            description="True면 상위 결과의 세대수·준공일·면적까지 조회합니다(호출이 늘어납니다)."
            " / enrich top results with 세대수·준공일·면적 (extra API calls)"
        ),
    ] = False,
) -> dict[str, Any]:
    """Search K-apt complexes and return their 단지코드 (kaptCode).

    "래미안 관리비 알려줘"처럼 단지명만으로 시작할 때, 또는 지역(시군구·법정동) 안의 단지
    목록이 필요할 때 먼저 호출하세요. 반환된 kaptCode를 나머지 도구에 넘깁니다.
    / Call this first when you only know a complex name or a district; feed the returned
    kaptCode into the other tools.
    """
    runtime = get_runtime()
    limit = max(1, min(int(limit or 10), 30))
    query_text = (query or "").strip() or None
    params = {
        "query": query_text,
        "sido": sido,
        "sigungu": sigungu,
        "bjd_code": bjd_code,
        "limit": limit,
        "include_details": include_details,
    }

    if runtime.settings.offline or not runtime.settings.live_possible:
        reason = "KR_APT_DATA_MODE=sample" if runtime.settings.offline else "DATA_GO_KR_API_KEY 없음"
        candidates = runtime.samples.search(
            query=query_text, sido=sido, sigungu=sigungu, bjd_prefix=bjd_code, limit=limit
        )
        block = {
            "source": "apartment_list",
            "status": "sample",
            "endpoint": SOURCE_SAMPLE,
            "rows": len(candidates),
        }
        blocks = {
            "apartment_list": block,
            "apartment_basis": {
                "source": "apartment_basis",
                "status": "sample",
                "endpoint": SOURCE_SAMPLE,
                "rows": len(candidates),
            },
        }
        verdict = "found" if candidates else "not_found"
        return _envelope(
            tool="search_apartment_complex",
            query=params,
            verdict=verdict,
            blocks=blocks,
            summary=(f"{len(candidates)} sample complex(es) matched." if candidates else "No sample complex matched."),
            summary_ko=(
                f"샘플 단지 {len(candidates)}건을 찾았습니다." if candidates else "조건에 맞는 샘플 단지가 없습니다."
            ),
            result={
                "candidates": [c.to_dict() for c in candidates],
                "count": len(candidates),
                "data_note": "합성 샘플 단지입니다. 실제 데이터는 API 승인 후 조회됩니다." if candidates else None,
            },
            next_steps=(
                ["반환된 kapt_code로 get_apt_maintenance_fee를 호출하세요."]
                if candidates
                else ["단지명 일부만 입력하거나 시도를 지정해 다시 검색하세요."]
            ),
            warnings=_sample_warning(reason),
            fallback_reason=reason,
        )

    try:
        candidates, block, note = await _live_search(
            runtime,
            query=query_text,
            sido=sido,
            sigungu=sigungu,
            bjd_code=bjd_code,
            limit=limit,
            max_pages=None,
        )
    except UpstreamError as exc:
        if runtime.settings.allow_sample_fallback:
            sample = runtime.samples.search(
                query=query_text, sido=sido, sigungu=sigungu, bjd_prefix=bjd_code, limit=limit
            )
            blocks = {
                "apartment_list": {
                    "source": "apartment_list",
                    "status": "sample",
                    "endpoint": SOURCE_SAMPLE,
                    "rows": len(sample),
                    "error_code": exc.code,
                    "error_message": exc.message,
                    "hint": explain_error(exc.code, exc.message),
                },
            }
            reason = explain_error(exc.code, exc.message)
            return _envelope(
                tool="search_apartment_complex",
                query=params,
                verdict="found" if sample else "not_found",
                blocks=blocks,
                summary=f"{len(sample)} sample complex(es) matched (live API unavailable).",
                summary_ko=f"실시간 API를 쓸 수 없어 샘플에서 {len(sample)}건을 찾았습니다.",
                result={"candidates": [c.to_dict() for c in sample], "count": len(sample)},
                next_steps=["data.go.kr에서 K-apt 5개 API 활용신청을 승인받으면 실데이터로 조회됩니다."],
                warnings=_sample_warning(reason),
                fallback_reason=reason,
            )
        blocks = {
            "apartment_list": {
                "source": "apartment_list",
                "status": "unavailable",
                "error_code": exc.code,
                "error_message": exc.message,
                "hint": explain_error(exc.code, exc.message),
            }
        }
        return _envelope(
            tool="search_apartment_complex",
            query=params,
            verdict="unavailable",
            blocks=blocks,
            summary="The K-apt complex list could not be read.",
            summary_ko="K-apt 단지 목록을 읽지 못했습니다.",
            result={"candidates": [], "count": 0},
            next_steps=[f"오류: {explain_error(exc.code, exc.message)}"],
        )

    details_status: dict[str, Any] = {
        "source": "apartment_basis",
        "status": "live" if include_details else "not_requested",
        "endpoint": SOURCE_BASIS,
        "rows": 0,
    }
    if include_details and candidates:
        enriched: list[ComplexInfo] = []
        for candidate in candidates[:3]:
            info, status = await runtime.kapt.basis(candidate.kapt_code)
            enriched.append(info or candidate)
            if status.error_code:
                details_status.update(status.to_dict())
        enriched.extend(candidates[3:])
        candidates = enriched
        details_status["rows"] = min(3, len(candidates))

    blocks = {"apartment_list": block, "apartment_basis": details_status}
    verdict = "found" if candidates else "not_found"
    summary = (
        f"{len(candidates)} complex(es) matched; first is {candidates[0].kapt_name} ({candidates[0].kapt_code})."
        if candidates
        else "No complex matched these conditions."
    )
    summary_ko = (
        f"단지 {len(candidates)}건을 찾았습니다. 첫 결과는 {candidates[0].kapt_name}({candidates[0].kapt_code})입니다."
        if candidates
        else "조건에 맞는 단지를 찾지 못했습니다."
    )
    next_steps = (
        [
            "kapt_code로 get_apt_maintenance_fee를 호출하면 월 관리비가 나옵니다.",
            "단지명이 정확하지 않으면 조건을 지역(시군구 코드)으로 좁혀 보세요.",
        ]
        if candidates
        else [
            "단지명의 일부(예: '래미안')만 입력해 보세요.",
            "시군구 5자리 법정동코드를 지정하면 전국 목록을 훑지 않아도 됩니다.",
            "K-apt에 가입하지 않은 단지는 목록에 없습니다.",
        ]
    )
    warnings: list[str] = []
    if note:
        warnings.append(note)
    if block.get("truncated"):
        coverage = block.get("coverage_percent")
        if coverage is not None and coverage < 100:
            warnings.append(
                f"전체 {block.get('total_count')}건 중 {block.get('scanned_rows')}건({coverage}%)만 확인했습니다. "
                "시군구 5자리 코드나 법정동코드로 범위를 좁히면 정확해집니다."
                " / Only part of the list was scanned; narrow the area for a complete search."
            )
        else:
            warnings.append(f"결과가 {limit}건으로 잘렸습니다. 조건을 좁히세요. / results truncated to {limit}.")
    return _envelope(
        tool="search_apartment_complex",
        query=params,
        verdict=verdict,
        blocks=blocks,
        summary=summary,
        summary_ko=summary_ko,
        result={
            "candidates": [c.to_dict() for c in candidates],
            "count": len(candidates),
            "scanned_rows": block.get("scanned_rows"),
            "truncated": bool(block.get("truncated")),
        },
        next_steps=next_steps,
        warnings=warnings,
    )


# --------------------------------------------------------------------------- tool 2
async def _fee_result(runtime: Runtime, res: Resolution, exclusive_area_m2: float | None) -> dict[str, Any]:
    entries = [_month_entry(fee, res.info, exclusive_area_m2=exclusive_area_m2) for fee in res.fees]
    entries.sort(key=lambda entry: entry["month"])
    payload: dict[str, Any] = {
        "kapt_code": res.kapt_code,
        "complex": res.info.to_dict() if res.info else None,
        "months": entries,
        "labels": _labels(),
        "latest": entries[-1] if entries else None,
        "area_note": (
            "K-apt 단지 통계의 ㎡당 단가는 주거전용면적으로 나눈 값입니다. 부과면적(kaptMarea)으로 나누면 "
            "분모가 커져 단가가 낮게 나오므로 두 값을 함께 표시합니다."
            " / K-apt publishes ₩/㎡ over the residential exclusive area; both denominators are shown."
        ),
    }
    if len(entries) > 1:
        payload["trend"] = _trend(entries)
    return payload


async def get_apt_maintenance_fee(
    kapt_code: KaptCode,
    month: MonthArg = None,
    months: Annotated[
        int,
        Field(
            description="최근 N개월 추이 (1~12). 월마다 항목별 API를 호출하므로 3개월 이상은 호출량이 큽니다."
            " / number of months of history (1-12)"
        ),
    ] = 1,
    exclusive_area_m2: AreaArg = None,
) -> dict[str, Any]:
    """Monthly 관리비 for one complex: 공용관리비 항목 + 개별사용료 + 장기수선충당금, ₩/㎡ and 세대당.

    "은마아파트 2026년 10월 관리비 얼마야?", "이 단지 ㎡당 관리비가 평균보다 높아?" 에 답합니다.
    항목별 금액, ㎡당 단가(부과면적·전용면적 두 기준), 세대당 평균, 최근 N개월 추이와 계절 평균을
    함께 돌려줍니다. 전용면적을 주면 그 면적의 세대 예상 월 관리비도 계산합니다.
    / Itemised monthly fee plus ₩/㎡ and per-household figures, optional trend and household estimate.
    """
    runtime = get_runtime()
    month_count = max(1, min(int(months or 1), runtime.settings.max_trend_months))
    anchor: str | None = None
    if month:
        anchor = parse_month(month)
    elif runtime.settings.offline or not runtime.settings.live_possible:
        anchor = runtime.samples.latest_month
    window = recent_months(anchor, month_count)
    res = await _resolve(runtime, kapt_code, window)
    payload = await _fee_result(runtime, res, exclusive_area_m2)

    warnings = _data_caveats(res)
    if month_count > 3:
        warnings.append(
            f"{month_count}개월 × 18개 오퍼레이션을 호출합니다. 일일 한도(5,000회)에 유의하세요."
            " / Each extra month costs 18 upstream calls."
        )
    for block in res.blocks.values():
        if block.get("status") == "partial":
            warnings.append(
                f"{block.get('source')}: 일부 항목 조회 실패 ({block.get('operations_failed')}개)"
                " / some categories could not be read"
            )

    if not res.has_data:
        error = _block_error(res.blocks)
        steps = [
            "단지코드가 맞는지 search_apartment_complex로 확인하세요.",
            "K-apt는 300세대 이상 의무관리 단지만 공개합니다.",
            "해당 월 자료는 다음 달에 공개될 수 있습니다.",
        ]
        if error and error.get("error_code") in {"30", "20"}:
            steps.insert(
                0,
                "data.go.kr에서 K-apt 5개 API(15057332·15058453·15057937·15059469·15059160) 활용신청을 "
                "승인받은 키인지 확인하세요.",
            )
        return _envelope(
            tool="get_apt_maintenance_fee",
            query={"kapt_code": res.kapt_code, "month": anchor, "months": month_count},
            verdict="unavailable",
            blocks=res.blocks,
            summary="No management-fee rows were returned for this complex and month.",
            summary_ko="해당 단지·월의 관리비 자료를 받지 못했습니다.",
            result=payload,
            next_steps=steps,
            warnings=warnings,
            fallback_reason=res.fallback_reason,
        )

    latest = payload["latest"]
    common_per = latest["per_m2"]["common_cost_exclusive_area"] or latest["per_m2"]["common_cost_billed_area"]
    household = latest["per_household"]["total_fee_krw"]
    verdict = "ok" if all(block.get("status") in {"live", "sample"} for block in res.blocks.values()) else "partial"
    summary = (
        f"{latest['month']}: 공용관리비 {latest['common_cost_total_krw'] or 0:,}원"
        f" + 개별사용료 {latest['individual_use_total_krw'] or 0:,}원"
        f" + 장기수선충당금 {latest['repair_reserve'].get('monthly_levy') or 0:,}원"
        f" = {latest['total_fee_krw'] or 0:,}원 (단지 전체)"
        + (f", {common_per:,.1f}원/㎡" if common_per else "")
        + (f", 세대당 {household:,.0f}원" if household else "")
        + "."
    )
    summary_ko = (
        f"{latest['month']} 기준 {res.info.kapt_name or res.kapt_code}: 공용관리비 "
        f"{latest['common_cost_total_krw'] or 0:,}원 + 개별사용료 {latest['individual_use_total_krw'] or 0:,}원"
        f" + 장기수선충당금 {latest['repair_reserve'].get('monthly_levy') or 0:,}원"
        f" = 월 {latest['total_fee_krw'] or 0:,}원(단지 전체)"
        + (f", 공용관리비 {common_per:,.1f}원/㎡" if common_per else "")
        + (f", 세대당 {household:,.0f}원" if household else "")
        + "."
    )
    next_steps = [
        "세대 예상액은 exclusive_area_m2를 지정해 다시 호출하면 계산됩니다.",
        "비슷한 단지와 비교하려면 compare_apt_maintenance_fees에 kapt_code를 2~5개 넘기세요.",
        "퇴거 정산은 calculate_long_term_repair_refund로 계산하세요.",
    ]
    if payload.get("trend"):
        change = payload["trend"].get("change", {}).get("common_cost_per_m2")
        if change:
            next_steps.insert(0, f"최근 {month_count}개월 공용관리비 ㎡당 단가 변화: {change['percent']:+.1f}%.")
    return _envelope(
        tool="get_apt_maintenance_fee",
        query={
            "kapt_code": res.kapt_code,
            "month": anchor,
            "months": month_count,
            "exclusive_area_m2": exclusive_area_m2,
        },
        verdict=verdict,
        blocks=res.blocks,
        summary=summary,
        summary_ko=summary_ko,
        result=payload,
        next_steps=next_steps,
        warnings=warnings,
        fallback_reason=res.fallback_reason,
    )


# --------------------------------------------------------------------------- tool 3
LEGAL_BASIS: list[dict[str, str]] = [
    {
        "law": "공동주택관리법",
        "article": "제30조",
        "title_ko": "장기수선충당금의 적립",
        "what_ko": "관리주체는 장기수선계획에 따라 장기수선충당금을 적립해야 하며, 이 돈은 공용부분의 주요 시설 "
        "보수·교체에 쓰이는 소유자의 비용입니다.",
        "url": "https://www.law.go.kr/법령/공동주택관리법",
    },
    {
        "law": "공동주택관리법 시행령",
        "article": "제31조",
        "title_ko": "장기수선충당금의 적립기준 등",
        "what_ko": "장기수선충당금의 산정·적립·부과 기준을 정합니다. 관리비 고지서에는 장기수선충당금이 별도 "
        "항목으로 표시됩니다.",
        "url": "https://www.law.go.kr/법령/공동주택관리법시행령",
    },
    {
        "law": "민법",
        "article": "제741조",
        "title_ko": "부당이득의 반환",
        "what_ko": "임차인이 관리비에 포함해 부담한 장기수선충당금은 소유자 몫의 비용이므로, 퇴거 시 임대인에게 "
        "반환을 청구할 수 있다는 해석의 근거로 쓰입니다.",
        "url": "https://www.law.go.kr/법령/민법",
    },
]

CHECKLIST: list[str] = [
    "월별 관리비 부과내역서에서 '장기수선충당금' 항목의 월 부과액을 확인하고, 기간별로 합계를 내세요.",
    "입주일과 퇴거일(정산 기준일)을 확정하고, 첫 달·마지막 달은 일할로 계산하세요.",
    "관리사무소에 '장기수선충당금 납부확인서' 또는 세대별 부과 내역 발급을 요청하세요.",
    "퇴거 정산서에 장기수선충당금이 반환 항목으로 들어 있는지 확인하고, "
    "없으면 임대인에게 서면(내용증명)으로 청구하세요.",
    "계약서 특약에 '장기수선충당금 임차인 부담' 같은 조항이 있는지 확인하세요. 특약이 있으면 다툼이 생길 수 있습니다.",
    "미납 관리비·원상복구비와 상계하겠다는 주장에 대비해 관리비 납부 증빙을 보관하세요.",
    "협의가 안 되면 주택임대차분쟁조정위원회 조정을 신청할 수 있습니다(소송보다 빠르고 비용이 적습니다).",
]


async def _repair_reference(
    runtime: Runtime,
    *,
    kapt_code: str | None,
    month: str | None,
    exclusive_area_m2: float | None,
) -> dict[str, Any]:
    """Resolve the monthly 장기수선충당금 for one household."""
    out: dict[str, Any] = {"blocks": {}, "notes": [], "fallback_reason": None}
    if not kapt_code:
        return out

    if runtime.settings.offline or not runtime.settings.live_possible:
        reason = "KR_APT_DATA_MODE=sample" if runtime.settings.offline else "DATA_GO_KR_API_KEY 없음"
        store = runtime.samples
        target_month = month or store.latest_month
        code = str(kapt_code).strip().upper()
        fee = store.month_fee(code, target_month) if target_month else None
        if fee is None:
            available = store.available_months(code)
            target_month = available[-1] if available else None
            fee = store.month_fee(code, target_month) if target_month else None
        info = store.complex(code)
        out.update(
            {
                "info": info,
                "month": target_month,
                "repair": dict(fee.repair) if fee else {},
                "mode": "sample",
                "fallback_reason": reason,
                "blocks": {
                    "repair_reserve": {
                        "source": "repair_reserve",
                        "status": "sample" if fee else "unavailable",
                        "endpoint": SOURCE_SAMPLE,
                    }
                },
            }
        )
        return out

    code = str(kapt_code).strip().upper()
    target_month = month or recent_months(None, 1)[-1]
    repair_task = runtime.kapt.repair_detail(code, target_month)
    info_task = runtime.kapt.basis(code)
    (repair, details, status), (info, basis_status) = await asyncio.gather(repair_task, info_task)
    blocks = {"repair_reserve": status.to_dict()}
    if info is not None:
        blocks["apartment_basis"] = basis_status.to_dict()
    if status.status == "unavailable" and runtime.settings.allow_sample_fallback:
        sample = _sample_resolution(
            runtime, code, [target_month], explain_error(status.error_code, status.error_message)
        )
        fee = sample.fees[0] if sample.fees else None
        out.update(
            {
                "info": sample.info,
                "month": sample.months[0] if sample.months else target_month,
                "repair": dict(fee.repair) if fee else {},
                "mode": "sample",
                "fallback_reason": sample.fallback_reason,
                "blocks": sample.blocks,
            }
        )
        return out
    out.update(
        {"info": info, "month": target_month, "repair": repair, "details": details, "mode": "live", "blocks": blocks}
    )
    return out


async def calculate_long_term_repair_refund(
    kapt_code: Annotated[
        str | None,
        Field(
            description="K-apt 단지코드. 주면 그 단지의 월 장기수선충당금 부과액을 ㎡당 단가로 환산합니다."
            " / complex code used to read the monthly levy"
        ),
    ] = None,
    month: Annotated[
        str | None,
        Field(description="부과액 기준월 YYYYMM. 생략하면 최근 공개월 / month of the levy to use"),
    ] = None,
    exclusive_area_m2: Annotated[
        float | None,
        Field(description="전용면적 ㎡. 생략하면 단지 평균 세대 전용면적을 씁니다. / exclusive area in ㎡"),
    ] = None,
    start_date: Annotated[
        str | None,
        Field(description="거주 시작일 YYYY-MM-DD / move-in date"),
    ] = None,
    end_date: Annotated[
        str | None,
        Field(description="퇴거·정산 기준일 YYYY-MM-DD / move-out date"),
    ] = None,
    months_stayed: Annotated[
        int | None,
        Field(
            description="기간을 개월 수로만 알 때 (날짜 대신). 일할 계산 대신 월할로 계산합니다."
            " / stay length in months, used instead of dates"
        ),
    ] = None,
    monthly_levy_krw: Annotated[
        int | None,
        Field(description="세대 월 장기수선충당금 부과액(원)을 직접 알 때 / explicit monthly levy in KRW"),
    ] = None,
    monthly_levy_per_m2: Annotated[
        float | None,
        Field(description="㎡당 월 부과단가(원/㎡)를 직접 알 때 / explicit ₩/㎡/month"),
    ] = None,
) -> dict[str, Any]:
    """장기수선충당금 퇴거 정산 계산기 — 임차인이 임대인에게 돌려받을 금액.

    "전세 살다 나가는데 장기수선충당금 돌려받을 수 있어? 얼마야?" 에 계산으로 답합니다.
    부과액은 (1) 직접 입력, (2) ㎡당 단가 × 전용면적, (3) 단지코드의 공표 부과액 ÷ 전용면적합
    순서로 정하고, 기간은 달력 월별 일할(또는 개월 수 월할)로 합산합니다.
    / Computes the refund a tenant can claim: monthly levy × prorated stay, with the legal basis
    and a claim checklist.
    """
    runtime = get_runtime()
    warnings: list[str] = []
    start = parse_date(start_date, field_name="start_date")
    end = parse_date(end_date, field_name="end_date")
    blocks: dict[str, Any] = {}
    reference: dict[str, Any] = {}

    resolved_amount: int | None = None
    amount_source: str | None = None
    per_m2_value: float | None = monthly_levy_per_m2
    area_basis = "explicit"
    area = exclusive_area_m2

    if monthly_levy_krw:
        if monthly_levy_krw < 0:
            raise ValueError("monthly_levy_krw must be >= 0 / 월 부과액은 0 이상이어야 합니다")
        resolved_amount = int(monthly_levy_krw)
        amount_source = "explicit_monthly_levy"
        warnings.append("월 부과액을 직접 입력받아 계산했습니다. 실제 고지서와 대조하세요.")
    else:
        reference = await _repair_reference(
            runtime, kapt_code=kapt_code, month=month, exclusive_area_m2=exclusive_area_m2
        )
        blocks = reference.get("blocks", {}) or {}
        if reference:
            warnings.extend(_sample_warning(reference["fallback_reason"]) if reference.get("mode") == "sample" else [])
            info: ComplexInfo | None = reference.get("info")
            repair = reference.get("repair") or {}
            levy_total = repair.get("monthly_levy")
            if levy_total is None and reference.get("mode") == "live":
                err = _block_error(blocks)
                warnings.append(
                    "장기수선충당금 부과액을 읽지 못했습니다: "
                    + explain_error(err.get("error_code") if err else None, err.get("error_message") if err else None)
                )
            if area is None and info is not None:
                area = info.per_household_area_m2
                area_basis = "complex_average_exclusive_area"
                warnings.append(
                    "전용면적을 주지 않아 단지 평균 세대 전용면적을 썼습니다. 실제 면적과 다르면 금액이 달라집니다."
                    " / Used the complex average exclusive area per household."
                )
            if levy_total is not None and reference.get("mode") == "live":
                info_area = None
                if info is not None:
                    info_area = info.exclusive_area_m2 or info.billed_area_m2
                    if info.billed_area_m2 and not info.exclusive_area_m2:
                        warnings.append(
                            "단지 전용면적합이 없어 부과면적 기준 단가를 썼습니다(단가가 낮게 나올 수 있음)."
                        )
                if info_area:
                    per_m2_value = levy_per_m2_from_complex(levy_total, info_area)
                    if per_m2_value is not None:
                        reference["levy_per_m2"] = per_m2_value
                        reference["levy_area_basis"] = (
                            "exclusive_area_total" if info.exclusive_area_m2 else "billed_area"
                        )
                        if area is None:
                            resolved_amount = int(levy_total)
                            amount_source = "complex_total_levy_equals_household"
                            warnings.append(
                                "전용면적을 알 수 없어 단지 전체 월 부과액을 그대로 썼습니다(세대 금액이 아닙니다)."
                            )
            elif levy_total is not None and info is not None and info.exclusive_area_m2:
                # 샘플: ㎡당 단가를 단지 총액과 전용면적합으로 환산
                per_m2_value = levy_per_m2_from_complex(levy_total, info.exclusive_area_m2)
                reference["levy_per_m2"] = per_m2_value

    if resolved_amount is None and per_m2_value is not None and area:
        resolved_amount = monthly_levy_from_per_m2(per_m2_value, area)
        amount_source = amount_source or "per_m2_times_area"

    ref_mode = reference.get("mode") if reference else None
    data_mode = "sample" if ref_mode == "sample" else "live" if ref_mode == "live" else "calculation"
    if not blocks:
        blocks = {
            "input": {
                "source": "user_input",
                "status": "input",
                "endpoint": None,
                "rows": 1,
            }
        }

    period_missing = start is None and months_stayed is None
    if resolved_amount is None or period_missing:
        missing: list[str] = []
        if resolved_amount is None:
            missing.append("월 부과액 또는 (단지코드·전용면적·㎡당 단가)")
        if period_missing:
            missing.append("거주 기간(start_date~end_date 또는 months_stayed)")
        return _envelope(
            tool="calculate_long_term_repair_refund",
            query={
                "kapt_code": kapt_code,
                "month": month,
                "exclusive_area_m2": exclusive_area_m2,
                "start_date": start_date,
                "end_date": end_date,
                "months_stayed": months_stayed,
                "monthly_levy_krw": monthly_levy_krw,
                "monthly_levy_per_m2": monthly_levy_per_m2,
            },
            verdict="needs_input",
            blocks=blocks,
            summary="More input is needed to compute the refund.",
            summary_ko="계산에 필요한 값이 부족합니다: " + ", ".join(missing),
            result={
                "missing": missing,
                "reference": reference or None,
                "legal_basis": LEGAL_BASIS,
                "checklist": CHECKLIST,
            },
            next_steps=[
                "관리비 고지서의 장기수선충당금 월 부과액을 monthly_levy_krw로 넣으세요.",
                "또는 kapt_code와 exclusive_area_m2를 주면 공표 부과액에서 단가를 계산합니다.",
                "입주일·퇴거일을 start_date·end_date로 주세요.",
            ],
            warnings=warnings,
            fallback_reason=reference.get("fallback_reason") if reference else None,
            data_mode=data_mode,
        )

    if months_stayed is not None and start is None:
        if months_stayed < 0:
            raise ValueError("months_stayed must be >= 0")
        settlement = refund_by_month_count(monthly_amount=resolved_amount, months=int(months_stayed))
    else:
        if end is None:
            end = datetime.now(KST).date()
            warnings.append("종료일을 주지 않아 오늘을 정산 기준일로 계산했습니다.")
        settlement = prorate_levy(monthly_amount=resolved_amount, start=start, end=end)  # type: ignore[arg-type]

    total = settlement["total_krw"]
    summary = (
        f"장기수선충당금 정산액 {total:,}원 — 월 {resolved_amount:,}원 × {settlement['month_count']}개월"
        f" ({settlement['method']})."
    )
    summary_ko = (
        f"퇴거 시 임대인에게 청구할 장기수선충당금은 약 {total:,}원입니다 "
        f"(월 {resolved_amount:,}원, {settlement['start_date'] or ''}~{settlement['end_date'] or ''}"
        f"{' · ' + str(settlement['month_count']) + '개월' if not settlement['start_date'] else ''}"
        f", {settlement['method_ko']})."
    )
    warnings.extend(
        [
            "월 부과액이 기간 중 바뀌었다면 기간을 나눠 각각 계산해 더해야 정확합니다.",
            "실제 반환은 계약서 특약과 관리사무소 정산 관행에 따라 달라질 수 있습니다.",
        ]
    )
    if settlement["start_date"] and settlement["end_date"] and settlement["start_date"] > settlement["end_date"]:
        warnings.append("기간이 역순입니다.")

    next_steps = [
        "관리사무소에서 장기수선충당금 납부확인서를 발급받아 금액을 대조하세요.",
        "퇴거 정산서에 항목이 없으면 임대인에게 내용증명으로 반환을 청구하세요.",
        "계약서의 특약(충당금 부담 주체)을 확인하세요.",
    ]
    return _envelope(
        tool="calculate_long_term_repair_refund",
        query={
            "kapt_code": kapt_code,
            "month": month,
            "exclusive_area_m2": exclusive_area_m2,
            "start_date": start_date,
            "end_date": end_date,
            "months_stayed": months_stayed,
            "monthly_levy_krw": monthly_levy_krw,
            "monthly_levy_per_m2": monthly_levy_per_m2,
        },
        verdict="ok",
        blocks=blocks,
        summary=summary,
        summary_ko=summary_ko,
        result={
            "refund_krw": total,
            "monthly_levy_krw": resolved_amount,
            "levy_source": amount_source,
            "levy_per_m2_krw": round(per_m2_value, 2) if per_m2_value is not None else None,
            "exclusive_area_m2": round(area, 2) if area else None,
            "area_basis": area_basis,
            "settlement": settlement,
            "complex": reference.get("info").to_dict() if reference.get("info") else None,
            "repair_reference": reference.get("repair") if reference else None,
            "legal_basis": LEGAL_BASIS,
            "checklist": CHECKLIST,
            "how_calculated_ko": (
                "월 부과액을 달력 월별로 (해당 월 거주일수 ÷ 그 달 일수)만큼 더했습니다. "
                "예: 3월 20일 입주 → 3월은 12/31, 마지막 달도 같은 방식으로 일할."
                if settlement["method"] == "calendar_proration"
                else "개월 수 × 월 부과액으로 계산했습니다(일할 아님)."
            ),
        },
        next_steps=next_steps,
        warnings=warnings,
        fallback_reason=reference.get("fallback_reason") if reference else None,
        data_mode=data_mode,
    )


# --------------------------------------------------------------------------- tool 4
def _comparison_row(res: Resolution) -> dict[str, Any]:
    def _round(value: float | None) -> float | None:
        return round(value, 1) if value is not None else None

    common_per = [per_m2(fee.common_total, res.info.exclusive_area_m2) if res.info else None for fee in res.fees]
    total_per = [per_m2(fee.total_fee, res.info.exclusive_area_m2) if res.info else None for fee in res.fees]
    household = [per_household(fee.total_fee, res.info.households) if res.info else None for fee in res.fees]
    repair_per = [per_m2(fee.repair_levy, res.info.exclusive_area_m2) if res.info else None for fee in res.fees]
    return {
        "kapt_code": res.kapt_code,
        "kapt_name": res.info.kapt_name if res.info else (res.fees[0].kapt_name if res.fees else None),
        "months": res.months,
        "data_mode": res.mode,
        "per_m2_common": _round(calc.mean(common_per)),  # type: ignore[arg-type]
        "per_m2_total": _round(calc.mean(total_per)),  # type: ignore[arg-type]
        "per_m2_repair": _round(calc.mean(repair_per)),  # type: ignore[arg-type]
        "per_household_total": _round(calc.mean(household)),  # type: ignore[arg-type]
        "households": res.info.households if res.info else None,
        "billed_area_m2": res.info.billed_area_m2 if res.info else None,
        "exclusive_area_m2": res.info.exclusive_area_m2 if res.info else None,
    }


async def compare_apt_maintenance_fees(
    kapt_codes: Annotated[
        list[str],
        Field(
            description="비교할 K-apt 단지코드 1~5개. 1개만 주면 그 단지의 기간·계절 비교가 됩니다."
            " / 1-5 K-apt complex codes"
        ),
    ],
    month: MonthArg = None,
    months: Annotated[
        int,
        Field(
            description="비교할 최근 개월 수 (1~12). 6 이상이면 계절 비교가 의미 있습니다."
            " / months of history to average, 1-12"
        ),
    ] = 1,
    group_by_season: Annotated[
        bool,
        Field(
            description="True면 월별 값을 계절(겨울·봄·여름·가을)로 묶어 냉난방 피크와 비수기를 비교합니다."
            " / group months into seasons (winter heating peak vs off-season)"
        ),
    ] = False,
) -> dict[str, Any]:
    """Compare 관리비 across complexes, or across seasons within one complex.

    "이 단지 관리비가 주변보다 비싸?", "여름이랑 겨울 관리비 차이가 얼마야?" 에 답합니다.
    공용관리비 ㎡당 단가(전용면적 기준)를 기준으로 순위·중위값 대비 지수·최고/최저 격차를 계산합니다.
    / Ranks complexes by ₩/㎡ common cost against the median, or shows a seasonal profile.
    """
    runtime = get_runtime()
    codes = [str(code).strip().upper() for code in (kapt_codes or []) if str(code).strip()]
    if not codes:
        raise ValueError("kapt_codes must contain at least one code / 단지코드를 1개 이상 주세요")
    if len(codes) > MAX_COMPARE:
        raise ValueError(f"at most {MAX_COMPARE} complexes per comparison / 최대 {MAX_COMPARE}개")
    count = max(1, min(int(months or 1), runtime.settings.max_trend_months))
    widened = False
    if group_by_season and count < 4:
        count = min(runtime.settings.max_trend_months, 12)
        widened = True

    anchor: str | None = parse_month(month) if month else None
    if anchor is None and (runtime.settings.offline or not runtime.settings.live_possible):
        anchor = runtime.samples.latest_month
    window = recent_months(anchor, count)

    resolutions = await asyncio.gather(*(_resolve(runtime, code, window) for code in codes))
    rows = [_comparison_row(res) for res in resolutions]
    missing = [res.kapt_code for res in resolutions if not res.has_data]
    usable = [row for row in rows if row["per_m2_common"] is not None]
    comparison = compare_metrics(usable)
    rows_out = comparison["rows"] + [row for row in rows if row.get("per_m2_common") is None]

    blocks: dict[str, Any] = {}
    for res in resolutions:
        for key, block in res.blocks.items():
            blocks.setdefault(key, block)
    modes = {res.mode for res in resolutions}
    data_mode = "live" if modes == {"live"} else "sample" if modes == {"sample"} else "mixed"

    warnings: list[str] = []
    fallback_reason = next((res.fallback_reason for res in resolutions if res.fallback_reason), None)
    if widened:
        warnings.append(
            f"계절 비교에는 기간이 필요해 최근 {count}개월로 넓혔습니다."
            f" / Extended to {count} months for the seasonal view."
        )
    if "sample" in modes:
        reason = next((res.fallback_reason for res in resolutions if res.mode == "sample"), None)
        warnings.extend(_sample_warning(reason))
    if missing:
        warnings.append(f"자료가 없는 단지: {', '.join(missing)} / no data for: {', '.join(missing)}")
    warnings.append(
        "공용관리비 ㎡당 단가는 전용면적합 기준입니다. 단지 규모·노후도·관리방식이 다르면 "
        "같은 금액도 의미가 달라집니다. / ₩/㎡ figures are over the exclusive area total; "
        "age, size and management type still differ."
    )

    seasons: dict[str, Any] = {}
    if group_by_season:
        for res in resolutions:
            if len(res.fees) < 2:
                continue
            entries = [_month_entry(fee, res.info) for fee in res.fees]
            entries.sort(key=lambda entry: entry["month"])
            months_list = [entry["month"] for entry in entries]
            series = {
                "common_cost_per_m2": [entry["per_m2"]["common_cost_exclusive_area"] for entry in entries],
                "total_fee_per_m2": [entry["per_m2"]["total_fee_exclusive_area"] for entry in entries],
                "heating_krw": [entry["individual_use"].get("heating") for entry in entries],
            }
            seasons[res.kapt_code] = {
                "kapt_name": res.info.kapt_name if res.info else None,
                "months": months_list,
                "seasons": group_months_by_season(months_list, series),
            }
        if any(len(res.fees) < 2 for res in resolutions) and count < 2:
            warnings.append("계절 비교를 하려면 months를 3 이상으로 주세요(최소 두 달 필요).")

    if not usable:
        return _envelope(
            tool="compare_apt_maintenance_fees",
            query={"kapt_codes": codes, "month": anchor, "months": count, "group_by_season": group_by_season},
            verdict="unavailable",
            blocks=blocks,
            summary="None of the complexes returned comparable fee data.",
            summary_ko="비교할 수 있는 관리비 자료가 없습니다.",
            result={"rows": rows_out, "comparison": comparison, "seasons": seasons or None},
            next_steps=[
                "단지코드를 search_apartment_complex로 확인하세요.",
                "K-apt는 300세대 이상 의무관리 단지만 공개합니다.",
            ],
            warnings=warnings,
            data_mode=data_mode,
            fallback_reason=fallback_reason,
        )

    spread = comparison.get("spread") or {}
    gap = spread.get("gap_percent")
    cheapest = spread.get("cheapest") or {}
    priciest = spread.get("most_expensive") or {}
    if len(usable) == 1:
        only = usable[0]
        summary = (
            f"{only['kapt_name']} averaged {only['per_m2_common']} KRW/㎡ common cost over {count} month(s)"
            f" ({only['per_household_total']} KRW per household in total)."
        )
        summary_ko = (
            f"{only['kapt_name']}의 공용관리비는 {count}개월 평균 {only['per_m2_common']:,.1f}원/㎡,"
            f" 세대당 월 {only['per_household_total']:,.0f}원입니다."
        )
    else:
        summary = (
            f"{len(usable)} complexes compared over {count} month(s); cheapest 공용관리비 is "
            f"{cheapest.get('kapt_name')} at {cheapest.get('per_m2_common')} KRW/㎡"
            + (f", a {gap}% spread to {priciest.get('kapt_name')}." if gap is not None else ".")
        )
        summary_ko = (
            f"{count}개월 평균으로 {len(usable)}개 단지를 비교했습니다. 공용관리비 ㎡당 단가가 가장 낮은 곳은 "
            f"{cheapest.get('kapt_name')}({cheapest.get('per_m2_common'):,.1f}원/㎡)"
            + (f", 가장 높은 {priciest.get('kapt_name')}과 {gap}% 차이입니다." if gap is not None else ".")
        )
    reference = comparison.get("reference_per_m2_common")
    next_steps = [
        f"중위값 {reference:,.1f}원/㎡ 대비 지수가 100보다 크면 같은 조건에서 더 비싼 단지입니다."
        if reference
        else "비교할 단지를 2개 이상 주세요.",
        "세대 예상액은 get_apt_maintenance_fee에 exclusive_area_m2를 넣어 확인하세요.",
    ]
    if group_by_season and seasons:
        next_steps.insert(0, "겨울(12~2월)과 여름(6~8월) 난방비 차이를 seasons 블록에서 확인하세요.")

    return _envelope(
        tool="compare_apt_maintenance_fees",
        query={"kapt_codes": codes, "month": anchor, "months": count, "group_by_season": group_by_season},
        verdict="ok" if not missing else "partial",
        blocks=blocks,
        summary=summary,
        summary_ko=summary_ko,
        result={
            "rows": rows_out,
            "reference_per_m2_common": comparison["reference_per_m2_common"],
            "reference_basis": comparison["reference_basis"],
            "spread": comparison["spread"],
            "seasons": seasons or None,
            "months": window,
            "labels": _labels(),
        },
        next_steps=next_steps,
        warnings=warnings,
        data_mode=data_mode,
        fallback_reason=fallback_reason,
    )


# --------------------------------------------------------------------------- tool 5
GLOSSARY: dict[str, list[dict[str, Any]]] = {
    "common": [
        {
            "key": "labor",
            "name_ko": "인건비",
            "name_en": "Personnel",
            "what_ko": "경비·청소·시설·관리 인력의 급여, 제수당, 상여, 퇴직금, 4대 보험, 복리후생비.",
            "who_pays": "입주자·임차인 공통(관리비)",
            "note_ko": "단지 관리비에서 가장 큰 비중(보통 40~50%).",
        },
        {
            "key": "guard",
            "name_ko": "경비비",
            "name_en": "Security",
            "what_ko": "경비 용역 위탁비 또는 직영 경비 인건비.",
            "who_pays": "입주자·임차인 공통",
            "note_ko": "위탁이면 용역업체 계약금액, 직영이면 인건비로 잡힙니다.",
        },
        {
            "key": "cleaning",
            "name_ko": "청소비",
            "name_en": "Cleaning",
            "what_ko": "청소 용역비, 청소용품비, 쓰레기 수수료 일부.",
            "who_pays": "입주자·임차인 공통",
            "note_ko": "",
        },
        {
            "key": "elevator",
            "name_ko": "승강기유지비",
            "name_en": "Elevator upkeep",
            "what_ko": "승강기 보수·점검 위탁비와 부품비.",
            "who_pays": "입주자·임차인 공통",
            "note_ko": "법정 정기검사 비용이 포함됩니다.",
        },
        {
            "key": "disinfection",
            "name_ko": "소독비",
            "name_en": "Disinfection",
            "what_ko": "방역·소독 용역비.",
            "who_pays": "입주자·임차인 공통",
            "note_ko": "연 1~2회 집중 시행 단지가 많습니다.",
        },
        {
            "key": "tax",
            "name_ko": "제세공과금",
            "name_en": "Taxes & public dues",
            "what_ko": "단지 공용 전기료·통신료·우편료, 재산세 등 공과금.",
            "who_pays": "입주자·임차인 공통",
            "note_ko": "세대 전기료와 다릅니다. 공용 전기만 여기에 들어갑니다.",
        },
        {
            "key": "office",
            "name_ko": "제사무비",
            "name_en": "Office expenses",
            "what_ko": "사무용품, 도서인쇄비, 여비교통비.",
            "who_pays": "입주자·임차인 공통",
            "note_ko": "",
        },
        {
            "key": "vehicle",
            "name_ko": "차량유지비",
            "name_en": "Vehicle upkeep",
            "what_ko": "관리용 차량의 연료·수리·보험료.",
            "who_pays": "입주자·임차인 공통",
            "note_ko": "",
        },
        {
            "key": "other",
            "name_ko": "그 밖의 부대비용",
            "name_en": "Other operating",
            "what_ko": "관리용품구입비, 전문가 자문비, 잡비.",
            "who_pays": "입주자·임차인 공통",
            "note_ko": "",
        },
        {
            "key": "clothing",
            "name_ko": "피복비",
            "name_en": "Uniforms",
            "what_ko": "관리·경비 인력 피복 구입비.",
            "who_pays": "입주자·임차인 공통",
            "note_ko": "",
        },
    ],
    "individual": [
        {
            "key": "heating",
            "name_ko": "난방비",
            "name_en": "Heating",
            "what_ko": "지역난방·중앙난방 열요금 또는 개별 보일러 연료비 중 관리비로 부과되는 부분.",
            "who_pays": "세대 사용량",
            "note_ko": "겨울에 급증합니다. 개별난방 단지는 도시가스로 따로 고지되기도 합니다.",
        },
        {
            "key": "hot_water",
            "name_ko": "급탕비",
            "name_en": "Hot water",
            "what_ko": "온수 공급 비용.",
            "who_pays": "세대 사용량",
            "note_ko": "",
        },
        {
            "key": "water",
            "name_ko": "수도료",
            "name_en": "Water",
            "what_ko": "상수도·하수도 요금 중 관리주체가 징수하는 부분.",
            "who_pays": "세대 사용량",
            "note_ko": "",
        },
        {
            "key": "electricity",
            "name_ko": "전기료",
            "name_en": "Electricity",
            "what_ko": "한국전력 고지 전기료 중 공용·세대 부담분.",
            "who_pays": "세대 사용량",
            "note_ko": "세대 전기료를 한전에 직접 내는 단지는 공용분만 잡힙니다.",
        },
    ],
    "repair": [
        {
            "key": "monthly_levy",
            "name_ko": "월부과액",
            "name_en": "Monthly levy",
            "what_ko": "세대에 매달 부과되는 장기수선충당금.",
            "who_pays": "소유자(임차인이 냈다면 반환 청구 대상)",
            "note_ko": "퇴거 정산의 기준 금액입니다.",
        },
        {
            "key": "monthly_spent",
            "name_ko": "월사용액",
            "name_en": "Monthly spent",
            "what_ko": "그 달 장기수선계획에 따라 집행된 금액.",
            "who_pays": "-",
            "note_ko": "부과액과 다릅니다.",
        },
        {
            "key": "balance",
            "name_ko": "충당금잔액",
            "name_en": "Reserve balance",
            "what_ko": "단지에 적립되어 있는 장기수선충당금 총액.",
            "who_pays": "-",
            "note_ko": "단지 전체 금액이며 세대별 잔액이 아닙니다.",
        },
        {
            "key": "rate_percent",
            "name_ko": "적립요율",
            "name_en": "Accumulation rate",
            "what_ko": "장기수선계획상 적립 비율(%).",
            "who_pays": "-",
            "note_ko": "요율이 높을수록 월 부과액이 큽니다.",
        },
    ],
}


def get_fee_item_glossary(
    topic: Annotated[
        str,
        Field(description="all | common | individual | repair | legal 중 하나. 기본 all / section to return"),
    ] = "all",
) -> dict[str, Any]:
    """관리비 항목 사전 — 각 항목이 무엇이고 누가 부담하는지.

    "관리비에서 경비비가 뭐야?", "장기수선충당금은 누가 내는 거야?" 처럼 항목 정의가 필요할 때
    호출하세요. 네트워크를 쓰지 않습니다.
    / Static glossary of 공용관리비·개별사용료·장기수선충당금 items, who bears each cost, and the
    legal basis — no network call.
    """
    key = (topic or "all").strip().lower()
    blocks = {"glossary": {"source": "static", "status": "live", "endpoint": None, "rows": 0}}
    if key in {"all", "common", "individual", "repair"}:
        sections = GLOSSARY if key == "all" else {key: GLOSSARY[key]}
        result: dict[str, Any] = {"sections": sections}
        count = sum(len(items) for items in sections.values())
    elif key in {"legal", "law"}:
        result = {"legal_basis": LEGAL_BASIS, "checklist": CHECKLIST}
        count = len(LEGAL_BASIS)
    else:
        return _envelope(
            tool="get_fee_item_glossary",
            query={"topic": topic},
            verdict="ok",
            blocks=blocks,
            summary="Unknown topic; use all, common, individual, repair or legal.",
            summary_ko=f"'{topic}' 항목이 없습니다. all, common, individual, repair, legal 중에서 고르세요.",
            result={"sections": GLOSSARY, "legal_basis": LEGAL_BASIS, "checklist": CHECKLIST},
            next_steps=["topic을 all로 호출하면 전체 항목을 볼 수 있습니다."],
            data_mode="live",
        )
    if len(result.get("sections", {})) == 1 and key in {"common", "individual", "repair"}:
        result["section"] = key

    return _envelope(
        tool="get_fee_item_glossary",
        query={"topic": topic},
        verdict="ok",
        blocks=blocks,
        summary=f"{count} item(s) described.",
        summary_ko=f"항목 {count}개를 설명했습니다.",
        result=result,
        next_steps=[
            "실제 금액은 get_apt_maintenance_fee로 단지코드를 넣어 조회하세요.",
            "퇴거 정산은 calculate_long_term_repair_refund를 쓰세요.",
        ],
        warnings=["항목 분류는 K-apt 공개 항목 기준이며, 단지 회계처리에 따라 이름이 조금 다를 수 있습니다."],
        data_mode="live",
    )
