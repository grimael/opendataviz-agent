"""Phase 8: versioned snapshots, atomic publication and rollback."""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import duckdb
import pytest

import pipeline.export as export_module
from pipeline import snapshots
from pipeline.config import INDICATORS
from pipeline.load import create_schema

GDP_CODE = "NY.GDP.MKTP.CD"
GDP_SHORT = INDICATORS[GDP_CODE]["short"]


def _quality_report(
    score: float = 88.5,
    last_run: str = "2026-12-20T00:00:00+00:00",
) -> dict:
    return {
        "last_run": last_run,
        "overall_score": score,
        "dimensions": {
            "completeness": {"score": 80.0, "details": []},
            "validity": {"score": 95.0, "details": []},
            "freshness": {"score": 90.0, "details": []},
        },
        "total_records": 12,
        "non_null_records": 9,
        "countries_covered": 2,
        "indicators_checked": 1,
        "year_range": "2024-2024",
        "imputation": {
            "observed_records": 8,
            "imputed_records": 4,
            "imputed_pct": 33.3,
            "by_country": [{"iso3": "KEN", "imputed": 2}],
        },
    }


def _seed_warehouse(db_path: Path, gdp_value: float) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = duckdb.connect(str(db_path))
    try:
        create_schema(conn)
        conn.execute(
            """
            INSERT INTO dim_country (
                country_key, iso3_code, iso2_code, country_name, region
            ) VALUES
                (1, 'KEN', 'KE', 'Kenya', 'East Africa'),
                (2, 'NGA', 'NG', 'Nigeria', 'West Africa')
            """
        )
        meta = INDICATORS[GDP_CODE]
        conn.execute(
            """
            INSERT INTO dim_indicator (
                indicator_key, indicator_code, indicator_name, category, unit,
                short_name
            ) VALUES (1, ?, ?, ?, ?, ?)
            """,
            [
                GDP_CODE,
                meta["name"],
                meta["category"],
                meta["unit"],
                meta["short"],
            ],
        )
        conn.execute(
            """
            INSERT INTO dim_date (date_key, year, decade, is_recent)
            VALUES (2024, 2024, '2020s', TRUE)
            """
        )
        conn.execute(
            """
            INSERT INTO fact_indicators (
                country_key, indicator_key, date_key, value, is_imputed,
                imputation_method
            ) VALUES
                (1, 1, 2024, ?, FALSE, NULL),
                (2, 1, 2024, ?, TRUE, 'knn')
            """,
            [gdp_value, gdp_value * 2],
        )
    finally:
        conn.close()


def _publish(
    tmp_path: Path,
    monkeypatch,
    *,
    gdp_value: float = 10.0,
    score: float = 88.5,
    last_run: str = "2026-12-20T00:00:00+00:00",
    retention: int | None = None,
    tag: str = "source",
) -> dict:
    monkeypatch.setattr(
        export_module,
        "expected_published_short_names",
        lambda: {GDP_SHORT},
    )
    db_path = tmp_path / f"{tag}.duckdb"
    _seed_warehouse(db_path, gdp_value)
    snapshots_root = tmp_path / "snapshots"
    return export_module.publish_snapshot(
        _quality_report(score, last_run),
        db_path=db_path,
        export_dir=tmp_path / "export",
        snapshot_root=snapshots_root,
        retention=retention,
    )


def _read_export_bytes(export_dir: Path) -> dict[str, bytes]:
    return {
        filename: (export_dir / filename).read_bytes()
        for filename in snapshots.EXPORT_FILENAMES
    }


