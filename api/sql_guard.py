"""Guard rails for agent-generated SQL.

The conversational agent can answer arbitrary data questions through a single
read-only SQL tool. Letting an LLM emit SQL is powerful, so every query crosses
this module first. Defence in depth:

1. **SQLGlot AST validation** (DuckDB dialect): exactly one ``SELECT``/``WITH``
   query, a default-deny whitelist of expression node types, a whitelist of SQL
   functions, and table references restricted to the five warehouse tables or
   locally defined CTEs. Table functions, string literals in table position
   (DuckDB replacement scans), comments, DDL/DML and host/pragma functions are
   rejected before DuckDB ever sees the query.
2. **Connection hardening**: before execution the connection gets
   ``enable_external_access=false`` (no filesystem/extension/attach access),
   a memory limit and a thread cap, in addition to the read-only opening from
   ``api/db.py``.
3. **Bounded execution**: the query runs with a timeout (``conn.interrupt()``
   from a supervising thread), a hard row cap (<= 200) and a column cap.
4. **Safe errors**: callers (and therefore the LLM) only receive a generic
   message plus a stable ``code``; raw DuckDB/validation details stay in server
   logs.
5. **Correction budget**: a per-question :class:`SQLAttemptBudget` allows the
   initial attempt plus at most two corrections.
"""

from __future__ import annotations

import datetime as dt
import decimal
import logging
import os
import threading
import time
from dataclasses import dataclass
from typing import Any

import duckdb
import sqlglot

from .observability import metrics
from sqlglot import exp
from sqlglot.errors import ParseError, TokenError
from sqlglot.tokens import TokenType

logger = logging.getLogger(__name__)

MAX_SQL_LENGTH = 4000
MAX_ROWS = 200
MAX_COLUMNS = 100
MAX_SQL_CORRECTIONS = 2
DEFAULT_SQL_TIMEOUT_SECONDS = 5.0
DEFAULT_SQL_MEMORY_LIMIT = "256MB"
DEFAULT_SQL_THREADS = 2

ALLOWED_TABLES = frozenset(
    {
        "dim_country",
        "dim_indicator",
        "dim_date",
        "fact_indicators",
        "projections",
    }
)

# Query roots accepted after parsing. ``WITH`` is attached to the SELECT/set
# operation node by SQLGlot, so it needs no separate entry.
ALLOWED_STATEMENT_TYPES = (exp.Select, exp.Union, exp.Intersect, exp.Except)

# Default-deny whitelist of non-function AST nodes. Anything not listed (and
# not an allowed function, validated separately) is refused. Notably absent:
# TableSample, Pivot, Lock, Into, Command, Placeholder/Parameter, Lambda,
# Bracket/Slice and every DDL/DML node.
ALLOWED_NODE_TYPES = frozenset(
    {
        # clauses / structure
        exp.Alias,
        exp.CTE,
        exp.Distinct,
        exp.DPipe,
        exp.Filter,
        exp.From,
        exp.Group,
        exp.Having,
        exp.Join,
        exp.Limit,
        exp.Offset,
        exp.Order,
        exp.Ordered,
        exp.Qualify,
        exp.Select,
        exp.Subquery,
        exp.TableAlias,
        exp.Values,
        exp.Where,
        exp.Window,
        exp.With,
        exp.WithinGroup,
        # identifiers / literals
        exp.Boolean,
        exp.Column,
        exp.DataType,
        exp.Identifier,
        exp.Interval,
        exp.Literal,
        exp.Null,
        exp.Star,
        exp.Table,
        exp.Tuple,
        exp.Var,
        # operators and predicates (non-Func node classes)
        exp.Add,
        exp.Between,
        exp.Div,
        exp.EQ,
        exp.Escape,
        exp.GT,
        exp.GTE,
        exp.In,
        exp.Is,
        exp.Like,
        exp.ILike,
        exp.LT,
        exp.LTE,
        exp.Mod,
        exp.Mul,
        exp.Neg,
        exp.NEQ,
        exp.Not,
        exp.NullSafeEQ,
        exp.NullSafeNEQ,
        exp.Paren,
        exp.Sub,
        exp.Union,
        exp.Intersect,
        exp.Except,
    }
)

