"""Offline CLI tests for IMF WEO ingestion."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from ingest.cli import main


def _result(tmp_path):
    return SimpleNamespace(
        vintage_dir=tmp_path / "vintage=2026-11-28",
        parquet_path=tmp_path / "observations.parquet",
        manifest_path=tmp_path / "manifest.json",
        run_id="imf-run-001",
        row_count=6,
        sha256="abc123",
        reused_existing_file=False,
        duration_seconds=0.125,
    )


def test_cli_imf_weo_uses_injected_runner(tmp_path, capsys):
    calls = []

    def fake_runner(**kwargs):
        calls.append(kwargs)
        return _result(tmp_path)

    exit_code = main(
        [
            "imf_weo",
            "--start-year",
            "2020",
            "--end-year",
            "2027",
            "--indicators",
            "ngdp_rpch,PCPIPCH,NGDP_RPCH",
        ],
        runner=fake_runner,
    )

    assert exit_code == 0
    assert calls == [
        {
            "start_year": 2020,
            "end_year": 2027,
            "indicators": (
                "NGDP_RPCH",
                "PCPIPCH",
            ),
            "allow_empty": False,
        }
    ]

    output = json.loads(capsys.readouterr().out)
    assert output["status"] == "ok"
    assert output["source"] == "imf"
    assert output["dataset"] == "weo"
    assert output["row_count"] == 6
    assert output["parquet_path"] == str(
        Path(tmp_path) / "observations.parquet"
    )


def test_cli_imf_weo_forwards_allow_empty(
    tmp_path,
    capsys,
):
    calls = []

    def fake_runner(**kwargs):
        calls.append(kwargs)
        result = _result(tmp_path)
        result.row_count = 0
        return result

    exit_code = main(
        [
            "imf_weo",
            "--start-year",
            "2027",
            "--end-year",
            "2027",
            "--indicators",
            "NGDPD",
            "--allow-empty",
        ],
        runner=fake_runner,
    )

    assert exit_code == 0
    assert calls[0]["allow_empty"] is True
    assert calls[0]["indicators"] == ("NGDPD",)
    assert json.loads(capsys.readouterr().out)[
        "row_count"
    ] == 0


def test_cli_imf_weo_requires_years():
    with pytest.raises(SystemExit):
        main(
            ["imf_weo"],
            runner=lambda **kwargs: None,
        )


def test_cli_imf_weo_rejects_unknown_indicator():
    with pytest.raises(
        ValueError,
        match="NOT_A_WEO_CODE",
    ):
        main(
            [
                "imf_weo",
                "--start-year",
                "2020",
                "--end-year",
                "2027",
                "--indicators",
                "NOT_A_WEO_CODE",
            ],
            runner=lambda **kwargs: None,
        )
