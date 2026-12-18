"""Offline tests for the parallel World Bank extractor."""

import pytest

from pipeline import extract
from pipeline.config import INDICATORS


def test_extract_all_runs_only_requested_codes(monkeypatch):
    seen = []

    def fake_fetch(code, meta, date_range=None):
        seen.append(code)
        return [{"indicator": {"id": code}, "value": 1}]

    monkeypatch.setattr(extract, "_fetch_indicator", fake_fetch)
    codes = [code for code, meta in INDICATORS.items() if meta["category"] == "Agriculture"]
    records = extract.extract_all(codes=codes, max_workers=2)
    assert sorted(seen) == sorted(codes)
    assert len(records) == len(codes)


def test_extract_all_isolates_single_indicator_failure(monkeypatch):
    def fake_fetch(code, meta, date_range=None):
        if code == "NY.GDP.MKTP.CD":
            raise RuntimeError("boom")
        return [{"indicator": {"id": code}, "value": 2}]

    monkeypatch.setattr(extract, "_fetch_indicator", fake_fetch)
    records = extract.extract_all(
        codes=["NY.GDP.MKTP.CD", "SP.POP.TOTL"], max_workers=2
    )
    assert [r["indicator"]["id"] for r in records] == ["SP.POP.TOTL"]


def test_extract_all_strict_raises_when_an_indicator_fails(monkeypatch):
    def fake_fetch(code, meta, date_range=None):
        if code == "NY.GDP.MKTP.CD":
            raise extract.WorldBankFetchError("all attempts failed")
        return [{"indicator": {"id": code}, "value": 2}]

    monkeypatch.setattr(extract, "_fetch_indicator", fake_fetch)
    with pytest.raises(extract.WorldBankFetchError, match="NY.GDP.MKTP.CD"):
        extract.extract_all(
            codes=["NY.GDP.MKTP.CD", "SP.POP.TOTL"], max_workers=2, strict=True
        )


def test_extract_all_ignores_unknown_codes(monkeypatch):
    def fake_fetch(*args, **kwargs):
        raise AssertionError("unknown codes must not be fetched")

    monkeypatch.setattr(extract, "_fetch_indicator", fake_fetch)
    assert extract.extract_all(codes=["NOT_A_CODE"]) == []
