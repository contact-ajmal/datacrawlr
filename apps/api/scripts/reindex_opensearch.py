"""Reindex every dataset from postgres into OpenSearch.

Usage::

    uv run python -m scripts.reindex_opensearch          # incremental
    uv run python -m scripts.reindex_opensearch --clean  # drop + recreate
"""

from __future__ import annotations

import asyncio

import typer
from rich.console import Console

from datacrawlr.db.session import get_sessionmaker
from datacrawlr.search.indexer import DatasetIndexer
from datacrawlr.search.opensearch_client import (
    close_opensearch_client,
    get_opensearch_client,
)
from datacrawlr.utils.logger import get_logger

app = typer.Typer(add_completion=False, no_args_is_help=False)
console = Console()
log = get_logger(__name__)


@app.command()
def main(
    clean: bool = typer.Option(
        False,
        "--clean",
        help="Drop and recreate the index before reindexing.",
    ),
    batch_size: int = typer.Option(
        500, "--batch-size", help="How many datasets to bulk-index per request."
    ),
) -> None:
    """Bulk-reindex every dataset row into OpenSearch."""
    success, errors = asyncio.run(_run(clean=clean, batch_size=batch_size))
    console.print(
        f"[green]Done.[/green] indexed=[bold]{success}[/bold]  errors=[red]{errors}[/red]"
    )


async def _run(*, clean: bool, batch_size: int) -> tuple[int, int]:
    client = get_opensearch_client()
    indexer = DatasetIndexer(client)
    sm = get_sessionmaker()
    try:
        if clean:
            await indexer.drop_index()
        await indexer.ensure_index()
        async with sm() as session:
            return await indexer.reindex_all(session, batch_size=batch_size, refresh="wait_for")
    finally:
        await close_opensearch_client()


if __name__ == "__main__":  # pragma: no cover
    app()
