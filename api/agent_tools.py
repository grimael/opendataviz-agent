"""Tool functions exposed to the conversational agent via LLM function calling.

Each tool wraps the same DuckDB queries as the equivalent REST route (see
api/routes/), so the agent's answers are grounded in exactly the same data a
human would get from /data, /indicators, /projections etc. — never fabricated,
always traceable back to observed / imputed / projected.
"""

import json
import logging
import statistics
from pathlib import Path

import duckdb

from pipeline.config import DASHBOARD_DATA_DIR, POLES
from pipeline.export import indicator_source

from .intelligence import compute_country_intelligence
from .knowledge import search_documentation
from .sql_guard import run_readonly_sql

logger = logging.getLogger(__name__)

HEADLINE_INDICATORS = [
    "gdp", "gdp_growth", "population", "inflation",
    "life_expectancy", "literacy_rate", "internet_users", "electricity_access",
]


def _resolve_indicator(conn: duckdb.DuckDBPyConnection, indicator: str) -> tuple[str, str, str] | None:
    row = conn.execute(
        "SELECT indicator_code, indicator_name, short_name FROM dim_indicator WHERE indicator_code = ? OR short_name = ?",
        [indicator, indicator.lower()],
    ).fetchone()
    return row


def _resolve_country(conn: duckdb.DuckDBPyConnection, country: str) -> tuple[str, str] | None:
    row = conn.execute(
        "SELECT iso3_code, country_name FROM dim_country WHERE iso3_code = ? OR lower(country_name) = ?",
        [country.upper(), country.lower()],
    ).fetchone()
    if row:
        return row
    row = conn.execute(
        "SELECT iso3_code, country_name FROM dim_country WHERE lower(country_name) LIKE ?",
        [f"%{country.lower()}%"],
    ).fetchone()
    return row


def list_indicators(conn: duckdb.DuckDBPyConnection, pole: str | None = None) -> dict:
    if pole and pole not in POLES:
        return {"error": f"Pôle inconnu {pole!r}. Attendu : {POLES}"}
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
        return {"error": f"Indicateur inconnu : {indicator!r}"}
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
    return {"indicator": {"code": code, "name": name, "short_name": short,
                          "source": indicator_source(code)}, "series": series}


def get_indicator_ranking(
    conn: duckdb.DuckDBPyConnection,
    indicator: str,
    top_n: int = 10,
    order: str = "desc",
    year: int | None = None,
) -> dict:
    ind = _resolve_indicator(conn, indicator)
    if not ind:
        return {"error": f"Indicateur inconnu : {indicator!r}"}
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

    return {"indicator": {"code": code, "name": name, "short_name": short}, "ranking": ranking}


def get_projections(
    conn: duckdb.DuckDBPyConnection,
    indicator: str,
    countries: list[str],
) -> dict:
    """Return reliable projections for the requested countries."""
    ind = _resolve_indicator(conn, indicator)
    if not ind:
        return {
            "error": f"Indicateur inconnu : {indicator!r}"
        }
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

    indicator_payload = {
        "code": code,
        "name": name,
        "short_name": short,
    }
    if not rows:
        return {
            "indicator": indicator_payload,
            "projections": {},
            "note": (
                "Aucune projection fiable disponible "
                "pour les pays demandés."
            ),
        }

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

    return {
        "indicator": indicator_payload,
        "projections": projections,
    }


