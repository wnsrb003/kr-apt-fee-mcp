"""Pure calculation layer: months, ₩/㎡ conversion, fee estimation, comparison and
the 장기수선충당금 (long-term repair reserve) refund a tenant can claim.

Nothing here touches the network, so every rule below is unit-testable and can be
explained to a user line by line.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Any

KST = timezone(timedelta(hours=9))

MONTH_FMT = "%Y%m"


# --------------------------------------------------------------------------- clock / months
def now_kst(today: datetime | None = None) -> datetime:
    return today.astimezone(KST) if today else datetime.now(KST)


def parse_month(value: str | None, *, default: str | None = None) -> str:
    """Validate ``YYYYMM`` and return it unchanged.

    Korean users type 2024-10 / 2024.10 / 202410; this accepts all three.
    """
    if value is None:
        if default is None:
            raise ValueError("month is required (YYYYMM) / 기준월(YYYYMM)이 필요합니다")
        return default
    text = str(value).strip()
    text = text.replace("-", "").replace(".", "").replace("/", "")
    if len(text) != 6 or not text.isdigit():
        raise ValueError(f"month must be YYYYMM, got {value!r} / 기준월은 YYYYMM 형식이어야 합니다")
    year, month = int(text[:4]), int(text[4:])
    if not (2000 <= year <= 2100 and 1 <= month <= 12):
        raise ValueError(f"month out of range: {value!r} / 기준월 범위를 벗어났습니다")
    return text


def month_add(month: str, delta: int) -> str:
    """Shift a ``YYYYMM`` string by ``delta`` months (negative allowed)."""
    year, mon = int(month[:4]), int(month[4:])
    total = (year * 12 + (mon - 1)) + delta
    return f"{total // 12:04d}{total % 12 + 1:02d}"


def recent_months(anchor: str | None, count: int, *, today: datetime | None = None) -> list[str]:
    """The ``count`` months ending at ``anchor`` (inclusive), oldest first.

    Without an anchor the window ends at the previous month: K-apt publishes a
    month's management fee after the month closes, so "this month" has no data.
    """
    if count < 1:
        raise ValueError("count must be >= 1")
    if count > 120:
        raise ValueError("count is too large (max 120)")
    if anchor is None:
        ref = now_kst(today)
        anchor = month_add(f"{ref.year:04d}{ref.month:02d}", -1)
    else:
        anchor = parse_month(anchor)
    return [month_add(anchor, -(count - 1 - i)) for i in range(count)]


def days_in_month(month: str) -> int:
    year, mon = int(month[:4]), int(month[4:])
    nxt = date(year + 1, 1, 1) if mon == 12 else date(year, mon + 1, 1)
    return (nxt - date(year, mon, 1)).days


def month_first_day(month: str) -> date:
    return date(int(month[:4]), int(month[4:]), 1)


def month_last_day(month: str) -> date:
    return month_first_day(month) + timedelta(days=days_in_month(month) - 1)


def parse_date(value: str | date | None, *, field_name: str = "date") -> date | None:
    if value is None or value == "":
        return None
    if isinstance(value, date):
        return value
    text = str(value).strip()
    for fmt in ("%Y-%m-%d", "%Y.%m.%d", "%Y/%m/%d", "%Y%m%d"):
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"{field_name} must be YYYY-MM-DD, got {value!r} / 날짜는 YYYY-MM-DD 형식이어야 합니다")


def season_of(month: str) -> str:
    """K-apt 계절 구분: 12·1·2 겨울, 3~5 봄, 6~8 여름, 9~11 가을."""
    mon = int(month[4:])
    if mon in (12, 1, 2):
        return "winter"
    if mon in (3, 4, 5):
        return "spring"
    if mon in (6, 7, 8):
        return "summer"
    return "autumn"


SEASON_LABEL_KO = {"winter": "겨울(12~2월)", "spring": "봄(3~5월)", "summer": "여름(6~8월)", "autumn": "가을(9~11월)"}
SEASON_LABEL_EN = {
    "winter": "winter (Dec-Feb)",
    "spring": "spring (Mar-May)",
    "summer": "summer (Jun-Aug)",
    "autumn": "autumn (Sep-Nov)",
}


# --------------------------------------------------------------------------- numbers
def to_number(value: Any) -> float | None:
    """Parse a K-apt numeric field.

    The published fields are strings that may be ``""`` (미입력), ``"-"``,
    ``"1,234"`` or ``"12.0"``. Empty means *unknown*, which is not the same as 0,
    so it becomes ``None`` rather than zero.
    """
    if value is None:
        return None
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip().replace(",", "")
    if text in {"", "-", "--", "N/A", "null", "None"}:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def to_int(value: Any) -> int | None:
    number = to_number(value)
    if number is None:
        return None
    return int(round(number))


def round_half_up(value: float) -> int:
    """Korean 정산 실무 rounds .5 up; Python's round() does banker's rounding."""
    return int(math.floor(value + 0.5))


def safe_div(numerator: float | None, denominator: float | None) -> float | None:
    if numerator is None or denominator is None or denominator == 0:
        return None
    return numerator / denominator


def per_m2(amount: float | None, area_m2: float | None) -> float | None:
    """₩ per ㎡ per month, rounded to one decimal (K-apt 통계 표기와 같은 단위)."""
    value = safe_div(amount, area_m2)
    return None if value is None else round(value, 1)


def per_household(amount: float | None, households: int | None) -> float | None:
    value = safe_div(amount, households)
    return None if value is None else round(value, 1)


def percent_share(part: float | None, whole: float | None) -> float | None:
    value = safe_div(part, whole)
    return None if value is None else round(value * 100, 1)


def mean(values: Sequence[float]) -> float | None:
    clean = [v for v in values if v is not None]
    if not clean:
        return None
    return sum(clean) / len(clean)


def median(values: Sequence[float]) -> float | None:
    clean = sorted(v for v in values if v is not None)
    if not clean:
        return None
    mid = len(clean) // 2
    if len(clean) % 2:
        return clean[mid]
    return (clean[mid - 1] + clean[mid]) / 2


def summarise(values: Iterable[float | None], *, digits: int = 1) -> dict[str, Any]:
    clean = [round(v, digits) for v in values if v is not None]
    if not clean:
        return {"count": 0, "mean": None, "median": None, "min": None, "max": None}
    return {
        "count": len(clean),
        "mean": round(mean(clean), digits),
        "median": round(median(clean), digits),
        "min": min(clean),
        "max": max(clean),
    }


def relative_index(value: float | None, reference: float | None) -> float | None:
    """value / reference × 100 — 100 means "average", 118 means 18% above."""
    ratio = safe_div(value, reference)
    return None if ratio is None else round(ratio * 100, 1)


# --------------------------------------------------------------------------- fee estimate
@dataclass
class FeeEstimate:
    """A household-level estimate built from complex-level K-apt totals.

    K-apt publishes *complex totals*: 공용관리비 and 장기수선충당금 are charged in
    proportion to area, while 개별사용료 (전기·수도·가스·난방) follow actual usage
    and are therefore estimated from the complex average per household instead of
    by area. Mixing the two silently is exactly the error this class avoids.
    """

    exclusive_area_m2: float
    area_basis: str
    common_share: int | None
    repair_share: int | None
    individual_reference: int | None
    common_per_m2: float | None
    notes: list[str] = field(default_factory=list)

    @property
    def total(self) -> int | None:
        parts = [p for p in (self.common_share, self.repair_share, self.individual_reference) if p is not None]
        return sum(parts) if parts else None

    def to_dict(self, *, individual_known: bool = True) -> dict[str, Any]:
        return {
            "exclusive_area_m2": round(self.exclusive_area_m2, 2),
            "area_basis": self.area_basis,
            "common_cost_share_krw": self.common_share,
            "repair_reserve_share_krw": self.repair_share,
            "individual_use_reference_krw": self.individual_reference,
            "individual_use_known": individual_known,
            "estimated_monthly_total_krw": self.total,
            "common_cost_per_m2_krw": self.common_per_m2,
            "notes": list(self.notes),
        }


def estimate_monthly_fee(
    *,
    common_total: float | None,
    repair_levy_total: float | None,
    individual_total: float | None,
    households: int | None,
    billed_area_m2: float | None,
    exclusive_area_m2: float,
) -> FeeEstimate:
    """Estimate one household's monthly bill for a given 전용면적."""
    notes: list[str] = []
    if exclusive_area_m2 <= 0:
        raise ValueError("exclusive_area_m2 must be > 0 / 전용면적은 0보다 커야 합니다")

    common_share = repair_share = None
    common_per = per_m2(common_total, billed_area_m2)
    if billed_area_m2 and common_total is not None:
        common_share = round_half_up(common_total * exclusive_area_m2 / billed_area_m2)
        area_basis = "billed_area_proportional"
        if repair_levy_total is not None:
            repair_share = round_half_up(repair_levy_total * exclusive_area_m2 / billed_area_m2)
    elif households and common_total is not None:
        common_share = round_half_up(common_total / households)
        area_basis = "household_average"
        if repair_levy_total is not None:
            repair_share = round_half_up(repair_levy_total / households)
        notes.append(
            "단지 면적 정보가 없어 세대 평균으로 나눴습니다. 전용면적이 평균과 다르면 오차가 커집니다."
            " / Complex area is unknown, so the household average was used."
        )
    else:
        area_basis = "unavailable"
        notes.append("공용관리비를 세대 면적에 배분할 근거가 없습니다. / No area or household count to apportion with.")

    individual_reference = round_half_up(individual_total / households) if individual_total and households else None
    if individual_total is not None:
        notes.append(
            "개별사용료(전기·수도·가스·난방)는 사용량에 따라 달라 면적 비례로 배분하지 않고 "
            "단지 세대 평균을 참고값으로 썼습니다. / Individual-use charges follow usage, so the "
            "complex average per household is shown instead of an area share."
        )
    return FeeEstimate(
        exclusive_area_m2=exclusive_area_m2,
        area_basis=area_basis,
        common_share=common_share,
        repair_share=repair_share,
        individual_reference=individual_reference,
        common_per_m2=common_per,
        notes=notes,
    )


