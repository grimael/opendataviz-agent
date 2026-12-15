"""dlt pipelines for versioned raw-data ingestion."""

from __future__ import annotations

import secrets
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from time import perf_counter
from typing import Any

import dlt
import pyarrow as pa

from ingest.config import (
    DLT_PIPELINES_DIR,
    DLT_VERSION,
    IMF,
    IMF_WEO,
    INGEST_DB_PATH,
    AFDB,
    AFDB_DATA,
    COMTRADE,
    COMTRADE_DATA,
    DatasetConfig,
    FAOSTAT,
    FAOSTAT_DATA,
    ILOSTAT,
    ILOSTAT_DATA,
    ITU,
    ITU_DATA,
    SourceConfig,
    UNESCO,
    UNESCO_DATA,
    UNICEF,
    UNICEF_GLOBAL_DATA,
    WHO,
    WHO_GHO,
    WORLD_BANK,
    WORLD_BANK_WDI,
)
from ingest.raw_store import RawStore, StoredVintage
from ingest.validation import validate_observations
from ingest.sources.afdb import (
    AFDB_COLUMNS,
    resolve_indicator_codes as resolve_afdb_indicator_codes,
    afdb_observations_resource,
)
from ingest.sources.comtrade import (
    COMTRADE_COLUMNS,
    resolve_indicator_codes as resolve_comtrade_indicator_codes,
    comtrade_observations_resource,
)
from ingest.sources.faostat import (
    FAOSTAT_COLUMNS,
    resolve_indicator_codes as resolve_faostat_indicator_codes,
    faostat_observations_resource,
)
from ingest.sources.ilostat import (
    ILOSTAT_COLUMNS,
    resolve_indicator_codes as resolve_ilostat_indicator_codes,
    ilostat_observations_resource,
)
from ingest.sources.imf_weo import (
    Fetch as IMFFetch,
    WEO_COLUMNS,
    imf_weo_resource,
    resolve_indicator_codes as resolve_imf_indicator_codes,
)
from ingest.sources.itu import (
    ITU_COLUMNS,
    resolve_indicator_codes as resolve_itu_indicator_codes,
    itu_observations_resource,
)
from ingest.sources.unesco import (
    UNESCO_COLUMNS,
    resolve_indicator_codes as resolve_unesco_indicator_codes,
    unesco_observations_resource,
)
from ingest.sources.unicef import (
    UNICEF_COLUMNS,
    resolve_indicator_codes as resolve_unicef_indicator_codes,
    unicef_observations_resource,
)
from ingest.sources.who import (
    WHO_COLUMNS,
    resolve_indicator_codes as resolve_who_indicator_codes,
    who_observations_resource,
)
from ingest.sources.worldbank import (
    Fetch as WorldBankFetch,
)
from ingest.sources.worldbank import (
    WDI_COLUMNS,
    resolve_indicator_codes,
    worldbank_resource,
)


WDI_PARQUET_SCHEMA = pa.schema(
    [
        pa.field("country_iso3", pa.string(), nullable=False),
        pa.field("country_name", pa.string(), nullable=False),
        pa.field("indicator_code", pa.string(), nullable=False),
        pa.field("indicator_name", pa.string(), nullable=False),
        pa.field("year", pa.int64(), nullable=False),
        pa.field("value", pa.float64(), nullable=True),
        pa.field("unit", pa.string(), nullable=True),
        pa.field("obs_status", pa.string(), nullable=True),
        pa.field("decimal", pa.int64(), nullable=True),
    ]
)

WEO_PARQUET_SCHEMA = pa.schema(
    [
        pa.field("country_iso3", pa.string(), nullable=False),
        pa.field("country_name", pa.string(), nullable=False),
        pa.field("indicator_code", pa.string(), nullable=False),
        pa.field("indicator_name", pa.string(), nullable=False),
        pa.field("year", pa.int64(), nullable=False),
        pa.field("value", pa.float64(), nullable=True),
        pa.field("unit", pa.string(), nullable=False),
        pa.field("frequency", pa.string(), nullable=False),
        pa.field("is_forecast", pa.bool_(), nullable=False),
        pa.field("source", pa.string(), nullable=False),
    ]
)

