"""Validated conversational mutations of a chart specification.

The model never rewrites a chart spec directly. It emits a short user-style
modification instruction (``"ajoute le Ghana"``, ``"en histogramme"``,
``"en milliards"``) which is parsed deterministically here; the resulting
candidate spec is always re-validated by :func:`visualization.spec.validate_chart_spec`.
Actions that need fresh warehouse data (adding/removing a country) delegate to
an injected ``rebuild(spec, action) -> dict`` callback.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from typing import Any

from .spec import ChartSpecError, validate_chart_spec

Rebuild = Callable[[dict[str, Any], dict[str, Any]], Mapping[str, Any]]


class MutationError(ValueError):
    """Raised when a modification cannot be parsed or applied safely."""


_KIND_PATTERNS: tuple[tuple[re.Pattern[str], str, str | None], ...] = (
    (re.compile(r"\b(?:barres?\s+horizontales?|horizontal\s+bars?)\b"), "bar", "horizontal"),
    (re.compile(r"\b(?:carte\s+de\s+chaleur|heatmap|matrice)\b"), "heatmap", None),
    (re.compile(r"\b(?:choropl[eè]the|choropleth)\b"), "choropleth", None),
    (
        re.compile(
            r"\b(?:camembert|diagramme\s+circulaire|pie\s*chart|donut|doughnut|\bpie\b)\b"
        ),
        "pie",
        None,
    ),
    (
        re.compile(
            r"\b(?:bo[iî]tes?\s+[àa]\s+moustaches?|boites?\s+a\s+moustaches?|"
            r"box\s*-?\s*plot|boxplot|moustaches?)\b"
        ),
        "box",
        None,
    ),
    (re.compile(r"\b(?:histogrammes?|histogram)\b"), "histogram", None),
    (re.compile(r"\b(?:barres?|bar\s*chart|\bbars?\b)\b"), "bar", "vertical"),
    (re.compile(r"\b(?:empil[eé]e?s?|stacked(?:\s+bar)?)\b"), "stacked_bar", None),
    (re.compile(r"\b(?:courbe|ligne|line\s*chart|\bline\b)\b"), "line", None),
    (re.compile(r"\b(?:aire|area\s*chart|\barea\b)\b"), "area", None),
    (re.compile(r"\b(?:nuage\s+de\s+points|scatter(?:\s+plot)?)\b"), "scatter", None),
    (re.compile(r"\b(?:bulles?|bubble(?:\s+chart)?)\b"), "bubble", None),
    (re.compile(r"\b(?:treemap|arborescence)\b"), "treemap", None),
    (re.compile(r"\b(?:radar|toile)\b"), "radar", None),
    (re.compile(r"\b(?:carte|map|choropl[eè]the)\b"), "choropleth", None),
    (re.compile(r"\b(?:kpi|indicateurs?\s+cl[eé]s?|key\s+figures?)\b"), "kpi", None),
    (re.compile(r"\b(?:tableau|table)\b"), "table", None),
)

_SCALE_PATTERNS: tuple[tuple[re.Pattern[str], float, str, str], ...] = (
    (re.compile(r"\b(?:milliards?|billions?|bn)\b"), 1_000_000_000.0, "milliards", "billions"),
    (re.compile(r"\b(?:millions?|mn|m)\b"), 1_000_000.0, "millions", "millions"),
    (re.compile(r"\b(?:milliers?|thousands?|k)\b"), 1_000.0, "milliers", "thousands"),
)

_ADD_RE = re.compile(
    r"^\s*(?:ajoute[rz]?|ajouter|ajoute|add|inclure|include|with|avec|\+)\s+(.+)$",
    re.IGNORECASE,
)
_REMOVE_RE = re.compile(
    r"^\s*(?:retire[rz]?|retirer|enl[eè]ve[rz]?|enlever|supprime[rz]?|supprimer|remove|drop|without|sans)\s+(.+)$",
    re.IGNORECASE,
)
_TRAILING_NOISE = re.compile(
    r"(?:\s+(?:au\s+graphique|du\s+graphique|dans\s+le\s+graphique|to\s+the\s+chart|from\s+the\s+chart|please|s['’]il\s+te\s+pla[iî]t|stp|svp))+\s*$",
    re.IGNORECASE,
)
_SCALE_CLAUSE = re.compile(
    r"\s+(?:en|in|to|vers)\s+(?:milliards?|billions?|millions?|milliers?|thousands?)\s*$",
    re.IGNORECASE,
)
_COUNTRY_ARTICLE = re.compile(r"^(?:le|la|les|l['’]|the)\s+", re.IGNORECASE)


def _clean_country(text: str) -> str:
    value = text.strip()
    value = _TRAILING_NOISE.sub("", value).strip()
    value = _SCALE_CLAUSE.sub("", value).strip()
    value = _COUNTRY_ARTICLE.sub("", value).strip()
    value = value.strip(" .,!?;:\"'«»")
    return value


def _find_kind(text: str) -> tuple[str, str | None] | None:
    for pattern, kind, orientation in _KIND_PATTERNS:
        if pattern.search(text):
            return kind, orientation
    return None


def _find_scale(text: str) -> tuple[float, str, str] | None:
    for pattern, factor, fr_label, en_label in _SCALE_PATTERNS:
        if pattern.search(text):
            return factor, fr_label, en_label
    return None


def parse_mutation(instruction: str) -> list[dict[str, Any]]:
    """Parse a bilingual modification instruction into deterministic actions."""
    if not isinstance(instruction, str) or not instruction.strip():
        raise MutationError("Instruction de modification vide.")
    text = instruction.strip()
    lowered = text.lower()
    actions: list[dict[str, Any]] = []

    add_match = _ADD_RE.match(text)
    remove_match = _REMOVE_RE.match(text)
    if add_match:
        country = _clean_country(add_match.group(1))
        if not country:
            raise MutationError("Aucun pays précisé pour l'ajout.")
        actions.append({"action": "add_country", "country": country})
    elif remove_match:
        country = _clean_country(remove_match.group(1))
        if not country:
            raise MutationError("Aucun pays précisé pour le retrait.")
        actions.append({"action": "remove_country", "country": country})

    found_kind = _find_kind(lowered)
    if found_kind:
        kind, orientation = found_kind
        actions.append({"action": "set_kind", "kind": kind, "orientation": orientation})
    elif re.search(r"\b(?:horizontal(?:ement)?|en\s+barres\s+horizontales)\b", lowered):
        if not actions:
            raise MutationError("Précisez le type de graphique à orienter à l'horizontal.")

    found_scale = _find_scale(lowered)
    if found_scale:
        factor, fr_label, en_label = found_scale
        actions.append(
            {
                "action": "scale",
                "factor": factor,
                "fr_label": fr_label,
                "en_label": en_label,
            }
        )

    if re.search(r"\b(?:ordre\s+croissant|tri\s+croissant|ascending|sort\s+asc|asc)\b", lowered):
        actions.append({"action": "set_order", "order": "asc"})
    elif re.search(r"\b(?:ordre\s+d[eé]croissant|tri\s+d[eé]croissant|descending|sort\s+desc|desc)\b", lowered):
        actions.append({"action": "set_order", "order": "desc"})

    if not actions:
        raise MutationError(
            "Modification non reconnue. Exemples : « ajoute le Ghana », "
            "« en histogramme », « en barres horizontales », « en milliards »."
        )
    return actions


def _scaled_unit(unit: str | None, factor: float, fr_label: str, en_label: str, locale: str | None) -> str:
    prefix = fr_label if locale == "fr" else en_label
    if not unit:
        return prefix
    if locale == "fr":
        return f"{prefix} {unit}"
    return f"{unit} ({prefix})"


def _scale_spec(spec: dict[str, Any], action: dict[str, Any]) -> dict[str, Any]:
    factor = float(action["factor"])
    if factor <= 0:
        raise MutationError("Facteur d'échelle invalide.")
    kind = spec.get("kind")
    divisor = factor
    locale = spec.get("locale") or "fr"
    unit_key: str | None = None
    current_unit = spec.get(
        "unit" if kind in {"line", "area", "bar", "stacked_bar", "radar", "pie"} else "y_unit"
    )
    if isinstance(current_unit, str) and current_unit.strip() == "%":
        raise MutationError(
            "La mise à l'échelle n'est pas pertinente pour des valeurs en pourcentage."
        )

    if kind in {"line", "area", "bar", "stacked_bar", "radar", "pie"}:
        series = [dict(item) for item in spec.get("series", [])]
        for item in series:
            item["data"] = [
                None if value is None else round(value / divisor, 12)
                for value in item.get("data", [])
            ]
        spec["series"] = series
        unit_key = "unit"
    elif kind in {"scatter", "bubble"}:
        points = [dict(item) for item in spec.get("points", [])]
        for point in points:
            if point.get("y") is not None:
                point["y"] = round(point["y"] / divisor, 12)
        spec["points"] = points
        unit_key = "y_unit"
    else:
        raise MutationError(
            f"La mise à l'échelle n'est pas prise en charge pour le type {kind!r}."
        )

    current_unit = spec.get(unit_key)
    spec[unit_key] = _scaled_unit(
        current_unit,
        factor,
        action["fr_label"],
        action["en_label"],
        locale,
    )
    previous = spec.get("value_scale")
    spec["value_scale"] = float(previous or 1) * factor
    return spec


def _apply_kind(spec: dict[str, Any], action: dict[str, Any]) -> dict[str, Any]:
    kind = action["kind"]
    previous = spec.get("kind")
    if kind == "box" and previous != "box":
        raise MutationError(
            "Le passage en boîte à moustache nécessite de régénérer le graphique "
            "avec make_chart (kind='box') : les statistiques de distribution ne "
            "peuvent pas être déduites d'un graphique agrégé."
        )
    if kind == "pie" and previous != "pie" and len(spec.get("series") or []) > 1:
        raise MutationError(
            "Un camembert n'accepte qu'une seule série : régénère le graphique avec "
            "make_chart (kind='pie') pour un pays ou un indicateur précis."
        )
    spec["kind"] = kind
    orientation = action.get("orientation")
    if orientation is not None:
        spec["orientation"] = orientation
    elif "orientation" in spec and kind not in {"bar", "stacked_bar"}:
        spec.pop("orientation", None)
    return spec


def _apply_order(spec: dict[str, Any], action: dict[str, Any]) -> dict[str, Any]:
    if spec.get("kind") not in {"bar", "stacked_bar"}:
        raise MutationError("Le tri n'est pris en charge que pour les graphiques en barres.")
    labels = list(spec.get("labels", []))
    series = [dict(item) for item in spec.get("series", [])]
    if not labels or not series:
        raise MutationError("Aucune donnée à trier.")
    reverse = action["order"] == "desc"

    def key(index: int) -> float:
        if spec.get("kind") == "stacked_bar":
            total = 0.0
            for item in series:
                value = item["data"][index]
                if value is not None:
                    total += float(value)
            return total
        value = series[0]["data"][index]
        return float("-inf") if value is None else float(value)

    order = sorted(range(len(labels)), key=key, reverse=reverse)
    spec["labels"] = [labels[index] for index in order]
    for item in series:
        item["data"] = [item["data"][index] for index in order]
    spec["series"] = series
    spec["order"] = action["order"]
    return spec


def apply_action(
    spec: Mapping[str, Any],
    action: Mapping[str, Any],
    *,
    rebuild: Rebuild | None = None,
) -> dict[str, Any]:
    """Apply one parsed action to a copy of *spec* and re-validate it."""
    try:
        current = validate_chart_spec(dict(spec))
    except (ChartSpecError, TypeError) as exc:
        raise MutationError(f"Spécification de départ invalide : {exc}") from None
    candidate = dict(current)
    name = action.get("action")

    if name in {"add_country", "remove_country"}:
        if rebuild is None:
            raise MutationError(
                "Cette modification nécessite un accès aux données du warehouse."
            )
        try:
            rebuilt = rebuild(candidate, dict(action))
        except MutationError:
            raise
        except (ChartSpecError, ValueError) as exc:
            raise MutationError(str(exc)) from None
        if not isinstance(rebuilt, Mapping):
            raise MutationError("La reconstruction du graphique a échoué.")
        candidate = dict(rebuilt)
    elif name == "set_kind":
        candidate = _apply_kind(candidate, action)
    elif name == "scale":
        candidate = _scale_spec(candidate, action)
    elif name == "set_order":
        candidate = _apply_order(candidate, action)
    else:
        raise MutationError(f"Action de modification inconnue : {name!r}.")

    try:
        return validate_chart_spec(candidate)
    except ChartSpecError as exc:
        raise MutationError(f"Graphique modifié refusé : {exc}") from None


def mutate_chart_spec(
    spec: Mapping[str, Any],
    instruction: str,
    *,
    rebuild: Rebuild | None = None,
) -> dict[str, Any]:
    """Parse *instruction* and apply all of its actions to *spec*."""
    actions = parse_mutation(instruction)
    current: dict[str, Any] = dict(spec)
    for action in actions:
        current = apply_action(current, action, rebuild=rebuild)
    return current


__all__ = [
    "MutationError",
    "Rebuild",
    "apply_action",
    "mutate_chart_spec",
    "parse_mutation",
]
