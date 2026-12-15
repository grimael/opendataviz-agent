"""Immutable Parquet vintages and their provenance manifests."""

from __future__ import annotations

import hashlib
import json
import os
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq

from ingest.config import (
    RAW_DATA_DIR,
    RAW_MANIFEST_SCHEMA_VERSION,
)


_SAFE_TOKEN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_RESERVED_RUN_KEYS = {
    "run_id",
    "retrieved_at",
    "row_count",
    "sha256",
    "file",
}


class RawStoreError(RuntimeError):
    """Base error for raw-store operations."""


class RawStoreBusyError(RawStoreError):
    """Raised when another process is updating the same vintage."""


class RawStoreConflictError(RawStoreError):
    """Raised when existing vintage metadata is incompatible."""


@dataclass(frozen=True)
class StoredVintage:
    """Result of writing or reusing a raw Parquet file."""

    vintage_dir: Path
    parquet_path: Path
    manifest_path: Path
    run_id: str
    row_count: int
    sha256: str
    reused_existing_file: bool


def sha256_file(path: Path) -> str:
    """Return the hexadecimal SHA-256 digest of a file."""
    digest = hashlib.sha256()

    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)

    return digest.hexdigest()


def _validate_token(value: str, field: str) -> None:
    if not _SAFE_TOKEN.fullmatch(value):
        raise ValueError(f"Invalid {field}: {value!r}")


def _normalise_vintage(value: date | str) -> str:
    if isinstance(value, date):
        return value.isoformat()

    try:
        return date.fromisoformat(value).isoformat()
    except ValueError as exc:
        raise ValueError(
            f"Vintage must use YYYY-MM-DD, got {value!r}"
        ) from exc


def _normalise_retrieved_at(value: datetime) -> str:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("retrieved_at must be timezone-aware")

    return value.isoformat()


def _load_manifest(path: Path) -> dict[str, Any]:
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RawStoreError(
            f"Cannot read existing manifest: {path}"
        ) from exc

    if not isinstance(loaded, dict):
        raise RawStoreError(f"Manifest is not an object: {path}")

    return loaded


