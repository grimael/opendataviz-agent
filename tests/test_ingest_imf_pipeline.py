"""Offline integration tests for the IMF WEO dlt pipeline."""

import json
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path

import duckdb
import pyarrow.parquet as pq
import pytest

from ingest.pipeline import (
    EmptyExtractionError,
    make_imf_pipeline,
    run_imf_weo_ingestion,
)
from ingest.raw_store import RawStore


FIXTURE_PATH = (
    Path(__file__).parent
    / "fixtures"
    / "imf_weo_ngdp_rpch.json"
)


def _fixture():
    return json.loads(
        FIXTURE_PATH.read_text(encoding="utf-8")
    )


def _fake_fetch(url, params):
    return _fixture()


def _empty_fetch(url, params):
    payload = deepcopy(_fixture())
    payload["dataSets"][0]["series"] = {}
    return payload


def test_imf_pipeline_archives_then_loads_duckdb(tmp_path):
    database_path = tmp_path / "ingest.duckdb"
    pipeline = make_imf_pipeline(
        database_path=database_path,
        pipelines_dir=tmp_path / "dlt-state",
    )
    raw_root = tmp_path / "raw"

    result = run_imf_weo_ingestion(
        start_year=2025,
        end_year=2027,
        indicators=["NGDP_RPCH"],
        fetch=_fake_fetch,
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
        run_id="imf-run-001",
    )

    assert result.row_count == 6
    assert result.vintage_dir == (
        raw_root
        / "imf"
        / "weo"
        / "vintage=2026-11-28"
    )
    assert pq.read_table(result.parquet_path).num_rows == 6

    manifest = json.loads(
        result.manifest_path.read_text(encoding="utf-8")
    )
    assert manifest["source"] == "imf"
    assert manifest["dataset"] == "weo"
    assert manifest["row_count"] == 6
    assert manifest["license"]["url"] == (
        "https://www.imf.org/external/terms.htm"
    )
    assert manifest["runs"][0]["indicators"] == [
        "NGDP_RPCH"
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
                value,
                is_forecast,
                source,
                run_id
            FROM raw_imf_weo.observations
            ORDER BY country_iso3, year
            """
        ).fetchall()
    finally:
        connection.close()

    assert rows == [
        (
            "KEN",
            2025,
            5.1,
            False,
            "imf",
            "imf-run-001",
        ),
        (
            "KEN",
            2026,
            5.2,
            True,
            "imf",
            "imf-run-001",
        ),
        (
            "KEN",
            2027,
            None,
            True,
            "imf",
            "imf-run-001",
        ),
        (
            "NGA",
            2025,
            3.2,
            False,
            "imf",
            "imf-run-001",
        ),
        (
            "NGA",
            2026,
            3.4,
            True,
            "imf",
            "imf-run-001",
        ),
        (
            "NGA",
            2027,
            3.5,
            True,
            "imf",
            "imf-run-001",
        ),
    ]


def test_empty_imf_extraction_is_rejected_before_archive(
    tmp_path,
):
    raw_root = tmp_path / "raw"

    class MustNotLoadPipeline:
        def run(self, resource, **kwargs):
            raise AssertionError(
                "DuckDB must not run for a rejected extraction"
            )

    with pytest.raises(
        EmptyExtractionError,
        match="International Monetary Fund",
    ) as caught:
        run_imf_weo_ingestion(
            start_year=2025,
            end_year=2027,
            indicators=["NGDP_RPCH"],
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
            run_id="imf-empty-rejected",
        )

    assert "period=2025:2027" in str(caught.value)
    assert not list(raw_root.rglob("manifest.json"))
    assert not list(raw_root.rglob("*.parquet"))


def test_allow_empty_imf_extraction(tmp_path):
    raw_root = tmp_path / "raw"

    class SuccessfulPipeline:
        called = False

        def run(self, resource, **kwargs):
            self.called = True

    pipeline = SuccessfulPipeline()
    result = run_imf_weo_ingestion(
        start_year=2025,
        end_year=2027,
        indicators=["NGDP_RPCH"],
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
        run_id="imf-empty-allowed",
        allow_empty=True,
    )

    assert pipeline.called is True
    assert result.row_count == 0
    assert pq.read_table(result.parquet_path).num_rows == 0

    manifest = json.loads(
        result.manifest_path.read_text(encoding="utf-8")
    )
    assert manifest["source"] == "imf"
    assert manifest["dataset"] == "weo"
    assert manifest["row_count"] == 0
    assert manifest["runs"][0]["row_count"] == 0
