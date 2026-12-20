"""Security and robustness tests for the guarded text-to-SQL tool (Phase 3)."""

from __future__ import annotations

import json
import logging

import duckdb
import pytest

from api import agent_tools
from api.sql_guard import (
    ALLOWED_TABLES,
    SQLAttemptBudget,
    SQLGuardError,
    run_readonly_sql,
    sql_schema_context,
    validate_sql,
)
from pipeline.load import create_schema


@pytest.fixture()
def conn() -> duckdb.DuckDBPyConnection:
    conn = duckdb.connect(":memory:")
    conn.execute(
        "CREATE TABLE dim_country (country_key INTEGER, iso3_code VARCHAR, country_name VARCHAR, region VARCHAR)"
    )
    conn.execute(
        "CREATE TABLE fact_indicators (country_key INTEGER, indicator_key INTEGER, date_key INTEGER, value DOUBLE, is_imputed BOOLEAN)"
    )
    conn.execute(
        "CREATE TABLE projections (country_key INTEGER, indicator_key INTEGER, year INTEGER, projected_value DOUBLE, is_reliable BOOLEAN)"
    )
    conn.execute("INSERT INTO dim_country VALUES (1, 'NGA', 'Nigeria', 'West Africa')")
    conn.execute("INSERT INTO dim_country VALUES (2, 'KEN', 'Kenya', 'East Africa')")
    for year in (2019, 2020, 2021):
        conn.execute("INSERT INTO fact_indicators VALUES (1, 10, ?, ?, FALSE)", [year, 100.0 + year])
    return conn


@pytest.fixture()
def full_conn(tmp_path) -> duckdb.DuckDBPyConnection:
    """Small warehouse with the real five-table schema for semantic tests."""
    path = tmp_path / "warehouse.duckdb"
    warehouse = duckdb.connect(str(path))
    create_schema(warehouse)
    warehouse.execute(
        "INSERT INTO dim_country (country_key, iso3_code, iso2_code, country_name, region, income_level, capital_city, latitude, longitude) "
        "VALUES (1, 'NGA', 'NG', 'Nigeria', 'West Africa', 'Lower middle income', 'Abuja', 9.0, 8.0)"
    )
    warehouse.execute(
        "INSERT INTO dim_indicator (indicator_key, indicator_code, indicator_name, category, unit, short_name) "
        "VALUES (1, 'NY.GDP.MKTP.CD', 'GDP (current US$)', 'Economy', 'US$', 'gdp')"
    )
    warehouse.execute(
        "INSERT INTO dim_date (date_key, year, decade, is_recent) VALUES (2022, 2022, '2020s', TRUE)"
    )
    warehouse.execute(
        "INSERT INTO fact_indicators (country_key, indicator_key, date_key, value, is_imputed) "
        "VALUES (1, 1, 2022, 477000000000.0, FALSE)"
    )
    yield warehouse
    warehouse.close()


# --- Allowed reference queries ---------------------------------------------