# --------------------------------------------------------------------------- 장기수선충당금 정산
@dataclass
class LevyChange:
    start: date
    monthly_amount: int


def levy_per_m2_from_complex(total_monthly_levy: float | None, area_m2: float | None) -> float | None:
    """단지 전체 월 부과액 → ㎡당 단가."""
    value = safe_div(total_monthly_levy, area_m2)
    return None if value is None else round(value, 2)


def monthly_levy_from_per_m2(per_m2_value: float | None, exclusive_area_m2: float | None) -> int | None:
    if per_m2_value is None or exclusive_area_m2 is None or per_m2_value < 0 or exclusive_area_m2 <= 0:
        return None
    return round_half_up(per_m2_value * exclusive_area_m2)


def _change_windows(
    start: date,
    end: date,
    base_amount: int,
    changes: Sequence[LevyChange] | None,
) -> list[tuple[date, date, int]]:
    """Split [start, end] at each amount change so every window has one rate."""
    ordered = sorted((c for c in (changes or []) if c.start is not None), key=lambda c: c.start)
    boundaries = [start] + [c.start for c in ordered if start < c.start <= end]
    windows: list[tuple[date, date, int]] = []
    for index, window_start in enumerate(boundaries):
        window_end = boundaries[index + 1] - timedelta(days=1) if index + 1 < len(boundaries) else end
        if window_end < window_start:
            continue
        amount = base_amount
        for change in ordered:
            if change.start <= window_start:
                amount = change.monthly_amount
        windows.append((window_start, window_end, amount))
    return windows


