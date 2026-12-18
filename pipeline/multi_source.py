"""Bridge module: syncs the 9 multi-source connectors (IMF, UNICEF, ILOSTAT, FAOSTAT, WHO, ITU, UNESCO, Comtrade, AfDB) into the main DuckDB warehouse."""

from __future__ import annotations

import logging
from typing import Any

import pyarrow as pa

from .config import (
    PUBLISHED_SECONDARY_INDICATORS,
    secondary_short_name,
)
from .load import get_connection

logger = logging.getLogger("opendataviz.multi_source")

# Mapping from source key to default dashboard pole category
_SOURCE_POLE_MAP: dict[str, str] = {
    "imf": "Economy",
    "comtrade": "Economy",
    "ilostat": "Economy",
    "unicef": "Health",
    "who": "Health",
    "faostat": "Health",
    "unesco": "Education",
    "itu": "Infrastructure",
    "afdb": "Infrastructure",
}


def _collect_source_rows() -> list[dict[str, Any]]:
    """Invoke each secondary source resource safely and collect normalized rows."""
    all_rows: list[dict[str, Any]] = []

    try:
        from ingest.sources.imf_weo import imf_weo_resource
        from ingest.sources.unicef import unicef_observations_resource
        from ingest.sources.ilostat import ilostat_observations_resource
        from ingest.sources.faostat import faostat_observations_resource
        from ingest.sources.who import who_observations_resource
        from ingest.sources.itu import itu_observations_resource
        from ingest.sources.unesco import unesco_observations_resource
        from ingest.sources.comtrade import comtrade_observations_resource
        from ingest.sources.afdb import afdb_observations_resource
    except ImportError as exc:
        raise RuntimeError(f"Could not import ingest sources: {exc}") from exc

    extractors = [
        ("imf", lambda: imf_weo_resource(start_year=2000, end_year=2026)),
        ("unicef", unicef_observations_resource),
        ("ilostat", ilostat_observations_resource),
        ("faostat", faostat_observations_resource),
        ("who", who_observations_resource),
        ("itu", itu_observations_resource),
        ("unesco", unesco_observations_resource),
        ("comtrade", comtrade_observations_resource),
        ("afdb", afdb_observations_resource),
    ]

    failures: list[tuple[str, Exception]] = []
    seen: dict[str, set[str]] = {name: set() for name, _ in extractors}
    for name, fn in extractors:
        try:
            count = 0
            for item in fn():
                if isinstance(item, list):
                    all_rows.extend(item)
                    count += len(item)
                    if name in seen:
                        seen[name].update(
                            secondary_short_name(row["source"], row["indicator_code"])
                            for row in item
                            if row.get("source") and row.get("indicator_code")
                        )
                elif isinstance(item, dict):
                    all_rows.append(item)
                    count += 1
                    if name in seen and item.get("source") and item.get("indicator_code"):
                        seen[name].add(
                            secondary_short_name(item["source"], item["indicator_code"])
                        )
            logger.info("Multi-source [%s]: collected %d rows", name, count)
        except Exception as exc:
            logger.warning("Multi-source [%s] failed: %s", name, exc)
            failures.append((name, exc))

    # A connector can "succeed" with fewer rows than its published contract
    # (empty API response, partial page, silently skipped indicator). Treat
    # missing expected indicators as a failure before touching the warehouse.
    missing: list[str] = []
    for source, codes in PUBLISHED_SECONDARY_INDICATORS.items():
        for code in codes:
            short = secondary_short_name(source, code)
            if short not in seen.get(source, set()):
                missing.append(short)

    if failures or missing:
        details = []
        if failures:
            details.append(
                f"failed sources: "
                + "; ".join(f"{name}: {exc}" for name, exc in failures)
            )
        if missing:
            details.append(
                f"missing indicators ({len(missing)}): " + ", ".join(sorted(missing))
            )
        raise RuntimeError(
            "Multi-source extraction incomplete: " + " | ".join(details)
        )

    return all_rows


def sync_multi_sources_to_duckdb() -> int:
    """Sync secondary sources into dim_indicator and fact_indicators in DuckDB.

    Returns the number of facts upserted.
    """
    rows = _collect_source_rows()
    if not rows:
        logger.info("Multi-source sync: 0 rows collected.")
        return 0

    conn = get_connection()
    try:
        conn.begin()
        country_map = dict(
            conn.execute("SELECT iso3_code, country_key FROM dim_country").fetchall()
        )
        existing_indicators = dict(
            conn.execute("SELECT indicator_code, indicator_key FROM dim_indicator").fetchall()
        )
        max_ind_key = conn.execute(
            "SELECT COALESCE(MAX(indicator_key), 0) FROM dim_indicator"
        ).fetchone()[0]
        existing_dates = set(
            r[0] for r in conn.execute("SELECT date_key FROM dim_date").fetchall()
        )

        # Register new indicators
        seen_indicators = set()
        for row in rows:
            code = f"{row['source'].upper()}_{row['indicator_code']}"
            if code in seen_indicators:
                continue
            seen_indicators.add(code)
            if code not in existing_indicators:
                max_ind_key += 1
                short_name = code.lower()
                category = _SOURCE_POLE_MAP.get(row["source"], "Economy")
                conn.execute(
                    """
                    INSERT INTO dim_indicator (indicator_key, indicator_code, indicator_name, category, unit, short_name)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    [max_ind_key, code, row["indicator_name"], category, row["unit"], short_name],
                )
                existing_indicators[code] = max_ind_key
            else:
                conn.execute(
                    "UPDATE dim_indicator SET indicator_name = ?, unit = ? WHERE indicator_code = ?",
                    [row["indicator_name"], row["unit"], code],
                )

        # Upsert facts
        facts = {}
        for row in rows:
            c_key = country_map.get(row["country_iso3"])
            code = f"{row['source'].upper()}_{row['indicator_code']}"
            i_key = existing_indicators.get(code)
            year = int(row["year"])
            val = row.get("value")
            if c_key is None or i_key is None or val is None:
                continue

            if year not in existing_dates:
                decade = f"{(year // 10) * 10}s"
                conn.execute(
                    "INSERT OR IGNORE INTO dim_date (date_key, year, decade, is_recent) VALUES (?, ?, ?, ?)",
                    [year, year, decade, year >= 2020],
                )
                existing_dates.add(year)

            facts[c_key, i_key, year] = {
                "country_key": c_key,
                "indicator_key": i_key,
                "date_key": year,
                "value": float(val),
                "is_imputed": bool(row.get("is_forecast", False)),
                "imputation_method": row["source"],
            }

        if facts:
            conn.register("staged_secondary_facts", pa.Table.from_pylist(list(facts.values())))
            conn.execute("""
                INSERT OR REPLACE INTO fact_indicators
                (country_key, indicator_key, date_key, value, yoy_change, is_imputed, imputation_method)
                SELECT country_key, indicator_key, date_key, value, NULL, is_imputed, imputation_method
                FROM staged_secondary_facts
            """)

        conn.commit()
        logger.info("Multi-source sync complete: %d facts upserted into DuckDB.", len(facts))
        return len(facts)
    finally:
        conn.close()
