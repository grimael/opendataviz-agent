"""Dagster asset graph for the Phase 1 data pipeline."""

import os
import subprocess

from dagster import (
    Config,
    Definitions,
    ScheduleDefinition,
    asset,
    define_asset_job,
)

from ingest.pipeline import (
    run_afdb_ingestion,
    run_comtrade_ingestion,
    run_faostat_ingestion,
    run_ilostat_ingestion,
    run_imf_weo_ingestion,
    run_itu_ingestion,
    run_unesco_ingestion,
    run_unicef_ingestion,
    run_who_ingestion,
    run_worldbank_ingestion,
)


class IngestConfig(Config):
    """Configuration for one ingestion asset."""

    start_year: int = 2000
    end_year: int = 2026
    indicators: list[str] = []


class DbtConfig(Config):
    """Configuration for the dbt transformation asset."""

    project_dir: str = "transform"
    profiles_dir: str = "transform"


@asset(group_name="ingestion")
def raw_worldbank(config: IngestConfig) -> dict:
    """Archive and load one World Bank WDI extraction."""
    result = run_worldbank_ingestion(
        start_year=config.start_year,
        end_year=config.end_year,
        indicators=config.indicators or None,
    )
    return {
        "run_id": result.run_id,
        "vintage": str(result.vintage),
        "row_count": result.row_count,
        "sha256": result.sha256,
    }


@asset(group_name="ingestion")
def raw_imf_weo(config: IngestConfig) -> dict:
    """Archive and load one IMF WEO extraction."""
    result = run_imf_weo_ingestion(
        start_year=config.start_year,
        end_year=config.end_year,
        indicators=config.indicators or None,
    )
    return {
        "run_id": result.run_id,
        "vintage": str(result.vintage),
        "row_count": result.row_count,
        "sha256": result.sha256,
    }


@asset(group_name="ingestion")
def raw_unicef(config: IngestConfig) -> dict:
    """Archive and load one UNICEF Global Databases extraction."""
    result = run_unicef_ingestion(
        start_year=config.start_year,
        end_year=config.end_year,
        indicators=config.indicators or None,
    )
    return {
        "run_id": result.run_id,
        "vintage": str(result.vintage),
        "row_count": result.row_count,
        "sha256": result.sha256,
    }


@asset(group_name="ingestion")
def raw_ilostat(config: IngestConfig) -> dict:
    """Archive and load one ILOSTAT labour market extraction."""
    result = run_ilostat_ingestion(
        start_year=config.start_year,
        end_year=config.end_year,
        indicators=config.indicators or None,
    )
    return {
        "run_id": result.run_id,
        "vintage": str(result.vintage),
        "row_count": result.row_count,
        "sha256": result.sha256,
    }


@asset(group_name="ingestion")
def raw_faostat(config: IngestConfig) -> dict:
    """Archive and load one FAOSTAT agriculture/food extraction."""
    result = run_faostat_ingestion(
        start_year=config.start_year,
        end_year=config.end_year,
        indicators=config.indicators or None,
    )
    return {
        "run_id": result.run_id,
        "vintage": str(result.vintage),
        "row_count": result.row_count,
        "sha256": result.sha256,
    }


@asset(group_name="ingestion")
def raw_who(config: IngestConfig) -> dict:
    """Archive and load one WHO Global Health Observatory extraction."""
    result = run_who_ingestion(
        start_year=config.start_year,
        end_year=config.end_year,
        indicators=config.indicators or None,
    )
    return {
        "run_id": result.run_id,
        "vintage": str(result.vintage),
        "row_count": result.row_count,
        "sha256": result.sha256,
    }


@asset(group_name="ingestion")
def raw_itu(config: IngestConfig) -> dict:
    """Archive and load one ITU telecommunications extraction."""
    result = run_itu_ingestion(
        start_year=config.start_year,
        end_year=config.end_year,
        indicators=config.indicators or None,
    )
    return {
        "run_id": result.run_id,
        "vintage": str(result.vintage),
        "row_count": result.row_count,
        "sha256": result.sha256,
    }


@asset(group_name="ingestion")
def raw_unesco(config: IngestConfig) -> dict:
    """Archive and load one UNESCO education extraction."""
    result = run_unesco_ingestion(
        start_year=config.start_year,
        end_year=config.end_year,
        indicators=config.indicators or None,
    )
    return {
        "run_id": result.run_id,
        "vintage": str(result.vintage),
        "row_count": result.row_count,
        "sha256": result.sha256,
    }


@asset(group_name="ingestion")
def raw_comtrade(config: IngestConfig) -> dict:
    """Archive and load one UN Comtrade merchandise trade extraction."""
    result = run_comtrade_ingestion(
        start_year=config.start_year,
        end_year=config.end_year,
        indicators=config.indicators or None,
    )
    return {
        "run_id": result.run_id,
        "vintage": str(result.vintage),
        "row_count": result.row_count,
        "sha256": result.sha256,
    }


@asset(group_name="ingestion")
def raw_afdb(config: IngestConfig) -> dict:
    """Archive and load one AfDB socio-economic extraction."""
    result = run_afdb_ingestion(
        start_year=config.start_year,
        end_year=config.end_year,
        indicators=config.indicators or None,
    )
    return {
        "run_id": result.run_id,
        "vintage": str(result.vintage),
        "row_count": result.row_count,
        "sha256": result.sha256,
    }


@asset(
    group_name="transformation",
    deps=[
        raw_worldbank,
        raw_imf_weo,
        raw_unicef,
        raw_ilostat,
        raw_faostat,
        raw_who,
        raw_itu,
        raw_unesco,
        raw_comtrade,
        raw_afdb,
    ],
)
def dbt_mart(config: DbtConfig) -> dict:
    """Build the dbt staging, intermediate and mart models."""
    env = {
        **os.environ,
        "RAW_DATA_DIR": os.environ.get("RAW_DATA_DIR", "data/raw"),
        "DBT_DUCKDB_PATH": os.environ.get(
            "DBT_DUCKDB_PATH", "data/analytics.duckdb"
        ),
    }
    completed = subprocess.run(
        [
            "dbt",
            "build",
            "--project-dir",
            config.project_dir,
            "--profiles-dir",
            config.profiles_dir,
        ],
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    if completed.returncode != 0:
        raise RuntimeError(
            "dbt build failed:\n"
            f"{completed.stdout[-2000:]}\n{completed.stderr[-2000:]}"
        )
    return {"returncode": completed.returncode}


daily_pipeline_job = define_asset_job(
    name="daily_pipeline",
    selection="*",
)

daily_pipeline_schedule = ScheduleDefinition(
    name="daily_pipeline_schedule",
    job=daily_pipeline_job,
    cron_schedule="0 6 * * *",
)

defs = Definitions(
    assets=[
        raw_worldbank,
        raw_imf_weo,
        raw_unicef,
        raw_ilostat,
        raw_faostat,
        raw_who,
        raw_itu,
        raw_unesco,
        raw_comtrade,
        raw_afdb,
        dbt_mart,
    ],
    jobs=[daily_pipeline_job],
    schedules=[daily_pipeline_schedule],
)
