"""Offline integration tests for the dlt ingestion pipeline."""

import json
from datetime import UTC, datetime

import duckdb
import pyarrow.parquet as pq
import pytest

from ingest.pipeline import (
    DuckDBLoadAfterArchiveError,
    EmptyExtractionError,
    make_pipeline,
    run_worldbank_ingestion,
)
from ingest.raw_store import RawStore


POPULATION = "SP.POP.TOTL"


def _fake_fetch(url, params):
    return [
        {"page": 1, "pages": 1},
        [
            {
                "countryiso3code": "KEN",
                "country": {
                    "id": "KE",
                    "value": "Kenya",
                },
                "indicator": {
                    "id": POPULATION,
                    "value": "Population",
                },
                "date": "2020",
                "value": 52_000_000,
                "unit": "",
                "obs_status": "",
                "decimal": 0,
            },
            {
                "countryiso3code": "NGA",
                "country": {
                    "id": "NG",
                    "value": "Nigeria",
                },
                "indicator": {
                    "id": POPULATION,
                    "value": "Population",
                },
                "date": "2020",
                "value": 208_000_000,
                "unit": "",
                "obs_status": "",
                "decimal": 0,
            },
        ],
    ]


def _empty_fetch(url, params):
    return [
        {"page": 1, "pages": 1},
        [],
    ]


def test_pipeline_with_fake_fetch_and_two_runs(tmp_path):
    database_path = tmp_path / "ingest.duckdb"
    pipeline = make_pipeline(
        database_path=database_path,
        pipelines_dir=tmp_path / "dlt-state",
    )
    store = RawStore(tmp_path / "raw")

    first = run_worldbank_ingestion(
        start_year=2020,
        end_year=2020,
        indicators=[POPULATION],
        fetch=_fake_fetch,
        dlt_pipeline=pipeline,
        raw_store=store,
        now=datetime(
            2026,
            11,
            28,
            12,
            0,
            tzinfo=UTC,
        ),
        run_id="run-001",
    )
    second = run_worldbank_ingestion(
        start_year=2020,
        end_year=2020,
        indicators=[POPULATION],
        fetch=_fake_fetch,
        dlt_pipeline=pipeline,
        raw_store=store,
        now=datetime(
            2026,
            11,
            28,
            13,
            0,
            tzinfo=UTC,
        ),
        run_id="run-002",
    )

    assert first.row_count == 2
    assert second.row_count == 2
    assert second.parquet_path == first.parquet_path
    assert second.reused_existing_file is True

    manifest = json.loads(
        second.manifest_path.read_text(encoding="utf-8")
    )
    assert [run["run_id"] for run in manifest["runs"]] == [
        "run-001",
        "run-002",
    ]

    connection = duckdb.connect(
        str(database_path),
        read_only=True,
    )
    try:
        rows = connection.execute(
            """
            SELECT
                country_iso3,
                year,
                run_id
            FROM raw_worldbank.observations
            ORDER BY run_id, country_iso3
            """
        ).fetchall()
    finally:
        connection.close()

    assert rows == [
        ("KEN", 2020, "run-001"),
        ("NGA", 2020, "run-001"),
        ("KEN", 2020, "run-002"),
        ("NGA", 2020, "run-002"),
    ]


def test_duckdb_failure_keeps_published_archive(tmp_path):
    raw_root = tmp_path / "raw"
    store = RawStore(raw_root)
    expected_vintage = (
        raw_root
        / "worldbank"
        / "wdi"
        / "vintage=2026-11-28"
    )

    class FailingPipeline:
        def run(self, resource, **kwargs):
            assert (
                expected_vintage / "observations.parquet"
            ).is_file()
            assert (
                expected_vintage / "manifest.json"
            ).is_file()
            raise RuntimeError("simulated DuckDB failure")

    with pytest.raises(
        DuckDBLoadAfterArchiveError
    ) as caught:
        run_worldbank_ingestion(
            start_year=2020,
            end_year=2020,
            indicators=[POPULATION],
            fetch=_fake_fetch,
            dlt_pipeline=FailingPipeline(),
            raw_store=store,
            now=datetime(
                2026,
                11,
                28,
                12,
                0,
                tzinfo=UTC,
            ),
            run_id="run-archive-first",
        )

    error = caught.value
    assert error.run_id == "run-archive-first"
    assert error.vintage_dir == expected_vintage
    assert error.parquet_path.is_file()
    assert error.manifest_path.is_file()
    assert "run-archive-first" in str(error)
    assert str(expected_vintage) in str(error)

    manifest = json.loads(
        error.manifest_path.read_text(encoding="utf-8")
    )
    assert manifest["row_count"] == 2
    assert manifest["runs"][0]["run_id"] == (
        "run-archive-first"
    )


def test_empty_extraction_fails_without_manifest(tmp_path):
    raw_root = tmp_path / "raw"

    class MustNotLoadPipeline:
        def run(self, resource, **kwargs):
            raise AssertionError(
                "DuckDB must not run for a rejected empty extraction"
            )

    with pytest.raises(
        EmptyExtractionError
    ) as caught:
        run_worldbank_ingestion(
            start_year=2020,
            end_year=2021,
            indicators=[POPULATION],
            fetch=_empty_fetch,
            dlt_pipeline=MustNotLoadPipeline(),
            raw_store=RawStore(raw_root),
            now=datetime(
                2026,
                11,
                28,
                12,
                0,
                tzinfo=UTC,
            ),
            run_id="run-empty-rejected",
        )

    message = str(caught.value)
    assert "endpoint=" in message
    assert POPULATION in message
    assert "period=2020:2021" in message
    assert not list(raw_root.rglob("manifest.json"))
    assert not list(raw_root.rglob("*.parquet"))


def test_allow_empty_publishes_zero_row_manifest(tmp_path):
    raw_root = tmp_path / "raw"

    class SuccessfulPipeline:
        called = False

        def run(self, resource, **kwargs):
            self.called = True

    pipeline = SuccessfulPipeline()

    result = run_worldbank_ingestion(
        start_year=2020,
        end_year=2021,
        indicators=[POPULATION],
        fetch=_empty_fetch,
        dlt_pipeline=pipeline,
        raw_store=RawStore(raw_root),
        now=datetime(
            2026,
            11,
            28,
            12,
            0,
            tzinfo=UTC,
        ),
        run_id="run-empty-allowed",
        allow_empty=True,
    )

    assert pipeline.called is True
    assert result.row_count == 0
    assert result.parquet_path.is_file()
    assert result.manifest_path.is_file()
    assert pq.read_table(result.parquet_path).num_rows == 0

    manifest = json.loads(
        result.manifest_path.read_text(encoding="utf-8")
    )
    assert manifest["row_count"] == 0
    assert manifest["runs"][0]["row_count"] == 0
    assert manifest["runs"][0]["run_id"] == (
        "run-empty-allowed"
    )
