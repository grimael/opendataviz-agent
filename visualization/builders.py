"""Pure constructors for validated, portable chart specifications.

Builders never read the database and never emit JavaScript: they take plain
numbers/labels and return a strict :mod:`visualization.spec` document. Colors
come from the accessible light/dark palettes, never from model text.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from typing import Any

from .palette import series_color
from .spec import ChartSpecError, validate_chart_spec

ChartTheme = str

_PROVENANCE_KEYS = (
    "indicator",
    "indicator_x",
    "indicator_y",
    "indicator_size",
    "countries",
    "year",
    "year_from",
    "year_to",
    "top_n",
    "order",
    "theme",
    "value_scale",
)


class ChartBuildError(ValueError):
    """Raised when data cannot be turned into a valid chart specification."""


def _clean(payload: Mapping[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in payload.items() if value is not None}


def _provenance(provenance: Mapping[str, Any] | None) -> dict[str, Any]:
    if not provenance:
        return {}
    return {
        key: provenance[key]
        for key in _PROVENANCE_KEYS
        if key in provenance and provenance[key] is not None
    }


def _validated(raw: dict[str, Any]) -> dict[str, Any]:
    try:
        return validate_chart_spec(raw)
    except ChartSpecError as exc:
        raise ChartBuildError(str(exc)) from None


def derive_status(natures: Iterable[str | None] | None) -> str | None:
    """Map mixed observed/imputed/projected natures to a spec status."""
    values = {
        str(nature).strip().lower()
        for nature in (natures or ())
        if nature is not None and str(nature).strip()
    }
    if not values:
        return None
    projected = {
        "projetée fiable",
        "projetee fiable",
        "projected_reliable",
        "projected",
        "projetée",
        "projetee",
    }
    imputed = {"imputée", "imputee", "imputed"}
    observed = {"observée", "observee", "observed"}
    has_projected = bool(values & projected)
    has_imputed = bool(values & imputed)
    has_observed = bool(values & observed)
    if has_projected:
        return "projected_reliable" if values <= projected else "mixed"
    if has_imputed and has_observed:
        return "mixed"
    if has_imputed:
        return "imputed"
    if has_observed:
        return "observed"
    return "unknown"


def _normalize_series(
    series: Sequence[Mapping[str, Any] | tuple[str, Sequence[float | int | None]]],
    theme: str,
) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    for index, item in enumerate(series):
        if isinstance(item, Mapping):
            label = str(item.get("label", "")).strip()
            data = list(item.get("data") or ())
            color = item.get("color") or series_color(index, theme)
        else:
            label, values = item
            label = str(label).strip()
            data = list(values)
            color = series_color(index, theme)
        normalized.append(
            {
                "label": label,
                "data": [None if value is None else value for value in data],
                "color": color,
            }
        )
    return normalized


def build_series_spec(
    kind: str,
    labels: Sequence[str],
    series: Sequence[Mapping[str, Any] | tuple[str, Sequence[float | int | None]]],
    *,
    title: str,
    source: str,
    subtitle: str | None = None,
    unit: str | None = None,
    status: str | None = None,
    locale: str | None = None,
    period: str | None = None,
    orientation: str | None = None,
    theme: str = "light",
    provenance: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a line/area/bar/stacked_bar/radar/pie/histogram spec (validated)."""
    if kind not in {"line", "area", "bar", "stacked_bar", "radar", "pie", "histogram"}:
        raise ChartBuildError(f"Type de graphique à séries non pris en charge : {kind!r}.")
    raw = _clean(
        {
            "schema_version": "1",
            "kind": kind,
            "title": title,
            "subtitle": subtitle,
            "unit": unit,
            "source": source,
            "status": status,
            "locale": locale,
            "period": period,
            "orientation": orientation,
            "labels": [str(label) for label in labels],
            "series": _normalize_series(series, theme),
            **_provenance({"theme": theme, **(provenance or {})}),
        }
    )
    return _validated(raw)


def build_line_spec(
    labels: Sequence[str],
    series: Sequence[Mapping[str, Any] | tuple[str, Sequence[float | int | None]]],
    *,
    title: str,
    source: str,
    **kwargs: Any,
) -> dict[str, Any]:
    return build_series_spec("line", labels, series, title=title, source=source, **kwargs)


def build_area_spec(
    labels: Sequence[str],
    series: Sequence[Mapping[str, Any] | tuple[str, Sequence[float | int | None]]],
    *,
    title: str,
    source: str,
    **kwargs: Any,
) -> dict[str, Any]:
    return build_series_spec("area", labels, series, title=title, source=source, **kwargs)


def build_bar_spec(
    labels: Sequence[str],
    values: Sequence[float | int | None],
    *,
    series_label: str,
    title: str,
    source: str,
    orientation: str = "vertical",
    **kwargs: Any,
) -> dict[str, Any]:
    return build_series_spec(
        "bar",
        labels,
        [(series_label, values)],
        title=title,
        source=source,
        orientation=orientation,
        **kwargs,
    )


