"""Tool functions exposed to the conversational agent via LLM function calling.

Each tool wraps the same DuckDB queries as the equivalent REST route (see
api/routes/), so the agent's answers are grounded in exactly the same data a
human would get from /data, /indicators, /projections etc. — never fabricated,
always traceable back to observed / imputed / projected.
"""

import json
import logging
import math
import time
from pathlib import Path

import duckdb

from pipeline.config import DASHBOARD_DATA_DIR, INDICATORS, POLES
from pipeline.export import indicator_source

from semantic import (
    indicator_metadata,
    resolve_country,
    resolve_indicator,
    resolve_poles,
)

from analytics import (
    NATURE_IMPUTED,
    InvalidAggregationError,
    aggregate_summary,
    build_metadata,
    change_metrics,
    correlation_strength,
    detect_outliers,
    growth_from_points,
    nature_for,
    normalize_aggregation,
    series_quality,
)

from .intelligence import compute_country_intelligence
from .knowledge import search_documentation
from .observability import metrics
from .reference_search import search_reference
from .sql_guard import SQLAttemptBudget, run_readonly_sql

from visualization import (
    SUPPORTED_KINDS,
    SUPPORTED_THEMES,
    ChartBuildError,
    ChartSpecError,
    MutationError,
    apply_action,
    build_area_spec,
    build_bar_spec,
    build_box_spec,
    build_bubble_spec,
    build_choropleth_spec,
    build_heatmap_spec,
    build_histogram_spec,
    build_kpi_spec,
    build_line_spec,
    build_pie_spec,
    build_radar_spec,
    build_scatter_spec,
    build_stacked_bar_spec,
    build_table_spec,
    build_treemap_spec,
    derive_status,
    format_period,
    mutate_chart_spec,
    parse_mutation,
    recommend_from_arguments,
)

logger = logging.getLogger(__name__)

HEADLINE_INDICATORS = [
    "gdp", "gdp_growth", "population", "inflation",
    "life_expectancy", "literacy_rate", "internet_users", "electricity_access",
]


def _resolve_indicator(conn: duckdb.DuckDBPyConnection, indicator: str) -> tuple[str, str, str] | None:
    info = resolve_indicator(conn, indicator).best
    if info is None:
        return None
    return (info.code, info.name, info.short_name)


def _resolve_country(conn: duckdb.DuckDBPyConnection, country: str) -> tuple[str, str] | None:
    info = resolve_country(conn, country).best
    if info is None:
        return None
    return (info.iso3, info.name)


def _indicator_error(conn: duckdb.DuckDBPyConnection, indicator: str) -> dict:
    resolution = resolve_indicator(conn, indicator)
    if resolution.is_ambiguous:
        labels = "; ".join(
            f"{item.short_name} — {item.name}" for item in resolution.candidates[:8]
        )
        return {"error": f"Indicateur ambigu : {indicator!r}. Précise : {labels}."}
    return {"error": f"Indicateur inconnu : {indicator!r}"}


def _country_error(conn: duckdb.DuckDBPyConnection, country: str) -> dict:
    resolution = resolve_country(conn, country)
    if resolution.is_ambiguous:
        labels = "; ".join(
            f"{item.iso3} — {item.name}" for item in resolution.candidates[:8]
        )
        return {"error": f"Pays ambigu : {country!r}. Précise : {labels}."}
    return {"error": f"Pays inconnu : {country!r}"}


def _attach_metadata(result: dict, metadata: dict) -> dict:
    """Attach standard analytics metadata (and top-level warnings if any)."""
    result["metadata"] = metadata
    if metadata.get("warnings"):
        result["warnings"] = list(metadata["warnings"])
    return result


def _canonical_pole(pole: str | None) -> str | None:
    if not pole:
        return None
    matches = resolve_poles(pole)
    return matches[0] if len(matches) == 1 else None


def list_indicators(conn: duckdb.DuckDBPyConnection, pole: str | None = None) -> dict:
    if pole:
        canonical = _canonical_pole(pole)
        if canonical is None:
            return {"error": f"Pôle inconnu {pole!r}. Attendu : {POLES}"}
        pole = canonical
    query = "SELECT indicator_code, indicator_name, short_name, category, unit FROM dim_indicator"
    params: list = []
    if pole:
        query += " WHERE category = ?"
        params.append(pole)
    query += " ORDER BY category, indicator_name"
    rows = conn.execute(query, params).fetchall()
    return {
        "indicators": [
            {"code": r[0], "name": r[1], "short_name": r[2], "pole": r[3], "unit": r[4],
             "source": indicator_source(r[0])} for r in rows
        ]
    }


def list_countries(conn: duckdb.DuckDBPyConnection, region: str | None = None) -> dict:
    query = "SELECT iso3_code, country_name, region, income_level FROM dim_country"
    params: list = []
    if region:
        query += " WHERE region = ?"
        params.append(region)
    query += " ORDER BY country_name"
    rows = conn.execute(query, params).fetchall()
    return {"countries": [{"iso3": r[0], "name": r[1], "region": r[2], "income_level": r[3]} for r in rows]}


def get_indicator_timeseries(
    conn: duckdb.DuckDBPyConnection,
    indicator: str,
    countries: list[str],
    year_from: int | None = None,
    year_to: int | None = None,
    include_imputed: bool = True,
) -> dict:
    ind = _resolve_indicator(conn, indicator)
    if not ind:
        return _indicator_error(conn, indicator)
    code, name, short = ind

    if not countries:
        return {"error": "Précise au moins un pays (nom ou code ISO3)."}
    resolved = []
    for c in countries[:6]:
        row = _resolve_country(conn, c)
        if row:
            resolved.append(row)
    if not resolved:
        return {"error": f"Aucun des pays {countries!r} n'a été reconnu."}

    iso3s = [r[0] for r in resolved]
    placeholders = ",".join("?" for _ in iso3s)
    query = f"""
        SELECT dc.iso3_code, dc.country_name, dd.year, f.value, f.is_imputed
        FROM fact_indicators f
        JOIN dim_country dc ON f.country_key = dc.country_key
        JOIN dim_indicator di ON f.indicator_key = di.indicator_key
        JOIN dim_date dd ON f.date_key = dd.date_key
        WHERE di.indicator_code = ? AND dc.iso3_code IN ({placeholders})
    """
    params: list = [code, *iso3s]
    if year_from is not None:
        query += " AND dd.year >= ?"
        params.append(year_from)
    if year_to is not None:
        query += " AND dd.year <= ?"
        params.append(year_to)
    if not include_imputed:
        query += " AND NOT f.is_imputed"
    query += " ORDER BY dc.country_name, dd.year"

    rows = conn.execute(query, params).fetchall()
    series: dict[str, list[dict]] = {}
    for iso3, cname, year, value, is_imputed in rows:
        series.setdefault(f"{cname} ({iso3})", []).append(
            {"year": year, "value": value, "nature": "imputée" if is_imputed else "observée"}
        )
    unit = _indicator_unit(conn, code)
    all_years = sorted({point["year"] for points in series.values() for point in points})
    expected_years = (
        list(range(all_years[0], all_years[-1] + 1)) if all_years else []
    )
    missing_by_series: dict[str, list[int]] = {}
    total_values = 0
    imputed_values = 0
    for label, points in series.items():
        quality = series_quality(
            [point["year"] for point in points],
            expected_years=expected_years,
            imputed_flags=[point["nature"] == NATURE_IMPUTED for point in points],
        )
        if quality["missing_years"]:
            missing_by_series[label] = quality["missing_years"]
        total_values += quality["count"]
        imputed_values += quality["imputed_count"]
    metadata = build_metadata(
        unit,
        total=total_values,
        imputed=imputed_values,
        series_incomplete=bool(missing_by_series) or not series,
        missing_years=missing_by_series,
    )
    return _attach_metadata({
        "indicator": {"code": code, "name": name, "short_name": short,
                      "unit": unit, "source": indicator_source(code)},
        "series": series,
    }, metadata)


def get_indicator_ranking(
    conn: duckdb.DuckDBPyConnection,
    indicator: str,
    top_n: int = 10,
    order: str = "desc",
    year: int | None = None,
) -> dict:
    ind = _resolve_indicator(conn, indicator)
    if not ind:
        return _indicator_error(conn, indicator)
    code, name, short = ind
    order_sql = "DESC" if order.lower() != "asc" else "ASC"

    if year is not None:
        query = f"""
            SELECT dc.country_name, dc.iso3_code, f.value, f.is_imputed
            FROM fact_indicators f
            JOIN dim_country dc ON f.country_key = dc.country_key
            JOIN dim_indicator di ON f.indicator_key = di.indicator_key
            JOIN dim_date dd ON f.date_key = dd.date_key
            WHERE di.indicator_code = ? AND dd.year = ? AND f.value IS NOT NULL
            ORDER BY f.value {order_sql}
            LIMIT ?
        """
        rows = conn.execute(query, [code, year, min(top_n, 54)]).fetchall()
        ranking = [{"country": r[0], "iso3": r[1], "value": r[2], "year": year, "nature": "imputée" if r[3] else "observée"} for r in rows]
    else:
        # Most recent available year per country (mirrors dashboard "latest" semantics).
        query = f"""
            WITH latest AS (
                SELECT dc.country_name, dc.iso3_code, f.value, f.is_imputed, dd.year,
                       ROW_NUMBER() OVER (PARTITION BY dc.iso3_code ORDER BY dd.year DESC) AS rn
                FROM fact_indicators f
                JOIN dim_country dc ON f.country_key = dc.country_key
                JOIN dim_indicator di ON f.indicator_key = di.indicator_key
                JOIN dim_date dd ON f.date_key = dd.date_key
                WHERE di.indicator_code = ? AND f.value IS NOT NULL
            )
            SELECT country_name, iso3_code, value, is_imputed, year FROM latest
            WHERE rn = 1
            ORDER BY value {order_sql}
            LIMIT ?
        """
        rows = conn.execute(query, [code, min(top_n, 54)]).fetchall()
        ranking = [{"country": r[0], "iso3": r[1], "value": r[2], "year": r[4], "nature": "imputée" if r[3] else "observée"} for r in rows]

    unit = _indicator_unit(conn, code)
    metadata = build_metadata(
        unit,
        natures=[row["nature"] for row in ranking],
    )
    return _attach_metadata({
        "indicator": {"code": code, "name": name, "short_name": short, "unit": unit},
        "ranking": ranking,
    }, metadata)


def get_projections(
    conn: duckdb.DuckDBPyConnection,
    indicator: str,
    countries: list[str],
) -> dict:
    """Return reliable projections for the requested countries."""
    ind = _resolve_indicator(conn, indicator)
    if not ind:
        return _indicator_error(conn, indicator)
    code, name, short = ind

    resolved = [
        row
        for country in countries[:6]
        if (
            row := _resolve_country(conn, country)
        )
    ]
    if not resolved:
        return {
            "error": (
                f"Aucun des pays {countries!r} "
                "n'a été reconnu."
            )
        }

    iso3s = [row[0] for row in resolved]
    placeholders = ",".join("?" for _ in iso3s)

    query = f"""
        SELECT
            dc.iso3_code,
            dc.country_name,
            p.year,
            p.projected_value,
            p.method,
            p.mase,
            p.n_backtest,
            p.base_year
        FROM projections p
        JOIN dim_country dc
            ON p.country_key = dc.country_key
        JOIN dim_indicator di
            ON p.indicator_key = di.indicator_key
        WHERE di.indicator_code = ?
            AND dc.iso3_code IN ({placeholders})
            AND p.is_reliable = TRUE
        ORDER BY dc.country_name, p.year
    """
    rows = conn.execute(
        query,
        [code, *iso3s],
    ).fetchall()

    unit = _indicator_unit(conn, code)
    indicator_payload = {
        "code": code,
        "name": name,
        "short_name": short,
        "unit": unit,
    }
    if not rows:
        metadata = build_metadata(
            unit, total=0, imputed=0, projected_reliable=True
        )
        return _attach_metadata({
            "indicator": indicator_payload,
            "projections": {},
            "note": (
                "Aucune projection fiable disponible "
                "pour les pays demandés."
            ),
        }, metadata)

    projections: dict[str, list[dict]] = {}
    for (
        iso3,
        country_name,
        year,
        value,
        method,
        mase,
        n_backtest,
        base_year,
    ) in rows:
        projections.setdefault(
            f"{country_name} ({iso3})",
            [],
        ).append({
            "year": year,
            "value": value,
            "method": method,
            "mase": mase,
            "n_backtest": n_backtest,
            "base_year": base_year,
            "nature": "projetée fiable",
        })

    metadata = build_metadata(
        unit,
        total=len(rows),
        imputed=0,
        projected_reliable=True,
    )
    return _attach_metadata({
        "indicator": indicator_payload,
        "projections": projections,
    }, metadata)


