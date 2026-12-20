"""Read-only DuckDB snapshot resolver and connection dependency for API routes.

When a published snapshot exists (``SNAPSHOT_DIR/current.json``), every
request opens that snapshot's ``warehouse.duckdb`` read-only after validating
its manifest and SHA-256 checksums. The resolution is cached per snapshot
version, so the checksum verification runs once per published version and a
pointer change (new publication or rollback) invalidates it automatically.

Connections are opened per-request and closed immediately after — DuckDB file
access is single-writer, so the API never opens a persistent read-write handle
that could collide with the nightly ETL cron writing to the same file. If a
request lands mid-ETL-run (a few-minute window, once a day), the connection
will fail to open; routes surface that as a 503 rather than hanging. The handle
is opened lazily on the first query so a response-cache hit (see
``api/cache.py``) does not touch DuckDB at all, and is always closed when the
request ends so old snapshot files can be pruned on every platform (Windows
refuses to delete open files).

If no snapshot pointer exists (legacy/local warehouses), the resolver falls
back to ``pipeline.config.DB_PATH``. A pointer that exists but references a
missing, incomplete or corrupt snapshot is always refused with a 503 — the API
never silently serves a stale or partial dataset.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from pathlib import Path

import duckdb
from fastapi import HTTPException

from pipeline import snapshots
from pipeline.config import DB_PATH

logger = logging.getLogger(__name__)

_snapshot_cache: dict[tuple[str, str, str], snapshots.SnapshotRef] = {}


def clear_snapshot_cache() -> None:
    """Drop the version-keyed snapshot resolution cache."""
    _snapshot_cache.clear()


def get_served_snapshot() -> snapshots.SnapshotRef | None:
    """Resolve the published snapshot as a FastAPI dependency.

    Returns ``None`` only when no snapshot has ever been published (legacy
    fallback). Raises 503 if the pointer or target snapshot is invalid.
    """
    root = snapshots.get_snapshot_root()
    try:
        pointer = snapshots.read_pointer(root)
    except snapshots.SnapshotError:
        logger.exception("Invalid snapshot pointer under %s", root)
        clear_snapshot_cache()
        raise HTTPException(
            status_code=503,
            detail="Published snapshot pointer is invalid. Réessaie dans un instant.",
        )
    if pointer is None:
        clear_snapshot_cache()
        return None

    key = (str(Path(root).resolve()), pointer["version"], pointer.get("sha256") or "")
    cached = _snapshot_cache.get(key)
    if cached is not None:
        return cached

    try:
        ref = snapshots.load_snapshot(
            root,
            pointer["version"],
            allowed_statuses=frozenset({"published"}),
            pointer_sha=pointer.get("sha256"),
        )
    except snapshots.SnapshotError:
        logger.exception("Published snapshot %s failed validation", pointer.get("version"))
        clear_snapshot_cache()
        raise HTTPException(
            status_code=503,
            detail="Published snapshot failed integrity validation. Réessaie dans un instant.",
        )

    clear_snapshot_cache()
    _snapshot_cache[key] = ref
    return ref


def get_served_snapshot_info() -> dict | None:
    """Compact version/date/checksum descriptor of the served snapshot."""
    return snapshots.public_snapshot_info(get_served_snapshot())


def resolve_warehouse_path() -> Path:
    """Return the validated snapshot warehouse, or the legacy DB_PATH."""
    ref = get_served_snapshot()
    return ref.warehouse_path if ref is not None else Path(DB_PATH)


class LazyConnection:
    """DuckDB connection opened on first use and closed at request end.

    Behaves transparently for route code (``conn.execute(...)`` and attribute
    access are forwarded). The snapshot pointer is resolved at open time, so a
    corrupt pointer surfaces as ``HTTPException(503)`` on the first query, and
    cached responses that never query avoid opening the warehouse entirely.
    """

    def __init__(self) -> None:
        self._conn: duckdb.DuckDBPyConnection | None = None

    def _open(self) -> duckdb.DuckDBPyConnection:
        if self._conn is None:
            path = resolve_warehouse_path()
            try:
                self._conn = duckdb.connect(str(path), read_only=True)
            except duckdb.Error:
                logger.exception("Failed to open warehouse connection: %s", path)
                raise HTTPException(
                    status_code=503,
                    detail="Warehouse unavailable (possibly mid-refresh). Réessaie dans un instant.",
                ) from None
        return self._conn

    def execute(self, *args, **kwargs):  # noqa: ANN002, ANN003 - forwarded
        return self._open().execute(*args, **kwargs)

    def __getattr__(self, name: str):
        return getattr(self._open(), name)

    def close(self) -> None:
        if self._conn is not None:
            self._conn.close()
            self._conn = None


def get_connection() -> Iterator[duckdb.DuckDBPyConnection]:
    """Yield a lazily opened, read-only connection to the served warehouse."""
    conn = LazyConnection()
    try:
        yield conn  # type: ignore[misc]
    finally:
        conn.close()