# Whitelist of SQL function names (canonical SQLGlot ``sql_name()`` or the raw
# name for ``exp.Anonymous``). Default-deny: filesystem, metadata, pragma,
# session and evaluation helpers are absent and therefore rejected.
ALLOWED_FUNCTIONS = frozenset(
    {
        # logical connectors / syntax-like functions that subclass exp.Func
        "AND",
        "OR",
        "XOR",
        "CASE",
        "IF",
        "CAST",
        "TRY_CAST",
        "ARRAY",
        "STRUCT",
        # aggregates
        "SUM",
        "AVG",
        "COUNT",
        "MIN",
        "MAX",
        "MEDIAN",
        "STDDEV",
        "STDDEV_SAMP",
        "STDDEV_POP",
        "VARIANCE",
        "VARIANCE_POP",
        "PERCENTILE_CONT",
        "PERCENTILE_DISC",
        "QUANTILE_CONT",
        "QUANTILE_DISC",
        "APPROX_DISTINCT",
        "APPROX_QUANTILE",
        "GROUP_CONCAT",
        "STRING_AGG",
        "ARRAY_AGG",
        "LIST",
        "FIRST",
        "LAST",
        "ANY_VALUE",
        "ARG_MIN",
        "ARG_MAX",
        "LOGICAL_AND",
        "LOGICAL_OR",
        "BOOL_AND",
        "BOOL_OR",
        "BITWISE_AND_AGG",
        "BITWISE_OR_AGG",
        "BITWISE_XOR_AGG",
        "PRODUCT",
        # window functions
        "ROW_NUMBER",
        "RANK",
        "DENSE_RANK",
        "NTILE",
        "LAG",
        "LEAD",
        "FIRST_VALUE",
        "LAST_VALUE",
        "NTH_VALUE",
        "CUME_DIST",
        "PERCENT_RANK",
        # math
        "ABS",
        "ROUND",
        "CEIL",
        "CEILING",
        "FLOOR",
        "TRUNC",
        "POWER",
        "POW",
        "SQRT",
        "CBRT",
        "LN",
        "LOG",
        "LOG10",
        "LOG2",
        "EXP",
        "MOD",
        "SIGN",
        "GREATEST",
        "LEAST",
        "PI",
        "DEGREES",
        "RADIANS",
        "SIN",
        "COS",
        "TAN",
        "ASIN",
        "ACOS",
        "ATAN",
        "ATAN2",
        "IS_NAN",
        "IS_INF",
        "ISFINITE",
        # strings
        "LOWER",
        "UPPER",
        "INITCAP",
        "TRIM",
        "LTRIM",
        "RTRIM",
        "LENGTH",
        "CHAR_LENGTH",
        "OCTET_LENGTH",
        "SUBSTRING",
        "SUBSTR",
        "REPLACE",
        "CONCAT",
        "CONCAT_WS",
        "LEFT",
        "RIGHT",
        "PAD",
        "LPAD",
        "RPAD",
        "REVERSE",
        "REPEAT",
        "STR_POSITION",
        "POSITION",
        "STRPOS",
        "INSTR",
        "SPLIT_PART",
        "REGEXP_LIKE",
        "REGEXP_MATCHES",
        "REGEXP_REPLACE",
        "REGEXP_EXTRACT",
        "CONTAINS",
        "STARTS_WITH",
        "ENDS_WITH",
        "PREFIX",
        "SUFFIX",
        "ASCII",
        "CHR",
        "UNICODE",
        "MD5",
        "SHA2",
        "HEX",
        "ENCODE",
        "DECODE",
        "FORMAT",
        "PRINTF",
        "SPLIT",
        "STRING_SPLIT",
        # conditional
        "COALESCE",
        "NULLIF",
        "IFNULL",
        "IIF",
        "NVL",
        # dates / times
        "EXTRACT",
        "DATE_PART",
        "DATE_TRUNC",
        "TIMESTAMP_TRUNC",
        "DATE_DIFF",
        "DATEDIFF",
        "DATE_ADD",
        "DATE_SUB",
        "TIME_TO_STR",
        "STRFTIME",
        "STR_TO_TIME",
        "STRPTIME",
        "YEAR",
        "MONTH",
        "DAY",
        "DAY_OF_WEEK",
        "DAYOFWEEK",
        "DAY_OF_YEAR",
        "DAYOFYEAR",
        "WEEK",
        "QUARTER",
        "TIME_TO_UNIX",
        "EPOCH",
        "CURRENT_DATE",
        "CURRENT_TIMESTAMP",
        "NOW",
        "TODAY",
        "DATE_FROM_PARTS",
        "MAKE_DATE",
        "TIMESTAMP_FROM_PARTS",
        "MAKE_TIMESTAMP",
        "LAST_DAY",
        "AGE",
        "TYPEOF",
    }
)

