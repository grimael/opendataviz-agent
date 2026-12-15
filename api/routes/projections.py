from fastapi import APIRouter, Depends, HTTPException, Path, Query
import duckdb

from ..db import get_connection
from ..models import ProjectionPoint
from ..utils import resolve_indicator_code

router = APIRouter(tags=["projections"])

MAX_COUNTRY_FILTERS = 54


@router.get(
    "/projections/{indicator_code}",
    response_model=list[ProjectionPoint],
)
def get_indicator_projections(
    indicator_code: str = Path(min_length=1, max_length=64),
    country: list[str] | None = Query(
        None,
        description=(
            "ISO3 codes to filter, repeatable: "
            "?country=KEN&country=NGA"
        ),
    ),
    reliable_only: bool = Query(
        False,
        description="Return only projections marked reliable.",
    ),
    conn: duckdb.DuckDBPyConnection = Depends(get_connection),
):
    """Return available five-year forecasts for one indicator."""
    if country and len(country) > MAX_COUNTRY_FILTERS:
        raise HTTPException(
            status_code=400,
            detail=f"At most {MAX_COUNTRY_FILTERS} country filters per request.",
        )
    code = resolve_indicator_code(conn, indicator_code)

    query = """
        SELECT
            dc.iso3_code,
            dc.country_name,
            p.year,
            p.projected_value,
            p.method,
            p.confidence,
            p.lower_80,
            p.upper_80,
            p.lower_95,
            p.upper_95,
            p.mase,
            p.n_backtest,
            p.is_reliable,
            p.was_clipped,
            p.base_year,
            p.is_plausible
        FROM projections p
        JOIN dim_country dc
            ON p.country_key = dc.country_key
        JOIN dim_indicator di
            ON p.indicator_key = di.indicator_key
        WHERE di.indicator_code = ?
    """
    params: list = [code]

    if country:
        placeholders = ",".join("?" for _ in country)
        query += (
            f" AND dc.iso3_code IN ({placeholders})"
        )
        params.extend(code.upper() for code in country)

    if reliable_only:
        query += " AND p.is_reliable = TRUE"

    query += " ORDER BY dc.country_name, p.year"
    rows = conn.execute(query, params).fetchall()

    return [
        ProjectionPoint(
            country_iso3=row[0],
            country_name=row[1],
            year=row[2],
            projected_value=row[3],
            method=row[4],
            confidence=row[5],
            lower_80=row[6],
            upper_80=row[7],
            lower_95=row[8],
            upper_95=row[9],
            mase=row[10],
            n_backtest=row[11],
            is_reliable=row[12],
            was_clipped=row[13],
            base_year=row[14],
            is_plausible=row[15],
        )
        for row in rows
    ]
