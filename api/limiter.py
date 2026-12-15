"""Shared slowapi Limiter instance.

Counters live in Redis when ``RATE_LIMIT_STORAGE_URI`` is set (required for any
multi-worker or multi-instance deployment, otherwise each process keeps its own
counters and the effective quota is multiplied by the worker count). They live
in process memory otherwise, which is fine for the single-instance reference
deployment.

Keys are derived from the real client IP behind the platform proxy, or from a
valid API key. Invalid or rotated junk keys never create fresh buckets — see
``api/security.py``.
"""

from __future__ import annotations

import inspect
import logging
import os

from slowapi import Limiter
from slowapi.errors import RateLimitExceeded
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

from .security import rate_limit_identity

logger = logging.getLogger(__name__)

STORAGE_URI = os.getenv("RATE_LIMIT_STORAGE_URI", "memory://").strip() or "memory://"
DEFAULT_LIMIT = os.getenv("RATE_LIMIT_DEFAULT", "120/minute").strip() or "120/minute"

if STORAGE_URI == "memory://":
    logger.info(
        "Rate limiting uses in-process memory; quotas are per worker. "
        "Set RATE_LIMIT_STORAGE_URI=redis://... when scaling horizontally."
    )

limiter = Limiter(
    key_func=rate_limit_identity,
    default_limits=[DEFAULT_LIMIT],
    storage_uri=STORAGE_URI,
    headers_enabled=True,
    strategy="fixed-window",
    # Fail open on a counter-store outage: a Redis hiccup must not take the
    # whole read-only API down. The event is still logged by limits/slowapi.
    swallow_errors=True,
    in_memory_fallback_enabled=STORAGE_URI != "memory://",
    # Keep endpoint-scoped buckets isolated even when two paths share a prefix.
    key_style="endpoint",
)


def _global_scope() -> None:
    """Sentinel handler giving the global quota a single stable bucket.

    slowapi keys a middleware check on the resolved route handler. FastAPI 0.141
    now wraps included routers in ``_IncludedRouter`` objects, which slowapi's
    bundled ``SlowAPIMiddleware`` does not see, so the global default limit was
    silently skipped on every router route. This middleware calls the limiter
    directly with a sentinel handler: reads share one global bucket, while
    decorators on expensive routes keep their own stricter counters.
    """


class GlobalRateLimitMiddleware(BaseHTTPMiddleware):
    """Enforce ``RATE_LIMIT_DEFAULT`` on every route, routers included."""

    async def dispatch(self, request, call_next):
        if not limiter.enabled:
            return await call_next(request)
        try:
            # Do not set ``_rate_limiting_complete``: decorated endpoints still
            # need their own stricter quota on top of the global one.
            limiter._check_request_limit(request, _global_scope, in_middleware=True)
        except RateLimitExceeded as exc:
            handler = request.app.exception_handlers.get(RateLimitExceeded)
            if handler is None:
                return JSONResponse(
                    status_code=429,
                    content={"detail": "Trop de requêtes — réessaie dans un instant."},
                    headers={"Retry-After": "60", "Cache-Control": "no-store"},
                )
            result = handler(request, exc)
            return await result if inspect.isawaitable(result) else result

        response = await call_next(request)
        current_limit = getattr(request.state, "view_rate_limit", None)
        if current_limit is not None:
            response = limiter._inject_headers(response, current_limit)
        return response