# Static fallback schema reference used for prompt context when PRAGMA
# introspection is unavailable (kept in sync with the warehouse contract).
FALLBACK_COLUMNS: dict[str, tuple[str, ...]] = {
    "dim_country": (
        "country_key", "iso3_code", "iso2_code", "country_name", "region",
        "income_level", "capital_city", "latitude", "longitude",
    ),
    "dim_indicator": (
        "indicator_key", "indicator_code", "indicator_name", "category",
        "unit", "short_name",
    ),
    "dim_date": ("date_key", "year", "decade", "is_recent"),
    "fact_indicators": (
        "country_key", "indicator_key", "date_key", "value", "yoy_change",
        "is_imputed", "imputation_method", "extracted_at",
    ),
    "projections": (
        "country_key", "indicator_key", "year", "projected_value", "method",
        "confidence", "lower_80", "upper_80", "lower_95", "upper_95", "mase",
        "n_backtest", "is_reliable", "is_plausible", "was_clipped", "base_year",
        "generated_at",
    ),
}

# Public, stable error codes returned to the LLM/client. Detailed reasons stay
# in server logs only.
SQL_REJECTED_MESSAGE = (
    "Requête SQL refusée : seules les requêtes SELECT en lecture seule sur les "
    "tables autorisées sont acceptées."
)
SQL_EXECUTION_MESSAGE = (
    "La requête SQL n'a pas pu être exécutée. Vérifie les colonnes, les tables "
    "et la syntaxe, ou réponds avec les informations déjà obtenues."
)
SQL_TIMEOUT_MESSAGE = (
    "La requête SQL a dépassé le délai d'exécution autorisé. Simplifie la "
    "requête ou réponds avec les informations déjà obtenues."
)
SQL_BUDGET_MESSAGE = (
    "Budget de corrections SQL épuisé pour cette question. Réponds avec les "
    "informations déjà obtenues."
)
SQL_TOO_WIDE_MESSAGE = (
    "La requête SQL renvoie trop de colonnes. Sélectionne uniquement les "
    "colonnes utiles."
)


class SQLGuardError(ValueError):
    """Raised when a query violates the read-only SQL contract."""


class _SQLTimeoutError(Exception):
    """Internal marker for an execution that exceeded the timeout."""


@dataclass
class SQLAttemptBudget:
    """Per-question SQL failure budget: initial attempt + N corrections.

    With the default ``max_corrections=2`` the first three failed calls are
    reported back to the model; any further call in the same question is
    refused without touching DuckDB.
    """

    max_corrections: int = MAX_SQL_CORRECTIONS
    failed_attempts: int = 0

    @property
    def max_attempts(self) -> int:
        return 1 + max(0, int(self.max_corrections))

    @property
    def allowed(self) -> bool:
        return self.failed_attempts < self.max_attempts

    def record_failure(self) -> None:
        self.failed_attempts += 1


def _env_positive_float(name: str, default: float) -> float:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        return default
    return value if value > 0 else default


def _env_positive_int(name: str, default: int) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    return value if value > 0 else default


def _env_memory_limit() -> str:
    raw = os.getenv("SQL_MEMORY_LIMIT", "").strip() or DEFAULT_SQL_MEMORY_LIMIT
    # Keep the SET statement inert: size + unit only (e.g. 256MB, 1GB).
    allowed = set("0123456789.abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ")
    if not raw or any(char not in allowed for char in raw):
        return DEFAULT_SQL_MEMORY_LIMIT
    return raw


def _function_name(node: exp.Func) -> str:
    if isinstance(node, exp.Anonymous):
        return (node.name or "").upper()
    try:
        name = node.sql_name()
    except (AttributeError, NotImplementedError):
        name = ""
    return (name or type(node).__name__).upper()


