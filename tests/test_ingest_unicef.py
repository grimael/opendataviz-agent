"""Tests for the UNICEF ingestion connector and SDMX-JSON parser."""

from __future__ import annotations

import pytest

from ingest.config import UNICEF_INDICATORS_BY_CODE
from ingest.sources.unicef import (
    parse_unicef_sdmx,
    resolve_indicator_codes,
)


def test_resolve_indicator_codes_default():
    """Default resolution returns all configured UNICEF indicator codes."""
    codes = resolve_indicator_codes(None)
    assert len(codes) == len(UNICEF_INDICATORS_BY_CODE)
    assert "CME_MRY0T4" in codes
    assert "WS_PPL_W-SM" in codes


def test_resolve_indicator_codes_invalid():
    """Requesting an unknown indicator raises ValueError."""
    with pytest.raises(ValueError, match="Unknown UNICEF indicator"):
        resolve_indicator_codes(["INVALID_CODE_123"])


def test_parse_unicef_sdmx_empty():
    """Empty or None payload returns empty list."""
    assert parse_unicef_sdmx({}, "CME_MRY0T4", "Mortality", "deaths") == []


def test_parse_unicef_sdmx_valid_fixture():
    """Parse a simulated UNICEF SDMX-JSON dataset."""
    fake_sdmx = {
        "structure": {
            "dimensions": {
                "series": [
                    {
                        "id": "REF_AREA",
                        "values": [{"id": "SEN", "name": "Senegal"}, {"id": "FRA", "name": "France"}],
                    }
                ],
                "observation": [
                    {
                        "id": "TIME_PERIOD",
                        "values": [{"id": "2022"}, {"id": "2023"}],
                    }
                ],
            }
        },
        "dataSets": [
            {
                "series": {
                    "0": {  # SEN
                        "observations": {
                            "0": [38.5],  # 2022
                            "1": [36.2],  # 2023
                        }
                    },
                    "1": {  # FRA (non-african -> should be filtered out)
                        "observations": {
                            "0": [4.1],
                        }
                    },
                }
            }
        ],
    }

    records = parse_unicef_sdmx(fake_sdmx, "CME_MRY0T4", "Under-five mortality rate", "deaths per 1,000")
    assert len(records) == 2
    assert all(r["country_iso3"] == "SEN" for r in records)
    assert records[0]["year"] == 2022
    assert records[0]["value"] == 38.5
    assert records[1]["year"] == 2023
    assert records[1]["value"] == 36.2
    assert records[0]["source"] == "unicef"
