"""CLI entry point for the OpenDataViz Pipeline."""

import sys
import logging
import time

from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from .extract import extract_all, extract_country_metadata
from .transform import transform_records
from .load import load_all
from .imputation import DataImputer
from .projection import Projector
from .quality import run_quality_checks
from .export import export_all, publish_snapshot
from .config import INDICATORS, DB_PATH, DASHBOARD_DATA_DIR

console = Console()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger("opendataviz")


def run_pipeline() -> None:
    """Run the full ETL pipeline: extract → transform → load."""
    console.print(Panel("🌍 [bold green]OpenDataViz Pipeline[/] — Extracting African Economic Data", expand=False))
    
    start = time.time()
    
    # Extract. Strict mode aborts the run when any World Bank indicator could
    # not be downloaded, so a partial dataset is never published.
    console.print("\n[bold cyan]Step 1/3:[/] Extracting from World Bank API...")
    raw_records = extract_all(strict=True)
    if not raw_records:
        console.print("[bold red]No records extracted! Aborting.[/]")
        sys.exit(1)
    
    import httpx
    with httpx.Client() as client:
        country_metadata = extract_country_metadata(client)
    
    # Transform
    console.print("\n[bold cyan]Step 2/3:[/] Transforming data...")
    data = transform_records(raw_records)
    
    # Load
    console.print("\n[bold cyan]Step 3/3:[/] Loading into DuckDB warehouse...")
    load_all(data, country_metadata)

    # Sync secondary sources (IMF, UNICEF, ILOSTAT, FAOSTAT, WHO, ITU, UNESCO, Comtrade, AfDB)
    console.print("\n[bold cyan]Step 3b:[/] Syncing multi-source connectors into DuckDB...")
    from .multi_source import sync_multi_sources_to_duckdb
    multi_count = sync_multi_sources_to_duckdb()
    console.print(f"[green]Multi-source facts upserted: {multi_count:,}[/]")
    
    elapsed = time.time() - start
    console.print(f"\n[bold green]✅ Pipeline complete in {elapsed:.1f}s[/]")
    
    # Summary table
    table = Table(title="Pipeline Summary")
    table.add_column("Metric", style="cyan")
    table.add_column("Value", style="green")
    table.add_row("Raw records", f"{len(raw_records):,}")
    table.add_row("Facts loaded", f"{len(data['facts']):,}")
    table.add_row("Countries", f"{len(data['dim_country'])}")
    table.add_row("Indicators", f"{len(data['dim_indicator'])}")
    table.add_row("Year range", f"{min(d['year'] for d in data['dim_date'])}-{max(d['year'] for d in data['dim_date'])}")
    console.print(table)


def run_imputation(method: str = "knn") -> None:
    """Fill missing values via ML imputation (KNN/Iterative), pole by pole."""
    console.print(Panel("🧩 [bold magenta]ML Imputation[/] — Filling Missing Values", expand=False))
    results = DataImputer().run_all(method=method)

    table = Table(title="Imputation Summary")
    table.add_column("Indicator", style="cyan")
    table.add_column("Missing", justify="right")
    table.add_column("Imputed", justify="right", style="green")
    table.add_column("Note", style="dim")
    for r in results:
        table.add_row(r.short_name, str(r.total_missing), str(r.imputed), r.skipped_reason or "")
    console.print(table)

    total_imputed = sum(r.imputed for r in results)
    total_missing = sum(r.total_missing for r in results)
    console.print(f"\n[bold green]✅ Imputed {total_imputed}/{total_missing} missing values[/]")


def run_projection() -> None:
    """Forecast five years per series with rolling-origin model selection."""
    console.print(Panel("\U0001f52e [bold blue]Projections[/] — Forecasting 5 Years Ahead", expand=False))
    results = Projector().run_all()

    table = Table(title="Projection Summary")
    table.add_column("Indicator", style="cyan")
    table.add_column("Countries Projected", justify="right", style="green")
    table.add_column("Skipped", justify="right", style="dim")
    table.add_column("Unreliable", justify="right", style="yellow")
    table.add_column("Implausible", justify="right", style="red")
    for r in results:
        table.add_row(
            r.short_name,
            str(r.countries_projected),
            str(r.countries_skipped),
            str(r.countries_unreliable),
            str(r.countries_implausible),
        )
    console.print(table)

    total_projected = sum(r.countries_projected for r in results)
    total_implausible = sum(r.countries_implausible for r in results)
    console.print(f"\n[bold green]✅ Generated projections for {total_projected} country/indicator pairs[/]")
    console.print(
        f"[yellow]{total_implausible} series flagged implausible "
        "(kept in base, hidden from publication)[/]"
    )