def get_country_profile(conn: duckdb.DuckDBPyConnection, country: str) -> dict:
    row = _resolve_country(conn, country)
    if not row:
        return {"error": f"Pays inconnu : {country!r}"}
    iso3, name = row

    meta = conn.execute(
        "SELECT region, income_level, capital_city, latitude, longitude FROM dim_country WHERE iso3_code = ?",
        [iso3],
    ).fetchone()

    placeholders = ",".join("?" for _ in HEADLINE_INDICATORS)
    query = f"""
        WITH latest AS (
            SELECT di.short_name, di.indicator_code, di.indicator_name, f.value, f.is_imputed, dd.year,
                   ROW_NUMBER() OVER (PARTITION BY di.short_name ORDER BY dd.year DESC) AS rn
            FROM fact_indicators f
            JOIN dim_country dc ON f.country_key = dc.country_key
            JOIN dim_indicator di ON f.indicator_key = di.indicator_key
            JOIN dim_date dd ON f.date_key = dd.date_key
            WHERE dc.iso3_code = ? AND di.short_name IN ({placeholders}) AND f.value IS NOT NULL
        )
        SELECT short_name, indicator_name, value, is_imputed, year, indicator_code FROM latest WHERE rn = 1
    """
    rows = conn.execute(query, [iso3, *HEADLINE_INDICATORS]).fetchall()
    indicators = {
        r[0]: {
            "name": r[1],
            "value": r[2],
            "year": r[4],
            "nature": "imputée" if r[3] else "observée",
            "source": indicator_source(r[5]),
        }
        for r in rows
    }

    return {
        "iso3": iso3,
        "name": name,
        "region": meta[0] if meta else None,
        "income_level": meta[1] if meta else None,
        "capital_city": meta[2] if meta else None,
        "headline_indicators": indicators,
    }