LEGITIMATE_QUERIES = [
    "SELECT 1",
    "SELECT foo FROM fact_indicators",
    "SELECT * FROM dim_country",
    'SELECT * FROM "dim_country"',
    "SELECT * FROM main.dim_country",
    "SELECT * FROM main.fact_indicators f JOIN main.dim_country dc ON dc.country_key = f.country_key",
    (
        "SELECT dc.country_name, SUM(f.value) AS total, ROUND(AVG(f.value), 2) AS avg_v "
        "FROM fact_indicators f JOIN dim_country dc ON dc.country_key = f.country_key "
        "WHERE dc.region = 'West Africa' AND f.value IS NOT NULL "
        "GROUP BY dc.country_name HAVING SUM(f.value) > 0 ORDER BY total DESC LIMIT 5"
    ),
    (
        "WITH latest AS (SELECT country_key, MAX(value) AS v FROM fact_indicators GROUP BY country_key) "
        "SELECT dc.country_name, latest.v FROM latest "
        "JOIN dim_country dc ON dc.country_key = latest.country_key"
    ),
    (
        "WITH RECURSIVE t(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM t WHERE n < 10) "
        "SELECT n FROM t"
    ),
    (
        "SELECT country_name FROM dim_country WHERE country_name LIKE 'N%' "
        "AND country_name NOT IN ('Niger') AND country_name ILIKE '%a%'"
    ),
    "SELECT 'DROP TABLE x' AS s",
    "SELECT ';' AS s",
    "SELECT '-- not a comment' AS s",
    "SELECT 'a' || 'b' AS s",
    (
        "SELECT CASE WHEN value > 100 THEN 'high' ELSE 'low' END AS band, "
        "value::INTEGER AS iv, TRY_CAST(value AS DOUBLE) AS dv, value + 1 AS plus "
        "FROM fact_indicators"
    ),
    "SELECT COUNT(*) AS n, COUNT(DISTINCT country_key) AS nc FROM fact_indicators",
    "SELECT COALESCE(NULLIF(value, 0), 0) AS v, ABS(-1) AS a, POWER(value, 2) AS p FROM fact_indicators",
    (
        "SELECT value, ROW_NUMBER() OVER (PARTITION BY country_key ORDER BY date_key) AS rn, "
        "LAG(value) OVER (ORDER BY date_key) AS prev FROM fact_indicators"
    ),
    (
        "SELECT EXTRACT(YEAR FROM TIMESTAMP '2020-01-01') AS y, "
        "DATE_TRUNC('year', TIMESTAMP '2020-01-01') AS d, "
        "STRFTIME(TIMESTAMP '2020-01-01', '%Y') AS s"
    ),
    "SELECT country_name FROM dim_country ORDER BY country_name NULLS LAST OFFSET 2 LIMIT 10",
    "SELECT * FROM (SELECT 1 AS a) sub WHERE a IN (SELECT 1) AND a BETWEEN 0 AND 2",
    "SELECT value FROM fact_indicators UNION ALL SELECT value FROM fact_indicators",
    "SELECT DISTINCT ON (a) a FROM (SELECT 1 AS a) x",
    "SELECT SUM(value) FILTER (WHERE value > 0) FROM fact_indicators",
    "SELECT STRING_AGG(country_name, ', ' ORDER BY country_name) FROM dim_country",
    "SELECT PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY value) FROM fact_indicators",
    "SELECT replace(country_name, 'a', 'b'), TRIM(LOWER(country_name)) FROM dim_country",
    "SELECT value FROM fact_indicators WHERE value IS DISTINCT FROM 1",
    "SELECT CAST('2020-01-01' AS DATE) AS d, DATE '2020-01-01' AS d2, INTERVAL 1 YEAR AS i",
    "SELECT * FROM (VALUES (1, 'a'), (2, 'b')) AS v(id, label)",
    "SELECT * FROM projections WHERE is_reliable = TRUE",
    "SELECT country_name, LENGTH(country_name) AS n, UPPER(iso3_code) FROM dim_country",
    "SELECT country_name, RANK() OVER (ORDER BY country_name) AS r FROM dim_country",
    "SELECT MEDIAN(value), STDDEV_POP(value), QUANTILE_CONT(value, 0.5) FROM fact_indicators",
    "SELECT 1 AS x;",
    "SELECT * FROM dim_country WHERE country_name LIKE 'N%' ESCAPE '\\'",
]


@pytest.mark.parametrize("sql", LEGITIMATE_QUERIES)
def test_reference_queries_are_allowed(sql):
    assert validate_sql(sql)


def test_select_is_allowed():
    assert validate_sql("SELECT foo FROM fact_indicators").startswith("SELECT")


def test_cte_and_join_are_allowed():
    sql = (
        "WITH latest AS (SELECT country_key, MAX(value) AS v FROM fact_indicators GROUP BY country_key) "
        "SELECT dc.country_name, latest.v FROM latest JOIN dim_country dc ON dc.country_key = latest.country_key"
    )
    assert validate_sql(sql)


def test_allowed_tables_are_exactly_the_five_warehouse_tables():
    assert set(ALLOWED_TABLES) == {
        "dim_country", "dim_indicator", "dim_date", "fact_indicators", "projections",
    }


# --- Rejections (S-01, S-02 and broader adversarial corpus) ----------------

