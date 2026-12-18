"""Export DuckDB data to JSON files for the static dashboard."""

import json
import duckdb
import logging
from typing import Any

from .config import (
    DB_PATH, DASHBOARD_DATA_DIR, INDICATORS, AFRICAN_COUNTRIES, POLES,
    expected_published_short_names,
)

logger = logging.getLogger(__name__)


def indicator_source(code: str) -> str:
    """Return the provider key used by the published indicator catalogue."""
    return "worldbank" if code in INDICATORS else code.split("_", 1)[0].lower()


def _ensure_catalog_complete(conn: duckdb.DuckDBPyConnection) -> None:
    """Abort before writing JSON when any expected indicator has no data.

    Extraction already fails on source errors, but this last guard protects
    against silent empty responses, import drift or manual ``export`` runs on a
    partial warehouse. The workflow only publishes after this function passes,
    so the live dataset is never replaced by an incomplete one.
    """
    present = {
        row[0]
        for row in conn.execute(
            """
            SELECT DISTINCT di.short_name
            FROM dim_indicator di
            WHERE EXISTS (
                SELECT 1 FROM fact_indicators f
                WHERE f.indicator_key = di.indicator_key AND f.value IS NOT NULL
            )
            """
        ).fetchall()
    }
    missing = sorted(expected_published_short_names() - present)
    if missing:
        raise RuntimeError(
            f"Refusing to export incomplete dataset: {len(missing)} expected "
            f"indicator(s) missing from warehouse: {', '.join(missing)}"
        )


def export_all() -> None:
    """Export all dashboard data files."""
    conn = duckdb.connect(str(DB_PATH), read_only=True)
    try:
        _ensure_catalog_complete(conn)
        _export_indicators_meta(conn)
        _export_country_profiles(conn)
        _export_rankings(conn)
        _export_summary_stats(conn)
        _export_projections(conn)
        logger.info("All dashboard data exported successfully")
    finally:
        conn.close()


def _export_indicators_meta(conn: duckdb.DuckDBPyConnection) -> None:
    """Export indicator catalog grouped by pole — lets the dashboard build
    dropdowns/optgroups dynamically instead of hardcoding indicator lists in
    HTML (which is how the map/compare/rankings selectors ended up only
    covering 9 of the original 10 indicators before this catalog existed)."""
    grouped: dict[str, list[dict]] = {pole: [] for pole in POLES}
    rows = conn.execute("""
        SELECT di.indicator_code, di.short_name, di.indicator_name, di.unit, di.category
        FROM dim_indicator di
        WHERE EXISTS (
            SELECT 1 FROM fact_indicators f
            WHERE f.indicator_key = di.indicator_key AND f.value IS NOT NULL
        )
    """).fetchall()
    for code, short_name, name, unit, category in rows:
        grouped[category].append({
            "code": code,
            "short_name": short_name,
            "name": name,
            "unit": unit,
            "source": indicator_source(code),
        })
    for pole in grouped:
        grouped[pole].sort(key=lambda i: i["name"])

    path = DASHBOARD_DATA_DIR / "indicators.json"
    with open(path, "w") as f:
        json.dump(grouped, f, indent=2)
    logger.info("Exported indicator catalog (%d indicators, %d poles)", len(rows), len(POLES))


def export_quality_report(report: dict) -> None:
    """Write a compact quality report without country-level detail."""

    def without_country_details(value: Any) -> Any:
        """Return a copy with every by_country field removed."""
        if isinstance(value, dict):
            return {
                key: without_country_details(child)
                for key, child in value.items()
                if key != "by_country"
            }
        if isinstance(value, list):
            return [
                without_country_details(child)
                for child in value
            ]
        return value

    exported_report = without_country_details(report)
    path = DASHBOARD_DATA_DIR / "quality_report.json"
    with open(path, "w") as f:
        json.dump(exported_report, f, indent=2, default=str)
    logger.info(f"Quality report exported to {path}")

