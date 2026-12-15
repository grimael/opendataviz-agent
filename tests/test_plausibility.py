"""Hermetic tests for the CS-01c plausibility guard."""

import duckdb
import numpy as np
import pytest

from pipeline.config import INDICATORS
from pipeline.load import create_schema
from pipeline.projection import (
    MAX_PLAUSIBLE_RATIO,
    MIN_PLAUSIBLE_RATIO,
    Projector,
)

INFLATION_CODE = "FP.CPI.TOTL.ZG"


def _seed_series(
    db_path: str,
    indicator_code: str,
    values: list[float],
    *,
    start_year: int = 2000,
    additional_series: dict[str, list[float]] | None = None,
) -> None:
    """Local copy of the projection-test seeder (keeps this file standalone)."""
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
            [country_key, iso3, iso3[:2], f"Country {iso3}"],
        )

    meta = INDICATORS[indicator_code]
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
    for year in range(start_year, latest_series_year + 1):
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
            [year, year, f"{(year // 10) * 10}s", year >= 2020],
        )

    for country_key, series_values in enumerate(
        all_series.values(),
        start=1,
    ):
        for offset, value in enumerate(series_values):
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
                [country_key, start_year + offset, value],
            )

    conn.close()


def test_plausibility_accepts_a_normal_linear_series():
    observed = np.asarray([100.0 + 10.0 * i for i in range(12)])
    predicted = np.asarray([230.0, 240.0, 250.0, 260.0, 270.0])

    assert Projector._is_series_plausible(
        observed,
        predicted,
    )


def test_plausibility_rejects_an_explosive_series():
    observed = np.asarray([10.0] * 12)
    predicted = np.asarray([100.0, 200.0, 300.0, 400.0, 500.0])

    assert not Projector._is_series_plausible(
        observed,
        predicted,
    )


def test_plausibility_checks_every_horizon_point():
    observed = np.asarray([10.0] * 12)

    # First point out of bounds, last point back inside.
    assert not Projector._is_series_plausible(
        observed,
        np.asarray([100.0, 10.0, 10.0, 10.0, 10.0]),
    )

    # Middle point out of bounds, both endpoints inside.
    assert not Projector._is_series_plausible(
        observed,
        np.asarray([10.0, 10.0, 100.0, 10.0, 10.0]),
    )

    # First point inside, last point out of bounds.
    assert not Projector._is_series_plausible(
        observed,
        np.asarray([10.0, 10.0, 10.0, 10.0, 100.0]),
    )


@pytest.mark.parametrize(
    ("last_observed", "predicted", "expected"),
    [
        (9.0, [3.0, 3.0], True),
        (9.0, [2.99, 2.99], False),
        (10.0, [30.0, 30.0], True),
        (10.0, [30.01, 30.01], False),
        (-10.0, [-30.0, -30.0], True),
        (-10.0, [-3.34, -3.34], True),
        (-10.0, [1.0, 1.0], False),
        (-2.0, [1.0, 1.0], False),
        (-2.0, [-1.0, -1.0], True),
    ],
)
def test_plausibility_ratio_boundaries_and_sign(
    last_observed,
    predicted,
    expected,
):
    observed = np.asarray([last_observed] * 12)
    predicted = np.asarray(predicted, dtype=float)

    assert (
        Projector._is_series_plausible(observed, predicted)
        is expected
    )


def test_plausibility_zero_base_uses_observed_amplitude():
    observed = np.asarray([1.0, 0.0, 0.0])

    # 3 * max|observed| == 3
    assert Projector._is_series_plausible(
        observed,
        np.asarray([0.0, 3.0]),
    )
    assert not Projector._is_series_plausible(
        observed,
        np.asarray([0.0, 3.01]),
    )


def test_plausibility_zero_base_all_zero_is_fine():
    observed = np.asarray([0.0] * 12)

    assert Projector._is_series_plausible(
        observed,
        np.asarray([0.0] * 5),
    )
    assert not Projector._is_series_plausible(
        observed,
        np.asarray([0.0, 1e-9, 0.0, 0.0, 0.0]),
    )


