"""Tests for the FAOSTAT food and agriculture ingestion connector."""

from __future__ import annotations

import pytest

from ingest.config import FAOSTAT_INDICATORS_BY_CODE
from ingest.sources.faostat import (
    parse_faostat_data,
    resolve_indicator_codes,
)


def test_resolve_indicator_codes_default():
    """Default resolution returns all configured FAOSTAT indicators."""
    codes = resolve_indicator_codes(None)
    assert len(codes) == len(FAOSTAT_INDICATORS_BY_CODE)
    assert "FS" in codes
    assert "QCL" in codes


def test_resolve_indicator_codes_invalid():
    """Requesting an invalid code raises ValueError."""
    with pytest.raises(ValueError, match="Unknown FAOSTAT indicator"):
        resolve_indicator_codes(["INVALID_FAO_999"])


def test_parse_faostat_data_empty():
    """Empty or None payload returns empty list."""
    assert parse_faostat_data({}, "FS", "Prevalence of undernourishment", "%") == []


def test_parse_faostat_data_valid():
    """Parse simulated FAOSTAT JSON dataset."""
    fake_json = {
        "data": [
            {
                "Area Code (ISO3)": "KEN",
                "Year": 2023,
                "Value": 27.8,
                "Unit": "%",
            },
            {
                "Area Code (ISO3)": "KEN",
                "Year": 2024,
                "Value": 26.5,
                "Unit": "%",
            },
            {
                "Area Code (ISO3)": "USA",  # non-african -> filtered out
                "Year": 2023,
                "Value": 2.5,
                "Unit": "%",
            },
        ]
    }

    records = parse_faostat_data(fake_json, "FS", "Prevalence of undernourishment", "%")
    assert len(records) == 2
    assert all(r["country_iso3"] == "KEN" for r in records)
    assert records[0]["year"] == 2023
    assert records[0]["value"] == 27.8
    assert records[1]["year"] == 2024
    assert records[1]["value"] == 26.5
    assert records[0]["source"] == "faostat"