def compare_countries(conn: duckdb.DuckDBPyConnection, indicator: str, countries: list[str], year: int | None = None) -> dict:
    ind = _resolve_indicator(conn, indicator)
    if not ind:
        return {"error": f"Indicateur inconnu : {indicator!r}"}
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
    return {"indicator": {"code": code, "name": name, "short_name": short}, "comparison": comparison}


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
    row = conn.execute(
        "SELECT unit FROM dim_indicator WHERE indicator_code = ? LIMIT 1",
        [code],
    ).fetchone()
    return row[0] if row else None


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
        return {"error": f"Indicateur inconnu : {indicator!r}"}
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
    for (iso3, country_name), points in grouped.items():
        if len(points) < 2:
            continue
        first_year, first_value, first_imputed = points[0]
        last_year, last_value, last_imputed = points[-1]
        span = last_year - first_year
        delta = last_value - first_value
        total_pct = (delta / abs(first_value) * 100.0) if first_value else None
        cagr = None
        if span > 0 and first_value > 0 and last_value > 0:
            cagr = ((last_value / first_value) ** (1.0 / span) - 1.0) * 100.0
        growth[f"{country_name} ({iso3})"] = {
            "first_year": first_year,
            "first_value": first_value,
            "last_year": last_year,
            "last_value": last_value,
            "span_years": span,
            "absolute_change": delta,
            "total_change_pct": total_pct,
            "cagr_pct": cagr,
            "first_nature": "imputée" if first_imputed else "observée",
            "last_nature": "imputée" if last_imputed else "observée",
        }

    if not growth:
        return {
            "indicator": {"code": code, "name": name, "short_name": short},
            "growth": {},
            "note": "Pas assez de points (deux années minimum) pour calculer une croissance sur la période demandée.",
        }
    return {
        "indicator": {
            "code": code,
            "short_name": short,
            "name": name,
            "unit": _indicator_unit(conn, code),
        },
        "growth": growth,
    }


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
        return {"error": f"Indicateur inconnu : {indicator!r}"}
    code, name, short = ind

    funcs = {
        "mean": "AVG", "average": "AVG", "moyenne": "AVG",
        "median": "MEDIAN", "mediane": "MEDIAN", "médiane": "MEDIAN",
        "sum": "SUM", "total": "SUM",
        "min": "MIN", "max": "MAX",
    }
    agg = funcs.get(aggregation.lower())
    if not agg:
        return {"error": f"Agrégation inconnue {aggregation!r}. Attendu : mean, median, sum, min ou max."}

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
            SELECT dc.iso3_code, dc.region, f.value, dd.year,
                   ROW_NUMBER() OVER (PARTITION BY dc.iso3_code ORDER BY dd.year DESC) AS rn
            FROM fact_indicators f
            JOIN dim_country dc ON f.country_key = dc.country_key
            JOIN dim_indicator di ON f.indicator_key = di.indicator_key
            JOIN dim_date dd ON f.date_key = dd.date_key
            WHERE di.indicator_code = ? AND f.value IS NOT NULL{year_filter}
        )
        SELECT region, COUNT(*) AS n, {agg}(value) AS aggregate,
               MEDIAN(value) AS median, MIN(value) AS minimum, MAX(value) AS maximum,
               SUM(value) AS total
        FROM latest
        WHERE rn = 1{region_filter}
        GROUP BY region
        ORDER BY region
    """
    rows = conn.execute(query, params).fetchall()
    regions = [
        {
            "region": r[0],
            "countries": r[1],
            "aggregate": r[2],
            "median": r[3],
            "min": r[4],
            "max": r[5],
            "total": r[6],
        }
        for r in rows
    ]
    return {
        "indicator": {
            "code": code,
            "short_name": short,
            "name": name,
            "unit": _indicator_unit(conn, code),
        },
        "aggregation": aggregation,
        "year": year,
        "regions": regions,
    }


def _correlation_strength(r: float) -> str:
    magnitude = abs(r)
    if magnitude >= 0.8:
        strength = "très forte"
    elif magnitude >= 0.6:
        strength = "forte"
    elif magnitude >= 0.4:
        strength = "modérée"
    elif magnitude >= 0.2:
        strength = "faible"
    else:
        strength = "très faible"
    return f"{strength} {'positive' if r >= 0 else 'négative'}"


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
        return {"error": f"Indicateur inconnu : {indicator_x!r}"}
    if not ind_y:
        return {"error": f"Indicateur inconnu : {indicator_y!r}"}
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
                SELECT f.country_key, f.date_key, f.value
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
        SELECT dc.country_name, dc.iso3_code, x.value, y.value
        FROM x
        JOIN y ON x.country_key = y.country_key AND x.date_key = y.date_key
        JOIN dim_country dc ON dc.country_key = x.country_key
        JOIN dim_date dd ON dd.date_key = x.date_key
        WHERE dd.year = ?
        ORDER BY dc.country_name
        """,
        [*base_params, resolved_year],
    ).fetchall()

    return {
        "indicator_x": {"code": code_x, "short_name": short_x, "name": name_x},
        "indicator_y": {"code": code_y, "short_name": short_y, "name": name_y},
        "year": resolved_year,
        "n": n,
        "pearson_r": r,
        "interpretation": _correlation_strength(r),
        "points": [
            {"country": p[0], "iso3": p[1], "x": p[2], "y": p[3]}
            for p in points
        ],
    }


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
        return {"error": f"Indicateur inconnu : {indicator!r}"}
    code, name, short = ind

    params: list = [code]
    year_filter = ""
    if year is not None:
        year_filter = " AND dd.year = ?"
        params.append(year)
    query = f"""
        WITH latest AS (
            SELECT dc.iso3_code, dc.country_name, f.value, dd.year,
                   ROW_NUMBER() OVER (PARTITION BY dc.iso3_code ORDER BY dd.year DESC) AS rn
            FROM fact_indicators f
            JOIN dim_country dc ON f.country_key = dc.country_key
            JOIN dim_indicator di ON f.indicator_key = di.indicator_key
            JOIN dim_date dd ON f.date_key = dd.date_key
            WHERE di.indicator_code = ? AND f.value IS NOT NULL{year_filter}
        )
        SELECT iso3_code, country_name, value, year FROM latest WHERE rn = 1
    """
    rows = conn.execute(query, params).fetchall()
    if len(rows) < 3:
        return {"error": "Pas assez de valeurs pour détecter des outliers."}

    values = [r[2] for r in rows]
    mean = statistics.fmean(values)
    stdev = statistics.pstdev(values)
    if stdev == 0:
        return {"indicator": {"code": code, "name": name}, "outliers": [], "note": "Toutes les valeurs sont identiques."}

    outliers = []
    for iso3, country_name, value, row_year in rows:
        z = (value - mean) / stdev
        if abs(z) >= threshold:
            outliers.append({
                "country": country_name,
                "iso3": iso3,
                "value": value,
                "year": row_year,
                "z_score": z,
            })
    outliers.sort(key=lambda item: abs(item["z_score"]), reverse=True)
    return {
        "indicator": {"code": code, "short_name": short, "name": name, "unit": _indicator_unit(conn, code)},
        "year": year,
        "mean": mean,
        "std": stdev,
        "threshold": threshold,
        "outliers": outliers[: min(top_n, 54)],
    }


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
        return {"error": f"Indicateur inconnu : {indicator!r}"}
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
    for (iso3, country_name), values in by_country.items():
        if year_from not in values or year_to not in values:
            continue
        start_value, start_imputed = values[year_from]
        end_value, end_imputed = values[year_to]
        delta = end_value - start_value
        pct = (delta / abs(start_value) * 100.0) if start_value else None
        movers.append({
            "country": country_name,
            "iso3": iso3,
            "start_value": start_value,
            "end_value": end_value,
            "absolute_change": delta,
            "change_pct": pct,
            "start_nature": "imputée" if start_imputed else "observée",
            "end_nature": "imputée" if end_imputed else "observée",
        })

    key = "absolute_change" if metric.lower() in ("absolute", "absolu") else "change_pct"
    reverse = order.lower() != "asc"
    movers = [m for m in movers if m[key] is not None]
    movers.sort(key=lambda item: item[key], reverse=reverse)

    return {
        "indicator": {"code": code, "short_name": short, "name": name, "unit": _indicator_unit(conn, code)},
        "year_from": year_from,
        "year_to": year_to,
        "metric": key,
        "order": "desc" if reverse else "asc",
        "movers": movers[: min(top_n, 54)],
    }


