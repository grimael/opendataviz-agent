"""Data quality framework — completeness, validity, freshness checks."""

import duckdb
import logging
from datetime import datetime, timezone
from statistics import median
from typing import Any

from .config import DB_PATH, INDICATORS, DQ_THRESHOLDS

logger = logging.getLogger(__name__)


def run_quality_checks() -> dict[str, Any]:
    """Run all data quality checks and return a structured report."""
    conn = duckdb.connect(str(DB_PATH), read_only=True)
    try:
        report = {
            "last_run": datetime.now(timezone.utc).isoformat(),
            "dimensions": {},
            "overall_score": 0,
        }
        
        completeness = _check_completeness(conn)
        validity = _check_validity(conn)
        freshness = _check_freshness(conn)
        summary = _get_summary_stats(conn)
        imputation = _get_imputation_stats(conn)

        report["dimensions"]["completeness"] = completeness
        report["dimensions"]["validity"] = validity
        report["dimensions"]["freshness"] = freshness
        report.update(summary)
        report["imputation"] = imputation
        
        # Overall score = weighted average
        scores = [
            completeness["score"] * 0.35,
            validity["score"] * 0.35,
            freshness["score"] * 0.30,
        ]
        report["overall_score"] = round(sum(scores), 1)
        
        logger.info(f"Data quality score: {report['overall_score']}/100")
        return report
    finally:
        conn.close()


def _check_completeness(conn: duckdb.DuckDBPyConnection) -> dict:
    """Check what % of expected data points are genuinely observed (non-null,
    non-imputed). Imputed values are excluded on purpose: completeness measures
    real World Bank coverage, not what ML imputation later fills in — see
    _get_imputation_stats for imputation coverage."""
    results = conn.execute("""
        SELECT
            di.indicator_code,
            di.indicator_name,
            COUNT(*) as total_records,
            COUNT(CASE WHEN f.value IS NOT NULL AND NOT f.is_imputed THEN 1 END) as non_null_records,
            ROUND(COUNT(CASE WHEN f.value IS NOT NULL AND NOT f.is_imputed THEN 1 END) * 100.0 / COUNT(*), 1) as completeness_pct
        FROM fact_indicators f
        JOIN dim_indicator di ON f.indicator_key = di.indicator_key
        GROUP BY di.indicator_code, di.indicator_name
        ORDER BY completeness_pct
    """).fetchall()
    
    details = []
    scores = []
    for code, name, total, non_null, pct in results:
        details.append({
            "indicator": code,
            "name": name,
            "total_records": total,
            "non_null": non_null,
            "completeness_pct": pct,
            "status": "pass" if pct >= 50 else "warn" if pct >= 25 else "fail",
        })
        scores.append(pct)
    
    avg_score = round(sum(scores) / len(scores), 1) if scores else 0
    return {"score": avg_score, "details": details}


def _check_validity(conn: duckdb.DuckDBPyConnection) -> dict:
    """Check if values fall within expected ranges."""
    details = []
    scores = []
    
    for code, thresh in DQ_THRESHOLDS.items():
        result = conn.execute("""
            SELECT 
                COUNT(*) as total,
                COUNT(CASE WHEN f.value >= ? AND f.value <= ? THEN 1 END) as valid,
                COUNT(CASE WHEN f.value < ? OR f.value > ? THEN 1 END) as invalid
            FROM fact_indicators f
            JOIN dim_indicator di ON f.indicator_key = di.indicator_key
            WHERE di.indicator_code = ? AND f.value IS NOT NULL
        """, [thresh["min"], thresh["max"], thresh["min"], thresh["max"], code]).fetchone()
        
        total, valid, invalid = result
        pct = round(valid * 100.0 / total, 1) if total > 0 else 100
        details.append({
            "indicator": code,
            "name": INDICATORS[code]["name"],
            "total_checked": total,
            "valid": valid,
            "invalid": invalid,
            "valid_pct": pct,
            "range": f"[{thresh['min']}, {thresh['max']}]",
            "status": "pass" if pct >= 95 else "warn" if pct >= 80 else "fail",
        })
        scores.append(pct)
    
    avg_score = round(sum(scores) / len(scores), 1) if scores else 0
    return {"score": avg_score, "details": details}


