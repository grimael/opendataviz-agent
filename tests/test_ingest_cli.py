"""Offline tests for the ingestion CLI."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from ingest.cli import main
from ingest.pipeline import DuckDBLoadAfterArchiveError
from ingest.raw_store import StoredVintage


def test_cli_worldbank_uses_injected_runner(
    tmp_path,
    capsys,
):
    calls = []

    def fake_runner(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(
            vintage_dir=tmp_path / "vintage=2026-11-28",
            parquet_path=tmp_path / "observations.parquet",
            manifest_path=tmp_path / "manifest.json",
            run_id="run-001",
            row_count=2,
            sha256="abc123",
            reused_existing_file=False,
            duration_seconds=0.125,
        )

    exit_code = main(
        [
            "worldbank",
            "--start-year",
            "2020",
            "--end-year",
            "2021",
            "--indicators",
            "population,NY.GDP.MKTP.CD",
        ],
        runner=fake_runner,
    )

    assert exit_code == 0
    assert calls == [
        {
            "start_year": 2020,
            "end_year": 2021,
            "indicators": (
                "SP.POP.TOTL",
                "NY.GDP.MKTP.CD",
            ),
            "allow_empty": False,
        }
    ]

    output = json.loads(capsys.readouterr().out)
    assert output["status"] == "ok"
    assert output["source"] == "worldbank"
    assert output["row_count"] == 2
    assert output["run_id"] == "run-001"
    assert output["parquet_path"] == str(
        Path(tmp_path) / "observations.parquet"
    )


def test_cli_forwards_allow_empty(tmp_path):
    calls = []

    def fake_runner(**kwargs):
        calls.append(kwargs)
        return SimpleNamespace(
            vintage_dir=tmp_path / "vintage=2026-11-28",
            parquet_path=tmp_path / "observations.parquet",
            manifest_path=tmp_path / "manifest.json",
            run_id="run-empty",
            row_count=0,
            sha256="empty-sha",
            reused_existing_file=False,
            duration_seconds=0.01,
        )

    exit_code = main(
        [
            "worldbank",
            "--start-year",
            "2020",
            "--end-year",
            "2020",
            "--indicators",
            "population",
            "--allow-empty",
        ],
        runner=fake_runner,
    )

    assert exit_code == 0
    assert calls[0]["allow_empty"] is True


def test_cli_reports_duckdb_failure_with_archive(
    tmp_path,
    capsys,
):
    stored = StoredVintage(
        vintage_dir=tmp_path / "vintage=2026-11-28",
        parquet_path=tmp_path / "observations.parquet",
        manifest_path=tmp_path / "manifest.json",
        run_id="run-archived",
        row_count=2,
        sha256="abc123",
        reused_existing_file=False,
    )

    def failing_runner(**kwargs):
        raise DuckDBLoadAfterArchiveError(stored)

    exit_code = main(
        [
            "worldbank",
            "--start-year",
            "2020",
            "--end-year",
            "2020",
            "--indicators",
            "population",
        ],
        runner=failing_runner,
    )

    captured = capsys.readouterr()
    error = json.loads(captured.err)

    assert exit_code == 1
    assert captured.out == ""
    assert error["error"] == "duckdb_load_failed"
    assert error["archive_status"] == "valid"
    assert error["run_id"] == "run-archived"
    assert error["vintage_dir"] == str(stored.vintage_dir)
    assert error["parquet_path"] == str(stored.parquet_path)
    assert error["manifest_path"] == str(
        stored.manifest_path
    )


def test_cli_rejects_reversed_years():
    with pytest.raises(
        SystemExit,
        match="start-year",
    ):
        main(
            [
                "worldbank",
                "--start-year",
                "2022",
                "--end-year",
                "2021",
            ],
            runner=lambda **kwargs: None,
        )


def test_cli_rejects_unknown_indicator():
    with pytest.raises(
        ValueError,
        match="unknown-short-name",
    ):
        main(
            [
                "worldbank",
                "--indicators",
                "unknown-short-name",
            ],
            runner=lambda **kwargs: None,
        )
