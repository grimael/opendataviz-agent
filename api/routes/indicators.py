from fastapi import APIRouter, Depends, HTTPException, Query
import duckdb

from ..cache import cached, get_cache_version
from ..db import get_connection
from ..models import IndicatorOut
from ..security import require_scope
from pipeline.config import POLES
from pipeline.export import indicator_source

router = APIRouter(tags=["indicators"])


@router.get(
    "/indicators",
    response_model=dict[str, list[IndicatorOut]],
    dependencies=[Depends(require_scope("read"))],
)
def list_indicators(
    pole: str | None = Query(None, max_length=32, description=f"Filter to one pole: {', '.join(POLES)}"),
    conn: duckdb.DuckDBPyConnection = Depends(get_connection),
    cache_version: str = Depends(get_cache_version),
):
    """List indicators grouped by pole (all configured poles)."""
    if pole and pole not in POLES:
        raise HTTPException(status_code=400, detail=f"Unknown pole {pole!r}. Expected one of {POLES}")

    def load() -> dict[str, list[IndicatorOut]]:
        query = """
            SELECT indicator_code, indicator_name, category, unit, short_name
            FROM dim_indicator di
            WHERE EXISTS (
                SELECT 1 FROM fact_indicators f
                WHERE f.indicator_key = di.indicator_key AND f.value IS NOT NULL
            )
        """
        params: list[str] = []
        if pole:
            query += " AND category = ?"
            params.append(pole)
        query += " ORDER BY category, indicator_name"

        rows = conn.execute(query, params).fetchall()
        grouped: dict[str, list[IndicatorOut]] = {p: [] for p in ([pole] if pole else POLES)}
        for code, name, category, unit, short in rows:
            grouped.setdefault(category, []).append(
                IndicatorOut(code=code, name=name, category=category, unit=unit, short_name=short,
                             source=indicator_source(code))
            )
        return grouped

    return cached(cache_version, "indicators", (pole or "",), load)
