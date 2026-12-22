"""OpenDataViz API — FastAPI entry point.

Run locally with:
    uvicorn api.main:app --reload

Swagger UI is auto-generated at /docs, ReDoc at /redoc.

Security posture (see SECURITY.md for the full audit):
- explicit CORS allow-list, ``*`` refused unless explicitly opted in;
- global rate limiting (slowapi) with proxy-aware client identity;
- optional ``API_KEYS`` / ``REQUIRE_API_KEY`` authentication, with per-key
  scopes (``read``, ``export``, ``agent``);
- request body size cap, baseline security headers, request IDs;
- selective gzip compression (SSE excluded) and an opt-in ``/metrics`` route.

Observability (Phase 9): structured JSON logs (``LOG_FORMAT=json``), one access
log line per request correlated by ``X-Request-ID``, audit records for sensitive
endpoints/refusals (``api.audit``) and Prometheus-text metrics at ``/metrics``.
"""

from __future__ import annotations

import asyncio
import hmac
import inspect
import logging
import os
import re
import time
import uuid
from contextlib import asynccontextmanager, suppress

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from slowapi.errors import RateLimitExceeded
from starlette.middleware.gzip import GZipMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware

from . import budget
from .audit import audit_request
from .keepalive import resolve_self_ping, self_ping_loop
from .limiter import GlobalRateLimitMiddleware, limiter
from .observability import (
    RequestIdFilter,  # noqa: F401 - re-exported for convenience
    configure_logging,
    elapsed_seconds,
    log_event,
    metrics,
    reset_request_id,
    set_request_id,
)
from .security import (
    TRUE_VALUES,
    allowed_origins,
    extract_api_key,
    require_api_key,
)
from .routes import agent, countries, data, export, health, indicators, projections, v1

configure_logging()

logger = logging.getLogger(__name__)

MAX_BODY_BYTES = int(os.getenv("MAX_REQUEST_BODY_BYTES", "65536") or "65536")
API_INFO_VERSION = "1.1.1"
_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._:-]{1,128}$")

@asynccontextmanager
async def _lifespan(_app: FastAPI):
    """Start the in-process self-ping that keeps a free Render instance awake."""
    keepalive_task: asyncio.Task | None = None
    target = resolve_self_ping()
    if target is not None:
        url, interval = target
        keepalive_task = asyncio.create_task(self_ping_loop(url, interval))
        log_event(
            "keepalive_self_ping_started",
            {"interval_seconds": interval, "target": url},
        )
    try:
        yield
    finally:
        if keepalive_task is not None:
            keepalive_task.cancel()
            with suppress(asyncio.CancelledError):
                await keepalive_task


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
    version=API_INFO_VERSION,
    lifespan=_lifespan,
)

app.state.limiter = limiter


def _gzip_enabled_config():
    """Return ``(minimum_size, extra_excluded_content_types)`` or ``None``."""
    raw = os.getenv("GZIP_MINIMUM_SIZE", "500").strip()
    try:
        minimum = int(raw)
    except ValueError:
        minimum = 500
    if minimum <= 0:
        return None
    # Compressed formats are already dense: recompressing wastes CPU.
    extra = (
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "application/octet-stream",
        "application/vnd.ms-excel",
    )
    return minimum, extra


def _install_gzip(app: FastAPI) -> None:
    config = _gzip_enabled_config()
    if config is None:
        return
    minimum, extra = config
    kwargs: dict = {"minimum_size": minimum, "compresslevel": 6}
    if "exclude_content_types" in inspect.signature(GZipMiddleware.__init__).parameters:
        from starlette.middleware.gzip import DEFAULT_EXCLUDED_CONTENT_TYPES

        kwargs["exclude_content_types"] = tuple(DEFAULT_EXCLUDED_CONTENT_TYPES) + extra
    app.add_middleware(GZipMiddleware, **kwargs)


# Added first => innermost: compresses route responses, leaves rate-limit and
# error responses intact. SSE (text/event-stream) and archive types are
# excluded so streamed events arrive immediately and are never re-compressed.
_install_gzip(app)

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


# The frontend is a separate static deployment on a different origin.
# Restrict to known origins rather than "*": /agent/chat proxies paid LLM calls
# and /export/* does non-trivial work per request, so any site should not be
# able to drive them from a visitor's browser. Override via ALLOWED_ORIGINS
# (comma-separated) for a real deployment; defaults cover the deployed
# frontend and local dev.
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
        "X-Session-Token",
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
# Host-header attacks on a dedicated domain. Production deployments should set
# it (a startup warning is logged when RENDER/ENV=production and it is empty).
_allowed_hosts = [h.strip() for h in os.getenv("ALLOWED_HOSTS", "").split(",") if h.strip()]
if _allowed_hosts:
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=_allowed_hosts)
elif os.getenv("RENDER") or os.getenv("ENV", "").strip().lower() in {"prod", "production"}:
    logger.warning(
        "ALLOWED_HOSTS is empty in a production environment; set it to the "
        "API hostname(s) to reject forged Host headers."
    )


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


