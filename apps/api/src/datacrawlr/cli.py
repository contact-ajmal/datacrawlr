"""Datacrawlr CLI entrypoint.

Wired as a project script (``datacrawlr = "datacrawlr.cli:app"``) and
exposed by ``python -m datacrawlr.cli`` inside containers.
"""

from __future__ import annotations

import asyncio
from typing import Any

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


# ---------------------------------------------------------------------------
# recompute-embeddings
# ---------------------------------------------------------------------------


@app.command("recompute-embeddings")
def recompute_embeddings_cmd(
    missing_only: bool = typer.Option(
        True,
        "--missing-only/--all",
        help="Only embed rows where embedding IS NULL (default) — or all rows.",
    ),
    model: str = typer.Option(
        "BAAI/bge-small-en-v1.5",
        "--model",
        help="SentenceTransformer checkpoint to use.",
    ),
    batch_size: int = typer.Option(
        50,
        "--batch-size",
        "-b",
        min=1,
        help="Sessions per commit. Lower values use less RAM, higher are faster.",
    ),
    limit: int | None = typer.Option(
        None,
        "--limit",
        help="Stop after embedding this many rows (useful for testing).",
    ),
) -> None:
    """(Re)compute embeddings for datasets in bulk.

    Loads the model once and iterates the datasets table in primary-key
    order. ``--missing-only`` (default) skips rows that already have an
    embedding; pass ``--all`` to re-embed everything after a model bump.
    """
    asyncio.run(
        _recompute_embeddings(
            missing_only=missing_only,
            model=model,
            batch_size=batch_size,
            limit=limit,
        )
    )


async def _recompute_embeddings(
    *,
    missing_only: bool,
    model: str,
    batch_size: int,
    limit: int | None,
) -> None:
    from sqlalchemy import func, select

    from datacrawlr.enrichment.embedding import EmbeddingEnricher
    from datacrawlr.models.dataset import Dataset
    from datacrawlr.models.orm import DatasetRow

    sm = get_sessionmaker()
    enricher = EmbeddingEnricher(model)

    async with sm() as session:
        count_stmt = select(func.count()).select_from(DatasetRow)
        if missing_only:
            count_stmt = count_stmt.where(DatasetRow.embedding.is_(None))
        total = (await session.execute(count_stmt)).scalar_one()

    if total == 0:
        console.print("[green]nothing to embed.[/]")
        return

    console.print(
        f"Embedding [bold]{total}[/] dataset(s) with [cyan]{model}[/] "
        f"(batch_size={batch_size}{f', limit={limit}' if limit else ''})"
    )

    embedded = 0
    skipped = 0
    last_id: Any = None

    while True:
        async with sm() as session:
            stmt = select(DatasetRow).order_by(DatasetRow.id).limit(batch_size)
            if missing_only:
                stmt = stmt.where(DatasetRow.embedding.is_(None))
            if last_id is not None:
                stmt = stmt.where(DatasetRow.id > last_id)

            rows = list((await session.execute(stmt)).scalars().all())
            if not rows:
                break

            for row in rows:
                if limit is not None and embedded >= limit:
                    break
                dataset = Dataset.model_validate(row, from_attributes=True)
                enriched = await enricher.enrich(dataset)
                if enriched.embedding is None:
                    skipped += 1
                    continue
                row.embedding = enriched.embedding
                row.embedding_model_version = enriched.embedding_model_version
                embedded += 1

            await session.commit()
            last_id = rows[-1].id

        if limit is not None and embedded >= limit:
            break

    console.print(f"[green]done.[/] embedded={embedded} skipped={skipped} model={model}")


# ---------------------------------------------------------------------------
# dedup
# ---------------------------------------------------------------------------


@app.command()
def dedup(
    dry_run: bool = typer.Option(
        False,
        "--dry-run",
        help="Report likely duplicates without merging.",
    ),
    threshold: float = typer.Option(
        0.92,
        "--threshold",
        min=0.5,
        max=1.0,
        help="Title-similarity threshold for fuzzy matches (default 0.92).",
    ),
    limit: int = typer.Option(
        5_000,
        "--limit",
        help="Cap on rows scanned (newest first).",
    ),
    kind: str = typer.Option(
        "datasets",
        "--kind",
        help=(
            "Which entity index to dedup: 'datasets' (default) or 'models'."
        ),
    ),
) -> None:
    """Scan the canonical store for likely cross-source duplicates.

    For each candidate cluster reports the surviving (highest-quality)
    canonical row plus the sources we'd merge in. Without ``--dry-run``,
    performs the merges in-place.
    """
    if kind == "models":
        asyncio.run(
            _dedup_models(dry_run=dry_run, threshold=threshold, limit=limit)
        )
    elif kind == "datasets":
        asyncio.run(_dedup(dry_run=dry_run, threshold=threshold, limit=limit))
    else:
        console.print(
            f"[red]unknown --kind {kind!r} (expected 'datasets' or 'models')[/]"
        )
        raise typer.Exit(code=2)