def test_publish_creates_complete_checksummed_manifest_and_exports(
    tmp_path,
    monkeypatch,
):
    manifest = _publish(tmp_path, monkeypatch, gdp_value=25.0, score=91.2)

    assert manifest["schema_version"] == "1"
    assert snapshots.VERSION_RE.match(manifest["version"])
    assert manifest["generated_at"]
    assert manifest["status"] == "published"
    assert manifest["error"] is None

    checksums = manifest["sha256"]
    assert snapshots.SHA256_RE.match(checksums["duckdb"])
    assert set(checksums["exports"]) == set(snapshots.EXPORT_FILENAMES)
    for filename in snapshots.EXPORT_FILENAMES:
        assert snapshots.SHA256_RE.match(checksums["exports"][filename])

    quality = manifest["quality"]
    assert quality["score"] == 91.2
    assert set(quality["dimensions"]) == {
        "completeness",
        "validity",
        "freshness",
    }
    assert quality["coverage"]["countries"] == 2
    assert quality["coverage"]["observed"] == 8
    assert quality["coverage"]["imputed"] == 4

    root = tmp_path / "snapshots"
    ref = snapshots.load_current_snapshot(root)
    assert ref is not None
    assert ref.version == manifest["version"]
    assert ref.warehouse_path.is_file()
    assert snapshots.sha256_file(ref.warehouse_path) == checksums["duckdb"]
    for filename in snapshots.EXPORT_FILENAMES:
        snapshot_export = ref.exports_dir / filename
        assert snapshot_export.is_file()
        assert snapshots.sha256_file(snapshot_export) == checksums["exports"][filename]
        assert (tmp_path / "export" / filename).read_bytes() == snapshot_export.read_bytes()

    pointer = json.loads((root / "current.json").read_text(encoding="utf-8"))
    assert pointer["schema_version"] == "1"
    assert pointer["version"] == manifest["version"]
    assert pointer["sha256"] == checksums["duckdb"]

    exported_quality = json.loads(
        (tmp_path / "export" / "quality_report.json").read_text(encoding="utf-8")
    )
    assert exported_quality["overall_score"] == 91.2
    assert "by_country" not in json.dumps(exported_quality)

    assert snapshots.validate_named_snapshot(root=root)["version"] == manifest["version"]


def test_candidate_and_failed_manifest_validation(tmp_path):
    root = tmp_path / "snapshots"
    version, generated_at = snapshots.new_snapshot_identity(root)
    builder = snapshots.SnapshotBuilder(root, version, generated_at)
    builder.warehouse_file.write_bytes(b"duckdb-placeholder")
    for filename in snapshots.EXPORT_FILENAMES:
        (builder.exports_dir / filename).write_text("{}", encoding="utf-8")
    candidate = builder.finalize_candidate(_quality_report())

    assert candidate["status"] == "candidate"
    validated = snapshots.validate_snapshot(
        builder.directory,
        allowed_statuses=frozenset({"candidate"}),
    )
    assert validated["sha256"] == candidate["sha256"]
    with pytest.raises(snapshots.SnapshotValidationError, match="status"):
        snapshots.validate_snapshot(builder.directory)

    bad = dict(candidate, schema_version="999")
    with pytest.raises(snapshots.SnapshotValidationError, match="schema_version"):
        snapshots.validate_manifest(bad, expected_version=version)
    bad = dict(candidate, sha256={"duckdb": candidate["sha256"]["duckdb"], "exports": {}})
    with pytest.raises(snapshots.SnapshotValidationError, match="six"):
        snapshots.validate_manifest(bad, expected_version=version)

    failed_dir = snapshots.record_failed_snapshot(
        root,
        "20990101T000000000000Z",
        generated_at,
        "simulated failure",
    )
    failed = snapshots.read_manifest(failed_dir)
    assert failed["status"] == "failed"
    assert failed["error"] == "simulated failure"
    snapshots.validate_manifest(failed, allowed_statuses=frozenset({"failed"}))
    with pytest.raises(snapshots.SnapshotValidationError, match="error"):
        snapshots.validate_manifest(dict(failed, error=None))


def test_corrupt_or_incomplete_snapshot_is_refused(tmp_path, monkeypatch):
    manifest = _publish(tmp_path, monkeypatch)
    root = tmp_path / "snapshots"
    version_dir = root / manifest["version"]
    original_warehouse = (version_dir / "warehouse.duckdb").read_bytes()

    with open(version_dir / "warehouse.duckdb", "ab") as handle:
        handle.write(b"corruption")
    with pytest.raises(snapshots.SnapshotValidationError, match="warehouse.duckdb"):
        snapshots.load_current_snapshot(root)

    (version_dir / "warehouse.duckdb").write_bytes(original_warehouse)
    with open(version_dir / "exports" / "rankings.json", "ab") as handle:
        handle.write(b"corruption")
    with pytest.raises(snapshots.SnapshotValidationError, match="rankings.json"):
        snapshots.load_current_snapshot(root)

    shutil.copy2(
        tmp_path / "export" / "rankings.json",
        version_dir / "exports" / "rankings.json",
    )
    (version_dir / "exports" / "projections.json").unlink()
    with pytest.raises(snapshots.SnapshotValidationError, match="incomplete"):
        snapshots.load_current_snapshot(root)


