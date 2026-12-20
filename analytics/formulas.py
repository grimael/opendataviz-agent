"""Pure deterministic formulas shared by the analytical tools."""

from __future__ import annotations

import statistics
from collections.abc import Iterable, Sequence
from typing import Any

NATURE_OBSERVED = "observée"
NATURE_IMPUTED = "imputée"
NATURE_PROJECTED = "projetée fiable"

AGGREGATION_ALIASES = {
    "mean": "mean",
    "average": "mean",
    "moyenne": "mean",
    "median": "median",
    "mediane": "median",
    "médiane": "median",
    "sum": "sum",
    "total": "sum",
    "min": "min",
    "max": "max",
}


class InvalidAggregationError(ValueError):
    """Raised when an aggregation name is not supported."""


class UnitCompatibilityError(ValueError):
    """Raised when an operation would mix incompatible indicator units."""


def nature_for(is_imputed: Any) -> str:
    return NATURE_IMPUTED if bool(is_imputed) else NATURE_OBSERVED


def normalize_aggregation(name: str) -> str:
    key = (name or "").strip().lower()
    canonical = AGGREGATION_ALIASES.get(key)
    if canonical is None:
        raise InvalidAggregationError(
            f"Agrégation inconnue {name!r}. Attendu : mean, median, sum, min ou max."
        )
    return canonical


def require_compatible_units(
    units: Iterable[str | None],
    operation: str = "sum",
) -> set[str | None]:
    """Refuse d'additionner (ou moyenner) des indicateurs d'unités différentes.

    Une unité absente est traitée comme inconnue : la mélanger à une unité
    connue est refusé. Deux unités inconnues ne sont pas déclarées incompatibles
    (on ne peut pas prouver le contraire), mais une seule unité connue répétée
    reste valide.
    """
    normalized = {
        (unit.strip() if isinstance(unit, str) else unit) or None
        for unit in units
    }
    if operation in {"sum", "mean", "total", "moyenne", "add"}:
        if len(normalized) > 1:
            raise UnitCompatibilityError(
                "Opération refusée : les indicateurs n'ont pas la même unité "
                f"({', '.join(sorted(repr(unit) for unit in normalized))})."
            )
        if None in normalized and len(normalized) == 1:
            # Unknown unit repeated: cannot prove incompatibility, but callers
            # that care about strictness should check the returned set.
            return normalized
    return normalized


def aggregate_values(
    values: Sequence[float],
    aggregation: str,
    *,
    units: Iterable[str | None] | None = None,
) -> float | None:
    """Compute mean/median/sum/min/max; sum checks unit compatibility."""
    key = normalize_aggregation(aggregation)
    if key == "sum" and units is not None:
        require_compatible_units(units, operation="sum")
    if not values:
        return None
    if key == "mean":
        return statistics.fmean(values)
    if key == "median":
        return statistics.median(values)
    if key == "sum":
        return sum(values)
    if key == "min":
        return min(values)
    return max(values)


def aggregate_summary(
    values: Sequence[float],
    aggregation: str,
    *,
    units: Iterable[str | None] | None = None,
) -> dict[str, float | None]:
    """Return the chosen aggregate plus median/min/max/total side by side."""
    key = normalize_aggregation(aggregation)
    if key == "sum" and units is not None:
        require_compatible_units(units, operation="sum")
    if not values:
        return {
            "aggregate": None,
            "median": None,
            "min": None,
            "max": None,
            "total": None,
        }
    totals = sum(values)
    return {
        "aggregate": aggregate_values(values, key),
        "median": statistics.median(values),
        "min": min(values),
        "max": max(values),
        "total": totals,
    }


def cagr(first_value: float, last_value: float, span_years: int) -> float | None:
    """Compound annual growth rate in percent, or None when undefined."""
    if span_years <= 0 or first_value <= 0 or last_value <= 0:
        return None
    return ((last_value / first_value) ** (1.0 / span_years) - 1.0) * 100.0