async def _dedup(*, dry_run: bool, threshold: float, limit: int) -> None:
    from sqlalchemy import select

    from datacrawlr.models.dataset import Dataset
    from datacrawlr.models.orm import DatasetRow, DatasetSourceLink
    from datacrawlr.normalization.dedup import (
        Deduplicator,
        normalize_title,
        primary_creator_name,
        title_similarity,
    )

    sm = get_sessionmaker()
    dedup = Deduplicator()

    async with sm() as session:
        stmt = select(DatasetRow).order_by(DatasetRow.indexed_at.desc()).limit(limit)
        rows = list((await session.execute(stmt)).scalars().all())

    # Bucket by (modality, primary-creator) — cheap candidate narrowing
    # so we don't run O(n²) similarity on the full corpus.
    buckets: dict[tuple[str, str], list[DatasetRow]] = {}
    for row in rows:
        creator = primary_creator_name(row.creators)
        if not creator:
            continue
        key = (str(row.modality), creator.lower())
        buckets.setdefault(key, []).append(row)

    clusters: list[list[DatasetRow]] = []
    for members in buckets.values():
        if len(members) < 2:
            continue
        # Greedy clustering: pick the highest-quality survivor; everything
        # else within the bucket whose normalized title sims past
        # ``threshold`` joins its cluster.
        seen: set[Any] = set()
        for anchor in sorted(members, key=lambda r: -(r.metadata_quality_score or 0.0)):
            if anchor.id in seen:
                continue
            cluster = [anchor]
            anchor_norm = normalize_title(anchor.name)
            if not anchor_norm:
                continue
            for cand in members:
                if cand.id == anchor.id or cand.id in seen:
                    continue
                if title_similarity(anchor.name, cand.name) >= threshold:
                    cluster.append(cand)
                    seen.add(cand.id)
            if len(cluster) >= 2:
                seen.add(anchor.id)
                clusters.append(cluster)

    if not clusters:
        console.print("[green]no duplicate clusters detected[/]")
        return

    table = Table(title=f"Duplicate clusters ({len(clusters)})", header_style="bold")
    table.add_column("Survivor")
    table.add_column("Sources to merge", overflow="fold")
    table.add_column("Quality (high→low)")

    for cluster in clusters:
        survivor = cluster[0]
        losers = cluster[1:]
        table.add_row(
            f"{survivor.name}\n[dim]{survivor.source_platform}/{survivor.source_native_id}[/]",
            "\n".join(
                f"• {row.source_platform}/{row.source_native_id} — {row.name}" for row in losers
            ),
            " → ".join(f"{int(row.metadata_quality_score or 0)}" for row in cluster),
        )
    console.print(table)

    if dry_run:
        console.print("[yellow]dry-run[/]: pass without --dry-run to merge.")
        return

    # Perform merges. For each loser we:
    #   1. Build a synthetic Dataset from the loser's row (minimum
    #      fields needed by merge — the merger only reads the loser's
    #      content fields and source pair).
    #   2. Call Deduplicator.merge to fold it into the survivor + add a
    #      non-primary link.
    #   3. Re-target any existing source links from the loser to the
    #      survivor (recording ``merged_from``), then delete the loser
    #      row. Cascade on the FK cleans up dangling references.
    async with sm() as session:
        merged_count = 0
        for cluster in clusters:
            survivor_row = await session.get(DatasetRow, cluster[0].id)
            if survivor_row is None:
                continue
            for loser_proxy in cluster[1:]:
                loser = await session.get(DatasetRow, loser_proxy.id)
                if loser is None:
                    continue
                synthetic = Dataset.model_validate(_row_to_dict(loser))
                await dedup.merge(session, survivor_row, synthetic)

                # Move every link previously pointing at the loser to the
                # survivor, recording ``merged_from`` for the audit trail.
                links_stmt = select(DatasetSourceLink).where(
                    DatasetSourceLink.dataset_id == loser.id
                )
                for link in (await session.execute(links_stmt)).scalars().all():
                    link.merged_from = loser.id
                    link.dataset_id = survivor_row.id
                    link.is_primary = False
                await session.flush()

                await session.delete(loser)
                merged_count += 1
        await session.commit()
    console.print(f"[green]merged {merged_count} duplicate row(s) into their survivors[/]")


