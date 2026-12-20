"""Tests for the deterministic Analytics Engine (Phase 4).

The formulas are pure Python; the integration tests run the agent tools on a
small in-memory warehouse and check that every result carries unit/status
metadata, imputation/incomplete-series warnings and business guard rails.
"""

from __future__ import annotations

import duckdb
import pytest

from analytics import (
    InvalidAggregationError,
    UnitCompatibilityError,
    aggregate_summary,
    aggregate_values,
    build_metadata,
    cagr,
    change_metrics,
    correlation_strength,
    detect_outliers,
    growth_from_points,
    moving_average,
    nature_for,
    normalize_aggregation,
    require_compatible_units,
    series_quality,
)
from api import agent_tools


# --- Pure formulas ---------------------------------------------------------

def test_cagr_and_change_metrics():
    assert cagr(100.0, 160.0, 4) == pytest.approx(12.468, abs=0.01)
    assert cagr(0.0, 160.0, 4) is None
    assert cagr(100.0, 160.0, 0) is None
    assert change_metrics(100.0, 160.0) == (pytest.approx(60.0), pytest.approx(60.0))
    delta, pct = change_metrics(0.0, 5.0)
    assert delta == 5.0
    assert pct is None


def test_growth_from_points_matches_growth_summary():
    summary = growth_from_points(
        [(2018, 100.0, False), (2019, 110.0, False), (2022, 160.0, True)]
    )
    assert summary["first_year"] == 2018
    assert summary["last_year"] == 2022
    assert summary["span_years"] == 4
    assert summary["absolute_change"] == pytest.approx(60.0)
    assert summary["total_change_pct"] == pytest.approx(60.0)
    assert summary["cagr_pct"] == pytest.approx(12.468, abs=0.01)
    assert summary["first_nature"] == "observée"
    assert summary["last_nature"] == "imputée"
    assert growth_from_points([(2022, 160.0, False)]) is None


def test_moving_average():
    assert moving_average([1.0, 2.0, 3.0, 4.0], 2) == [1.5, 2.5, 3.5]
    assert moving_average([1.0, 2.0], 3) == []
    with pytest.raises(ValueError):
        moving_average([1.0], 0)


def test_series_quality_detects_gaps_and_imputation():
    gap = series_quality([2018, 2020, 2021], imputed_flags=[False, True, False])
    assert gap["series_incomplete"] is True
    assert gap["missing_years"] == [2019]
    assert gap["imputed_count"] == 1

    grid = series_quality([2018, 2019], expected_years=[2018, 2019, 2020])
    assert grid["missing_years"] == [2020]
    assert grid["series_incomplete"] is True

    complete = series_quality([2018, 2019, 2020])
    assert complete["series_incomplete"] is False
    assert complete["missing_years"] == []


def test_aggregations_and_aliases():
    values = [10.0, 20.0, 30.0, 40.0]
    assert normalize_aggregation("moyenne") == "mean"
    assert normalize_aggregation("médiane") == "median"
    assert normalize_aggregation("total") == "sum"
    assert aggregate_values(values, "mean") == pytest.approx(25.0)
    assert aggregate_values(values, "median") == pytest.approx(25.0)
    assert aggregate_values(values, "sum") == pytest.approx(100.0)
    assert aggregate_values(values, "min") == 10.0
    assert aggregate_values(values, "max") == 40.0

    summary = aggregate_summary(values, "median")
    assert summary == {
        "aggregate": pytest.approx(25.0),
        "median": pytest.approx(25.0),
        "min": 10.0,
        "max": 40.0,
        "total": pytest.approx(100.0),
    }
    with pytest.raises(InvalidAggregationError):
        normalize_aggregation("mode")


def test_sum_refuses_incompatible_units():
    assert require_compatible_units(["US$", "US$"], "sum") == {"US$"}
    with pytest.raises(UnitCompatibilityError):
        require_compatible_units(["US$", "%"], "sum")
    with pytest.raises(UnitCompatibilityError):
        require_compatible_units(["US$", None], "sum")
    with pytest.raises(UnitCompatibilityError):
        aggregate_values([1.0, 2.0], "sum", units=["%", "US$"])
    assert aggregate_values([1.0, 2.0], "sum", units=["%", "%"]) == 3.0


