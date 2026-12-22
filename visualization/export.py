"""Tabular and CSV fallback serialization of validated chart specifications."""

from __future__ import annotations

import csv
import io
from typing import Any

from .spec import ChartSpecError, validate_chart_spec

_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _csv_safe(cell: Any) -> Any:
    if isinstance(cell, bool):
        return "true" if cell else "false"
    if isinstance(cell, (int, float)) or cell is None:
        return cell
    text = str(cell)
    if text.startswith(_FORMULA_PREFIXES):
        return "'" + text
    return text


def chart_to_table(spec: dict[str, Any]) -> tuple[list[str], list[list[Any]]]:
    """Return ``(headers, rows)`` of plain values for any chart kind."""
    validated = validate_chart_spec(spec)
    kind = validated["kind"]

    if kind in {"line", "area", "bar", "stacked_bar", "radar", "pie", "histogram"}:
        headers = ["label", *(series["label"] for series in validated["series"])]
        rows = []
        for index, label in enumerate(validated["labels"]):
            rows.append(
                [
                    label,
                    *[
                        series["data"][index]
                        for series in validated["series"]
                    ],
                ]
            )
        return headers, rows

    if kind in {"scatter", "bubble"}:
        headers = ["label", "x", "y", "size"] if kind == "bubble" else ["label", "x", "y"]
        rows = []
        for point in validated["points"]:
            row = [point["label"], point["x"], point["y"]]
            if kind == "bubble":
                row.append(point["size"])
            rows.append(row)
        return headers, rows

    if kind == "heatmap":
        headers = ["x", "y", "value"]
        return headers, [
            [cell["x"], cell["y"], cell.get("value")] for cell in validated["cells"]
        ]

    if kind == "treemap":
        headers = ["label", "value"]
        return headers, [
            [node["label"], node["value"]] for node in validated["nodes"]
        ]

    if kind == "box":
        headers = ["label", "min", "q1", "median", "q3", "max", "outliers"]
        return headers, [
            [
                item["label"],
                item["min"],
                item["q1"],
                item["median"],
                item["q3"],
                item["max"],
                " ".join(str(value) for value in item.get("outliers") or ()) or None,
            ]
            for item in validated["boxes"]
        ]

    if kind == "choropleth":
        headers = ["iso3", "label", "value"]
        return headers, [
            [region["iso3"], region.get("label"), region.get("value")]
            for region in validated["regions"]
        ]

    if kind == "kpi":
        headers = ["label", "value", "unit", "delta_pct", "year", "status"]
        return headers, [
            [
                item["label"],
                item["value"],
                item.get("unit"),
                item.get("delta_pct"),
                item.get("year"),
                item.get("status"),
            ]
            for item in validated["kpis"]
        ]

    if kind == "table":
        columns = validated["columns"]
        headers = [column["label"] for column in columns]
        rows = [
            [row.get(column["key"]) for column in columns]
            for row in validated["rows"]
        ]
        return headers, rows

    raise ChartSpecError(f"Type de graphique non sérialisable en CSV : {kind!r}")


def chart_to_rows(spec: dict[str, Any]) -> list[dict[str, Any]]:
    """Return chart data as JSON-friendly row dictionaries."""
    headers, rows = chart_to_table(spec)
    return [
        {header: value for header, value in zip(headers, row)}
        for row in rows
    ]


def chart_to_csv(spec: dict[str, Any], *, delimiter: str = ",") -> str:
    """Serialize chart data as CSV (RFC 4180 style, LF line endings).

    Text cells that could be interpreted as spreadsheet formulas are prefixed
    with an apostrophe; numeric values are left untouched.
    """
    headers, rows = chart_to_table(spec)
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=delimiter, lineterminator="\n")
    writer.writerow([_csv_safe(header) for header in headers])
    for row in rows:
        writer.writerow([_csv_safe(cell) for cell in row])
    return buffer.getvalue()


__all__ = ["chart_to_csv", "chart_to_rows", "chart_to_table"]
