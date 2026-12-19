"""Security primitives shared by the API.

Everything here uses the standard library plus FastAPI only, so it can be
imported from the limiter, the routes and ``main.py`` without import cycles.

The guiding rule: an API that is callable by any anonymous visitor of a public
site cannot keep a secret in the browser. This module therefore provides
honest *abuse barriers* (rate-limit identity, origin guard, optional API keys),
not pretend authentication. See SECURITY.md for the threat model.
"""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import logging
import os
import re
from functools import lru_cache
from urllib.parse import urlsplit

from fastapi import HTTPException, Request

logger = logging.getLogger(__name__)

TRUE_VALUES = {"1", "true", "yes", "on"}

DEFAULT_ALLOWED_ORIGINS = (
    "https://opendataviz.onrender.com,"
    "https://opendataviz-dashboard.onrender.com,"
    "http://localhost:4321,http://127.0.0.1:4321"
)
# Origin of the live dashboard: used by the /agent/chat site guard and as the
# last-resort CORS fallback when the configured allow-list is empty.
LIVE_DASHBOARD_ORIGIN = "https://opendataviz.onrender.com"

# Minimum length for a configured key. Short keys are rejected at load time so
# a typo cannot silently turn into a guessable bearer token.
MIN_API_KEY_LENGTH = 16


def _flag(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in TRUE_VALUES


def trust_proxy_headers() -> bool:
    """Whether ``X-Forwarded-For`` may be used to recover the client IP.

    True by default because the reference deployment sits behind Render's
    proxy. Set ``TRUST_PROXY_HEADERS=0`` when the API is directly reachable,
    otherwise a client could spoof the header and defeat rate limiting.
    """
    return _flag("TRUST_PROXY_HEADERS", True)


@lru_cache(maxsize=1)
def allowed_origins() -> list[str]:
    """Explicit CORS allow-list, with ``*`` refused unless opted in."""
    raw = os.getenv("ALLOWED_ORIGINS", DEFAULT_ALLOWED_ORIGINS)
    origins = [o.strip().rstrip("/") for o in raw.split(",") if o.strip()]
    if "*" in origins:
        if _flag("ALLOW_WILDCARD_CORS", False):
            return ["*"]
        logger.warning(
            "ALLOWED_ORIGINS contained '*'; dropping it. Set explicit origins instead."
        )
        origins = [o for o in origins if o != "*"]
    return origins or [LIVE_DASHBOARD_ORIGIN]


_IP_RE = re.compile(r"^[0-9a-fA-F:.]{3,45}$")


def client_ip(request: Request) -> str:
    """Best-effort real client IP.

    ``X-Forwarded-For`` is a chain: proxies append the peer they saw. With a
    single trusted proxy (Render), the *right-most* entry is the address that
    proxy observed, while left-most entries are client-controlled and can be
    spoofed. Taking the right-most entry therefore cannot be widened by a
    client sending extra addresses.
    """
    if trust_proxy_headers():
        forwarded = request.headers.get("x-forwarded-for", "")
        if forwarded:
            candidate = forwarded.split(",")[-1].strip()
            if _IP_RE.match(candidate):
                try:
                    return str(ipaddress.ip_address(candidate))
                except ValueError:
                    pass
        real_ip = request.headers.get("x-real-ip", "").strip()
        if real_ip and _IP_RE.match(real_ip):
            try:
                return str(ipaddress.ip_address(real_ip))
            except ValueError:
                pass
    return request.client.host if request.client else "unknown"


@lru_cache(maxsize=1)
def configured_api_keys() -> frozenset[str]:
    """Keys from ``API_KEYS`` (comma-separated). Too-short keys are ignored."""
    raw = os.getenv("API_KEYS", "")
    keys = {k.strip() for k in raw.split(",") if k.strip()}
    accepted = frozenset(k for k in keys if len(k) >= MIN_API_KEY_LENGTH)
    if keys and not accepted:
        logger.warning(
            "API_KEYS contains no key of at least %s characters; none accepted.",
            MIN_API_KEY_LENGTH,
        )
    return accepted


@lru_cache(maxsize=1)
def require_api_key_enabled() -> bool:
    """Mandatory-key mode. Only meaningful when at least one key exists."""
    return _flag("REQUIRE_API_KEY", False) and bool(configured_api_keys())


def extract_api_key(request: Request) -> str | None:
    """Read a key from ``X-API-Key`` first, then ``Authorization: Bearer``."""
    key = request.headers.get("x-api-key")
    if key:
        return key.strip() or None
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() == "bearer" and token.strip():
        return token.strip()
    return None


def is_valid_api_key(key: str | None) -> bool:
    if not key:
        return False
    for candidate in configured_api_keys():
        if hmac.compare_digest(key, candidate):
            return True
    return False


def rate_limit_identity(request: Request) -> str:
    """Bucket key for slowapi.

    Valid keys get their own bucket (shared across their IPs). Invalid or
    absent keys fall back to the IP bucket, including the *invalid* case: a
    client cannot rotate junk keys to obtain fresh counters.
    """
    key = extract_api_key(request)
    if is_valid_api_key(key):
        digest = hashlib.sha256((key or "").encode("utf-8")).hexdigest()[:24]
        return f"key:{digest}"
    return f"ip:{client_ip(request)}"


def require_api_key(request: Request) -> None:
    """FastAPI dependency enforcing ``REQUIRE_API_KEY`` when enabled."""
    if not require_api_key_enabled():
        return
    if not is_valid_api_key(extract_api_key(request)):
        raise HTTPException(
            status_code=401,
            detail=(
                "Clé API absente ou invalide. En-tête attendu : "
                "X-API-Key (ou Authorization: Bearer)."
            ),
            headers={"WWW-Authenticate": "Bearer", "Cache-Control": "no-store"},
        )


def _request_origin(request: Request) -> str | None:
    origin = request.headers.get("origin")
    if origin:
        return origin.rstrip("/")
    referer = request.headers.get("referer")
    if referer:
        parts = urlsplit(referer)
        if parts.scheme and parts.netloc:
            return f"{parts.scheme}://{parts.netloc}"
    return None


def require_site_origin(request: Request) -> None:
    """Guard the browser-facing LLM endpoint (``POST /agent/chat``).

    A public static site cannot hide a secret in its JavaScript bundle, so this
    is an abuse barrier rather than an authentication boundary. Browsers always
    attach an ``Origin`` header to cross-origin POSTs; ``curl``/scripts must
    present a valid API key instead. Disable with ``AGENT_SITE_ONLY=0``.

    The API's own origin is accepted so the Swagger console can exercise the
    endpoint, and it cannot be impersonated by a third party.
    """
    if not _flag("AGENT_SITE_ONLY", True):
        return
    if is_valid_api_key(extract_api_key(request)):
        return

    origin = _request_origin(request)
    own_origin = f"{request.url.scheme}://{request.url.netloc}"
    if origin and (origin in allowed_origins() or origin == own_origin):
        return

    raise HTTPException(
        status_code=403,
        detail=(
            "Endpoint réservé à l'interface OpenDataViz. Utilise une clé API "
            "pour un accès programmatique."
        ),
        headers={"Cache-Control": "no-store"},
    )