class RawStore:
    """Write immutable raw Parquet files grouped by daily vintage."""

    def __init__(self, root: Path = RAW_DATA_DIR) -> None:
        self.root = Path(root)

    def write_vintage(
        self,
        records: Iterable[Mapping[str, Any]],
        *,
        source: str,
        dataset: str,
        endpoint: str,
        license_info: Mapping[str, str],
        vintage: date | str,
        retrieved_at: datetime,
        run_id: str,
        run_metadata: Mapping[str, Any] | None = None,
        parquet_schema: pa.Schema | None = None,
    ) -> StoredVintage:
        """Write one run without replacing an existing Parquet file."""
        _validate_token(source, "source")
        _validate_token(dataset, "dataset")
        _validate_token(run_id, "run_id")

        vintage_value = _normalise_vintage(vintage)
        retrieved_at_value = _normalise_retrieved_at(retrieved_at)
        rows = [dict(record) for record in records]

        metadata = dict(run_metadata or {})
        reserved = _RESERVED_RUN_KEYS.intersection(metadata)
        if reserved:
            names = ", ".join(sorted(reserved))
            raise ValueError(
                f"run_metadata contains reserved keys: {names}"
            )

        vintage_dir = (
            self.root
            / source
            / dataset
            / f"vintage={vintage_value}"
        )
        vintage_dir.mkdir(parents=True, exist_ok=True)

        manifest_path = vintage_dir / "manifest.json"
        lock_path = vintage_dir / ".manifest.lock"
        candidate_path = (
            vintage_dir / f".observations-{run_id}.tmp.parquet"
        )
        manifest_tmp = (
            vintage_dir / f".manifest-{run_id}.tmp.json"
        )

        lock_acquired = False

        try:
            try:
                with lock_path.open("x", encoding="utf-8"):
                    pass
                lock_acquired = True
            except FileExistsError as exc:
                raise RawStoreBusyError(
                    "Raw vintage lock already exists: "
                    f"{lock_path}. Confirm that no ingestion process "
                    "is running. If the lock is orphaned, remove this "
                    "lock file manually, then retry."
                ) from exc

            existing: dict[str, Any] | None = None
            if manifest_path.exists():
                existing = _load_manifest(manifest_path)
                self._validate_existing_manifest(
                    existing,
                    source=source,
                    dataset=dataset,
                    endpoint=endpoint,
                    license_info=license_info,
                    vintage=vintage_value,
                )

                if any(
                    run.get("run_id") == run_id
                    for run in existing.get("runs", [])
                ):
                    raise RawStoreConflictError(
                        f"run_id already exists: {run_id}"
                    )

            table = pa.Table.from_pylist(
                rows,
                schema=parquet_schema,
            )
            with candidate_path.open("xb") as sink:
                pq.write_table(
                    table,
                    sink,
                    compression="zstd",
                    use_dictionary=True,
                )

            checksum = sha256_file(candidate_path)
            reused = False

            matching_file = self._find_matching_file(
                existing,
                checksum,
            )
            if matching_file is not None:
                parquet_path = vintage_dir / matching_file
                if not parquet_path.is_file():
                    raise RawStoreError(
                        "Manifest references a missing Parquet file: "
                        f"{parquet_path}"
                    )
                candidate_path.unlink()
                reused = True
            else:
                if existing is None:
                    parquet_path = vintage_dir / "observations.parquet"
                else:
                    parquet_path = (
                        vintage_dir
                        / f"observations-{run_id}.parquet"
                    )

                if parquet_path.exists():
                    raise RawStoreConflictError(
                        f"Refusing to replace {parquet_path}"
                    )

                candidate_path.rename(parquet_path)

            run_entry = {
                "run_id": run_id,
                "retrieved_at": retrieved_at_value,
                "row_count": len(rows),
                "sha256": checksum,
                "file": parquet_path.name,
                **metadata,
            }

            if existing is None:
                manifest = {
                    "schema_version": RAW_MANIFEST_SCHEMA_VERSION,
                    "source": source,
                    "dataset": dataset,
                    "vintage": vintage_value,
                    "endpoint": endpoint,
                    "license": dict(license_info),
                    "retrieved_at": retrieved_at_value,
                    "row_count": len(rows),
                    "sha256": checksum,
                    "runs": [run_entry],
                }
            else:
                manifest = existing
                manifest.setdefault("runs", []).append(run_entry)

            manifest_tmp.write_text(
                json.dumps(
                    manifest,
                    ensure_ascii=False,
                    indent=2,
                    sort_keys=True,
                )
                + "\n",
                encoding="utf-8",
            )
            os.replace(manifest_tmp, manifest_path)

            return StoredVintage(
                vintage_dir=vintage_dir,
                parquet_path=parquet_path,
                manifest_path=manifest_path,
                run_id=run_id,
                row_count=len(rows),
                sha256=checksum,
                reused_existing_file=reused,
            )
        finally:
            if lock_acquired:
                if candidate_path.exists():
                    candidate_path.unlink()
                if manifest_tmp.exists():
                    manifest_tmp.unlink()
                if lock_path.exists():
                    lock_path.unlink()

    @staticmethod
    def _find_matching_file(
        manifest: Mapping[str, Any] | None,
        checksum: str,
    ) -> str | None:
        if manifest is None:
            return None

        for run in manifest.get("runs", []):
            if run.get("sha256") == checksum:
                file_name = run.get("file")
                if isinstance(file_name, str):
                    return file_name

        return None

    @staticmethod
    def _validate_existing_manifest(
        manifest: Mapping[str, Any],
        *,
        source: str,
        dataset: str,
        endpoint: str,
        license_info: Mapping[str, str],
        vintage: str,
    ) -> None:
        expected = {
            "schema_version": RAW_MANIFEST_SCHEMA_VERSION,
            "source": source,
            "dataset": dataset,
            "vintage": vintage,
            "endpoint": endpoint,
            "license": dict(license_info),
        }

        for key, value in expected.items():
            if manifest.get(key) != value:
                raise RawStoreConflictError(
                    f"Existing manifest has incompatible {key}"
                )