def build_stacked_bar_spec(
    labels: Sequence[str],
    series: Sequence[Mapping[str, Any] | tuple[str, Sequence[float | int | None]]],
    *,
    title: str,
    source: str,
    orientation: str | None = None,
    **kwargs: Any,
) -> dict[str, Any]:
    return build_series_spec(
        "stacked_bar",
        labels,
        series,
        title=title,
        source=source,
        orientation=orientation,
        **kwargs,
    )


def build_radar_spec(
    labels: Sequence[str],
    series: Sequence[Mapping[str, Any] | tuple[str, Sequence[float | int | None]]],
    *,
    title: str,
    source: str,
    **kwargs: Any,
) -> dict[str, Any]:
    return build_series_spec(
        "radar", labels, series, title=title, source=source, **kwargs
    )


def build_pie_spec(
    labels: Sequence[str],
    values: Sequence[float | int | None],
    *,
    series_label: str,
    title: str,
    source: str,
    **kwargs: Any,
) -> dict[str, Any]:
    """Build a pie/donut (camembert) spec: one series of non-negative parts."""
    return build_series_spec(
        "pie",
        labels,
        [(series_label, values)],
        title=title,
        source=source,
        **kwargs,
    )


def build_histogram_spec(
    labels: Sequence[str],
    values: Sequence[float | int | None],
    *,
    series_label: str,
    title: str,
    source: str,
    **kwargs: Any,
) -> dict[str, Any]:
    """Build a histogram spec: bin labels and their non-negative counts."""
    return build_series_spec(
        "histogram",
        labels,
        [(series_label, values)],
        title=title,
        source=source,
        **kwargs,
    )