def get_country_profile(conn: duckdb.DuckDBPyConnection, country: str) -> dict:
    row = _resolve_country(conn, country)
    if not row:
        return _country_error(conn, country)
    iso3, name = row

    meta = conn.execute(
        "SELECT region, income_level, capital_city, latitude, longitude FROM dim_country WHERE iso3_code = ?",
        [iso3],
    ).fetchone()

    placeholders = ",".join("?" for _ in HEADLINE_INDICATORS)
    query = f"""
        WITH latest AS (
            SELECT di.short_name, di.indicator_code, di.indicator_name, di.unit, f.value, f.is_imputed, dd.year,
                   ROW_NUMBER() OVER (PARTITION BY di.short_name ORDER BY dd.year DESC) AS rn
            FROM fact_indicators f
            JOIN dim_country dc ON f.country_key = dc.country_key
            JOIN dim_indicator di ON f.indicator_key = di.indicator_key
            JOIN dim_date dd ON f.date_key = dd.date_key
            WHERE dc.iso3_code = ? AND di.short_name IN ({placeholders}) AND f.value IS NOT NULL
        )
        SELECT short_name, indicator_name, value, is_imputed, year, indicator_code, unit FROM latest WHERE rn = 1
    """
    rows = conn.execute(query, [iso3, *HEADLINE_INDICATORS]).fetchall()
    indicators = {
        r[0]: {
            "name": r[1],
            "value": r[2],
            "year": r[4],
            "nature": "imputée" if r[3] else "observée",
            "source": indicator_source(r[5]),
            "unit": r[6],
        }
        for r in rows
    }
    metadata = build_metadata(
        None,
        natures=[item["nature"] for item in indicators.values()],
        warnings=[
            "Profil multi-indicateurs : les unités sont portées par chaque "
            "indicateur, ne pas additionner des unités différentes."
        ],
    )

    return _attach_metadata({
        "iso3": iso3,
        "name": name,
        "region": meta[0] if meta else None,
        "income_level": meta[1] if meta else None,
        "capital_city": meta[2] if meta else None,
        "headline_indicators": indicators,
    }, metadata)


def compare_countries(conn: duckdb.DuckDBPyConnection, indicator: str, countries: list[str], year: int | None = None) -> dict:
    ind = _resolve_indicator(conn, indicator)
    if not ind:
        return _indicator_error(conn, indicator)
    code, name, short = ind

    resolved = [r for c in countries[:8] if (r := _resolve_country(conn, c))]
    if len(resolved) < 2:
        return {"error": "Précise au moins deux pays reconnus pour une comparaison."}
    iso3s = [r[0] for r in resolved]
    placeholders = ",".join("?" for _ in iso3s)

    if year is not None:
        query = f"""
            SELECT dc.country_name, dc.iso3_code, f.value, f.is_imputed, dd.year
            FROM fact_indicators f
            JOIN dim_country dc ON f.country_key = dc.country_key
            JOIN dim_indicator di ON f.indicator_key = di.indicator_key
            JOIN dim_date dd ON f.date_key = dd.date_key
            WHERE di.indicator_code = ? AND dc.iso3_code IN ({placeholders}) AND dd.year = ?
            ORDER BY f.value DESC
        """
        rows = conn.execute(query, [code, *iso3s, year]).fetchall()
    else:
        query = f"""
            WITH latest AS (
                SELECT dc.country_name, dc.iso3_code, f.value, f.is_imputed, dd.year,
                       ROW_NUMBER() OVER (PARTITION BY dc.iso3_code ORDER BY dd.year DESC) AS rn
                FROM fact_indicators f
                JOIN dim_country dc ON f.country_key = dc.country_key
                JOIN dim_indicator di ON f.indicator_key = di.indicator_key
                JOIN dim_date dd ON f.date_key = dd.date_key
                WHERE di.indicator_code = ? AND dc.iso3_code IN ({placeholders}) AND f.value IS NOT NULL
            )
            SELECT country_name, iso3_code, value, is_imputed, year FROM latest WHERE rn = 1
            ORDER BY value DESC
        """
        rows = conn.execute(query, [code, *iso3s]).fetchall()

    comparison = [{"country": r[0], "iso3": r[1], "value": r[2], "year": r[4], "nature": "imputée" if r[3] else "observée"} for r in rows]
    unit = _indicator_unit(conn, code)
    present_iso3 = {row["iso3"] for row in comparison}
    missing_countries = [iso3 for iso3 in iso3s if iso3 not in present_iso3]
    metadata = build_metadata(
        unit,
        natures=[row["nature"] for row in comparison],
        series_incomplete=bool(missing_countries),
        warnings=(
            [f"Comparaison incomplète : aucune valeur pour {', '.join(missing_countries)}."]
            if missing_countries
            else []
        ),
    )
    return _attach_metadata({
        "indicator": {"code": code, "name": name, "short_name": short, "unit": unit},
        "comparison": comparison,
    }, metadata)


def get_data_quality(conn: duckdb.DuckDBPyConnection) -> dict:
    path = Path(DASHBOARD_DATA_DIR) / "quality_report.json"
    if not path.exists():
        return {"error": "Rapport qualité indisponible."}
    report = json.loads(path.read_text())
    dims = report.get("dimensions", {})
    return {
        "overall_score": report.get("overall_score"),
        "last_run": report.get("last_run"),
        "completeness_score": dims.get("completeness", {}).get("score"),
        "validity_score": dims.get("validity", {}).get("score"),
        "freshness_score": dims.get("freshness", {}).get("score"),
        "imputation": report.get("imputation"),
    }


def _indicator_unit(conn: duckdb.DuckDBPyConnection, code: str) -> str | None:
    metadata = indicator_metadata(conn, code)
    return metadata["unit"] if metadata else None


def get_indicator_growth(
    conn: duckdb.DuckDBPyConnection,
    indicator: str,
    countries: list[str],
    year_from: int | None = None,
    year_to: int | None = None,
) -> dict:
    """CAGR and total change between the first and last available year."""
    ind = _resolve_indicator(conn, indicator)
    if not ind:
        return _indicator_error(conn, indicator)
    code, name, short = ind

    resolved = [row for country in countries[:8] if (row := _resolve_country(conn, country))]
    if not resolved:
        return {"error": f"Aucun des pays {countries!r} n'a été reconnu."}

    iso3s = [row[0] for row in resolved]
    placeholders = ",".join("?" for _ in iso3s)
    query = f"""
        SELECT dc.iso3_code, dc.country_name, dd.year, f.value, COALESCE(f.is_imputed, FALSE)
        FROM fact_indicators f
        JOIN dim_country dc ON f.country_key = dc.country_key
        JOIN dim_indicator di ON f.indicator_key = di.indicator_key
        JOIN dim_date dd ON f.date_key = dd.date_key
        WHERE di.indicator_code = ? AND dc.iso3_code IN ({placeholders}) AND f.value IS NOT NULL
    """
    params: list = [code, *iso3s]
    if year_from is not None:
        query += " AND dd.year >= ?"
        params.append(year_from)
    if year_to is not None:
        query += " AND dd.year <= ?"
        params.append(year_to)
    query += " ORDER BY dc.country_name, dd.year"

    grouped: dict[tuple[str, str], list[tuple[int, float, bool]]] = {}
    for iso3, country_name, year, value, is_imputed in conn.execute(query, params).fetchall():
        grouped.setdefault((iso3, country_name), []).append((year, value, bool(is_imputed)))

    growth: dict[str, dict] = {}
    missing_by_country: dict[str, list[int]] = {}
    omitted: list[str] = []
    total_points = 0
    imputed_points = 0
    for (iso3, country_name), points in grouped.items():
        label = f"{country_name} ({iso3})"
        total_points += len(points)
        imputed_points += sum(1 for _, _, is_imputed in points if is_imputed)
        summary = growth_from_points(points)
        if summary is None:
            omitted.append(label)
            continue
        growth[label] = summary
        quality = series_quality(
            [year for year, _, _ in points],
            expected_years=range(summary["first_year"], summary["last_year"] + 1),
        )
        if quality["missing_years"]:
            missing_by_country[label] = quality["missing_years"]

    unit = _indicator_unit(conn, code)
    series_incomplete = bool(missing_by_country) or bool(omitted)
    extra_warnings = (
        [f"Pays sans assez de points pour la croissance : {', '.join(omitted)}."]
        if omitted
        else []
    )
    metadata = build_metadata(
        unit,
        total=total_points,
        imputed=imputed_points,
        series_incomplete=series_incomplete,
        missing_years=missing_by_country,
        warnings=extra_warnings,
    )

    if not growth:
        return _attach_metadata({
            "indicator": {"code": code, "name": name, "short_name": short, "unit": unit},
            "growth": {},
            "note": "Pas assez de points (deux années minimum) pour calculer une croissance sur la période demandée.",
        }, metadata)
    return _attach_metadata({
        "indicator": {
            "code": code,
            "short_name": short,
            "name": name,
            "unit": unit,
        },
        "growth": growth,
    }, metadata)


def get_regional_aggregate(
    conn: duckdb.DuckDBPyConnection,
    indicator: str,
    year: int | None = None,
    region: str | None = None,
    aggregation: str = "mean",
) -> dict:
    """Aggregate the latest value per country by African region."""
    ind = _resolve_indicator(conn, indicator)
    if not ind:
        return _indicator_error(conn, indicator)
    code, name, short = ind

    try:
        agg = normalize_aggregation(aggregation)
    except InvalidAggregationError as error:
        return {"error": str(error)}

    params: list = [code]
    year_filter = ""
    if year is not None:
        year_filter = " AND dd.year = ?"
        params.append(year)
    region_filter = ""
    if region:
        region_filter = " AND region = ?"
        params.append(region)
    query = f"""
        WITH latest AS (
            SELECT dc.iso3_code, dc.region, f.value, f.is_imputed, dd.year,
                   ROW_NUMBER() OVER (PARTITION BY dc.iso3_code ORDER BY dd.year DESC) AS rn
            FROM fact_indicators f
            JOIN dim_country dc ON f.country_key = dc.country_key
            JOIN dim_indicator di ON f.indicator_key = di.indicator_key
            JOIN dim_date dd ON f.date_key = dd.date_key
            WHERE di.indicator_code = ? AND f.value IS NOT NULL{year_filter}
        )
        SELECT region, iso3_code, value, COALESCE(is_imputed, FALSE)
        FROM latest
        WHERE rn = 1{region_filter}
        ORDER BY region, iso3_code
    """
    rows = conn.execute(query, params).fetchall()
    by_region: dict[str, list[tuple[float, bool]]] = {}
    for region_name, _iso3, value, is_imputed in rows:
        by_region.setdefault(region_name, []).append((float(value), bool(is_imputed)))
    unit = _indicator_unit(conn, code)
    regions = []
    for region_name in sorted(by_region):
        points = by_region[region_name]
        values = [value for value, _ in points]
        summary = aggregate_summary(values, agg, units=[unit])
        regions.append({
            "region": region_name,
            "countries": len(values),
            "aggregate": summary["aggregate"],
            "median": summary["median"],
            "min": summary["min"],
            "max": summary["max"],
            "total": summary["total"],
        })
    metadata = build_metadata(
        unit,
        total=len(rows),
        imputed=sum(1 for _, _, _, is_imputed in rows if is_imputed),
    )
    return _attach_metadata({
        "indicator": {
            "code": code,
            "short_name": short,
            "name": name,
            "unit": unit,
        },
        "aggregation": aggregation,
        "year": year,
        "regions": regions,
    }, metadata)


def _correlation_strength(r: float) -> str:
    return correlation_strength(r)


