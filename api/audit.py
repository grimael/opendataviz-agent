"""Structured audit trail for sensitive endpoints and refused requests.

One JSON object per event on the ``api.audit`` logger (captured by the JSON
log handler in production). Audited:
- every call to the LLM-spending endpoints (``/agent/*``, ``/v1/copilot/*``);
- every export call (``/export/*``);
- every refused request (401/403/429) on any route.

Secrets never appear: only a short SHA-256 fingerprint of the presented API key
is recorded, never the key, the query string or the request body.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone

from fastapi import Request

from .observability import current_request_id, log_event
from .security import (
    extract_api_key,
    is_valid_api_key,
    key_fingerprint,
    scopes_for_key,
)

logger = logging.getLogger("api.audit")

SENSITIVE_PREFIXES = ("/agent/", "/export/", "/v1/copilot/")
REFUSED_STATUSES = frozenset({401, 403, 429})


def audit_action(method: str, path: str) -> str:
    if path.startswith("/agent/chat/stream"):
        return "agent_stream"
    if path.startswith("/agent/"):
        return "agent_chat"
    if path.startswith("/export/bundle"):
        return "export_bundle"
    if path.startswith("/export/"):
        return "export"
    if path.startswith("/v1/copilot/"):
        return "copilot"
    return "request"


def should_audit(path: str, status_code: int) -> bool:
    return path.startswith(SENSITIVE_PREFIXES) or status_code in REFUSED_STATUSES


def audit_request(
    request: Request,
    *,
    status_code: int,
    duration_seconds: float,
    route: str | None = None,
) -> dict | None:
    """Emit one audit record when the request qualifies; return the payload."""
    path = request.url.path
    if not should_audit(path, status_code):
        return None

    method = request.method
    key = extract_api_key(request)
    valid_key = is_valid_api_key(key)
    if valid_key:
        scopes = sorted(scopes_for_key(key) or ())
        auth = "key"
    elif key:
        scopes = []
        auth = "invalid_key"
    else:
        scopes = []
        auth = "anonymous"

    outcome = "allowed" if status_code < 400 else ("denied" if status_code in (401, 403, 429) else "error")
    request_id = getattr(request.state, "request_id", None) or current_request_id()
    client_host = request.client.host if request.client else "unknown"
    payload = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "method": method,
        "path": path,
        "route": route or path,
        "action": audit_action(method, path),
        "status_code": status_code,
        "outcome": outcome,
        "duration_ms": round(duration_seconds * 1000.0, 2),
        "client_ip": client_host,
        "auth": auth,
        "key_fingerprint": key_fingerprint(key),
        "scopes": scopes,
        "request_id": request_id,
    }
    log_event("audit", payload, logger_name="api.audit")
    return payload
