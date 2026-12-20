import csv
import io
import tempfile
from pathlib import Path

import duckdb
import pandas as pd
from fastapi import APIRouter, Depends, HTTPException, Path as ApiPath, Query, Request, Response
from fastapi.responses import StreamingResponse

from ..db import get_connection
from ..limiter import limiter
from ..security import require_scope
from ..utils import resolve_indicator_code

router = APIRouter(tags=["export"])

_COLUMNS = ["iso3", "country", "year", "value", "is_imputed", "imputation_method"]
_MEDIA_TYPES = {
    "csv": "text/csv",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "dta": "application/octet-stream",
    "sav": "application/octet-stream",
    "parquet": "application/octet-stream",
}

# Spreadsheet applications execute cells that start with these characters.
# Country names and imputation labels come from the warehouse (not request
# input), but a compromised upstream source should not be able to turn an
# export into a formula payload. Prefixing with an apostrophe neutralises it.
_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _csv_safe(value: object) -> object:
    if isinstance(value, str) and value.startswith(_FORMULA_PREFIXES):
        return "'" + value
    return value


def _sanitize_rows(rows: list[tuple], columns: list[str]) -> list[tuple]:
    return [tuple(_csv_safe(value) for value in row) for row in rows]



@router.get("/export/bundle", dependencies=[Depends(require_scope("export"))])
@limiter.limit("6/minute;40/hour")
def export_bundle(
    request: Request,
    response: Response,
    indicators: str = Query(..., description="Comma-separated indicator codes"),
    format: str = Query("csv", pattern="^(csv|xlsx|parquet)$"),
    scope: str = Query("all", pattern="^(all|observed)$"),
    conn: duckdb.DuckDBPyConnection = Depends(get_connection),
):
    """Download several indicators in one long-format file."""
    requested = [part.strip() for part in indicators.split(",") if part.strip()]
    if not requested:
        raise HTTPException(status_code=400, detail="At least one indicator is required")
    if len(requested) > 96:
        raise HTTPException(status_code=400, detail="At most 96 indicators per export")

    codes: list[str] = []
    for requested_code in requested:
        code = resolve_indicator_code(conn, requested_code)
        if code not in codes:
            codes.append(code)

    placeholders = ", ".join("?" for _ in codes)
    query = f"""
        SELECT dc.iso3_code, dc.country_name, dd.year, di.indicator_code,
               di.indicator_name, f.value, f.is_imputed, f.imputation_method
        FROM fact_indicators f
        JOIN dim_country dc ON f.country_key = dc.country_key
        JOIN dim_indicator di ON f.indicator_key = di.indicator_key
        JOIN dim_date dd ON f.date_key = dd.date_key
        WHERE di.indicator_code IN ({placeholders})
    """
    params: list[object] = list(codes)
    if scope == "observed":
        query += " AND NOT f.is_imputed"
    query += " ORDER BY di.indicator_code, dc.country_name, dd.year"

    rows = conn.execute(query, params).fetchall()
    if not rows:
        raise HTTPException(status_code=404, detail="No data for the requested indicators")

    columns = [
        "iso3",
        "country",
        "year",
        "indicator_code",
        "indicator_name",
        "value",
        "is_imputed",
        "imputation_method",
    ]
    media_type = _MEDIA_TYPES[format]
    filename = f"opendataviz_bundle_{len(codes)}_indicators_{scope}.{format}"
    headers = {"Content-Disposition": f'attachment; filename="{filename}"'}

    if format == "csv":
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(columns)
        writer.writerows(_sanitize_rows(rows, columns))
        return StreamingResponse(iter([buf.getvalue()]), media_type=media_type, headers=headers)

    safe_rows = _sanitize_rows(rows, columns)
    df = pd.DataFrame(safe_rows, columns=columns)
    buf = io.BytesIO()
    if format == "xlsx":
        df.to_excel(buf, index=False, sheet_name="bundle")
    else:
        df.to_parquet(buf, index=False)
    buf.seek(0)
    return StreamingResponse(iter([buf.getvalue()]), media_type=media_type, headers=headers)


@router.get("/export/{indicator_code}", dependencies=[Depends(require_scope("export"))])
@limiter.limit("20/minute")
def export_indicator(
    request: Request,
    response: Response,
    indicator_code: str = ApiPath(min_length=1, max_length=64),
    format: str = Query("csv", pattern="^(csv|xlsx|dta|sav|parquet)$"),
    scope: str = Query("all", pattern="^(all|observed)$", description="'observed' = published observations only, 'all' = includes imputed values"),
    conn: duckdb.DuckDBPyConnection = Depends(get_connection),
):
    """Download full history for one indicator as CSV, Excel, Stata, SPSS or Parquet.

    `scope=observed` gives the provider's observed series (what the source actually
    published — gaps included); `scope=all` (default) fills those gaps with
    the ML-imputed values, still flagged via `is_imputed`."""
    code = resolve_indicator_code(conn, indicator_code)

    query = """
        SELECT dc.iso3_code, dc.country_name, dd.year, f.value, f.is_imputed, f.imputation_method
        FROM fact_indicators f
        JOIN dim_country dc ON f.country_key = dc.country_key
        JOIN dim_indicator di ON f.indicator_key = di.indicator_key
        JOIN dim_date dd ON f.date_key = dd.date_key
        WHERE di.indicator_code = ?
    """
    params = [code]
    if scope == "observed":
        query += " AND NOT f.is_imputed"
    query += " ORDER BY dc.country_name, dd.year"

    rows = conn.execute(query, params).fetchall()
    filename_base = f"{indicator_code.lower().replace('.', '_')}_{scope}"
    media_type = _MEDIA_TYPES[format]
    headers = {"Content-Disposition": f'attachment; filename="{filename_base}.{format}"'}

    if format == "csv":
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(_COLUMNS)
        writer.writerows(_sanitize_rows(rows, _COLUMNS))
        return StreamingResponse(iter([buf.getvalue()]), media_type=media_type, headers=headers)

    df = pd.DataFrame(_sanitize_rows(rows, _COLUMNS), columns=_COLUMNS)

    if format == "parquet":
        buf = io.BytesIO()
        df.to_parquet(buf, index=False)
        buf.seek(0)
        return StreamingResponse(iter([buf.getvalue()]), media_type=media_type, headers=headers)

    # Excel/Stata/SPSS writers need a real file path (no in-memory buffer
    # support), so round-trip through a temp file rather than StreamingResponse.
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / f"export.{format}"
        if format == "xlsx":
            df.to_excel(path, index=False, sheet_name=indicator_code[:31])
        elif format == "dta":
            # Stata has no native bool/NULL-string type: normalize before writing.
            stata_df = df.copy()
            stata_df["imputation_method"] = stata_df["imputation_method"].fillna("")
            stata_df.to_stata(path, write_index=False, version=118)
        elif format == "sav":
            import pyreadstat

            sav_df = df.copy()
            sav_df["is_imputed"] = sav_df["is_imputed"].astype(int)
            sav_df["imputation_method"] = sav_df["imputation_method"].fillna("")
            pyreadstat.write_sav(sav_df, str(path))
        else:
            raise HTTPException(status_code=400, detail="Unsupported format")

        data = path.read_bytes()

    return StreamingResponse(iter([data]), media_type=media_type, headers=headers)
