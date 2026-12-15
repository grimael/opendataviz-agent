"""Offline tests for IMF WEO SDMX-JSON extraction."""

import json
from pathlib import Path

import pytest

from ingest.sources.imf_weo import (
    IMFWEOResponseError,
    imf_weo_resource,
    parse_sdmx_json,
    resolve_indicator_codes,
)


FIXTURE_PATH = (
    Path(__file__).parent
    / "fixtures"
    / "imf_weo_ngdp_rpch.json"
)


def _fixture():
    return json.loads(
        FIXTURE_PATH.read_text(encoding="utf-8")
    )


def test_resource_builds_url_and_parses_sdmx_json():
    calls = []

    def fake_fetch(url, params):
        calls.append((url, dict(params)))
        return _fixture()

    rows = list(
        imf_weo_resource(
            start_year=2025,
            end_year=2027,
            indicator_codes=["NGDP_RPCH"],
            vintage_year=2026,
            fetch=fake_fetch,
        )
    )

    assert calls == [
        (
            (
                "https://api.imf.org/external/sdmx/2.1"
                "/data/WEO/.NGDP_RPCH.A"
            ),
            {
                "startPeriod": 2025,
                "endPeriod": 2027,
            },
        )
    ]

    assert len(rows) == 6
    assert {
        row["country_iso3"]
        for row in rows
    } == {"KEN", "NGA"}
    assert all(
        row["country_iso3"] != "G001"
        for row in rows
    )

    assert rows[0] == {
        "country_iso3": "KEN",
        "country_name": "Kenya",
        "indicator_code": "NGDP_RPCH",
        "indicator_name": "Real GDP growth",
        "year": 2025,
        "value": 5.1,
        "unit": "%",
        "frequency": "A",
        "is_forecast": False,
        "source": "imf",
    }


def test_forecast_boundary_and_null_value():
    rows = list(
        parse_sdmx_json(
            _fixture(),
            expected_indicator="NGDP_RPCH",
            start_year=2025,
            end_year=2027,
            vintage_year=2026,
        )
    )
    kenya = {
        row["year"]: row
        for row in rows
        if row["country_iso3"] == "KEN"
    }

    assert kenya[2025]["is_forecast"] is False
    assert kenya[2026]["is_forecast"] is True
    assert kenya[2027]["is_forecast"] is True
    assert kenya[2027]["value"] is None


def test_parser_applies_requested_year_window():
    rows = list(
        parse_sdmx_json(
            _fixture(),
            expected_indicator="NGDP_RPCH",
            start_year=2026,
            end_year=2026,
            vintage_year=2026,
        )
    )

    assert len(rows) == 2
    assert {row["year"] for row in rows} == {2026}


def test_parser_rejects_missing_dimensions():
    payload = _fixture()
    payload["structure"]["dimensions"]["series"] = []

    with pytest.raises(
        IMFWEOResponseError,
        match="Missing COUNTRY dimension",
    ):
        list(
            parse_sdmx_json(
                payload,
                expected_indicator="NGDP_RPCH",
                start_year=2025,
                end_year=2027,
                vintage_year=2026,
            )
        )


def test_parser_rejects_unexpected_indicator():
    payload = _fixture()
    payload["structure"]["dimensions"]["series"][1][
        "values"
    ][0]["id"] = "NGDPD"

    with pytest.raises(
        IMFWEOResponseError,
        match="unexpected indicator",
    ):
        list(
            parse_sdmx_json(
                payload,
                expected_indicator="NGDP_RPCH",
                start_year=2025,
                end_year=2027,
                vintage_year=2026,
            )
        )


def test_resolve_indicator_codes():
    assert resolve_indicator_codes(
        ["ngdp_rpch", "NGDPD", "NGDP_RPCH"]
    ) == ("NGDP_RPCH", "NGDPD")

    with pytest.raises(
        ValueError,
        match="NOT_A_WEO_CODE",
    ):
        resolve_indicator_codes(["NOT_A_WEO_CODE"])
