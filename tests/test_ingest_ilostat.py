"""Tests for the ILOSTAT labour statistics ingestion connector."""

from __future__ import annotations

import pytest

from ingest.config import ILOSTAT_INDICATORS_BY_CODE
from ingest.sources.ilostat import (
    parse_ilostat_sdmx,
    resolve_indicator_codes,
)


def test_resolve_indicator_codes_default():
    """Default resolution returns all configured ILOSTAT indicators."""
    codes = resolve_indicator_codes(None)
    assert len(codes) == len(ILOSTAT_INDICATORS_BY_CODE)
    assert "UNE_DEAP_SEX_AGE_RT" in codes
    assert "EMP_TEMP_SEX_AGE_STE_NB" in codes


def test_resolve_indicator_codes_invalid():
    """Requesting an invalid code raises ValueError."""
    with pytest.raises(ValueError, match="Unknown ILOSTAT indicator"):
        resolve_indicator_codes(["UNKNOWN_CODE_999"])


def test_parse_ilostat_sdmx_empty():
    """Empty or None payload returns empty list."""
    assert parse_ilostat_sdmx({}, "UNE_DEAP_SEX_AGE_RT", "Unemployment rate", "%") == []


def test_parse_ilostat_sdmx_valid():
    """Parse simulated ILOSTAT SDMX-JSON payload."""
    fake_sdmx = {
        "structure": {
            "dimensions": {
                "series": [
                    {
                        "id": "REF_AREA",
                        "values": [{"id": "CIV", "name": "Cote d'Ivoire"}, {"id": "DEU", "name": "Germany"}],
                    }
                ],
                "observation": [
                    {
                        "id": "TIME_PERIOD",
                        "values": [{"id": "2023"}, {"id": "2024"}],
                    }
                ],
            }
        },
        "dataSets": [
            {
                "series": {
                    "0": {  # CIV
                        "observations": {
                            "0": [2.6],
                            "1": [2.4],
                        }
                    },
                    "1": {  # DEU (filtered out)
                        "observations": {
                            "0": [3.1],
                        }
                    },
                }
            }
        ],
    }

    records = parse_ilostat_sdmx(fake_sdmx, "UNE_DEAP_SEX_AGE_RT", "Unemployment rate", "%")
    assert len(records) == 2
    assert all(r["country_iso3"] == "CIV" for r in records)
    assert records[0]["year"] == 2023
    assert records[0]["value"] == 2.6
    assert records[1]["year"] == 2024
    assert records[1]["value"] == 2.4
    assert records[0]["source"] == "ilostat"
