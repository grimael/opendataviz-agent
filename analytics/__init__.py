"""Calculs analytiques déterministes et métadonnées, sans aucun appel LLM.

Le paquet ``analytics`` centralise les formules utilisées par les outils de
l'agent et par la couche intelligence : croissance/CAGR, variations, agrégats
(moyenne, médiane, somme, min, max), z-scores/outliers, force de corrélation,
qualité de série (trous, taux d'imputation) et garde-fou d'unités.

Les fonctions de ``analytics.formulas`` et ``analytics.scores`` sont pures et
testables sans base de données. ``analytics.metadata`` normalise les
métadonnées de statut et d'unité attachées aux résultats.
"""

from .formulas import (
    AGGREGATION_ALIASES,
    NATURE_IMPUTED,
    NATURE_OBSERVED,
    NATURE_PROJECTED,
    InvalidAggregationError,
    UnitCompatibilityError,
    aggregate_summary,
    aggregate_values,
    cagr,
    change_metrics,
    correlation_strength,
    detect_outliers,
    growth_from_points,
    moving_average,
    nature_for,
    normalize_aggregation,
    require_compatible_units,
    series_quality,
)
from .metadata import build_metadata, merge_metadata
from .scores import (
    COMPONENT_LABELS,
    HEADLINE_INDICATORS,
    SCORE_DEFINITIONS,
    LatestValue,
    build_scores,
    make_rank,
    percentile_rank,
)

__all__ = [
    "AGGREGATION_ALIASES",
    "COMPONENT_LABELS",
    "HEADLINE_INDICATORS",
    "InvalidAggregationError",
    "LatestValue",
    "NATURE_IMPUTED",
    "NATURE_OBSERVED",
    "NATURE_PROJECTED",
    "SCORE_DEFINITIONS",
    "UnitCompatibilityError",
    "aggregate_summary",
    "aggregate_values",
    "build_metadata",
    "build_scores",
    "cagr",
    "change_metrics",
    "correlation_strength",
    "detect_outliers",
    "growth_from_points",
    "make_rank",
    "merge_metadata",
    "moving_average",
    "nature_for",
    "normalize_aggregation",
    "percentile_rank",
    "require_compatible_units",
    "series_quality",
]
