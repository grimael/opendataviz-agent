"""Warehouse-derived semantic catalogue (indicators, countries, poles).

Everything in here is built from the existing DuckDB schema at runtime: the
catalogue never stores its own copy of indicator names or country rows, and it
does not add tables or columns. Curated FR/EN aliases from ``aliases.py`` are
attached only when their target exists in the current warehouse, so small test
fixtures keep working unchanged.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import duckdb

from pipeline.export import indicator_source

from .aliases import COUNTRY_ALIASES, INDICATOR_ALIASES
from .text import normalize

_CACHE: dict[tuple[str, int, int], "SemanticCatalog"] = {}
_CACHE_MAX = 8


@dataclass(frozen=True)
class IndicatorInfo:
    """One indicator as described by ``dim_indicator`` plus fact coverage."""

    code: str
    short_name: str
    name: str
    pole: str
    unit: str | None
    source: str
    years: tuple[int, ...]
    observations: int
    imputed: int

    @property
    def first_year(self) -> int | None:
        return self.years[0] if self.years else None

    @property
    def last_year(self) -> int | None:
        return self.years[-1] if self.years else None

    @property
    def imputation_rate(self) -> float | None:
        if not self.observations:
            return None
        return round(self.imputed / self.observations, 4)

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "short_name": self.short_name,
            "name": self.name,
            "pole": self.pole,
            "unit": self.unit,
            "source": self.source,
            "years": list(self.years),
            "first_year": self.first_year,
            "last_year": self.last_year,
            "observations": self.observations,
            "imputed": self.imputed,
            "imputation_rate": self.imputation_rate,
        }


@dataclass(frozen=True)
class CountryInfo:
    """One country as described by ``dim_country`` plus curated aliases."""

    iso3: str
    iso2: str
    name: str
    region: str | None
    income_level: str | None
    capital: str | None
    latitude: float | None
    longitude: float | None
    aliases: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "iso3": self.iso3,
            "iso2": self.iso2,
            "name": self.name,
            "region": self.region,
            "income_level": self.income_level,
            "capital": self.capital,
            "latitude": self.latitude,
            "longitude": self.longitude,
            "aliases": list(self.aliases),
        }


def _add_candidate(
    index: dict[str, tuple[Any, ...]],
    key: str,
    value: Any,
) -> None:
    if not key:
        return
    current = index.get(key)
    if current is None:
        index[key] = (value,)
    elif value not in current:
        index[key] = (*current, value)


class SemanticCatalog:
    """Lookup indexes over the current warehouse catalogue."""

    def __init__(
        self,
        indicators: list[IndicatorInfo],
        countries: list[CountryInfo],
    ) -> None:
        self.indicators = tuple(indicators)
        self.countries = tuple(countries)
        self.indicators_by_code = {item.code.upper(): item for item in self.indicators}
        self.indicators_by_short = {
            item.short_name.lower(): item for item in self.indicators
        }
        self.countries_by_iso3 = {item.iso3.upper(): item for item in self.countries}

        code_index: dict[str, IndicatorInfo] = {}
        short_index: dict[str, IndicatorInfo] = {}
        name_index: dict[str, tuple[IndicatorInfo, ...]] = {}
        alias_index: dict[str, tuple[IndicatorInfo, ...]] = {}
        phrase_index: dict[str, tuple[IndicatorInfo, ...]] = {}
        for item in self.indicators:
            code_key = normalize(item.code)
            short_key = normalize(item.short_name)
            name_key = normalize(item.name)
            if code_key:
                code_index.setdefault(code_key, item)
                _add_candidate(phrase_index, code_key, item)
            if short_key:
                short_index.setdefault(short_key, item)
                _add_candidate(phrase_index, short_key, item)
            _add_candidate(name_index, name_key, item)
            _add_candidate(phrase_index, name_key, item)
            for alias in INDICATOR_ALIASES.get(item.short_name, ()):
                alias_key = normalize(alias)
                if not alias_key:
                    continue
                _add_candidate(alias_index, alias_key, item)
                _add_candidate(phrase_index, alias_key, item)
        self.indicator_code_index = code_index
        self.indicator_short_index = short_index
        self.indicator_name_index = name_index
        self.indicator_alias_index = alias_index
        # Free-text scanning prefers the World Bank primary when a label is
        # shared with a secondary source; genuine ties (both World Bank, e.g.
        # "CO2") keep every candidate.
        for phrase, items in list(phrase_index.items()):
            if len(items) > 1:
                primary = tuple(
                    item for item in items if item.source == "worldbank"
                )
                if len(primary) == 1:
                    phrase_index[phrase] = primary
        self.indicator_phrase_index = phrase_index

        iso3_index: dict[str, CountryInfo] = {}
        iso2_index: dict[str, CountryInfo] = {}
        country_name_index: dict[str, tuple[CountryInfo, ...]] = {}
        country_alias_index: dict[str, tuple[CountryInfo, ...]] = {}
        country_phrase_index: dict[str, tuple[CountryInfo, ...]] = {}
        for item in self.countries:
            iso3_key = normalize(item.iso3)
            iso2_key = (item.iso2 or "").lower()
            name_key = normalize(item.name)
            if iso3_key:
                iso3_index.setdefault(iso3_key, item)
                _add_candidate(country_phrase_index, iso3_key, item)
            if iso2_key:
                iso2_index.setdefault(iso2_key, item)
            _add_candidate(country_name_index, name_key, item)
            _add_candidate(country_phrase_index, name_key, item)
            for alias in item.aliases:
                alias_key = normalize(alias)
                if not alias_key:
                    continue
                _add_candidate(country_alias_index, alias_key, item)
                _add_candidate(country_phrase_index, alias_key, item)
        self.country_iso3_index = iso3_index
        self.country_iso2_index = iso2_index
        self.country_name_index = country_name_index
        self.country_alias_index = country_alias_index
        self.country_phrase_index = country_phrase_index


def _db_identity(conn: duckdb.DuckDBPyConnection) -> tuple[str, int, int] | None:
    """Return a cache key for a file-backed database, or ``None`` for memory."""
    try:
        rows = conn.execute("PRAGMA database_list").fetchall()
    except duckdb.Error:
        return None
    for row in rows:
        if len(row) < 3 or not row[2]:
            continue
        path = Path(str(row[2]))
        try:
            resolved = path.resolve()
            stat = resolved.stat()
        except OSError:
            continue
        return (str(resolved), stat.st_mtime_ns, stat.st_size)
    return None


def clear_catalog_cache() -> None:
    """Drop cached catalogues (used by tests and after a warehouse refresh)."""
    _CACHE.clear()


def _build_catalog(conn: duckdb.DuckDBPyConnection) -> SemanticCatalog:
    indicator_rows = conn.execute(
        """
        SELECT di.indicator_code, di.short_name, di.indicator_name,
               di.category, di.unit, dd.year,
               COUNT(f.value) AS observations,
               COUNT(*) FILTER (
                   WHERE f.value IS NOT NULL AND COALESCE(f.is_imputed, FALSE)
               ) AS imputed
        FROM dim_indicator di
        LEFT JOIN fact_indicators f ON f.indicator_key = di.indicator_key
        LEFT JOIN dim_date dd ON dd.date_key = f.date_key
        GROUP BY di.indicator_code, di.short_name, di.indicator_name,
                 di.category, di.unit, dd.year
        ORDER BY di.category, di.short_name, dd.year
        """
    ).fetchall()

    stats: dict[tuple[str, str], dict[str, Any]] = {}
    for code, short, name, pole, unit, year, observations, imputed in indicator_rows:
        key = (str(code), str(short))
        entry = stats.get(key)
        if entry is None:
            entry = {
                "code": str(code),
                "short_name": str(short),
                "name": name or "",
                "pole": pole or "",
                "unit": unit,
                "years": set(),
                "observations": 0,
                "imputed": 0,
            }
            stats[key] = entry
        if year is not None:
            entry["years"].add(int(year))
        entry["observations"] += int(observations or 0)
        entry["imputed"] += int(imputed or 0)

    indicators = [
        IndicatorInfo(
            code=entry["code"],
            short_name=entry["short_name"],
            name=str(entry["name"]),
            pole=str(entry["pole"]),
            unit=entry["unit"],
            source=indicator_source(entry["code"]),
            years=tuple(sorted(entry["years"])),
            observations=entry["observations"],
            imputed=entry["imputed"],
        )
        for entry in stats.values()
    ]

    country_rows = conn.execute(
        """
        SELECT iso3_code, iso2_code, country_name, region, income_level,
               capital_city, latitude, longitude
        FROM dim_country
        ORDER BY iso3_code
        """
    ).fetchall()
    countries = [
        CountryInfo(
            iso3=str(row[0]).upper(),
            iso2=str(row[1] or "").upper(),
            name=str(row[2] or ""),
            region=row[3],
            income_level=row[4],
            capital=row[5],
            latitude=row[6],
            longitude=row[7],
            aliases=tuple(COUNTRY_ALIASES.get(str(row[0]).upper(), ())),
        )
        for row in country_rows
    ]
    return SemanticCatalog(indicators, countries)


def load_catalog(conn: duckdb.DuckDBPyConnection) -> SemanticCatalog:
    """Load the semantic catalogue, caching it per warehouse file version."""
    identity = _db_identity(conn)
    if identity is not None:
        cached = _CACHE.get(identity)
        if cached is not None:
            return cached
    catalog = _build_catalog(conn)
    if identity is not None:
        if len(_CACHE) >= _CACHE_MAX:
            _CACHE.pop(next(iter(_CACHE)))
        _CACHE[identity] = catalog
    return catalog