def get_correlation(
    conn: duckdb.DuckDBPyConnection,
    indicator_x: str,
    indicator_y: str,
    year: int | None = None,
    countries: list[str] | None = None,
) -> dict:
    """Pearson correlation between two indicators across countries."""
    ind_x = _resolve_indicator(conn, indicator_x)
    ind_y = _resolve_indicator(conn, indicator_y)
    if not ind_x:
        return _indicator_error(conn, indicator_x)
    if not ind_y:
        return _indicator_error(conn, indicator_y)
    code_x, name_x, short_x = ind_x
    code_y, name_y, short_y = ind_y

    iso3s: list[str] = []
    for country in countries or []:
        row = _resolve_country(conn, country)
        if row and row[0] not in iso3s:
            iso3s.append(row[0])

    country_filter = ""
    country_params: list = []
    if iso3s:
        placeholders = ",".join("?" for _ in iso3s)
        country_filter = f" AND dc.iso3_code IN ({placeholders})"
        country_params = list(iso3s)

    def cte(alias: str) -> str:
        return f"""
            {alias} AS (
                SELECT f.country_key, f.date_key, f.value, f.is_imputed
                FROM fact_indicators f
                JOIN dim_indicator di ON f.indicator_key = di.indicator_key
                JOIN dim_country dc ON f.country_key = dc.country_key
                WHERE di.indicator_code = ? AND f.value IS NOT NULL{country_filter}
            )
        """

    base_params = [code_x, *country_params, code_y, *country_params]
    min_countries = 3 if iso3s else 5

    if year is None:
        pick = conn.execute(
            f"""
            WITH {cte("x")}, {cte("y")}
            SELECT dd.year, COUNT(*) AS n, corr(x.value, y.value) AS r
            FROM x
            JOIN y ON x.country_key = y.country_key AND x.date_key = y.date_key
            JOIN dim_date dd ON dd.date_key = x.date_key
            GROUP BY dd.year
            HAVING COUNT(*) >= ?
            ORDER BY dd.year DESC
            LIMIT 1
            """,
            [*base_params, min_countries],
        ).fetchone()
    else:
        pick = conn.execute(
            f"""
            WITH {cte("x")}, {cte("y")}
            SELECT dd.year, COUNT(*) AS n, corr(x.value, y.value) AS r
            FROM x
            JOIN y ON x.country_key = y.country_key AND x.date_key = y.date_key
            JOIN dim_date dd ON dd.date_key = x.date_key
            WHERE dd.year = ?
            GROUP BY dd.year
            HAVING COUNT(*) >= ?
            """,
            [*base_params, year, min_countries],
        ).fetchone()

    if not pick or pick[2] is None:
        return {
            "indicator_x": {"code": code_x, "name": name_x},
            "indicator_y": {"code": code_y, "name": name_y},
            "error": (
                f"Pas assez de pays avec les deux indicateurs sur une même année "
                f"({min_countries} minimum)."
            ),
        }

    resolved_year, n, r = pick
    points = conn.execute(
        f"""
        WITH {cte("x")}, {cte("y")}
        SELECT dc.country_name, dc.iso3_code, x.value, y.value,
               x.is_imputed, y.is_imputed
        FROM x
        JOIN y ON x.country_key = y.country_key AND x.date_key = y.date_key
        JOIN dim_country dc ON dc.country_key = x.country_key
        JOIN dim_date dd ON dd.date_key = x.date_key
        WHERE dd.year = ?
        ORDER BY dc.country_name
        """,
        [*base_params, resolved_year],
    ).fetchall()

    unit_x = _indicator_unit(conn, code_x)
    unit_y = _indicator_unit(conn, code_y)
    points_payload = [
        {"country": p[0], "iso3": p[1], "x": p[2], "y": p[3]}
        for p in points
    ]
    metadata = build_metadata(
        None,
        total=len(points),
        imputed=sum(1 for p in points if p[4] or p[5]),
        units={"indicator_x": unit_x, "indicator_y": unit_y},
        warnings=["Corrélation n'implique pas causalité."],
    )
    return _attach_metadata({
        "indicator_x": {"code": code_x, "short_name": short_x, "name": name_x, "unit": unit_x},
        "indicator_y": {"code": code_y, "short_name": short_y, "name": name_y, "unit": unit_y},
        "year": resolved_year,
        "n": n,
        "pearson_r": r,
        "interpretation": _correlation_strength(r),
        "points": points_payload,
    }, metadata)


def get_outliers(
    conn: duckdb.DuckDBPyConnection,
    indicator: str,
    year: int | None = None,
    threshold: float = 2.0,
    top_n: int = 15,
) -> dict:
    """Countries whose latest value deviates from the continental mean (z-score)."""
    ind = _resolve_indicator(conn, indicator)
    if not ind:
        return _indicator_error(conn, indicator)
    code, name, short = ind

    params: list = [code]
    year_filter = ""
    if year is not None:
        year_filter = " AND dd.year = ?"
        params.append(year)
    query = f"""
        WITH latest AS (
            SELECT dc.iso3_code, dc.country_name, f.value, f.is_imputed, dd.year,
                   ROW_NUMBER() OVER (PARTITION BY dc.iso3_code ORDER BY dd.year DESC) AS rn
            FROM fact_indicators f
            JOIN dim_country dc ON f.country_key = dc.country_key
            JOIN dim_indicator di ON f.indicator_key = di.indicator_key
            JOIN dim_date dd ON f.date_key = dd.date_key
            WHERE di.indicator_code = ? AND f.value IS NOT NULL{year_filter}
        )
        SELECT iso3_code, country_name, value, is_imputed, year FROM latest WHERE rn = 1
    """
    rows = conn.execute(query, params).fetchall()
    unit = _indicator_unit(conn, code)
    if len(rows) < 3:
        return {"error": "Pas assez de valeurs pour détecter des outliers."}

    points = [
        {
            "iso3": row[0],
            "country_name": row[1],
            "value": row[2],
            "is_imputed": bool(row[3]),
            "year": row[4],
        }
        for row in rows
    ]
    analysis = detect_outliers(points, threshold)
    if analysis["degenerate"]:
        metadata = build_metadata(
            unit,
            total=len(points),
            imputed=sum(1 for point in points if point["is_imputed"]),
        )
        return _attach_metadata({
            "indicator": {"code": code, "name": name, "unit": unit},
            "outliers": [],
            "note": "Toutes les valeurs sont identiques.",
        }, metadata)

    outliers = [
        {
            "country": item["country_name"],
            "iso3": item["iso3"],
            "value": item["value"],
            "year": item["year"],
            "z_score": item["z_score"],
        }
        for item in analysis["outliers"]
    ]
    metadata = build_metadata(
        unit,
        total=len(points),
        imputed=sum(1 for point in points if point["is_imputed"]),
    )
    return _attach_metadata({
        "indicator": {"code": code, "short_name": short, "name": name, "unit": unit},
        "year": year,
        "mean": analysis["mean"],
        "std": analysis["std"],
        "threshold": threshold,
        "outliers": outliers[: min(top_n, 54)],
    }, metadata)


def get_top_movers(
    conn: duckdb.DuckDBPyConnection,
    indicator: str,
    year_from: int | None = None,
    year_to: int | None = None,
    top_n: int = 10,
    order: str = "desc",
    metric: str = "absolute",
) -> dict:
    """Biggest absolute or relative changes between two years."""
    ind = _resolve_indicator(conn, indicator)
    if not ind:
        return _indicator_error(conn, indicator)
    code, name, short = ind

    if year_from is None or year_to is None:
        bounds = conn.execute(
            """
            SELECT MIN(dd.year), MAX(dd.year)
            FROM fact_indicators f
            JOIN dim_indicator di ON f.indicator_key = di.indicator_key
            JOIN dim_date dd ON f.date_key = dd.date_key
            WHERE di.indicator_code = ? AND f.value IS NOT NULL
            """,
            [code],
        ).fetchone()
        if not bounds or bounds[1] is None:
            return {"error": "Aucune donnée pour cet indicateur."}
        if year_to is None:
            year_to = bounds[1]
        if year_from is None:
            year_from = max(bounds[0], year_to - 5)

    if year_from >= year_to:
        return {"error": "L'année de départ doit précéder l'année d'arrivée."}

    rows = conn.execute(
        """
        SELECT dc.iso3_code, dc.country_name, dd.year, f.value, COALESCE(f.is_imputed, FALSE)
        FROM fact_indicators f
        JOIN dim_country dc ON f.country_key = dc.country_key
        JOIN dim_indicator di ON f.indicator_key = di.indicator_key
        JOIN dim_date dd ON f.date_key = dd.date_key
        WHERE di.indicator_code = ? AND dd.year IN (?, ?) AND f.value IS NOT NULL
        """,
        [code, year_from, year_to],
    ).fetchall()

    by_country: dict[tuple[str, str], dict[int, tuple[float, bool]]] = {}
    for iso3, country_name, year, value, is_imputed in rows:
        by_country.setdefault((iso3, country_name), {})[year] = (value, bool(is_imputed))

    movers = []
    missing_by_country: dict[str, list[int]] = {}
    for (iso3, country_name), values in by_country.items():
        if year_to - year_from <= 500:
            window = range(year_from, year_to + 1)
        else:
            window = (year_from, year_to)
        missing_years = [year for year in window if year not in values]
        if year_from not in values or year_to not in values:
            missing_by_country[f"{country_name} ({iso3})"] = missing_years
            continue
        if missing_years:
            # Intermediate gap: still computable from the two endpoints, but the
            # series is flagged as incomplete so the agent can qualify it.
            missing_by_country[f"{country_name} ({iso3})"] = missing_years
        start_value, start_imputed = values[year_from]
        end_value, end_imputed = values[year_to]
        delta, pct = change_metrics(start_value, end_value)
        movers.append({
            "country": country_name,
            "iso3": iso3,
            "start_value": start_value,
            "end_value": end_value,
            "absolute_change": delta,
            "change_pct": pct,
            "start_nature": nature_for(start_imputed),
            "end_nature": nature_for(end_imputed),
        })

    key = "absolute_change" if metric.lower() in ("absolute", "absolu") else "change_pct"
    reverse = order.lower() != "asc"
    movers = [m for m in movers if m[key] is not None]
    movers.sort(key=lambda item: item[key], reverse=reverse)
    selected = movers[: min(top_n, 54)]
    unit = _indicator_unit(conn, code)
    metadata = build_metadata(
        unit,
        total=len(selected) * 2,
        imputed=sum(
            int(mover["start_nature"] == "imputée")
            + int(mover["end_nature"] == "imputée")
            for mover in selected
        ),
        series_incomplete=bool(missing_by_country),
        missing_years=missing_by_country,
    )
    return _attach_metadata({
        "indicator": {"code": code, "short_name": short, "name": name, "unit": unit},
        "year_from": year_from,
        "year_to": year_to,
        "metric": key,
        "order": "desc" if reverse else "asc",
        "movers": selected,
    }, metadata)


def get_coverage(
    conn: duckdb.DuckDBPyConnection,
    indicator: str | None = None,
    country: str | None = None,
    pole: str | None = None,
) -> dict:
    """Observed vs imputed coverage, by indicator, by country or by pole."""
    if pole:
        canonical = _canonical_pole(pole)
        if canonical is None:
            return {"error": f"Pôle inconnu {pole!r}. Attendu : {POLES}"}
        pole = canonical

    if indicator:
        ind = _resolve_indicator(conn, indicator)
        if not ind:
            return _indicator_error(conn, indicator)
        code, name, short = ind

        if country:
            resolved = _resolve_country(conn, country)
            if not resolved:
                return _country_error(conn, country)
            iso3, country_name = resolved
            row = conn.execute(
                """
                SELECT COUNT(*),
                       SUM(CASE WHEN NOT COALESCE(f.is_imputed, FALSE) THEN 1 ELSE 0 END),
                       SUM(CASE WHEN COALESCE(f.is_imputed, FALSE) THEN 1 ELSE 0 END),
                       MIN(dd.year), MAX(dd.year)
                FROM fact_indicators f
                JOIN dim_country dc ON f.country_key = dc.country_key
                JOIN dim_indicator di ON f.indicator_key = di.indicator_key
                JOIN dim_date dd ON f.date_key = dd.date_key
                WHERE di.indicator_code = ? AND dc.iso3_code = ? AND f.value IS NOT NULL
                """,
                [code, iso3],
            ).fetchone()
            total = row[0] or 0
            observed_count = row[1] or 0
            imputed_count = row[2] or 0
            unit = _indicator_unit(conn, code)
            metadata = build_metadata(
                unit, total=total, imputed=imputed_count
            )
            return _attach_metadata({
                "indicator": {"code": code, "name": name, "unit": unit},
                "country": country_name,
                "iso3": iso3,
                "observations": total,
                "observed": observed_count,
                "imputed": imputed_count,
                "observed_share": observed_count / total if total else None,
                "first_year": row[3],
                "last_year": row[4],
            }, metadata)

        rows = conn.execute(
            """
            SELECT dc.iso3_code, dc.country_name,
                   COUNT(*),
                   SUM(CASE WHEN NOT COALESCE(f.is_imputed, FALSE) THEN 1 ELSE 0 END),
                   SUM(CASE WHEN COALESCE(f.is_imputed, FALSE) THEN 1 ELSE 0 END),
                   MIN(dd.year), MAX(dd.year)
            FROM fact_indicators f
            JOIN dim_country dc ON f.country_key = dc.country_key
            JOIN dim_indicator di ON f.indicator_key = di.indicator_key
            JOIN dim_date dd ON f.date_key = dd.date_key
            WHERE di.indicator_code = ? AND f.value IS NOT NULL
            GROUP BY dc.iso3_code, dc.country_name
            ORDER BY dc.country_name
            """,
            [code],
        ).fetchall()
        unit = _indicator_unit(conn, code)
        metadata = build_metadata(
            unit,
            total=sum((r[2] or 0) for r in rows),
            imputed=sum((r[4] or 0) for r in rows),
        )
        return _attach_metadata({
            "indicator": {"code": code, "short_name": short, "name": name, "unit": unit},
            "countries": [
                {
                    "iso3": r[0],
                    "country": r[1],
                    "observations": r[2],
                    "observed": r[3] or 0,
                    "imputed": r[4] or 0,
                    "observed_share": (r[3] or 0) / r[2] if r[2] else None,
                    "first_year": r[5],
                    "last_year": r[6],
                }
                for r in rows
            ],
        }, metadata)

    if country:
        resolved = _resolve_country(conn, country)
        if not resolved:
            return _country_error(conn, country)
        iso3, country_name = resolved
        params: list = [iso3]
        pole_filter = ""
        if pole:
            pole_filter = " AND di.category = ?"
            params.append(pole)
        rows = conn.execute(
            f"""
            SELECT di.indicator_code, di.short_name, di.indicator_name, di.category,
                   di.unit,
                   COUNT(*),
                   SUM(CASE WHEN NOT COALESCE(f.is_imputed, FALSE) THEN 1 ELSE 0 END),
                   SUM(CASE WHEN COALESCE(f.is_imputed, FALSE) THEN 1 ELSE 0 END),
                   MIN(dd.year), MAX(dd.year)
            FROM fact_indicators f
            JOIN dim_country dc ON f.country_key = dc.country_key
            JOIN dim_indicator di ON f.indicator_key = di.indicator_key
            JOIN dim_date dd ON f.date_key = dd.date_key
            WHERE dc.iso3_code = ? AND f.value IS NOT NULL{pole_filter}
            GROUP BY di.indicator_code, di.short_name, di.indicator_name, di.category, di.unit
            ORDER BY di.category, di.indicator_name
            """,
            params,
        ).fetchall()
        units = {r[1]: r[4] for r in rows}
        metadata = build_metadata(
            None,
            total=sum((r[5] or 0) for r in rows),
            imputed=sum((r[7] or 0) for r in rows),
            units=units,
            warnings=[
                "Couverture multi-indicateurs : respecter l'unité propre à chaque "
                "indicateur, ne pas additionner des unités différentes."
            ],
        )
        return _attach_metadata({
            "country": country_name,
            "iso3": iso3,
            "indicators": [
                {
                    "code": r[0],
                    "short_name": r[1],
                    "name": r[2],
                    "pole": r[3],
                    "unit": r[4],
                    "observations": r[5],
                    "observed": r[6] or 0,
                    "imputed": r[7] or 0,
                    "observed_share": (r[6] or 0) / r[5] if r[5] else None,
                    "first_year": r[8],
                    "last_year": r[9],
                }
                for r in rows
            ],
        }, metadata)

    params = []
    pole_filter = ""
    if pole:
        pole_filter = " WHERE di.category = ?"
        params.append(pole)
    rows = conn.execute(
        f"""
        SELECT di.category,
               COUNT(DISTINCT di.indicator_key),
               COUNT(*),
               SUM(CASE WHEN NOT COALESCE(f.is_imputed, FALSE) THEN 1 ELSE 0 END),
               SUM(CASE WHEN COALESCE(f.is_imputed, FALSE) THEN 1 ELSE 0 END),
               MIN(dd.year), MAX(dd.year)
        FROM fact_indicators f
        JOIN dim_indicator di ON f.indicator_key = di.indicator_key
        JOIN dim_date dd ON f.date_key = dd.date_key
        {pole_filter}
        GROUP BY di.category
        ORDER BY di.category
        """,
        params,
    ).fetchall()
    metadata = build_metadata(
        None,
        total=sum((r[2] or 0) for r in rows),
        imputed=sum((r[4] or 0) for r in rows),
        warnings=[
            "Couverture multi-indicateurs : respecter l'unité propre à chaque "
            "indicateur, ne pas additionner des unités différentes."
        ],
    )
    return _attach_metadata({
        "poles": [
            {
                "pole": r[0],
                "indicators": r[1],
                "observations": r[2],
                "observed": r[3] or 0,
                "imputed": r[4] or 0,
                "first_year": r[5],
                "last_year": r[6],
            }
            for r in rows
        ],
    }, metadata)


