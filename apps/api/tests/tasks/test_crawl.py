"""Crawl orchestration tests.

We register fake ``BaseConnector`` subclasses against unused ``SourcePlatform``
values, drive ``_run_source_crawl_async`` directly, and assert against the
real ``crawl_logs`` / ``sources`` rows we wrote.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from datacrawlr.connectors import registry
from datacrawlr.connectors.base import (
    BaseConnector,
    ConnectorContext,
    ConnectorResult,
    RawDataset,
)
from datacrawlr.models.enums import SourcePlatform
from datacrawlr.models.orm import CrawlLogRow, SourceRow
from datacrawlr.tasks.crawl import _run_source_crawl_async, _tick_scheduler_async

# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture
def isolated_registry() -> Iterator[None]:
    snapshot = dict(registry._CONNECTORS)
    try:
        yield
    finally:
        registry._CONNECTORS.clear()
        registry._CONNECTORS.update(snapshot)


# ---------------------------------------------------------------------------
# Connector test doubles
# ---------------------------------------------------------------------------


def _scripted_connector(
    platform: SourcePlatform, batches: list[ConnectorResult]
) -> type[BaseConnector]:
    """Build a connector that yields each ConnectorResult in turn."""
    queue = list(batches)

    class _ScriptedConnector(BaseConnector):
        source_platform = platform
        source_name = f"scripted-{platform.value}"

        async def fetch_batch(
            self, ctx: ConnectorContext, batch_size: int = 100
        ) -> ConnectorResult:
            if not queue:
                return ConnectorResult(datasets=[], has_more=False)
            return queue.pop(0)

        async def fetch_one(self, source_native_id: str) -> RawDataset | None:
            return None

    _ScriptedConnector.__name__ = f"_ScriptedConnector_{platform.value}"
    return _ScriptedConnector


def _exploding_connector(platform: SourcePlatform) -> type[BaseConnector]:
    class _ExplodingConnector(BaseConnector):
        source_platform = platform
        source_name = f"exploding-{platform.value}"

        async def fetch_batch(
            self, ctx: ConnectorContext, batch_size: int = 100
        ) -> ConnectorResult:
            raise RuntimeError("upstream is on fire")

        async def fetch_one(self, source_native_id: str) -> RawDataset | None:
            return None

    _ExplodingConnector.__name__ = f"_ExplodingConnector_{platform.value}"
    return _ExplodingConnector


def _make_raw(platform: SourcePlatform, native_id: str) -> RawDataset:
    return RawDataset.model_validate(
        {
            "source_native_id": native_id,
            "source_platform": platform,
            "payload": {"id": native_id, "title": f"thing {native_id}"},
            "source_url": f"https://example.test/{native_id}",
        }
    )


async def _insert_source(
    session: AsyncSession,
    *,
    name: str,
    platform: SourcePlatform = SourcePlatform.OTHER,
    last_run_at: datetime | None = None,
    refresh_cadence_seconds: int = 3600,
    status: str = "active",
) -> SourceRow:
    row = SourceRow(
        name=name,
        platform=platform,
        base_url="https://example.test",
        refresh_cadence_seconds=refresh_cadence_seconds,
        rate_limit_rps=10.0,
        last_run_at=last_run_at,
        status=status,
    )
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return row


# ---------------------------------------------------------------------------
# Happy path
# ---------------------------------------------------------------------------


async def test_run_source_crawl_invokes_connector_and_persists(
    crawl_db: AsyncSession,
    isolated_registry: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    platform = SourcePlatform.OTHER
    _scripted_connector(
        platform,
        [
            ConnectorResult(
                datasets=[_make_raw(platform, "a"), _make_raw(platform, "b")],
                next_cursor="page-2",
                has_more=True,
            ),
            ConnectorResult(
                datasets=[_make_raw(platform, "c")],
                next_cursor=None,
                has_more=False,
            ),
        ],
    )

    source = await _insert_source(crawl_db, name=f"src-{uuid.uuid4().hex[:6]}")

    delay_calls: list[tuple[tuple[object, ...], dict[str, object]]] = []
    monkeypatch.setattr(
        "datacrawlr.tasks.crawl.normalize_dataset_task.delay",
        lambda *args, **kwargs: delay_calls.append((args, kwargs)),
    )

    result = await _run_source_crawl_async(source.id, batch_size=100, max_batches=10)

    assert result["status"] == "succeeded"
    assert result["datasets_seen"] == 3
    assert len(delay_calls) == 3

    # The crawl log was opened then closed in the ``succeeded`` state.
    closed_log = await crawl_db.get(CrawlLogRow, uuid.UUID(result["crawl_log_id"]))
    assert closed_log is not None
    assert closed_log.status == "succeeded"
    assert closed_log.datasets_seen == 3
    assert closed_log.finished_at is not None

    # The source's stored cursor advanced and last_success_at moved.
    # Expire the test session's identity map so we re-read from DB.
    refreshed = await crawl_db.get(SourceRow, source.id, populate_existing=True)
    assert refreshed is not None
    assert refreshed.config.get("last_cursor") is None  # second batch returned None
    assert refreshed.last_success_at is not None


async def test_run_source_crawl_respects_max_batches(
    crawl_db: AsyncSession,
    isolated_registry: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    platform = SourcePlatform.OTHER
    _scripted_connector(
        platform,
        [
            ConnectorResult(
                datasets=[_make_raw(platform, "a")],
                next_cursor="next",
                has_more=True,
            ),
            ConnectorResult(
                datasets=[_make_raw(platform, "b")],
                next_cursor="more",
                has_more=True,
            ),
        ],
    )
    source = await _insert_source(crawl_db, name=f"src-{uuid.uuid4().hex[:6]}")

    monkeypatch.setattr(
        "datacrawlr.tasks.crawl.normalize_dataset_task.delay",
        lambda *args, **kwargs: None,
    )

    result = await _run_source_crawl_async(source.id, batch_size=100, max_batches=1)

    assert result["datasets_seen"] == 1  # stopped after first batch
    refreshed = await crawl_db.get(SourceRow, source.id, populate_existing=True)
    assert refreshed is not None
    assert refreshed.config.get("last_cursor") == "next"


# ---------------------------------------------------------------------------
# Failure path
# ---------------------------------------------------------------------------


async def test_run_source_crawl_records_failure_and_reraises(
    crawl_db: AsyncSession,
    isolated_registry: None,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    platform = SourcePlatform.OTHER
    _exploding_connector(platform)
    source = await _insert_source(crawl_db, name=f"src-{uuid.uuid4().hex[:6]}")

    monkeypatch.setattr(
        "datacrawlr.tasks.crawl.normalize_dataset_task.delay",
        lambda *args, **kwargs: None,
    )

    with pytest.raises(RuntimeError, match="upstream is on fire"):
        await _run_source_crawl_async(source.id, batch_size=100, max_batches=1)

    # The crawl_log row was closed with status="failed" and a summary.
    rows = (
        (await crawl_db.execute(select(CrawlLogRow).where(CrawlLogRow.source_id == source.id)))
        .scalars()
        .all()
    )
    assert len(rows) == 1
    log_row = rows[0]
    assert log_row.status == "failed"
    assert log_row.error_summary is not None
    assert "upstream is on fire" in log_row.error_summary
    assert log_row.errors_count >= 1


# ---------------------------------------------------------------------------
# Tick scheduler
# ---------------------------------------------------------------------------


async def test_tick_scheduler_enqueues_only_due_sources(
    crawl_db: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # One source is due (long-overdue), one is fresh.
    long_overdue = await _insert_source(
        crawl_db,
        name=f"due-{uuid.uuid4().hex[:6]}",
        last_run_at=datetime.now(UTC) - timedelta(days=2),
        refresh_cadence_seconds=3600,
    )
    fresh = await _insert_source(
        crawl_db,
        name=f"fresh-{uuid.uuid4().hex[:6]}",
        last_run_at=datetime.now(UTC),
        refresh_cadence_seconds=3600,
    )

    enqueued: list[str] = []
    monkeypatch.setattr(
        "datacrawlr.tasks.crawl.run_source_crawl.delay",
        lambda source_id, *args, **kwargs: enqueued.append(str(source_id)),
    )

    result = await _tick_scheduler_async()

    assert str(long_overdue.id) in result["enqueued"]
    assert str(fresh.id) not in result["enqueued"]
    # Other sources may be due from earlier test artefacts; we only assert
    # *our* fresh one isn't enqueued.
    assert all(str(fresh.id) != q for q in enqueued)
