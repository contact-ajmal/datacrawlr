"""Datacrawlr CLI entrypoint.

Wired as a project script (``datacrawlr = "datacrawlr.cli:app"``) and
exposed by ``python -m datacrawlr.cli`` inside containers.
"""

from __future__ import annotations

import asyncio

import typer
from rich.console import Console
from rich.table import Table

from datacrawlr import __version__ as app_version
from datacrawlr.connectors.registry import ConnectorRegistrationError, list_connectors
from datacrawlr.db.repositories.dataset import DatasetRepository
from datacrawlr.db.repositories.source import SourceRepository
from datacrawlr.db.session import get_engine, get_sessionmaker
from datacrawlr.models.enums import SourcePlatform
from datacrawlr.settings import get_settings
from datacrawlr.utils.logger import get_logger

app = typer.Typer(
    no_args_is_help=True,
    add_completion=False,
    help="Datacrawlr backend control plane.",
)
console = Console()
log = get_logger(__name__)


# ---------------------------------------------------------------------------
# crawl
# ---------------------------------------------------------------------------


@app.command()
def crawl(
    source: str = typer.Argument(..., help="Configured source name (see `list-sources`)."),
    max_batches: int = typer.Option(
        1, "--max-batches", "-n", min=1, help="Cap the number of batches fetched."
    ),
    batch_size: int = typer.Option(100, "--batch-size", "-b", min=1),
    dry_run: bool = typer.Option(False, "--dry-run"),
) -> None:
    """Run a one-off crawl of one source synchronously inside the API container."""
    if dry_run:
        console.print(
            f"[yellow]dry-run[/]: would crawl [bold]{source}[/] with "
            f"max_batches={max_batches} batch_size={batch_size}"
        )
        return

    result = asyncio.run(_crawl_one(source, max_batches=max_batches, batch_size=batch_size))
    console.print(result)


async def _crawl_one(name: str, *, max_batches: int, batch_size: int) -> dict[str, object]:
    sm = get_sessionmaker()
    sources = SourceRepository()
    async with sm() as session:
        source = await sources.get_by_name(session, name)
    if source is None:
        console.print(f"[red]source {name!r} not found[/]")
        raise typer.Exit(code=1)

    # Import lazily so the CLI starts even if Celery's import side-effects
    # haven't been wired (e.g. running under non-broker dev shells).
    from datacrawlr.tasks.crawl import _run_source_crawl_async

    try:
        return await _run_source_crawl_async(
            source.id, batch_size=batch_size, max_batches=max_batches
        )
    except ConnectorRegistrationError as exc:
        console.print(f"[red]no connector for platform {source.platform!r}[/]: {exc}")
        raise typer.Exit(code=2) from exc


# ---------------------------------------------------------------------------
# list-sources
# ---------------------------------------------------------------------------


@app.command("list-sources")
def list_sources_cmd() -> None:
    """List registered sources and which connectors are wired up."""
    asyncio.run(_list_sources())


async def _list_sources() -> None:
    sm = get_sessionmaker()
    async with sm() as session:
        rows = await SourceRepository().list(session, limit=500)

    connectors = list_connectors()
    table = Table(title="Sources", header_style="bold")
    table.add_column("Name")
    table.add_column("Platform")
    table.add_column("Status")
    table.add_column("Last run")
    table.add_column("Connector?")

    for row in rows:
        platform = (
            row.platform.value if isinstance(row.platform, SourcePlatform) else str(row.platform)
        )
        has_connector = "yes" if row.platform in connectors else "no"
        table.add_row(
            row.name,
            platform,
            row.status,
            str(row.last_run_at) if row.last_run_at else "-",
            has_connector,
        )
    console.print(table)


# ---------------------------------------------------------------------------
# health
# ---------------------------------------------------------------------------


@app.command()
def health() -> None:
    """Probe each backend dependency and print a quick status report."""
    asyncio.run(_health())


async def _health() -> None:
    settings = get_settings()
    table = Table(title=f"datacrawlr-api {app_version} ({settings.app_env})", header_style="bold")
    table.add_column("Dependency")
    table.add_column("Status")
    table.add_column("Detail")

    # Postgres
    try:
        from sqlalchemy import text

        engine = get_engine()
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        table.add_row("postgres", "[green]ok[/]", str(engine.url).rsplit("@", 1)[-1])
    except Exception as exc:
        table.add_row("postgres", "[red]error[/]", str(exc))

    # Redis
    try:
        import redis.asyncio as redis

        client = redis.Redis.from_url(str(settings.redis_url))
        try:
            await client.ping()
            table.add_row("redis", "[green]ok[/]", str(settings.redis_url))
        finally:
            await client.aclose()
    except Exception as exc:
        table.add_row("redis", "[red]error[/]", str(exc))

    # OpenSearch
    try:
        import httpx

        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.get(f"{str(settings.opensearch_url).rstrip('/')}/_cluster/health")
            resp.raise_for_status()
        table.add_row("opensearch", "[green]ok[/]", str(settings.opensearch_url))
    except Exception as exc:
        table.add_row("opensearch", "[red]error[/]", str(exc))

    console.print(table)


# ---------------------------------------------------------------------------
# stats
# ---------------------------------------------------------------------------


@app.command("seed-sources")
def seed_sources_cmd() -> None:
    """Upsert the seed list of sources into the ``sources`` table."""
    from datacrawlr.seed import run

    run()


@app.command()
def stats() -> None:
    """Print dataset / source aggregates."""
    asyncio.run(_stats())


async def _stats() -> None:
    sm = get_sessionmaker()
    async with sm() as session:
        result = await DatasetRepository().stats(session)

    console.print(f"[bold]Total datasets:[/] {result['total_datasets']}")
    console.print(f"[bold]Total sources:[/]  {result['total_sources']}")
    console.print(f"[bold]Last indexed:[/]   {result['last_indexed_at']}")

    by_platform_table = Table(title="By source platform", header_style="bold")
    by_platform_table.add_column("Platform")
    by_platform_table.add_column("Count", justify="right")
    for platform, count in sorted(result["by_source_platform"].items()):
        by_platform_table.add_row(str(platform), str(count))
    console.print(by_platform_table)

    by_modality_table = Table(title="By modality", header_style="bold")
    by_modality_table.add_column("Modality")
    by_modality_table.add_column("Count", justify="right")
    for modality, count in sorted(result["by_modality"].items()):
        by_modality_table.add_row(str(modality), str(count))
    console.print(by_modality_table)


if __name__ == "__main__":  # pragma: no cover
    app()