def get_country_intelligence_tool(
    conn: duckdb.DuckDBPyConnection,
    country: str,
) -> dict:
    """Digital-twin scores, ranks, headline values and reliable projections."""
    resolved = _resolve_country(conn, country)
    if not resolved:
        return _country_error(conn, country)
    iso3, name = resolved
    data = compute_country_intelligence(conn, iso3)
    if not data:
        return {"error": f"Aucune intelligence disponible pour {name} ({iso3})."}
    return data


def search_documentation_tool(
    conn: duckdb.DuckDBPyConnection,  # unused: keeps the dispatch signature uniform
    query: str,
    top_k: int = 3,
) -> dict:
    """Retrieve methodology passages from the project documentation."""
    return search_documentation(query, top_k=top_k)


def search_reference_tool(
    conn: duckdb.DuckDBPyConnection,  # unused: keeps the dispatch signature uniform
    query: str,
    language: str | None = None,
    top_k: int = 3,
) -> dict:
    """Retrieve attributed encyclopedic context for general-knowledge questions."""
    return search_reference(query, language=language, top_k=top_k)


def run_sql_tool(
    conn: duckdb.DuckDBPyConnection,
    sql: str,
    max_rows: int = 200,
    sql_budget: SQLAttemptBudget | None = None,
) -> dict:
    """Run a guarded, read-only SELECT against the warehouse."""
    return run_readonly_sql(conn, sql, max_rows=max_rows, budget=sql_budget)


def _resolved_iso3s(
    conn: duckdb.DuckDBPyConnection,
    countries: list[str] | None,
    limit: int,
) -> list[str]:
    iso3s: list[str] = []
    for country in countries or []:
        row = _resolve_country(conn, country)
        if row and row[0] not in iso3s:
            iso3s.append(row[0])
        if len(iso3s) >= limit:
            break
    return iso3s


def _country_names(
    conn: duckdb.DuckDBPyConnection,
    iso3s: list[str],
) -> dict[str, str]:
    if not iso3s:
        return {}
    placeholders = ",".join("?" for _ in iso3s)
    rows = conn.execute(
        f"SELECT iso3_code, country_name FROM dim_country WHERE iso3_code IN ({placeholders})",
        iso3s,
    ).fetchall()
    return {row[0]: row[1] for row in rows}


def _values_for_countries(
    conn: duckdb.DuckDBPyConnection,
    code: str,
    iso3s: list[str],
    year: int | None = None,
) -> list[dict]:
    """Latest value per selected country (or a precise year), sorted desc."""
    if not iso3s:
        return []
    placeholders = ",".join("?" for _ in iso3s)
    if year is not None:
        query = f"""
            SELECT dc.country_name, dc.iso3_code, f.value, f.is_imputed, dd.year
            FROM fact_indicators f
            JOIN dim_country dc ON f.country_key = dc.country_key
            JOIN dim_indicator di ON f.indicator_key = di.indicator_key
            JOIN dim_date dd ON f.date_key = dd.date_key
            WHERE di.indicator_code = ? AND dc.iso3_code IN ({placeholders})
              AND dd.year = ? AND f.value IS NOT NULL
            ORDER BY f.value DESC
        """
        rows = conn.execute(query, [code, *iso3s, year]).fetchall()
    else:
        query = f"""
            WITH latest AS (
                SELECT dc.country_name, dc.iso3_code, f.value, f.is_imputed, dd.year,
                       ROW_NUMBER() OVER (PARTITION BY dc.iso3_code ORDER BY dd.year DESC) AS rn
                FROM fact_indicators f
                JOIN dim_country dc ON f.country_key = dc.country_key
                JOIN dim_indicator di ON f.indicator_key = di.indicator_key
                JOIN dim_date dd ON f.date_key = dd.date_key
                WHERE di.indicator_code = ? AND dc.iso3_code IN ({placeholders})
                  AND f.value IS NOT NULL
            )
            SELECT country_name, iso3_code, value, is_imputed, year FROM latest
            WHERE rn = 1
            ORDER BY value DESC
        """
        rows = conn.execute(query, [code, *iso3s]).fetchall()
    return [
        {
            "country": row[0],
            "iso3": row[1],
            "value": row[2],
            "year": row[4],
            "nature": "imputée" if row[3] else "observée",
        }
        for row in rows
    ]


def _matrix_rows(
    conn: duckdb.DuckDBPyConnection,
    code: str,
    iso3s: list[str],
    year_from: int | None,
    year_to: int | None,
) -> list[tuple]:
    if not iso3s:
        return []
    placeholders = ",".join("?" for _ in iso3s)
    query = f"""
        SELECT dc.iso3_code, dc.country_name, dd.year, f.value, f.is_imputed
        FROM fact_indicators f
        JOIN dim_country dc ON f.country_key = dc.country_key
        JOIN dim_indicator di ON f.indicator_key = di.indicator_key
        JOIN dim_date dd ON f.date_key = dd.date_key
        WHERE di.indicator_code = ? AND dc.iso3_code IN ({placeholders})
          AND f.value IS NOT NULL
    """
    params: list = [code, *iso3s]
    if year_from is not None:
        query += " AND dd.year >= ?"
        params.append(year_from)
    if year_to is not None:
        query += " AND dd.year <= ?"
        params.append(year_to)
    query += " ORDER BY dd.year, dc.country_name"
    return conn.execute(query, params).fetchall()


def _matrix_selection(
    conn: duckdb.DuckDBPyConnection,
    params: dict,
    code: str,
    top_n: int,
    order: str,
    year: int | None,
) -> tuple[list[str], dict, dict | None]:
    """Resolve selected countries and metadata for matrix-like charts."""
    explicit = _resolved_iso3s(conn, params.get("countries"), 54) if params.get("countries") else []
    unit = _indicator_unit(conn, code)
    if explicit:
        rows = _values_for_countries(conn, code, explicit, year)
        if not rows:
            return [], {}, None
        natures = [row["nature"] for row in rows]
        metadata = build_metadata(unit, natures=natures)
        return [row["iso3"] for row in rows], metadata, None
    ranking = get_indicator_ranking(
        conn, code, top_n=max(1, min(top_n, 54)), order=order, year=year
    )
    if ranking.get("error"):
        return [], {}, ranking
    rows = ranking.get("ranking") or []
    if not rows:
        return [], ranking.get("metadata") or build_metadata(unit), None
    return [row["iso3"] for row in rows], ranking.get("metadata") or build_metadata(unit), None


def _category_rows(
    conn: duckdb.DuckDBPyConnection,
    code: str,
    countries: list[str] | None,
    year: int | None,
    top_n: int,
    order: str,
) -> tuple[list[dict], dict, dict | None]:
    """Country rows for a single-indicator snapshot (explicit or ranking)."""
    explicit = _resolved_iso3s(conn, countries, 54) if countries else []
    if explicit:
        rows = _values_for_countries(conn, code, explicit, year)
        if rows and order == "asc":
            rows = list(reversed(rows))
        metadata = (
            build_metadata(_indicator_unit(conn, code), natures=[row["nature"] for row in rows])
            if rows
            else {}
        )
        return rows, metadata, None
    ranking = get_indicator_ranking(
        conn, code, top_n=max(1, min(top_n, 54)), order=order, year=year
    )
    if ranking.get("error"):
        return [], {}, ranking
    rows = ranking.get("ranking") or []
    metadata = ranking.get("metadata") or build_metadata(_indicator_unit(conn, code))
    return rows, metadata, None


def _histogram_bins(
    values: list[float], *, max_bins: int = 8
) -> tuple[list[str], list[int]]:
    """Equal-width histogram bins (Sturges-like count) for *values*."""
    if not values:
        return [], []
    low, high = min(values), max(values)
    if high <= low:
        return [f"{low:.4g}"], [len(values)]
    count = len(values)
    bins = max(3, min(max_bins, int(math.ceil(math.log2(count) + 1))))
    width = (high - low) / bins
    counts = [0] * bins
    for value in values:
        index = int((value - low) / width)
        if index >= bins:
            index = bins - 1
        counts[index] += 1

    def fmt(number: float) -> str:
        return f"{number:.4g}"

    labels = [
        f"{fmt(low + index * width)} – {fmt(low + (index + 1) * width)}"
        for index in range(bins)
    ]
    return labels, counts


def _quantile(sorted_values: list[float], fraction: float) -> float:
    if len(sorted_values) == 1:
        return float(sorted_values[0])
    position = (len(sorted_values) - 1) * fraction
    lower = int(math.floor(position))
    upper = int(math.ceil(position))
    weight = position - lower
    return sorted_values[lower] * (1.0 - weight) + sorted_values[upper] * weight


def _box_summary(values: list[float]) -> dict:
    """Tukey five-number summary (whiskers at 1.5×IQR) plus outliers."""
    ordered = sorted(float(value) for value in values if value is not None)
    q1 = _quantile(ordered, 0.25)
    median = _quantile(ordered, 0.5)
    q3 = _quantile(ordered, 0.75)
    iqr = q3 - q1
    low_fence = q1 - 1.5 * iqr
    high_fence = q3 + 1.5 * iqr
    inliers = [value for value in ordered if low_fence <= value <= high_fence]
    if not inliers:
        inliers, outliers = ordered, []
    else:
        outliers = [value for value in ordered if value < low_fence or value > high_fence]
    return {
        "min": min(inliers),
        "q1": q1,
        "median": median,
        "q3": q3,
        "max": max(inliers),
        "outliers": outliers,
    }


