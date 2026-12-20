"""Deterministic ambiguity detection over the semantic catalogue.

The LLM should not guess between two candidates ("Congo" = COG or COD,
"CO2" = per-capita or total tonnes). Before calling the model, the service
scans the question against the same phrase indexes the semantic layer uses
and, when a genuine ambiguity remains, asks the user to clarify.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

import duckdb

from semantic import load_catalog
from semantic.catalog import SemanticCatalog
from semantic.text import find_spans, mask_spans, normalize

BOTH_CUES = (
    "les deux",
    "tous les deux",
    "toutes les deux",
    "both",
    "both of them",
)


@dataclass(frozen=True)
class AmbiguousMention:
    kind: Literal["country", "indicator"]
    mention: str
    candidates: tuple[Any, ...]

    @property
    def labels(self) -> tuple[str, ...]:
        labels: list[str] = []
        for item in self.candidates:
            if self.kind == "country":
                labels.append(f"{item.name} ({item.iso3})")
            else:
                name = item.name or item.short_name
                labels.append(f"{name} ({item.code})")
        return tuple(labels)

    def as_prompt_item(self) -> dict[str, object]:
        return {
            "kind": self.kind,
            "mention": self.mention,
            "labels": list(self.labels),
        }


def _has_both_cue(norm: str) -> bool:
    padded = f" {norm} "
    return any(f" {cue} " in padded for cue in BOTH_CUES)


def _scan_index(
    norm: str,
    phrase_index: dict[str, tuple[Any, ...]],
    kind: Literal["country", "indicator"],
) -> list[AmbiguousMention]:
    working = norm
    mentions: list[AmbiguousMention] = []
    seen: set[str] = set()
    for phrase in sorted(phrase_index, key=lambda value: (-len(value), value)):
        spans = find_spans(working, phrase)
        if not spans:
            continue
        candidates = phrase_index[phrase]
        if len(candidates) > 1 and phrase not in seen:
            seen.add(phrase)
            mentions.append(
                AmbiguousMention(
                    kind=kind,
                    mention=phrase,
                    candidates=tuple(candidates),
                )
            )
        working = mask_spans(working, spans)
    return mentions


def find_ambiguous_mentions(
    conn: duckdb.DuckDBPyConnection,
    text: str | None,
    catalog: SemanticCatalog | None = None,
) -> list[AmbiguousMention]:
    """Return unresolved ambiguous country/indicator mentions in *text*.

    Mentions made deliberately plural ("les deux", "both") are not flagged:
    the user already resolved the ambiguity.
    """
    norm = normalize(text)
    if not norm or _has_both_cue(norm):
        return []
    catalog = catalog or load_catalog(conn)
    return [
        *_scan_index(norm, catalog.country_phrase_index, "country"),
        *_scan_index(norm, catalog.indicator_phrase_index, "indicator"),
    ]


__all__ = ["AmbiguousMention", "find_ambiguous_mentions"]
