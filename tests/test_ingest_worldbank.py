"""Offline tests for the World Bank WDI resource."""

import pytest
from dlt.extract.exceptions import ResourceExtractionError

from ingest.sources.worldbank import (
    resolve_indicator_codes,
    worldbank_resource,
)


POPULATION = "SP.POP.TOTL"


def _record(
    *,
    iso3,
    country,
    year,
    value,
    indicator=POPULATION,
):
    return {
        "countryiso3code": iso3,
        "country": {
            "id": iso3[:2],
            "value": country,
        },
        "indicator": {
            "id": indicator,
            "value": "Population",
        },
        "date": str(year),
        "value": value,
        "unit": "",
        "obs_status": "",
        "decimal": 0,
    }


def test_worldbank_resource_normalises_and_paginates():
    calls = []

    def fake_fetch(url, params):
        calls.append((url, dict(params)))

        if params["page"] == 1:
            return [
                {"page": 1, "pages": 2},
                [
                    _record(
                        iso3="KEN",
                        country="Kenya",
                        year=2021,
                        value=53_005_614,
                    ),
                    _record(
                        iso3="AFE",
                        country="Africa Eastern and Southern",
                        year=2021,
                        value=700_000_000,
                    ),
                ],
            ]

        return [
            {"page": 2, "pages": 2},
            [
                _record(
                    iso3="NGA",
                    country="Nigeria",
                    year=2021,
                    value=None,
                ),
            ],
        ]

    rows = list(
        worldbank_resource(
            start_year=2021,
            end_year=2021,
            indicator_codes=[POPULATION],
            fetch=fake_fetch,
        )
    )

    assert [call[1]["page"] for call in calls] == [1, 2]
    assert all(
        call[1]["date"] == "2021:2021"
        for call in calls
    )
    assert [row["country_iso3"] for row in rows] == [
        "KEN",
        "NGA",
    ]

    kenya = rows[0]
    assert kenya == {
        "country_iso3": "KEN",
        "country_name": "Kenya",
        "indicator_code": POPULATION,
        "indicator_name": "Population",
        "year": 2021,
        "value": 53_005_614.0,
        "unit": "",
        "obs_status": "",
        "decimal": 0,
    }
    assert rows[1]["value"] is None


def test_worldbank_resource_rejects_malformed_payload():
    def fake_fetch(url, params):
        return {"unexpected": True}

    with pytest.raises(
        ResourceExtractionError,
        match=r"Expected \[metadata, records\]",
    ):
        list(
            worldbank_resource(
                start_year=2020,
                end_year=2020,
                indicator_codes=[POPULATION],
                fetch=fake_fetch,
            )
        )


def test_worldbank_resource_rejects_wrong_indicator():
    def fake_fetch(url, params):
        return [
            {"page": 1, "pages": 1},
            [
                _record(
                    iso3="KEN",
                    country="Kenya",
                    year=2020,
                    value=1,
                    indicator="NY.GDP.MKTP.CD",
                )
            ],
        ]

    with pytest.raises(
        ResourceExtractionError,
        match="unexpected indicator",
    ):
        list(
            worldbank_resource(
                start_year=2020,
                end_year=2020,
                indicator_codes=[POPULATION],
                fetch=fake_fetch,
            )
        )


def test_resolve_indicator_codes_accepts_short_names():
    assert resolve_indicator_codes(
        ["population", "NY.GDP.MKTP.CD", "population"]
    ) == (
        "SP.POP.TOTL",
        "NY.GDP.MKTP.CD",
    )


def test_resolve_indicator_codes_rejects_unknown_name():
    with pytest.raises(
        ValueError,
        match="not-an-indicator",
    ):
        resolve_indicator_codes(["not-an-indicator"])