def _build_chart_result(conn: duckdb.DuckDBPyConnection, params: dict) -> dict:
    requested_kind = str(params.get("kind") or "line").strip().lower()
    locale = params.get("locale")
    if locale not in (None, "fr", "en"):
        return {"error": "Langue de graphique invalide (fr ou en)."}
    theme = params.get("theme") or "light"
    if theme not in SUPPORTED_THEMES:
        return {"error": f"Thème inconnu : {theme!r} (light ou dark)."}
    if requested_kind == "auto":
        kind = recommend_from_arguments(params)
    else:
        kind = requested_kind
    if kind not in SUPPORTED_KINDS:
        return {
            "error": (
                f"Type de graphique inconnu : {params.get('kind')!r}. "
                f"Types acceptés : {', '.join(SUPPORTED_KINDS)}."
            )
        }

    indicator = params.get("indicator")
    countries = params.get("countries")
    year_from = params.get("year_from")
    year_to = params.get("year_to")
    year = params.get("year")
    top_n = int(params.get("top_n") or 10)
    order = str(params.get("order") or "desc").lower()
    if order not in {"asc", "desc"}:
        order = "desc"
    title = params.get("title")
    orientation = params.get("orientation")
    french = locale != "en"

    if kind in {"line", "area"}:
        if not indicator:
            return {"error": "Précise un indicateur pour ce graphique."}
        ind = _resolve_indicator(conn, indicator)
        if not ind:
            return _indicator_error(conn, indicator)
        code, name, short = ind
        if not countries:
            return {"error": "Précise au moins un pays (nom ou code ISO3)."}
        iso3s = _resolved_iso3s(conn, countries, 6)
        if not iso3s:
            return {"error": f"Aucun des pays {countries!r} n'a été reconnu."}
        ts = get_indicator_timeseries(
            conn, code, iso3s, year_from=year_from, year_to=year_to, include_imputed=True
        )
        if ts.get("error"):
            return ts
        series_map = ts.get("series") or {}
        if not series_map:
            return {"error": "Aucune donnée pour cette sélection."}
        all_years = sorted(
            {point["year"] for points in series_map.values() for point in points}
        )
        lookup = {
            label: {point["year"]: point["value"] for point in points}
            for label, points in series_map.items()
        }
        series = [
            (label, [lookup[label].get(item) for item in all_years])
            for label in sorted(series_map)
        ]
        metadata = ts.get("metadata") or build_metadata(ts.get("indicator", {}).get("unit"))
        unit = metadata.get("unit")
        builder = build_line_spec if kind == "line" else build_area_spec
        chart = builder(
            [str(item) for item in all_years],
            series,
            title=title
            or (
                f"{name} — évolution"
                if kind == "line" and french
                else f"{name} — trend"
                if kind == "line"
                else f"{name} — aire"
                if french
                else f"{name} — area"
            ),
            subtitle=unit,
            unit=unit,
            source=ts.get("indicator", {}).get("source") or indicator_source(code),
            status=metadata.get("status"),
            locale=locale,
            period=format_period(year_from, year_to),
            theme=theme,
            provenance={
                "indicator": code,
                "countries": iso3s,
                "year_from": year_from,
                "year_to": year_to,
                "top_n": top_n,
                "order": order,
            },
        )
        return _attach_metadata({"chart": chart}, metadata)

    if kind == "bar":
        if not indicator:
            return {"error": "Précise un indicateur pour ce graphique."}
        ind = _resolve_indicator(conn, indicator)
        if not ind:
            return _indicator_error(conn, indicator)
        code, name, short = ind
        resolved_orientation = orientation or "vertical"
        if resolved_orientation not in {"vertical", "horizontal"}:
            return {"error": "Orientation invalide (vertical ou horizontal)."}
        explicit = _resolved_iso3s(conn, countries, 54) if countries else []
        if explicit:
            rows = _values_for_countries(conn, code, explicit, year)
            if not rows:
                return {"error": "Aucune donnée disponible pour cette sélection."}
            if order == "asc":
                rows = list(reversed(rows))
            metadata = build_metadata(
                _indicator_unit(conn, code), natures=[row["nature"] for row in rows]
            )
            selected = [row["iso3"] for row in rows]
        else:
            ranking = get_indicator_ranking(
                conn, code, top_n=max(1, min(top_n, 54)), order=order, year=year
            )
            if ranking.get("error"):
                return ranking
            rows = ranking.get("ranking") or []
            metadata = ranking.get("metadata") or build_metadata(_indicator_unit(conn, code))
            selected = [row["iso3"] for row in rows]
        if not rows:
            return {"error": "Aucune donnée disponible pour ce classement."}
        unit = metadata.get("unit")
        resolved_year = rows[0].get("year")
        if title is None:
            if french:
                label = f"année {resolved_year}" if resolved_year else "dernière année"
            else:
                label = str(resolved_year) if resolved_year else "latest year"
            title = f"{name} — {label}"
        chart = build_bar_spec(
            [row["country"] for row in rows],
            [row["value"] for row in rows],
            series_label=name,
            title=title,
            subtitle=unit,
            unit=unit,
            source=indicator_source(code),
            orientation=resolved_orientation,
            status=metadata.get("status"),
            locale=locale,
            period=str(year) if year is not None else None,
            theme=theme,
            provenance={
                "indicator": code,
                "countries": selected,
                "year": year,
                "top_n": top_n,
                "order": order,
            },
        )
        return _attach_metadata({"chart": chart}, metadata)

    if kind in {"stacked_bar", "heatmap"}:
        if not indicator:
            return {"error": "Précise un indicateur pour ce graphique."}
        ind = _resolve_indicator(conn, indicator)
        if not ind:
            return _indicator_error(conn, indicator)
        code, name, short = ind
        year_from_eff = year_from if year_from is not None else year
        year_to_eff = year_to if year_to is not None else year
        iso3s, metadata, failed = _matrix_selection(
            conn, params, code, top_n, order, year
        )
        if failed is not None:
            return failed
        if not iso3s:
            return {"error": "Aucune donnée disponible pour cette sélection."}
        rows = _matrix_rows(conn, code, iso3s, year_from_eff, year_to_eff)
        if not rows:
            return {"error": "Aucune donnée pour cette sélection."}
        all_years = sorted({row[2] for row in rows})
        if year_from is None and year_to is None:
            all_years = all_years[-8:]
            allowed_years = set(all_years)
            rows = [row for row in rows if row[2] in allowed_years]
        unit = _indicator_unit(conn, code)
        names = _country_names(conn, iso3s)
        natures = ["imputée" if row[4] else "observée" for row in rows]
        chart_metadata = build_metadata(
            unit,
            natures=natures,
            series_incomplete=len({(row[0], row[2]) for row in rows})
            < len(iso3s) * len(all_years),
        )
        provenance = {
            "indicator": code,
            "countries": iso3s,
            "year_from": year_from,
            "year_to": year_to,
            "year": year,
            "top_n": top_n,
            "order": order,
        }
        if kind == "stacked_bar":
            values = {(row[0], row[2]): row[3] for row in rows}
            series = [
                (
                    str(item),
                    [values.get((iso3, item)) for iso3 in iso3s],
                )
                for item in all_years
            ]
            chart = build_stacked_bar_spec(
                [names.get(iso3, iso3) for iso3 in iso3s],
                series,
                title=title
                or (f"{name} — empilé" if french else f"{name} — stacked"),
                subtitle=unit,
                unit=unit,
                source=indicator_source(code),
                orientation=orientation,
                status=chart_metadata.get("status"),
                locale=locale,
                period=format_period(year_from_eff, year_to_eff),
                theme=theme,
                provenance=provenance,
            )
        else:
            cells = [
                {"x": str(row[2]), "y": row[1], "value": row[3]}
                for row in rows
            ]
            chart = build_heatmap_spec(
                cells,
                x_label="Année" if french else "Year",
                y_label="Pays" if french else "Country",
                title=title
                or (
                    f"{name} — carte de chaleur"
                    if french
                    else f"{name} — heatmap"
                ),
                subtitle=unit,
                unit=unit,
                source=indicator_source(code),
                status=chart_metadata.get("status"),
                locale=locale,
                period=format_period(year_from_eff, year_to_eff),
                theme=theme,
                provenance=provenance,
            )
        return _attach_metadata({"chart": chart}, chart_metadata)

    if kind in {"scatter", "bubble"}:
        indicator_x = params.get("indicator_x")
        indicator_y = params.get("indicator_y")
        indicator_size = params.get("indicator_size")
        if not indicator_x or not indicator_y:
            return {"error": "Un nuage de points nécessite indicator_x et indicator_y."}
        if kind == "bubble" and not indicator_size:
            return {"error": "Un graphique à bulles nécessite indicator_size."}
        filter_iso3s = _resolved_iso3s(conn, countries, 54) if countries else None
        corr = get_correlation(
            conn, indicator_x, indicator_y, year=year, countries=filter_iso3s
        )
        if corr.get("error"):
            return corr
        points = list(corr.get("points") or [])
        if not points:
            return {"error": "Aucun pays ne possède les deux indicateurs sur cette année."}
        code_x = corr["indicator_x"]["code"]
        title_default = f"{corr['indicator_x']['name']} vs {corr['indicator_y']['name']}"
        subtitle = (
            f"Année {corr.get('year')} · r = {corr.get('pearson_r')}"
            if french
            else f"Year {corr.get('year')} · r = {corr.get('pearson_r')}"
        )
        metadata = dict(corr.get("metadata") or build_metadata(None))
        provenance = {
            "indicator_x": code_x,
            "indicator_y": corr["indicator_y"]["code"],
            "countries": [point["iso3"] for point in points],
            "year": corr.get("year"),
            "top_n": top_n,
            "order": order,
        }
        if kind == "scatter":
            scatter_points = [
                {"x": point.get("x"), "y": point.get("y"), "label": point.get("country") or point.get("iso3")}
                for point in points
            ]
            chart = build_scatter_spec(
                scatter_points,
                x_label=corr["indicator_x"]["name"],
                y_label=corr["indicator_y"]["name"],
                x_unit=corr["indicator_x"].get("unit"),
                y_unit=corr["indicator_y"].get("unit"),
                title=title or title_default,
                subtitle=subtitle,
                source=indicator_source(code_x),
                status=metadata.get("status"),
                locale=locale,
                period=str(corr.get("year")) if corr.get("year") is not None else None,
                theme=theme,
                provenance=provenance,
            )
            return _attach_metadata({"chart": chart}, metadata)

        size_ind = _resolve_indicator(conn, indicator_size)
        if not size_ind:
            return _indicator_error(conn, indicator_size)
        size_code, size_name, size_short = size_ind
        size_unit = _indicator_unit(conn, size_code)
        size_rows = _values_for_countries(
            conn,
            size_code,
            [point["iso3"] for point in points],
            corr.get("year"),
        )
        sizes = {row["iso3"]: row["value"] for row in size_rows}
        bubble_points = [
            {
                "x": point.get("x"),
                "y": point.get("y"),
                "size": sizes.get(point["iso3"]),
                "label": point.get("country") or point.get("iso3"),
            }
            for point in points
            if sizes.get(point["iso3"]) is not None
        ]
        if not bubble_points:
            return {"error": "Aucun pays ne possède les trois indicateurs sur cette année."}
        if len(bubble_points) < len(points):
            warnings = list(metadata.get("warnings") or [])
            warnings.append(
                "Graphique à bulles incomplet : certains pays n'ont pas de valeur "
                "pour l'indicateur de taille."
            )
            metadata["warnings"] = warnings
            metadata["series_incomplete"] = True
        provenance["indicator_size"] = size_code
        chart = build_bubble_spec(
            bubble_points,
            x_label=corr["indicator_x"]["name"],
            y_label=corr["indicator_y"]["name"],
            size_label=size_name,
            x_unit=corr["indicator_x"].get("unit"),
            y_unit=corr["indicator_y"].get("unit"),
            size_unit=size_unit,
            title=title or title_default,
            subtitle=subtitle,
            source=indicator_source(code_x),
            status=metadata.get("status"),
            locale=locale,
            period=str(corr.get("year")) if corr.get("year") is not None else None,
            theme=theme,
            provenance=provenance,
        )
        return _attach_metadata({"chart": chart}, metadata)

    if kind == "pie":
        if not indicator:
            return {"error": "Précise un indicateur pour ce camembert."}
        ind = _resolve_indicator(conn, indicator)
        if not ind:
            return _indicator_error(conn, indicator)
        code, name, short = ind
        rows, metadata, failed = _category_rows(conn, code, countries, year, top_n, order)
        if failed is not None:
            return failed
        if not rows:
            return {"error": "Aucune donnée disponible pour cette répartition."}
        negative = [row["country"] for row in rows if row["value"] < 0]
        if negative:
            return {
                "error": (
                    "Un camembert exige des valeurs positives ou nulles ; valeurs "
                    f"négatives pour : {', '.join(negative[:5])}. Utilise un graphique "
                    "en barres à la place."
                )
            }
        unit = metadata.get("unit")
        chart = build_pie_spec(
            [row["country"] for row in rows],
            [row["value"] for row in rows],
            series_label=name,
            title=title
            or (f"{name} — répartition" if french else f"{name} — share"),
            subtitle=unit,
            unit=unit,
            source=indicator_source(code),
            status=metadata.get("status"),
            locale=locale,
            period=str(year) if year is not None else None,
            theme=theme,
            provenance={
                "indicator": code,
                "countries": [row["iso3"] for row in rows],
                "year": year,
                "top_n": top_n,
                "order": order,
            },
        )
        return _attach_metadata({"chart": chart}, metadata)

    if kind == "histogram":
        if not indicator:
            return {"error": "Précise un indicateur pour cet histogramme."}
        ind = _resolve_indicator(conn, indicator)
        if not ind:
            return _indicator_error(conn, indicator)
        code, name, short = ind
        rows, metadata, failed = _category_rows(
            conn,
            code,
            countries,
            year,
            54 if not countries else top_n,
            order,
        )
        if failed is not None:
            return failed
        values = [float(row["value"]) for row in rows if row.get("value") is not None]
        if not values:
            return {"error": "Aucune donnée disponible pour cet histogramme."}
        labels, counts = _histogram_bins(values)
        unit = metadata.get("unit")
        subtitle = (
            f"Nombre de pays par classe · {unit}"
            if french and unit
            else "Nombre de pays par classe"
            if french
            else f"Countries per bin · {unit}"
            if unit
            else "Countries per bin"
        )
        chart = build_histogram_spec(
            labels,
            counts,
            series_label="Pays" if french else "Countries",
            title=title
            or (f"{name} — distribution" if french else f"{name} — histogram"),
            subtitle=subtitle,
            source=indicator_source(code),
            status=metadata.get("status"),
            locale=locale,
            period=str(year) if year is not None else None,
            theme=theme,
            provenance={
                "indicator": code,
                "countries": [row["iso3"] for row in rows],
                "year": year,
                "top_n": top_n,
                "order": order,
            },
        )
        return _attach_metadata({"chart": chart}, metadata)

    if kind == "box":
        if not indicator:
            return {"error": "Précise un indicateur pour cette boîte à moustache."}
        ind = _resolve_indicator(conn, indicator)
        if not ind:
            return _indicator_error(conn, indicator)
        code, name, short = ind
        unit = _indicator_unit(conn, code)
        explicit = _resolved_iso3s(conn, countries, 12) if countries else []
        if explicit:
            rows = _matrix_rows(conn, code, explicit, year_from, year_to)
            if not rows:
                return {"error": "Aucune donnée pour cette boîte à moustache."}
            years = sorted({row[2] for row in rows})
            if year_from is None and year_to is None and len(years) > 10:
                keep = set(years[-10:])
                rows = [row for row in rows if row[2] in keep]
                years = sorted(keep)
            names = _country_names(conn, explicit)
            grouped: dict[str, list[float]] = {}
            ordered_iso3s: list[str] = []
            for iso3, _cname, _yr, value, _imputed in rows:
                if iso3 not in grouped:
                    grouped[iso3] = []
                    ordered_iso3s.append(iso3)
                grouped[iso3].append(float(value))
            boxes = [
                {"label": names.get(iso3, iso3), **_box_summary(grouped[iso3])}
                for iso3 in ordered_iso3s
            ]
            selected_iso3s = ordered_iso3s
            period = format_period(years[0], years[-1])
            default_title = (
                f"{name} — distribution par pays"
                if french
                else f"{name} — distribution by country"
            )
        else:
            ranking = get_indicator_ranking(
                conn, code, top_n=max(1, min(top_n, 54)), order="desc", year=year
            )
            if ranking.get("error"):
                return ranking
            ranking_rows = ranking.get("ranking") or []
            if not ranking_rows:
                return {"error": "Aucune donnée pour cette boîte à moustache."}
            selected_iso3s = [row["iso3"] for row in ranking_rows]
            rows = _matrix_rows(conn, code, selected_iso3s, year_from, year_to)
            if not rows:
                return {"error": "Aucune donnée pour cette boîte à moustache."}
            years = sorted({row[2] for row in rows})
            if year_from is None and year_to is None and len(years) > 8:
                keep = set(years[-8:])
                rows = [row for row in rows if row[2] in keep]
                years = sorted(keep)
            grouped_by_year: dict[int, list[float]] = {}
            for _iso3, _cname, yr, value, _imputed in rows:
                grouped_by_year.setdefault(yr, []).append(float(value))
            boxes = [
                {"label": str(yr), **_box_summary(grouped_by_year[yr])}
                for yr in sorted(grouped_by_year)
            ]
            period = format_period(years[0], years[-1])
            default_title = (
                f"{name} — distribution par année"
                if french
                else f"{name} — distribution by year"
            )
        metadata = build_metadata(
            unit, natures=["imputée" if row[4] else "observée" for row in rows]
        )
        chart = build_box_spec(
            boxes,
            title=title or default_title,
            subtitle=unit,
            unit=unit,
            source=indicator_source(code),
            status=metadata.get("status"),
            locale=locale,
            period=period,
            theme=theme,
            provenance={
                "indicator": code,
                "countries": selected_iso3s,
                "year": year,
                "year_from": year_from,
                "year_to": year_to,
                "top_n": top_n,
                "order": order,
            },
        )
        return _attach_metadata({"chart": chart}, metadata)

    if kind == "treemap":
        if not indicator:
            return {"error": "Précise un indicateur pour ce graphique."}
        ind = _resolve_indicator(conn, indicator)
        if not ind:
            return _indicator_error(conn, indicator)
        code, name, short = ind
        explicit = _resolved_iso3s(conn, countries, 54) if countries else []
        if explicit:
            rows = _values_for_countries(conn, code, explicit, year)
            if not rows:
                return {"error": "Aucune donnée disponible pour cette sélection."}
            rows.sort(key=lambda row: row["value"], reverse=True)
            metadata = build_metadata(
                _indicator_unit(conn, code), natures=[row["nature"] for row in rows]
            )
        else:
            ranking = get_indicator_ranking(
                conn, code, top_n=max(1, min(top_n, 54)), order="desc", year=year
            )
            if ranking.get("error"):
                return ranking
            rows = ranking.get("ranking") or []
            metadata = ranking.get("metadata") or build_metadata(_indicator_unit(conn, code))
        if not rows:
            return {"error": "Aucune donnée disponible pour cette répartition."}
        negative = [row["country"] for row in rows if row["value"] < 0]
        if negative:
            return {
                "error": (
                    "Un treemap exige des valeurs positives ou nulles ; valeurs "
                    f"négatives pour : {', '.join(negative[:5])}. Utilise un graphique "
                    "en barres à la place."
                )
            }
        unit = metadata.get("unit")
        chart = build_treemap_spec(
            [{"label": row["country"], "value": row["value"]} for row in rows],
            title=title
            or (f"{name} — répartition" if french else f"{name} — breakdown"),
            subtitle=unit,
            unit=unit,
            source=indicator_source(code),
            status=metadata.get("status"),
            locale=locale,
            period=str(year) if year is not None else None,
            theme=theme,
            provenance={
                "indicator": code,
                "countries": [row["iso3"] for row in rows],
                "year": year,
                "top_n": top_n,
                "order": order,
            },
        )
        return _attach_metadata({"chart": chart}, metadata)

    if kind == "radar":
        if not indicator:
            return {"error": "Précise un indicateur pour ce graphique."}
        ind = _resolve_indicator(conn, indicator)
        if not ind:
            return _indicator_error(conn, indicator)
        code, name, short = ind
        explicit = _resolved_iso3s(conn, countries, 8) if countries else []
        if explicit:
            rows = _values_for_countries(conn, code, explicit, year)
            if not rows:
                return {"error": "Aucune donnée disponible pour cette sélection."}
            metadata = build_metadata(
                _indicator_unit(conn, code), natures=[row["nature"] for row in rows]
            )
        else:
            ranking = get_indicator_ranking(
                conn, code, top_n=max(3, min(top_n, 6)), order=order, year=year
            )
            if ranking.get("error"):
                return ranking
            rows = ranking.get("ranking") or []
            metadata = ranking.get("metadata") or build_metadata(_indicator_unit(conn, code))
        if len(rows) < 3:
            return {"error": "Un radar nécessite au moins 3 pays avec une valeur."}
        unit = metadata.get("unit")
        chart = build_radar_spec(
            [row["country"] for row in rows],
            [(name, [row["value"] for row in rows])],
            title=title
            or (
                f"{name} — profil comparatif"
                if french
                else f"{name} — comparison profile"
            ),
            subtitle=unit,
            unit=unit,
            source=indicator_source(code),
            status=metadata.get("status"),
            locale=locale,
            period=str(year) if year is not None else None,
            theme=theme,
            provenance={
                "indicator": code,
                "countries": [row["iso3"] for row in rows],
                "year": year,
                "top_n": top_n,
                "order": order,
            },
        )
        return _attach_metadata({"chart": chart}, metadata)

    if kind == "choropleth":
        if not indicator:
            return {"error": "Précise un indicateur pour cette carte."}
        ind = _resolve_indicator(conn, indicator)
        if not ind:
            return _indicator_error(conn, indicator)
        code, name, short = ind
        explicit = _resolved_iso3s(conn, countries, 54) if countries else []
        if explicit:
            rows = _values_for_countries(conn, code, explicit, year)
            if not rows:
                return {"error": "Aucune donnée disponible pour cette carte."}
            metadata = build_metadata(
                _indicator_unit(conn, code), natures=[row["nature"] for row in rows]
            )
        else:
            ranking = get_indicator_ranking(
                conn, code, top_n=54, order="desc", year=year
            )
            if ranking.get("error"):
                return ranking
            rows = ranking.get("ranking") or []
            metadata = ranking.get("metadata") or build_metadata(_indicator_unit(conn, code))
        if not rows:
            return {"error": "Aucune donnée disponible pour cette carte."}
        unit = metadata.get("unit")
        chart = build_choropleth_spec(
            [
                {"iso3": row["iso3"], "label": row["country"], "value": row["value"]}
                for row in rows
            ],
            title=title or (f"{name} — carte" if french else f"{name} — map"),
            subtitle=unit,
            unit=unit,
            source=indicator_source(code),
            status=metadata.get("status"),
            locale=locale,
            period=str(year) if year is not None else None,
            theme=theme,
            provenance={
                "indicator": code,
                "countries": [row["iso3"] for row in rows],
                "year": year,
                "top_n": top_n,
                "order": order,
            },
        )
        return _attach_metadata({"chart": chart}, metadata)

    if kind == "kpi":
        if indicator:
            ind = _resolve_indicator(conn, indicator)
            if not ind:
                return _indicator_error(conn, indicator)
            code, name, short = ind
            explicit = _resolved_iso3s(conn, countries, 54) if countries else []
            if explicit:
                rows = _values_for_countries(conn, code, explicit, year)
                if not rows:
                    return {"error": "Aucune donnée disponible pour ces indicateurs clés."}
                if order == "asc":
                    rows = list(reversed(rows))
                metadata = build_metadata(
                    _indicator_unit(conn, code), natures=[row["nature"] for row in rows]
                )
            else:
                ranking = get_indicator_ranking(
                    conn, code, top_n=max(1, min(top_n, 24)), order=order, year=year
                )
                if ranking.get("error"):
                    return ranking
                rows = ranking.get("ranking") or []
                metadata = ranking.get("metadata") or build_metadata(_indicator_unit(conn, code))
            if not rows:
                return {"error": "Aucune donnée disponible pour ces indicateurs clés."}
            unit = metadata.get("unit")
            kpis = [
                {
                    "label": row["country"],
                    "value": row["value"],
                    "unit": unit,
                    "year": row["year"],
                    "status": derive_status([row["nature"]]),
                }
                for row in rows
            ]
            chart = build_kpi_spec(
                kpis,
                title=title
                or (
                    f"{name} — indicateurs clés"
                    if french
                    else f"{name} — key figures"
                ),
                subtitle=unit,
                source=indicator_source(code),
                locale=locale,
                period=str(year) if year is not None else None,
                status=metadata.get("status"),
                theme=theme,
                provenance={
                    "indicator": code,
                    "countries": [row["iso3"] for row in rows],
                    "year": year,
                    "top_n": top_n,
                    "order": order,
                },
            )
            return _attach_metadata({"chart": chart}, metadata)

        if not countries:
            return {"error": "Précise un indicateur ou un pays pour des indicateurs clés."}
        profile = get_country_profile(conn, countries[0])
        if profile.get("error"):
            return profile
        items = []
        sources: set[str] = set()
        natures: list[str] = []
        for item in (profile.get("headline_indicators") or {}).values():
            if item.get("value") is None:
                continue
            items.append(
                {
                    "label": item.get("name") or "Indicateur",
                    "value": item["value"],
                    "unit": item.get("unit"),
                    "year": item.get("year"),
                    "status": derive_status([item.get("nature")]),
                }
            )
            natures.append(item.get("nature"))
            if item.get("source"):
                sources.add(str(item["source"]))
        if not items:
            return {"error": "Aucune valeur disponible pour ce pays."}
        metadata = profile.get("metadata") or build_metadata(None, natures=natures)
        chart = build_kpi_spec(
            items,
            title=title
            or (
                f"{profile['name']} — indicateurs clés"
                if french
                else f"{profile['name']} — key figures"
            ),
            source=", ".join(sorted(sources)) or "opendataviz",
            locale=locale,
            status=metadata.get("status"),
            theme=theme,
            provenance={"countries": [profile["iso3"]]},
        )
        return _attach_metadata({"chart": chart}, metadata)

    if kind == "table":
        if not indicator:
            return {"error": "Précise un indicateur pour ce tableau."}
        ind = _resolve_indicator(conn, indicator)
        if not ind:
            return _indicator_error(conn, indicator)
        code, name, short = ind
        explicit = _resolved_iso3s(conn, countries, 54) if countries else []
        if explicit:
            rows = _values_for_countries(conn, code, explicit, year)
            if not rows:
                return {"error": "Aucune donnée disponible pour ce tableau."}
            if order == "asc":
                rows = list(reversed(rows))
            metadata = build_metadata(
                _indicator_unit(conn, code), natures=[row["nature"] for row in rows]
            )
        else:
            ranking = get_indicator_ranking(
                conn, code, top_n=max(1, min(top_n, 54)), order=order, year=year
            )
            if ranking.get("error"):
                return ranking
            rows = ranking.get("ranking") or []
            metadata = ranking.get("metadata") or build_metadata(_indicator_unit(conn, code))
        if not rows:
            return {"error": "Aucune donnée disponible pour ce tableau."}
        unit = metadata.get("unit")
        if french:
            columns = [
                {"key": "country", "label": "Pays"},
                {"key": "iso3", "label": "Code ISO3"},
                {"key": "year", "label": "Année", "align": "right"},
                {"key": "value", "label": "Valeur", "unit": unit, "align": "right"},
                {"key": "status", "label": "Statut"},
            ]
        else:
            columns = [
                {"key": "country", "label": "Country"},
                {"key": "iso3", "label": "ISO3 code"},
                {"key": "year", "label": "Year", "align": "right"},
                {"key": "value", "label": "Value", "unit": unit, "align": "right"},
                {"key": "status", "label": "Status"},
            ]
        table_rows = [
            {
                "country": row["country"],
                "iso3": row["iso3"],
                "year": row["year"],
                "value": row["value"],
                "status": (
                    ("imputée" if row["nature"] == "imputée" else "observée")
                    if french
                    else ("imputed" if row["nature"] == "imputée" else "observed")
                ),
            }
            for row in rows
        ]
        chart = build_table_spec(
            columns,
            table_rows,
            title=title or (f"{name} — tableau" if french else f"{name} — table"),
            subtitle=unit,
            unit=unit,
            source=indicator_source(code),
            locale=locale,
            period=str(year) if year is not None else None,
            status=metadata.get("status"),
            theme=theme,
            provenance={
                "indicator": code,
                "countries": [row["iso3"] for row in rows],
                "year": year,
                "top_n": top_n,
                "order": order,
            },
        )
        return _attach_metadata({"chart": chart}, metadata)

    return {"error": f"Type de graphique non pris en charge : {kind!r}."}