def prorate_levy(
    *,
    monthly_amount: int,
    start: date,
    end: date,
    changes: Sequence[LevyChange] | None = None,
) -> dict[str, Any]:
    """일할 계산: sum over calendar months of (days in period / days in month) × 월 부과액.

    This is how 관리사무소 and courts prorate a monthly charge, so a lease that
    starts on the 20th pays 11/30 of that month — not half a month.
    """
    if end < start:
        raise ValueError("end_date must be on or after start_date / 종료일이 시작일보다 빠릅니다")
    if monthly_amount < 0:
        raise ValueError("monthly_amount must be >= 0 / 월 부과액은 0 이상이어야 합니다")

    by_month: dict[str, dict[str, Any]] = {}
    for window_start, window_end, amount in _change_windows(start, end, monthly_amount, changes):
        cursor = month_first_day(f"{window_start.year:04d}{window_start.month:02d}")
        while cursor <= window_end:
            month = f"{cursor.year:04d}{cursor.month:02d}"
            last = month_last_day(month)
            seg_start = max(window_start, cursor)
            seg_end = min(window_end, last)
            if seg_start <= seg_end:
                days = (seg_end - seg_start).days + 1
                dim = days_in_month(month)
                part = amount * days / dim
                bucket = by_month.get(month)
                if bucket is None:
                    bucket = {
                        "month": month,
                        "days": 0,
                        "days_in_month": dim,
                        "monthly_amount_krw": amount,
                        "raw": 0.0,
                    }
                    by_month[month] = bucket
                bucket["days"] += days
                bucket["raw"] += part
                bucket["monthly_amount_krw"] = amount
            cursor = month_first_day(month_add(month, 1))

    breakdown = []
    for key in sorted(by_month):
        bucket = by_month[key]
        breakdown.append(
            {
                "month": key,
                "days": bucket["days"],
                "days_in_month": bucket["days_in_month"],
                "monthly_amount_krw": bucket["monthly_amount_krw"],
                "amount_krw": round_half_up(bucket.pop("raw")),
            }
        )
    # The statement sums the rounded monthly lines, so a tenant can add them up and
    # reach the same total (a raw-sum total can differ by a won from its own lines).
    total = sum(line["amount_krw"] for line in breakdown)
    return {
        "method": "calendar_proration",
        "method_ko": "일할 계산(월별 일수 비례)",
        "total_krw": total,
        "day_count": (end - start).days + 1,
        "month_count": len(breakdown),
        "equivalents": round(total / monthly_amount, 2) if monthly_amount else None,
        "monthly_amount_krw": monthly_amount,
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "breakdown": breakdown,
        "rate_changes": [
            {"start_date": c.start.isoformat(), "monthly_amount_krw": c.monthly_amount} for c in (changes or [])
        ],
    }


