"""Country Intelligence computations for the /v1 API.

Scores are continental percentiles of latest indicator values. They are
explicitly coverage-aware: each score reports how many of its components are
observed (not imputed), so a score built mostly on imputed values is never
presented as fully reliable.

The pure scoring formulas live in :mod:`analytics.scores`; this module only
loads warehouse rows and attaches standard metadata.
"""

from __future__ import annotations

from typing import Any

import duckdb

from analytics.metadata import build_metadata
from analytics.scores import (
    COMPONENT_LABELS,
    HEADLINE_INDICATORS,
    SCORE_DEFINITIONS,
    LatestValue,
    build_scores,
    make_rank,
    percentile_rank,
)

__all__ = [
    "COMPONENT_LABELS",
    "HEADLINE_INDICATORS",
    "SCORE_DEFINITIONS",
    "LatestValue",
    "build_scores",
    "compute_country_intelligence",
    "load_latest_values",
    "load_reliable_projections",
    "percentile_rank",
]


def load_latest_values(
    conn: duckdb.DuckDBPyConnection,
) -> tuple[dict[str, dict[str, LatestValue]], dict[str, dict[str, str]]]:
    """Return latest non-null value per country/indicator plus country metadata."""
    rows = conn.execute(
        """
        WITH latest AS (
            SELECT
                dc.iso3_code,
                dc.country_name,
                dc.region,
                di.short_name,
                di.unit,
                f.value,
                COALESCE(f.is_imputed, FALSE) AS is_imputed,
                dd.year,
                ROW_NUMBER() OVER (
                    PARTITION BY dc.iso3_code, di.short_name
                    ORDER BY dd.year DESC
                ) AS rn
            FROM fact_indicators f
            JOIN dim_country dc ON f.country_key = dc.country_key
            JOIN dim_indicator di ON f.indicator_key = di.indicator_key
            JOIN dim_date dd ON f.date_key = dd.date_key
            WHERE f.value IS NOT NULL
        )
        SELECT iso3_code, country_name, region, short_name, unit,
               value, is_imputed, year
        FROM latest
        WHERE rn = 1
        """
    ).fetchall()

    values: dict[str, dict[str, LatestValue]] = {}
    countries: dict[str, dict[str, str]] = {}
    for iso3, name, region, short, unit, value, is_imputed, year in rows:
        values.setdefault(iso3, {})[short] = LatestValue(
            value=float(value),
            year=int(year),
            is_imputed=bool(is_imputed),
            unit=unit,
        )
        countries[iso3] = {"name": name, "region": region}
    return values, countries


def _make_rank(
    iso3: str,
    short: str,
    values: dict[str, dict[str, LatestValue]],
    countries: dict[str, dict[str, str]],
) -> dict[str, Any] | None:
    return make_rank(iso3, short, values, countries)


def load_reliable_projections(
    conn: duckdb.DuckDBPyConnection,
    iso3: str,
) -> list[dict[str, Any]]:
    """Return the latest reliable projection per headline indicator."""
    rows = conn.execute(
        """
        SELECT
            di.short_name,
            p.year,
            p.projected_value,
            p.method,
            p.mase,
            p.lower_80,
            p.upper_80
        FROM projections p
        JOIN dim_indicator di ON p.indicator_key = di.indicator_key
        JOIN dim_country dc ON p.country_key = dc.country_key
        WHERE dc.iso3_code = ?
          AND p.is_reliable = TRUE
        ORDER BY di.short_name, p.year
        """,
        [iso3.upper()],
    ).fetchall()

    latest: dict[str, dict[str, Any]] = {}
    for short, year, value, method, mase, lower_80, upper_80 in rows:
        latest[short] = {
            "indicator": short,
            "year": int(year),
            "value": round(float(value), 4),
            "method": method,
            "mase": round(float(mase), 4) if mase is not None else None,
            "lower_80": round(float(lower_80), 4) if lower_80 is not None else None,
            "upper_80": round(float(upper_80), 4) if upper_80 is not None else None,
        }
    return list(latest.values())


def compute_country_intelligence(
    conn: duckdb.DuckDBPyConnection,
    iso3: str,
) -> dict[str, Any] | None:
    """Build the /v1 country intelligence payload, or None if unknown."""
    country = conn.execute(
        """
        SELECT iso3_code, iso2_code, country_name, region, income_level,
               capital_city, latitude, longitude
        FROM dim_country
        WHERE iso3_code = ?
        """,
        [iso3.upper()],
    ).fetchone()
    if country is None:
        return None

    iso3 = country[0]
    values, countries = load_latest_values(conn)
    own_values = values.get(iso3, {})

    observed = sum(1 for value in own_values.values() if not value.is_imputed)
    imputed = sum(1 for value in own_values.values() if value.is_imputed)

    headline = {
        short: (
            {
                "value": round(own_values[short].value, 4),
                "unit": own_values[short].unit,
                "year": own_values[short].year,
                "is_imputed": own_values[short].is_imputed,
            }
            if short in own_values
            else None
        )
        for short in HEADLINE_INDICATORS
    }

    ranks = [
        rank
        for short in HEADLINE_INDICATORS
        if (rank := make_rank(iso3, short, values, countries)) is not None
    ]

    metadata = build_metadata(
        unit=None,
        total=len(own_values),
        imputed=imputed,
        warnings=[
            "Profil multi-indicateurs : les unités sont portées par chaque "
            "indicateur, ne pas additionner des unités différentes."
        ],
    )

    return {
        "iso3": iso3,
        "iso2": country[1],
        "name": country[2],
        "region": country[3],
        "income_level": country[4],
        "capital_city": country[5],
        "latitude": country[6],
        "longitude": country[7],
        "scores": build_scores(iso3, values),
        "coverage": {
            "indicators": len(own_values),
            "observed": observed,
            "imputed": imputed,
            "observed_pct": round(100.0 * observed / len(own_values), 1)
            if own_values
            else 0.0,
        },
        "headline": headline,
        "ranks": ranks,
        "projections": load_reliable_projections(conn, iso3),
        "metadata": metadata,
    }