def _export_country_profiles(conn: duckdb.DuckDBPyConnection) -> None:
    """Export comprehensive country profiles with latest values and trends."""
    profiles: dict[str, dict] = {}
    
    # Get country metadata
    countries = conn.execute("""
        SELECT iso3_code, country_name, region, income_level, capital_city, latitude, longitude
        FROM dim_country
    """).fetchall()
    
    for iso3, name, region, income, capital, lat, lng in countries:
        profiles[iso3] = {
            "name": name,
            "iso3": iso3,
            "iso2": AFRICAN_COUNTRIES.get(iso3, {}).get("iso2", ""),
            "region": region,
            "income_level": income or "Unknown",
            "capital_city": capital or "",
            "lat": lat or 0,
            "lng": lng or 0,
            "latest": {},
            "latest_is_imputed": {},
            "trends": {},
        }
    
    # Get all indicator data grouped by country
    data = conn.execute("""
        SELECT
            dc.iso3_code,
            di.short_name,
            di.indicator_code,
            dd.year,
            f.value,
            f.yoy_change,
            f.is_imputed
        FROM fact_indicators f
        JOIN dim_country dc ON f.country_key = dc.country_key
        JOIN dim_indicator di ON f.indicator_key = di.indicator_key
        JOIN dim_date dd ON f.date_key = dd.date_key
        ORDER BY dc.iso3_code, di.short_name, dd.year
    """).fetchall()

    for iso3, short_name, ind_code, year, value, yoy, is_imputed in data:
        if iso3 not in profiles:
            continue

        # Build trends
        if short_name not in profiles[iso3]["trends"]:
            profiles[iso3]["trends"][short_name] = []
        if value is not None:
            profiles[iso3]["trends"][short_name].append({
                "year": year,
                "value": round(value, 2) if value is not None else None,
                "is_imputed": bool(is_imputed),
            })

    # Set latest values (most recent non-null for each indicator), plus
    # whether that latest point is real or ML-imputed
    for iso3, profile in profiles.items():
        for short_name, trend in profile["trends"].items():
            if trend:
                profile["latest"][short_name] = trend[-1]["value"]
                profile["latest_is_imputed"][short_name] = trend[-1]["is_imputed"]
    
    path = DASHBOARD_DATA_DIR / "country_profiles.json"
    with open(path, "w") as f:
        # No indent: with dozens of indicators x 54 countries x 25 years,
        # pretty-printing roughly triples this file's size for a payload
        # nothing renders as text.
        json.dump(profiles, f, separators=(",", ":"))
    logger.info(f"Exported {len(profiles)} country profiles")


def _export_rankings(conn: duckdb.DuckDBPyConnection) -> None:
    """Export country rankings using each country's latest non-null point."""
    rankings: dict[str, list[dict]] = {}

    for code, short in conn.execute("SELECT indicator_code, short_name FROM dim_indicator").fetchall():
        rows = conn.execute(
            """
            WITH latest AS (
                SELECT
                    dc.iso3_code,
                    dc.country_name,
                    f.value,
                    dd.year,
                    COALESCE(f.is_imputed, FALSE) AS is_imputed,
                    f.imputation_method,
                    ROW_NUMBER() OVER (
                        PARTITION BY dc.iso3_code
                        ORDER BY dd.year DESC
                    ) AS rn
                FROM fact_indicators f
                JOIN dim_country dc
                    ON f.country_key = dc.country_key
                JOIN dim_indicator di
                    ON f.indicator_key = di.indicator_key
                JOIN dim_date dd
                    ON f.date_key = dd.date_key
                WHERE di.indicator_code = ?
                    AND f.value IS NOT NULL
            )
            SELECT
                iso3_code,
                country_name,
                value,
                year,
                is_imputed,
                imputation_method
            FROM latest
            WHERE rn = 1
            ORDER BY value DESC
            """,
            [code],
        ).fetchall()

        ranked = []
        for rank, (
            iso3,
            name,
            value,
            year,
            is_imputed,
            imputation_method,
        ) in enumerate(rows, 1):
            ranked.append(
                {
                    "rank": rank,
                    "country": name,
                    "iso3": iso3,
                    "value": round(value, 2),
                    "year": year,
                    "is_imputed": bool(is_imputed),
                    "imputation_method": imputation_method,
                }
            )

        rankings[short] = ranked

    path = DASHBOARD_DATA_DIR / "rankings.json"
    with open(path, "w") as f:
        json.dump(rankings, f, separators=(",", ":"))
    logger.info(f"Exported rankings for {len(rankings)} indicators")