UNICEF_PARQUET_SCHEMA = pa.schema(
    [
        pa.field("country_iso3", pa.string(), nullable=False),
        pa.field("country_name", pa.string(), nullable=False),
        pa.field("indicator_code", pa.string(), nullable=False),
        pa.field("indicator_name", pa.string(), nullable=False),
        pa.field("year", pa.int64(), nullable=False),
        pa.field("value", pa.float64(), nullable=True),
        pa.field("unit", pa.string(), nullable=False),
        pa.field("frequency", pa.string(), nullable=False),
        pa.field("is_forecast", pa.bool_(), nullable=False),
        pa.field("source", pa.string(), nullable=False),
    ]
)

ILOSTAT_PARQUET_SCHEMA = pa.schema(
    [
        pa.field("country_iso3", pa.string(), nullable=False),
        pa.field("country_name", pa.string(), nullable=False),
        pa.field("indicator_code", pa.string(), nullable=False),
        pa.field("indicator_name", pa.string(), nullable=False),
        pa.field("year", pa.int64(), nullable=False),
        pa.field("value", pa.float64(), nullable=True),
        pa.field("unit", pa.string(), nullable=False),
        pa.field("frequency", pa.string(), nullable=False),
        pa.field("is_forecast", pa.bool_(), nullable=False),
        pa.field("source", pa.string(), nullable=False),
    ]
)

FAOSTAT_PARQUET_SCHEMA = pa.schema(
    [
        pa.field("country_iso3", pa.string(), nullable=False),
        pa.field("country_name", pa.string(), nullable=False),
        pa.field("indicator_code", pa.string(), nullable=False),
        pa.field("indicator_name", pa.string(), nullable=False),
        pa.field("year", pa.int64(), nullable=False),
        pa.field("value", pa.float64(), nullable=True),
        pa.field("unit", pa.string(), nullable=False),
        pa.field("frequency", pa.string(), nullable=False),
        pa.field("is_forecast", pa.bool_(), nullable=False),
        pa.field("source", pa.string(), nullable=False),
    ]
)


class EmptyExtractionError(RuntimeError):
    """Raised when an extraction contains no retained observations."""

    def __init__(
        self,
        *,
        endpoint: str,
        indicators: tuple[str, ...],
        start_year: int,
        end_year: int,
        source_name: str = "World Bank",
    ) -> None:
        self.endpoint = endpoint
        self.indicators = indicators
        self.start_year = start_year
        self.end_year = end_year
        self.source_name = source_name

        indicator_list = ", ".join(indicators)
        super().__init__(
            f"{source_name} extraction returned no retained rows: "
            f"endpoint={endpoint}, indicators={indicator_list}, "
            f"period={start_year}:{end_year}. Check the API response "
            "and filters, or pass --allow-empty to archive an "
            "intentional empty result."
        )


class DuckDBLoadAfterArchiveError(RuntimeError):
    """Raised when DuckDB loading fails after raw publication."""

    def __init__(self, stored: StoredVintage) -> None:
        self.run_id = stored.run_id
        self.vintage_dir = stored.vintage_dir
        self.parquet_path = stored.parquet_path
        self.manifest_path = stored.manifest_path

        super().__init__(
            "DuckDB/dlt load failed after the raw archive was "
            f"published. run_id={stored.run_id}; "
            f"vintage_dir={stored.vintage_dir}; "
            f"parquet_path={stored.parquet_path}; "
            f"manifest_path={stored.manifest_path}. "
            "The archive remains valid and can be used for an "
            "offline reload without another network extraction."
        )


@dataclass(frozen=True)
class IngestResult:
    """User-facing result of one completed ingestion run."""

    vintage_dir: Path
    parquet_path: Path
    manifest_path: Path
    run_id: str
    row_count: int
    sha256: str
    reused_existing_file: bool
    duration_seconds: float


def _make_pipeline(
    *,
    pipeline_name: str,
    dataset_name: str,
    database_path: Path,
    pipelines_dir: Path,
) -> Any:
    database_path = Path(database_path)
    pipelines_dir = Path(pipelines_dir)

    database_path.parent.mkdir(parents=True, exist_ok=True)
    pipelines_dir.mkdir(parents=True, exist_ok=True)

    return dlt.pipeline(
        pipeline_name=pipeline_name,
        destination=dlt.destinations.duckdb(
            str(database_path)
        ),
        dataset_name=dataset_name,
        pipelines_dir=str(pipelines_dir),
        dev_mode=False,
    )


