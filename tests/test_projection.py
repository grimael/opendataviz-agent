"""Hermetic tests for deterministic projections."""

import logging

import duckdb
import numpy as np
import pytest

from pipeline.config import INDICATORS
from pipeline.load import create_schema
from pipeline.projection import (
    MAX_RELIABLE_MASE,
    MIN_HISTORY_YEARS,
    NonFiniteForecastError,
    Projector,
)

GDP_CODE = "NY.GDP.MKTP.CD"
CLIPPED_CODE = "IT.NET.USER.ZS"


def _seed_series(
    db_path: str,
    indicator_code: str,
    values: list[float],
    *,
    start_year: int = 2000,
    warehouse_end_year: int | None = None,
    additional_series: dict[str, list[float]] | None = None,
) -> None:
    conn = duckdb.connect(db_path)
    create_schema(conn)

    all_series = {"TST": values}
    all_series.update(additional_series or {})

    for country_key, iso3 in enumerate(all_series, start=1):
        conn.execute(
            """
            INSERT INTO dim_country (
                country_key,
                iso3_code,
                iso2_code,
                country_name,
                region
            )
            VALUES (?, ?, ?, ?, 'Test')
            """,
            [
                country_key,
                iso3,
                iso3[:2],
                f"Country {iso3}",
            ],
        )

    meta = INDICATORS.get(indicator_code) or {
        "name": indicator_code,
        "category": "Economy",
        "unit": "unit",
        "short": indicator_code.lower(),
    }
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
        VALUES (1, ?, ?, ?, ?, ?)
        """,
        [
            indicator_code,
            meta["name"],
            meta["category"],
            meta["unit"],
            meta["short"],
        ],
    )

    latest_series_year = max(
        start_year + len(series_values) - 1
        for series_values in all_series.values()
    )
    dimension_end = (
        warehouse_end_year
        if warehouse_end_year is not None
        else latest_series_year
    )

    for year in range(start_year, dimension_end + 1):
        conn.execute(
            """
            INSERT INTO dim_date (
                date_key,
                year,
                decade,
                is_recent
            )
            VALUES (?, ?, ?, ?)
            """,
            [
                year,
                year,
                f"{(year // 10) * 10}s",
                year >= 2020,
            ],
        )

    for country_key, series_values in enumerate(
        all_series.values(),
        start=1,
    ):
        for offset, value in enumerate(series_values):
            year = start_year + offset
            conn.execute(
                """
                INSERT INTO fact_indicators (
                    country_key,
                    indicator_key,
                    date_key,
                    value,
                    is_imputed
                )
                VALUES (?, 1, ?, ?, FALSE)
                """,
                [country_key, year, value],
            )

    conn.close()


@pytest.fixture
def linear_db(tmp_path):
    db_path = str(tmp_path / "linear.duckdb")
    values = [
        1_000_000_000.0 + 50_000_000.0 * index
        for index in range(12)
    ]
    _seed_series(db_path, GDP_CODE, values)
    return db_path


def test_linear_series_selects_linear_and_is_reliable(
    linear_db,
):
    result = Projector(
        db_path=linear_db,
        horizon=5,
    ).project_indicator(GDP_CODE)

    assert result.countries_projected == 1
    assert result.countries_skipped == 0
    assert result.countries_unreliable == 0
    assert result.countries_implausible == 0

    conn = duckdb.connect(linear_db, read_only=True)
    rows = conn.execute(
        """
        SELECT
            year,
            method,
            mase,
            n_backtest,
            is_reliable,
            is_plausible,
            was_clipped,
            base_year,
            confidence
        FROM projections
        ORDER BY year
        """
    ).fetchall()
    conn.close()

    assert len(rows) == 5
    assert {row[0] for row in rows} == set(
        range(2012, 2017)
    )
    assert all(row[1] == "linear" for row in rows)
    assert all(
        row[2] is not None
        and row[2] <= MAX_RELIABLE_MASE
        for row in rows
    )
    assert all(row[3] == 3 for row in rows)
    assert all(row[4] is True for row in rows)
    assert all(row[5] is True for row in rows)
    assert all(row[6] is False for row in rows)
    assert all(row[7] == 2011 for row in rows)
    assert all(row[8] is None for row in rows)


def test_flat_series_is_perfectly_reliable(tmp_path):
    db_path = str(tmp_path / "flat.duckdb")
    _seed_series(
        db_path,
        GDP_CODE,
        [1_000_000_000.0] * 12,
    )

    result = Projector(
        db_path=db_path,
    ).project_indicator(GDP_CODE)

    conn = duckdb.connect(db_path, read_only=True)
    rows = conn.execute(
        """
        SELECT method, mase, is_reliable
        FROM projections
        ORDER BY year
        """
    ).fetchall()
    conn.close()

    assert rows
    assert result.countries_unreliable == 0
    assert all(row[0] == "naive" for row in rows)
    assert all(row[1] == 0.0 for row in rows)
    assert all(row[2] is True for row in rows)


def test_non_flat_naive_projection_is_unreliable(
    tmp_path,
):
    db_path = str(tmp_path / "naive.duckdb")
    _seed_series(
        db_path,
        GDP_CODE,
        [
            1_000_000_000.0
            + (index % 2) * 10_000_000.0
            for index in range(12)
        ],
    )

    result = Projector(
        db_path=db_path,
    ).project_indicator(
        GDP_CODE,
        method="naive",
    )

    conn = duckdb.connect(db_path, read_only=True)
    rows = conn.execute(
        """
        SELECT method, mase, is_reliable
        FROM projections
        """
    ).fetchall()
    conn.close()

    assert rows
    assert result.countries_unreliable == 1
    assert all(row[0] == "naive" for row in rows)
    assert all(row[1] == pytest.approx(1.0) for row in rows)
    assert all(row[2] is False for row in rows)


def test_predict_model_rejects_non_finite_forecast():
    years = np.asarray([2000.0, 2001.0])
    values = np.asarray([-1e308, 1e308])
    target_years = np.asarray([2002.0])

    with pytest.raises(
        NonFiniteForecastError,
        match="2002",
    ):
        Projector._predict_model(
            "drift",
            years,
            values,
            target_years,
        )


def test_non_finite_series_is_skipped_and_next_country_continues(
    tmp_path,
    caplog,
):
    db_path = str(tmp_path / "non_finite.duckdb")
    valid = [
        1_000_000_000.0 + 10_000_000.0 * index
        for index in range(12)
    ]
    pathological = [
        -1e308 if index % 2 == 0 else 1e308
        for index in range(12)
    ]
    _seed_series(
        db_path,
        GDP_CODE,
        valid,
        additional_series={"ZZZ": pathological},
    )

    with caplog.at_level(logging.WARNING):
        result = Projector(
            db_path=db_path,
        ).project_indicator(GDP_CODE)

    conn = duckdb.connect(db_path, read_only=True)
    countries = conn.execute(
        """
        SELECT DISTINCT dc.iso3_code
        FROM projections p
        JOIN dim_country dc
            ON p.country_key = dc.country_key
        ORDER BY dc.iso3_code
        """
    ).fetchall()
    conn.close()

    assert result.countries_projected == 1
    assert result.countries_skipped == 1
    assert countries == [("TST",)]
    assert "indicator=NY.GDP.MKTP.CD" in caplog.text
    assert "country=ZZZ" in caplog.text
    assert "year=" in caplog.text
    error_records = [
        record
        for record in caplog.records
        if (
            record.levelno == logging.ERROR
            and "Skipping projection series"
            in record.getMessage()
        )
    ]
    assert error_records
    assert all(
        record.exc_info is not None
        for record in error_records
    )


def test_horizon_is_anchored_on_series_base_year(tmp_path):
    """A series ending before the warehouse max year projects from its own end.

    The IMF WEO connector loads forecast rows up to 2026, so dim_date can end a
    year or two after the last real observation. The horizon must start at
    base_year + 1, never at warehouse_max + 1 (which left a hole in charts).
    """
    db_path = str(tmp_path / "anchored.duckdb")
    _seed_series(
        db_path,
        GDP_CODE,
        [1_000_000_000.0 + 50_000_000.0 * index for index in range(11)],  # 2014-2024
        start_year=2014,
        warehouse_end_year=2026,
    )

    Projector(db_path=db_path, horizon=5).project_indicator(GDP_CODE)

    conn = duckdb.connect(db_path, read_only=True)
    rows = conn.execute("SELECT year, base_year, is_reliable FROM projections ORDER BY year").fetchall()
    conn.close()

    assert [row[0] for row in rows] == [2025, 2026, 2027, 2028, 2029]
    assert all(row[1] == 2024 for row in rows)
    assert all(row[2] is True for row in rows)


def test_run_all_covers_secondary_source_indicators(tmp_path):
    """Non-World-Bank indicators (IMF, ILOSTAT, ...) are projected too."""
    db_path = str(tmp_path / "secondary.duckdb")
    _seed_series(
        db_path,
        "IMF_NGDPD",
        [1_000_000_000.0 + 50_000_000.0 * index for index in range(12)],
    )

    results = Projector(db_path=db_path, horizon=5).run_all()

    assert [r.indicator_code for r in results] == ["IMF_NGDPD"]
    conn = duckdb.connect(db_path, read_only=True)
    years = [row[0] for row in conn.execute("SELECT year FROM projections ORDER BY year").fetchall()]
    conn.close()
    assert years == [2012, 2013, 2014, 2015, 2016]


def test_short_series_produces_no_rows(tmp_path):
    db_path = str(tmp_path / "short.duckdb")
    _seed_series(
        db_path,
        GDP_CODE,
        [1_000_000_000.0] * (
            MIN_HISTORY_YEARS - 1
        ),
    )

    result = Projector(
        db_path=db_path,
    ).project_indicator(GDP_CODE)

    conn = duckdb.connect(db_path, read_only=True)
    count = conn.execute(
        "SELECT COUNT(*) FROM projections"
    ).fetchone()[0]
    conn.close()

    assert result.countries_projected == 0
    assert result.countries_skipped == 1
    assert count == 0


def test_obsolete_series_removes_old_projections(
    tmp_path,
):
    db_path = str(tmp_path / "obsolete.duckdb")
    _seed_series(
        db_path,
        GDP_CODE,
        [
            1_000_000_000.0 + index * 10_000_000.0
            for index in range(12)
        ],
        warehouse_end_year=2020,
    )

    conn = duckdb.connect(db_path)
    conn.execute(
        """
        INSERT INTO projections (
            country_key,
            indicator_key,
            year,
            projected_value,
            method,
            confidence
        )
        VALUES (1, 1, 2021, 123.0, 'legacy', 0.9)
        """
    )
    conn.close()

    result = Projector(
        db_path=db_path,
    ).project_indicator(GDP_CODE)

    conn = duckdb.connect(db_path, read_only=True)
    count = conn.execute(
        "SELECT COUNT(*) FROM projections"
    ).fetchone()[0]
    conn.close()

    assert result.countries_projected == 0
    assert result.countries_skipped == 1
    assert count == 0


def test_intervals_are_nested_and_contain_point(
    linear_db,
):
    Projector(
        db_path=linear_db,
    ).project_indicator(GDP_CODE)

    conn = duckdb.connect(linear_db, read_only=True)
    rows = conn.execute(
        """
        SELECT
            projected_value,
            lower_80,
            upper_80,
            lower_95,
            upper_95
        FROM projections
        ORDER BY year
        """
    ).fetchall()
    conn.close()

    for point, low80, high80, low95, high95 in rows:
        assert low95 <= low80 <= point
        assert point <= high80 <= high95


def test_out_of_bounds_forecast_is_clipped_and_unreliable(
    tmp_path,
):
    db_path = str(tmp_path / "clipped.duckdb")
    _seed_series(
        db_path,
        CLIPPED_CODE,
        [10.0 + 8.0 * index for index in range(12)],
        start_year=2010,
    )

    result = Projector(
        db_path=db_path,
    ).project_indicator(CLIPPED_CODE)

    conn = duckdb.connect(db_path, read_only=True)
    rows = conn.execute(
        """
        SELECT
            projected_value,
            was_clipped,
            is_reliable
        FROM projections
        ORDER BY year
        """
    ).fetchall()
    conn.close()

    assert rows
    assert result.countries_unreliable == 1
    assert all(row[0] == 100.0 for row in rows)
    assert all(row[1] is True for row in rows)
    assert all(row[2] is False for row in rows)


def test_projection_rerun_is_idempotent(linear_db):
    projector = Projector(
        db_path=linear_db,
        horizon=5,
    )

    projector.project_indicator(GDP_CODE)
    first = duckdb.connect(linear_db, read_only=True)
    first_rows = first.execute(
        """
        SELECT * EXCLUDE (generated_at)
        FROM projections
        ORDER BY country_key, indicator_key, year
        """
    ).fetchall()
    first.close()

    projector.project_indicator(GDP_CODE)
    second = duckdb.connect(linear_db, read_only=True)
    second_rows = second.execute(
        """
        SELECT * EXCLUDE (generated_at)
        FROM projections
        ORDER BY country_key, indicator_key, year
        """
    ).fetchall()
    second.close()

    assert second_rows == first_rows
    assert len(second_rows) == 5


def test_projection_schema_migration_is_additive_and_idempotent(
    tmp_path,
):
    db_path = str(tmp_path / "legacy.duckdb")
    conn = duckdb.connect(db_path)
    conn.execute(
        """
        CREATE TABLE projections (
            country_key INTEGER,
            indicator_key INTEGER,
            year INTEGER,
            projected_value DOUBLE,
            method VARCHAR,
            confidence DOUBLE,
            generated_at TIMESTAMP DEFAULT current_timestamp,
            PRIMARY KEY (
                country_key,
                indicator_key,
                year
            )
        )
        """
    )
    conn.execute(
        """
        INSERT INTO projections (
            country_key,
            indicator_key,
            year,
            projected_value,
            method,
            confidence
        )
        VALUES (1, 1, 2025, 42.0, 'legacy', 0.8)
        """
    )

    create_schema(conn)
    create_schema(conn)

    columns = {
        row[1]
        for row in conn.execute(
            "PRAGMA table_info('projections')"
        ).fetchall()
    }
    old_row = conn.execute(
        """
        SELECT
            projected_value,
            method,
            confidence,
            is_reliable,
            is_plausible,
            was_clipped
        FROM projections
        """
    ).fetchone()
    conn.close()

    assert {
        "lower_80",
        "upper_80",
        "lower_95",
        "upper_95",
        "mase",
        "n_backtest",
        "is_reliable",
        "is_plausible",
        "was_clipped",
        "base_year",
    }.issubset(columns)
    assert old_row == (
        42.0,
        "legacy",
        0.8,
        False,
        True,
        False,
    )