def _render_chart(conn: duckdb.DuckDBPyConnection, params: dict) -> dict:
    try:
        return _build_chart_result(conn, params)
    except (ChartBuildError, ChartSpecError) as exc:
        return {"error": f"Graphique refusé : {exc}"}


def _mutate_chart_result(
    conn: duckdb.DuckDBPyConnection,
    base_chart: dict,
    modification: str,
) -> dict:
    if not isinstance(base_chart, dict):
        return {"error": "base_chart doit être une spécification de graphique JSON."}
    rebuilt_metadata: dict = {}

    def rebuild(spec: dict, action: dict) -> dict:
        kind = spec.get("kind")
        if kind == "kpi" and not spec.get("indicator"):
            raise MutationError(
                "L'ajout ou le retrait de pays n'est pas pris en charge pour un "
                "profil pays KPI."
            )
        current_countries = list(spec.get("countries") or [])
        if not current_countries:
            raise MutationError(
                "Ce graphique ne contient pas la liste des pays nécessaire à cette modification."
            )
        country_text = str(action.get("country") or "")
        resolved = _resolve_country(conn, country_text)
        if not resolved:
            raise MutationError(_country_error(conn, country_text).get("error", "Pays inconnu."))
        iso3, country_name = resolved
        if action.get("action") == "add_country":
            if iso3 in current_countries:
                raise MutationError(f"Le pays « {country_name} » est déjà présent dans ce graphique.")
            current_countries.append(iso3)
            maximum = 6 if kind in {"line", "area"} else 8 if kind == "radar" else 54
            if len(current_countries) > maximum:
                raise MutationError(
                    f"Ce graphique accepte au maximum {maximum} pays."
                )
        else:
            if iso3 not in current_countries:
                raise MutationError(f"Le pays « {country_name} » n'est pas présent dans ce graphique.")
            current_countries.remove(iso3)
            if not current_countries:
                raise MutationError("Le graphique doit conserver au moins un pays.")
        params = {
            "kind": kind,
            "indicator": spec.get("indicator"),
            "indicator_x": spec.get("indicator_x"),
            "indicator_y": spec.get("indicator_y"),
            "indicator_size": spec.get("indicator_size"),
            "countries": current_countries,
            "year": spec.get("year"),
            "year_from": spec.get("year_from"),
            "year_to": spec.get("year_to"),
            "top_n": spec.get("top_n"),
            "order": spec.get("order"),
            "title": spec.get("title"),
            "orientation": spec.get("orientation"),
            "locale": spec.get("locale"),
            "theme": spec.get("theme"),
        }
        result = _render_chart(conn, params)
        if result.get("error"):
            raise MutationError(str(result["error"]))
        chart = result["chart"]
        previous_scale = spec.get("value_scale")
        if previous_scale:
            scale_labels = {
                1e3: ("milliers", "thousands"),
                1e6: ("millions", "millions"),
                1e9: ("milliards", "billions"),
            }
            fr_label, en_label = scale_labels.get(
                float(previous_scale), ("échelle", "scale")
            )
            try:
                chart = apply_action(
                    chart,
                    {
                        "action": "scale",
                        "factor": float(previous_scale),
                        "fr_label": fr_label,
                        "en_label": en_label,
                    },
                )
            except MutationError as exc:
                raise MutationError(str(exc)) from None
        rebuilt_metadata.clear()
        rebuilt_metadata.update(result.get("metadata") or {})
        rebuilt_metadata["unit"] = chart.get("unit") or chart.get("y_unit")
        return chart

    actions: list[dict] = []
    try:
        actions = parse_mutation(modification)
    except MutationError:
        actions = []
    kind_actions = [action for action in actions if action["action"] == "set_kind"]
    other_actions = [action for action in actions if action["action"] != "set_kind"]
    target_kind = kind_actions[0]["kind"] if len(kind_actions) == 1 else None
    if (
        target_kind in {"pie", "histogram", "box"}
        and base_chart.get("indicator")
        and base_chart.get("kind") != target_kind
    ):
        # Distribution / part-to-whole kinds are rebuilt from the warehouse
        # instead of reinterpreting aggregated series values as counts or shares.
        params = {
            "kind": target_kind,
            "indicator": base_chart.get("indicator"),
            "countries": base_chart.get("countries"),
            "year": base_chart.get("year"),
            "year_from": base_chart.get("year_from"),
            "year_to": base_chart.get("year_to"),
            "top_n": base_chart.get("top_n"),
            "order": base_chart.get("order"),
            "title": base_chart.get("title"),
            "locale": base_chart.get("locale"),
            "theme": base_chart.get("theme"),
        }
        result = _render_chart(conn, params)
        if result.get("error"):
            return {"error": f"Modification refusée : {result['error']}"}
        chart = result["chart"]
        try:
            previous_scale = base_chart.get("value_scale")
            if previous_scale:
                scale_labels = {
                    1e3: ("milliers", "thousands"),
                    1e6: ("millions", "millions"),
                    1e9: ("milliards", "billions"),
                }
                fr_label, en_label = scale_labels.get(
                    float(previous_scale), ("échelle", "scale")
                )
                chart = apply_action(
                    chart,
                    {
                        "action": "scale",
                        "factor": float(previous_scale),
                        "fr_label": fr_label,
                        "en_label": en_label,
                    },
                )
            for action in other_actions:
                if action["action"] in {"scale", "set_order"}:
                    chart = apply_action(chart, action)
                else:
                    raise MutationError(
                        "Action non prise en charge lors du changement de type."
                    )
        except MutationError as exc:
            return {"error": f"Modification refusée : {exc}"}
        metadata = result.get("metadata") or build_metadata(
            chart.get("unit") or chart.get("y_unit")
        )
        metadata["unit"] = chart.get("unit") or chart.get("y_unit")
        return _attach_metadata({"chart": chart}, metadata)

    try:
        chart = mutate_chart_spec(base_chart, modification, rebuild=rebuild)
    except (MutationError, ChartSpecError) as exc:
        return {"error": f"Modification refusée : {exc}"}
    if rebuilt_metadata:
        metadata = rebuilt_metadata
    else:
        metadata = build_metadata(chart.get("unit"))
        if chart.get("status"):
            metadata["status"] = chart["status"]
    return _attach_metadata({"chart": chart}, metadata)