def get_coverage(
    conn: duckdb.DuckDBPyConnection,
    indicator: str | None = None,
    country: str | None = None,
    pole: str | None = None,
) -> dict:
    """Observed vs imputed coverage, by indicator, by country or by pole."""
    if pole and pole not in POLES:
        return {"error": f"Pôle inconnu {pole!r}. Attendu : {POLES}"}

    if indicator:
        ind = _resolve_indicator(conn, indicator)
        if not ind:
            return {"error": f"Indicateur inconnu : {indicator!r}"}
        code, name, short = ind

        if country:
            resolved = _resolve_country(conn, country)
            if not resolved:
                return {"error": f"Pays inconnu : {country!r}"}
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
            return {
                "indicator": {"code": code, "name": name},
                "country": country_name,
                "iso3": iso3,
                "observations": total,
                "observed": row[1] or 0,
                "imputed": row[2] or 0,
                "observed_share": (row[1] or 0) / total if total else None,
                "first_year": row[3],
                "last_year": row[4],
            }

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
        return {
            "indicator": {"code": code, "short_name": short, "name": name},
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
        }

    if country:
        resolved = _resolve_country(conn, country)
        if not resolved:
            return {"error": f"Pays inconnu : {country!r}"}
        iso3, country_name = resolved
        params: list = [iso3]
        pole_filter = ""
        if pole:
            pole_filter = " AND di.category = ?"
            params.append(pole)
        rows = conn.execute(
            f"""
            SELECT di.indicator_code, di.short_name, di.indicator_name, di.category,
                   COUNT(*),
                   SUM(CASE WHEN NOT COALESCE(f.is_imputed, FALSE) THEN 1 ELSE 0 END),
                   SUM(CASE WHEN COALESCE(f.is_imputed, FALSE) THEN 1 ELSE 0 END),
                   MIN(dd.year), MAX(dd.year)
            FROM fact_indicators f
            JOIN dim_country dc ON f.country_key = dc.country_key
            JOIN dim_indicator di ON f.indicator_key = di.indicator_key
            JOIN dim_date dd ON f.date_key = dd.date_key
            WHERE dc.iso3_code = ? AND f.value IS NOT NULL{pole_filter}
            GROUP BY di.indicator_code, di.short_name, di.indicator_name, di.category
            ORDER BY di.category, di.indicator_name
            """,
            params,
        ).fetchall()
        return {
            "country": country_name,
            "iso3": iso3,
            "indicators": [
                {
                    "code": r[0],
                    "short_name": r[1],
                    "name": r[2],
                    "pole": r[3],
                    "observations": r[4],
                    "observed": r[5] or 0,
                    "imputed": r[6] or 0,
                    "observed_share": (r[5] or 0) / r[4] if r[4] else None,
                    "first_year": r[7],
                    "last_year": r[8],
                }
                for r in rows
            ],
        }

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
    return {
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
    }


