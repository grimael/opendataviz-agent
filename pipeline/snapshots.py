"""Versioned DuckDB + JSON snapshots with atomic publication and rollback.

A snapshot is an immutable directory ``<root>/<version>/`` containing:

* ``manifest.json`` - schema version, version, generation timestamp, status
  (``candidate`` / ``published`` / ``failed``), SHA-256 checksums of the
  warehouse and the six dashboard exports, and compact quality metadata;
* ``warehouse.duckdb`` - the exact DuckDB file used for the exports;
* ``exports/`` - the six dashboard JSON files (five data files plus
  ``quality_report.json``).

``<root>/current.json`` is the single commit point. Publication first stages
and checksums a candidate directory, copies the six JSON files to the target
export directory with per-file atomic replaces (restoring the old files on
failure), then atomically replaces the pointer. Readers therefore only ever
resolve a complete, checksum-verified published snapshot.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import sys
import tempfile
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Mapping

from .config import DASHBOARD_DATA_DIR, PROJECT_ROOT

logger = logging.getLogger(__name__)

MANIFEST_SCHEMA_VERSION = "1"
POINTER_SCHEMA_VERSION = "1"
DEFAULT_SNAPSHOT_RETENTION = 5
VERSION_RE = re.compile(r"^\d{8}T\d{12}Z$")
SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
VALID_STATUSES = frozenset({"candidate", "published", "failed"})
EXPORT_FILENAMES = (
    "indicators.json",
    "country_profiles.json",
    "rankings.json",
    "summary_stats.json",
    "projections.json",
    "quality_report.json",
)


class SnapshotError(RuntimeError):
    """Base error for invalid, incomplete or corrupt snapshots."""


class SnapshotValidationError(SnapshotError):
    """Raised when a manifest, pointer or snapshot fails validation."""


def get_snapshot_root() -> Path:
    """Return the snapshot root, configurable with ``SNAPSHOT_DIR``."""
    configured = os.getenv("SNAPSHOT_DIR")
    if configured:
        return Path(configured)
    return PROJECT_ROOT / "data" / "snapshots"


def get_snapshot_retention() -> int:
    """Return how many published snapshots to keep (0 = unlimited)."""
    raw = os.getenv("SNAPSHOT_RETENTION", str(DEFAULT_SNAPSHOT_RETENTION))
    try:
        retention = int(raw)
    except ValueError as exc:
        raise SnapshotError(
            f"SNAPSHOT_RETENTION must be an integer, got {raw!r}"
        ) from exc
    if retention < 0:
        raise SnapshotError("SNAPSHOT_RETENTION must be >= 0")
    return retention


def _utc_now(now: datetime | None = None) -> datetime:
    if now is None:
        return datetime.now(timezone.utc)
    if now.tzinfo is None:
        return now.replace(tzinfo=timezone.utc)
    return now.astimezone(timezone.utc)


def format_version(moment: datetime) -> str:
    """Format a UTC timestamp as a sortable snapshot version."""
    return moment.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")


def new_snapshot_identity(
    root: Path | None = None,
    now: datetime | None = None,
) -> tuple[str, str]:
    """Return a fresh ``(version, generated_at)`` pair."""
    root = Path(root) if root is not None else get_snapshot_root()
    moment = _utc_now(now)
    if root.exists():
        while (root / format_version(moment)).exists():
            moment += timedelta(microseconds=1)
    return format_version(moment), moment.isoformat()


def sha256_file(path: Path) -> str:
    """Return the lowercase SHA-256 hex digest of a file."""
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _atomic_write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.parent / f".{path.name}.{uuid.uuid4().hex}.tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2, ensure_ascii=False)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            tmp.unlink()


def quality_metadata_from_report(report: Mapping[str, Any] | None) -> dict[str, Any]:
    """Extract compact quality metadata (score, dimensions, coverage)."""
    report = report or {}
    dimensions = report.get("dimensions") or {}
    imputation = report.get("imputation") or {}
    return {
        "score": report.get("overall_score"),
        "last_run": report.get("last_run"),
        "dimensions": {
            name: {"score": data.get("score")}
            for name, data in dimensions.items()
            if isinstance(data, Mapping)
        },
        "coverage": {
            "observations": report.get("total_records"),
            "non_null": report.get("non_null_records"),
            "countries": report.get("countries_covered"),
            "indicators": report.get("indicators_checked"),
            "observed": imputation.get("observed_records"),
            "imputed": imputation.get("imputed_records"),
            "imputed_pct": imputation.get("imputed_pct"),
        },
    }


def build_manifest(
    *,
    version: str,
    generated_at: str,
    status: str,
    warehouse_sha256: str | None,
    export_checksums: Mapping[str, str] | None,
    quality: Mapping[str, Any] | None,
    error: str | None = None,
) -> dict[str, Any]:
    """Build a manifest document without touching the filesystem."""
    manifest: dict[str, Any] = {
        "schema_version": MANIFEST_SCHEMA_VERSION,
        "version": version,
        "generated_at": generated_at,
        "status": status,
        "sha256": (
            {
                "duckdb": warehouse_sha256,
                "exports": dict(sorted((export_checksums or {}).items())),
            }
            if status in {"candidate", "published"} and warehouse_sha256
            else None
        ),
        "quality": (
            dict(quality)
            if quality is not None
            else None
        ),
        "error": error,
    }
    validate_manifest(manifest, expected_version=version, allowed_statuses={status})
    return manifest


def validate_manifest(
    manifest: Any,
    *,
    expected_version: str | None = None,
    allowed_statuses: set[str] | frozenset[str] | None = None,
) -> dict[str, Any]:
    """Validate the structure of a snapshot manifest."""
    if not isinstance(manifest, dict):
        raise SnapshotValidationError("Manifest must be a JSON object")
    if manifest.get("schema_version") != MANIFEST_SCHEMA_VERSION:
        raise SnapshotValidationError(
            f"Unsupported manifest schema_version: {manifest.get('schema_version')!r}"
        )
    version = manifest.get("version")
    if not isinstance(version, str) or not VERSION_RE.match(version):
        raise SnapshotValidationError(f"Invalid snapshot version: {version!r}")
    if expected_version is not None and version != expected_version:
        raise SnapshotValidationError(
            f"Manifest version {version!r} does not match expected {expected_version!r}"
        )
    generated_at = manifest.get("generated_at")
    if not isinstance(generated_at, str) or not generated_at:
        raise SnapshotValidationError("Manifest is missing generated_at")
    status = manifest.get("status")
    if status not in VALID_STATUSES:
        raise SnapshotValidationError(f"Invalid snapshot status: {status!r}")
    if allowed_statuses is not None and status not in allowed_statuses:
        allowed = ", ".join(sorted(allowed_statuses))
        raise SnapshotValidationError(
            f"Snapshot {version} has status {status!r}, expected one of: {allowed}"
        )
    if status == "failed":
        if not isinstance(manifest.get("error"), str) or not manifest.get("error"):
            raise SnapshotValidationError("Failed snapshot must record an error")
        return manifest
    checksums = manifest.get("sha256")
    if not isinstance(checksums, dict):
        raise SnapshotValidationError("Manifest is missing sha256 checksums")
    duckdb_sha = checksums.get("duckdb")
    if not isinstance(duckdb_sha, str) or not SHA256_RE.match(duckdb_sha):
        raise SnapshotValidationError("Manifest has an invalid warehouse checksum")
    exports = checksums.get("exports")
    if not isinstance(exports, dict) or set(exports) != set(EXPORT_FILENAMES):
        raise SnapshotValidationError(
            "Manifest must list checksums for exactly the six published exports"
        )
    for filename in EXPORT_FILENAMES:
        value = exports.get(filename)
        if not isinstance(value, str) or not SHA256_RE.match(value):
            raise SnapshotValidationError(
                f"Manifest has an invalid checksum for {filename}"
            )
    quality = manifest.get("quality")
    if not isinstance(quality, dict):
        raise SnapshotValidationError("Manifest is missing quality metadata")
    if "score" not in quality or not isinstance(quality.get("dimensions"), dict):
        raise SnapshotValidationError("Manifest quality metadata is incomplete")
    if not isinstance(quality.get("coverage"), dict):
        raise SnapshotValidationError("Manifest quality coverage is incomplete")
    return manifest


@dataclass(frozen=True)
class SnapshotRef:
    """A validated snapshot resolved from disk."""

    version: str
    root: Path
    directory: Path
    manifest: dict[str, Any]

    @property
    def warehouse_path(self) -> Path:
        return self.directory / "warehouse.duckdb"

    @property
    def exports_dir(self) -> Path:
        return self.directory / "exports"


def public_snapshot_info(ref: SnapshotRef | None) -> dict[str, Any] | None:
    """Return the compact snapshot descriptor exposed by the API."""
    if ref is None:
        return None
    manifest = ref.manifest
    return {
        "version": manifest["version"],
        "generated_at": manifest["generated_at"],
        "checksum": manifest["sha256"]["duckdb"][:12],
        "status": manifest["status"],
    }


class SnapshotBuilder:
    """Build a candidate snapshot in a hidden staging directory."""

    def __init__(self, root: Path, version: str, generated_at: str):
        if not VERSION_RE.match(version):
            raise SnapshotValidationError(f"Invalid snapshot version: {version!r}")
        self.root = Path(root)
        self.version = version
        self.generated_at = generated_at
        self.root.mkdir(parents=True, exist_ok=True)
        self.staging_dir = self.root / f".staging-{version}-{uuid.uuid4().hex}"
        (self.staging_dir / "exports").mkdir(parents=True)
        self.finalized = False
        self.aborted = False
        self.directory = self.root / version

    @property
    def exports_dir(self) -> Path:
        return self.staging_dir / "exports"

    @property
    def warehouse_file(self) -> Path:
        return self.staging_dir / "warehouse.duckdb"

    def finalize_candidate(self, quality_report: Mapping[str, Any] | None) -> dict[str, Any]:
        """Checksum staged files, write a candidate manifest and rename into place."""
        if self.aborted:
            raise SnapshotError("Snapshot builder was already aborted")
        if self.finalized:
            raise SnapshotError("Snapshot builder was already finalized")
        if self.directory.exists():
            raise SnapshotError(f"Snapshot {self.version} already exists")
        if not self.warehouse_file.is_file() or self.warehouse_file.stat().st_size == 0:
            raise SnapshotValidationError("Staged warehouse file is missing or empty")
        missing = [
            filename
            for filename in EXPORT_FILENAMES
            if not (self.exports_dir / filename).is_file()
        ]
        if missing:
            raise SnapshotValidationError(
                f"Staged snapshot is incomplete; missing: {', '.join(missing)}"
            )
        manifest = build_manifest(
            version=self.version,
            generated_at=self.generated_at,
            status="candidate",
            warehouse_sha256=sha256_file(self.warehouse_file),
            export_checksums={
                filename: sha256_file(self.exports_dir / filename)
                for filename in EXPORT_FILENAMES
            },
            quality=quality_metadata_from_report(quality_report),
        )
        _atomic_write_json(self.staging_dir / "manifest.json", manifest)
        os.replace(self.staging_dir, self.directory)
        self.finalized = True
        return manifest

    def abort(
        self,
        error: BaseException | str,
        quality_report: Mapping[str, Any] | None = None,
    ) -> Path:
        """Discard the staging directory and record a failed snapshot."""
        if self.finalized:
            raise SnapshotError("Cannot abort a finalized snapshot builder")
        self.aborted = True
        shutil.rmtree(self.staging_dir, ignore_errors=True)
        message = str(error) or error.__class__.__name__
        return record_failed_snapshot(
            self.root,
            self.version,
            self.generated_at,
            message,
            quality_report=quality_report,
        )


def record_failed_snapshot(
    root: Path,
    version: str,
    generated_at: str,
    error: str,
    quality_report: Mapping[str, Any] | None = None,
) -> Path:
    """Persist a failed manifest so failed publications remain auditable."""
    if not VERSION_RE.match(version):
        raise SnapshotValidationError(f"Invalid snapshot version: {version!r}")
    root = Path(root)
    directory = root / version
    if (directory / "manifest.json").exists():
        raise SnapshotError(
            f"Snapshot {version} already has a manifest; refusing to overwrite it"
        )
    directory.mkdir(parents=True, exist_ok=True)
    manifest = build_manifest(
        version=version,
        generated_at=generated_at,
        status="failed",
        warehouse_sha256=None,
        export_checksums=None,
        quality=(
            quality_metadata_from_report(quality_report)
            if quality_report is not None
            else None
        ),
        error=error,
    )
    _atomic_write_json(directory / "manifest.json", manifest)
    return directory


def read_manifest(version_dir: Path) -> dict[str, Any]:
    path = Path(version_dir) / "manifest.json"
    if not path.is_file():
        raise SnapshotValidationError(f"Snapshot manifest not found: {path}")
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SnapshotValidationError(
            f"Snapshot manifest is unreadable: {path}"
        ) from exc
    return manifest


def validate_snapshot(
    version_dir: Path,
    *,
    allowed_statuses: set[str] | frozenset[str] = frozenset({"published"}),
    verify_checksums: bool = True,
) -> dict[str, Any]:
    """Validate manifest, required files and checksums for a snapshot dir."""
    version_dir = Path(version_dir)
    manifest = validate_manifest(
        read_manifest(version_dir),
        expected_version=version_dir.name,
        allowed_statuses=allowed_statuses,
    )
    if manifest["status"] == "failed":
        return manifest

    warehouse = version_dir / "warehouse.duckdb"
    if not warehouse.is_file() or warehouse.stat().st_size == 0:
        raise SnapshotValidationError(
            f"Snapshot {version_dir.name} is incomplete: warehouse.duckdb missing"
        )
    exports_dir = version_dir / "exports"
    missing = []
    for filename in EXPORT_FILENAMES:
        path = exports_dir / filename
        if not path.is_file() or path.stat().st_size == 0:
            missing.append(filename)
    if missing:
        raise SnapshotValidationError(
            f"Snapshot {version_dir.name} is incomplete; missing exports: "
            f"{', '.join(missing)}"
        )
    if verify_checksums:
        checksums = manifest["sha256"]
        if sha256_file(warehouse) != checksums["duckdb"]:
            raise SnapshotValidationError(
                f"Snapshot {version_dir.name} failed checksum validation: warehouse.duckdb"
            )
        for filename in EXPORT_FILENAMES:
            actual = sha256_file(exports_dir / filename)
            if actual != checksums["exports"][filename]:
                raise SnapshotValidationError(
                    f"Snapshot {version_dir.name} failed checksum validation: {filename}"
                )
    return manifest


def read_pointer(root: Path | None = None) -> dict[str, Any] | None:
    """Read and structurally validate ``current.json`` (no snapshot checks)."""
    root = Path(root) if root is not None else get_snapshot_root()
    path = root / "current.json"
    if not path.exists():
        return None
    try:
        pointer = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise SnapshotValidationError(f"Current snapshot pointer is unreadable: {path}") from exc
    if not isinstance(pointer, dict):
        raise SnapshotValidationError("Current snapshot pointer must be a JSON object")
    if pointer.get("schema_version") != POINTER_SCHEMA_VERSION:
        raise SnapshotValidationError(
            f"Unsupported pointer schema_version: {pointer.get('schema_version')!r}"
        )
    version = pointer.get("version")
    if not isinstance(version, str) or not VERSION_RE.match(version):
        raise SnapshotValidationError(f"Invalid pointer version: {version!r}")
    pointer_sha = pointer.get("sha256")
    if pointer_sha is not None and (
        not isinstance(pointer_sha, str) or not SHA256_RE.match(pointer_sha)
    ):
        raise SnapshotValidationError("Pointer has an invalid checksum")
    return pointer


def load_snapshot(
    root: Path,
    version: str,
    *,
    allowed_statuses: set[str] | frozenset[str] = frozenset({"published"}),
    pointer_sha: str | None = None,
) -> SnapshotRef:
    """Load and fully validate one snapshot from a root."""
    if not VERSION_RE.match(version):
        raise SnapshotValidationError(f"Invalid snapshot version: {version!r}")
    root = Path(root)
    directory = root / version
    if not directory.is_dir():
        raise SnapshotError(f"Snapshot not found: {version}")
    manifest = validate_snapshot(directory, allowed_statuses=allowed_statuses)
    if pointer_sha is not None and manifest["sha256"]["duckdb"] != pointer_sha:
        raise SnapshotValidationError(
            f"Snapshot {version} checksum does not match the current pointer"
        )
    return SnapshotRef(
        version=version,
        root=root,
        directory=directory,
        manifest=manifest,
    )


def load_current_snapshot(root: Path | None = None) -> SnapshotRef | None:
    """Resolve and validate the published snapshot, or None if never published."""
    root = Path(root) if root is not None else get_snapshot_root()
    pointer = read_pointer(root)
    if pointer is None:
        return None
    return load_snapshot(
        root,
        pointer["version"],
        allowed_statuses=frozenset({"published"}),
        pointer_sha=pointer.get("sha256"),
    )


def _publish_commit(
    root: Path,
    version: str,
    export_dir: Path,
    *,
    mark_published: bool,
    retention: int | None,
) -> dict[str, Any]:
    """Commit a candidate (publish) or an existing snapshot (rollback)."""
    root = Path(root)
    export_dir = Path(export_dir)
    version_dir = root / version
    if mark_published:
        manifest = validate_snapshot(
            version_dir,
            allowed_statuses=frozenset({"candidate"}),
        )
    else:
        manifest = validate_snapshot(
            version_dir,
            allowed_statuses=frozenset({"published"}),
        )

    if export_dir.resolve() == (version_dir / "exports").resolve():
        raise SnapshotError("Export directory must not be the snapshot exports directory")

    effective_retention = get_snapshot_retention() if retention is None else retention
    if effective_retention < 0:
        raise SnapshotError("SNAPSHOT_RETENTION must be >= 0")

    # Validate any existing pointer before touching live exports.
    read_pointer(root)

    published_manifest = dict(manifest)
    if mark_published:
        published_manifest["status"] = "published"
        published_manifest["error"] = None
    pointer = {
        "schema_version": POINTER_SCHEMA_VERSION,
        "version": version,
        "published_at": _utc_now().isoformat(),
        "sha256": manifest["sha256"]["duckdb"],
    }

    export_dir.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix=".odv-publish-", dir=export_dir))
    backup = Path(tempfile.mkdtemp(prefix=".odv-backup-", dir=export_dir))
    pointer_tmp = root / f".current-{uuid.uuid4().hex}.tmp"
    replaced: list[str] = []
    manifest_changed = False
    pointer_switched = False
    try:
        source_exports = version_dir / "exports"
        for filename in EXPORT_FILENAMES:
            shutil.copy2(source_exports / filename, stage / filename)
        for filename in EXPORT_FILENAMES:
            destination = export_dir / filename
            if destination.exists():
                shutil.copy2(destination, backup / filename)

        if mark_published:
            _atomic_write_json(version_dir / "manifest.json", published_manifest)
            manifest_changed = True

        for filename in EXPORT_FILENAMES:
            os.replace(stage / filename, export_dir / filename)
            replaced.append(filename)

        _atomic_write_json(pointer_tmp, pointer)
        os.replace(pointer_tmp, root / "current.json")
        pointer_switched = True
    except Exception:
        for filename in replaced:
            destination = export_dir / filename
            original = backup / filename
            if original.exists():
                restore_tmp = stage / f".restore-{filename}"
                shutil.copy2(original, restore_tmp)
                try:
                    os.replace(restore_tmp, destination)
                except OSError:
                    logger.exception("Failed to restore %s after publication error", filename)
            else:
                try:
                    destination.unlink(missing_ok=True)
                except OSError:
                    logger.exception("Failed to remove %s after publication error", filename)
        if manifest_changed and not pointer_switched:
            try:
                _atomic_write_json(version_dir / "manifest.json", manifest)
            except OSError:
                logger.exception("Failed to revert manifest status for %s", version)
        raise
    finally:
        if pointer_tmp.exists():
            pointer_tmp.unlink(missing_ok=True)
        shutil.rmtree(stage, ignore_errors=True)
        shutil.rmtree(backup, ignore_errors=True)

    try:
        enforce_retention(root, effective_retention, keep_versions={version})
    except OSError:
        logger.exception("Snapshot retention cleanup failed for %s", version)
    return published_manifest


def publish_snapshot_candidate(
    root: Path,
    version: str,
    export_dir: Path,
    *,
    retention: int | None = None,
) -> dict[str, Any]:
    """Atomically publish a validated candidate snapshot as current."""
    return _publish_commit(
        Path(root),
        version,
        Path(export_dir),
        mark_published=True,
        retention=retention,
    )


def rollback_snapshot(
    version: str,
    *,
    root: Path | None = None,
    export_dir: Path | None = None,
) -> dict[str, Any]:
    """Switch the current pointer back to a validated published snapshot."""
    if not isinstance(version, str) or not VERSION_RE.match(version):
        raise SnapshotValidationError(f"Invalid snapshot version: {version!r}")
    root = Path(root) if root is not None else get_snapshot_root()
    export_dir = Path(export_dir) if export_dir is not None else Path(DASHBOARD_DATA_DIR)
    pointer = read_pointer(root)
    if pointer is None:
        raise SnapshotError("No current snapshot pointer exists; nothing to roll back")
    return _publish_commit(
        root,
        version,
        export_dir,
        mark_published=False,
        retention=None,
    )


def enforce_retention(
    root: Path,
    retention: int,
    *,
    keep_versions: set[str] | None = None,
) -> list[str]:
    """Keep the newest N published snapshots plus the current/kept ones.

    ``retention == 0`` disables deletion. Candidate and failed directories are
    removed once a valid snapshot is published.
    """
    root = Path(root)
    if retention < 0:
        raise SnapshotError("SNAPSHOT_RETENTION must be >= 0")
    if retention == 0 or not root.is_dir():
        return []
    keep = set(keep_versions or ())
    pointer = read_pointer(root)
    current_version = pointer["version"] if pointer else None
    if current_version:
        keep.add(current_version)

    published: list[tuple[str, Path]] = []
    removable: list[Path] = []
    for child in root.iterdir():
        if not child.is_dir() or not VERSION_RE.match(child.name):
            continue
        try:
            manifest = read_manifest(child)
        except SnapshotValidationError:
            removable.append(child)
            continue
        if manifest.get("status") == "published":
            published.append((str(manifest.get("generated_at") or child.name), child))
        else:
            removable.append(child)

    published.sort(key=lambda item: (item[0], item[1].name), reverse=True)
    for _, child in published[retention:]:
        if child.name not in keep:
            removable.append(child)

    removed: list[str] = []
    for child in removable:
        if child.name in keep:
            continue
        shutil.rmtree(child, ignore_errors=True)
        removed.append(child.name)
    return removed


def list_snapshots(root: Path | None = None) -> list[dict[str, Any]]:
    """List snapshot directories with manifest status and current marker."""
    root = Path(root) if root is not None else get_snapshot_root()
    if not root.is_dir():
        return []
    try:
        pointer = read_pointer(root)
    except SnapshotValidationError:
        pointer = None
    current_version = pointer["version"] if pointer else None
    rows: list[dict[str, Any]] = []
    for child in root.iterdir():
        if not child.is_dir() or not VERSION_RE.match(child.name):
            continue
        try:
            manifest = read_manifest(child)
            row = {
                "version": child.name,
                "status": manifest.get("status", "invalid"),
                "generated_at": manifest.get("generated_at"),
                "quality_score": (
                    (manifest.get("quality") or {}).get("score")
                    if isinstance(manifest.get("quality"), dict)
                    else None
                ),
                "error": manifest.get("error"),
                "is_current": child.name == current_version,
            }
        except SnapshotValidationError as exc:
            row = {
                "version": child.name,
                "status": "invalid",
                "generated_at": None,
                "quality_score": None,
                "error": str(exc),
                "is_current": child.name == current_version,
            }
        rows.append(row)
    rows.sort(key=lambda row: row["version"], reverse=True)
    return rows


def validate_named_snapshot(
    version: str | None = None,
    *,
    root: Path | None = None,
) -> dict[str, Any]:
    """Validate a named snapshot, or the current one when version is None."""
    root = Path(root) if root is not None else get_snapshot_root()
    if version is None:
        pointer = read_pointer(root)
        if pointer is None:
            raise SnapshotError("No current snapshot pointer exists")
        version = pointer["version"]
        pointer_sha = pointer.get("sha256")
    else:
        pointer_sha = None
    ref = load_snapshot(root, version, pointer_sha=pointer_sha)
    return ref.manifest


def cli(argv: list[str] | None = None) -> int:
    """Small CLI: list, validate [version], rollback <version>."""
    args = list(sys.argv[1:] if argv is None else argv)
    if not args or args[0] in {"list", "ls"}:
        rows = list_snapshots()
        if not rows:
            print("No snapshots found.")
            return 0
        for row in rows:
            marker = "*" if row["is_current"] else " "
            score = row["quality_score"]
            score_text = f" quality={score}" if score is not None else ""
            error = f" error={row['error']}" if row.get("error") else ""
            print(
                f"{marker} {row['version']} {row['status']} "
                f"{row.get('generated_at') or '-'}{score_text}{error}"
            )
        return 0
    if args[0] == "validate":
        version = args[1] if len(args) > 1 else None
        manifest = validate_named_snapshot(version)
        print(f"OK {manifest['version']} {manifest['status']}")
        return 0
    if args[0] == "rollback":
        if len(args) < 2:
            print("Usage: python -m pipeline.snapshots rollback <version>", file=sys.stderr)
            return 2
        try:
            manifest = rollback_snapshot(args[1])
        except SnapshotError as exc:
            print(f"Rollback refused: {exc}", file=sys.stderr)
            return 1
        print(f"Rolled back to snapshot {manifest['version']}")
        return 0
    print(
        "Usage: python -m pipeline.snapshots [list|validate [version]|rollback <version>]",
        file=sys.stderr,
    )
    return 2


if __name__ == "__main__":
    sys.exit(cli())
