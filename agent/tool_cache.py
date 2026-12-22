"""Small in-process TTL/LRU cache for deterministic read-only agent tools.

Only production ``LazyConnection`` handles are cached, keyed by the served
snapshot version (or the legacy warehouse file fingerprint), so a new
publication or a modified file invalidates entries automatically. Test and
in-memory connections bypass the cache entirely.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

from api.cache import VersionedCache
from api.db import LazyConnection, get_served_snapshot_info
from pipeline.config import DB_PATH

_TOOL_CACHE = VersionedCache(ttl_seconds=90.0, max_entries=256)

CACHEABLE_TOOLS = frozenset(
    {
        "list_indicators",
        "list_countries",
        "get_country_profile",
        "get_indicator_timeseries",
        "get_indicator_ranking",
        "compare_countries",
        "get_projections",
        "get_data_quality",
        "get_indicator_growth",
        "get_regional_aggregate",
        "get_correlation",
        "get_outliers",
        "get_top_movers",
        "get_coverage",
        "get_country_intelligence",
        "make_chart",
        "search_documentation",
    }
)


def _warehouse_version(conn: Any) -> str | None:
    if not isinstance(conn, LazyConnection):
        return None
    try:
        info = get_served_snapshot_info()
    except Exception:  # noqa: BLE001 - cache is best-effort only
        return None
    if info:
        return str(info.get("version") or info)
    try:
        stat = Path(DB_PATH).stat()
    except OSError:
        return None
    return f"legacy:{stat.st_mtime_ns}:{stat.st_size}"


def _args_key(arguments: dict[str, Any]) -> str:
    return json.dumps(arguments, sort_keys=True, default=str, ensure_ascii=False)


def cached_tool_result(
    conn: Any,
    name: str,
    arguments: dict[str, Any],
) -> Any | None:
    if name not in CACHEABLE_TOOLS:
        return None
    version = _warehouse_version(conn)
    if version is None:
        return None
    value = _TOOL_CACHE.get(version, "agent_tool", f"{name}:{_args_key(arguments)}")
    return copy.deepcopy(value) if value is not None else None


def store_tool_result(
    conn: Any,
    name: str,
    arguments: dict[str, Any],
    result: Any,
) -> None:
    if name not in CACHEABLE_TOOLS or not isinstance(result, dict) or result.get("error"):
        return
    version = _warehouse_version(conn)
    if version is None:
        return
    _TOOL_CACHE.set(version, "agent_tool", f"{name}:{_args_key(arguments)}", copy.deepcopy(result))


def clear_tool_cache() -> None:
    _TOOL_CACHE.clear()


__all__ = [
    "CACHEABLE_TOOLS",
    "cached_tool_result",
    "clear_tool_cache",
    "store_tool_result",
]
