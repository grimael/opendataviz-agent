"""Tests for the incremental fact loader.

The loader must never erase an indicator's history when that indicator simply
was not refreshed in the current run (e.g. a transient API failure). This is
the regression that made total GDP disappear from the warehouse.
"""

import duckdb

from pipeline.load import create_schema, load_facts


def _fact(country_key, indicator_key, indicator_code, year, value):
    return {
        "country_key": country_key,
        "indicator_key": indicator_key,
        "indicator_code": indicator_code,
        "date_key": year,
        "value": value,
        "yoy_change": None,
    }


def _warehouse() -> duckdb.DuckDBPyConnection:
    conn = duckdb.connect(":memory:")
    create_schema(conn)
    conn.execute(
        "INSERT INTO dim_country (country_key, iso3_code, iso2_code, country_name) VALUES (1, 'NGA', 'NG', 'Nigeria')"
    )
    conn.execute(
        "INSERT INTO dim_indicator (indicator_key, indicator_code, indicator_name) VALUES (20, 'NY.GDP.MKTP.CD', 'GDP')"
    )
    conn.execute(
        "INSERT INTO dim_indicator (indicator_key, indicator_code, indicator_name) VALUES (21, 'SP.POP.TOTL', 'Population')"
    )
    conn.execute(
        "INSERT INTO dim_date (date_key, year) VALUES (2020, 2020), (2021, 2021)"
    )
    return conn


def test_missing_indicator_keeps_previous_history():
    conn = _warehouse()
    load_facts(conn, [
        _fact(1, 20, "NY.GDP.MKTP.CD", 2020, 100.0),
        _fact(1, 21, "SP.POP.TOTL", 2020, 10.0),
    ])

    # A later run only refreshed population; GDP must survive untouched.
    load_facts(conn, [
        _fact(1, 21, "SP.POP.TOTL", 2020, 11.0),
    ])

    gdp = conn.execute(
        "SELECT value FROM fact_indicators WHERE indicator_key = 20"
    ).fetchall()
    population = conn.execute(
        "SELECT value FROM fact_indicators WHERE indicator_key = 21"
    ).fetchall()
    assert gdp == [(100.0,)]
    assert population == [(11.0,)]


def test_empty_run_keeps_entire_warehouse():
    conn = _warehouse()
    load_facts(conn, [
        _fact(1, 20, "NY.GDP.MKTP.CD", 2020, 100.0),
        _fact(1, 21, "SP.POP.TOTL", 2020, 10.0),
    ])

    load_facts(conn, [])

    assert conn.execute("SELECT COUNT(*) FROM fact_indicators").fetchone()[0] == 2


def test_refreshed_indicator_replaces_its_own_points():
    conn = _warehouse()
    load_facts(conn, [
        _fact(1, 20, "NY.GDP.MKTP.CD", 2020, 100.0),
        _fact(1, 20, "NY.GDP.MKTP.CD", 2021, 120.0),
    ])

    load_facts(conn, [
        _fact(1, 20, "NY.GDP.MKTP.CD", 2021, 125.0),
    ])

    rows = conn.execute(
        "SELECT date_key, value FROM fact_indicators WHERE indicator_key = 20 ORDER BY date_key"
    ).fetchall()
    assert rows == [(2021, 125.0)]