def _row_to_dict(row: Any) -> dict[str, Any]:
    """Convert a :class:`DatasetRow` to a dict suitable for
    ``Dataset.model_validate``."""
    return {
        "dataset_id": str(row.id),
        "slug": row.slug,
        "name": row.name,
        "description": row.description,
        "long_description": row.long_description,
        "source_platform": row.source_platform,
        "source_url": row.source_url,
        "source_native_id": row.source_native_id,
        "download_url": row.download_url,
        "license": row.license,
        "license_type": row.license_type,
        "license_intelligence": row.license_intelligence,
        "access_type": row.access_type,
        "citation": row.citation,
        "doi": row.doi,
        "creators": row.creators,
        "organization": row.organization,
        "tags": row.tags,
        "modality": row.modality,
        "ml_task": row.ml_task,
        "domain": row.domain,
        "file_formats": row.file_formats,
        "language": row.language,
        "geographic_scope": row.geographic_scope,
        "size_bytes": row.size_bytes,
        "num_files": row.num_files,
        "num_rows": row.num_rows,
        "schema": row.schema,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
        "version": row.version,
        "update_frequency": row.update_frequency,
        "api_available": row.api_available,
        "benchmark_available": row.benchmark_available,
        "checksum": row.checksum,
        "metadata_quality_score": row.metadata_quality_score,
        "popularity_score": row.popularity_score,
        "freshness_score": row.freshness_score,
        "citations_count": row.citations_count,
        "downloads_count": row.downloads_count,
        "ai_summary": row.ai_summary,
        "ai_insights": row.ai_insights,
        "warnings": row.warnings,
        "derived_from": row.derived_from,
        "related_to": row.related_to,
        "indexed_at": row.indexed_at,
        "last_seen_at": row.last_seen_at,
    }


# ---------------------------------------------------------------------------
# dedup --kind=models
# ---------------------------------------------------------------------------


async def _dedup_models(
    *, dry_run: bool, threshold: float, limit: int
) -> None:
    """Cluster + merge model rows using the model-side dedup rules.

    Cluster anchors prefer rows that already carry a
    ``huggingface_repo`` since that's the strongest cross-source key
    we have. Without ``--dry-run`` we fold each loser into the
    survivor and migrate its source links.
    """
    from sqlalchemy import select

    from datacrawlr.models.model_card import Model
    from datacrawlr.models.orm import ModelRow, ModelSourceLink
    from datacrawlr.normalization.dedup import (
        normalize_title,
        title_similarity,
    )
    from datacrawlr.normalization.model_dedup import (
        FUZZY_NAME_THRESHOLD,
        ModelDeduplicator,
        _param_bucket_match,
    )

    sm = get_sessionmaker()
    dedup = ModelDeduplicator()

    async with sm() as session:
        stmt = select(ModelRow).order_by(ModelRow.indexed_at.desc()).limit(limit)
        rows = list((await session.execute(stmt)).scalars().all())

    # Bucket by (huggingface_repo) when present, else (organization).
    # Bucketing keeps the O(n²) similarity check confined to a few
    # dozen rows per group instead of every pair in the corpus.
    by_hf: dict[str, list[ModelRow]] = {}
    by_org: dict[str, list[ModelRow]] = {}
    for row in rows:
        if row.huggingface_repo:
            by_hf.setdefault(row.huggingface_repo, []).append(row)
        elif row.organization:
            by_org.setdefault(row.organization.lower(), []).append(row)

    clusters: list[list[ModelRow]] = []

    # 1) Exact huggingface_repo collisions are confident clusters.
    for repo_members in by_hf.values():
        if len(repo_members) >= 2:
            clusters.append(
                sorted(
                    repo_members,
                    key=lambda r: -(r.metadata_quality_score or 0.0),
                )
            )

    # 2) Within each org bucket, fall back to fuzzy name + param bucket.
    effective_threshold = max(threshold, FUZZY_NAME_THRESHOLD)
    for members in by_org.values():
        if len(members) < 2:
            continue
        seen: set[Any] = set()
        for anchor in sorted(
            members, key=lambda r: -(r.metadata_quality_score or 0.0)
        ):
            if anchor.id in seen:
                continue
            anchor_norm = normalize_title(anchor.name)
            if not anchor_norm:
                continue
            cluster = [anchor]
            for cand in members:
                if cand.id == anchor.id or cand.id in seen:
                    continue
                if title_similarity(anchor.name, cand.name) < effective_threshold:
                    continue
                if not _param_bucket_match(anchor.parameters, cand.parameters):
                    continue
                cluster.append(cand)
                seen.add(cand.id)
            if len(cluster) >= 2:
                seen.add(anchor.id)
                clusters.append(cluster)

    if not clusters:
        console.print("[green]no model duplicate clusters detected[/]")
        return

    table = Table(
        title=f"Model duplicate clusters ({len(clusters)})", header_style="bold"
    )
    table.add_column("Survivor")
    table.add_column("Sources to merge", overflow="fold")
    table.add_column("Quality (high→low)")
    for cluster in clusters:
        survivor = cluster[0]
        losers = cluster[1:]
        table.add_row(
            (
                f"{survivor.name}\n[dim]"
                f"{survivor.source_platform}/{survivor.source_native_id}[/]"
            ),
            "\n".join(
                f"• {r.source_platform}/{r.source_native_id} — {r.name}"
                for r in losers
            ),
            " → ".join(
                f"{int(r.metadata_quality_score or 0)}" for r in cluster
            ),
        )
    console.print(table)

    if dry_run:
        console.print("[yellow]dry-run[/]: pass without --dry-run to merge.")
        return

    async with sm() as session:
        merged_count = 0
        for cluster in clusters:
            survivor = await session.get(ModelRow, cluster[0].id)
            if survivor is None:
                continue
            for loser_proxy in cluster[1:]:
                loser = await session.get(ModelRow, loser_proxy.id)
                if loser is None:
                    continue
                synthetic = Model.model_validate(_model_row_to_dict(loser))
                await dedup.merge(session, survivor, synthetic)

                # Re-target source links the loser owned onto the survivor.
                links_stmt = select(ModelSourceLink).where(
                    ModelSourceLink.model_id == loser.id
                )
                for link in (await session.execute(links_stmt)).scalars().all():
                    link.merged_from = loser.id
                    link.model_id = survivor.id
                    link.is_primary = False
                await session.flush()

                await session.delete(loser)
                merged_count += 1
        await session.commit()
    console.print(
        f"[green]merged {merged_count} duplicate model row(s) into survivors[/]"
    )


