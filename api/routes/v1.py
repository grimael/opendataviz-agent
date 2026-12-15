"""Versioned /v1 API routes for the MVP."""

import duckdb
from fastapi import APIRouter, Depends, HTTPException, Path, Request, Response
from pipeline.export import indicator_source

from ..copilot import run_copilot
from ..db import get_connection
from ..intelligence import compute_country_intelligence
from ..limiter import limiter
from ..models import (
    CopilotRequest,
    CopilotResponse,
    CountryIntelligenceOut,
)

router = APIRouter(prefix="/v1", tags=["v1"])


@router.get("/meta")
def api_meta(conn: duckdb.DuckDBPyConnection = Depends(get_connection)):
    """Public metadata for the API marketplace page."""
    countries = conn.execute("SELECT COUNT(*) FROM dim_country").fetchone()[0]
    codes = conn.execute("""
        SELECT DISTINCT di.indicator_code FROM dim_indicator di
        JOIN fact_indicators f USING (indicator_key)
        WHERE f.value IS NOT NULL
    """).fetchall()
    facts = conn.execute("SELECT COUNT(*) FROM fact_indicators").fetchone()[0]
    return {
        "name": "OpenDataViz API",
        "version": "1.0.0",
        "status": "beta",
        "coverage": {
            "countries": countries,
            "indicators": len(codes),
            "sources": len({indicator_source(code) for (code,) in codes}),
            "observations": facts,
        },
        "endpoints": [
            {
                "method": "GET",
                "path": "/v1/countries/{iso3}/intelligence",
                "description": "Digital twin pays : scores, couverture, rangs, projections fiables.",
                "tier": "free",
            },
            {
                "method": "POST",
                "path": "/v1/copilot/ask",
                "description": "Copilote ancré sur les données, avec citations et outils.",
                "tier": "free",
            },
            {
                "method": "GET",
                "path": "/indicators",
                "description": "Catalogue des indicateurs publiés, par pôle et par source.",
                "tier": "free",
            },
            {
                "method": "GET",
                "path": "/countries",
                "description": "Les 54 pays avec métadonnées région/revenu.",
                "tier": "free",
            },
            {
                "method": "GET",
                "path": "/projections/{indicator}",
                "description": "Projections backtestées, filtrables sur la fiabilité.",
                "tier": "free",
            },
        ],
    }


@router.get(
    "/countries/{iso3}/intelligence",
    response_model=CountryIntelligenceOut,
)
def country_intelligence(
    iso3: str = Path(pattern=r"^[A-Za-z]{3}$", description="ISO3 country code"),
    conn: duckdb.DuckDBPyConnection = Depends(get_connection),
):
    """Country digital twin: scores, coverage, headline values and forecasts."""
    payload = compute_country_intelligence(conn, iso3)
    if payload is None:
        raise HTTPException(status_code=404, detail=f"Unknown country: {iso3!r}")
    return payload


@router.post("/copilot/ask", response_model=CopilotResponse)
@limiter.limit("20/minute")
def copilot_ask(
    request: Request,
    response: Response,
    payload: CopilotRequest,
    conn: duckdb.DuckDBPyConnection = Depends(get_connection),
):
    """Grounded copilot answer with citations and tool trace."""
    return run_copilot(conn, payload.question, payload.country_iso3)