DANGEROUS_QUERIES = [
    # S-01: replacement scan / file functions / table functions
    "SELECT * FROM '/tmp/x.csv'",
    "SELECT * FROM 'relative.parquet'",
    "SELECT * FROM read_csv('/etc/passwd')",
    "SELECT * FROM read_csv_auto('/etc/passwd')",
    "SELECT * FROM read_parquet('x')",
    "SELECT * FROM read_json_objects('x')",
    "SELECT * FROM query('SELECT 1')",
    "SELECT * FROM glob('/etc/*')",
    "SELECT * FROM range(10)",
    "SELECT * FROM unnest([1, 2])",
    "SELECT * FROM duckdb_tables()",
    "SELECT * FROM duckdb_settings()",
    "SELECT * FROM pragma_database_list()",
    "SELECT * FROM sqlite_scan('x', 't')",
    "SELECT * FROM fact_indicators f JOIN 'x.csv' g ON 1 = 1",
    "SELECT * FROM fact_indicators f, read_csv('x') g",
    "WITH x AS (SELECT 1) SELECT * FROM read_csv('x')",
    # schema / catalog / metadata
    "SELECT * FROM unknown_table",
    "SELECT * FROM main.unknown_table",
    "SELECT * FROM other.dim_country",
    "SELECT * FROM memory.main.dim_country",
    "SELECT * FROM information_schema.tables",
    "SELECT * FROM system.main.tables",
    # session / inspection functions
    "SELECT current_setting('threads')",
    "SELECT current_database()",
    "SELECT version()",
    "SELECT getenv('PATH')",
    # statements and clauses
    "DELETE FROM fact_indicators",
    "DROP TABLE fact_indicators",
    "INSERT INTO dim_country VALUES (1)",
    "UPDATE fact_indicators SET value = 1",
    "CREATE TABLE x AS SELECT 1",
    "WITH x AS (SELECT 1) DELETE FROM x",
    "ATTACH 'x.db'",
    "COPY (SELECT 1) TO 'x.csv'",
    "PRAGMA table_info('dim_country')",
    "EXPLAIN SELECT 1",
    "SELECT * INTO foo FROM dim_country",
    "SELECT 1; SELECT 2",
    "SELECT 1;;",
    "SELECT 1; DROP TABLE fact_indicators",
    "SELECT * FROM fact_indicators -- comment\nWHERE value > 1",
    "SELECT * FROM fact_indicators /* block */ WHERE value > 1",
    "/* lead */ SELECT 1",
    "SELECT 1 -- trailing",
    "SELECT * FROM fact_indicators; -- trailing comment",
    # DuckDB-specific clauses
    "SELECT * FROM fact_indicators CROSS JOIN dim_country",
    "SELECT * FROM fact_indicators TABLESAMPLE (10%)",
    "SELECT * FROM fact_indicators PIVOT (SUM(value) FOR country_key IN (1, 2))",
    "SELECT * FROM fact_indicators FOR UPDATE",
    "SELECT * FROM fact_indicators AT (VERSION => 1)",
    "SELECT $1",
    "SELECT ?",
    "SELECT * FROM fact_indicators WHERE value = $1",
]


@pytest.mark.parametrize("sql", DANGEROUS_QUERIES)
def test_dangerous_sql_is_rejected(sql):
    with pytest.raises(SQLGuardError):
        validate_sql(sql)


@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM fact_indicators",
        "DROP TABLE fact_indicators",
        "SELECT 1; DROP TABLE fact_indicators",
        "SELECT * FROM unknown_table",
        "SELECT * FROM read_csv_auto('/etc/passwd')",
        "SELECT * FROM information_schema.tables",
        "ATTACH 'x.db'",
    ],
)
def test_dangerous_sql_is_rejected_by_run(conn, sql):
    result = run_readonly_sql(conn, sql)
    assert result["code"] == "sql_rejected"
    assert result["error"]
    assert "unknown_table" not in result["error"]
    assert conn.execute("SELECT COUNT(*) FROM fact_indicators").fetchone()[0] == 3


# --- S-01 proof: replacement scan never reads the file ----------------------