def _model_row_to_dict(row: Any) -> dict[str, Any]:
    """Convert a :class:`ModelRow` to a dict suitable for
    ``Model.model_validate``."""
    return {
        "model_id": str(row.id),
        "slug": row.slug,
        "name": row.name,
        "description": row.description,
        "long_description": row.long_description,
        "source_platform": row.source_platform,
        "source_url": row.source_url,
        "source_native_id": row.source_native_id,
        "model_card_url": row.model_card_url,
        "license": row.license,
        "license_type": row.license_type,
        "license_intelligence": row.license_intelligence,
        "access_type": row.access_type,
        "model_access": row.model_access,
        "creators": row.creators,
        "organization": row.organization,
        "citation": row.citation,
        "doi": row.doi,
        "paper_url": row.paper_url,
        "tags": row.tags,
        "model_type": row.model_type,
        "model_family": row.model_family,
        "modalities_input": row.modalities_input,
        "modalities_output": row.modalities_output,
        "languages": row.languages,
        "parameters": row.parameters,
        "active_parameters": row.active_parameters,
        "context_window": row.context_window,
        "max_output_tokens": row.max_output_tokens,
        "architecture": row.architecture,
        "quantizations": row.quantizations,
        "base_model_slug": row.base_model_slug,
        "trained_on_dataset_slugs": row.trained_on_dataset_slugs,
        "finetuned_on_dataset_slugs": row.finetuned_on_dataset_slugs,
        "huggingface_repo": row.huggingface_repo,
        "pricing": row.pricing,
        "free_tier_available": row.free_tier_available,
        "composite_score": row.composite_score,
        "arena_elo": row.arena_elo,
        "released_at": row.released_at,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
        "version": row.version,
        "deprecated": row.deprecated,
        "deprecation_notice": row.deprecation_notice,
        "metadata_quality_score": row.metadata_quality_score,
        "popularity_score": row.popularity_score,
        "freshness_score": row.freshness_score,
        "downloads_count": row.downloads_count,
        "likes_count": row.likes_count,
        "indexed_at": row.indexed_at,
        "last_seen_at": row.last_seen_at,
    }


# ---------------------------------------------------------------------------
# generate-summaries
# ---------------------------------------------------------------------------