def get_country_intelligence_tool(
    conn: duckdb.DuckDBPyConnection,
    country: str,
) -> dict:
    """Digital-twin scores, ranks, headline values and reliable projections."""
    resolved = _resolve_country(conn, country)
    if not resolved:
        return {"error": f"Pays inconnu : {country!r}"}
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


def run_sql_tool(
    conn: duckdb.DuckDBPyConnection,
    sql: str,
    max_rows: int = 200,
) -> dict:
    """Run a guarded, read-only SELECT against the warehouse."""
    return run_readonly_sql(conn, sql, max_rows=max_rows)


_CHART_COLORS = [
    "#1d4ed8", "#172554", "#b45309", "#c2673d",
    "#7d9fe8", "#9a3412", "#4f74d8", "#e3b04b",
]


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
) -> dict:
    """Build a portable chart specification the browser can render.

    The tool only returns plain data (labels + series or scatter points), never
    pixels: the same payload drives the inline chart, the PNG export and the
    CSV download. Three shapes are supported:

    * ``line`` — one or more countries for one indicator over time
    * ``bar``  — a ranking of countries for one indicator
    * ``scatter`` — every country in one year for two indicators
    """
    normalized = (kind or "line").strip().lower()
    if normalized not in {"line", "bar", "scatter"}:
        return {"error": f"Type de graphique inconnu : {kind!r} (line, bar ou scatter)."}

    if normalized == "scatter":
        if not indicator_x or not indicator_y:
            return {"error": "Un nuage de points nécessite indicator_x et indicator_y."}
        corr = get_correlation(conn, indicator_x, indicator_y, year=year, countries=countries)
        if corr.get("error"):
            return corr
        points = corr.get("points") or []
        if not points:
            return {"error": "Aucun pays ne possède les deux indicateurs sur cette année."}
        chart = {
            "kind": "scatter",
            "title": title or f"{corr['indicator_x']['name']} vs {corr['indicator_y']['name']}",
            "subtitle": f"Année {corr.get('year')} · r = {corr.get('pearson_r')}",
            "points": [
                {"x": p.get("x"), "y": p.get("y"), "label": p.get("country") or p.get("iso3")}
                for p in points
            ],
            "x_label": corr["indicator_x"]["name"],
            "y_label": corr["indicator_y"]["name"],
            "source": indicator_source(corr["indicator_x"]["code"]),
        }
        return {"chart": chart}

    if not indicator:
        return {"error": "Précise un indicateur pour ce graphique."}
    ind = _resolve_indicator(conn, indicator)
    if not ind:
        return {"error": f"Indicateur inconnu : {indicator!r}"}
    code, name, short = ind
    unit = _indicator_unit(conn, code)
    source = indicator_source(code)

    if normalized == "bar":
        ranking = get_indicator_ranking(conn, indicator, top_n=top_n, order=order, year=year)
        if ranking.get("error"):
            return ranking
        rows = ranking.get("ranking") or []
        if not rows:
            return {"error": "Aucune donnée disponible pour ce classement."}
        resolved_year = rows[0].get("year")
        chart = {
            "kind": "bar",
            "title": title or f"{name} — {('année ' + str(resolved_year)) if resolved_year else 'dernière année'}",
            "subtitle": unit or "",
            "unit": unit or "",
            "labels": [row["country"] for row in rows],
            "series": [{
                "label": name,
                "data": [row["value"] for row in rows],
                "color": _CHART_COLORS[0],
            }],
            "source": source,
        }
        return {"chart": chart}

    if not countries:
        return {"error": "Précise au moins un pays (nom ou code ISO3)."}
    ts = get_indicator_timeseries(
        conn, indicator, countries,
        year_from=year_from, year_to=year_to, include_imputed=True,
    )
    if ts.get("error"):
        return ts
    series_map = ts.get("series") or {}
    if not series_map:
        return {"error": "Aucune donnée pour cette sélection."}

    all_years = sorted({point["year"] for points in series_map.values() for point in points})
    lookup = {
        label: {point["year"]: point["value"] for point in points}
        for label, points in series_map.items()
    }
    series = [
        {
            "label": label,
            "data": [lookup[label].get(y) for y in all_years],
            "color": _CHART_COLORS[index % len(_CHART_COLORS)],
        }
        for index, label in enumerate(sorted(series_map))
    ]
    chart = {
        "kind": "line",
        "title": title or f"{name} — évolution",
        "subtitle": unit or "",
        "unit": unit or "",
        "labels": [str(y) for y in all_years],
        "series": series,
        "source": source,
    }
    return {"chart": chart}