def make_chart(
    conn: duckdb.DuckDBPyConnection,
    kind: str = "line",
    indicator: str | None = None,
    countries: list[str] | None = None,
    year_from: int | None = None,
    year_to: int | None = None,
    year: int | None = None,
    top_n: int = 10,
    order: str = "desc",
    indicator_x: str | None = None,
    indicator_y: str | None = None,
    title: str | None = None,
    indicator_size: str | None = None,
    orientation: str | None = None,
    base_chart: dict | None = None,
    modification: str | None = None,
    locale: str | None = None,
    theme: str | None = None,
) -> dict:
    """Build a validated, portable chart specification from the warehouse.

    Fifteen validated kinds are supported: ``line``, ``area``, ``bar`` (vertical
    or horizontal), ``stacked_bar``, ``scatter``, ``bubble``, ``heatmap``,
    ``treemap``, ``radar``, ``choropleth``, ``pie`` (camembert / donut),
    ``histogram``, ``box`` (boîte à moustache), ``kpi`` and ``table``. The legacy
    ``line``/``bar``/``scatter`` calls stay compatible. ``kind="auto"`` asks the
    deterministic recommender; ``base_chart`` + ``modification`` applies a
    validated conversational mutation (``"ajoute le Ghana"``, ``"en
    histogramme"``, ``"en milliards"``).
    """
    if base_chart is not None or modification is not None:
        if base_chart is None or not modification:
            return {
                "error": "Pour modifier un graphique, fournis base_chart et modification."
            }
        return _mutate_chart_result(conn, base_chart, modification)
    params = {
        "kind": kind,
        "indicator": indicator,
        "countries": countries,
        "year_from": year_from,
        "year_to": year_to,
        "year": year,
        "top_n": top_n,
        "order": order,
        "indicator_x": indicator_x,
        "indicator_y": indicator_y,
        "indicator_size": indicator_size,
        "title": title,
        "orientation": orientation,
        "locale": locale,
        "theme": theme,
    }
    return _render_chart(conn, params)


