"""In-process keep-alive for free-tier hosting.

Render Free spins a web service down after ~15 minutes without inbound
traffic. On Render, ``RENDER_EXTERNAL_URL`` is set automatically to the public
URL of the service. A small background task calls ``/health/live`` through
that public URL every ``KEEPALIVE_SELF_PING_SECONDS`` seconds (default 600,
i.e. 10 minutes) so the service keeps receiving inbound traffic even when the
GitHub Actions cron or an external monitor is delayed.

The self-ping is disabled when the interval is 0 or when no public URL is
configured (local development, tests). The loop never propagates an error: a
failed ping is logged and retried on the next tick.
"""

from __future__ import annotations

import asyncio
import logging
import os

import httpx

from .observability import log_event

DEFAULT_SELF_PING_SECONDS = 600
MIN_SELF_PING_SECONDS = 60


def resolve_self_ping() -> tuple[str, int] | None:
    """Return ``(health_url, interval_seconds)`` or ``None`` when disabled."""
    raw = os.getenv("KEEPALIVE_SELF_PING_SECONDS", str(DEFAULT_SELF_PING_SECONDS)).strip()
    try:
        interval = int(raw)
    except ValueError:
        interval = DEFAULT_SELF_PING_SECONDS
    if interval <= 0:
        return None
    base = (
        os.getenv("KEEPALIVE_PUBLIC_URL", "").strip()
        or os.getenv("RENDER_EXTERNAL_URL", "").strip()
    )
    if not base:
        return None
    return f"{base.rstrip('/')}/health/live", max(interval, MIN_SELF_PING_SECONDS)


async def self_ping_loop(
    target: str,
    interval: int,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> None:
    """Call ``target`` every ``interval`` seconds until cancelled."""
    while True:
        await asyncio.sleep(interval)
        try:
            async with httpx.AsyncClient(timeout=30.0, transport=transport) as client:
                response = await client.get(target)
            log_event(
                "keepalive_self_ping",
                {"status_code": response.status_code, "target": target},
            )
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - keep the loop alive
            log_event(
                "keepalive_self_ping_failed",
                {"error": type(exc).__name__, "target": target},
                level=logging.WARNING,
            )