def run_quality() -> dict:
    """Run data quality checks."""
    console.print(Panel("🔍 [bold yellow]Data Quality Checks[/]", expand=False))
    report = run_quality_checks()
    
    console.print(f"\n[bold]Overall Score: {report['overall_score']}/100[/]")
    for dim_name, dim_data in report["dimensions"].items():
        emoji = "✅" if dim_data["score"] >= 80 else "⚠️" if dim_data["score"] >= 50 else "❌"
        console.print(f"  {emoji} {dim_name.title()}: {dim_data['score']}/100")
    
    return report


def run_export(quality_report: dict | None = None) -> None:
    """Export data for dashboard as one atomic, versioned snapshot."""
    console.print(Panel("📊 [bold blue]Exporting Dashboard Data[/]", expand=False))
    if quality_report is None:
        export_all()
        console.print("[bold green]✅ Dashboard data exported (legacy direct mode)[/]")
        return
    manifest = publish_snapshot(quality_report)
    console.print(
        "[bold green]✅ Dashboard data published as snapshot "
        f"{manifest['version']} ({manifest['sha256']['duckdb'][:12]})[/]"
    )


def missing_indicator_codes() -> list[str]:
    """Configured indicators that have no non-null fact in the warehouse yet."""
    import duckdb

    if not DB_PATH.exists():
        return list(INDICATORS)
    conn = duckdb.connect(str(DB_PATH), read_only=True)
    try:
        present = {
            row[0]
            for row in conn.execute(
                """
                SELECT DISTINCT di.indicator_code
                FROM fact_indicators f
                JOIN dim_indicator di ON di.indicator_key = f.indicator_key
                WHERE f.value IS NOT NULL
                """
            ).fetchall()
        }
    except duckdb.Error:
        present = set()
    finally:
        conn.close()
    return [code for code in INDICATORS if code not in present]


def run_backfill() -> None:
    """Extract, transform and load only the configured indicators missing in DuckDB.

    Unlike the full pipeline this leaves existing facts, secondary-source
    indicators and projections untouched, so it is safe to run when a new
    pole is added to ``pipeline/config.py``.
    """
    codes = missing_indicator_codes()
    if not codes:
        console.print("[green]All configured indicators already have data.[/]")
        return
    console.print(
        Panel(
            f"🌍 [bold green]Backfill[/] — Extracting {len(codes)} missing indicators",
            expand=False,
        )
    )
    start = time.time()
    raw_records = extract_all(codes=codes, strict=True)
    if not raw_records:
        console.print("[bold red]No records extracted![/]")
        sys.exit(1)
    data = transform_records(raw_records)
    import httpx
    with httpx.Client() as client:
        country_metadata = extract_country_metadata(client)
    load_all(data, country_metadata)
    console.print(
        f"[bold green]✅ Backfill complete in {time.time() - start:.1f}s "
        f"({len(set(codes))} indicators requested)[/]"
    )


def main() -> None:
    """Main entry point."""
    command = sys.argv[1] if len(sys.argv) > 1 else "all"
    
    if command == "extract":
        raw = extract_all(strict=True)
        console.print(f"Extracted {len(raw)} records")
    elif command == "backfill":
        run_backfill()
    elif command == "pipeline":
        run_pipeline()
    elif command == "impute":
        run_imputation()
    elif command == "project":
        run_projection()
    elif command == "quality":
        run_quality()
    elif command == "export":
        # Always refresh the quality report alongside the dashboard JSON:
        # health.last_quality_score and the agent's get_data_quality tool read
        # it from DASHBOARD_DATA_DIR, so an export without it would silently
        # leave both blank until the next full `all` run.
        report = run_quality()
        run_export(report)
    elif command == "snapshots":
        from . import snapshots
        snapshots.cli(["list"])
    elif command == "rollback":
        if len(sys.argv) < 3:
            console.print("[red]Usage: python -m pipeline.main rollback <version>[/]")
            sys.exit(1)
        from . import snapshots
        try:
            manifest = snapshots.rollback_snapshot(
                sys.argv[2],
                export_dir=DASHBOARD_DATA_DIR,
            )
        except snapshots.SnapshotError as exc:
            console.print(f"[red]Rollback refused: {exc}[/]")
            sys.exit(1)
        console.print(
            f"[bold green]✅ Rolled back to snapshot {manifest['version']} "
            f"({manifest['sha256']['duckdb'][:12]})[/]"
        )
    elif command == "all":
        run_pipeline()
        run_imputation()
        run_projection()
        report = run_quality()
        run_export(report)
    else:
        console.print(f"[red]Unknown command: {command}[/]")
        console.print(
            "Usage: python -m pipeline.main "
            "[all|pipeline|backfill|impute|project|quality|export|snapshots|rollback <version>]"
        )
        sys.exit(1)


if __name__ == "__main__":
    main()
