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


def test_dimensions_upsert_preserves_existing_keys_and_secondary_rows():
    from pipeline.load import load_dimensions

    conn = duckdb.connect(":memory:")
    create_schema(conn)
    conn.execute(
        "INSERT INTO dim_country (country_key, iso3_code, iso2_code, country_name) VALUES (1, 'NGA', 'NG', 'Nigeria')"
    )
    conn.execute(
        "INSERT INTO dim_indicator (indicator_key, indicator_code, indicator_name) VALUES (20, 'NY.GDP.MKTP.CD', 'GDP')"
    )
    conn.execute(
        "INSERT INTO dim_indicator (indicator_key, indicator_code, indicator_name) VALUES (61, 'IMF_NGDP_RPCH', 'IMF growth')"
    )
    conn.execute(
        "INSERT INTO dim_date (date_key, year) VALUES (2020, 2020)"
    )
    load_dimensions(
        conn,
        {
            "dim_country": [
                {
                    "country_key": 1,
                    "iso3_code": "NGA",
                    "iso2_code": "NG",
                    "country_name": "Nigeria",
                    "region": "Western Africa",
                }
            ],
            "dim_indicator": [
                {
                    "indicator_key": 1,
                    "indicator_code": "NY.GDP.MKTP.CD",
                    "indicator_name": "GDP updated",
                    "category": "Economy",
                    "unit": "US$",
                    "short_name": "gdp",
                },
                {
                    "indicator_key": 2,
                    "indicator_code": "SL.TLF.CACT.ZS",
                    "indicator_name": "Labour force participation",
                    "category": "Labour",
                    "unit": "%",
                    "short_name": "labor_force_participation",
                },
            ],
            "dim_date": [],
        },
    )
    assert conn.execute(
        "SELECT indicator_key FROM dim_indicator WHERE indicator_code = 'NY.GDP.MKTP.CD'"
    ).fetchone() == (20,)
    assert conn.execute(
        "SELECT indicator_key, indicator_name FROM dim_indicator WHERE indicator_code = 'IMF_NGDP_RPCH'"
    ).fetchone() == (61, "IMF growth")
    new_key = conn.execute(
        "SELECT indicator_key FROM dim_indicator WHERE indicator_code = 'SL.TLF.CACT.ZS'"
    ).fetchone()[0]
    assert new_key > 61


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
