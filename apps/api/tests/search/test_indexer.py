"""Integration tests for ``DatasetIndexer``.

Requires a reachable OpenSearch cluster — the conftest skips otherwise.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

import pytest

from datacrawlr.api.schemas.search import SearchFilters, UpdatedWithin
from datacrawlr.models.dataset import Dataset
from datacrawlr.models.enums import AccessType, LicenseType, MLTask, Modality
from datacrawlr.search.indexer import DatasetIndexer
from datacrawlr.search.query_builder import build_search_query

pytestmark = pytest.mark.asyncio


def _make_dataset(**overrides: Any) -> Dataset:
    now = datetime.now(UTC)
    base: dict[str, Any] = {
        "dataset_id": str(uuid.uuid4()),
        "slug": f"idx-test-{uuid.uuid4().hex[:8]}",
        "name": "Indexer Test Dataset",
        "description": "Synthetic dataset used by the OpenSearch indexer tests.",
        "source_platform": "huggingface",
        "source_url": "https://huggingface.co/datasets/idx-test",
        "source_native_id": f"idx-test/{uuid.uuid4().hex[:8]}",
        "license": "mit",
        "license_type": LicenseType.PERMISSIVE,
        "access_type": AccessType.PUBLIC,
        "tags": ["nlp", "qa"],
        "modality": Modality.TEXT,
        "ml_task": [MLTask.QA],
        "indexed_at": now,
        "last_seen_at": now,
        "popularity_score": 60.0,
        "metadata_quality_score": 80.0,
        "freshness_score": 70.0,
        "downloads_count": 250,
    }
    base.update(overrides)
    return Dataset.model_validate(base)


# ---------------------------------------------------------------------------
# Index lifecycle
# ---------------------------------------------------------------------------


async def test_ensure_index_creates_index_when_missing(indexer: DatasetIndexer) -> None:
    created = await indexer.ensure_index()
    assert created is True
    again = await indexer.ensure_index()
    assert again is False  # idempotent


# ---------------------------------------------------------------------------
# Single-doc round-trip
# ---------------------------------------------------------------------------


async def test_index_dataset_round_trips(indexer: DatasetIndexer) -> None:
    await indexer.ensure_index()
    dataset = _make_dataset(name="Round-trip dataset")

    result = await indexer.index_dataset(dataset, refresh="wait_for")
    assert result.get("result") in {"created", "updated"}

    doc = await indexer.get_dataset(dataset.slug)
    assert doc is not None
    assert doc["name"] == "Round-trip dataset"
    assert doc["modality"] == "text"
    assert doc["quality_score"] == 80.0
    # ``schema`` is renamed in the index mapping.
    assert "schema" not in doc
    # Embeddings are intentionally omitted from the index.
    assert "embedding" not in doc


async def test_delete_dataset_removes_doc(indexer: DatasetIndexer) -> None:
    await indexer.ensure_index()
    dataset = _make_dataset()
    await indexer.index_dataset(dataset, refresh="wait_for")

    deleted = await indexer.delete_dataset(dataset.slug, refresh="wait_for")
    assert deleted is True

    missing_again = await indexer.delete_dataset(dataset.slug)
    assert missing_again is False
    assert await indexer.get_dataset(dataset.slug) is None


# ---------------------------------------------------------------------------
# Bulk
# ---------------------------------------------------------------------------


async def test_bulk_indexing_handles_one_hundred_documents(
    indexer: DatasetIndexer,
) -> None:
    await indexer.ensure_index()
    datasets = [_make_dataset(name=f"Bulk #{i}") for i in range(100)]

    success, errors = await indexer.index_bulk(datasets, refresh="wait_for")
    assert success == 100
    assert errors == 0

    # Confirm via _count that all 100 docs are searchable.
    count_resp = await indexer.client.count(index=indexer.index_name)
    assert count_resp["count"] == 100


# ---------------------------------------------------------------------------
# Query builder shape
# ---------------------------------------------------------------------------


async def test_query_builder_shape() -> None:
    body = build_search_query(
        q="image classification",
        filters=SearchFilters(
            modality=[Modality.IMAGE],
            license_type=[LicenseType.PERMISSIVE],
            updated_within=UpdatedWithin.LAST_MONTH,
        ),
        sort="newest",
        page=2,
        page_size=25,
    )
    assert body["from"] == 25
    assert body["size"] == 25
    assert body["sort"][0] == {"updated_at": {"order": "desc", "missing": "_last"}}
    must = body["query"]["bool"]["must"]
    assert any("multi_match" in clause for clause in must)
    filters = body["query"]["bool"]["filter"]
    assert {"terms": {"modality": ["image"]}} in filters
    assert {"terms": {"license_type": ["permissive"]}} in filters
    aggs = body["aggs"]
    assert "modality" in aggs and "license_type" in aggs and "source_platform" in aggs