@app.command("generate-summaries")
def generate_summaries_cmd(
    missing_only: bool = typer.Option(
        True,
        "--missing-only/--all",
        help="Only summarize rows where ai_summary IS NULL (default) — or all rows.",
    ),
    batch_size: int = typer.Option(
        25,
        "--batch-size",
        "-b",
        min=1,
        help="Datasets per commit. Lower values bill less per crash.",
    ),
    limit: int | None = typer.Option(
        None,
        "--limit",
        help="Stop after this many successful summaries (handy for budget capping).",
    ),
    model: str | None = typer.Option(
        None,
        "--model",
        help=(
            "Override settings.LLM_MODEL for this run "
            "(e.g. 'deepseek/deepseek-r1:free' or 'meta-llama/llama-3.3-70b-instruct:free')."
        ),
    ),
) -> None:
    """Generate AI summaries + insights in bulk.

    Respects both budgets — the OpenRouter request-count
    :class:`LLMBudget` (20/min, 200/day defaults) and the paid-provider
    USD :class:`BudgetTracker`. When either gate denies a call the
    loop logs + skips that row; the next scheduled run picks it up.
    """
    asyncio.run(
        _generate_summaries(
            missing_only=missing_only,
            batch_size=batch_size,
            limit=limit,
            model_override=model,
        )
    )


async def _generate_summaries(
    *,
    missing_only: bool,
    batch_size: int,
    limit: int | None,
    model_override: str | None,
) -> None:
    from rich.progress import (
        BarColumn,
        MofNCompleteColumn,
        Progress,
        SpinnerColumn,
        TextColumn,
        TimeElapsedColumn,
    )
    from sqlalchemy import func, select

    from datacrawlr.enrichment.ai_summary import AISummaryEnricher
    from datacrawlr.enrichment.budget import BudgetTracker
    from datacrawlr.enrichment.llm_client import get_llm
    from datacrawlr.enrichment.rate_budget import LLMBudget
    from datacrawlr.models.dataset import Dataset
    from datacrawlr.models.orm import DatasetRow

    settings = get_settings()
    sm = get_sessionmaker()
    client = get_llm()
    if model_override:
        client.model = model_override
    budget = BudgetTracker(daily_limit_usd=settings.llm_daily_budget_usd)
    rate_budget = LLMBudget()
    enricher = AISummaryEnricher(client=client, budget=budget, rate_budget=rate_budget)

    async with sm() as session:
        count_stmt = select(func.count()).select_from(DatasetRow)
        if missing_only:
            count_stmt = count_stmt.where(DatasetRow.ai_summary.is_(None))
        total = (await session.execute(count_stmt)).scalar_one()

    if total == 0:
        console.print("[green]nothing to summarize.[/]")
        return

    console.print(
        f"Summarizing [bold]{total}[/] dataset(s) via "
        f"[cyan]{settings.llm_provider}:{client.model}[/] "
        f"(req-budget {settings.llm_per_minute_budget}/min, "
        f"{settings.llm_daily_request_budget}/day; "
        f"usd-budget ${settings.llm_daily_budget_usd:.2f}/day)"
    )

    written = 0
    skipped = 0
    failed = 0
    last_id: Any = None
    target = min(total, limit) if limit is not None else total

    progress = Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        BarColumn(bar_width=None),
        MofNCompleteColumn(),
        TimeElapsedColumn(),
        console=console,
        transient=False,
    )

    with progress:
        bar = progress.add_task("Generating summaries", total=target)
        while True:
            async with sm() as session:
                stmt = select(DatasetRow).order_by(DatasetRow.id).limit(batch_size)
                if missing_only:
                    stmt = stmt.where(DatasetRow.ai_summary.is_(None))
                if last_id is not None:
                    stmt = stmt.where(DatasetRow.id > last_id)

                rows = list((await session.execute(stmt)).scalars().all())
                if not rows:
                    break

                budget_hit = False
                for row in rows:
                    if limit is not None and written >= limit:
                        break
                    if await budget.remaining() <= 0:
                        budget_hit = True
                        break
                    dataset = Dataset.model_validate(row, from_attributes=True)
                    try:
                        enriched = await enricher.enrich(dataset)
                    except Exception as exc:
                        failed += 1
                        log.warning("generate_summary_failed", slug=row.slug, error=str(exc))
                        progress.update(bar, advance=1)
                        continue
                    summary_same = enriched.ai_summary == row.ai_summary
                    insights_same = enriched.ai_insights == row.ai_insights
                    if summary_same and insights_same:
                        skipped += 1
                    else:
                        row.ai_summary = enriched.ai_summary
                        row.ai_insights = enriched.ai_insights
                        written += 1
                    progress.update(bar, advance=1)

                await session.commit()
                last_id = rows[-1].id

            if budget_hit:
                console.print(
                    "[yellow]daily USD budget exhausted — stopping. "
                    "Re-run tomorrow or raise LLM_DAILY_BUDGET_USD.[/]"
                )
                break
            if limit is not None and written >= limit:
                break

    rate_status = await rate_budget.status()
    console.print(
        f"[green]done.[/] summarized={written} skipped={skipped} "
        f"failed={failed} "
        f"day_used={rate_status.per_day_used}/{rate_status.per_day_limit} "
        f"usd_remaining=${(await budget.remaining()):.4f}"
    )