def validate_sql(sql: str) -> str:
    """Validate *sql* against the AST whitelist and return the cleaned query.

    Raises :class:`SQLGuardError` with a server-side reason; callers must not
    forward that reason to the LLM.
    """
    if not isinstance(sql, str) or not sql.strip():
        raise SQLGuardError("La requête SQL est vide.")
    cleaned = sql.strip()
    if len(cleaned) > MAX_SQL_LENGTH:
        raise SQLGuardError(f"Requête trop longue (maximum {MAX_SQL_LENGTH} caractères).")

    try:
        tokens = sqlglot.tokenize(cleaned, read="duckdb")
    except (ParseError, TokenError) as error:
        raise SQLGuardError(f"Requête SQL non analysable : {error}") from None
    semicolons = [
        index
        for index, token in enumerate(tokens)
        if token.token_type == TokenType.SEMICOLON
    ]
    if len(semicolons) > 1 or (
        semicolons and semicolons[0] != len(tokens) - 1
    ):
        raise SQLGuardError("Une seule instruction SQL est autorisée.")

    try:
        parsed = sqlglot.parse(cleaned, read="duckdb")
    except (ParseError, TokenError) as error:
        raise SQLGuardError(f"Requête SQL non analysable : {error}") from None
    statements = [statement for statement in parsed if statement is not None]
    if len(statements) != 1:
        raise SQLGuardError("Une seule instruction SQL est autorisée.")
    statement = statements[0]
    if not isinstance(statement, ALLOWED_STATEMENT_TYPES):
        raise SQLGuardError(
            "Seules les requêtes SELECT (ou WITH … SELECT) sont autorisées."
        )

    for node in statement.walk():
        if getattr(node, "comments", None):
            raise SQLGuardError("Les commentaires SQL ne sont pas autorisés.")

    cte_names = {
        str(cte.alias_or_name).lower()
        for cte in statement.find_all(exp.CTE)
        if cte.alias_or_name
    }
    allowed_tables = ALLOWED_TABLES | cte_names
    for table in statement.find_all(exp.Table):
        if not isinstance(table.this, exp.Identifier):
            raise SQLGuardError("Les fonctions de table ne sont pas autorisées.")
        if table.catalog:
            raise SQLGuardError("Les catalogues externes ne sont pas autorisés.")
        if table.db and table.db.lower() != "main":
            raise SQLGuardError("Les schémas autres que main ne sont pas autorisés.")
        name = table.name.lower()
        if name not in allowed_tables:
            raise SQLGuardError(f"Table inconnue ou non autorisée : {table.name!r}.")

    for join in statement.find_all(exp.Join):
        if str(join.args.get("kind") or "").upper() == "CROSS":
            raise SQLGuardError("Les jointures CROSS ne sont pas autorisées.")

    for node in statement.walk():
        if isinstance(node, exp.Func):
            name = _function_name(node)
            if name not in ALLOWED_FUNCTIONS:
                raise SQLGuardError(f"Fonction SQL non autorisée : {name or '?'}.")
            continue
        if type(node) not in ALLOWED_NODE_TYPES:
            raise SQLGuardError(
                f"Expression SQL non autorisée : {type(node).__name__}."
            )

    return cleaned


def _harden_connection(conn: duckdb.DuckDBPyConnection) -> None:
    """Apply defense-in-depth DuckDB limits; failures are logged only."""
    memory_limit = _env_memory_limit()
    threads = _env_positive_int("SQL_THREADS", DEFAULT_SQL_THREADS)
    for statement in (
        f"SET memory_limit = '{memory_limit}'",
        f"SET threads = {threads}",
        "SET enable_external_access = false",
    ):
        try:
            conn.execute(statement)
        except Exception as error:  # noqa: BLE001 - best effort, AST guard remains
            logger.debug("SQL guard could not apply %r: %s", statement, error)


