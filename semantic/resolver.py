"""Entity resolution over the semantic catalogue.

Public helpers are shared by the agent tools and the deterministic copilot:

* ``resolve_indicator`` / ``resolve_country`` resolve a designation and return
  every candidate when it is ambiguous instead of silently picking a match;
* ``find_indicators`` / ``find_countries`` scan a free-text question using
  whole-token, longest-phrase-first matching (so ``Niger`` never matches
  inside ``Nigeria`` and ``Congo`` returns both Congos);
* ``resolve_poles`` maps FR/EN pole labels to canonical ``POLES`` names;
* ``indicator_metadata`` exposes the catalogue metadata for an indicator.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, TypeVar

import duckdb

from pipeline.config import POLES

from .aliases import POLE_ALIASES
from .catalog import CountryInfo, IndicatorInfo, SemanticCatalog, load_catalog
from .text import clean_input, find_spans, mask_spans, normalize

T = TypeVar("T")


@dataclass(frozen=True)
class IndicatorResolution:
    query: str
    status: str  # "matched" | "ambiguous" | "not_found"
    candidates: tuple[IndicatorInfo, ...] = ()
    matched_on: str | None = None

    @property
    def best(self) -> IndicatorInfo | None:
        return self.candidates[0] if self.status == "matched" else None

    @property
    def is_ambiguous(self) -> bool:
        return self.status == "ambiguous"


@dataclass(frozen=True)
class CountryResolution:
    query: str
    status: str  # "matched" | "ambiguous" | "not_found"
    candidates: tuple[CountryInfo, ...] = ()
    matched_on: str | None = None

    @property
    def best(self) -> CountryInfo | None:
        return self.candidates[0] if self.status == "matched" else None

    @property
    def is_ambiguous(self) -> bool:
        return self.status == "ambiguous"


def _item_key(item: Any) -> Any:
    for attribute in ("iso3", "short_name"):
        value = getattr(item, attribute, None)
        if value:
            return value
    return item


def _status(candidates: tuple[Any, ...]) -> str:
    if not candidates:
        return "not_found"
    return "matched" if len(candidates) == 1 else "ambiguous"


def _resolution(
    cls: type[IndicatorResolution] | type[CountryResolution],
    query: str,
    candidates: tuple[Any, ...],
    matched_on: str | None,
) -> Any:
    return cls(
        query=query,
        status=_status(candidates),
        candidates=tuple(candidates),
        matched_on=matched_on,
    )


def _scan_phrases(
    normalized_text: str,
    phrase_index: dict[str, tuple[T, ...]],
) -> list[tuple[int, T]]:
    """Return ``(start, item)`` matches ordered by first appearance.

    Phrases are tried longest first and matched spans are masked before shorter
    phrases run, so a specific label (``PIB par habitant``) hides a generic one
    (``PIB``) it contains. Whole-token boundaries are enforced by ``find_spans``.
    """
    if not normalized_text or not phrase_index:
        return []
    working = normalized_text
    found: list[tuple[int, int, T]] = []
    for phrase in sorted(phrase_index, key=lambda value: (-len(value), value)):
        spans = find_spans(working, phrase)
        if not spans:
            continue
        for start, end in spans:
            for item in phrase_index[phrase]:
                found.append((start, end, item))
        working = mask_spans(working, spans)

    earliest: dict[Any, tuple[int, int, T]] = {}
    for start, end, item in found:
        key = _item_key(item)
        current = earliest.get(key)
        if (
            current is None
            or start < current[0]
            or (start == current[0] and end > current[1])
        ):
            earliest[key] = (start, end, item)
    ordered = sorted(
        earliest.values(),
        key=lambda entry: (entry[0], -entry[1], str(_item_key(entry[2]))),
    )
    return [(start, item) for start, _, item in ordered]


def _unique_in_order(items: list[T]) -> tuple[T, ...]:
    seen: set[Any] = set()
    unique: list[T] = []
    for item in items:
        key = _item_key(item)
        if key in seen:
            continue
        seen.add(key)
        unique.append(item)
    return tuple(unique)


def resolve_indicator(
    conn: duckdb.DuckDBPyConnection,
    text: str | None,
    catalog: SemanticCatalog | None = None,
) -> IndicatorResolution:
    """Resolve an indicator code, short name, official name or FR/EN alias."""
    catalog = catalog or load_catalog(conn)
    raw = clean_input(text)
    norm = normalize(raw)
    if not norm:
        return IndicatorResolution(query=raw, status="not_found")

    info = catalog.indicator_code_index.get(norm)
    if info is not None:
        return _resolution(IndicatorResolution, raw, (info,), "code")
    info = catalog.indicator_short_index.get(norm)
    if info is not None:
        return _resolution(IndicatorResolution, raw, (info,), "short_name")
    # Official names and aliases are one label namespace: the same wording can
    # be an alias of a primary indicator and the official label of a secondary
    # one ("unemployment rate"). Collisions resolve to the World Bank primary
    # when there is exactly one; otherwise (for example "CO2") they stay
    # ambiguous with every candidate.
    name_candidates = catalog.indicator_name_index.get(norm, ())
    alias_candidates = catalog.indicator_alias_index.get(norm, ())
    combined = _unique_in_order([*name_candidates, *alias_candidates])
    if combined:
        if len(combined) > 1:
            primary = tuple(item for item in combined if item.source == "worldbank")
            if len(primary) == 1:
                matched_on = (
                    "name" if primary[0] in name_candidates else "alias"
                )
                return _resolution(IndicatorResolution, raw, primary, matched_on)
            matched_on = "label"
        elif alias_candidates and not name_candidates:
            matched_on = "alias"
        else:
            matched_on = "name"
        return _resolution(IndicatorResolution, raw, combined, matched_on)

    scanned = _unique_in_order(
        [item for _, item in _scan_phrases(norm, catalog.indicator_phrase_index)]
    )
    return _resolution(IndicatorResolution, raw, scanned, "phrase" if scanned else None)


def resolve_country(
    conn: duckdb.DuckDBPyConnection,
    text: str | None,
    catalog: SemanticCatalog | None = None,
) -> CountryResolution:
    """Resolve ISO3, ISO2, official name or FR/EN alias to a country."""
    catalog = catalog or load_catalog(conn)
    raw = clean_input(text)
    norm = normalize(raw)
    if not norm:
        return CountryResolution(query=raw, status="not_found")

    info = catalog.country_iso3_index.get(norm)
    if info is not None:
        return _resolution(CountryResolution, raw, (info,), "iso3")
    info = catalog.country_iso2_index.get(norm)
    if info is not None:
        return _resolution(CountryResolution, raw, (info,), "iso2")
    candidates = catalog.country_name_index.get(norm)
    if candidates:
        return _resolution(CountryResolution, raw, candidates, "name")
    candidates = catalog.country_alias_index.get(norm)
    if candidates:
        return _resolution(CountryResolution, raw, candidates, "alias")

    scanned = _unique_in_order(
        [item for _, item in _scan_phrases(norm, catalog.country_phrase_index)]
    )
    return _resolution(CountryResolution, raw, scanned, "phrase" if scanned else None)


def find_indicators(
    conn: duckdb.DuckDBPyConnection,
    text: str | None,
    catalog: SemanticCatalog | None = None,
) -> list[IndicatorInfo]:
    """Scan free text for indicator mentions (longest match wins)."""
    norm = normalize(text)
    if not norm:
        return []
    catalog = catalog or load_catalog(conn)
    return [item for _, item in _scan_phrases(norm, catalog.indicator_phrase_index)]


def find_countries(
    conn: duckdb.DuckDBPyConnection,
    text: str | None,
    catalog: SemanticCatalog | None = None,
) -> list[CountryInfo]:
    """Scan free text for country mentions, ordered by appearance.

    Ambiguous aliases (for example ``Congo``) yield every matching country.
    """
    norm = normalize(text)
    if not norm:
        return []
    catalog = catalog or load_catalog(conn)
    return [item for _, item in _scan_phrases(norm, catalog.country_phrase_index)]


def resolve_poles(text: str | None) -> list[str]:
    """Return canonical ``POLES`` names mentioned in *text*, in order."""
    norm = normalize(text)
    if not norm:
        return []
    return [pole for _, pole in _scan_phrases(norm, _POLE_PHRASE_INDEX)]


def indicator_metadata(
    conn: duckdb.DuckDBPyConnection,
    indicator: str | IndicatorInfo,
    catalog: SemanticCatalog | None = None,
) -> dict[str, Any] | None:
    """Return catalogue metadata for an unambiguous indicator, else ``None``."""
    if isinstance(indicator, IndicatorInfo):
        return indicator.to_dict()
    catalog = catalog or load_catalog(conn)
    resolution = resolve_indicator(conn, indicator, catalog)
    if resolution.status != "matched" or resolution.best is None:
        return None
    return resolution.best.to_dict()


def _build_pole_phrase_index() -> dict[str, tuple[str, ...]]:
    index: dict[str, tuple[str, ...]] = {}
    for pole in POLES:
        labels = (pole, *POLE_ALIASES.get(pole, ()))
        for label in labels:
            key = normalize(label)
            if not key:
                continue
            current = index.get(key, ())
            if pole not in current:
                index[key] = (*current, pole)
    return index


_POLE_PHRASE_INDEX = _build_pole_phrase_index()
