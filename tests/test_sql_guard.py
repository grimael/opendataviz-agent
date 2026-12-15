"""Security tests for the guarded text-to-SQL tool."""

import duckdb
import pytest

from api.sql_guard import SQLGuardError, run_readonly_sql, validate_sql


@pytest.fixture()
def conn() -> duckdb.DuckDBPyConnection:
    conn = duckdb.connect(":memory:")
    conn.execute(
        "CREATE TABLE dim_country (country_key INTEGER, iso3_code VARCHAR, country_name VARCHAR, region VARCHAR)"
    )
    conn.execute(
        "CREATE TABLE fact_indicators (country_key INTEGER, indicator_key INTEGER, date_key INTEGER, value DOUBLE, is_imputed BOOLEAN)"
    )
    conn.execute("INSERT INTO dim_country VALUES (1, 'NGA', 'Nigeria', 'West Africa')")
    conn.execute("INSERT INTO dim_country VALUES (2, 'KEN', 'Kenya', 'East Africa')")
    for year in (2019, 2020, 2021):
        conn.execute("INSERT INTO fact_indicators VALUES (1, 10, ?, ?, FALSE)", [year, 100.0 + year])
    return conn


def test_select_is_allowed():
    assert validate_sql("SELECT foo FROM fact_indicators").startswith("SELECT")


def test_cte_and_join_are_allowed():
    sql = (
        "WITH latest AS (SELECT country_key, MAX(value) AS v FROM fact_indicators GROUP BY country_key) "
        "SELECT dc.country_name, latest.v FROM latest JOIN dim_country dc ON dc.country_key = latest.country_key"
    )
    assert validate_sql(sql)


@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM fact_indicators",
        "DROP TABLE fact_indicators",
        "SELECT 1; DROP TABLE fact_indicators",
        "SELECT * FROM fact_indicators -- comment",
        "SELECT * FROM unknown_table",
        "SELECT * FROM fact_indicators CROSS JOIN dim_country",
        "SELECT * FROM read_csv_auto('/etc/passwd')",
        "SELECT * FROM information_schema.tables",
        "ATTACH 'x.db'",
    ],
)
def test_dangerous_sql_is_rejected(sql):
    with pytest.raises(SQLGuardError):
        validate_sql(sql)


def test_run_caps_rows(conn):
    result = run_readonly_sql(conn, "SELECT * FROM fact_indicators", max_rows=2)
    assert result["row_count"] == 2
    assert result["truncated"] is True
    assert result["columns"]


def test_run_returns_joined_data(conn):
    result = run_readonly_sql(
        conn,
        "SELECT dc.country_name, SUM(f.value) AS total "
        "FROM fact_indicators f JOIN dim_country dc ON dc.country_key = f.country_key "
        "GROUP BY dc.country_name",
    )
    assert result["rows"] == [["Nigeria", pytest.approx(6360.0)]]


def test_run_refuses_writes(conn):
    result = run_readonly_sql(conn, "DELETE FROM fact_indicators")
    assert "error" in result
    assert conn.execute("SELECT COUNT(*) FROM fact_indicators").fetchone()[0] == 3


def test_run_reports_bad_sql_without_crashing(conn):
    result = run_readonly_sql(conn, "SELECT missing_column FROM fact_indicators")
    assert "error" in result