def _check_freshness(
    conn: duckdb.DuckDBPyConnection,
    reference_year: int | None = None,
) -> dict:
    """Measure freshness from the median lag of observed country data.

    Countries without an observed value are excluded from the indicator score
    and median lag, while remaining visible in coverage and in-memory country
    details. Existing latest_year and countries_with_data fields keep their
    historical all-non-null semantics, including imputed values.
    """
    if reference_year is None:
        reference_year = datetime.now(timezone.utc).year - 1

    results = conn.execute(
        """
        SELECT
            di.indicator_code,
            di.indicator_name,
            dc.iso3_code,
            dc.country_name,
            MAX(
                CASE
                    WHEN f.value IS NOT NULL THEN dd.year
                END
            ) AS latest_year,
            MAX(
                CASE
                    WHEN f.value IS NOT NULL
                        AND NOT COALESCE(f.is_imputed, FALSE)
                    THEN dd.year
                END
            ) AS latest_observed_year
        FROM dim_indicator di
        CROSS JOIN dim_country dc
        LEFT JOIN fact_indicators f
            ON f.indicator_key = di.indicator_key
            AND f.country_key = dc.country_key
        LEFT JOIN dim_date dd
            ON f.date_key = dd.date_key
        GROUP BY
            di.indicator_code,
            di.indicator_name,
            dc.iso3_code,
            dc.country_name
        ORDER BY
            di.indicator_code,
            dc.iso3_code
        """
    ).fetchall()

    grouped: dict[str, dict[str, Any]] = {}

    for (
        code,
        name,
        iso3,
        country_name,
        latest_year,
        latest_observed_year,
    ) in results:
        if latest_observed_year is None:
            country_score = 0
            country_status = "fail"
        else:
            lag = max(0, reference_year - latest_observed_year)
            country_score = max(0, 100 - 10 * lag)
            country_status = (
                "pass"
                if lag <= 1
                else "warn"
                if lag <= 3
                else "fail"
            )

        group = grouped.setdefault(
            code,
            {
                "indicator": code,
                "name": name,
                "by_country": [],
            },
        )
        group["by_country"].append(
            {
                "iso3": iso3,
                "country": country_name,
                "latest_year": latest_year,
                "latest_observed_year": latest_observed_year,
                "score": country_score,
                "status": country_status,
            }
        )

    details = []
    scores = []

    for group in grouped.values():
        by_country = group["by_country"]
        latest_years = [
            country["latest_year"]
            for country in by_country
            if country["latest_year"] is not None
        ]
        observed_countries = [
            country
            for country in by_country
            if country["latest_observed_year"] is not None
        ]
        observed_years = [
            country["latest_observed_year"]
            for country in observed_countries
        ]
        observed_lags = [
            max(
                0,
                reference_year - country["latest_observed_year"],
            )
            for country in observed_countries
        ]

        median_lag_years = (
            median(observed_lags)
            if observed_lags
            else None
        )
        indicator_score = (
            round(
                max(0, 100 - 10 * median_lag_years),
                1,
            )
            if median_lag_years is not None
            else 0.0
        )
        indicator_status = (
            "fail"
            if median_lag_years is None
            else "pass"
            if median_lag_years <= 1
            else "warn"
            if median_lag_years <= 3
            else "fail"
        )

        countries_by_status = {
            "pass": 0,
            "warn": 0,
            "fail": 0,
        }
        for country in observed_countries:
            countries_by_status[country["status"]] += 1

        country_count = len(by_country)
        observed_count = len(observed_countries)

        details.append(
            {
                "indicator": group["indicator"],
                "name": group["name"],
                "latest_year": (
                    max(latest_years)
                    if latest_years
                    else None
                ),
                "countries_with_data": len(latest_years),
                "latest_observed_year": (
                    max(observed_years)
                    if observed_years
                    else None
                ),
                "countries_with_observation": observed_count,
                "countries_without_observation": (
                    country_count - observed_count
                ),
                "coverage_pct": (
                    round(
                        observed_count * 100.0 / country_count,
                        1,
                    )
                    if country_count
                    else 0.0
                ),
                "median_latest_observed_year": (
                    median(observed_years)
                    if observed_years
                    else None
                ),
                "median_lag_years": median_lag_years,
                "countries_by_status": countries_by_status,
                "by_country": by_country,
                "score": indicator_score,
                "status": indicator_status,
            }
        )
        scores.append(indicator_score)

    details.sort(
        key=lambda item: (
            item["latest_year"]
            if item["latest_year"] is not None
            else -1
        ),
        reverse=True,
    )

    average_score = (
        round(sum(scores) / len(scores), 1)
        if scores
        else 0.0
    )
    return {
        "score": average_score,
        "reference_year": reference_year,
        "details": details,
    }

def _get_imputation_stats(conn: duckdb.DuckDBPyConnection) -> dict:
    """Report how much of the warehouse's non-null data was ML-imputed vs observed."""
    row = conn.execute("""
        SELECT
            COUNT(CASE WHEN value IS NOT NULL THEN 1 END) as non_null,
            COUNT(CASE WHEN is_imputed THEN 1 END) as imputed
        FROM fact_indicators
    """).fetchone()
    non_null, imputed = row
    pct = round(imputed * 100.0 / non_null, 1) if non_null else 0

    by_method = conn.execute("""
        SELECT imputation_method, COUNT(*)
        FROM fact_indicators
        WHERE is_imputed
        GROUP BY imputation_method
    """).fetchall()

    return {
        "non_null_records": non_null,
        "imputed_records": imputed,
        "observed_records": non_null - imputed,
        "imputed_pct": pct,
        "by_method": {method: count for method, count in by_method},
    }


def _get_summary_stats(conn: duckdb.DuckDBPyConnection) -> dict:
    """Get overall summary statistics."""
    total_records = conn.execute("SELECT COUNT(*) FROM fact_indicators").fetchone()[0]
    non_null = conn.execute("SELECT COUNT(*) FROM fact_indicators WHERE value IS NOT NULL").fetchone()[0]
    countries = conn.execute("SELECT COUNT(DISTINCT country_key) FROM fact_indicators WHERE value IS NOT NULL").fetchone()[0]
    indicators = conn.execute("SELECT COUNT(DISTINCT indicator_key) FROM fact_indicators").fetchone()[0]
    year_range = conn.execute("SELECT MIN(date_key), MAX(date_key) FROM fact_indicators WHERE value IS NOT NULL").fetchone()
    
    return {
        "total_records": total_records,
        "non_null_records": non_null,
        "countries_covered": countries,
        "indicators_checked": indicators,
        "year_range": f"{year_range[0]}-{year_range[1]}" if year_range[0] else "N/A",
    }