def change_metrics(start_value: float, end_value: float) -> tuple[float, float | None]:
    """Absolute change and percent change relative to |start|."""
    delta = end_value - start_value
    pct = (delta / abs(start_value) * 100.0) if start_value else None
    return delta, pct


def growth_from_points(
    points: Sequence[tuple[int, float, Any]],
) -> dict[str, Any] | None:
    """Growth summary between first and last point of ``(year, value, imputed)``."""
    if len(points) < 2:
        return None
    ordered = sorted(points, key=lambda point: point[0])
    first_year, first_value, first_imputed = ordered[0]
    last_year, last_value, last_imputed = ordered[-1]
    span = last_year - first_year
    delta, total_pct = change_metrics(first_value, last_value)
    return {
        "first_year": first_year,
        "first_value": first_value,
        "last_year": last_year,
        "last_value": last_value,
        "span_years": span,
        "absolute_change": delta,
        "total_change_pct": total_pct,
        "cagr_pct": cagr(first_value, last_value, span),
        "first_nature": nature_for(first_imputed),
        "last_nature": nature_for(last_imputed),
    }


def series_quality(
    years: Iterable[int],
    *,
    expected_years: Iterable[int] | None = None,
    imputed_flags: Iterable[Any] | None = None,
) -> dict[str, Any]:
    """Detect missing years (gaps or versus an expected grid) in a series."""
    present = sorted({int(year) for year in years})
    missing: list[int] = []
    if present:
        if expected_years is not None:
            present_set = set(present)
            missing = sorted(
                {int(year) for year in expected_years} - present_set
            )
        else:
            first, last = present[0], present[-1]
            if last - first <= 500:
                present_set = set(present)
                missing = [
                    year for year in range(first, last + 1)
                    if year not in present_set
                ]
    flags = list(imputed_flags or [])
    return {
        "count": len(present),
        "series_incomplete": bool(missing) or not present,
        "missing_years": missing,
        "imputed_count": sum(1 for flag in flags if flag),
    }


def zscore_stats(values: Sequence[float]) -> tuple[float, float]:
    """Population mean and standard deviation used by outlier detection."""
    return statistics.fmean(values), statistics.pstdev(values)


def detect_outliers(
    rows: Sequence[dict[str, Any]],
    threshold: float,
) -> dict[str, Any]:
    """Compute population z-scores and keep rows with |z| >= threshold."""
    values = [float(row["value"]) for row in rows]
    mean, stdev = zscore_stats(values)
    if stdev == 0:
        return {
            "mean": mean,
            "std": stdev,
            "degenerate": True,
            "outliers": [],
        }
    flagged: list[dict[str, Any]] = []
    for row in rows:
        z = (float(row["value"]) - mean) / stdev
        if abs(z) >= threshold:
            flagged.append({**row, "z_score": z})
    flagged.sort(key=lambda item: abs(item["z_score"]), reverse=True)
    return {
        "mean": mean,
        "std": stdev,
        "degenerate": False,
        "outliers": flagged,
    }


def correlation_strength(r: float) -> str:
    """French qualitative label for a Pearson coefficient."""
    magnitude = abs(r)
    if magnitude >= 0.8:
        strength = "très forte"
    elif magnitude >= 0.6:
        strength = "forte"
    elif magnitude >= 0.4:
        strength = "modérée"
    elif magnitude >= 0.2:
        strength = "faible"
    else:
        strength = "très faible"
    return f"{strength} {'positive' if r >= 0 else 'négative'}"


def moving_average(values: Sequence[float], window: int) -> list[float]:
    """Simple trailing moving average (useful for trend smoothing)."""
    if window < 1:
        raise ValueError("window doit être >= 1")
    if len(values) < window:
        return []
    return [
        statistics.fmean(values[index - window + 1: index + 1])
        for index in range(window - 1, len(values))
    ]
