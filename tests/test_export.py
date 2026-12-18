"""Tests for static dashboard JSON exports."""

import json

import duckdb
import pytest

import pipeline.export as export_module
from pipeline.config import INDICATORS
from pipeline.load import create_schema


GDP_CODE = "NY.GDP.MKTP.CD"
GDP_SHORT = INDICATORS[GDP_CODE]["short"]


def test_export_guard_refuses_missing_expected_indicators(export_conn, monkeypatch):
    """A partial warehouse must never be exported over the live dataset."""
    monkeypatch.setattr(
        export_module,
        "expected_published_short_names",
        lambda: {GDP_SHORT, "gdp_growth", "who_whosis_000001"},
    )
    with pytest.raises(RuntimeError, match="gdp_growth.*who_whosis_000001"):
        export_module._ensure_catalog_complete(export_conn)

    monkeypatch.setattr(
        export_module,
        "expected_published_short_names",
        lambda: {GDP_SHORT},
    )
    export_module._ensure_catalog_complete(export_conn)


def test_export_guard_ignores_null_only_indicators(export_conn, monkeypatch):
    """An indicator with only NULL facts does not count as published."""
    export_conn.execute("""
        INSERT INTO dim_indicator
            (indicator_key, indicator_code, indicator_name, category, unit, short_name)
        VALUES (3, 'EMPTY', 'Empty indicator', 'Health', '%', 'empty_indicator')
    """)
    export_conn.execute(
        "INSERT INTO fact_indicators (country_key, indicator_key, date_key, value) "
        "VALUES (1, 3, 2024, NULL)"
    )
    monkeypatch.setattr(
        export_module,
        "expected_published_short_names",
        lambda: {GDP_SHORT, "empty_indicator"},
    )
    with pytest.raises(RuntimeError, match="empty_indicator"):
        export_module._ensure_catalog_complete(export_conn)


def test_indicator_catalog_includes_secondary_source_with_data(export_conn, tmp_path, monkeypatch):
    monkeypatch.setattr(export_module, "DASHBOARD_DATA_DIR", tmp_path)
    export_conn.execute("""
        INSERT INTO dim_indicator
            (indicator_key, indicator_code, indicator_name, category, unit, short_name)
        VALUES (2, 'WHO_TEST', 'WHO test indicator', 'Health', '%', 'who_test')
    """)
    export_conn.execute("""
        INSERT INTO fact_indicators (country_key, indicator_key, date_key, value)
        VALUES (1, 2, 2024, 0)
    """)

    export_module._export_indicators_meta(export_conn)

    catalog = json.loads((tmp_path / "indicators.json").read_text())
    assert catalog["Health"] == [{
        "code": "WHO_TEST",
        "short_name": "who_test",
        "name": "WHO test indicator",
        "unit": "%",
        "source": "who",
    }]
    assert catalog["Economy"][0]["source"] == "worldbank"


@pytest.fixture
def export_conn(tmp_path):
    """Create a warehouse containing observed and imputed zeroes."""
    db_path = str(tmp_path / "export_test.duckdb")
    conn = duckdb.connect(db_path)
    create_schema(conn)

    countries = [
        (1, "KEN", "KE", "Kenya", "East Africa"),
        (2, "NGA", "NG", "Nigeria", "West Africa"),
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
    conn.execute(
        """
        INSERT INTO dim_date (
            date_key,
            year,
            decade,
            is_recent
        )
        VALUES (2024, 2024, '2020s', TRUE)
        """
    )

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
        VALUES (1, 1, 2024, 0.0, FALSE, NULL)
        """
    )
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
        VALUES (2, 1, 2024, 0.0, TRUE, 'knn')
        """
    )

    try:
        yield conn
    finally:
        conn.close()


