"""Offline tests for the Dagster asset graph."""

import pytest

pytest.importorskip("dagster")

from orchestration.definitions import defs  # noqa: E402


def _asset_keys() -> set[str]:
    graph = defs.resolve_asset_graph()
    return {key.to_user_string() for key in graph.get_all_asset_keys()}


def test_asset_graph_contains_ingestion_and_transform_assets():
    keys = _asset_keys()

    assert {"raw_worldbank", "raw_imf_weo", "dbt_mart"} <= keys


def test_daily_job_and_schedule_are_registered():
    job = defs.resolve_job_def("daily_pipeline")
    schedule = defs.resolve_schedule_def("daily_pipeline_schedule")

    assert job.name == "daily_pipeline"
    assert schedule.cron_schedule == "0 6 * * *"
