"""Bundled sample dataset: search, lookup and the honesty markers."""

from __future__ import annotations

from kr_apt_fee_mcp.samples import SampleStore, normalise


class TestNormalise:
    def test_strips_apartment_suffix(self):
        assert normalise("래미안 아파트") == "래미안"

    def test_strips_spaces_and_lowercases(self):
        assert normalise("  Raemian  ") == "raemian"

    def test_none(self):
        assert normalise(None) == ""


class TestStore:
    def test_loads_complexes(self, sample_runtime):
        store = sample_runtime.samples
        assert len(store.all_complexes()) >= 5
        assert store.latest_month == "202610"

    def test_search_by_name(self, sample_runtime):
        results = sample_runtime.samples.search(query="래미안")
        assert [c.kapt_code for c in results] == ["S10001"]

    def test_search_by_alias(self, sample_runtime):
        results = sample_runtime.samples.search(query="목동7단지")
        assert results and results[0].kapt_code == "S10004"

    def test_search_by_sido(self, sample_runtime):
        results = sample_runtime.samples.search(sido="서울특별시", limit=10)
        assert {c.kapt_code for c in results} == {"S10001", "S10002", "S10004"}

    def test_search_by_sigungu(self, sample_runtime):
        results = sample_runtime.samples.search(sigungu="강남구")
        assert len(results) == 2

    def test_search_by_bjd_prefix(self, sample_runtime):
        results = sample_runtime.samples.search(bjd_prefix="41465")
        assert [c.kapt_code for c in results] == ["S10003"]

    def test_search_respects_limit(self, sample_runtime):
        assert len(sample_runtime.samples.search(limit=2)) == 2

    def test_search_no_match(self, sample_runtime):
        assert sample_runtime.samples.search(query="존재하지않는단지") == []

    def test_complex_roundtrip(self, sample_runtime):
        info = sample_runtime.samples.complex("S10001")
        assert info.sample is True
        assert info.households == 1598
        assert info.per_household_area_m2 == round(141300 / 1598, 2)

    def test_unknown_code(self, sample_runtime):
        assert sample_runtime.samples.complex("S99999") is None

    def test_month_fee_covers_all_categories(self, sample_runtime):
        fee = sample_runtime.samples.month_fee("S10001", "202610")
        assert len(fee.common) == 10
        assert len(fee.individual) == 4
        assert fee.repair_levy and fee.repair_levy > 0

    def test_month_fee_blocks_are_sample(self, sample_runtime):
        fee = sample_runtime.samples.month_fee("S10001", "202610")
        assert fee.details["blocks"]["common_cost"]["status"] == "sample"

    def test_month_fee_missing_month(self, sample_runtime):
        assert sample_runtime.samples.month_fee("S10001", "201901") is None

    def test_available_months(self, sample_runtime):
        months = sample_runtime.samples.available_months("S10001")
        assert months[0] == "202601" and months[-1] == "202610"

    def test_dataset_is_marked_synthetic(self, sample_runtime):
        store = sample_runtime.samples
        assert "합성" in store.disclaimer
        assert "synthetic" in store.disclaimer.lower()

    def test_missing_file_is_empty_not_a_crash(self, tmp_path):
        store = SampleStore(tmp_path)
        assert store.all_complexes() == []
        assert store.latest_month is None