def test_detect_outliers_zscore_and_degenerate_case():
    rows = [
        {"iso3": "A", "country_name": "A", "value": 10.0, "year": 2022},
        {"iso3": "B", "country_name": "B", "value": 10.0, "year": 2022},
        {"iso3": "C", "country_name": "C", "value": 10.0, "year": 2022},
        {"iso3": "D", "country_name": "D", "value": 10.0, "year": 2022},
        {"iso3": "E", "country_name": "E", "value": 100.0, "year": 2022},
    ]
    analysis = detect_outliers(rows, threshold=1.5)
    assert analysis["degenerate"] is False
    assert [item["iso3"] for item in analysis["outliers"]] == ["E"]
    assert analysis["outliers"][0]["z_score"] > 1.5

    flat = detect_outliers(rows[:4], threshold=2.0)
    assert flat["degenerate"] is True
    assert flat["outliers"] == []


def test_correlation_strength_labels():
    assert correlation_strength(0.9) == "très forte positive"
    assert correlation_strength(-0.7) == "forte négative"
    assert correlation_strength(0.5) == "modérée positive"
    assert correlation_strength(-0.25) == "faible négative"
    assert correlation_strength(0.0) == "très faible positive"
    assert nature_for(True) == "imputée"
    assert nature_for(False) == "observée"


def test_build_metadata_statuses_and_warnings():
    observed = build_metadata("US$", natures=["observée", "observée"])
    assert observed["status"] == "observed"
    assert observed["imputation_rate"] == 0.0
    assert observed["warnings"] == []
    assert observed["unit"] == "US$"

    mixed = build_metadata(
        "US$",
        natures=["observée", "imputée"],
        series_incomplete=True,
        missing_years={"Nigeria (NGA)": [2020]},
    )
    assert mixed["status"] == "mixed"
    assert mixed["imputation_rate"] == 0.5
    assert mixed["imputed_values"] == 1
    assert mixed["total_values"] == 2
    assert mixed["series_incomplete"] is True
    assert mixed["missing_years"] == {"Nigeria (NGA)": [2020]}
    joined = " ".join(mixed["warnings"])
    assert "Taux d'imputation" in joined
    assert "Série incomplète" in joined
    assert "2020" in joined

    imputed = build_metadata("US$", total=3, imputed=3)
    assert imputed["status"] == "imputed"
    unknown = build_metadata("US$", total=0, imputed=0)
    assert unknown["status"] == "unknown"

    projected = build_metadata("US$", total=1, imputed=0, projected_reliable=True)
    assert projected["status"] == "projected_reliable"
    assert any("Projections fiables" in warning for warning in projected["warnings"])


# --- Integration with the tools on a small warehouse ----------------------

