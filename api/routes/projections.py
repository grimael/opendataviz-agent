from fastapi import APIRouter, Depends, HTTPException, Path, Query
import duckdb

from ..cache import cached, get_cache_version
from ..db import get_connection
from ..models import ProjectionPoint
from ..security import require_scope
from ..utils import resolve_indicator_code

router = APIRouter(tags=["projections"])

MAX_COUNTRY_FILTERS = 54
MAX_PAGE_SIZE = 10000


@router.get(
    "/projections/{indicator_code}",
    response_model=list[ProjectionPoint],
    dependencies=[Depends(require_scope("read"))],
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
    limit: int | None = Query(None, ge=1, le=MAX_PAGE_SIZE, description="Optional page size"),
    offset: int = Query(0, ge=0, description="Optional page offset; only applied together with limit"),
    conn: duckdb.DuckDBPyConnection = Depends(get_connection),
    cache_version: str = Depends(get_cache_version),
):
    """Return available five-year forecasts for one indicator."""
    if country and len(country) > MAX_COUNTRY_FILTERS:
        raise HTTPException(
            status_code=400,
            detail=f"At most {MAX_COUNTRY_FILTERS} country filters per request.",
        )
    countries = tuple(c.upper() for c in (country or ()))
    key = (indicator_code, countries, reliable_only, limit, offset)

    def load() -> list[ProjectionPoint]:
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

        if countries:
            placeholders = ",".join("?" for _ in countries)
            query += (
                f" AND dc.iso3_code IN ({placeholders})"
            )
            params.extend(countries)

        if reliable_only:
            query += " AND p.is_reliable = TRUE"

        query += " ORDER BY dc.country_name, p.year"
        if limit is not None:
            query += " LIMIT ? OFFSET ?"
            params.extend([limit, offset])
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

    return cached(cache_version, "projections", key, load)