def test_failed_export_midway_leaves_old_dataset_intact(tmp_path, monkeypatch):
    first = _publish(tmp_path, monkeypatch, gdp_value=10.0, score=80.0)
    export_dir = tmp_path / "export"
    root = tmp_path / "snapshots"
    before_exports = _read_export_bytes(export_dir)
    before_pointer = (root / "current.json").read_bytes()

    def explode(*args, **kwargs):
        raise RuntimeError("simulated export crash")

    monkeypatch.setattr(export_module, "_export_rankings", explode)
    with pytest.raises(RuntimeError, match="simulated export crash"):
        _publish(
            tmp_path,
            monkeypatch,
            gdp_value=99.0,
            score=40.0,
            tag="second",
        )

    assert _read_export_bytes(export_dir) == before_exports
    assert (root / "current.json").read_bytes() == before_pointer
    ref = snapshots.load_current_snapshot(root)
    assert ref is not None
    assert ref.version == first["version"]
    assert json.loads(before_exports["summary_stats.json"])[GDP_SHORT]["avg"] == 15.0

    rows = snapshots.list_snapshots(root)
    failed = [row for row in rows if row["status"] == "failed"]
    assert len(failed) == 1
    assert "simulated export crash" in failed[0]["error"]
    assert failed[0]["error"] == "simulated export crash"
    assert not failed[0]["is_current"]
    assert not (root / failed[0]["version"] / "warehouse.duckdb").exists()


def test_failure_during_atomic_export_swap_restores_previous_state(
    tmp_path,
    monkeypatch,
):
    first = _publish(tmp_path, monkeypatch, gdp_value=10.0, score=80.0)
    export_dir = tmp_path / "export"
    root = tmp_path / "snapshots"
    before_exports = _read_export_bytes(export_dir)
    before_pointer = (root / "current.json").read_bytes()

    real_replace = os.replace
    tripped = {"value": False}

    def flaky_replace(src, dst, *args, **kwargs):
        destination = Path(dst)
        if (
            not tripped["value"]
            and destination.parent == export_dir
            and destination.name == "rankings.json"
        ):
            tripped["value"] = True
            raise OSError("simulated swap failure")
        return real_replace(src, dst, *args, **kwargs)

    monkeypatch.setattr(snapshots.os, "replace", flaky_replace)
    with pytest.raises(OSError, match="simulated swap failure"):
        _publish(
            tmp_path,
            monkeypatch,
            gdp_value=50.0,
            score=60.0,
            tag="second",
        )
    monkeypatch.setattr(snapshots.os, "replace", real_replace)

    assert tripped["value"] is True
    assert _read_export_bytes(export_dir) == before_exports
    assert (root / "current.json").read_bytes() == before_pointer
    ref = snapshots.load_current_snapshot(root)
    assert ref is not None
    assert ref.version == first["version"]

    new_versions = {
        row["version"]: row
        for row in snapshots.list_snapshots(root)
        if row["version"] != first["version"]
    }
    assert len(new_versions) == 1
    only = next(iter(new_versions.values()))
    assert only["status"] == "candidate"
    assert only["is_current"] is False


def test_rollback_switches_pointer_database_and_exports(tmp_path, monkeypatch):
    first = _publish(tmp_path, monkeypatch, gdp_value=10.0, score=80.0, tag="v1")
    second = _publish(tmp_path, monkeypatch, gdp_value=20.0, score=90.0, tag="v2")
    root = tmp_path / "snapshots"
    export_dir = tmp_path / "export"
    assert first["version"] != second["version"]

    current = snapshots.load_current_snapshot(root)
    assert current is not None and current.version == second["version"]
    conn = duckdb.connect(str(current.warehouse_path), read_only=True)
    try:
        assert conn.execute(
            "SELECT value FROM fact_indicators WHERE country_key = 1"
        ).fetchone()[0] == 20.0
    finally:
        conn.close()

    rolled = snapshots.rollback_snapshot(
        first["version"],
        root=root,
        export_dir=export_dir,
    )
    assert rolled["version"] == first["version"]
    assert rolled["status"] == "published"
    assert rolled["sha256"] == first["sha256"]

    pointer = json.loads((root / "current.json").read_text(encoding="utf-8"))
    assert pointer["version"] == first["version"]
    assert pointer["sha256"] == first["sha256"]["duckdb"]

    current = snapshots.load_current_snapshot(root)
    assert current is not None and current.version == first["version"]
    conn = duckdb.connect(str(current.warehouse_path), read_only=True)
    try:
        assert conn.execute(
            "SELECT value FROM fact_indicators WHERE country_key = 1"
        ).fetchone()[0] == 10.0
    finally:
        conn.close()

    exported_quality = json.loads(
        (export_dir / "quality_report.json").read_text(encoding="utf-8")
    )
    assert exported_quality["overall_score"] == 80.0
    exported_summary = json.loads(
        (export_dir / "summary_stats.json").read_text(encoding="utf-8")
    )
    assert exported_summary[GDP_SHORT]["avg"] == 15.0
    # The newer snapshot stays stored so a later rollback forward is possible.
    assert (root / second["version"] / "manifest.json").is_file()


