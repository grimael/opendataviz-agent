"""Daily LLM token budget.

Protects the paid provider quota from runaway usage: every successful LLM call
reports its token usage (``api.llm``) and ``/agent/chat*`` refuses new requests
with ``429`` once the UTC-day budget is reached (``Retry-After`` points to the
next UTC midnight).

Storage: the shared counter lives in Redis when a ``redis://`` URI is
configured (``TOKEN_BUDGET_STORAGE_URI``, else ``RATE_LIMIT_STORAGE_URI``) and
the ``redis`` package is installed; otherwise it is kept in process memory
(per worker, like the default rate-limit counters). A Redis outage falls back
to the local counter and is logged, never blocking reads.

Configuration:
    DAILY_TOKEN_BUDGET=1000000      0 disables the budget.
"""

from __future__ import annotations

import logging
import os
import threading
from datetime import datetime, timedelta, timezone

logger = logging.getLogger(__name__)

DEFAULT_DAILY_TOKEN_BUDGET = 1_000_000
_KEY_PREFIX = "odv:token_budget:"


def daily_budget_limit() -> int:
    """Configured daily token budget (0 = unlimited). Invalid values -> default."""
    raw = os.getenv("DAILY_TOKEN_BUDGET", "").strip()
    if not raw:
        return DEFAULT_DAILY_TOKEN_BUDGET
    try:
        value = int(raw)
    except ValueError:
        logger.warning("DAILY_TOKEN_BUDGET=%r is not an integer; using default", raw)
        return DEFAULT_DAILY_TOKEN_BUDGET
    if value < 0:
        logger.warning("DAILY_TOKEN_BUDGET must be >= 0; using default")
        return DEFAULT_DAILY_TOKEN_BUDGET
    return value


def _today() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%d")


def seconds_until_reset(now: datetime | None = None) -> int:
    """Seconds until the next UTC midnight (at least 1)."""
    now = now or datetime.now(timezone.utc)
    tomorrow = (now + timedelta(days=1)).replace(
        hour=0, minute=0, second=0, microsecond=0
    )
    return max(1, int((tomorrow - now).total_seconds()))


_state_lock = threading.Lock()
_used_tokens = 0
_used_day = _today()
_redis_client = None
_redis_uri: str | None = None
_redis_warned = False


def _storage_uri() -> str:
    return (
        os.getenv("TOKEN_BUDGET_STORAGE_URI", "").strip()
        or os.getenv("RATE_LIMIT_STORAGE_URI", "").strip()
    )


def _get_redis():
    """Lazily create a Redis client for a redis:// URI, or return None."""
    global _redis_client, _redis_uri, _redis_warned
    uri = _storage_uri()
    if not uri.startswith(("redis://", "rediss://", "unix://")):
        return None
    if _redis_client is not None and _redis_uri == uri:
        return _redis_client
    try:
        import redis  # type: ignore[import-not-found]
    except ImportError:
        if not _redis_warned:
            logger.warning(
                "Token budget storage %r configured but the 'redis' package is "
                "missing; using per-process memory.",
                uri.split("@")[-1],
            )
            _redis_warned = True
        return None
    try:
        _redis_client = redis.Redis.from_url(uri, socket_timeout=1.0, socket_connect_timeout=1.0)
        _redis_uri = uri
        return _redis_client
    except Exception:  # noqa: BLE001 - bad URI must not break the API
        logger.exception("Could not initialise Redis token budget storage; using memory")
        return None


def _roll_memory_day() -> None:
    global _used_tokens, _used_day
    today = _today()
    if _used_day != today:
        _used_day = today
        _used_tokens = 0


def _redis_key(day: str | None = None) -> str:
    return f"{_KEY_PREFIX}{day or _today()}"


def record_tokens(tokens: int) -> None:
    """Add one LLM call's token usage to today's counter."""
    if tokens <= 0:
        return
    global _used_tokens
    with _state_lock:
        _roll_memory_day()
        _used_tokens += int(tokens)
    client = _get_redis()
    if client is not None:
        try:
            key = _redis_key()
            client.incrby(key, int(tokens))
            client.expire(key, 2 * 24 * 3600)
        except Exception:  # noqa: BLE001 - fail open, local counter still counted
            logger.warning("Redis token budget update failed; counted locally only")


def used_today() -> int:
    """Tokens consumed today (UTC) across the configured storage."""
    client = _get_redis()
    if client is not None:
        try:
            raw = client.get(_redis_key())
            return int(raw or 0)
        except Exception:  # noqa: BLE001 - fall back to the local counter
            logger.warning("Redis token budget read failed; using local counter")
    with _state_lock:
        _roll_memory_day()
        return _used_tokens


def remaining_today() -> int | None:
    """Remaining tokens for today, or ``None`` when the budget is disabled."""
    limit = daily_budget_limit()
    if limit <= 0:
        return None
    return max(0, limit - used_today())


def is_exceeded() -> bool:
    remaining = remaining_today()
    return remaining is not None and remaining <= 0


def reset_token_budget() -> None:
    """Reset the in-process counter and cached Redis client (tests/ops)."""
    global _used_tokens, _used_day, _redis_client, _redis_uri, _redis_warned
    with _state_lock:
        _used_tokens = 0
        _used_day = _today()
    _redis_client = None
    _redis_uri = None
    _redis_warned = False
