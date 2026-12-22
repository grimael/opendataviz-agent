"""Versioned, server-validated chart specifications (Visualization Engine).

The specification is a plain JSON document: the frontend builds ECharts /
MapLibre options from it and never evaluates model-provided code. Validation is
strict (extra fields rejected, finite numbers only, explicit payload per chart
kind, anti-JS strings) so an invalid or misleading spec is refused before it
reaches a client.

Fifteen kinds are supported: ``line``, ``area``, ``bar`` (vertical or
horizontal), ``stacked_bar``, ``scatter``, ``bubble``, ``heatmap``, ``treemap``,
``radar``, ``choropleth``, ``pie`` (camembert / donut), ``histogram``, ``box``
(boîte à moustache), ``kpi`` and ``table``.
"""

from __future__ import annotations

import math
import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

CHART_SPEC_VERSION: Literal["1"] = "1"

ChartKind = Literal[
    "line",
    "area",
    "bar",
    "stacked_bar",
    "scatter",
    "bubble",
    "heatmap",
    "treemap",
    "radar",
    "choropleth",
    "pie",
    "histogram",
    "box",
    "kpi",
    "table",
]

SUPPORTED_KINDS: tuple[str, ...] = (
    "line",
    "area",
    "bar",
    "stacked_bar",
    "scatter",
    "bubble",
    "heatmap",
    "treemap",
    "radar",
    "choropleth",
    "pie",
    "histogram",
    "box",
    "kpi",
    "table",
)

ChartStatus = Literal[
    "observed",
    "imputed",
    "mixed",
    "projected_reliable",
    "unknown",
]

_SERIES_KINDS = frozenset(
    {"line", "area", "bar", "stacked_bar", "radar", "pie", "histogram"}
)
_SIDE_KINDS = frozenset({"bar", "stacked_bar"})
_HEX_COLOR_RE = re.compile(r"^#(?:[0-9A-Fa-f]{3}|[0-9A-Fa-f]{4}|[0-9A-Fa-f]{6}|[0-9A-Fa-f]{8})$")
_ISO3_RE = re.compile(r"^[A-Z]{3}$")
_COLUMN_KEY_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,63}$")
_CONTROL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_UNSAFE_TEXT_RE = re.compile(
    r"<\s*/?\s*(?:script|iframe|object|embed|svg)\b"
    r"|javascript\s*:"
    r"|data\s*:\s*text/html"
    r"|\bon[a-z]+\s*=",
    re.IGNORECASE,
)


class ChartSpecError(ValueError):
    """Raised when a chart specification fails server-side validation."""


def _safe_text(value: str, field: str) -> str:
    if _CONTROL_RE.search(value):
        raise ValueError(f"{field} contient des caractères de contrôle interdits")
    if _UNSAFE_TEXT_RE.search(value):
        raise ValueError(f"{field} contient un contenu exécutable interdit")
    return value


def _walk_strings(value: Any, path: str = "spec") -> None:
    if isinstance(value, str):
        _safe_text(value, path)
    elif isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise ValueError(f"{path} contient une clé non textuelle")
            _safe_text(key, f"{path}.<clé>")
            _walk_strings(item, f"{path}.{key}")
    elif isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            _walk_strings(item, f"{path}[{index}]")