def _execute_with_timeout(
    conn: duckdb.DuckDBPyConnection,
    sql: str,
    timeout_seconds: float,
) -> tuple[list[str], list[tuple[Any, ...]]]:
    state: dict[str, Any] = {}
    finished = threading.Event()

    def worker() -> None:
        try:
            cursor = conn.execute(sql)
            state["columns"] = [column[0] for column in cursor.description or []]
            state["rows"] = cursor.fetchall()
        except Exception as error:  # noqa: BLE001 - re-raised in caller thread
            state["error"] = error
        finally:
            finished.set()

    thread = threading.Thread(target=worker, name="sql-guard-query", daemon=True)
    thread.start()
    if not finished.wait(timeout_seconds):
        try:
            conn.interrupt()
        except Exception:  # noqa: BLE001 - still enforce timeout below
            logger.exception("SQL guard failed to interrupt a slow query")
        if not finished.wait(min(5.0, max(1.0, timeout_seconds))):
            raise _SQLTimeoutError("La requête n'a pas répondu à l'interruption.")
        raise _SQLTimeoutError(f"Délai d'exécution dépassé ({timeout_seconds:g} s).")
    if "error" in state:
        raise state["error"]
    return state.get("columns", []), state.get("rows", [])


def _jsonable(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, decimal.Decimal):
        return float(value)
    if isinstance(value, (dt.datetime, dt.date, dt.time)):
        return value.isoformat()
    return str(value)


