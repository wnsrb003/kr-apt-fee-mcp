"""Regenerate the bundled sample dataset (deterministic).

    uv run python scripts/build_samples.py

The dataset is synthetic. It exists so the server can demonstrate every tool
while the K-apt datasets are not yet approved for the deployment key, and every
response built from it is labelled ``data_mode="sample"``. Do not present these
numbers as K-apt published values.
"""

from __future__ import annotations

import json
import random
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "src" / "kr_apt_fee_mcp" / "data" / "samples" / "apt_samples.json"

MONTHS = [f"2026{m:02d}" for m in range(1, 11)]

# 공용관리비 항목 구성비 (합계 1.0) — 실제 회계처리기준 항목 순서를 따른다.
COMMON_SHARES = {
    "labor": 0.440,
    "guard": 0.200,
    "cleaning": 0.100,
    "elevator": 0.045,
    "disinfection": 0.012,
    "tax": 0.110,
    "office": 0.060,
    "vehicle": 0.010,
    "other": 0.021,
    "clothing": 0.002,
}

HEATING_FACTOR = {
    1: 3.2,
    2: 3.0,
    3: 2.2,
    4: 1.3,
    5: 0.6,
    6: 0.35,
    7: 0.30,
    8: 0.30,
    9: 0.35,
    10: 0.7,
    11: 1.8,
    12: 3.3,
}

COMPLEXES = [
    {
        "kapt_code": "S10001",
        "kapt_name": "샘플 래미안대치(예시)",
        "aliases": ["래미안", "래미안대치팰리스", "대치"],
        "address": "서울특별시 강남구 대치동 000(예시)",
        "road_address": "서울특별시 강남구 영동대로 000(예시)",
        "bjd_code": "1168010600",
        "sido": "서울특별시",
        "sigungu": "강남구",
        "dong": "대치동",
        "households": 1598,
        "dong_count": 14,
        "approval_date": "20150831",
        "management_type": "위탁관리",
        "heating_type": "지역난방",
        "billed_area_m2": 180864.0,
        "exclusive_area_m2": 141300.0,
        "total_floor_area_m2": 351200.0,
        "elevator_count": 42,
        "parking_underground": 2100,
        "common_per_m2": 1700.0,
        "repair_per_m2": 150.0,
        "accumulation_rate": 2.4,
    },
    {
        "kapt_code": "S10002",
        "kapt_name": "샘플 은마(예시)",
        "aliases": ["은마", "은마아파트", "대치동은마"],
        "address": "서울특별시 강남구 대치동 000(예시)",
        "road_address": "서울특별시 강남구 삼성로 000(예시)",
        "bjd_code": "1168010600",
        "sido": "서울특별시",
        "sigungu": "강남구",
        "dong": "대치동",
        "households": 4424,
        "dong_count": 28,
        "approval_date": "19790630",
        "management_type": "위탁관리",
        "heating_type": "개별난방",
        "billed_area_m2": 422400.0,
        "exclusive_area_m2": 330000.0,
        "total_floor_area_m2": 402500.0,
        "elevator_count": 56,
        "parking_underground": 1200,
        "common_per_m2": 1360.0,
        "repair_per_m2": 95.0,
        "accumulation_rate": 1.7,
    },
    {
        "kapt_code": "S10003",
        "kapt_name": "샘플 성복역롯데캐슬(예시)",
        "aliases": ["성복역롯데캐슬", "성복역", "롯데캐슬", "수지"],
        "address": "경기도 용인시 수지구 성복동 000(예시)",
        "road_address": "경기도 용인시 수지구 수지로 000(예시)",
        "bjd_code": "4146510300",
        "sido": "경기도",
        "sigungu": "용인시 수지구",
        "dong": "성복동",
        "households": 1490,
        "dong_count": 12,
        "approval_date": "20131014",
        "management_type": "위탁관리",
        "heating_type": "지역난방",
        "billed_area_m2": 143872.0,
        "exclusive_area_m2": 112400.0,
        "total_floor_area_m2": 265000.0,
        "elevator_count": 30,
        "parking_underground": 2050,
        "common_per_m2": 1560.0,
        "repair_per_m2": 130.0,
        "accumulation_rate": 2.1,
    },
    {
        "kapt_code": "S10004",
        "kapt_name": "샘플 목동신시가지7(예시)",
        "aliases": ["목동신시가지", "목동7단지", "목동"],
        "address": "서울특별시 양천구 목동 000(예시)",
        "road_address": "서울특별시 양천구 목동서로 000(예시)",
        "bjd_code": "1147010500",
        "sido": "서울특별시",
        "sigungu": "양천구",
        "dong": "목동",
        "households": 2430,
        "dong_count": 24,
        "approval_date": "19861031",
        "management_type": "위탁관리",
        "heating_type": "중앙난방",
        "billed_area_m2": 224000.0,
        "exclusive_area_m2": 175000.0,
        "total_floor_area_m2": 312000.0,
        "elevator_count": 48,
        "parking_underground": 900,
        "common_per_m2": 1420.0,
        "repair_per_m2": 90.0,
        "accumulation_rate": 1.6,
    },
    {
        "kapt_code": "S10005",
        "kapt_name": "샘플 해운대엘시티(예시)",
        "aliases": ["엘시티", "해운대", "해운대엘시티"],
        "address": "부산광역시 해운대구 우동 000(예시)",
        "road_address": "부산광역시 해운대구 달맞이길 000(예시)",
        "bjd_code": "2635010600",
        "sido": "부산광역시",
        "sigungu": "해운대구",
        "dong": "우동",
        "households": 1300,
        "dong_count": 3,
        "approval_date": "20191001",
        "management_type": "위탁관리",
        "heating_type": "지역난방",
        "billed_area_m2": 122880.0,
        "exclusive_area_m2": 96000.0,
        "total_floor_area_m2": 610000.0,
        "elevator_count": 18,
        "parking_underground": 2400,
        "common_per_m2": 2150.0,
        "repair_per_m2": 240.0,
        "accumulation_rate": 3.2,
    },
    {
        "kapt_code": "S10006",
        "kapt_name": "샘플 판교푸르지오(예시)",
        "aliases": ["판교", "푸르지오", "판교푸르지오"],
        "address": "경기도 성남시 분당구 판교동 000(예시)",
        "road_address": "경기도 성남시 분당구 판교로 000(예시)",
        "bjd_code": "4113510900",
        "sido": "경기도",
        "sigungu": "성남시 분당구",
        "dong": "판교동",
        "households": 900,
        "dong_count": 10,
        "approval_date": "20090622",
        "management_type": "위탁관리",
        "heating_type": "개별난방",
        "billed_area_m2": 78720.0,
        "exclusive_area_m2": 61500.0,
        "total_floor_area_m2": 128000.0,
        "elevator_count": 20,
        "parking_underground": 1100,
        "common_per_m2": 1480.0,
        "repair_per_m2": 115.0,
        "accumulation_rate": 1.9,
    },
]