def test_rollback_refuses_corrupt_incomplete_failed_and_unknown_snapshots(
    tmp_path,
    monkeypatch,
):
    first = _publish(tmp_path, monkeypatch, gdp_value=10.0, score=80.0, tag="v1")
    second = _publish(tmp_path, monkeypatch, gdp_value=20.0, score=90.0, tag="v2")
    root = tmp_path / "snapshots"
    export_dir = tmp_path / "export"
    before_exports = _read_export_bytes(export_dir)
    before_pointer = (root / "current.json").read_bytes()

    first_dir = root / first["version"]
    saved = (first_dir / "exports" / "rankings.json").read_bytes()
    with open(first_dir / "exports" / "rankings.json", "ab") as handle:
        handle.write(b"corrupted")
    with pytest.raises(snapshots.SnapshotValidationError, match="rankings.json"):
        snapshots.rollback_snapshot(first["version"], root=root, export_dir=export_dir)
    assert (root / "current.json").read_bytes() == before_pointer
    assert _read_export_bytes(export_dir) == before_exports

    (first_dir / "exports" / "rankings.json").unlink()
    with pytest.raises(snapshots.SnapshotValidationError, match="incomplete"):
        snapshots.rollback_snapshot(first["version"], root=root, export_dir=export_dir)
    (first_dir / "exports" / "rankings.json").write_bytes(saved)
    assert snapshots.load_current_snapshot(root).version == second["version"]

    failed_version = "20990101T000000000000Z"
    snapshots.record_failed_snapshot(
        root,
        failed_version,
        "2099-01-01T00:00:00+00:00",
        "failed build",
    )
    with pytest.raises(snapshots.SnapshotValidationError, match="status"):
        snapshots.rollback_snapshot(failed_version, root=root, export_dir=export_dir)

    with pytest.raises(snapshots.SnapshotError, match="not found"):
        snapshots.rollback_snapshot(
            "20990101T000001000000Z",
            root=root,
            export_dir=export_dir,
        )
    with pytest.raises(snapshots.SnapshotValidationError, match="Invalid snapshot version"):
        snapshots.rollback_snapshot("../escape", root=root, export_dir=export_dir)

    assert (root / "current.json").read_bytes() == before_pointer
    assert _read_export_bytes(export_dir) == before_exports


def test_retention_keeps_last_published_snapshots(tmp_path, monkeypatch):
    versions = []
    for index in range(4):
        manifest = _publish(
            tmp_path,
            monkeypatch,
            gdp_value=10.0 + index,
            score=70.0 + index,
            retention=2,
            tag=f"v{index}",
        )
        versions.append(manifest["version"])

    root = tmp_path / "snapshots"
    remaining = sorted(
        child.name
        for child in root.iterdir()
        if child.is_dir() and snapshots.VERSION_RE.match(child.name)
    )
    assert remaining == versions[-2:]
    current = snapshots.load_current_snapshot(root)
    assert current is not None and current.version == versions[-1]

    rolled = snapshots.rollback_snapshot(
        versions[-2],
        root=root,
        export_dir=tmp_path / "export",
    )
    assert rolled["version"] == versions[-2]


def test_retention_configuration_and_zero_means_unlimited(tmp_path, monkeypatch):
    monkeypatch.setenv("SNAPSHOT_RETENTION", "3")
    assert snapshots.get_snapshot_retention() == 3
    monkeypatch.setenv("SNAPSHOT_RETENTION", "not-an-int")
    with pytest.raises(snapshots.SnapshotError, match="integer"):
        snapshots.get_snapshot_retention()

    monkeypatch.setenv("SNAPSHOT_RETENTION", "0")
    for index in range(3):
        _publish(
            tmp_path,
            monkeypatch,
            gdp_value=10.0 + index,
            score=80.0,
            tag=f"u{index}",
        )
    root = tmp_path / "snapshots"
    assert len(snapshots.list_snapshots(root)) == 3


def test_snapshot_cli_lists_validates_and_rolls_back(
    tmp_path,
    monkeypatch,
    capsys,
):
    first = _publish(tmp_path, monkeypatch, gdp_value=10.0, score=80.0, tag="v1")
    second = _publish(tmp_path, monkeypatch, gdp_value=20.0, score=90.0, tag="v2")
    root = tmp_path / "snapshots"
    monkeypatch.setenv("SNAPSHOT_DIR", str(root))
    monkeypatch.setattr(snapshots, "DASHBOARD_DATA_DIR", tmp_path / "export")

    assert snapshots.cli(["validate"]) == 0
    assert f"OK {second['version']} published" in capsys.readouterr().out
    assert snapshots.cli(["list"]) == 0
    listing = capsys.readouterr().out
    assert second["version"] in listing
    assert first["version"] in listing

    assert snapshots.cli(["rollback", first["version"]]) == 0
    assert f"Rolled back to snapshot {first['version']}" in capsys.readouterr().out
    assert snapshots.cli(["rollback", "20990101T000000000000Z"]) == 1
    assert "Rollback refused" in capsys.readouterr().err