def make_pipeline(
    *,
    database_path: Path = INGEST_DB_PATH,
    pipelines_dir: Path = DLT_PIPELINES_DIR,
) -> Any:
    """Create the World Bank DuckDB-backed dlt pipeline."""
    return _make_pipeline(
        pipeline_name="worldbank_wdi_ingest",
        dataset_name="raw_worldbank",
        database_path=database_path,
        pipelines_dir=pipelines_dir,
    )


def make_imf_pipeline(
    *,
    database_path: Path = INGEST_DB_PATH,
    pipelines_dir: Path = DLT_PIPELINES_DIR,
) -> Any:
    """Create the IMF WEO DuckDB-backed dlt pipeline."""
    return _make_pipeline(
        pipeline_name="imf_weo_ingest",
        dataset_name="raw_imf_weo",
        database_path=database_path,
        pipelines_dir=pipelines_dir,
    )


def _new_run_id(now: datetime) -> str:
    timestamp = now.strftime("%Y%m%dT%H%M%S%fZ")
    return f"{timestamp}-{secrets.token_hex(4)}"


def _resolve_run_context(
    *,
    start_year: int,
    end_year: int,
    now: datetime | None,
    run_id: str | None,
) -> tuple[datetime, str, date]:
    if start_year > end_year:
        raise ValueError(
            "start_year must be lower than or equal to end_year"
        )

    retrieved_at = now or datetime.now(UTC)
    if (
        retrieved_at.tzinfo is None
        or retrieved_at.utcoffset() is None
    ):
        raise ValueError("now must be timezone-aware")

    resolved_run_id = run_id or _new_run_id(retrieved_at)
    return retrieved_at, resolved_run_id, retrieved_at.date()


def _archive_and_load(
    *,
    raw_rows: list[dict[str, Any]],
    source: SourceConfig,
    dataset: DatasetConfig,
    indicators: tuple[str, ...],
    start_year: int,
    end_year: int,
    retrieved_at: datetime,
    vintage: date,
    run_id: str,
    raw_store: RawStore | None,
    dlt_pipeline: Any | None,
    pipeline_factory: Callable[[], Any],
    parquet_schema: pa.Schema,
    dlt_columns: Mapping[str, Any],
    started_at: float,
) -> IngestResult:
    store = raw_store or RawStore()
    stored = store.write_vintage(
        raw_rows,
        source=source.key,
        dataset=dataset.key,
        endpoint=dataset.endpoint_template,
        license_info={
            "name": source.license.name,
            "url": source.license.url,
        },
        vintage=vintage,
        retrieved_at=retrieved_at,
        run_id=run_id,
        run_metadata={
            "dlt_version": DLT_VERSION,
            "indicators": list(indicators),
            "start_year": start_year,
            "end_year": end_year,
        },
        parquet_schema=parquet_schema,
    )

    def tagged_rows():
        for row in raw_rows:
            yield {
                **row,
                "vintage": vintage.isoformat(),
                "run_id": run_id,
                "retrieved_at": retrieved_at.isoformat(),
            }

    resource = dlt.resource(
        tagged_rows(),
        name="observations",
        write_disposition="append",
        columns=dict(dlt_columns),
    )

    try:
        pipeline = dlt_pipeline or pipeline_factory()
        pipeline.run(
            resource,
            loader_file_format="parquet",
        )
    except Exception as exc:
        raise DuckDBLoadAfterArchiveError(stored) from exc

    return IngestResult(
        vintage_dir=stored.vintage_dir,
        parquet_path=stored.parquet_path,
        manifest_path=stored.manifest_path,
        run_id=stored.run_id,
        row_count=stored.row_count,
        sha256=stored.sha256,
        reused_existing_file=stored.reused_existing_file,
        duration_seconds=perf_counter() - started_at,
    )


