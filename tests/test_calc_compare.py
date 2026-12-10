"""Comparison and seasonal grouping."""

from __future__ import annotations

from kr_apt_fee_mcp.calc import compare_metrics, group_by_season, relative_index


def rows():
    return [
        {
            "kapt_code": "A",
            "kapt_name": "가",
            "per_m2_common": 2000.0,
            "per_m2_total": 3000.0,
            "per_household_total": 200000.0,
        },
        {
            "kapt_code": "B",
            "kapt_name": "나",
            "per_m2_common": 1000.0,
            "per_m2_total": 1800.0,
            "per_household_total": 120000.0,
        },
        {
            "kapt_code": "C",
            "kapt_name": "다",
            "per_m2_common": 3000.0,
            "per_m2_total": 4200.0,
            "per_household_total": 280000.0,
        },
    ]


class TestCompareMetrics:
    def test_median_reference(self):
        result = compare_metrics(rows())
        assert result["reference_per_m2_common"] == 2000.0

    def test_relative_index_of_each(self):
        result = compare_metrics(rows())
        index = {row["kapt_code"]: row["relative_index"] for row in result["rows"]}
        assert index == {"A": 100.0, "B": 50.0, "C": 150.0}

    def test_rank_order(self):
        result = compare_metrics(rows())
        rank = {row["kapt_code"]: row["rank"] for row in result["rows"]}
        assert rank == {"B": 1, "A": 2, "C": 3}

    def test_spread(self):
        spread = compare_metrics(rows())["spread"]
        assert spread["cheapest"]["kapt_code"] == "B"
        assert spread["most_expensive"]["kapt_code"] == "C"
        assert spread["gap_percent"] == 200.0

    def test_single_row_has_no_gap(self):
        spread = compare_metrics(rows()[:1])["spread"]
        assert spread["gap_percent"] == 0.0

    def test_empty_rows(self):
        result = compare_metrics([])
        assert result["reference_per_m2_common"] is None
        assert result["spread"] is None

    def test_rows_without_per_m2_are_kept(self):
        data = rows() + [{"kapt_code": "D", "kapt_name": "라", "per_m2_common": None}]
        result = compare_metrics(data)
        assert len(result["rows"]) == 4
        assert result["reference_per_m2_common"] == 2000.0

    def test_area_key_reported(self):
        assert compare_metrics(rows())["area_key"] == "billed_area_m2"


class TestSeasonGrouping:
    def test_winter_and_summer_buckets(self):
        months = ["202612", "202601", "202607", "202608"]
        series = {"heating": [100.0, 80.0, 10.0, 12.0]}
        result = group_by_season(months, series)
        assert result["winter"]["heating"] == 90.0
        assert result["summer"]["heating"] == 11.0

    def test_months_listed_per_season(self):
        result = group_by_season(["202612", "202601"], {"x": [1.0, 2.0]})
        assert result["winter"]["months"] == ["202612", "202601"]

    def test_missing_values_skipped(self):
        result = group_by_season(["202601", "202602"], {"x": [None, 50.0]})
        assert result["winter"]["x"] == 50.0

    def test_empty_season_absent(self):
        result = group_by_season(["202607"], {"x": [1.0]})
        assert "winter" not in result

    def test_labels_are_bilingual(self):
        result = group_by_season(["202607"], {"x": [1.0]})
        assert "여름" in result["summer"]["label_ko"]
        assert "summer" in result["summer"]["label_en"]

    def test_relative_index_helper(self):
        assert relative_index(118.0, 100.0) == 118.0