@pytest.fixture()
def conn() -> duckdb.DuckDBPyConnection:
    conn = duckdb.connect(":memory:")
    conn.execute("""
        CREATE TABLE dim_country (
            country_key INTEGER PRIMARY KEY, iso3_code VARCHAR, iso2_code VARCHAR,
            country_name VARCHAR, region VARCHAR, income_level VARCHAR,
            capital_city VARCHAR, latitude DOUBLE, longitude DOUBLE
        )
    """)
    conn.execute("""
        CREATE TABLE dim_indicator (
            indicator_key INTEGER PRIMARY KEY, indicator_code VARCHAR,
            indicator_name VARCHAR, category VARCHAR, unit VARCHAR, short_name VARCHAR
        )
    """)
    conn.execute(
        "CREATE TABLE dim_date (date_key INTEGER PRIMARY KEY, year INTEGER, decade VARCHAR, is_recent BOOLEAN)"
    )
    conn.execute("""
        CREATE TABLE fact_indicators (
            country_key INTEGER, indicator_key INTEGER, date_key INTEGER, value DOUBLE,
            yoy_change DOUBLE, is_imputed BOOLEAN, imputation_method VARCHAR, extracted_at TIMESTAMP
        )
    """)
    conn.execute("""
        CREATE TABLE projections (
            country_key INTEGER, indicator_key INTEGER, year INTEGER, projected_value DOUBLE,
            method VARCHAR, confidence DOUBLE, lower_80 DOUBLE, upper_80 DOUBLE, lower_95 DOUBLE,
            upper_95 DOUBLE, mase DOUBLE, n_backtest INTEGER, is_reliable BOOLEAN,
            is_plausible BOOLEAN, was_clipped BOOLEAN, base_year INTEGER, generated_at TIMESTAMP
        )
    """)

    countries = [
        (1, "NGA", "NG", "Nigeria", "West Africa", "Lower middle", "Abuja"),
        (2, "GHA", "GH", "Ghana", "West Africa", "Lower middle", "Accra"),
        (3, "KEN", "KE", "Kenya", "East Africa", "Lower middle", "Nairobi"),
        (4, "ZAF", "ZA", "South Africa", "Southern Africa", "Upper middle", "Pretoria"),
        (5, "ETH", "ET", "Ethiopia", "East Africa", "Low income", "Addis Ababa"),
    ]
    for key, iso3, iso2, name, region, income, capital in countries:
        conn.execute(
            "INSERT INTO dim_country VALUES (?,?,?,?,?,?,?,?,?)",
            [key, iso3, iso2, name, region, income, capital, 0.0, 0.0],
        )

    conn.execute(
        "INSERT INTO dim_indicator VALUES (?,?,?,?,?,?)",
        [10, "NY.GDP.MKTP.CD", "PIB", "Economy", "US$", "gdp"],
    )
    conn.execute(
        "INSERT INTO dim_indicator VALUES (?,?,?,?,?,?)",
        [11, "SP.POP.TOTL", "Population", "Economy", "habitants", "population"],
    )
    for year in (2018, 2019, 2020, 2021, 2022):
        conn.execute(
            "INSERT INTO dim_date VALUES (?,?,?,?)", [year, year, "2020s", True]
        )

    gdp = {
        "NGA": {2018: 100.0, 2019: 110.0, 2020: 120.0, 2021: 130.0, 2022: 160.0},
        "GHA": {2018: 50.0, 2019: 52.0, 2021: 54.0, 2022: 60.0},  # 2020 missing
        "KEN": {2018: 70.0, 2019: 72.0, 2020: 75.0, 2021: 78.0, 2022: 80.0},
        "ZAF": {2018: 300.0, 2019: 305.0, 2020: 310.0, 2021: 315.0, 2022: 320.0},
        "ETH": {2018: 40.0, 2019: 43.0, 2020: 46.0, 2021: 49.0, 2022: 52.0},
    }
    population = {"NGA": 200, "GHA": 30, "KEN": 50, "ZAF": 60, "ETH": 110}
    keys = {"NGA": 1, "GHA": 2, "KEN": 3, "ZAF": 4, "ETH": 5}
    for iso3, points in gdp.items():
        for year, value in points.items():
            imputed = iso3 == "GHA" and year == 2021
            conn.execute(
                "INSERT INTO fact_indicators VALUES (?,?,?,?,?,?,?,current_timestamp)",
                [keys[iso3], 10, year, value, None, imputed,
                 "knn" if imputed else None],
            )
    for iso3 in ("NGA", "GHA", "KEN", "ZAF", "ETH"):
        for year in (2018, 2019, 2020, 2021, 2022):
            conn.execute(
                "INSERT INTO fact_indicators VALUES (?,?,?,?,?,?,?,current_timestamp)",
                [keys[iso3], 11, year, population[iso3] * (1 + (year - 2018) * 0.02),
                 None, False, None],
            )

    conn.execute("""
        INSERT INTO projections (
            country_key, indicator_key, year, projected_value, method, is_reliable,
            is_plausible, base_year
        ) VALUES (1, 10, 2024, 400.0, 'linear', TRUE, TRUE, 2022)
    """)
    conn.execute("""
        INSERT INTO projections (
            country_key, indicator_key, year, projected_value, method, is_reliable,
            is_plausible, base_year
        ) VALUES (2, 10, 2024, 70.0, 'naive', FALSE, FALSE, 2022)
    """)
    return conn


def test_timeseries_metadata_flags_gap_and_imputation(conn):
    result = agent_tools.get_indicator_timeseries(conn, "gdp", ["Nigeria", "Ghana"])
    metadata = result["metadata"]
    assert metadata["unit"] == "US$"
    assert metadata["status"] == "mixed"
    assert metadata["series_incomplete"] is True
    assert metadata["missing_years"] == {"Ghana (GHA)": [2020]}
    assert metadata["imputation_rate"] == pytest.approx(1 / 9, abs=0.0001)
    assert result["indicator"]["unit"] == "US$"
    assert any("Taux d'imputation" in warning for warning in result["warnings"])
    assert any("Série incomplète" in warning for warning in result["warnings"])