def build_box_spec(
    boxes: Sequence[Mapping[str, Any]],
    *,
    title: str,
    source: str,
    unit: str | None = None,
    subtitle: str | None = None,
    status: str | None = None,
    locale: str | None = None,
    period: str | None = None,
    theme: str = "light",
    provenance: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a box-and-whisker (boîte à moustache) spec from summary stats."""
    normalized = []
    for item in boxes:
        entry = _clean(
            {
                "label": item.get("label"),
                "min": item.get("min"),
                "q1": item.get("q1"),
                "median": item.get("median"),
                "q3": item.get("q3"),
                "max": item.get("max"),
            }
        )
        outliers = item.get("outliers")
        if outliers:
            entry["outliers"] = list(outliers)
        normalized.append(entry)
    raw = _clean(
        {
            "schema_version": "1",
            "kind": "box",
            "title": title,
            "subtitle": subtitle,
            "unit": unit,
            "source": source,
            "status": status,
            "locale": locale,
            "period": period,
            "boxes": normalized,
            **_provenance({"theme": theme, **(provenance or {})}),
        }
    )
    return _validated(raw)


def _points(
    points: Sequence[Mapping[str, Any]],
    *,
    bubble: bool,
) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    for point in points:
        item: dict[str, Any] = {
            "x": point.get("x"),
            "y": point.get("y"),
            "label": point.get("label"),
        }
        if bubble:
            item["size"] = point.get("size")
        if point.get("color") is not None:
            item["color"] = point["color"]
        normalized.append(item)
    return normalized


def build_scatter_spec(
    points: Sequence[Mapping[str, Any]],
    *,
    x_label: str,
    y_label: str,
    title: str,
    source: str,
    x_unit: str | None = None,
    y_unit: str | None = None,
    subtitle: str | None = None,
    status: str | None = None,
    locale: str | None = None,
    period: str | None = None,
    theme: str = "light",
    provenance: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    raw = _clean(
        {
            "schema_version": "1",
            "kind": "scatter",
            "title": title,
            "subtitle": subtitle,
            "x_label": x_label,
            "y_label": y_label,
            "x_unit": x_unit,
            "y_unit": y_unit,
            "source": source,
            "status": status,
            "locale": locale,
            "period": period,
            "points": _points(points, bubble=False),
            **_provenance({"theme": theme, **(provenance or {})}),
        }
    )
    return _validated(raw)


def build_bubble_spec(
    points: Sequence[Mapping[str, Any]],
    *,
    x_label: str,
    y_label: str,
    size_label: str,
    title: str,
    source: str,
    x_unit: str | None = None,
    y_unit: str | None = None,
    size_unit: str | None = None,
    subtitle: str | None = None,
    status: str | None = None,
    locale: str | None = None,
    period: str | None = None,
    theme: str = "light",
    provenance: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    raw = _clean(
        {
            "schema_version": "1",
            "kind": "bubble",
            "title": title,
            "subtitle": subtitle,
            "x_label": x_label,
            "y_label": y_label,
            "x_unit": x_unit,
            "y_unit": y_unit,
            "size_label": size_label,
            "size_unit": size_unit,
            "source": source,
            "status": status,
            "locale": locale,
            "period": period,
            "points": _points(points, bubble=True),
            **_provenance({"theme": theme, **(provenance or {})}),
        }
    )
    return _validated(raw)


def build_heatmap_spec(
    cells: Sequence[Mapping[str, Any]],
    *,
    x_label: str,
    y_label: str,
    title: str,
    source: str,
    unit: str | None = None,
    subtitle: str | None = None,
    status: str | None = None,
    locale: str | None = None,
    period: str | None = None,
    theme: str = "light",
    provenance: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    raw = _clean(
        {
            "schema_version": "1",
            "kind": "heatmap",
            "title": title,
            "subtitle": subtitle,
            "unit": unit,
            "x_label": x_label,
            "y_label": y_label,
            "source": source,
            "status": status,
            "locale": locale,
            "period": period,
            "cells": [
                _clean(
                    {
                        "x": str(cell.get("x")),
                        "y": str(cell.get("y")),
                        "value": cell.get("value"),
                        "label": cell.get("label"),
                    }
                )
                for cell in cells
            ],
            **_provenance({"theme": theme, **(provenance or {})}),
        }
    )
    return _validated(raw)


def build_treemap_spec(
    nodes: Sequence[Mapping[str, Any]],
    *,
    title: str,
    source: str,
    unit: str | None = None,
    subtitle: str | None = None,
    status: str | None = None,
    locale: str | None = None,
    period: str | None = None,
    theme: str = "light",
    provenance: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    normalized = []
    for index, node in enumerate(nodes):
        normalized.append(
            _clean(
                {
                    "label": node.get("label"),
                    "value": node.get("value"),
                    "color": node.get("color") or series_color(index, theme),
                }
            )
        )
    raw = _clean(
        {
            "schema_version": "1",
            "kind": "treemap",
            "title": title,
            "subtitle": subtitle,
            "unit": unit,
            "source": source,
            "status": status,
            "locale": locale,
            "period": period,
            "nodes": normalized,
            **_provenance({"theme": theme, **(provenance or {})}),
        }
    )
    return _validated(raw)


def build_choropleth_spec(
    regions: Sequence[Mapping[str, Any]],
    *,
    title: str,
    source: str,
    unit: str | None = None,
    subtitle: str | None = None,
    status: str | None = None,
    locale: str | None = None,
    period: str | None = None,
    theme: str = "light",
    provenance: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    raw = _clean(
        {
            "schema_version": "1",
            "kind": "choropleth",
            "title": title,
            "subtitle": subtitle,
            "unit": unit,
            "source": source,
            "status": status,
            "locale": locale,
            "period": period,
            "regions": [
                _clean(
                    {
                        "iso3": region.get("iso3"),
                        "label": region.get("label"),
                        "value": region.get("value"),
                    }
                )
                for region in regions
            ],
            **_provenance({"theme": theme, **(provenance or {})}),
        }
    )
    return _validated(raw)


def build_kpi_spec(
    kpis: Sequence[Mapping[str, Any]],
    *,
    title: str,
    source: str,
    subtitle: str | None = None,
    locale: str | None = None,
    period: str | None = None,
    status: str | None = None,
    theme: str = "light",
    provenance: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    raw = _clean(
        {
            "schema_version": "1",
            "kind": "kpi",
            "title": title,
            "subtitle": subtitle,
            "source": source,
            "status": status,
            "locale": locale,
            "period": period,
            "kpis": [
                _clean(
                    {
                        "label": item.get("label"),
                        "value": item.get("value"),
                        "unit": item.get("unit"),
                        "delta_pct": item.get("delta_pct"),
                        "year": item.get("year"),
                        "status": item.get("status"),
                    }
                )
                for item in kpis
            ],
            **_provenance({"theme": theme, **(provenance or {})}),
        }
    )
    return _validated(raw)


def build_table_spec(
    columns: Sequence[Mapping[str, Any]],
    rows: Sequence[Mapping[str, Any]],
    *,
    title: str,
    source: str,
    unit: str | None = None,
    subtitle: str | None = None,
    locale: str | None = None,
    period: str | None = None,
    status: str | None = None,
    theme: str = "light",
    provenance: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    raw = _clean(
        {
            "schema_version": "1",
            "kind": "table",
            "title": title,
            "subtitle": subtitle,
            "unit": unit,
            "source": source,
            "status": status,
            "locale": locale,
            "period": period,
            "columns": [
                _clean(
                    {
                        "key": column.get("key"),
                        "label": column.get("label"),
                        "unit": column.get("unit"),
                        "align": column.get("align"),
                    }
                )
                for column in columns
            ],
            "rows": [dict(row) for row in rows],
            **_provenance({"theme": theme, **(provenance or {})}),
        }
    )
    return _validated(raw)


__all__ = [
    "ChartBuildError",
    "build_area_spec",
    "build_bar_spec",
    "build_box_spec",
    "build_bubble_spec",
    "build_choropleth_spec",
    "build_heatmap_spec",
    "build_histogram_spec",
    "build_kpi_spec",
    "build_line_spec",
    "build_pie_spec",
    "build_radar_spec",
    "build_scatter_spec",
    "build_series_spec",
    "build_stacked_bar_spec",
    "build_table_spec",
    "build_treemap_spec",
    "derive_status",
]
