"""Command-line interface for Phase 1 ingestion."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Callable, Sequence
from typing import Any

from ingest.sources.imf_weo import (
    resolve_indicator_codes as resolve_imf_indicator_codes,
)
from ingest.sources.worldbank import (
    resolve_indicator_codes as resolve_worldbank_indicator_codes,
)
from pipeline.config import get_wb_date_range


Runner = Callable[..., Any]


def _default_years() -> tuple[int, int]:
    start, end = get_wb_date_range().split(":", maxsplit=1)
    return int(start), int(end)


def _add_allow_empty_argument(
    parser: argparse.ArgumentParser,
) -> None:
    parser.add_argument(
        "--allow-empty",
        action="store_true",
        help=(
            "Archive an intentional empty extraction instead of "
            "failing"
        ),
    )


def build_parser() -> argparse.ArgumentParser:
    """Build the ingestion command parser."""
    default_start, default_end = _default_years()

    parser = argparse.ArgumentParser(
        prog="python -m ingest",
        description="Versioned raw-data ingestion",
    )
    commands = parser.add_subparsers(
        dest="command",
        required=True,
    )

    worldbank = commands.add_parser(
        "worldbank",
        help="Ingest World Bank WDI observations",
    )
    worldbank.add_argument(
        "--start-year",
        type=int,
        default=default_start,
    )
    worldbank.add_argument(
        "--end-year",
        type=int,
        default=default_end,
    )
    worldbank.add_argument(
        "--indicators",
        help=(
            "Comma-separated WDI codes or configured short names; "
            "defaults to all configured indicators"
        ),
    )
    _add_allow_empty_argument(worldbank)

    imf_weo = commands.add_parser(
        "imf_weo",
        help="Ingest IMF World Economic Outlook observations",
    )
    imf_weo.add_argument(
        "--start-year",
        type=int,
        required=True,
    )
    imf_weo.add_argument(
        "--end-year",
        type=int,
        required=True,
    )
    imf_weo.add_argument(
        "--indicators",
        help=(
            "Comma-separated configured WEO codes; defaults to all "
            "seven configured indicators"
        ),
    )
    _add_allow_empty_argument(imf_weo)

    return parser


def main(
    argv: Sequence[str] | None = None,
    *,
    runner: Runner | None = None,
) -> int:
    """Execute the requested ingestion command."""
    args = build_parser().parse_args(argv)

    if args.start_year > args.end_year:
        raise SystemExit(
            "--start-year must be lower than or equal to --end-year"
        )

    requested = (
        None
        if args.indicators is None
        else args.indicators.split(",")
    )

    from ingest.pipeline import (
        DuckDBLoadAfterArchiveError,
        EmptyExtractionError,
        run_imf_weo_ingestion,
        run_worldbank_ingestion,
    )

    if args.command == "worldbank":
        indicator_codes = resolve_worldbank_indicator_codes(
            requested
        )
        default_runner = run_worldbank_ingestion
        source = "worldbank"
        dataset = "wdi"
    else:
        indicator_codes = resolve_imf_indicator_codes(requested)
        default_runner = run_imf_weo_ingestion
        source = "imf"
        dataset = "weo"

    selected_runner = runner or default_runner

    try:
        result = selected_runner(
            start_year=args.start_year,
            end_year=args.end_year,
            indicators=indicator_codes,
            allow_empty=args.allow_empty,
        )
    except EmptyExtractionError as exc:
        print(
            json.dumps(
                {
                    "status": "error",
                    "error": "empty_extraction",
                    "message": str(exc),
                },
                ensure_ascii=False,
            ),
            file=sys.stderr,
        )
        return 1
    except DuckDBLoadAfterArchiveError as exc:
        print(
            json.dumps(
                {
                    "status": "error",
                    "error": "duckdb_load_failed",
                    "message": str(exc),
                    "archive_status": "valid",
                    "run_id": exc.run_id,
                    "vintage_dir": str(exc.vintage_dir),
                    "parquet_path": str(exc.parquet_path),
                    "manifest_path": str(exc.manifest_path),
                },
                ensure_ascii=False,
            ),
            file=sys.stderr,
        )
        return 1

    print(
        json.dumps(
            {
                "status": "ok",
                "source": source,
                "dataset": dataset,
                "run_id": result.run_id,
                "vintage_dir": str(result.vintage_dir),
                "parquet_path": str(result.parquet_path),
                "manifest_path": str(result.manifest_path),
                "row_count": result.row_count,
                "sha256": result.sha256,
                "reused_existing_file": (
                    result.reused_existing_file
                ),
                "duration_seconds": round(
                    result.duration_seconds,
                    3,
                ),
            },
            ensure_ascii=False,
        )
    )

    return 0