# ---------------------------------------------------------------------------
# rebuild-relationships
# ---------------------------------------------------------------------------


@app.command("rebuild-relationships")
def rebuild_relationships_cmd(
    include_similarity: bool = typer.Option(
        True,
        "--similarity/--no-similarity",
        help="Also emit vector-similarity edges (default on).",
    ),
    similarity_top_k: int = typer.Option(
        10,
        "--top-k",
        min=1,
        max=100,
        help="Neighbours per dataset for vector-similarity edges.",
    ),
    similarity_threshold: float = typer.Option(
        0.70,
        "--threshold",
        min=0.0,
        max=1.0,
        help="Cosine-similarity floor for similarity edges.",
    ),
    batch_size: int = typer.Option(
        100,
        "--batch-size",
        "-b",
        min=1,
        help="Datasets per commit. Smaller values keep memory low.",
    ),
    limit: int | None = typer.Option(
        None,
        "--limit",
        help="Stop after processing this many datasets (testing).",
    ),
) -> None:
    """Backfill the ``dataset_relationships`` table across every existing row.

    Re-runs the DOI-based :class:`RelationshipResolver` on every dataset
    and, unless ``--no-similarity`` is passed, also writes top-K cosine
    neighbours as :class:`EdgeKind.SIMILAR` edges. Idempotent — repeat
    runs only upgrade weights or add edges that didn't exist before.
    """
    asyncio.run(
        _rebuild_relationships(
            include_similarity=include_similarity,
            similarity_top_k=similarity_top_k,
            similarity_threshold=similarity_threshold,
            batch_size=batch_size,
            limit=limit,
        )
    )


async def _rebuild_relationships(
    *,
    include_similarity: bool,
    similarity_top_k: int,
    similarity_threshold: float,
    batch_size: int,
    limit: int | None,
) -> None:
    from sqlalchemy import func, select

    from datacrawlr.models.dataset import Dataset
    from datacrawlr.models.orm import DatasetRow
    from datacrawlr.normalization.relationships import RelationshipResolver
    from datacrawlr.normalization.similarity import SimilarityResolver

    sm = get_sessionmaker()
    doi_resolver = RelationshipResolver()
    sim_resolver = (
        SimilarityResolver(
            top_k=similarity_top_k,
            threshold=similarity_threshold,
        )
        if include_similarity
        else None
    )

    async with sm() as session:
        total = (
            await session.execute(select(func.count()).select_from(DatasetRow))
        ).scalar_one()

    if total == 0:
        console.print("[green]no datasets to process.[/]")
        return

    sim_block = (
        f", top_k={similarity_top_k}, threshold={similarity_threshold}"
        if include_similarity
        else ""
    )
    limit_block = f", limit={limit}" if limit else ""
    console.print(
        f"Rebuilding relationships across [bold]{total}[/] dataset(s) "
        f"(similarity={'on' if include_similarity else 'off'}"
        f"{sim_block}, batch_size={batch_size}{limit_block})"
    )

    processed = 0
    doi_edges = 0
    sim_edges = 0
    last_id: Any = None

    while True:
        async with sm() as session:
            stmt = select(DatasetRow).order_by(DatasetRow.id).limit(batch_size)
            if last_id is not None:
                stmt = stmt.where(DatasetRow.id > last_id)
            rows = list((await session.execute(stmt)).scalars().all())
            if not rows:
                break

            for row in rows:
                if limit is not None and processed >= limit:
                    break
                canonical = Dataset.model_validate(row, from_attributes=True)
                try:
                    doi_edges += await doi_resolver.resolve(session, canonical, row.id)
                except Exception as exc:
                    console.print(f"[yellow]doi resolve failed for {row.slug}: {exc}[/]")
                if sim_resolver is not None and row.embedding is not None:
                    try:
                        sim_edges += await sim_resolver.resolve(session, row.id)
                    except Exception as exc:
                        console.print(
                            f"[yellow]similarity resolve failed for {row.slug}: {exc}[/]"
                        )
                processed += 1

            await session.commit()
            last_id = rows[-1].id

        if limit is not None and processed >= limit:
            break

    console.print(
        f"[green]done.[/] processed={processed} doi_edges={doi_edges} sim_edges={sim_edges}"
    )