@pytest.fixture
def exported_data(export_conn, tmp_path, monkeypatch):
    """Run the relevant exporters into an isolated directory."""
    monkeypatch.setattr(
        export_module,
        "DASHBOARD_DATA_DIR",
        tmp_path,
    )

    export_module._export_country_profiles(export_conn)
    export_module._export_rankings(export_conn)
    export_module._export_summary_stats(export_conn)

    return {
        "profiles": json.loads(
            (tmp_path / "country_profiles.json").read_text()
        ),
        "rankings": json.loads(
            (tmp_path / "rankings.json").read_text()
        ),
        "summary": json.loads(
            (tmp_path / "summary_stats.json").read_text()
        ),
    }


def test_zero_values_are_not_exported_as_null(exported_data):
    """Legitimate zeroes must survive profiles and aggregates."""
    profiles = exported_data["profiles"]
    summary = exported_data["summary"][GDP_SHORT]

    assert profiles["KEN"]["trends"][GDP_SHORT][0]["value"] == 0.0
    assert profiles["NGA"]["trends"][GDP_SHORT][0]["value"] == 0.0
    assert profiles["KEN"]["latest"][GDP_SHORT] == 0.0
    assert profiles["NGA"]["latest"][GDP_SHORT] == 0.0

    assert summary["avg"] == 0.0
    assert summary["min"] == 0.0
    assert summary["max"] == 0.0
    assert summary["median"] == 0.0


def test_rankings_export_point_provenance(exported_data):
    """Every ranking row must expose its selected point's provenance."""
    rows = {
        row["iso3"]: row
        for row in exported_data["rankings"][GDP_SHORT]
    }

    assert rows["KEN"]["is_imputed"] is False
    assert rows["KEN"]["imputation_method"] is None
    assert rows["NGA"]["is_imputed"] is True
    assert rows["NGA"]["imputation_method"] == "knn"

    assert rows["KEN"]["year"] == 2024
    assert "latest_year" not in rows["KEN"]
    assert "latest_year" not in rows["NGA"]


def test_summary_export_reports_latest_cross_section_provenance(
    exported_data,
):
    """Latest-point percentages must use the aggregate cross-section."""
    summary = exported_data["summary"][GDP_SHORT]

    assert summary["countries"] == 2
    assert summary["observed_count"] == 1
    assert summary["imputed_count"] == 1
    assert summary["observed_pct_latest"] == 50.0
    assert summary["imputed_pct_latest"] == 50.0
    assert (
        summary["observed_pct_latest"]
        + summary["imputed_pct_latest"]
        == 100.0
    )

    assert "observed_pct" not in summary
    assert "imputed_pct" not in summary


def test_projection_export_is_compact_and_auditable(
    export_conn,
    tmp_path,
    monkeypatch,
):
    monkeypatch.setattr(
        export_module,
        "DASHBOARD_DATA_DIR",
        tmp_path,
    )
    export_conn.executemany(
        """
        INSERT INTO projections (
            country_key,
            indicator_key,
            year,
            projected_value,
            method,
            confidence,
            lower_80,
            upper_80,
            lower_95,
            upper_95,
            mase,
            n_backtest,
            is_reliable,
            is_plausible,
            was_clipped,
            base_year
        )
        VALUES (
            ?, 1, 2025, ?, ?, NULL,
            ?, ?, ?, ?, ?, 3, ?, ?, FALSE, 2024
        )
        """,
        [
            [
                1, 10.0, "linear",
                9.0, 11.0, 8.0, 12.0,
                0.123456, True, True,
            ],
            [
                2, 20.0, "naive",
                18.0, 22.0, 17.0, 23.0,
                1.0, False, False,
            ],
        ],
    )

    export_module._export_projections(export_conn)
    payload = json.loads(
        (tmp_path / "projections.json").read_text()
    )

    reliable = payload["KEN"][GDP_SHORT][0]
    unreliable = payload["NGA"][GDP_SHORT][0]

    assert reliable["mase"] == 0.1235
    assert reliable["is_reliable"] is True
    assert reliable["is_plausible"] is True
    assert unreliable["is_reliable"] is False
    assert unreliable["is_plausible"] is False
    assert "lower_80" not in reliable
    assert "upper_95" not in reliable