def run_worldbank_ingestion(
    *,
    start_year: int,
    end_year: int,
    indicators: list[str] | tuple[str, ...] | None = None,
    fetch: WorldBankFetch | None = None,
    dlt_pipeline: Any | None = None,
    raw_store: RawStore | None = None,
    now: datetime | None = None,
    run_id: str | None = None,
    allow_empty: bool = False,
) -> IngestResult:
    """Archive one WDI extraction, then load it into DuckDB."""
    started_at = perf_counter()
    retrieved_at, resolved_run_id, vintage = (
        _resolve_run_context(
            start_year=start_year,
            end_year=end_year,
            now=now,
            run_id=run_id,
        )
    )
    indicator_codes = resolve_indicator_codes(indicators)

    extraction = worldbank_resource(
        start_year=start_year,
        end_year=end_year,
        indicator_codes=indicator_codes,
        fetch=fetch,
    )
    raw_rows = [dict(row) for row in extraction]
    raw_rows.sort(
        key=lambda row: (
            row["indicator_code"],
            row["country_iso3"],
            row["year"],
        )
    )

    if not raw_rows and not allow_empty:
        raise EmptyExtractionError(
            endpoint=WORLD_BANK_WDI.endpoint_template,
            indicators=indicator_codes,
            start_year=start_year,
            end_year=end_year,
            source_name=WORLD_BANK.name,
        )

    validate_observations(raw_rows, source_key=WORLD_BANK.key)

    return _archive_and_load(
        raw_rows=raw_rows,
        source=WORLD_BANK,
        dataset=WORLD_BANK_WDI,
        indicators=indicator_codes,
        start_year=start_year,
        end_year=end_year,
        retrieved_at=retrieved_at,
        vintage=vintage,
        run_id=resolved_run_id,
        raw_store=raw_store,
        dlt_pipeline=dlt_pipeline,
        pipeline_factory=make_pipeline,
        parquet_schema=WDI_PARQUET_SCHEMA,
        dlt_columns=WDI_COLUMNS,
        started_at=started_at,
    )


def run_imf_weo_ingestion(
    *,
    start_year: int,
    end_year: int,
    indicators: list[str] | tuple[str, ...] | None = None,
    fetch: IMFFetch | None = None,
    dlt_pipeline: Any | None = None,
    raw_store: RawStore | None = None,
    now: datetime | None = None,
    run_id: str | None = None,
    allow_empty: bool = False,
) -> IngestResult:
    """Archive one IMF WEO extraction, then load it into DuckDB."""
    started_at = perf_counter()
    retrieved_at, resolved_run_id, vintage = (
        _resolve_run_context(
            start_year=start_year,
            end_year=end_year,
            now=now,
            run_id=run_id,
        )
    )
    indicator_codes = resolve_imf_indicator_codes(indicators)

    extraction = imf_weo_resource(
        start_year=start_year,
        end_year=end_year,
        indicator_codes=indicator_codes,
        vintage_year=vintage.year,
        fetch=fetch,
    )
    raw_rows = [dict(row) for row in extraction]
    raw_rows.sort(
        key=lambda row: (
            row["indicator_code"],
            row["country_iso3"],
            row["year"],
        )
    )

    if not raw_rows and not allow_empty:
        raise EmptyExtractionError(
            endpoint=IMF_WEO.endpoint_template,
            indicators=indicator_codes,
            start_year=start_year,
            end_year=end_year,
            source_name=IMF.name,
        )

    validate_observations(raw_rows, source_key=IMF.key)

    return _archive_and_load(
        raw_rows=raw_rows,
        source=IMF,
        dataset=IMF_WEO,
        indicators=indicator_codes,
        start_year=start_year,
        end_year=end_year,
        retrieved_at=retrieved_at,
        vintage=vintage,
        run_id=resolved_run_id,
        raw_store=raw_store,
        dlt_pipeline=dlt_pipeline,
        pipeline_factory=make_imf_pipeline,
        parquet_schema=WEO_PARQUET_SCHEMA,
        dlt_columns=WEO_COLUMNS,
        started_at=started_at,
    )


