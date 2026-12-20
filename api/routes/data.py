from fastapi import APIRouter, Depends, HTTPException, Path, Query
import duckdb

from ..cache import cached, get_cache_version
from ..db import get_connection
from ..models import DataPoint
from ..security import require_scope
from ..utils import resolve_indicator_code

router = APIRouter(tags=["data"])

MAX_COUNTRY_FILTERS = 54
MAX_PAGE_SIZE = 10000


@router.get(
    "/data/{indicator_code}",
    response_model=list[DataPoint],
    dependencies=[Depends(require_scope("read"))],
)
def get_indicator_data(
    indicator_code: str = Path(min_length=1, max_length=64),
    country: list[str] | None = Query(None, description="ISO3 codes to filter, repeatable: ?country=KEN&country=NGA"),
    year_from: int | None = Query(None, ge=1900),
    year_to: int | None = Query(None, le=2100),
    include_imputed: bool = Query(True, description="Set false to return only genuinely-observed values"),
    limit: int | None = Query(None, ge=1, le=MAX_PAGE_SIZE, description="Optional page size (newest rows in name/year order)"),
    offset: int = Query(0, ge=0, description="Optional page offset; only applied together with limit"),
    conn: duckdb.DuckDBPyConnection = Depends(get_connection),
    cache_version: str = Depends(get_cache_version),
):
    """Historical data for one published indicator, by catalogue code or short name."""
    if country and len(country) > MAX_COUNTRY_FILTERS:
        raise HTTPException(
            status_code=400,
            detail=f"At most {MAX_COUNTRY_FILTERS} country filters per request.",
        )
    if year_from is not None and year_to is not None and year_from > year_to:
        raise HTTPException(status_code=400, detail="year_from must be <= year_to.")

    countries = tuple(c.upper() for c in (country or ()))
    key = (indicator_code, countries, year_from, year_to, include_imputed, limit, offset)

    def load() -> list[DataPoint]:
        code = resolve_indicator_code(conn, indicator_code)
        query = """
            SELECT dc.iso3_code, dc.country_name, dd.year, f.value, f.is_imputed, f.imputation_method
            FROM fact_indicators f
            JOIN dim_country dc ON f.country_key = dc.country_key
            JOIN dim_indicator di ON f.indicator_key = di.indicator_key
            JOIN dim_date dd ON f.date_key = dd.date_key
            WHERE di.indicator_code = ?
        """
        params: list = [code]

        if countries:
            placeholders = ",".join("?" for _ in countries)
            query += f" AND dc.iso3_code IN ({placeholders})"
            params += list(countries)
        if year_from is not None:
            query += " AND dd.year >= ?"
            params.append(year_from)
        if year_to is not None:
            query += " AND dd.year <= ?"
            params.append(year_to)
        if not include_imputed:
            query += " AND NOT f.is_imputed"

        query += " ORDER BY dc.country_name, dd.year"
        if limit is not None:
            query += " LIMIT ? OFFSET ?"
            params.extend([limit, offset])
        rows = conn.execute(query, params).fetchall()

        return [
            DataPoint(country_iso3=r[0], country_name=r[1], year=r[2], value=r[3], is_imputed=bool(r[4]), imputation_method=r[5])
            for r in rows
        ]

    return cached(cache_version, "data", key, load)