TOOL_SCHEMAS = [
    {
        "type": "function",
        "function": {
            "name": "list_indicators",
            "description": f"Liste les indicateurs disponibles ({len(INDICATORS)} au total), optionnellement filtrés par pôle ({', '.join(POLES)}).",
            "parameters": {
                "type": "object",
                "properties": {"pole": {"type": "string", "description": ", ".join(POLES)}},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_countries",
            "description": "Liste les 54 pays africains couverts, optionnellement filtrés par région.",
            "parameters": {
                "type": "object",
                "properties": {"region": {"type": "string", "description": "ex: 'West Africa', 'East Africa'"}},
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_indicator_timeseries",
            "description": "Série temporelle année par année d'un indicateur pour un ou plusieurs pays précis (max 6). À utiliser quand l'utilisateur demande une évolution ou des chiffres détaillés par année.",
            "parameters": {
                "type": "object",
                "properties": {
                    "indicator": {"type": "string", "description": "Code du catalogue (ex: NY.GDP.MKTP.CD) ou nom court (ex: gdp)"},
                    "countries": {"type": "array", "items": {"type": "string"}, "description": "Noms ou codes ISO3 des pays, ex: ['Nigeria', 'KEN']"},
                    "year_from": {"type": "integer"},
                    "year_to": {"type": "integer"},
                    "include_imputed": {"type": "boolean", "description": "false pour n'avoir que les valeurs réellement observées"},
                },
                "required": ["indicator", "countries"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_indicator_ranking",
            "description": "Classement des pays africains sur un indicateur (top ou bottom N), pour la dernière année disponible ou une année précise.",
            "parameters": {
                "type": "object",
                "properties": {
                    "indicator": {"type": "string"},
                    "top_n": {"type": "integer", "description": "Nombre de pays à retourner (max 54), défaut 10"},
                    "order": {"type": "string", "enum": ["desc", "asc"], "description": "desc = plus élevé d'abord"},
                    "year": {"type": "integer", "description": "Année précise ; sinon la dernière disponible par pays"},
                },
                "required": ["indicator"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_projections",
            "description": "Projections disponibles et fiables uniquement pour un indicateur et un ou plusieurs pays. La réponse inclut la méthode, l'année de base et la métrique MASE-style.",
            "parameters": {
                "type": "object",
                "properties": {
                    "indicator": {"type": "string"},
                    "countries": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["indicator", "countries"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_country_profile",
            "description": "Fiche pays : région, niveau de revenu, capitale, et les indicateurs phares (PIB, croissance, population, inflation, espérance de vie, alphabétisation, internet, électricité).",
            "parameters": {
                "type": "object",
                "properties": {"country": {"type": "string", "description": "Nom ou code ISO3 du pays"}},
                "required": ["country"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "compare_countries",
            "description": "Compare plusieurs pays (2 à 8) sur un même indicateur, pour la dernière année disponible ou une année précise.",
            "parameters": {
                "type": "object",
                "properties": {
                    "indicator": {"type": "string"},
                    "countries": {"type": "array", "items": {"type": "string"}},
                    "year": {"type": "integer"},
                },
                "required": ["indicator", "countries"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_data_quality",
            "description": "Score de qualité global des données OpenDataViz (complétude, validité, fraîcheur) et statistiques d'imputation ML.",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_indicator_growth",
            "description": "Calcule la croissance d'un indicateur entre la première et la dernière année disponible : variation absolue, variation en %, et CAGR (taux annuel moyen). À utiliser pour 'combien a augmenté', 'croissance sur 10 ans', 'tendance de fond'.",
            "parameters": {
                "type": "object",
                "properties": {
                    "indicator": {"type": "string"},
                    "countries": {"type": "array", "items": {"type": "string"}},
                    "year_from": {"type": "integer"},
                    "year_to": {"type": "integer"},
                },
                "required": ["indicator", "countries"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_regional_aggregate",
            "description": "Agrège le dernier niveau (ou une année précise) d'un indicateur par région africaine : moyenne, médiane, somme, min, max. À utiliser pour comparer les grandes régions (Afrique de l'Ouest, de l'Est, etc.).",
            "parameters": {
                "type": "object",
                "properties": {
                    "indicator": {"type": "string"},
                    "year": {"type": "integer"},
                    "region": {"type": "string", "description": "Filtrer une seule région, ex: 'West Africa'"},
                    "aggregation": {"type": "string", "enum": ["mean", "median", "sum", "min", "max"]},
                },
                "required": ["indicator"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_correlation",
            "description": "Corrélation de Pearson entre deux indicateurs à travers les pays, sur une année commune (la plus récente avec au moins 5 pays par défaut). Renvoie r, l'interprétation et les points pays pour un nuage de points.",
            "parameters": {
                "type": "object",
                "properties": {
                    "indicator_x": {"type": "string"},
                    "indicator_y": {"type": "string"},
                    "year": {"type": "integer"},
                    "countries": {"type": "array", "items": {"type": "string"}, "description": "Restreindre à un sous-ensemble de pays (optionnel)"},
                },
                "required": ["indicator_x", "indicator_y"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_outliers",
            "description": "Détecte les pays atypiques (z-score) sur un indicateur : valeurs très supérieures ou inférieures à la moyenne continentale.",
            "parameters": {
                "type": "object",
                "properties": {
                    "indicator": {"type": "string"},
                    "year": {"type": "integer"},
                    "threshold": {"type": "number", "description": "Seuil absolu du z-score, défaut 2"},
                    "top_n": {"type": "integer"},
                },
                "required": ["indicator"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_top_movers",
            "description": "Classement des pays ayant le plus progressé ou reculé entre deux années (variation absolue ou en %). À utiliser pour 'qui a le plus progressé', 'plus forte baisse'.",
            "parameters": {
                "type": "object",
                "properties": {
                    "indicator": {"type": "string"},
                    "year_from": {"type": "integer"},
                    "year_to": {"type": "integer"},
                    "top_n": {"type": "integer"},
                    "order": {"type": "string", "enum": ["desc", "asc"]},
                    "metric": {"type": "string", "enum": ["absolute", "relative"]},
                },
                "required": ["indicator"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_coverage",
            "description": "Couverture des données : part observée vs imputée, nombre d'observations et plage d'années. Peut être interrogée par indicateur, par pays, ou globalement par pôle.",
            "parameters": {
                "type": "object",
                "properties": {
                    "indicator": {"type": "string"},
                    "country": {"type": "string"},
                    "pole": {"type": "string", "description": ", ".join(POLES)},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_country_intelligence",
            "description": "Digital twin d'un pays : scores percentiles par pôle avec couverture, rangs continentaux, indicateurs phares et projections fiables. À utiliser pour un bilan complet ou une analyse de positionnement.",
            "parameters": {
                "type": "object",
                "properties": {"country": {"type": "string", "description": "Nom ou code ISO3"}},
                "required": ["country"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_reference",
            "description": (
                "Recherche un contexte encyclopédique externe (Wikipédia FR/EN, sans clé) "
                "pour une question générale hors entrepôt : définitions économiques, "
                "institutions (UA, CEDEAO, BAD...), accords, histoire, géographie, "
                "actualité de fond, concepts. Renvoie des extraits courts avec titre et "
                "URL à citer. À ne PAS utiliser pour les chiffres d'indicateurs du "
                "catalogue (utilise les outils de données)."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Sujet ou question à rechercher"},
                    "language": {
                        "type": "string",
                        "enum": ["fr", "en"],
                        "description": "Langue de recherche (celle de la réponse)",
                    },
                    "top_k": {"type": "integer", "description": "Nombre de résultats (1 à 5), défaut 3"},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "make_chart",
            "description": (
                "Génère un graphique interactif validé puis affiché dans la conversation, "
                "exportable en PNG, SVG et CSV. Types : line, area, bar (verticale ou "
                "horizontale), stacked_bar, scatter, bubble, heatmap, treemap, radar, "
                "choropleth, pie (camembert / diagramme circulaire / donut), histogram "
                "(distribution en classes), box (boîte à moustache : min/Q1/médiane/Q3/max), "
                "kpi, table, ou auto (choix recommandé selon les données). "
                "Choisis le type adapté à l'intention : parts d'un tout → pie ou treemap ; "
                "distribution d'un indicateur → histogram ou box ; carte → choropleth ; "
                "évolution → line/area ; classement → bar. "
                "À utiliser dès que l'utilisateur demande un visuel, une courbe, un "
                "camembert, une boîte à moustache, un histogramme, un classement graphique, "
                "une carte, un indicateur clé ou une corrélation. "
                "Pour modifier un graphique précédent (« ajoute le Ghana », « en "
                "camembert », « en histogramme », « en milliards »), rappelle make_chart avec base_chart "
                "(la spec JSON précédente) et modification (l'instruction). Tu peux "
                "appeler cet outil ET continuer à répondre en texte."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "kind": {
                        "type": "string",
                        "enum": [
                            "auto",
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
                        ],
                        "description": "line/area = évolution ; bar = classement (orientation) ; stacked_bar = barres empilées ; scatter = corrélation ; bubble = corrélation à bulles (indicator_size) ; heatmap = pays × années ; treemap = répartition hiérarchique ; pie = camembert / parts d'un tout (valeurs positives) ; histogram = distribution en classes ; box = boîte à moustache (distribution par pays ou par année) ; radar = comparaison de pays ; choropleth = carte ; kpi = indicateurs clés ; table = tableau ; auto = recommandation",
                    },
                    "indicator": {"type": "string", "description": "Indicateur (code ou nom court) pour line, area, bar, stacked_bar, heatmap, treemap, pie, histogram, box, radar, choropleth, kpi, table"},
                    "countries": {"type": "array", "items": {"type": "string"}, "description": "Pays (noms ou codes ISO3) ; max 6 pour line/area, max 8 pour radar, max 12 pour box"},
                    "year_from": {"type": "integer"},
                    "year_to": {"type": "integer"},
                    "year": {"type": "integer", "description": "Année précise (bar, pie, histogram, scatter, bubble, heatmap, choropleth, etc.)"},
                    "top_n": {"type": "integer", "description": "Nombre de pays (classements, treemap, pie, histogram, heatmap, kpi, table), défaut 10"},
                    "order": {"type": "string", "enum": ["desc", "asc"]},
                    "indicator_x": {"type": "string", "description": "Axe X pour scatter et bubble"},
                    "indicator_y": {"type": "string", "description": "Axe Y pour scatter et bubble"},
                    "indicator_size": {"type": "string", "description": "Indicateur de taille des bulles pour bubble"},
                    "orientation": {"type": "string", "enum": ["vertical", "horizontal"], "description": "Orientation de bar ou stacked_bar"},
                    "locale": {"type": "string", "enum": ["fr", "en"], "description": "Langue des libellés générés"},
                    "theme": {"type": "string", "enum": ["light", "dark"], "description": "Palette accessible clair ou sombre"},
                    "base_chart": {"type": "object", "description": "Spécification JSON d'un graphique précédent à modifier (avec modification)"},
                    "modification": {"type": "string", "description": "Instruction de modification conversationnelle : « ajoute le Ghana », « retire le Ghana », « en camembert », « en histogramme », « en barres horizontales », « en courbe », « en milliards », « en millions », « tri croissant »"},
                    "title": {"type": "string", "description": "Titre affiché, optionnel"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_documentation",
            "description": "Recherche dans la documentation du projet (méthodologie, imputation, projections, qualité, sécurité, déploiement). À utiliser pour les questions sur la façon dont les données sont calculées ou sur les limites du projet, plutôt qu'un chiffre.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Question ou mots-clés, ex: 'comment sont calculées les projections'"},
                    "top_k": {"type": "integer", "description": "Nombre de passages (1 à 6), défaut 3"},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_sql",
            "description": (
                "Exécute une requête SQL SELECT en lecture seule sur l'entrepôt DuckDB, "
                "avec un plafond de 200 lignes. À utiliser uniquement lorsque les autres "
                "outils ne couvrent pas la question (agrégation sur mesure, filtre combiné). "
                "Schéma : "
                "dim_country(country_key, iso3_code, iso2_code, country_name, region, income_level, capital_city, latitude, longitude) ; "
                "dim_indicator(indicator_key, indicator_code, indicator_name, category, unit, short_name) ; "
                "dim_date(date_key, year, decade, is_recent) ; "
                "fact_indicators(country_key, indicator_key, date_key, value, yoy_change, is_imputed, imputation_method, extracted_at) ; "
                "projections(country_key, indicator_key, year, projected_value, method, confidence, lower_80, upper_80, lower_95, upper_95, mase, n_backtest, is_reliable, is_plausible, was_clipped, base_year, generated_at). "
                "Jointures via country_key, indicator_key et date_key."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "sql": {"type": "string", "description": "Une seule instruction SELECT ou WITH … SELECT."},
                    "max_rows": {"type": "integer", "description": "Plafond de lignes (max 200), défaut 200"},
                },
                "required": ["sql"],
            },
        },
    },
]

_DISPATCH = {
    "list_indicators": list_indicators,
    "list_countries": list_countries,
    "get_indicator_timeseries": get_indicator_timeseries,
    "get_indicator_ranking": get_indicator_ranking,
    "get_projections": get_projections,
    "get_country_profile": get_country_profile,
    "compare_countries": compare_countries,
    "get_data_quality": get_data_quality,
    "get_indicator_growth": get_indicator_growth,
    "get_regional_aggregate": get_regional_aggregate,
    "get_correlation": get_correlation,
    "get_outliers": get_outliers,
    "get_top_movers": get_top_movers,
    "get_coverage": get_coverage,
    "get_country_intelligence": get_country_intelligence_tool,
    "make_chart": make_chart,
    "search_documentation": search_documentation_tool,
    "search_reference": search_reference_tool,
    "run_sql": run_sql_tool,
}


def execute_tool(
    name: str,
    args: dict,
    conn: duckdb.DuckDBPyConnection,
    *,
    sql_budget: SQLAttemptBudget | None = None,
) -> dict:
    started = time.perf_counter()
    fn = _DISPATCH.get(name)
    if fn is None:
        metrics.record_tool(str(name), "unknown", time.perf_counter() - started)
        return {"error": f"Outil inconnu : {name!r}"}
    outcome = "ok"
    try:
        if name == "run_sql" and sql_budget is not None:
            return run_sql_tool(conn, **args, sql_budget=sql_budget)
        return fn(conn, **args)
    except Exception:
        logger.exception("Tool %r failed with args %r", name, args)
        outcome = "internal_error"
        return {"error": f"Échec de l'outil {name!r} : erreur interne."}
    finally:
        metrics.record_tool(name, outcome, time.perf_counter() - started)