def make_unicef_pipeline(
    pipeline_name: str = "unicef_pipeline",
    dataset_name: str = "unicef_dataset",
    destination: Any = "duckdb",
) -> dlt.Pipeline:
    """Create a dlt pipeline instance for UNICEF."""
    return dlt.pipeline(
        pipeline_name=pipeline_name,
        dataset_name=dataset_name,
        destination=destination,
        pipelines_dir=str(DLT_PIPELINES_DIR),
    )


def run_unicef_ingestion(
    start_year: int = 2000,
    end_year: int = 2026,
    indicators: list[str] | tuple[str, ...] | None = None,
    vintage: date | None = None,
    run_id: str | None = None,
    raw_store: RawStore | None = None,
    dlt_pipeline: dlt.Pipeline | None = None,
    now: datetime | None = None,
    allow_empty: bool = False,
) -> IngestResult:
    """Ingest UNICEF child health/welfare observations."""
    started_at = perf_counter()
    retrieved_at, resolved_run_id, resolved_vintage = _resolve_run_context(
        start_year=start_year,
        end_year=end_year,
        now=now,
        run_id=run_id,
    )
    if vintage is not None:
        resolved_vintage = vintage

    indicator_codes = resolve_unicef_indicator_codes(indicators)
    raw_rows: list[dict[str, Any]] = []

    for row in unicef_observations_resource(indicator_codes=indicator_codes):
        if start_year <= row["year"] <= end_year:
            raw_rows.append(row)

    raw_rows.sort(
        key=lambda row: (
            row["indicator_code"],
            row["country_iso3"],
            row["year"],
        )
    )

    if not raw_rows and not allow_empty:
        raise EmptyExtractionError(
            endpoint=UNICEF_GLOBAL_DATA.endpoint_template,
            indicators=indicator_codes,
            start_year=start_year,
            end_year=end_year,
            source_name=UNICEF.name,
        )

    validate_observations(raw_rows, source_key=UNICEF.key)

    return _archive_and_load(
        raw_rows=raw_rows,
        source=UNICEF,
        dataset=UNICEF_GLOBAL_DATA,
        indicators=indicator_codes,
        start_year=start_year,
        end_year=end_year,
        retrieved_at=retrieved_at,
        vintage=resolved_vintage,
        run_id=resolved_run_id,
        raw_store=raw_store,
        dlt_pipeline=dlt_pipeline,
        pipeline_factory=make_unicef_pipeline,
        parquet_schema=UNICEF_PARQUET_SCHEMA,
        dlt_columns=UNICEF_COLUMNS,
        started_at=started_at,
    )


def make_ilostat_pipeline(
    pipeline_name: str = "ilostat_pipeline",
    dataset_name: str = "ilostat_dataset",
    destination: Any = "duckdb",
) -> dlt.Pipeline:
    """Create a dlt pipeline instance for ILOSTAT."""
    return dlt.pipeline(
        pipeline_name=pipeline_name,
        dataset_name=dataset_name,
        destination=destination,
        pipelines_dir=str(DLT_PIPELINES_DIR),
    )


def run_ilostat_ingestion(
    start_year: int = 2000,
    end_year: int = 2026,
    indicators: list[str] | tuple[str, ...] | None = None,
    vintage: date | None = None,
    run_id: str | None = None,
    raw_store: RawStore | None = None,
    dlt_pipeline: dlt.Pipeline | None = None,
    now: datetime | None = None,
    allow_empty: bool = False,
) -> IngestResult:
    """Ingest ILOSTAT labour market observations."""
    started_at = perf_counter()
    retrieved_at, resolved_run_id, resolved_vintage = _resolve_run_context(
        start_year=start_year,
        end_year=end_year,
        now=now,
        run_id=run_id,
    )
    if vintage is not None:
        resolved_vintage = vintage

    indicator_codes = resolve_ilostat_indicator_codes(indicators)
    raw_rows: list[dict[str, Any]] = []

    for row in ilostat_observations_resource(indicator_codes=indicator_codes):
        if start_year <= row["year"] <= end_year:
            raw_rows.append(row)

    raw_rows.sort(
        key=lambda row: (
            row["indicator_code"],
            row["country_iso3"],
            row["year"],
        )
    )

    if not raw_rows and not allow_empty:
        raise EmptyExtractionError(
            endpoint=ILOSTAT_DATA.endpoint_template,
            indicators=indicator_codes,
            start_year=start_year,
            end_year=end_year,
            source_name=ILOSTAT.name,
        )

    validate_observations(raw_rows, source_key=ILOSTAT.key)

    return _archive_and_load(
        raw_rows=raw_rows,
        source=ILOSTAT,
        dataset=ILOSTAT_DATA,
        indicators=indicator_codes,
        start_year=start_year,
        end_year=end_year,
        retrieved_at=retrieved_at,
        vintage=resolved_vintage,
        run_id=resolved_run_id,
        raw_store=raw_store,
        dlt_pipeline=dlt_pipeline,
        pipeline_factory=make_ilostat_pipeline,
        parquet_schema=ILOSTAT_PARQUET_SCHEMA,
        dlt_columns=ILOSTAT_COLUMNS,
        started_at=started_at,
    )


