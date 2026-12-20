"""Response cache keyed by served snapshot version.

Read-only GET endpoints (catalogue, countries, series, projections, API meta)
are deterministic for a given snapshot. Entries are keyed by
``(snapshot version key, namespace, params)`` and the whole cache is dropped as
soon as a different snapshot version is observed: a new publication, a rollback
or (legacy mode) a modified warehouse file can never be served stale data.

Bounds: ``API_CACHE_TTL_SECONDS`` (default 60, ``0`` disables caching) and
``API_CACHE_MAX_ENTRIES`` (default 128, LRU eviction). In-process memory only.
"""

from __future__ import annotations

import os
import threading
import time
from collections import OrderedDict
from typing import Any

from fastapi import Depends

from pipeline import snapshots
from pipeline.config import DB_PATH

from .db import get_served_snapshot
from .observability import metrics

DEFAULT_TTL_SECONDS = 60
DEFAULT_MAX_ENTRIES = 128


def _env_non_negative_int(name: str, default: int) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    return value if value >= 0 else default


def _env_positive_float(name: str, default: float) -> float:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        return default
    return value if value > 0 else default


class VersionedCache:
    """Small thread-safe LRU + TTL cache invalidated on version change."""

    def __init__(
        self,
        *,
        ttl_seconds: float | None = None,
        max_entries: int | None = None,
    ) -> None:
        self._lock = threading.Lock()
        self._entries: OrderedDict[tuple[str, str, Any], tuple[float, Any]] = OrderedDict()
        self.ttl_seconds = float(ttl_seconds if ttl_seconds is not None else DEFAULT_TTL_SECONDS)
        self.max_entries = int(max_entries if max_entries is not None else DEFAULT_MAX_ENTRIES)
        self._active_version: str | None = None

    @classmethod
    def from_env(cls) -> "VersionedCache":
        return cls(
            ttl_seconds=_env_positive_float("API_CACHE_TTL_SECONDS", DEFAULT_TTL_SECONDS),
            max_entries=_env_non_negative_int("API_CACHE_MAX_ENTRIES", DEFAULT_MAX_ENTRIES),
        )

    def configure(
        self,
        *,
        ttl_seconds: float | None = None,
        max_entries: int | None = None,
    ) -> None:
        with self._lock:
            if ttl_seconds is not None:
                self.ttl_seconds = float(ttl_seconds)
            if max_entries is not None:
                self.max_entries = int(max_entries)
            self._entries.clear()
            self._active_version = None
            metrics.replace_gauge("cache_entries", 0)

    @property
    def enabled(self) -> bool:
        return self.ttl_seconds > 0 and self.max_entries > 0

    def _note_version_locked(self, version: str) -> None:
        if version != self._active_version:
            self._entries.clear()
            self._active_version = version

    def note_version(self, version: str) -> None:
        with self._lock:
            self._note_version_locked(version)

    @staticmethod
    def _expired(expires_at: float, now: float) -> bool:
        return expires_at <= now

    def get(self, version: str, namespace: str, key: Any) -> Any | None:
        if not self.enabled:
            return None
        now = time.monotonic()
        with self._lock:
            self._note_version_locked(version)
            entry = self._entries.get((version, namespace, key))
            if entry is None:
                metrics.record_cache(namespace, hit=False)
                return None
            expires_at, value = entry
            if self._expired(expires_at, now):
                self._entries.pop((version, namespace, key), None)
                metrics.set_gauge("cache_entries", len(self._entries))
                metrics.record_cache(namespace, hit=False)
                return None
            self._entries.move_to_end((version, namespace, key))
            metrics.record_cache(namespace, hit=True)
            return value

    def set(self, version: str, namespace: str, key: Any, value: Any) -> None:
        if not self.enabled:
            return
        now = time.monotonic()
        with self._lock:
            self._note_version_locked(version)
            entry_key = (version, namespace, key)
            self._entries[entry_key] = (now + self.ttl_seconds, value)
            self._entries.move_to_end(entry_key)
            while len(self._entries) > self.max_entries:
                self._entries.popitem(last=False)
            metrics.set_gauge("cache_entries", len(self._entries))

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()
            self._active_version = None
        metrics.set_gauge("cache_entries", 0)

    def __len__(self) -> int:
        with self._lock:
            return len(self._entries)


query_cache = VersionedCache.from_env()


def version_key(snapshot: snapshots.SnapshotRef | None) -> str:
    """Stable key identifying the data version currently served."""
    if snapshot is not None:
        checksum = str((snapshot.manifest.get("sha256") or {}).get("duckdb") or "")[:12]
        return f"snapshot:{snapshot.version}:{checksum}"
    try:
        stat = os.stat(DB_PATH)
        return f"legacy:{stat.st_mtime_ns}:{stat.st_size}"
    except OSError:
        return "legacy:unavailable"


def get_cache_version(
    snapshot: snapshots.SnapshotRef | None = Depends(get_served_snapshot),
) -> str:
    """FastAPI dependency: cache namespace for the snapshot served right now."""
    return version_key(snapshot)


def cached(version: str, namespace: str, key: Any, loader):
    """Return a cached value or compute, store and return it (never caches None)."""
    hit = query_cache.get(version, namespace, key)
    if hit is not None:
        return hit
    value = loader()
    if value is not None:
        query_cache.set(version, namespace, key, value)
    return value


def clear_cache() -> None:
    """Drop every cached response (tests, or an operator flush hook)."""
    query_cache.clear()