def test_constants_are_consistent():
    assert MAX_PLAUSIBLE_RATIO == 3.0
    assert MIN_PLAUSIBLE_RATIO == pytest.approx(1.0 / 3.0)


def test_explosive_series_is_flagged_end_to_end(tmp_path):
    """A series reliable by backtest but exploding at the horizon is hidden."""
    db_path = str(tmp_path / "explosive.duckdb")
    values = [
        -1000.0 + (1010.0 / 11.0) * index
        for index in range(12)
    ]
    _seed_series(db_path, INFLATION_CODE, values)

    result = Projector(
        db_path=db_path,
    ).project_indicator(INFLATION_CODE)

    assert result.countries_projected == 1
    assert result.countries_skipped == 0
    assert result.countries_implausible == 1
    assert result.countries_unreliable == 1

    conn = duckdb.connect(db_path, read_only=True)
    rows = conn.execute(
        """
        SELECT
            projected_value,
            is_reliable,
            is_plausible,
            was_clipped
        FROM projections
        ORDER BY year
        """
    ).fetchall()
    conn.close()

    assert len(rows) == 5
    assert all(row[1] is False for row in rows)
    assert all(row[2] is False for row in rows)
    assert all(row[3] is False for row in rows)


def test_normal_series_is_plausible_and_reliable(tmp_path):
    db_path = str(tmp_path / "normal.duckdb")
    values = [
        1_000_000_000.0 + 50_000_000.0 * index
        for index in range(12)
    ]
    _seed_series(db_path, "NY.GDP.MKTP.CD", values)

    result = Projector(
        db_path=db_path,
    ).project_indicator("NY.GDP.MKTP.CD")

    assert result.countries_implausible == 0

    conn = duckdb.connect(db_path, read_only=True)
    rows = conn.execute(
        """
        SELECT is_reliable, is_plausible
        FROM projections
        """
    ).fetchall()
    conn.close()

    assert rows
    assert all(row[0] is True for row in rows)
    assert all(row[1] is True for row in rows)


def test_plausibility_is_isolated_per_country(tmp_path):
    db_path = str(tmp_path / "mixed.duckdb")
    normal = [100.0 + 10.0 * index for index in range(12)]
    explosive = [
        -1000.0 + (1010.0 / 11.0) * index
        for index in range(12)
    ]
    _seed_series(
        db_path,
        INFLATION_CODE,
        normal,
        additional_series={"ZZZ": explosive},
    )

    result = Projector(
        db_path=db_path,
    ).project_indicator(INFLATION_CODE)

    assert result.countries_projected == 2
    assert result.countries_implausible == 1

    conn = duckdb.connect(db_path, read_only=True)
    rows = conn.execute(
        """
        SELECT dc.iso3_code, p.is_plausible
        FROM projections p
        JOIN dim_country dc
            ON p.country_key = dc.country_key
        ORDER BY dc.iso3_code, p.year
        """
    ).fetchall()
    conn.close()

    assert all(
        plausible is True
        for iso3, plausible in rows
        if iso3 == "TST"
    )
    assert all(
        plausible is False
        for iso3, plausible in rows
        if iso3 == "ZZZ"
    )


def test_database_reliability_implies_plausibility(
    tmp_path,
):
    """Reliable database rows are always marked plausible."""
    db_path = str(tmp_path / "mixed_invariant.duckdb")
    normal = [100.0 + 10.0 * index for index in range(12)]
    explosive = [
        -1000.0 + (1010.0 / 11.0) * index
        for index in range(12)
    ]
    _seed_series(
        db_path,
        INFLATION_CODE,
        normal,
        additional_series={"ZZZ": explosive},
    )

    Projector(
        db_path=db_path,
    ).project_indicator(INFLATION_CODE)

    conn = duckdb.connect(db_path, read_only=True)
    rows = conn.execute(
        """
        SELECT is_reliable, is_plausible
        FROM projections
        ORDER BY country_key, year
        """
    ).fetchall()
    conn.close()

    assert rows
    assert any(
        reliable is True
        for reliable, _ in rows
    )
    assert any(
        reliable is False
        for reliable, _ in rows
    )
    assert all(
        reliable is not True or plausible is True
        for reliable, plausible in rows
    )