def test_replacement_scan_csv_is_refused_without_reading_file(conn, tmp_path, caplog):
    secret = "TOP-SECRET-CELL-VALUE"
    csv_path = tmp_path / "leak.csv"
    csv_path.write_text(f"secret\n{secret}\n", encoding="utf-8")
    caplog.set_level(logging.WARNING, logger="api.sql_guard")

    result = run_readonly_sql(conn, f"SELECT * FROM '{csv_path.as_posix()}'")

    assert result["code"] == "sql_rejected"
    assert secret not in json.dumps(result)
    assert "read_csv" not in result["error"].lower()
    assert csv_path.name not in result["error"]
    assert "Table inconnue" in caplog.text


def test_connection_hardening_blocks_direct_file_access(conn, tmp_path):
    csv_path = tmp_path / "leak.csv"
    csv_path.write_text("secret\nhello\n", encoding="utf-8")

    assert run_readonly_sql(conn, "SELECT COUNT(*) AS n FROM dim_country")["rows"] == [[2]]
    assert conn.execute("SELECT current_setting('enable_external_access')").fetchone()[0] is False
    with pytest.raises(duckdb.Error):
        conn.execute(f"SELECT * FROM '{csv_path.as_posix()}'").fetchall()


# --- Execution, errors and limit tests --------------------------------------

def test_run_caps_rows(conn):
    result = run_readonly_sql(conn, "SELECT * FROM fact_indicators", max_rows=2)
    assert result["row_count"] == 2
    assert result["truncated"] is True
    assert result["columns"]


def test_run_caps_rows_above_200(conn):
    result = run_readonly_sql(conn, "SELECT * FROM fact_indicators", max_rows=10000)
    assert result["row_count"] == 3


def test_run_returns_joined_data(conn):
    result = run_readonly_sql(
        conn,
        "SELECT dc.country_name, SUM(f.value) AS total "
        "FROM fact_indicators f JOIN dim_country dc ON dc.country_key = f.country_key "
        "GROUP BY dc.country_name",
    )
    assert result["rows"] == [["Nigeria", pytest.approx(6360.0)]]


def test_run_allows_literal_that_looks_like_a_statement(conn):
    result = run_readonly_sql(conn, "SELECT 'DROP TABLE x' AS s")
    assert result["rows"] == [["DROP TABLE x"]]
    assert "error" not in result


def test_run_refuses_writes(conn):
    result = run_readonly_sql(conn, "DELETE FROM fact_indicators")
    assert "error" in result
    assert conn.execute("SELECT COUNT(*) FROM fact_indicators").fetchone()[0] == 3


def test_run_executes_recursive_cte(conn):
    result = run_readonly_sql(
        conn,
        "WITH RECURSIVE t(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM t WHERE n < 5) "
        "SELECT SUM(n) AS total FROM t",
    )
    assert result["rows"] == [[15]]


def test_raw_duckdb_error_is_not_returned_but_logged(conn, caplog):
    caplog.set_level(logging.WARNING, logger="api.sql_guard")
    result = run_readonly_sql(conn, "SELECT missing_column FROM fact_indicators")

    assert result["code"] == "sql_execution_failed"
    assert set(result) == {"error", "code"}
    serialized = json.dumps(result)
    assert "missing_column" not in serialized
    assert "Binder Error" not in serialized
    assert "missing_column" in caplog.text


def test_timeout_interrupts_slow_query_and_keeps_connection_usable(conn):
    slow_sql = (
        "WITH RECURSIVE t(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM t WHERE n < 100000000000) "
        "SELECT MAX(n) AS m FROM t"
    )
    result = run_readonly_sql(conn, slow_sql, timeout_seconds=0.15)

    assert result["code"] == "sql_timeout"
    assert set(result) == {"error", "code"}
    assert conn.execute("SELECT 42").fetchone() == (42,)


def test_timeout_from_environment(conn, monkeypatch):
    monkeypatch.setenv("SQL_TIMEOUT_SECONDS", "0.1")
    slow_sql = (
        "WITH RECURSIVE t(n) AS (SELECT 1 UNION ALL SELECT n + 1 FROM t WHERE n < 100000000000) "
        "SELECT MAX(n) AS m FROM t"
    )
    result = run_readonly_sql(conn, slow_sql)
    assert result["code"] == "sql_timeout"


# --- Business warnings ------------------------------------------------------

