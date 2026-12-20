"""Country intelligence score calculations (pure, warehouse-independent)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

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
    unit: str | None = None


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
                    "unit": own.unit,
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


def make_rank(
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
        "unit": own.unit,
        "year": own.year,
        "is_imputed": own.is_imputed,
        "continent_rank": continent,
        "region": region,
        "region_rank": regional,
        "region_size": len(regional_peers),
    }
