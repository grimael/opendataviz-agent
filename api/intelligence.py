"""Country Intelligence computations for the /v1 API.

Scores are continental percentiles of latest indicator values. They are
explicitly coverage-aware: each score reports how many of its components are
observed (not imputed), so a score built mostly on imputed values is never
presented as fully reliable.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import duckdb

HEADLINE_INDICATORS = [
    "gdp",
    "gdp_growth",
    "life_expectancy",
    "literacy_rate",
    "internet_users",
    "government_debt",
]

SCORE_DEFINITIONS: list[dict[str, Any]] = [
    {
        "key": "economic",
        "label": "Économie",
        "components": [
            ("gdp_per_capita_ppp", 1),
            ("gdp_growth", 1),
            ("inflation", -1),
            ("unemployment", -1),
            ("government_debt", -1),
            ("fdi_inflows", 1),
        ],
    },
    {
        "key": "social",
        "label": "Santé & social",
        "components": [
            ("life_expectancy", 1),
            ("infant_mortality", -1),
            ("under5_mortality", -1),
            ("maternal_mortality", -1),
            ("health_expenditure_gdp", 1),
            ("physicians_density", 1),
            ("immunization_dpt", 1),
        ],
    },
    {
        "key": "education",
        "label": "Éducation",
        "components": [
            ("literacy_rate", 1),
            ("primary_completion", 1),
            ("secondary_enrollment", 1),
            ("tertiary_enrollment", 1),
            ("pupil_teacher_ratio", -1),
            ("education_expenditure_gdp", 1),
        ],
    },
    {
        "key": "infrastructure",
        "label": "Infrastructures",
        "components": [
            ("electricity_access", 1),
            ("internet_users", 1),
            ("safe_water_access", 1),
            ("basic_sanitation_access", 1),
            ("mobile_subscriptions", 1),
            ("paved_roads", 1),
        ],
    },
]

COMPONENT_LABELS = {
    "gdp_per_capita_ppp": "PIB/habitant",
    "gdp_growth": "Croissance",
    "inflation": "Inflation",
    "unemployment": "Chômage",
    "government_debt": "Dette publique",
    "fdi_inflows": "IDE",
    "life_expectancy": "Espérance de vie",
    "infant_mortality": "Mortalité infantile",
    "under5_mortality": "Mortalité < 5 ans",
    "maternal_mortality": "Mortalité maternelle",
    "health_expenditure_gdp": "Dépenses santé",
    "physicians_density": "Médecins",
    "immunization_dpt": "Vaccination DTP",
    "literacy_rate": "Alphabétisation",
    "primary_completion": "Fin du primaire",
    "secondary_enrollment": "Secondaire",
    "tertiary_enrollment": "Supérieur",
    "pupil_teacher_ratio": "Élèves/enseignant",
    "education_expenditure_gdp": "Dépenses éducation",
    "electricity_access": "Électricité",
    "internet_users": "Internet",
    "safe_water_access": "Eau potable",
    "basic_sanitation_access": "Assainissement",
    "mobile_subscriptions": "Mobile",
    "paved_roads": "Routes pavées",
}


@dataclass(frozen=True)
class LatestValue:
    value: float
    year: int
    is_imputed: bool


def percentile_rank(
    values: list[float],
    value: float,
    direction: int,
) -> float | None:
    """Mid-rank percentile, inverted for 'lower is better' indicators."""
    if len(values) < 5:
        return None
    below = sum(1 for candidate in values if candidate < value)
    equal = sum(1 for candidate in values if candidate == value)
    pct = 100.0 * (below + 0.5 * equal) / len(values)
    return pct if direction == 1 else 100.0 - pct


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
        SELECT iso3_code, country_name, region, short_name, value, is_imputed, year
        FROM latest
        WHERE rn = 1
        """
    ).fetchall()

    values: dict[str, dict[str, LatestValue]] = {}
    countries: dict[str, dict[str, str]] = {}
    for iso3, name, region, short, value, is_imputed, year in rows:
        values.setdefault(iso3, {})[short] = LatestValue(
            value=float(value),
            year=int(year),
            is_imputed=bool(is_imputed),
        )
        countries[iso3] = {"name": name, "region": region}
    return values, countries


def build_scores(
    iso3: str,
    values: dict[str, dict[str, LatestValue]],
) -> list[dict[str, Any]]:
    """Compute the four coverage-aware continental percentile scores."""
    scores: list[dict[str, Any]] = []
    for definition in SCORE_DEFINITIONS:
        components: list[dict[str, Any]] = []
        for short, direction in definition["components"]:
            own = values.get(iso3, {}).get(short)
            if own is None:
                continue
            peer_values = [
                per_country[short].value
                for per_country in values.values()
                if short in per_country
            ]
            percentile = percentile_rank(peer_values, own.value, direction)
            if percentile is None:
                continue
            components.append(
                {
                    "indicator": short,
                    "label": COMPONENT_LABELS.get(short, short),
                    "value": round(own.value, 4),
                    "year": own.year,
                    "is_imputed": own.is_imputed,
                    "percentile": round(percentile, 1),
                }
            )

        if components:
            score = round(
                sum(c["percentile"] for c in components) / len(components), 1
            )
            observed = sum(1 for c in components if not c["is_imputed"])
            coverage = round(observed / len(components), 3)
        else:
            score = None
            coverage = 0.0

        scores.append(
            {
                "key": definition["key"],
                "label": definition["label"],
                "score": score,
                "coverage": coverage,
                "components": components,
            }
        )
    return scores


def _make_rank(
    iso3: str,
    short: str,
    values: dict[str, dict[str, LatestValue]],
    countries: dict[str, dict[str, str]],
) -> dict[str, Any] | None:
    own = values.get(iso3, {}).get(short)
    if own is None:
        return None
    peers = [
        (code, per_country[short].value)
        for code, per_country in values.items()
        if short in per_country
    ]
    peers.sort(key=lambda item: item[1], reverse=True)
    continent = next(
        (index for index, (code, _) in enumerate(peers, start=1) if code == iso3),
        None,
    )
    region = countries.get(iso3, {}).get("region")
    regional_peers = [
        (code, value)
        for code, value in peers
        if countries.get(code, {}).get("region") == region
    ]
    regional = next(
        (
            index
            for index, (code, _) in enumerate(regional_peers, start=1)
            if code == iso3
        ),
        None,
    )
    return {
        "indicator": short,
        "value": round(own.value, 4),
        "year": own.year,
        "is_imputed": own.is_imputed,
        "continent_rank": continent,
        "region": region,
        "region_rank": regional,
        "region_size": len(regional_peers),
    }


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
        if (rank := _make_rank(iso3, short, values, countries)) is not None
    ]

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
    }