def _safe_request_id(raw: str | None) -> str:
    value = (raw or "").strip()
    if value and _REQUEST_ID_RE.match(value):
        return value
    return uuid.uuid4().hex


def _route_template(request: Request, status_code: int) -> str:
    route = request.scope.get("route")
    template = getattr(route, "path", None)
    if template:
        return str(template)
    if status_code == 404:
        return "unmatched"
    return request.url.path


@app.middleware("http")
async def _request_guard(request: Request, call_next):
    """Request ID, body-size cap, access log, metrics and audit record.

    Runs outside rate limiting and routing so refusals (413, 429, 401, 403)
    are measured and audited too. Early returns go through the same ``finally``
    bookkeeping as normal responses.
    """
    request_id = _safe_request_id(request.headers.get("x-request-id"))
    request.state.request_id = request_id
    started = time.perf_counter()
    token = set_request_id(request_id)
    response: Response | None = None
    try:
        content_length = request.headers.get("content-length")
        if content_length is not None:
            try:
                size = int(content_length)
            except ValueError:
                response = JSONResponse(
                    status_code=400,
                    content={"detail": "En-tête Content-Length invalide."},
                    headers={"X-Request-ID": request_id},
                )
            else:
                if size > MAX_BODY_BYTES:
                    response = JSONResponse(
                        status_code=413,
                        content={
                            "detail": f"Corps de requête trop volumineux (max {MAX_BODY_BYTES} octets)."
                        },
                        headers={"X-Request-ID": request_id},
                    )
        if response is None:
            response = await call_next(request)
        response.headers["X-Request-ID"] = request_id

        # Agent answers and rate-limit identities must never be cached by
        # shared proxies.
        if request.url.path.startswith(("/agent/", "/v1/copilot/")):
            response.headers["Cache-Control"] = "no-store"
        return response
    finally:
        duration = elapsed_seconds(started)
        status_code = response.status_code if response is not None else 500
        route = _route_template(request, status_code)
        try:
            metrics.record_http_request(
                method=request.method,
                route=route,
                status=status_code,
                duration_seconds=duration,
            )
            audit_request(
                request,
                status_code=status_code,
                duration_seconds=duration,
                route=route,
            )
            log_event(
                "http_request",
                {
                    "method": request.method,
                    "route": route,
                    "status": status_code,
                    "duration_ms": round(duration * 1000.0, 2),
                    "request_id": request_id,
                },
                logger_name=__name__,
                level=(
                    logging.ERROR
                    if status_code >= 500
                    else logging.WARNING
                    if status_code >= 400
                    else logging.INFO
                ),
            )
        finally:
            reset_request_id(token)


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


def _metrics_enabled() -> bool:
    return os.getenv("METRICS_ENABLED", "1").strip().lower() in TRUE_VALUES


def _refresh_runtime_gauges() -> None:
    from .db import get_served_snapshot_info

    metrics.set_gauge("token_budget_used_tokens", budget.used_today())
    metrics.set_gauge("token_budget_limit_tokens", budget.daily_budget_limit())
    metrics.set_gauge("api_info", 1, {"version": API_INFO_VERSION})
    try:
        info = get_served_snapshot_info()
    except HTTPException:
        info = None
    if info:
        metrics.replace_gauge(
            "snapshot_info",
            1,
            {
                "version": str(info.get("version") or ""),
                "checksum": str(info.get("checksum") or ""),
                "status": str(info.get("status") or ""),
            },
        )
    else:
        metrics.replace_gauge(
            "snapshot_info", 1, {"version": "none", "checksum": "", "status": "none"}
        )


@app.get("/metrics", include_in_schema=False)
def metrics_endpoint(request: Request):
    """Prometheus text exposition (disable with ``METRICS_ENABLED=0``).

    Optional ``METRICS_TOKEN`` requires ``Authorization: Bearer <token>`` or
    ``X-API-Key: <token>`` so metrics can be scraped without exposing routes to
    anonymous visitors.
    """
    if not _metrics_enabled():
        raise HTTPException(status_code=404, detail="Not Found")
    token = os.getenv("METRICS_TOKEN", "").strip()
    if token:
        presented = extract_api_key(request) or ""
        if not presented or not hmac.compare_digest(presented, token):
            raise HTTPException(
                status_code=401,
                detail="Jeton de métriques absent ou invalide.",
                headers={
                    "WWW-Authenticate": "Bearer",
                    "Cache-Control": "no-store",
                },
            )
    _refresh_runtime_gauges()
    return Response(
        content=metrics.render(),
        media_type="text/plain; version=0.0.4; charset=utf-8",
        headers={"Cache-Control": "no-store"},
    )


# ``require_api_key`` is a no-op unless REQUIRE_API_KEY=1 and API_KEYS is set;
# when enabled it applies to every API route (docs/root stay public). Per-route
# scope checks live on each route; unscoped keys keep all scopes.
_api_guard = [Depends(require_api_key)]
app.include_router(health.public_router)  # /health/live, /health/ready probes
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