def _is_truthy(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    return str(value).strip().lower() in {"true", "t", "1"}


_MIXED_UNIT_AGGREGATES = frozenset(
    {
        "Avg",
        "Sum",
        "Median",
        "Stddev",
        "StddevPop",
        "StddevSamp",
        "StddevPopulation",
        "Variance",
        "VariancePop",
        "VarianceSamp",
        "VariancePopulation",
        "Quantile",
        "PercentileCont",
        "PercentileDisc",
        "ApproxQuantile",
    }
)
_INDICATOR_COLUMNS = frozenset(
    {"indicator_key", "indicator_code", "indicator_name"}
)


def _aggregate_warnings(statement: exp.Expression) -> list[str]:
    """Warn when values from different indicators may be aggregated together.

    ``fact_indicators.value`` carries no unit of its own: each row's unit comes
    from its indicator. Summing or averaging ``value`` without constraining or
    grouping on an indicator mixes units (e.g. % and US$). The agent still gets
    the numbers but is told to split them by indicator before concluding.
    """
    mixes = False
    for node in statement.find_all(exp.Func):
        if type(node).__name__ not in _MIXED_UNIT_AGGREGATES:
            continue
        columns = {column.name.lower() for column in node.find_all(exp.Column)}
        if columns & {"value", "projected_value"}:
            mixes = True
            break
    if not mixes:
        return []
    referenced = {
        column.name.lower() for column in statement.find_all(exp.Column)
    }
    if referenced & _INDICATOR_COLUMNS:
        return []
    return [
        "Le résultat agrège des valeurs sans distinguer les indicateurs : "
        "chaque indicateur a son unité, ventile l'agrégat par indicateur "
        "avant de conclure."
    ]


def _result_warnings(columns: list[str], rows: list[list[Any]]) -> list[str]:
    """Flag imputed values / unreliable projections present in the result."""
    lower = [column.lower() for column in columns]
    warnings: list[str] = []
    if "is_imputed" in lower:
        index = lower.index("is_imputed")
        if any(index < len(row) and _is_truthy(row[index]) for row in rows):
            warnings.append(
                "Le résultat contient des valeurs imputées (is_imputed = true) : "
                "elles ne sont pas des observations directes."
            )
    if "is_reliable" in lower:
        index = lower.index("is_reliable")
        if any(index < len(row) and not _is_truthy(row[index]) for row in rows):
            warnings.append(
                "Le résultat contient des projections non fiables "
                "(is_reliable = false) : ne les présente pas comme des certitudes."
            )
    return warnings


def _failure(budget: SQLAttemptBudget | None) -> None:
    if budget is not None:
        budget.record_failure()


def run_readonly_sql(
    conn: duckdb.DuckDBPyConnection,
    sql: str,
    max_rows: int = MAX_ROWS,
    *,
    timeout_seconds: float | None = None,
    budget: SQLAttemptBudget | None = None,
) -> dict:
    started = time.perf_counter()

    def _done(outcome: str, result: dict) -> dict:
        metrics.record_sql(outcome, max(0.0, time.perf_counter() - started))
        return result

    if budget is not None and not budget.allowed:
        return _done("budget_exhausted", {"error": SQL_BUDGET_MESSAGE, "code": "sql_budget_exhausted"})

    try:
        validated = validate_sql(sql)
    except SQLGuardError as error:
        logger.warning("SQL guard rejected a query: %s", error)
        _failure(budget)
        return _done("rejected", {"error": SQL_REJECTED_MESSAGE, "code": "sql_rejected"})

    cap = max(1, min(int(max_rows or MAX_ROWS), MAX_ROWS))
    timeout = (
        float(timeout_seconds)
        if timeout_seconds is not None and float(timeout_seconds) > 0
        else _env_positive_float("SQL_TIMEOUT_SECONDS", DEFAULT_SQL_TIMEOUT_SECONDS)
    )
    # Wrapping caps the result set even when the inner query asks for more.
    guarded = f"SELECT * FROM ({validated}) AS guarded_query LIMIT {cap}"

    _harden_connection(conn)
    try:
        columns, raw_rows = _execute_with_timeout(conn, guarded, timeout)
    except _SQLTimeoutError as error:
        logger.warning("SQL query timed out: %s", error)
        _failure(budget)
        return _done("timeout", {"error": SQL_TIMEOUT_MESSAGE, "code": "sql_timeout"})
    except Exception as error:  # noqa: BLE001 - detail stays in server logs
        logger.warning("SQL query execution failed (%s): %s", type(error).__name__, error)
        _failure(budget)
        return _done("error", {"error": SQL_EXECUTION_MESSAGE, "code": "sql_execution_failed"})

    if len(columns) > MAX_COLUMNS:
        logger.warning("SQL query returned %d columns (cap %d)", len(columns), MAX_COLUMNS)
        _failure(budget)
        return _done("too_wide", {"error": SQL_TOO_WIDE_MESSAGE, "code": "sql_result_too_wide"})

    rows = [[_jsonable(value) for value in row] for row in raw_rows]
    result: dict[str, Any] = {
        "sql": validated,
        "columns": columns,
        "rows": rows,
        "row_count": len(rows),
        "truncated": len(rows) >= cap,
        "note": (
            f"Résultat limité à {cap} lignes. Agrège ou filtre davantage si nécessaire."
            if len(rows) >= cap
            else "Résultat complet."
        ),
    }
    warnings = _result_warnings(columns, rows)
    try:
        warnings += _aggregate_warnings(sqlglot.parse_one(validated, read="duckdb"))
    except (ParseError, TokenError):  # pragma: no cover - already parsed above
        pass
    if warnings:
        result["warnings"] = warnings
    return _done("ok", result)


def sql_schema_context(
    conn: duckdb.DuckDBPyConnection,
    question: str | None = None,
) -> str:
    """Build a compact SQL schema hint for the prompt.

    Columns come from the live connection when available (static contract as
    fallback). Relevant indicator/country codes are selected through the Phase
    1 semantic layer from the user's question.
    """
    parts: list[str] = []
    table_parts: list[str] = []
    for table in ("dim_country", "dim_indicator", "dim_date", "fact_indicators", "projections"):
        columns: list[str] = []
        try:
            rows = conn.execute(f"PRAGMA table_info('{table}')").fetchall()
            columns = [str(row[1]) for row in rows if len(row) > 1]
        except Exception:  # noqa: BLE001 - incomplete fixture / introspection unavailable
            columns = []
        if not columns:
            columns = list(FALLBACK_COLUMNS.get(table, ()))
        if columns:
            table_parts.append(f"{table}({', '.join(columns)})")
    if table_parts:
        parts.append(
            "Schéma DuckDB utile pour run_sql — tables autorisées : "
            + " ; ".join(table_parts)
            + "."
        )

    if question:
        try:
            from semantic import find_countries, find_indicators

            indicators = find_indicators(conn, question)[:5]
            countries = find_countries(conn, question)[:5]
        except Exception:  # noqa: BLE001 - semantic hints are best effort
            indicators, countries = [], []
        if indicators:
            hints = " ; ".join(
                f"{item.code} = {item.name or item.short_name}"
                f" (unité : {item.unit or 'non précisée'})"
                for item in indicators
            )
            parts.append(f"Indicateurs probables pour la question : {hints}.")
        if countries:
            hints = " ; ".join(
                f"{item.iso3} = {item.name}" for item in countries
            )
            parts.append(f"Pays probables pour la question : {hints}.")
    return " ".join(parts)