INDIVIDUAL_BASE = {
    "지역난방": {"heating": 28000, "hot_water": 9000, "water": 8000, "electricity": 18000},
    "중앙난방": {"heating": 24000, "hot_water": 8000, "water": 9000, "electricity": 20000},
    "개별난방": {"heating": 8000, "hot_water": 5000, "water": 9000, "electricity": 26000},
}


def build_month(complex_row: dict, month: str, rng: random.Random) -> dict:
    mon = int(month[4:])
    noise = lambda scale: 1 + rng.uniform(-scale, scale)  # noqa: E731

    common_total = complex_row["billed_area_m2"] * complex_row["common_per_m2"] * noise(0.02)
    common = {}
    for key, share in COMMON_SHARES.items():
        amount = common_total * share * noise(0.03)
        common[key] = int(round(amount / 100) * 100)

    base = INDIVIDUAL_BASE[complex_row["heating_type"]]
    factor = HEATING_FACTOR[mon]
    individual = {
        "heating": int(round(base["heating"] * factor * noise(0.04)) * complex_row["households"]),
        "hot_water": int(
            round(base["hot_water"] * (1 + 0.15 * (factor - 1)) * noise(0.03)) * complex_row["households"]
        ),
        "water": int(round(base["water"] * (1 + 0.05 * (factor - 1)) * noise(0.03)) * complex_row["households"]),
        "electricity": int(
            round(base["electricity"] * (1.25 if mon in (7, 8) else 1.0) * noise(0.04)) * complex_row["households"]
        ),
    }

    levy = int(round(complex_row["exclusive_area_m2"] * complex_row["repair_per_m2"] * noise(0.01) / 10) * 10)
    repair = {
        "monthly_levy": levy,
        "monthly_spent": int(round(levy * rng.uniform(0.2, 0.9) / 10) * 10),
        "balance": int(round(levy * rng.uniform(28, 44) / 100) * 100),
        "rate_percent": round(complex_row["accumulation_rate"] * noise(0.05), 2),
    }
    return {"common": common, "individual": individual, "repair": repair}


def main() -> None:
    payload = {
        "schema_version": 1,
        "generated_by": "scripts/build_samples.py",
        "synthetic": True,
        "disclaimer": (
            "합성 예시 데이터입니다. 실제 K-apt 공표값이 아니며, 공공데이터포털 K-apt API 활용신청이 "
            "승인되면 같은 도구가 실데이터를 반환합니다. / Synthetic sample data, not K-apt published values."
        ),
        "months": MONTHS,
        "complexes": [],
    }
    for index, row in enumerate(COMPLEXES):
        rng = random.Random(20261210 + index)
        record = {
            key: value
            for key, value in row.items()
            if key not in {"common_per_m2", "repair_per_m2", "accumulation_rate"}
        }
        record["months"] = {month: build_month(row, month, rng) for month in MONTHS}
        payload["complexes"].append(record)

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    size = OUT.stat().st_size / 1024
    print(f"wrote {OUT} ({size:.1f} KiB, {len(payload['complexes'])} complexes × {len(MONTHS)} months)")


if __name__ == "__main__":
    main()