TOOL_SCHEMAS = [
    {
        "type": "function",
        "function": {
            "name": "list_indicators",
            "description": "Liste les indicateurs disponibles (60 au total), optionnellement filtrés par pôle (Economy, Health, Education, Infrastructure).",
            "parameters": {
                "type": "object",
                "properties": {"pole": {"type": "string", "description": "Economy, Health, Education ou Infrastructure"}},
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
                    "pole": {"type": "string", "description": "Economy, Health, Education ou Infrastructure"},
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
            "name": "make_chart",
            "description": "Génère un graphique interactif affiché dans la conversation (courbe, barres ou nuage de points), exportable en PNG et CSV. À utiliser dès que l'utilisateur demande un visuel, une courbe, un classement graphique ou une corrélation visuelle. Tu peux appeler cet outil ET continuer à répondre en texte.",
            "parameters": {
                "type": "object",
                "properties": {
                    "kind": {
                        "type": "string",
                        "enum": ["line", "bar", "scatter"],
                        "description": "line = évolution temporelle, bar = classement de pays, scatter = corrélation entre deux indicateurs",
                    },
                    "indicator": {"type": "string", "description": "Indicateur (code ou nom court) pour line et bar"},
                    "countries": {"type": "array", "items": {"type": "string"}, "description": "Pays pour une courbe (max 6)"},
                    "year_from": {"type": "integer"},
                    "year_to": {"type": "integer"},
                    "year": {"type": "integer", "description": "Année précise (bar / scatter)"},
                    "top_n": {"type": "integer", "description": "Nombre de pays pour bar, défaut 10"},
                    "order": {"type": "string", "enum": ["desc", "asc"]},
                    "indicator_x": {"type": "string", "description": "Axe X pour scatter"},
                    "indicator_y": {"type": "string", "description": "Axe Y pour scatter"},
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
    "run_sql": run_sql_tool,
}


def execute_tool(name: str, args: dict, conn: duckdb.DuckDBPyConnection) -> dict:
    fn = _DISPATCH.get(name)
    if fn is None:
        return {"error": f"Outil inconnu : {name!r}"}
    try:
        return fn(conn, **args)
    except Exception:
        logger.exception("Tool %r failed with args %r", name, args)
        return {"error": f"Échec de l'outil {name!r} : erreur interne."}