def test_growth_metadata_flags_incomplete_series(conn):
    result = agent_tools.get_indicator_growth(conn, "gdp", ["Nigeria", "Ghana"])
    metadata = result["metadata"]
    assert metadata["unit"] == "US$"
    assert metadata["status"] == "mixed"
    assert metadata["series_incomplete"] is True
    assert metadata["missing_years"] == {"Ghana (GHA)": [2020]}
    assert result["growth"]["Nigeria (NGA)"]["cagr_pct"] == pytest.approx(12.468, abs=0.01)


def test_projection_metadata_and_reliable_only(conn):
    result = agent_tools.get_projections(conn, "gdp", ["Nigeria", "Ghana"])
    assert set(result["projections"]) == {"Nigeria (NGA)"}
    assert result["indicator"]["unit"] == "US$"
    metadata = result["metadata"]
    assert metadata["status"] == "projected_reliable"
    assert any("Projections fiables" in warning for warning in metadata["warnings"])
    assert result["projections"]["Nigeria (NGA)"][0]["nature"] == "projetée fiable"


def test_compare_and_profile_metadata_units(conn):
    compared = agent_tools.compare_countries(
        conn, "gdp", ["Nigeria", "Ghana", "Kenya"], year=2022
    )
    assert compared["metadata"]["unit"] == "US$"
    assert compared["indicator"]["unit"] == "US$"
    assert compared["metadata"]["status"] == "observed"

    missing = agent_tools.compare_countries(
        conn, "gdp", ["Nigeria", "Ghana"], year=2020
    )
    assert missing["metadata"]["series_incomplete"] is True
    assert "GHA" in " ".join(missing["warnings"])

    profile = agent_tools.get_country_profile(conn, "Nigeria")
    assert profile["headline_indicators"]["gdp"]["unit"] == "US$"
    assert profile["headline_indicators"]["population"]["unit"] == "habitants"
    assert profile["metadata"]["unit"] is None
    assert profile["metadata"]["status"] == "observed"
    assert any("unités" in warning for warning in profile["metadata"]["warnings"])


def test_regional_aggregate_uses_engine_and_metadata(conn):
    result = agent_tools.get_regional_aggregate(conn, "gdp", aggregation="mean")
    regions = {row["region"]: row for row in result["regions"]}
    assert regions["West Africa"]["countries"] == 2
    assert regions["West Africa"]["aggregate"] == pytest.approx(110.0)
    assert regions["West Africa"]["median"] == pytest.approx(110.0)
    assert regions["West Africa"]["min"] == 60.0
    assert regions["West Africa"]["max"] == 160.0
    assert regions["West Africa"]["total"] == pytest.approx(220.0)
    assert result["metadata"]["unit"] == "US$"
    assert result["metadata"]["status"] == "observed"
    assert result["indicator"]["unit"] == "US$"


def test_correlation_metadata_units_and_causality_warning(conn):
    result = agent_tools.get_correlation(conn, "gdp", "population", year=2022)
    metadata = result["metadata"]
    assert metadata["unit"] is None
    assert metadata["units"] == {
        "indicator_x": "US$",
        "indicator_y": "habitants",
    }
    assert metadata["status"] == "observed"
    assert any("causalité" in warning for warning in result["warnings"])
    assert result["indicator_x"]["unit"] == "US$"
    assert result["indicator_y"]["unit"] == "habitants"


def test_outliers_and_top_movers_metadata(conn):
    outliers = agent_tools.get_outliers(conn, "gdp", threshold=1.0)
    assert outliers["metadata"]["unit"] == "US$"
    assert outliers["metadata"]["status"] == "observed"
    assert outliers["outliers"]

    movers = agent_tools.get_top_movers(
        conn, "gdp", year_from=2019, year_to=2021, top_n=10
    )
    assert movers["metadata"]["unit"] == "US$"
    assert movers["metadata"]["series_incomplete"] is True
    assert "Ghana (GHA)" in movers["metadata"]["missing_years"]
    assert "GHA" in " ".join(movers["warnings"])


