import json

import duckdb
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse

from pipeline.config import DASHBOARD_DATA_DIR
from pipeline.snapshots import SnapshotRef, public_snapshot_info

from ..db import get_connection, get_served_snapshot
from ..llm import get_llm_config
from ..models import HealthStatus
from ..security import extract_api_key, is_valid_api_key, require_scope

router = APIRouter(tags=["health"])
# Probes stay reachable without an API key (platform liveness/readiness checks).
public_router = APIRouter(tags=["health"])


@router.get(
    "/health",
    response_model=HealthStatus,
    dependencies=[Depends(require_scope("read"))],
)
def health(
    request: Request,
    conn: duckdb.DuckDBPyConnection = Depends(get_connection),
    snapshot: SnapshotRef | None = Depends(get_served_snapshot),
):
    """System status: DB connectivity, record counts, latest quality score.

    Provider/model names are only disclosed to callers presenting a valid API
    key: anonymous callers get enough to know whether the assistant is
    configured, without a free fingerprint of the LLM stack.
    """
    total_facts, total_imputed = conn.execute(
        "SELECT COUNT(*), COUNT(CASE WHEN is_imputed THEN 1 END) FROM fact_indicators"
    ).fetchone()
    total_projections, total_reliable_projections = conn.execute(
        """
        SELECT
            COUNT(*),
            COUNT(*) FILTER (
                WHERE is_reliable = TRUE
            )
        FROM projections
        """
    ).fetchone()
    llm_provider, llm_model, llm_configured = get_llm_config()
    disclose_llm = is_valid_api_key(extract_api_key(request))

    last_score, last_run = None, None
    if snapshot is not None:
        quality = snapshot.manifest.get("quality") or {}
        last_score = quality.get("score")
        last_run = quality.get("last_run")
    else:
        quality_path = DASHBOARD_DATA_DIR / "quality_report.json"
        if quality_path.exists():
            report = json.loads(quality_path.read_text(encoding="utf-8"))
            last_score = report.get("overall_score")
            last_run = report.get("last_run")

    return HealthStatus(
        status="ok",
        database="connected",
        total_facts=total_facts,
        total_imputed=total_imputed,
        total_projections=total_projections,
        total_reliable_projections=total_reliable_projections,
        llm_provider=llm_provider if disclose_llm else None,
        llm_configured=llm_configured,
        llm_model=llm_model if disclose_llm else None,
        last_quality_score=last_score,
        last_quality_run=last_run,
        snapshot=public_snapshot_info(snapshot),
    )


@public_router.get("/health/live", include_in_schema=False)
def health_live():
    """Liveness probe: the process is up and serving requests."""
    return {"status": "ok"}


@public_router.get("/health/ready", include_in_schema=False)
def health_ready(
    conn: duckdb.DuckDBPyConnection = Depends(get_connection),
    snapshot: SnapshotRef | None = Depends(get_served_snapshot),
):
    """Readiness probe: the served snapshot resolves and DuckDB answers."""
    try:
        conn.execute("SELECT 1").fetchone()
    except HTTPException:
        raise
    except Exception:  # noqa: BLE001 - readiness must answer 503, never crash
        return JSONResponse(
            status_code=503,
            content={"status": "not_ready", "database": "unavailable"},
        )
    return JSONResponse(
        status_code=200,
        content={
            "status": "ready",
            "database": "connected",
            "snapshot": public_snapshot_info(snapshot),
        },
    )