# ---------------------------------------------------------------------------
# seed-collections
# ---------------------------------------------------------------------------


@app.command("seed-collections")
def seed_collections_cmd() -> None:
    """Upsert curators + collections, repopulating each from live data.

    Idempotent. Run after a fresh deploy or after a big crawl when you
    want collection dataset lists to reflect the latest popularity ranks.
    """
    asyncio.run(_seed_collections())


async def _seed_collections() -> None:
    from datacrawlr.seed_collections import seed

    sm = get_sessionmaker()
    async with sm() as session:
        result = await seed(session)
    console.print(
        f"[green]done.[/] curators={result['curators']} "
        f"collections={result['collections']} "
        f"datasets_attached={result['datasets']}"
    )


# ---------------------------------------------------------------------------
# discover
# ---------------------------------------------------------------------------


@app.command("discover")
def discover_cmd(
    doi: str = typer.Option(
        ...,
        "--doi",
        help="Seed DOI (e.g. 10.5281/zenodo.1234) to expand from.",
    ),
    depth: int = typer.Option(
        1,
        "--depth",
        min=1,
        max=4,
        help="BFS depth — how many hops to follow.",
    ),
    max_expansions: int = typer.Option(
        50,
        "--max-expansions",
        min=1,
        max=1000,
        help="Total cap on resolved datasets per run.",
    ),
) -> None:
    """Walk the DOI citation graph outward from a seed DOI.

    The seed isn't required to already exist in our store — it's treated
    as a hop-0 reference. Newly-discovered DOIs are resolved, normalized,
    persisted, and connected to the seed via ``cites`` edges.
    """
    asyncio.run(_discover(doi=doi, depth=depth, max_expansions=max_expansions))


async def _discover(*, doi: str, depth: int, max_expansions: int) -> None:
    from datacrawlr.discovery.citation_graph import CitationGraph

    walker = CitationGraph(max_expansions=max_expansions)
    result = await walker.expand(seed_dois=[doi], depth=depth)
    console.print(
        f"[green]done.[/] seeds={result.seeds} resolved={result.resolved} "
        f"persisted={result.persisted} edges={result.edges_written} "
        f"skipped_known={result.skipped_already_known} failed={result.failed}"
    )


# ---------------------------------------------------------------------------
# harvest-benchmarks
# ---------------------------------------------------------------------------


@app.command("harvest-benchmarks")
def harvest_benchmarks_cmd(
    source: str = typer.Option(
        "Open LLM Leaderboard",
        "--source",
        help="Benchmark connector source_name (default: Open LLM Leaderboard).",
    ),
    batch_size: int = typer.Option(
        500,
        "--batch-size",
        "-b",
        min=1,
        help="Scores emitted per batch fetch.",
    ),
) -> None:
    """Pull benchmark scores from a published leaderboard dataset.

    Streams the leaderboard's HF dataset, normalizes each score row,
    looks up the matching model by ``huggingface_repo``, and upserts
    into ``benchmark_scores``. Scores for models we haven't indexed
    yet are silently skipped — they'll get picked up on the next
    harvest once the HF Models crawler catches the row.
    """
    asyncio.run(_harvest_benchmarks(source=source, batch_size=batch_size))


async def _harvest_benchmarks(*, source: str, batch_size: int) -> None:
    import uuid as _uuid

    from datacrawlr.compliance.rate_limit import RateLimiter
    from datacrawlr.connectors.base import ConnectorContext
    from datacrawlr.connectors.registry import get_benchmark_connector
    from datacrawlr.tasks.benchmarks import _normalize_benchmark_async
    from datacrawlr.utils.http import HttpClient

    try:
        connector_cls = get_benchmark_connector(source)
    except Exception as exc:
        console.print(f"[red]no benchmark connector named {source!r}[/]: {exc}")
        raise typer.Exit(code=2) from exc

    # Look up the SourceRow so the connector inherits its config + last_run_at.
    sm = get_sessionmaker()
    async with sm() as session:
        row = await SourceRepository().get_by_name(session, source)

    rate_limiter = RateLimiter(rps=row.rate_limit_rps if row else 1.0)
    async with HttpClient(
        base_url=row.base_url if row else "https://huggingface.co"
    ) as http:
        connector = connector_cls(
            http,
            rate_limiter,
            source_config=dict(row.config or {}) if row else {},
        )
        ctx = ConnectorContext(
            source_id=row.id if row else _uuid.uuid4(),
            last_run_at=row.last_success_at if row else None,
            cursor=None,
            config=dict(row.config or {}) if row else {},
        )
        result = await connector.fetch_batch(ctx, batch_size=batch_size)

    console.print(
        f"fetched [bold]{len(result.scores)}[/] benchmark scores "
        f"from [cyan]{source}[/]"
    )
    persisted = 0
    skipped = 0
    for raw in result.scores:
        outcome = await _normalize_benchmark_async(raw.model_dump(mode="json"))
        if outcome.get("status") == "ok":
            persisted += 1
        else:
            skipped += 1
    console.print(
        f"persisted={persisted} skipped_unknown_model={skipped}"
    )


