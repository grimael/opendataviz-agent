"""Unit tests for the analytical tools added to the conversational agent.

They run against a tiny in-memory warehouse, so they need no fixture file and
no network access. Each tool is exercised on deterministic data.
"""

import duckdb
import pytest

from api.agent_tools import (
    get_correlation,
    get_coverage,
    get_indicator_growth,
    get_outliers,
    get_regional_aggregate,
    get_top_movers,
    make_chart,
)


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

    for row in [
        (10, "NY.GDP.MKTP.CD", "PIB", "Economy", "USD", "gdp"),
        (11, "SP.POP.TOTL", "Population", "Economy", "habitants", "population"),
    ]:
        conn.execute("INSERT INTO dim_indicator VALUES (?,?,?,?,?,?)", list(row))

    for year in (2018, 2019, 2020, 2021, 2022):
        conn.execute("INSERT INTO dim_date VALUES (?,?,?,?)", [year, year, str(year // 10), True])

    gdp = {
        "NGA": [(2018, 100.0), (2019, 110.0), (2020, 120.0), (2021, 130.0), (2022, 160.0)],
        "GHA": [(2018, 50.0), (2019, 52.0), (2020, 54.0), (2021, 56.0), (2022, 60.0)],
        "KEN": [(2018, 70.0), (2019, 72.0), (2020, 75.0), (2021, 78.0), (2022, 80.0)],
        "ZAF": [(2018, 300.0), (2019, 305.0), (2020, 310.0), (2021, 315.0), (2022, 320.0)],
        "ETH": [(2018, 40.0), (2019, 43.0), (2020, 46.0), (2021, 49.0), (2022, 52.0)],
    }
    population = {"NGA": 200, "GHA": 30, "KEN": 50, "ZAF": 60, "ETH": 110}
    keys = {"NGA": 1, "GHA": 2, "KEN": 3, "ZAF": 4, "ETH": 5}
    for iso3, points in gdp.items():
        for year, value in points:
            conn.execute(
                "INSERT INTO fact_indicators VALUES (?,?,?,?,?,?,?,current_timestamp)",
                [keys[iso3], 10, year, value, None, False, None],
            )
            conn.execute(
                "INSERT INTO fact_indicators VALUES (?,?,?,?,?,?,?,current_timestamp)",
                [keys[iso3], 11, year, population[iso3] * (1 + (year - 2018) * 0.02), None, False, None],
            )
    return conn


def test_growth_returns_cagr_and_total_change(conn):
    result = get_indicator_growth(conn, "gdp", ["Nigeria", "Ghana"])
    nigeria = result["growth"]["Nigeria (NGA)"]
    assert nigeria["first_year"] == 2018
    assert nigeria["last_year"] == 2022
    assert nigeria["absolute_change"] == pytest.approx(60.0)
    assert nigeria["total_change_pct"] == pytest.approx(60.0)
    assert nigeria["cagr_pct"] == pytest.approx(12.468, abs=0.01)
    assert nigeria["last_nature"] == "observée"


def test_growth_rejects_unknown_indicator(conn):
    assert "error" in get_indicator_growth(conn, "not_an_indicator", ["Nigeria"])


def test_regional_aggregate_groups_by_region(conn):
    result = get_regional_aggregate(conn, "gdp", aggregation="mean")
    regions = {row["region"]: row for row in result["regions"]}
    assert regions["West Africa"]["countries"] == 2
    assert regions["West Africa"]["aggregate"] == pytest.approx(110.0)
    assert regions["East Africa"]["aggregate"] == pytest.approx(66.0)


def test_regional_aggregate_rejects_unknown_aggregation(conn):
    assert "error" in get_regional_aggregate(conn, "gdp", aggregation="mode")


def test_correlation_returns_r_and_points(conn):
    result = get_correlation(conn, "gdp", "population")
    assert result["year"] == 2022
    assert result["n"] == 5
    assert -1.0 <= result["pearson_r"] <= 1.0
    assert len(result["points"]) == 5
    assert "interpretation" in result


def test_outliers_flags_extreme_country(conn):
    result = get_outliers(conn, "gdp", threshold=1.0)
    flagged = {row["iso3"] for row in result["outliers"]}
    assert "ZAF" in flagged


def test_top_movers_ranks_changes(conn):
    result = get_top_movers(conn, "gdp", year_from=2018, year_to=2022, top_n=3)
    assert result["year_from"] == 2018
    assert result["year_to"] == 2022
    assert result["movers"][0]["iso3"] == "NGA"
    assert result["movers"][0]["absolute_change"] == pytest.approx(60.0)


def test_top_movers_rejects_inverted_years(conn):
    assert "error" in get_top_movers(conn, "gdp", year_from=2022, year_to=2018)


def test_coverage_by_indicator_and_country(conn):
    by_indicator = get_coverage(conn, indicator="gdp")
    assert len(by_indicator["countries"]) == 5
    assert by_indicator["countries"][0]["observations"] == 5

    by_country = get_coverage(conn, country="Kenya")
    assert by_country["iso3"] == "KEN"
    assert len(by_country["indicators"]) == 2


def test_make_chart_line_aligns_series_on_years(conn):
    result = make_chart(conn, kind="line", indicator="gdp", countries=["Nigeria", "Ghana"])
    chart = result["chart"]
    assert chart["kind"] == "line"
    assert chart["labels"] == ["2018", "2019", "2020", "2021", "2022"]
    assert len(chart["series"]) == 2
    nigeria = next(item for item in chart["series"] if "NGA" in item["label"])
    assert nigeria["data"][-1] == pytest.approx(160.0)
    assert chart["unit"] == "USD"


def test_make_chart_bar_uses_ranking(conn):
    result = make_chart(conn, kind="bar", indicator="gdp", top_n=3, year=2022)
    chart = result["chart"]
    assert chart["kind"] == "bar"
    assert chart["labels"][0] == "South Africa"
    assert chart["series"][0]["data"][0] == pytest.approx(320.0)
    assert len(chart["labels"]) == 3


def test_make_chart_scatter_exposes_points(conn):
    result = make_chart(conn, kind="scatter", indicator_x="gdp", indicator_y="population")
    chart = result["chart"]
    assert chart["kind"] == "scatter"
    assert len(chart["points"]) == 5
    assert {"x", "y", "label"} <= set(chart["points"][0])


def test_make_chart_rejects_unknown_kind(conn):
    assert "error" in make_chart(conn, kind="donut", indicator="gdp")


def test_make_chart_is_exposed_to_the_llm():
    from api.agent_tools import TOOL_SCHEMAS

    names = {schema["function"]["name"] for schema in TOOL_SCHEMAS}
    assert "make_chart" in names
    assert "search_documentation" in names
    assert "search_reference" in names
    assert "run_sql" in names
    assert len(names) == 19


# --- Evaluation scenarios -------------------------------------------------
# These are the deterministic half of the agent evaluation: for a realistic
# analyst question, the tool the LLM is expected to reach for must return a
# grounded, usable payload. The LLM itself is not called here, so the suite
# runs offline and stays fast.

def test_eval_who_progressed_most(conn):
    result = get_top_movers(conn, "gdp", year_from=2018, year_to=2022, top_n=1)
    assert result["movers"][0]["iso3"] == "NGA"


def test_eval_relationship_between_indicators(conn):
    result = get_correlation(conn, "gdp", "population")
    assert result["n"] == 5
    assert "pearson_r" in result


def test_eval_regional_comparison(conn):
    result = get_regional_aggregate(conn, "gdp", aggregation="median")
    assert {row["region"] for row in result["regions"]} == {"West Africa", "East Africa", "Southern Africa"}


def test_eval_chart_follows_the_question(conn):
    result = make_chart(conn, kind="line", indicator="gdp", countries=["Nigeria"])
    assert result["chart"]["series"][0]["data"][-1] == pytest.approx(160.0)


def test_eval_methodology_question_uses_documentation():
    from api.knowledge import search_documentation

    result = search_documentation("comment sont calculées les projections")
    assert result["results"]



