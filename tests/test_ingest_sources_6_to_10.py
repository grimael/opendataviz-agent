"""Tests for the 10 multi-source ingestion connectors."""

from __future__ import annotations

from ingest.config import (
    AFDB_INDICATORS_BY_CODE,
    COMTRADE_INDICATORS_BY_CODE,
    ITU_INDICATORS_BY_CODE,
    UNESCO_INDICATORS_BY_CODE,
    WHO_INDICATORS_BY_CODE,
)
from ingest.sources.afdb import parse_afdb_data, resolve_indicator_codes as resolve_afdb
from ingest.sources.comtrade import parse_comtrade_data, resolve_indicator_codes as resolve_comtrade
from ingest.sources.itu import parse_itu_data, resolve_indicator_codes as resolve_itu
from ingest.sources.public_data import afdb_rows
from ingest.sources.unesco import resolve_indicator_codes as resolve_unesco
from ingest.sources.who import parse_who_data, resolve_indicator_codes as resolve_who


def test_sources_indicators_resolution():
    """All connectors resolve their configured indicators properly."""
    assert len(resolve_who(None)) == len(WHO_INDICATORS_BY_CODE)
    assert len(resolve_itu(None)) == len(ITU_INDICATORS_BY_CODE)
    assert len(resolve_unesco(None)) == len(UNESCO_INDICATORS_BY_CODE)
    assert len(resolve_comtrade(None)) == len(COMTRADE_INDICATORS_BY_CODE)
    assert len(resolve_afdb(None)) == len(AFDB_INDICATORS_BY_CODE)


def test_who_parsing():
    fake_who = {
        "value": [
            {"SpatialDim": "GHA", "TimeDim": 2023, "NumericValue": 64.1},
            {"SpatialDim": "USA", "TimeDim": 2023, "NumericValue": 78.5},
        ]
    }
    rows = parse_who_data(fake_who, "WHOSIS_000001", "Life expectancy", "years")
    assert len(rows) == 1
    assert rows[0]["country_iso3"] == "GHA"
    assert rows[0]["value"] == 64.1
    assert rows[0]["source"] == "who"


def test_itu_parsing():
    fake_itu = {
        "data": [
            {"iso3": "RWA", "year": 2023, "value": 34.2},
            {"iso3": "FRA", "year": 2023, "value": 89.0},
        ]
    }
    rows = parse_itu_data(fake_itu, "INT_USERS", "Internet users", "%")
    assert len(rows) == 1
    assert rows[0]["country_iso3"] == "RWA"
    assert rows[0]["value"] == 34.2
    assert rows[0]["source"] == "itu"


def test_comtrade_parsing():
    fake_comtrade = {
        "data": [
            {"reporterISO": "ZAF", "period": 2023, "primaryValue": 110500000000.0},
            {"reporterISO": "CHN", "period": 2023, "primaryValue": 3000000000000.0},
        ]
    }
    rows = parse_comtrade_data(fake_comtrade, "TOTAL_EXPORT", "Exports", "USD")
    assert len(rows) == 1
    assert rows[0]["country_iso3"] == "ZAF"
    assert rows[0]["value"] == 110500000000.0
    assert rows[0]["source"] == "comtrade"


def test_afdb_parsing():
    fake_afdb = {
        "data": [
            {"CountryCode": "MAR", "Year": 2023, "Value": 85.3},
        ]
    }
    rows = parse_afdb_data(fake_afdb, "INFR_INDEX", "AIDI Index", "index")
    assert len(rows) == 1
    assert rows[0]["country_iso3"] == "MAR"
    assert rows[0]["value"] == 85.3
    assert rows[0]["source"] == "afdb"


def test_comtrade_uses_numeric_reporter_code_and_preserves_zero():
    payload = {"data": [{"reporterISO": None, "reporterCode": 288, "period": "2023", "primaryValue": 0}]}
    rows = parse_comtrade_data(payload, "TOTAL_EXPORT", "Exports", "USD")
    assert [(row["country_iso3"], row["value"]) for row in rows] == [("GHA", 0)]


def test_afdb_counts_distinct_reported_activities():
    def fetch(url, params):
        assert url.endswith("/q")
        assert params["reporting_ref"] == "XM-DAC-46002"
        return {"rows": [
            {"aid": "a", "country_code": "GH", "day_start": 0},
            {"aid": "a", "country_code": "GH", "day_start": 0},
            {"aid": "b", "country_code": "GH", "day_start": 1},
            {"aid": "c", "country_code": "US", "day_start": 1},
        ]}

    rows = afdb_rows(AFDB_INDICATORS_BY_CODE["IATI_ACTIVITY_STARTS"], fetch)
    assert [(row["country_iso3"], row["year"], row["value"]) for row in rows] == [("GHA", 1970, 2)]