def make_faostat_pipeline(
    pipeline_name: str = "faostat_pipeline",
    dataset_name: str = "faostat_dataset",
    destination: Any = "duckdb",
) -> dlt.Pipeline:
    """Create a dlt pipeline instance for FAOSTAT."""
    return dlt.pipeline(
        pipeline_name=pipeline_name,
        dataset_name=dataset_name,
        destination=destination,
        pipelines_dir=str(DLT_PIPELINES_DIR),
    )


def run_faostat_ingestion(
    start_year: int = 2000,
    end_year: int = 2026,
    indicators: list[str] | tuple[str, ...] | None = None,
    vintage: date | None = None,
    run_id: str | None = None,
    raw_store: RawStore | None = None,
    dlt_pipeline: dlt.Pipeline | None = None,
    now: datetime | None = None,
    allow_empty: bool = False,
) -> IngestResult:
    """Ingest FAOSTAT food security and agriculture observations."""
    started_at = perf_counter()
    retrieved_at, resolved_run_id, resolved_vintage = _resolve_run_context(
        start_year=start_year,
        end_year=end_year,
        now=now,
        run_id=run_id,
    )
    if vintage is not None:
        resolved_vintage = vintage

    indicator_codes = resolve_faostat_indicator_codes(indicators)
    raw_rows: list[dict[str, Any]] = []

    for row in faostat_observations_resource(indicator_codes=indicator_codes):
        if start_year <= row["year"] <= end_year:
            raw_rows.append(row)

    raw_rows.sort(
        key=lambda row: (
            row["indicator_code"],
            row["country_iso3"],
            row["year"],
        )
    )

    if not raw_rows and not allow_empty:
        raise EmptyExtractionError(
            endpoint=FAOSTAT_DATA.endpoint_template,
            indicators=indicator_codes,
            start_year=start_year,
            end_year=end_year,
            source_name=FAOSTAT.name,
        )

    validate_observations(raw_rows, source_key=FAOSTAT.key)

    return _archive_and_load(
        raw_rows=raw_rows,
        source=FAOSTAT,
        dataset=FAOSTAT_DATA,
        indicators=indicator_codes,
        start_year=start_year,
        end_year=end_year,
        retrieved_at=retrieved_at,
        vintage=resolved_vintage,
        run_id=resolved_run_id,
        raw_store=raw_store,
        dlt_pipeline=dlt_pipeline,
        pipeline_factory=make_faostat_pipeline,
        parquet_schema=FAOSTAT_PARQUET_SCHEMA,
        dlt_columns=FAOSTAT_COLUMNS,
        started_at=started_at,
    )


# --- PIPELINE BUILDERS & RUNNERS FOR SOURCES 6 TO 10 ---

def _build_generic_pipeline(source_key: str) -> dlt.Pipeline:
    return dlt.pipeline(
        pipeline_name=f"{source_key}_pipeline",
        dataset_name=f"{source_key}_dataset",
        destination="duckdb",
        pipelines_dir=str(DLT_PIPELINES_DIR),
    )