class _ChartModel(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class ChartSeries(_ChartModel):
    label: str = Field(min_length=1, max_length=200)
    data: list[float | int | None] = Field(min_length=1, max_length=2000)
    color: str | None = Field(default=None, max_length=32)

    @field_validator("color")
    @classmethod
    def _color(cls, value: str | None) -> str | None:
        if value is not None and not _HEX_COLOR_RE.match(value):
            raise ValueError("color doit être une couleur hexadécimale (#rrggbb)")
        return value

    @field_validator("label")
    @classmethod
    def _label(cls, value: str) -> str:
        return _safe_text(value, "series.label")


class ChartPoint(_ChartModel):
    x: float | int
    y: float | int
    label: str = Field(min_length=1, max_length=200)
    size: float | int | None = None
    color: str | None = Field(default=None, max_length=32)

    @field_validator("label")
    @classmethod
    def _label(cls, value: str) -> str:
        return _safe_text(value, "point.label")

    @field_validator("color")
    @classmethod
    def _color(cls, value: str | None) -> str | None:
        if value is not None and not _HEX_COLOR_RE.match(value):
            raise ValueError("color doit être une couleur hexadécimale (#rrggbb)")
        return value


class HeatmapCell(_ChartModel):
    x: str = Field(min_length=1, max_length=100)
    y: str = Field(min_length=1, max_length=100)
    value: float | int | None = None
    label: str | None = Field(default=None, max_length=200)


class TreemapNode(_ChartModel):
    label: str = Field(min_length=1, max_length=200)
    value: float | int = Field(ge=0)
    color: str | None = Field(default=None, max_length=32)

    @field_validator("color")
    @classmethod
    def _color(cls, value: str | None) -> str | None:
        if value is not None and not _HEX_COLOR_RE.match(value):
            raise ValueError("color doit être une couleur hexadécimale (#rrggbb)")
        return value


class BoxItem(_ChartModel):
    """Five-number summary (+ Tukey outliers) for one box-plot group."""

    label: str = Field(min_length=1, max_length=200)
    min: float | int
    q1: float | int
    median: float | int
    q3: float | int
    max: float | int
    outliers: list[float | int] = Field(default_factory=list, max_length=500)

    @field_validator("label")
    @classmethod
    def _label(cls, value: str) -> str:
        return _safe_text(value, "box.label")

    @model_validator(mode="after")
    def _ordered(self) -> "BoxItem":
        if not (self.min <= self.q1 <= self.median <= self.q3 <= self.max):
            raise ValueError(
                "une boîte à moustache exige min <= q1 <= médiane <= q3 <= max"
            )
        return self


class ChoroplethRegion(_ChartModel):
    iso3: str = Field(min_length=3, max_length=3)
    label: str | None = Field(default=None, max_length=200)
    value: float | int | None = None

    @field_validator("iso3")
    @classmethod
    def _iso3(cls, value: str) -> str:
        if not _ISO3_RE.match(value):
            raise ValueError("iso3 doit être un code pays ISO3 majuscule")
        return value


class KpiItem(_ChartModel):
    label: str = Field(min_length=1, max_length=200)
    value: float | int
    unit: str | None = Field(default=None, max_length=80)
    delta_pct: float | int | None = None
    year: int | None = None
    status: ChartStatus | None = None


class TableColumn(_ChartModel):
    key: str = Field(min_length=1, max_length=64)
    label: str = Field(min_length=1, max_length=200)
    unit: str | None = Field(default=None, max_length=80)
    align: Literal["left", "right", "center"] | None = None

    @field_validator("key")
    @classmethod
    def _key(cls, value: str) -> str:
        if not _COLUMN_KEY_RE.match(value):
            raise ValueError("key de colonne invalide")
        return value


class ChartSpec(_ChartModel):
    """Versioned portable chart specification (validated server-side)."""

    schema_version: Literal["1"] = CHART_SPEC_VERSION
    kind: ChartKind
    title: str = Field(min_length=1, max_length=300)
    subtitle: str | None = Field(default=None, max_length=300)
    unit: str | None = Field(default=None, max_length=80)
    source: str = Field(min_length=1, max_length=200)
    status: ChartStatus | None = None
    locale: Literal["fr", "en"] | None = None
    period: str | None = Field(default=None, max_length=80)

    labels: list[str] = Field(default_factory=list, max_length=2000)
    series: list[ChartSeries] = Field(default_factory=list, max_length=24)
    points: list[ChartPoint] = Field(default_factory=list, max_length=1000)
    cells: list[HeatmapCell] = Field(default_factory=list, max_length=2000)
    nodes: list[TreemapNode] = Field(default_factory=list, max_length=500)
    boxes: list[BoxItem] = Field(default_factory=list, max_length=200)
    regions: list[ChoroplethRegion] = Field(default_factory=list, max_length=300)
    kpis: list[KpiItem] = Field(default_factory=list, max_length=24)
    columns: list[TableColumn] = Field(default_factory=list, max_length=40)
    rows: list[dict[str, Any]] = Field(default_factory=list, max_length=2000)

    x_label: str | None = Field(default=None, max_length=200)
    y_label: str | None = Field(default=None, max_length=200)
    x_unit: str | None = Field(default=None, max_length=80)
    y_unit: str | None = Field(default=None, max_length=80)
    size_label: str | None = Field(default=None, max_length=200)
    size_unit: str | None = Field(default=None, max_length=80)
    orientation: Literal["vertical", "horizontal"] | None = None

    y_min: float | int | None = None
    y_max: float | int | None = None
    truncate_axes: bool = False

    # Query provenance used by conversational mutations (e.g. "ajoute le Ghana").
    indicator: str | None = Field(default=None, max_length=80)
    indicator_x: str | None = Field(default=None, max_length=80)
    indicator_y: str | None = Field(default=None, max_length=80)
    indicator_size: str | None = Field(default=None, max_length=80)
    countries: list[str] | None = Field(default=None, max_length=54)
    year: int | None = None
    year_from: int | None = None
    year_to: int | None = None
    top_n: int | None = Field(default=None, ge=1, le=54)
    order: Literal["asc", "desc"] | None = None
    theme: Literal["light", "dark"] | None = None
    value_scale: float | int | None = Field(default=None, gt=0)

    @field_validator("countries")
    @classmethod
    def _countries(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        if len(set(value)) != len(value):
            raise ValueError("countries ne doit pas contenir de doublons")
        for code in value:
            if not _ISO3_RE.match(code):
                raise ValueError("countries doit contenir des codes ISO3 majuscules")
        return value

    @model_validator(mode="after")
    def _coherent(self) -> "ChartSpec":
        _walk_strings(self.model_dump(exclude_none=True, exclude_unset=True))
        self._validate_axes()
        kind = self.kind
        if kind in _SERIES_KINDS:
            self._validate_series(kind)
        elif kind in {"scatter", "bubble"}:
            self._validate_points(kind)
        elif kind == "heatmap":
            self._validate_heatmap()
        elif kind == "treemap":
            self._validate_treemap()
        elif kind == "box":
            self._validate_box()
        elif kind == "choropleth":
            self._validate_choropleth()
        elif kind == "kpi":
            self._validate_kpi()
        elif kind == "table":
            self._validate_table()
        return self

    def _reject_payloads(self, allowed: set[str]) -> None:
        payloads = {
            "labels": bool(self.labels),
            "series": bool(self.series),
            "points": bool(self.points),
            "cells": bool(self.cells),
            "nodes": bool(self.nodes),
            "boxes": bool(self.boxes),
            "regions": bool(self.regions),
            "kpis": bool(self.kpis),
            "columns": bool(self.columns),
            "rows": bool(self.rows),
        }
        unexpected = [name for name, present in payloads.items() if present and name not in allowed]
        if unexpected:
            raise ValueError(
                f"le type {self.kind!r} n'accepte pas les champs : {', '.join(sorted(unexpected))}"
            )

    def _validate_axes(self) -> None:
        if self.orientation is not None and self.kind not in _SIDE_KINDS:
            raise ValueError("orientation n'est valide que pour bar et stacked_bar")
        if self.y_min is not None and self.y_max is not None and self.y_min >= self.y_max:
            raise ValueError("y_min doit être strictement inférieur à y_max")
        if (
            self.kind
            in {"line", "area", "bar", "stacked_bar", "scatter", "bubble", "histogram"}
            and self.y_min is not None
            and self.y_min > 0
            and not self.truncate_axes
        ):
            raise ValueError(
                "axe tronqué : indiquer truncate_axes=true pour assumer un axe ne partant pas de zéro"
            )
        if (
            self.year_from is not None
            and self.year_to is not None
            and self.year_from > self.year_to
        ):
            raise ValueError("year_from doit être inférieur ou égal à year_to")

    def _validate_series(self, kind: str) -> None:
        self._reject_payloads({"labels", "series"})
        if not self.labels:
            raise ValueError("labels sont requis")
        if any(not label for label in self.labels):
            raise ValueError("les labels doivent être non vides")
        if not self.series:
            raise ValueError("au moins une série est requise")
        series_labels = [series.label for series in self.series]
        if len(set(series_labels)) != len(series_labels):
            raise ValueError("les libellés des séries doivent être uniques")
        for series in self.series:
            if len(series.data) != len(self.labels):
                raise ValueError("series et labels doivent avoir la même longueur")
        if not any(
            value is not None
            for series in self.series
            for value in series.data
        ):
            raise ValueError("les séries ne contiennent aucune valeur")
        if kind == "radar" and len(self.labels) < 3:
            raise ValueError("un radar nécessite au moins 3 axes")
        if kind == "pie":
            if len(self.series) != 1:
                raise ValueError("un camembert (pie) accepte une seule série de valeurs")
            values = [value for value in self.series[0].data if value is not None]
            if any(value < 0 for value in values):
                raise ValueError("un camembert exige des valeurs positives ou nulles")
            if not any(value > 0 for value in values):
                raise ValueError("un camembert exige au moins une valeur positive")
        if kind == "histogram":
            if len(self.series) != 1:
                raise ValueError("un histogramme accepte une seule série d'effectifs")
            values = [value for value in self.series[0].data if value is not None]
            if any(value < 0 for value in values):
                raise ValueError("un histogramme exige des effectifs positifs ou nuls")

    def _validate_points(self, kind: str) -> None:
        self._reject_payloads({"points"})
        if not self.points:
            raise ValueError("des points sont requis")
        if not self.x_label or not self.y_label:
            raise ValueError("les libellés des axes x_label et y_label sont requis")
        if kind == "bubble":
            if any(point.size is None for point in self.points):
                raise ValueError("un graphique bubble exige une taille size pour chaque point")
            if any(point.size is not None and point.size < 0 for point in self.points):
                raise ValueError("la taille d'un point bubble doit être positive")
        elif any(point.size is not None for point in self.points):
            raise ValueError("size n'est valide que pour le type bubble")

    def _validate_heatmap(self) -> None:
        self._reject_payloads({"cells"})
        if not self.cells:
            raise ValueError("une heatmap nécessite des cellules")
        if not self.x_label or not self.y_label:
            raise ValueError("une heatmap nécessite x_label et y_label")
        if not any(cell.value is not None for cell in self.cells):
            raise ValueError("la heatmap ne contient aucune valeur")

    def _validate_treemap(self) -> None:
        self._reject_payloads({"nodes"})
        if not self.nodes:
            raise ValueError("un treemap nécessite des nœuds")
        if not any(node.value > 0 for node in self.nodes):
            raise ValueError("un treemap nécessite au moins une valeur positive")

    def _validate_box(self) -> None:
        self._reject_payloads({"boxes"})
        if not self.boxes:
            raise ValueError("une boîte à moustache nécessite des groupes (boxes)")
        labels = [item.label for item in self.boxes]
        if len(set(labels)) != len(labels):
            raise ValueError("les libellés des boîtes à moustache doivent être uniques")

    def _validate_choropleth(self) -> None:
        self._reject_payloads({"regions"})
        if not self.regions:
            raise ValueError("une choroplèthe nécessite des régions")
        seen: set[str] = set()
        for region in self.regions:
            if region.iso3 in seen:
                raise ValueError(f"code ISO3 dupliqué dans la choroplèthe : {region.iso3}")
            seen.add(region.iso3)
        if not any(region.value is not None for region in self.regions):
            raise ValueError("la choroplèthe ne contient aucune valeur")

    def _validate_kpi(self) -> None:
        self._reject_payloads({"kpis"})
        if not self.kpis:
            raise ValueError("un bloc KPI nécessite au moins un élément")

    def _validate_table(self) -> None:
        self._reject_payloads({"columns", "rows"})
        if not self.columns:
            raise ValueError("un tableau nécessite des colonnes")
        keys = [column.key for column in self.columns]
        if len(set(keys)) != len(keys):
            raise ValueError("les clés de colonnes d'un tableau doivent être uniques")
        if not self.rows:
            raise ValueError("un tableau nécessite des lignes")
        allowed = set(keys)
        for index, row in enumerate(self.rows):
            if not isinstance(row, dict):
                raise ValueError(f"la ligne {index} d'un tableau doit être un objet")
            if set(row) != allowed:
                missing = sorted(allowed - set(row))
                extra = sorted(set(row) - allowed)
                detail = []
                if missing:
                    detail.append(f"manquantes={missing}")
                if extra:
                    detail.append(f"inconnues={extra}")
                raise ValueError(
                    f"la ligne {index} d'un tableau ne correspond pas aux colonnes ({', '.join(detail)})"
                )
            for key, value in row.items():
                if not isinstance(value, (str, int, float, bool, type(None))):
                    raise ValueError(
                        f"la cellule {key!r} de la ligne {index} doit être scalaire"
                    )
                if isinstance(value, float) and not math.isfinite(value):
                    raise ValueError(f"la cellule {key!r} de la ligne {index} n'est pas finie")


def validate_chart_spec(chart: Any) -> dict[str, Any]:
    """Validate a chart dict and return its JSON-safe representation."""
    if not isinstance(chart, dict):
        raise ChartSpecError("Spécification de graphique invalide : un objet JSON est attendu.")
    try:
        parsed = ChartSpec.model_validate(chart)
    except ValidationError as error:
        details = []
        for item in error.errors()[:3]:
            location = ".".join(str(part) for part in item.get("loc", ())) or "spec"
            details.append(f"{location}: {item.get('msg', 'invalide')}")
        raise ChartSpecError(
            "Spécification de graphique rejetée : " + "; ".join(details)
        ) from None
    return parsed.model_dump(exclude_none=True, exclude_unset=True)


def chart_spec_json_schema() -> dict[str, Any]:
    """JSON Schema of the versioned chart specification (for docs/tooling)."""
    schema = ChartSpec.model_json_schema()
    schema["title"] = f"OpenDataViz ChartSpec v{CHART_SPEC_VERSION}"
    return schema


__all__ = [
    "CHART_SPEC_VERSION",
    "ChartKind",
    "ChartPoint",
    "ChartSeries",
    "ChartSpec",
    "ChartSpecError",
    "ChartStatus",
    "BoxItem",
    "ChoroplethRegion",
    "HeatmapCell",
    "KpiItem",
    "SUPPORTED_KINDS",
    "TableColumn",
    "TreemapNode",
    "chart_spec_json_schema",
    "validate_chart_spec",
]