# --- API integration -------------------------------------------------------


def _api_modules():
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    import api.db as api_db
    from api.main import app

    return TestClient, api_db, app


def test_health_and_meta_expose_snapshot_and_invalidate_cache(
    tmp_path,
    monkeypatch,
):
    TestClient, api_db, app = _api_modules()
    first = _publish(tmp_path, monkeypatch, gdp_value=10.0, score=80.0, tag="v1")
    second = _publish(tmp_path, monkeypatch, gdp_value=20.0, score=90.5, tag="v2")
    root = tmp_path / "snapshots"
    monkeypatch.setenv("SNAPSHOT_DIR", str(root))
    api_db.clear_snapshot_cache()
    try:
        with TestClient(app) as client:
            health = client.get("/health")
            assert health.status_code == 200
            body = health.json()
            assert body["snapshot"] == {
                "version": second["version"],
                "generated_at": second["generated_at"],
                "checksum": second["sha256"]["duckdb"][:12],
                "status": "published",
            }
            assert body["last_quality_score"] == 90.5
            assert body["last_quality_run"] == "2026-12-20T00:00:00+00:00"
            assert body["total_facts"] == 2

            meta = client.get("/v1/meta")
            assert meta.status_code == 200
            assert meta.json()["snapshot"] == body["snapshot"]

            # Warm cache: repeated requests for the same version do not
            # re-hash the warehouse.
            calls = {"count": 0}
            real_sha = snapshots.sha256_file

            def counting_sha(path):
                calls["count"] += 1
                return real_sha(path)

            monkeypatch.setattr(snapshots, "sha256_file", counting_sha)
            assert client.get("/health").status_code == 200
            assert client.get("/v1/meta").status_code == 200
            assert calls["count"] == 0

            # Rollback changes the pointer version and invalidates the cache.
            snapshots.rollback_snapshot(
                first["version"],
                root=root,
                export_dir=tmp_path / "export",
            )
            health = client.get("/health")
            assert health.status_code == 200
            body = health.json()
            assert body["snapshot"]["version"] == first["version"]
            assert body["snapshot"]["checksum"] == first["sha256"]["duckdb"][:12]
            assert body["last_quality_score"] == 80.0
            assert calls["count"] > 0

            meta = client.get("/v1/meta")
            assert meta.status_code == 200
            assert meta.json()["snapshot"]["version"] == first["version"]
    finally:
        api_db.clear_snapshot_cache()


def test_health_and_meta_refuse_corrupt_current_snapshot(tmp_path, monkeypatch):
    TestClient, api_db, app = _api_modules()
    manifest = _publish(tmp_path, monkeypatch)
    root = tmp_path / "snapshots"
    monkeypatch.setenv("SNAPSHOT_DIR", str(root))
    api_db.clear_snapshot_cache()
    version_dir = root / manifest["version"]
    with open(version_dir / "exports" / "rankings.json", "ab") as handle:
        handle.write(b"corrupted")
    try:
        with TestClient(app) as client:
            health = client.get("/health")
            assert health.status_code == 503
            assert "integrity" in health.json()["detail"]
            meta = client.get("/v1/meta")
            assert meta.status_code == 503
            assert "integrity" in meta.json()["detail"]
    finally:
        api_db.clear_snapshot_cache()


def test_api_without_snapshot_pointer_uses_legacy_warehouse(tmp_path, monkeypatch):
    TestClient, api_db, app = _api_modules()
    monkeypatch.setenv("SNAPSHOT_DIR", str(tmp_path / "no-snapshots"))
    db_path = tmp_path / "legacy.duckdb"
    _seed_warehouse(db_path, 12.0)
    monkeypatch.setattr(api_db, "DB_PATH", db_path)
    api_db.clear_snapshot_cache()
    try:
        with TestClient(app) as client:
            health = client.get("/health")
            assert health.status_code == 200
            body = health.json()
            assert body["snapshot"] is None
            assert body["total_facts"] == 2
            meta = client.get("/v1/meta")
            assert meta.status_code == 200
            assert meta.json()["snapshot"] is None
    finally:
        api_db.clear_snapshot_cache()
