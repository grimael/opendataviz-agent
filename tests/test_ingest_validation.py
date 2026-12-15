"""Hermetic tests for the Pandera raw-data contracts."""

import pandas as pd
import pytest

from ingest.validation import (
    IngestValidationError,
    validate_observations,
)

WORLD_BANK_ROW = {
    "country_iso3": "KEN",
    "country_name": "Kenya",
    "indicator_code": "SP.POP.TOTL",
    "indicator_name": "Population, total",
    "year": 2024,
    "value": 55_000_000.0,
    "unit": "count",
    "obs_status": "",
    "decimal": 0,
}

IMF_ROW = {
    "country_iso3": "KEN",
    "country_name": "Kenya",
    "indicator_code": "NGDP_RPCH",
    "indicator_name": "Real GDP growth",
    "year": 2024,
    "value": 4.6,
    "unit": "%",
    "frequency": "A",
    "is_forecast": False,
    "source": "imf",
}


def test_worldbank_valid_rows_pass():
    validated = validate_observations([WORLD_BANK_ROW], source_key="worldbank")

    assert isinstance(validated, pd.DataFrame)
    assert validated.loc[0, "country_iso3"] == "KEN"
    assert validated.loc[0, "value"] == pytest.approx(55_000_000.0)


def test_worldbank_invalid_year_is_rejected():
    with pytest.raises(IngestValidationError, match="worldbank contract"):
        validate_observations(
            [{**WORLD_BANK_ROW, "year": "not-a-year"}],
            source_key="worldbank",
        )


def test_worldbank_invalid_country_code_is_rejected():
    with pytest.raises(IngestValidationError):
        validate_observations(
            [{**WORLD_BANK_ROW, "country_iso3": "KE"}],
            source_key="worldbank",
        )


def test_imf_valid_rows_pass():
    validated = validate_observations([IMF_ROW], source_key="imf")

    assert bool(validated.loc[0, "is_forecast"]) is False


def test_imf_invalid_frequency_is_rejected():
    with pytest.raises(IngestValidationError):
        validate_observations(
            [{**IMF_ROW, "frequency": "Q"}],
            source_key="imf",
        )


def test_imf_invalid_source_is_rejected():
    with pytest.raises(IngestValidationError):
        validate_observations(
            [{**IMF_ROW, "source": "worldbank"}],
            source_key="imf",
        )


def test_empty_rows_return_empty_frame():
    validated = validate_observations([], source_key="worldbank")

    assert validated.empty