def run_generic_source_ingestion(
    source_cfg: SourceConfig,
    dataset_cfg: DatasetConfig,
    resource_fn: Callable[..., Iterator[dict[str, Any]]],
    resolve_codes_fn: Callable[[Sequence[str] | None], Sequence[str]],
    parquet_schema: pa.Schema,
    columns: dict[str, Any],
    start_year: int = 2000,
    end_year: int = 2026,
    indicators: list[str] | tuple[str, ...] | None = None,
    vintage: date | None = None,
    run_id: str | None = None,
    raw_store: RawStore | None = None,
    dlt_pipeline: dlt.Pipeline | None = None,
    now: datetime | None = None,
    allow_empty: bool = False,
) -> IngestResult:
    started_at = perf_counter()
    retrieved_at, resolved_run_id, resolved_vintage = _resolve_run_context(
        start_year=start_year,
        end_year=end_year,
        now=now,
        run_id=run_id,
    )
    if vintage is not None:
        resolved_vintage = vintage

    indicator_codes = resolve_codes_fn(indicators)
    raw_rows: list[dict[str, Any]] = []

    for row in resource_fn(indicator_codes=indicator_codes):
        if start_year <= row["year"] <= end_year:
            raw_rows.append(row)

    raw_rows.sort(key=lambda r: (r["indicator_code"], r["country_iso3"], r["year"]))

    if not raw_rows and not allow_empty:
        raise EmptyExtractionError(
            endpoint=dataset_cfg.endpoint_template,
            indicators=indicator_codes,
            start_year=start_year,
            end_year=end_year,
            source_name=source_cfg.name,
        )

    validate_observations(raw_rows, source_key=source_cfg.key)

    return _archive_and_load(
        raw_rows=raw_rows,
        source=source_cfg,
        dataset=dataset_cfg,
        indicators=indicator_codes,
        start_year=start_year,
        end_year=end_year,
        retrieved_at=retrieved_at,
        vintage=resolved_vintage,
        run_id=resolved_run_id,
        raw_store=raw_store,
        dlt_pipeline=dlt_pipeline,
        pipeline_factory=lambda: _build_generic_pipeline(source_cfg.key),
        parquet_schema=parquet_schema,
        dlt_columns=columns,
        started_at=started_at,
    )


def run_who_ingestion(**kwargs: Any) -> IngestResult:
    return run_generic_source_ingestion(
        source_cfg=WHO,
        dataset_cfg=WHO_GHO,
        resource_fn=who_observations_resource,
        resolve_codes_fn=resolve_who_indicator_codes,
        parquet_schema=FAOSTAT_PARQUET_SCHEMA,
        columns=WHO_COLUMNS,
        **kwargs,
    )


def run_itu_ingestion(**kwargs: Any) -> IngestResult:
    return run_generic_source_ingestion(
        source_cfg=ITU,
        dataset_cfg=ITU_DATA,
        resource_fn=itu_observations_resource,
        resolve_codes_fn=resolve_itu_indicator_codes,
        parquet_schema=FAOSTAT_PARQUET_SCHEMA,
        columns=ITU_COLUMNS,
        **kwargs,
    )


def run_unesco_ingestion(**kwargs: Any) -> IngestResult:
    return run_generic_source_ingestion(
        source_cfg=UNESCO,
        dataset_cfg=UNESCO_DATA,
        resource_fn=unesco_observations_resource,
        resolve_codes_fn=resolve_unesco_indicator_codes,
        parquet_schema=FAOSTAT_PARQUET_SCHEMA,
        columns=UNESCO_COLUMNS,
        **kwargs,
    )


def run_comtrade_ingestion(**kwargs: Any) -> IngestResult:
    return run_generic_source_ingestion(
        source_cfg=COMTRADE,
        dataset_cfg=COMTRADE_DATA,
        resource_fn=comtrade_observations_resource,
        resolve_codes_fn=resolve_comtrade_indicator_codes,
        parquet_schema=FAOSTAT_PARQUET_SCHEMA,
        columns=COMTRADE_COLUMNS,
        **kwargs,
    )


def run_afdb_ingestion(**kwargs: Any) -> IngestResult:
    return run_generic_source_ingestion(
        source_cfg=AFDB,
        dataset_cfg=AFDB_DATA,
        resource_fn=afdb_observations_resource,
        resolve_codes_fn=resolve_afdb_indicator_codes,
        parquet_schema=FAOSTAT_PARQUET_SCHEMA,
        columns=AFDB_COLUMNS,
        **kwargs,
    )