def test_coverage_metadata_units(conn):
    by_indicator = agent_tools.get_coverage(conn, indicator="gdp", country="Ghana")
    assert by_indicator["metadata"]["unit"] == "US$"
    assert by_indicator["metadata"]["status"] == "mixed"
    assert by_indicator["indicator"]["unit"] == "US$"

    by_country = agent_tools.get_coverage(conn, country="Ghana")
    assert by_country["metadata"]["units"]["gdp"] == "US$"
    assert by_country["metadata"]["units"]["population"] == "habitants"
    assert all("unit" in item for item in by_country["indicators"])

    by_pole = agent_tools.get_coverage(conn, pole="Economy")
    assert by_pole["metadata"]["unit"] is None
    assert by_pole["metadata"]["total_values"] > 0
    assert "metadata" in by_pole


def test_country_intelligence_metadata_and_units(conn):
    result = agent_tools.get_country_intelligence_tool(conn, "Nigeria")
    assert result["metadata"]["status"] in {"observed", "mixed"}
    assert result["headline"]["gdp"]["unit"] == "US$"
    assert all("unit" in rank for rank in result["ranks"])


def test_charts_inherit_metadata(conn):
    line = agent_tools.make_chart(
        conn, kind="line", indicator="gdp", countries=["Nigeria", "Ghana"]
    )
    assert line["metadata"]["unit"] == "US$"
    assert line["metadata"]["series_incomplete"] is True
    assert line["chart"]["unit"] == "US$"

    scatter = agent_tools.make_chart(
        conn, kind="scatter", indicator_x="gdp", indicator_y="population"
    )
    assert scatter["metadata"]["units"]["indicator_x"] == "US$"
    assert any("causalité" in warning for warning in scatter["warnings"])
    assert scatter["chart"]["x_unit"] == "US$"


def test_merge_metadata_combines_units_and_deduplicates_warnings(conn):
    from analytics import merge_metadata

    left = build_metadata("US$", natures=["observée"], warnings=["A"])
    right = build_metadata(
        "habitants", natures=["imputée"], series_incomplete=True, warnings=["A", "B"]
    )
    merged = merge_metadata(left, right)
    assert merged["series_incomplete"] is True
    assert merged["imputation_rate"] == 1.0
    assert merged["warnings"][:2] == ["A", "B"]
    assert merged["warnings"].count("A") == 1
    assert merged["status"] == left["status"]


# --- Edge cases: single country, country without data, empty projections ---

def test_growth_single_country_series_complete(conn):
    result = agent_tools.get_indicator_growth(conn, "gdp", ["Nigeria"])
    assert list(result["growth"]) == ["Nigeria (NGA)"]
    metadata = result["metadata"]
    assert metadata["unit"] == "US$"
    assert metadata["series_incomplete"] is False
    assert "missing_years" not in metadata
    assert metadata["imputation_rate"] == 0.0


def test_growth_country_without_data_is_flagged(conn):
    result = agent_tools.get_indicator_growth(
        conn, "gdp", ["Nigeria", "Kenya"], year_from=2022, year_to=2024
    )
    assert result["growth"] == {}
    assert "error" not in result
    assert result["metadata"]["series_incomplete"] is True
    assert any("assez de points" in warning for warning in result["warnings"])


def test_compare_countries_missing_country_at_year(conn):
    result = agent_tools.compare_countries(
        conn, "gdp", ["Nigeria", "Ghana", "Kenya"], year=2017
    )
    assert result["comparison"] == []
    assert result["metadata"]["unit"] == "US$"
    assert result["metadata"]["series_incomplete"] is True
    assert set(result["metadata"]["warnings"])  # non-empty: missing countries


def test_projections_empty_when_only_unreliable(conn):
    result = agent_tools.get_projections(conn, "gdp", ["Ghana"])
    assert result["projections"] == {}
    assert "note" in result
    assert result["metadata"]["unit"] == "US$"
    assert result["metadata"]["status"] == "projected_reliable"
    assert result["metadata"]["total_values"] == 0
    assert "Ghana" not in " ".join(result["projections"].keys())


def test_correlation_without_overlap_returns_error(conn):
    result = agent_tools.get_correlation(conn, "gdp", "population", year=2016)
    assert "error" in result
    assert "causalité" not in " ".join(result.get("warnings", []))


def test_regional_aggregate_sum_keeps_single_indicator_unit(conn):
    result = agent_tools.get_regional_aggregate(conn, "gdp", aggregation="sum")
    regions = {row["region"]: row for row in result["regions"]}
    assert regions["West Africa"]["aggregate"] == pytest.approx(220.0)
    assert regions["West Africa"]["total"] == pytest.approx(220.0)
    assert result["metadata"]["unit"] == "US$"
