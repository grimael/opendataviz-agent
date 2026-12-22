"""Deterministic chart-type recommendation from the shape of the data.

The LLM may pick a chart kind, but the engine also offers a deterministic
default so a visual request never depends on model taste. Only the fifteen
validated kinds are ever returned.
"""

from __future__ import annotations

from typing import Any

from .spec import SUPPORTED_KINDS


def recommend_chart_kind(
    *,
    single_value: bool = False,
    geo: bool = False,
    matrix: bool = False,
    hierarchy: bool = False,
    numeric_triples: bool = False,
    numeric_pairs: bool = False,
    multi_indicator: bool = False,
    tabular: bool = False,
    part_to_whole: bool = False,
    distribution: bool = False,
    ranking: bool = False,
    temporal: bool = False,
    categories: bool = False,
) -> str:
    """Return the most suitable validated chart kind for a data shape.

    Rules are deliberately simple and ordered from the most specific data
    shapes to the most generic ones:

    * one scalar -> KPI card;
    * geographic regions -> choropleth;
    * category × category matrix -> heatmap;
    * part-to-whole hierarchy -> treemap;
    * part-to-whole shares -> pie (camembert);
    * distribution of a numeric indicator -> histogram;
    * three numeric dimensions -> bubble; two -> scatter;
    * several indicators for one entity -> radar;
    * raw rows -> table;
    * ranking -> bar (or horizontal bar when labels are long, caller choice);
    * evolution over time -> line; categories -> bar; fallback table.
    """
    if single_value:
        return "kpi"
    if geo:
        return "choropleth"
    if matrix:
        return "heatmap"
    if hierarchy:
        return "treemap"
    if part_to_whole:
        return "pie"
    if distribution:
        return "histogram"
    if numeric_triples:
        return "bubble"
    if numeric_pairs:
        return "scatter"
    if multi_indicator:
        return "radar"
    if tabular:
        return "table"
    if ranking:
        return "bar"
    if temporal:
        return "line"
    if categories:
        return "bar"
    return "table"


def recommend_from_arguments(arguments: dict[str, Any]) -> str:
    """Infer a recommendation from ``make_chart`` tool arguments (kind=auto)."""
    if arguments.get("indicator_size") and arguments.get("indicator_x") and arguments.get("indicator_y"):
        return "bubble"
    if arguments.get("indicator_x") and arguments.get("indicator_y"):
        return "scatter"
    requested = arguments.get("kind")
    if requested in {"stacked_bar", "pie", "histogram", "box"}:
        return requested
    countries = arguments.get("countries") or []
    if arguments.get("indicator"):
        if arguments.get("year") is not None and not countries:
            return "bar"
        if countries and (arguments.get("year_from") or arguments.get("year_to")):
            return "line"
        if countries:
            return "line"
        return "bar"
    return "table"


def is_supported_kind(kind: Any) -> bool:
    return isinstance(kind, str) and kind in SUPPORTED_KINDS


__all__ = ["is_supported_kind", "recommend_chart_kind", "recommend_from_arguments"]
