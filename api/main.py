"""OpenDataViz API — FastAPI entry point.

Run locally with:
    uvicorn api.main:app --reload

Swagger UI is auto-generated at /docs, ReDoc at /redoc.

Security posture (see SECURITY.md for the full audit):
- explicit CORS allow-list, ``*`` refused unless explicitly opted in;
- global rate limiting (slowapi) with proxy-aware client identity;
- optional ``API_KEYS`` / ``REQUIRE_API_KEY`` authentication;
- request body size cap, baseline security headers, request IDs.
"""

from __future__ import annotations

import logging
import os
import uuid

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from slowapi.errors import RateLimitExceeded
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .limiter import GlobalRateLimitMiddleware, limiter
from .security import allowed_origins, require_api_key
from .routes import agent, countries, data, export, health, indicators, projections, v1

logger = logging.getLogger(__name__)

MAX_BODY_BYTES = int(os.getenv("MAX_REQUEST_BODY_BYTES", "65536") or "65536")

app = FastAPI(
    title="OpenDataViz API",
    description=(
        "REST API for published economic, health, education and infrastructure "
        "indicators across African countries, with source metadata, historical data "
        "and projections where available.\n\n"
        "Anonymous access is rate-limited. Send an ``X-API-Key`` (or "
        "``Authorization: Bearer``) header to identify your client and obtain "
        "dedicated quotas; set ``REQUIRE_API_KEY=1`` on a private deployment to "
        "require one on every request."
    ),
    version="1.0.0",
)

app.state.limiter = limiter

# Global default quota (RATE_LIMIT_DEFAULT, 120/minute by default). Expensive
# endpoints add stricter per-route limits on top of this.
app.add_middleware(GlobalRateLimitMiddleware)


@app.exception_handler(RateLimitExceeded)
def _rate_limit_handler(request: Request, exc: RateLimitExceeded):
    return JSONResponse(
        status_code=429,
        content={"detail": "Trop de requêtes — réessaie dans un instant."},
        headers={"Retry-After": "60", "Cache-Control": "no-store"},
    )


# The dashboard is a separate static deployment on a different origin.
# Restrict to known origins rather than "*": /agent/chat proxies paid LLM calls
# and /export/* does non-trivial work per request, so any site should not be
# able to drive them from a visitor's browser. Override via ALLOWED_ORIGINS
# (comma-separated) for a real deployment; defaults cover the deployed
# dashboard and local dev.
#
# allow_credentials stays False: the API authenticates with an explicit
# X-API-Key header, not cookies, so credentialed cross-origin requests are
# neither needed nor accepted.
app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins(),
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=[
        "Accept",
        "Authorization",
        "Content-Type",
        "X-API-Key",
        "X-Request-ID",
    ],
    expose_headers=[
        "Retry-After",
        "X-RateLimit-Limit",
        "X-RateLimit-Remaining",
        "X-RateLimit-Reset",
        "X-Request-ID",
    ],
    max_age=600,
)

# Optional host allow-list. Empty by default so local dev and the Render
# hostname both work; set it (e.g. "opendataviz-api.onrender.com") to reject
# Host-header attacks on a dedicated domain.
_allowed_hosts = [h.strip() for h in os.getenv("ALLOWED_HOSTS", "").split(",") if h.strip()]
if _allowed_hosts:
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=_allowed_hosts)


_API_CSP = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
_DOCS_CSP = (
    "default-src 'self'; "
    "base-uri 'self'; object-src 'none'; frame-ancestors 'none'; form-action 'self'; "
    "script-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net; "
    "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net https://fonts.googleapis.com; "
    "font-src 'self' https://fonts.gstatic.com data:; "
    "img-src 'self' data: https://fastapi.tiangolo.com; "
    "connect-src 'self'"
)


@app.middleware("http")
async def _request_guard(request: Request, call_next):
    """Request ID + body-size cap. Runs before routing and rate limiting."""
    request_id = request.headers.get("x-request-id") or uuid.uuid4().hex
    request.state.request_id = request_id

    content_length = request.headers.get("content-length")
    if content_length is not None:
        try:
            size = int(content_length)
        except ValueError:
            return JSONResponse(
                status_code=400,
                content={"detail": "En-tête Content-Length invalide."},
                headers={"X-Request-ID": request_id},
            )
        if size > MAX_BODY_BYTES:
            return JSONResponse(
                status_code=413,
                content={
                    "detail": f"Corps de requête trop volumineux (max {MAX_BODY_BYTES} octets)."
                },
                headers={"X-Request-ID": request_id},
            )

    response = await call_next(request)
    response.headers["X-Request-ID"] = request_id

    # Agent answers and rate-limit identities must never be cached by shared
    # proxies.
    if request.url.path.startswith(("/agent/", "/v1/copilot/")):
        response.headers["Cache-Control"] = "no-store"
    return response


@app.middleware("http")
async def _security_headers(request: Request, call_next):
    """Baseline headers for every response, including errors and preflight."""
    response = await call_next(request)

    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault(
        "Permissions-Policy", "geolocation=(), microphone=(), camera=()"
    )
    response.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
    response.headers.setdefault("Cross-Origin-Resource-Policy", "same-origin")
    response.headers.setdefault(
        "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
    )

    if request.url.path in ("/docs", "/redoc"):
        response.headers.setdefault("Content-Security-Policy", _DOCS_CSP)
    else:
        response.headers.setdefault("Content-Security-Policy", _API_CSP)

    return response


# ``require_api_key`` is a no-op unless REQUIRE_API_KEY=1 and API_KEYS is set;
# when enabled it applies to every API route (docs/root stay public).
_api_guard = [Depends(require_api_key)]
app.include_router(indicators.router, dependencies=_api_guard)
app.include_router(countries.router, dependencies=_api_guard)
app.include_router(data.router, dependencies=_api_guard)
app.include_router(projections.router, dependencies=_api_guard)
app.include_router(export.router, dependencies=_api_guard)
app.include_router(health.router, dependencies=_api_guard)
app.include_router(agent.router, dependencies=_api_guard)
app.include_router(v1.router, dependencies=_api_guard)


@app.get("/", tags=["health"])
def root():
    return {"name": "OpenDataViz API", "docs": "/docs", "health": "/health"}
