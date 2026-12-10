"""Bundled sample dataset.

Why this exists: MCPize's free plan allows one secret, so the server ships with a
single optional ``DATA_GO_KR_API_KEY``. Until the five K-apt datasets are approved
for that key, data.go.kr answers ``returnReasonCode 30`` for every call. Instead of
returning an error page, the server answers from this dataset and labels it
``data_mode="sample"`` with ``fallback_reason`` — so an agent can demo the whole
flow, and a user is never shown a synthetic number as if it were published.

The records are **synthetic** (단지명에 "(예시)" 표기). Amounts follow realistic
Korean magnitudes so the arithmetic can be checked, but they are not K-apt
published values. ``scripts/build_samples.py`` regenerates the JSON deterministically.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .config import DEFAULT_SAMPLE_DIR
from .kapt import COMMON_OPS, INDIVIDUAL_OPS, ComplexInfo, MonthFee, SourceStatus

log = logging.getLogger(__name__)

SAMPLE_FILE = "apt_samples.json"


def normalise(text: str | None) -> str:
    """단지명 비교용 정규화: 공백·'아파트'·'단지' 제거, 소문자."""
    if not text:
        return ""
    cleaned = str(text).lower()
    for token in ("아파트", "단지", "apt", " "):
        cleaned = cleaned.replace(token, "")
    return cleaned.strip()


@dataclass
class SampleStore:
    directory: Path = DEFAULT_SAMPLE_DIR
    _data: dict[str, Any] | None = None

    def _load(self) -> dict[str, Any]:
        if self._data is not None:
            return self._data
        path = Path(self.directory) / SAMPLE_FILE
        try:
            self._data = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:  # pragma: no cover - packaging guard
            log.error("sample dataset missing at %s", path)
            self._data = {"complexes": [], "months": []}
        return self._data

    # ---- metadata --------------------------------------------------------
    @property
    def disclaimer(self) -> str:
        return self._load().get("disclaimer", "")

    @property
    def months(self) -> list[str]:
        return list(self._load().get("months", []))

    @property
    def latest_month(self) -> str | None:
        months = self.months
        return months[-1] if months else None

    def available_months(self, kapt_code: str) -> list[str]:
        record = self._record(kapt_code)
        return sorted(record.get("months", {}).keys()) if record else []

    # ---- lookup ----------------------------------------------------------
    def _records(self) -> list[dict[str, Any]]:
        return list(self._load().get("complexes", []))

    def _record(self, kapt_code: str) -> dict[str, Any] | None:
        code = str(kapt_code or "").strip().upper()
        for record in self._records():
            if str(record.get("kapt_code", "")).upper() == code:
                return record
        return None

    def all_complexes(self) -> list[ComplexInfo]:
        return [_to_complex(record) for record in self._records()]

    def complex(self, kapt_code: str) -> ComplexInfo | None:
        record = self._record(kapt_code)
        return _to_complex(record) if record else None

    def search(
        self,
        *,
        query: str | None = None,
        sido: str | None = None,
        sigungu: str | None = None,
        bjd_prefix: str | None = None,
        limit: int = 10,
    ) -> list[ComplexInfo]:
        needle = normalise(query)
        results: list[ComplexInfo] = []
        for record in self._records():
            if sido and sido not in (record.get("sido") or "") and sido not in (record.get("address") or ""):
                continue
            if (
                sigungu
                and sigungu not in (record.get("sigungu") or "")
                and sigungu not in (record.get("address") or "")
            ):
                continue
            if bjd_prefix and not str(record.get("bjd_code") or "").startswith(str(bjd_prefix)):
                continue
            if needle:
                haystack = " ".join(
                    [
                        normalise(record.get("kapt_name")),
                        " ".join(normalise(alias) for alias in record.get("aliases", [])),
                        normalise(record.get("dong")),
                        normalise(record.get("sigungu")),
                        normalise(record.get("address")),
                    ]
                )
                if needle not in haystack:
                    continue
            results.append(_to_complex(record))
        return results[:limit]

    # ---- fee -------------------------------------------------------------
    def month_fee(self, kapt_code: str, month: str) -> MonthFee | None:
        record = self._record(kapt_code)
        if not record:
            return None
        months = record.get("months", {})
        payload = months.get(month)
        if payload is None:
            return None
        common = {key: payload.get("common", {}).get(key) for key in (spec.key for spec in COMMON_OPS)}
        individual = {key: payload.get("individual", {}).get(key) for key in (spec.key for spec in INDIVIDUAL_OPS)}
        repair = dict(payload.get("repair", {}))
        details: dict[str, Any] = {
            "common_cost": {
                spec.key: {
                    "label_ko": spec.label_ko,
                    "label_en": spec.label_en,
                    "op": spec.op,
                    "status": "sample",
                    "field_mapping": "declared",
                }
                for spec in COMMON_OPS
            },
            "individual_cost": {
                spec.key: {
                    "label_ko": spec.label_ko,
                    "label_en": spec.label_en,
                    "op": spec.op,
                    "status": "sample",
                    "field_mapping": "declared",
                }
                for spec in INDIVIDUAL_OPS
            },
            "repair_reserve": {},
            "blocks": {
                "common_cost": SourceStatus(
                    "common_cost",
                    "sample",
                    endpoint="bundled_sample",
                    rows=len(COMMON_OPS),
                    operations_ok=len(COMMON_OPS),
                ).to_dict(),
                "individual_cost": SourceStatus(
                    "individual_cost",
                    "sample",
                    endpoint="bundled_sample",
                    rows=len(INDIVIDUAL_OPS),
                    operations_ok=len(INDIVIDUAL_OPS),
                ).to_dict(),
                "repair_reserve": SourceStatus(
                    "repair_reserve", "sample", endpoint="bundled_sample", rows=4, operations_ok=4
                ).to_dict(),
            },
        }
        return MonthFee(
            kapt_code=str(record["kapt_code"]),
            month=month,
            kapt_name=record.get("kapt_name"),
            common=common,
            individual=individual,
            repair=repair,
            details=details,
        )

    def months_for(self, kapt_code: str, requested: Sequence[str]) -> list[str]:
        available = set(self.available_months(kapt_code))
        return [m for m in requested if m in available]


def _to_complex(record: dict[str, Any]) -> ComplexInfo:
    return ComplexInfo(
        kapt_code=str(record.get("kapt_code", "")),
        kapt_name=record.get("kapt_name"),
        address=record.get("address"),
        road_address=record.get("road_address"),
        bjd_code=record.get("bjd_code"),
        households=record.get("households"),
        dong_count=record.get("dong_count"),
        ho_count=record.get("households"),
        approval_date=record.get("approval_date"),
        built_year=int(record["approval_date"][:4]) if record.get("approval_date") else None,
        management_type=record.get("management_type"),
        heating_type=record.get("heating_type"),
        sale_type=record.get("sale_type"),
        billed_area_m2=record.get("billed_area_m2"),
        exclusive_area_m2=record.get("exclusive_area_m2"),
        total_floor_area_m2=record.get("total_floor_area_m2"),
        elevator_count=record.get("elevator_count"),
        parking_underground=record.get("parking_underground"),
        sido=record.get("sido"),
        sigungu=record.get("sigungu"),
        dong=record.get("dong"),
        sample=True,
    )
