"""Tests for data quality metrics and quality report exports."""

import json

import duckdb
import pytest

import pipeline.export as export_module
import pipeline.quality as quality_module
from pipeline.config import INDICATORS
from pipeline.load import create_schema


GDP_CODE = "NY.GDP.MKTP.CD"


def _insert_gdp_indicator(
    conn: duckdb.DuckDBPyConnection,
) -> None:
    """Insert the GDP indicator dimension used by freshness tests."""
    meta = INDICATORS[GDP_CODE]
    conn.execute(
        """
        INSERT INTO dim_indicator (
            indicator_key,
            indicator_code,
            indicator_name,
            category,
            unit,
            short_name
        )
        VALUES (?, ?, ?, ?, ?, ?)
        """,
        [
            1,
            GDP_CODE,
            meta["name"],
            meta["category"],
            meta["unit"],
            meta["short"],
        ],
    )


def _contains_key(value, target: str) -> bool:
    """Return whether a nested JSON-compatible value contains a key."""
    if isinstance(value, dict):
        return (
            target in value
            or any(
                _contains_key(child, target)
                for child in value.values()
            )
        )
    if isinstance(value, list):
        return any(
            _contains_key(child, target)
            for child in value
        )
    return False


@pytest.fixture
def quality_conn(tmp_path):
    """Create a warehouse with different observed and imputed recency."""
    db_path = str(tmp_path / "quality_test.duckdb")
    conn = duckdb.connect(db_path)
    create_schema(conn)

    countries = [
        (1, "KEN", "KE", "Kenya", "East Africa"),
        (2, "NGA", "NG", "Nigeria", "West Africa"),
        (3, "GHA", "GH", "Ghana", "West Africa"),
    ]
    for row in countries:
        conn.execute(
            """
            INSERT INTO dim_country (
                country_key,
                iso3_code,
                iso2_code,
                country_name,
                region
            )
            VALUES (?, ?, ?, ?, ?)
            """,
            list(row),
        )

    _insert_gdp_indicator(conn)

    for year in (2021, 2024, 2025):
        conn.execute(
            """
            INSERT INTO dim_date (
                date_key,
                year,
                decade,
                is_recent
            )
            VALUES (?, ?, '2020s', TRUE)
            """,
            [year, year],
        )

    facts = [
        # Kenya: latest real observation is 2024; 2025 is imputed.
        (1, 1, 2024, 100.0, False, None),
        (1, 1, 2025, 110.0, True, "knn"),
        # Nigeria: latest real observation is 2021; 2025 is imputed.
        (2, 1, 2021, 200.0, False, None),
        (2, 1, 2025, 220.0, True, "iterative"),
        # Ghana has no real observation.
        (3, 1, 2025, 300.0, True, "knn"),
    ]
    for row in facts:
        conn.execute(
            """
            INSERT INTO fact_indicators (
                country_key,
                indicator_key,
                date_key,
                value,
                is_imputed,
                imputation_method
            )
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            list(row),
        )

    try:
        yield conn
    finally:
        conn.close()


@pytest.fixture
def empty_quality_conn(tmp_path):
    """Create dimensions but no facts and no date rows."""
    db_path = str(tmp_path / "empty_quality_test.duckdb")
    conn = duckdb.connect(db_path)
    create_schema(conn)

    conn.execute(
        """
        INSERT INTO dim_country (
            country_key,
            iso3_code,
            iso2_code,
            country_name,
            region
        )
        VALUES (1, 'KEN', 'KE', 'Kenya', 'East Africa')
        """
    )
    _insert_gdp_indicator(conn)

    try:
        yield conn
    finally:
        conn.close()


def test_freshness_uses_median_lag_of_observed_countries(
    quality_conn,
):
    """Imputed points and missing countries must not affect the score."""
    report = quality_module._check_freshness(
        quality_conn,
        reference_year=2025,
    )

    assert report["reference_year"] == 2025
    assert report["score"] == 75.0

    detail = report["details"][0]
    assert detail["indicator"] == GDP_CODE

    # Backward-compatible fields still include imputed non-null values.
    assert detail["latest_year"] == 2025
    assert detail["countries_with_data"] == 3

    # Freshness fields use observations only.
    assert detail["latest_observed_year"] == 2024
    assert detail["countries_with_observation"] == 2
    assert detail["countries_without_observation"] == 1
    assert detail["coverage_pct"] == 66.7
    assert detail["median_latest_observed_year"] == 2022.5
    assert detail["median_lag_years"] == 2.5
    assert detail["score"] == 75.0
    assert detail["status"] == "warn"
    assert detail["countries_by_status"] == {
        "pass": 1,
        "warn": 0,
        "fail": 1,
    }

    by_country = {
        country["iso3"]: country
        for country in detail["by_country"]
    }

    assert by_country["KEN"]["latest_year"] == 2025
    assert by_country["KEN"]["latest_observed_year"] == 2024
    assert by_country["KEN"]["score"] == 90
    assert by_country["KEN"]["status"] == "pass"

    assert by_country["NGA"]["latest_year"] == 2025
    assert by_country["NGA"]["latest_observed_year"] == 2021
    assert by_country["NGA"]["score"] == 60
    assert by_country["NGA"]["status"] == "fail"

    assert by_country["GHA"]["latest_year"] == 2025
    assert by_country["GHA"]["latest_observed_year"] is None
    assert by_country["GHA"]["score"] == 0
    assert by_country["GHA"]["status"] == "fail"


def test_freshness_reference_year_defaults_to_previous_calendar_year(
    quality_conn,
    monkeypatch,
):
    """The default reference must move with the calendar year."""

    class FrozenDateTime:
        @classmethod
        def now(cls, tz):
            return type(
                "FrozenNow",
                (),
                {"year": 2030},
            )()

    monkeypatch.setattr(
        quality_module,
        "datetime",
        FrozenDateTime,
    )

    report = quality_module._check_freshness(quality_conn)

    assert report["reference_year"] == 2029


def test_freshness_handles_no_facts_and_no_dates(
    empty_quality_conn,
):
    """An empty fact and date set must return coherent zero metrics."""
    report = quality_module._check_freshness(
        empty_quality_conn,
        reference_year=2025,
    )

    assert report["score"] == 0.0
    assert report["reference_year"] == 2025
    assert len(report["details"]) == 1

    detail = report["details"][0]
    assert detail["indicator"] == GDP_CODE
    assert detail["latest_year"] is None
    assert detail["countries_with_data"] == 0
    assert detail["latest_observed_year"] is None
    assert detail["countries_with_observation"] == 0
    assert detail["countries_without_observation"] == 1
    assert detail["coverage_pct"] == 0.0
    assert detail["median_latest_observed_year"] is None
    assert detail["median_lag_years"] is None
    assert detail["score"] == 0.0
    assert detail["status"] == "fail"
    assert detail["countries_by_status"] == {
        "pass": 0,
        "warn": 0,
        "fail": 0,
    }

    country = detail["by_country"][0]
    assert country["iso3"] == "KEN"
    assert country["latest_year"] is None
    assert country["latest_observed_year"] is None
    assert country["score"] == 0
    assert country["status"] == "fail"


def test_export_quality_report_omits_country_details_and_is_compact(
    quality_conn,
    tmp_path,
    monkeypatch,
):
    """The exported report must omit by_country without mutating memory."""
    freshness = quality_module._check_freshness(
        quality_conn,
        reference_year=2025,
    )
    report = {
        "last_run": "2026-11-28T00:00:00+00:00",
        "overall_score": 75.0,
        "dimensions": {
            "freshness": freshness,
        },
    }

    assert _contains_key(report, "by_country")

    monkeypatch.setattr(
        export_module,
        "DASHBOARD_DATA_DIR",
        tmp_path,
    )
    export_module.export_quality_report(report)

    path = tmp_path / "quality_report.json"
    exported = json.loads(path.read_text())

    assert not _contains_key(exported, "by_country")
    assert _contains_key(report, "by_country")
    assert path.stat().st_size < 100 * 1024