# ---------------------------------------------------------------------------
# generate-model-summaries / recompute-model-embeddings
# ---------------------------------------------------------------------------


@app.command("generate-model-summaries")
def generate_model_summaries_cmd(
    missing_only: bool = typer.Option(
        True,
        "--missing-only/--all",
        help="Only summarize models where ai_summary IS NULL (default).",
    ),
    limit: int | None = typer.Option(
        None,
        "--limit",
        help="Stop after this many models (handy for free-tier rationing).",
    ),
) -> None:
    """Run the model enrichment chain to populate ``ai_summary`` + insights.

    Uses the same OpenRouter / LLMBudget infrastructure as the
    dataset summary job; commercial-API spend and free-tier request
    counts share one process-wide budget across both jobs.

    Free-tier note: at the default 200 req/day cap, backfilling a
    fresh model index of ~5,000 entries takes roughly 25 days. Add a
    funded OpenRouter key + paid LLM_MODEL if you need this sooner.
    """
    asyncio.run(_run_model_enrich(missing_only=missing_only, limit=limit))


@app.command("recompute-model-embeddings")
def recompute_model_embeddings_cmd(
    missing_only: bool = typer.Option(
        True,
        "--missing-only/--all",
        help="Only embed models where embedding IS NULL (default).",
    ),
    limit: int | None = typer.Option(
        None,
        "--limit",
        help="Stop after this many models.",
    ),
) -> None:
    """Re-run the embedding stage of the model enrichment chain.

    Useful after swapping the SentenceTransformer model — pass
    ``--all`` to re-embed everything against the new checkpoint.
    """
    asyncio.run(_run_model_enrich(missing_only=missing_only, limit=limit))


async def _run_model_enrich(*, missing_only: bool, limit: int | None) -> None:
    from sqlalchemy import func, select

    from datacrawlr.models.orm import ModelRow
    from datacrawlr.tasks.enrich import _enrich_model_async

    sm = get_sessionmaker()
    async with sm() as session:
        stmt = select(ModelRow.id)
        if missing_only:
            stmt = stmt.where(ModelRow.ai_summary.is_(None))
        if limit is not None:
            stmt = stmt.limit(limit)
        count_stmt = select(func.count()).select_from(stmt.subquery())
        total = (await session.execute(count_stmt)).scalar_one()
        ids = list((await session.execute(stmt)).scalars().all())

    if not ids:
        console.print("[green]nothing to enrich.[/]")
        return

    console.print(
        f"Enriching [bold]{len(ids)}[/] of [bold]{total}[/] model(s); "
        "AI summary calls share the free-tier LLM budget with the dataset job."
    )

    enriched = 0
    skipped = 0
    failed = 0
    for model_id in ids:
        try:
            outcome = await _enrich_model_async(str(model_id))
        except Exception as exc:  # pragma: no cover — defensive
            failed += 1
            log.warning("model_enrich_failed", model_id=str(model_id), error=str(exc))
            continue
        if outcome.get("status") == "enriched":
            enriched += 1
        else:
            skipped += 1
    console.print(
        f"done. enriched={enriched} no-op={skipped} failed={failed}"
    )


# ---------------------------------------------------------------------------
# recompute-composite-ranks
# ---------------------------------------------------------------------------


@app.command("recompute-composite-ranks")
def recompute_composite_ranks_cmd() -> None:
    """Re-rank every model by ``composite_score`` and write composite_rank.

    Same code path the nightly Celery beat job runs. Useful as a
    manual trigger after a fresh benchmark harvest so the leaderboard
    UI reflects the new scores immediately.
    """
    from datacrawlr.tasks.benchmarks import _recompute_composite_ranks_async

    result = asyncio.run(_recompute_composite_ranks_async())
    console.print(
        f"[green]ranked[/] {result['ranked']} model(s); "
        f"cleared {result['cleared_stale']} stale rank(s)"
    )


if __name__ == "__main__":  # pragma: no cover
    app()