def refund_by_month_count(*, monthly_amount: int, months: int) -> dict[str, Any]:
    """개월 수 기준: months × 월 부과액 (계약서가 월 단위로 정산한 경우)."""
    if months < 0:
        raise ValueError("months must be >= 0 / 개월 수는 0 이상이어야 합니다")
    return {
        "method": "month_count",
        "method_ko": "월할 계산(개월 수 × 월 부과액)",
        "total_krw": round_half_up(monthly_amount * months),
        "day_count": None,
        "month_count": months,
        "equivalents": float(months),
        "monthly_amount_krw": monthly_amount,
        "start_date": None,
        "end_date": None,
        "breakdown": [],
        "rate_changes": [],
    }


# --------------------------------------------------------------------------- comparison
def compare_metrics(
    rows: Sequence[dict[str, Any]],
    *,
    area_key: str = "billed_area_m2",
) -> dict[str, Any]:
    """Per-complex metrics plus the median the others are measured against.

    ``rows`` items need: kapt_code, kapt_name, per_m2_common, per_m2_total,
    per_household_total, months (average already applied by the caller).
    """
    common_values = [r.get("per_m2_common") for r in rows]
    reference = median([v for v in common_values if v is not None])
    enriched = []
    for row in rows:
        item = dict(row)
        item["relative_index"] = relative_index(item.get("per_m2_common"), reference)
        enriched.append(item)
    ranked = sorted(
        (r for r in enriched if r.get("per_m2_common") is not None),
        key=lambda r: r["per_m2_common"],
    )
    for rank, row in enumerate(ranked, start=1):
        row["rank"] = rank
    if ranked:
        cheapest, priciest = ranked[0], ranked[-1]
        gap = None
        if cheapest["per_m2_common"]:
            gap = round((priciest["per_m2_common"] / cheapest["per_m2_common"] - 1) * 100, 1)
        spread = {
            "cheapest": {
                "kapt_code": cheapest["kapt_code"],
                "kapt_name": cheapest["kapt_name"],
                "per_m2_common": cheapest["per_m2_common"],
            },
            "most_expensive": {
                "kapt_code": priciest["kapt_code"],
                "kapt_name": priciest["kapt_name"],
                "per_m2_common": priciest["per_m2_common"],
            },
            "gap_percent": gap,
        }
    else:
        spread = None
    return {
        "reference_per_m2_common": round(reference, 1) if reference is not None else None,
        "reference_basis": "median of the compared complexes / 비교 단지 중위값",
        "rows": enriched,
        "spread": spread,
        "area_key": area_key,
    }


def group_by_season(months: Sequence[str], series: dict[str, Sequence[float | None]]) -> dict[str, Any]:
    """Average a monthly series into K-apt's four seasons."""
    buckets: dict[str, dict[str, list[float]]] = {key: {} for key in SEASON_LABEL_KO}
    for index, month in enumerate(months):
        season = season_of(month)
        for name, values in series.items():
            value = values[index]
            if value is None:
                continue
            buckets.setdefault(season, {}).setdefault(name, []).append(float(value))
    out: dict[str, Any] = {}
    for season, series_values in buckets.items():
        if not series_values:
            continue
        block = {
            "label_ko": SEASON_LABEL_KO[season],
            "label_en": SEASON_LABEL_EN[season],
            "months": [m for m in months if season_of(m) == season],
        }
        for name, values in series_values.items():
            block[name] = round(mean(values), 1) if values else None
        out[season] = block
    return out