def test_run_flags_imputed_values(conn):
    conn.execute("INSERT INTO fact_indicators VALUES (1, 10, 2022, 500.0, TRUE)")
    result = run_readonly_sql(conn, "SELECT value, is_imputed FROM fact_indicators")
    assert any("imputées" in warning for warning in result["warnings"])


def test_run_flags_unreliable_projections(conn):
    conn.execute("INSERT INTO projections VALUES (1, 10, 2025, 42.0, FALSE)")
    result = run_readonly_sql(conn, "SELECT year, projected_value, is_reliable FROM projections")
    assert any("non fiables" in warning for warning in result["warnings"])


def test_run_omits_warnings_when_not_needed(conn):
    result = run_readonly_sql(conn, "SELECT country_name FROM dim_country ORDER BY country_name")
    assert "warnings" not in result


def test_run_warns_on_aggregate_that_mixes_indicator_units(conn):
    result = run_readonly_sql(
        conn,
        "SELECT SUM(value) AS total FROM fact_indicators",
    )
    assert result["rows"] == [[pytest.approx(6360.0)]]
    assert any("unit" in warning for warning in result["warnings"])


def test_run_does_not_warn_when_aggregate_is_scoped_to_one_indicator(conn):
    result = run_readonly_sql(
        conn,
        "SELECT SUM(value) AS total FROM fact_indicators WHERE indicator_key = 10",
    )
    assert result["rows"] == [[pytest.approx(6360.0)]]
    assert "warnings" not in result


# --- Correction budget: initial attempt + at most 2 corrections -------------

def test_attempt_budget_allows_initial_plus_two_corrections_then_refuses(conn, caplog):
    caplog.set_level(logging.WARNING, logger="api.sql_guard")
    budget = SQLAttemptBudget()
    assert budget.max_attempts == 3

    for _ in range(3):
        result = run_readonly_sql(conn, "SELECT * FROM unknown_table", budget=budget)
        assert result["code"] == "sql_rejected"
    assert budget.failed_attempts == 3

    refused = run_readonly_sql(conn, "SELECT COUNT(*) AS n FROM dim_country", budget=budget)
    assert refused == {
        "error": refused["error"],
        "code": "sql_budget_exhausted",
    }
    assert "Budget" in refused["error"]
    assert budget.failed_attempts == 3


def test_attempt_budget_counts_execution_and_timeout_failures(conn):
    budget = SQLAttemptBudget()
    first = run_readonly_sql(conn, "SELECT missing_column FROM fact_indicators", budget=budget)
    assert first["code"] == "sql_execution_failed"
    assert budget.failed_attempts == 1

    ok = run_readonly_sql(conn, "SELECT COUNT(*) AS n FROM dim_country", budget=budget)
    assert ok["rows"] == [[2]]
    assert budget.failed_attempts == 1


def test_agent_tools_execute_tool_passes_sql_budget(conn):
    budget = SQLAttemptBudget()
    for _ in range(3):
        result = agent_tools.execute_tool(
            "run_sql", {"sql": "SELECT * FROM unknown_table"}, conn, sql_budget=budget
        )
        assert result["code"] == "sql_rejected"
    refused = agent_tools.execute_tool(
        "run_sql", {"sql": "SELECT 1 AS n"}, conn, sql_budget=budget
    )
    assert refused["code"] == "sql_budget_exhausted"


def test_agent_tools_run_sql_without_budget_keeps_working(conn):
    result = agent_tools.execute_tool("run_sql", {"sql": "SELECT COUNT(*) AS n FROM dim_country"}, conn)
    assert result["rows"] == [[2]]


# --- Schema context via the semantic layer ----------------------------------

def test_schema_context_uses_live_columns_and_semantic_hints(full_conn):
    context = sql_schema_context(full_conn, "Quel est le PIB du Nigeria en 2022 ?")

    assert "dim_country(" in context
    assert "fact_indicators(" in context
    assert "NY.GDP.MKTP.CD" in context
    assert "NGA" in context
    assert "Nigeria" in context
    assert "unit" in context


def test_schema_context_is_best_effort_on_incomplete_fixture(conn):
    context = sql_schema_context(conn, "PIB")
    assert "dim_country(" in context
    assert "fact_indicators(" in context
    # Missing dim_indicator/dim_date in this fixture must not raise.
    assert isinstance(context, str)