def _export_summary_stats(conn: duckdb.DuckDBPyConnection) -> None:
    """Export aggregate statistics for each indicator's latest cross-section."""
    summary: dict[str, dict] = {}

    indicators = conn.execute("""
        SELECT indicator_code, short_name, indicator_name, category, unit
        FROM dim_indicator
    """).fetchall()
    for code, short, name, category, unit in indicators:
        row = conn.execute(
            """
            WITH latest AS (
                SELECT
                    f.value,
                    COALESCE(f.is_imputed, FALSE) AS is_imputed,
                    ROW_NUMBER() OVER (
                        PARTITION BY dc.iso3_code
                        ORDER BY dd.year DESC
                    ) AS rn
                FROM fact_indicators f
                JOIN dim_country dc
                    ON f.country_key = dc.country_key
                JOIN dim_indicator di
                    ON f.indicator_key = di.indicator_key
                JOIN dim_date dd
                    ON f.date_key = dd.date_key
                WHERE di.indicator_code = ?
                    AND f.value IS NOT NULL
            )
            SELECT
                AVG(value) AS avg_val,
                MIN(value) AS min_val,
                MAX(value) AS max_val,
                MEDIAN(value) AS median_val,
                COUNT(*) AS country_count,
                COUNT(CASE WHEN NOT is_imputed THEN 1 END)
                    AS observed_count,
                COUNT(CASE WHEN is_imputed THEN 1 END)
                    AS imputed_count
            FROM latest
            WHERE rn = 1
            """,
            [code],
        ).fetchone()

        country_count = row[4]
        observed_count = row[5]
        imputed_count = row[6]

        summary[short] = {
            "name": name,
            "category": category,
            "unit": unit,
            "avg": round(row[0], 2) if row[0] is not None else None,
            "min": round(row[1], 2) if row[1] is not None else None,
            "max": round(row[2], 2) if row[2] is not None else None,
            "median": round(row[3], 2) if row[3] is not None else None,
            "countries": country_count,
            "observed_count": observed_count,
            "imputed_count": imputed_count,
            "observed_pct_latest": (
                round(observed_count * 100.0 / country_count, 1)
                if country_count
                else 0.0
            ),
            "imputed_pct_latest": (
                round(imputed_count * 100.0 / country_count, 1)
                if country_count
                else 0.0
            ),
        }

    total_gdp = conn.execute(
        """
        WITH latest AS (
            SELECT
                f.value,
                ROW_NUMBER() OVER (
                    PARTITION BY dc.iso3_code
                    ORDER BY dd.year DESC
                ) AS rn
            FROM fact_indicators f
            JOIN dim_country dc
                ON f.country_key = dc.country_key
            JOIN dim_indicator di
                ON f.indicator_key = di.indicator_key
            JOIN dim_date dd
                ON f.date_key = dd.date_key
            WHERE di.indicator_code = 'NY.GDP.MKTP.CD'
                AND f.value IS NOT NULL
        )
        SELECT SUM(value)
        FROM latest
        WHERE rn = 1
        """
    ).fetchone()[0]

    total_pop = conn.execute(
        """
        WITH latest AS (
            SELECT
                f.value,
                ROW_NUMBER() OVER (
                    PARTITION BY dc.iso3_code
                    ORDER BY dd.year DESC
                ) AS rn
            FROM fact_indicators f
            JOIN dim_country dc
                ON f.country_key = dc.country_key
            JOIN dim_indicator di
                ON f.indicator_key = di.indicator_key
            JOIN dim_date dd
                ON f.date_key = dd.date_key
            WHERE di.indicator_code = 'SP.POP.TOTL'
                AND f.value IS NOT NULL
        )
        SELECT SUM(value)
        FROM latest
        WHERE rn = 1
        """
    ).fetchone()[0]

    summary["_africa_totals"] = {
        "total_gdp": round(total_gdp, 0) if total_gdp else 0,
        "total_population": round(total_pop, 0) if total_pop else 0,
        "countries_tracked": len(AFRICAN_COUNTRIES),
        "indicators_tracked": len(summary),
    }

    path = DASHBOARD_DATA_DIR / "summary_stats.json"
    with open(path, "w") as f:
        json.dump(summary, f, indent=2)
    logger.info("Exported summary statistics")

def _export_projections(conn: duckdb.DuckDBPyConnection) -> None:
    """Export forecast metadata used by the dashboard.

    Intervals remain available only in DuckDB and the API.
    """
    rows = conn.execute("""
        SELECT
            dc.iso3_code,
            di.short_name,
            p.year,
            p.projected_value,
            p.method,
            p.confidence,
            p.mase,
            p.n_backtest,
            p.is_reliable,
            p.was_clipped,
            p.base_year,
            p.is_plausible
        FROM projections p
        JOIN dim_country dc
            ON p.country_key = dc.country_key
        JOIN dim_indicator di
            ON p.indicator_key = di.indicator_key
        ORDER BY dc.iso3_code, di.short_name, p.year
    """).fetchall()

    by_country: dict[str, dict[str, list[dict]]] = {}
    for (
        iso3,
        short_name,
        year,
        value,
        method,
        confidence,
        mase,
        n_backtest,
        is_reliable,
        was_clipped,
        base_year,
        is_plausible,
    ) in rows:
        by_country.setdefault(
            iso3,
            {},
        ).setdefault(
            short_name,
            [],
        ).append({
            "year": year,
            "value": round(value, 2),
            "method": method,
            "confidence": (
                round(confidence, 3)
                if confidence is not None
                else None
            ),
            "mase": (
                round(mase, 4)
                if mase is not None
                else None
            ),
            "n_backtest": n_backtest,
            "is_reliable": is_reliable,
            "is_plausible": is_plausible,
            "was_clipped": was_clipped,
            "base_year": base_year,
        })

    path = DASHBOARD_DATA_DIR / "projections.json"
    with open(path, "w") as output:
        json.dump(
            by_country,
            output,
            separators=(",", ":"),
        )
    logger.info(
        "Exported projections for %s countries",
        len(by_country),
    )
