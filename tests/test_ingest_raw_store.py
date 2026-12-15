"""Tests for immutable raw Parquet vintages."""

import hashlib
import json
from datetime import UTC, datetime

import pyarrow.parquet as pq
import pytest

from ingest.raw_store import (
    RawStore,
    RawStoreBusyError,
    RawStoreConflictError,
)


def _checksum(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _write(
    store,
    rows,
    *,
    run_id,
    retrieved_at,
):
    return store.write_vintage(
        rows,
        source="worldbank",
        dataset="wdi",
        endpoint="https://example.test/wdi/{indicator}",
        license_info={
            "name": "CC BY 4.0",
            "url": "https://example.test/license",
        },
        vintage="2026-11-28",
        retrieved_at=retrieved_at,
        run_id=run_id,
        run_metadata={
            "start_year": 2020,
            "end_year": 2021,
        },
    )


def test_raw_store_writes_manifest_and_checksum(tmp_path):
    store = RawStore(tmp_path)
    rows = [
        {
            "country_iso3": "KEN",
            "indicator_code": "SP.POP.TOTL",
            "year": 2020,
            "value": 53_000_000.0,
        },
        {
            "country_iso3": "NGA",
            "indicator_code": "SP.POP.TOTL",
            "year": 2020,
            "value": 208_000_000.0,
        },
    ]

    result = _write(
        store,
        rows,
        run_id="run-001",
        retrieved_at=datetime(
            2026,
            11,
            28,
            12,
            0,
            tzinfo=UTC,
        ),
    )

    assert result.parquet_path.name == "observations.parquet"
    assert result.row_count == 2
    assert result.sha256 == _checksum(result.parquet_path)
    assert result.reused_existing_file is False

    table = pq.read_table(result.parquet_path)
    assert table.num_rows == 2

    manifest = json.loads(
        result.manifest_path.read_text(encoding="utf-8")
    )
    assert manifest["source"] == "worldbank"
    assert manifest["dataset"] == "wdi"
    assert manifest["vintage"] == "2026-11-28"
    assert manifest["row_count"] == 2
    assert manifest["sha256"] == result.sha256
    assert manifest["license"]["name"] == "CC BY 4.0"
    assert manifest["runs"] == [
        {
            "run_id": "run-001",
            "retrieved_at": "2026-11-28T12:00:00+00:00",
            "row_count": 2,
            "sha256": result.sha256,
            "file": "observations.parquet",
            "start_year": 2020,
            "end_year": 2021,
        }
    ]


def test_raw_store_never_overwrites_different_content(
    tmp_path,
):
    store = RawStore(tmp_path)
    first = _write(
        store,
        [{"country_iso3": "KEN", "value": 1.0}],
        run_id="run-001",
        retrieved_at=datetime(
            2026,
            11,
            28,
            12,
            0,
            tzinfo=UTC,
        ),
    )
    original_bytes = first.parquet_path.read_bytes()

    second = _write(
        store,
        [{"country_iso3": "KEN", "value": 2.0}],
        run_id="run-002",
        retrieved_at=datetime(
            2026,
            11,
            28,
            13,
            0,
            tzinfo=UTC,
        ),
    )

    assert first.parquet_path.read_bytes() == original_bytes
    assert second.parquet_path != first.parquet_path
    assert second.parquet_path.name == (
        "observations-run-002.parquet"
    )
    assert second.parquet_path.is_file()

    manifest = json.loads(
        second.manifest_path.read_text(encoding="utf-8")
    )
    assert len(manifest["runs"]) == 2
    assert {
        run["file"]
        for run in manifest["runs"]
    } == {
        "observations.parquet",
        "observations-run-002.parquet",
    }


def test_raw_store_reuses_identical_parquet(tmp_path):
    store = RawStore(tmp_path)
    rows = [{"country_iso3": "KEN", "value": 1.0}]

    first = _write(
        store,
        rows,
        run_id="run-001",
        retrieved_at=datetime(
            2026,
            11,
            28,
            12,
            0,
            tzinfo=UTC,
        ),
    )
    second = _write(
        store,
        rows,
        run_id="run-002",
        retrieved_at=datetime(
            2026,
            11,
            28,
            13,
            0,
            tzinfo=UTC,
        ),
    )

    assert second.parquet_path == first.parquet_path
    assert second.reused_existing_file is True
    assert list(first.vintage_dir.glob("observations*.parquet")) == [
        first.parquet_path
    ]

    manifest = json.loads(
        second.manifest_path.read_text(encoding="utf-8")
    )
    assert len(manifest["runs"]) == 2
    assert manifest["runs"][1]["file"] == (
        "observations.parquet"
    )


def test_raw_store_rejects_duplicate_run_id(tmp_path):
    store = RawStore(tmp_path)
    retrieved_at = datetime(
        2026,
        11,
        28,
        12,
        0,
        tzinfo=UTC,
    )

    _write(
        store,
        [{"country_iso3": "KEN", "value": 1.0}],
        run_id="same-run",
        retrieved_at=retrieved_at,
    )

    with pytest.raises(
        RawStoreConflictError,
        match="run_id already exists",
    ):
        _write(
            store,
            [{"country_iso3": "KEN", "value": 2.0}],
            run_id="same-run",
            retrieved_at=retrieved_at,
        )


def test_raw_store_requires_aware_retrieved_at(tmp_path):
    store = RawStore(tmp_path)

    with pytest.raises(
        ValueError,
        match="timezone-aware",
    ):
        _write(
            store,
            [],
            run_id="run-001",
            retrieved_at=datetime(2026, 11, 28, 12, 0),
        )


def test_raw_store_reports_and_preserves_orphan_lock(
    tmp_path,
):
    store = RawStore(tmp_path)
    vintage_dir = (
        tmp_path
        / "worldbank"
        / "wdi"
        / "vintage=2026-11-28"
    )
    vintage_dir.mkdir(parents=True)
    lock_path = vintage_dir / ".manifest.lock"
    lock_path.write_text("", encoding="utf-8")

    with pytest.raises(RawStoreBusyError) as caught:
        _write(
            store,
            [{"country_iso3": "KEN", "value": 1.0}],
            run_id="run-001",
            retrieved_at=datetime(
                2026,
                11,
                28,
                12,
                0,
                tzinfo=UTC,
            ),
        )

    message = str(caught.value)
    assert str(lock_path) in message
    assert "no ingestion process is running" in message
    assert "remove this lock file manually" in message
    assert lock_path.is_file()
    assert not (vintage_dir / "manifest.json").exists()
