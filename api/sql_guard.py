"""Guard rails for agent-generated SQL.

The conversational agent can answer arbitrary data questions through a single
read-only SQL tool. Letting an LLM emit SQL is powerful, so every query crosses
this module first: one statement, SELECT/WITH only, known warehouse tables, no
filesystem or extension functions and a hard row cap. The connection itself is
also opened read-only (see ``api/db.py``), so even a guard bypass could not
mutate the warehouse.
"""

from __future__ import annotations

import datetime as dt
import decimal
import re
from typing import Any

import duckdb

MAX_SQL_LENGTH = 4000
MAX_ROWS = 200

ALLOWED_TABLES = {
    "dim_country",
    "dim_indicator",
    "dim_date",
    "fact_indicators",
    "projections",
}

# Keywords that can mutate state, read files, load extensions or inspect the
# host. Checked as whole tokens so a column named ``created_at`` stays legal.
FORBIDDEN_TOKENS = {
    "attach", "begin", "call", "checkpoint", "commit", "copy", "create",
    "delete", "describe", "detach", "drop", "explain", "export", "force",
    "glob", "grant", "import", "insert", "install", "load", "merge",
    "pragma", "replace", "revoke", "rollback", "set", "summarize", "truncate",
    "update", "use", "vacuum",
    # table/file functions and external scanners
    "read_csv", "read_csv_auto", "read_json", "read_json_auto", "read_parquet",
    "read_blob", "read_text", "parquet_scan", "csv_scan", "json_scan",
    "sqlite_scan", "postgres_scan", "mysql_scan", "iceberg_scan", "delta_scan",
    "httpfs", "information_schema", "pg_catalog",
}

_TABLE_REF = re.compile(r"\b(?:from|join)\s+([a-z_][a-z0-9_.]*)")
_TOKEN = re.compile(r"[a-z_][a-z0-9_]*")


class SQLGuardError(ValueError):
    """Raised when a query violates the read-only contract."""


def validate_sql(sql: str) -> str:
    if not isinstance(sql, str) or not sql.strip():
        raise SQLGuardError("La requête SQL est vide.")
    cleaned = sql.strip()
    if len(cleaned) > MAX_SQL_LENGTH:
        raise SQLGuardError(f"Requête trop longue (maximum {MAX_SQL_LENGTH} caractères).")

    if cleaned.endswith(";"):
        cleaned = cleaned[:-1].rstrip()
    if ";" in cleaned:
        raise SQLGuardError("Une seule instruction SQL est autorisée.")
    if "--" in cleaned or "/*" in cleaned:
        raise SQLGuardError("Les commentaires SQL ne sont pas autorisés.")

    lowered = cleaned.lower()
    if not (lowered.startswith("select") or lowered.startswith("with")):
        raise SQLGuardError("Seules les requêtes SELECT (ou WITH … SELECT) sont autorisées.")

    tokens = set(_TOKEN.findall(lowered))
    forbidden = sorted(tokens & FORBIDDEN_TOKENS)
    if forbidden:
        raise SQLGuardError(f"Mot-clé interdit : {', '.join(forbidden)}.")
    if "cross" in tokens:
        raise SQLGuardError("Les jointures CROSS ne sont pas autorisées.")

    # CTE names are locally defined, so they are legal table references too.
    cte_names = set(re.findall(r"(?:with|,)\s+([a-z_][a-z0-9_]*)\s+as\s*\(", lowered))
    allowed = ALLOWED_TABLES | cte_names

    for reference in _TABLE_REF.findall(lowered):
        table = reference.split(".")[-1]
        if table not in allowed:
            raise SQLGuardError(
                f"Table inconnue : {table!r}. Tables autorisées : {', '.join(sorted(ALLOWED_TABLES))}."
            )

    return cleaned


def _jsonable(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, decimal.Decimal):
        return float(value)
    if isinstance(value, (dt.datetime, dt.date, dt.time)):
        return value.isoformat()
    return str(value)


def _short_error(error: Exception) -> str:
    message = str(error).replace("\n", " ").strip()
    return message[:300] + ("…" if len(message) > 300 else "")


def run_readonly_sql(
    conn: duckdb.DuckDBPyConnection,
    sql: str,
    max_rows: int = MAX_ROWS,
) -> dict:
    try:
        validated = validate_sql(sql)
    except SQLGuardError as error:
        return {"error": str(error)}

    cap = max(1, min(int(max_rows or MAX_ROWS), MAX_ROWS))
    # Wrapping caps the result set even when the inner query asks for more.
    guarded = f"SELECT * FROM ({validated}) AS guarded_query LIMIT {cap}"

    try:
        cursor = conn.execute(guarded)
        columns = [column[0] for column in cursor.description or []]
        raw_rows = cursor.fetchall()
    except Exception as error:  # noqa: BLE001 - surfaced to the LLM, not the user
        return {"error": f"La requête a échoué : {_short_error(error)}"}

    rows = [[_jsonable(value) for value in row] for row in raw_rows]
    return {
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
