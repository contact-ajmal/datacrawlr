"""Model ↔ dataset link harvester tests.

Lives under tests/enrichment (sibling of test_model_enrichment) so
the shared ``conftest`` fixtures from tests/db are visible via the
shared session pattern.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from datacrawlr.db.repositories.model import ModelRepository
from datacrawlr.enrichment.dataset_linker import (
    CONFIDENCE_CARD,
    CONFIDENCE_README,
    ModelDatasetLinker,
)
from datacrawlr.models.dataset import Dataset
from datacrawlr.models.enums import (
    AccessType,
    LicenseType,
    MLTask,
    Modality,
    ModelAccessType,
    ModelRelationKind,
    ModelSourcePlatform,
    SourcePlatform,
)
from datacrawlr.models.model_card import Model
from datacrawlr.models.orm import DatasetRow, ModelDatasetLink

pytestmark = pytest.mark.asyncio


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------


def _make_dataset(**overrides: Any) -> Dataset:
    """Build a Dataset whose slug matches our HF adapter's naming."""
    now = datetime.now(UTC)
    base: dict[str, Any] = {
        "dataset_id": str(uuid.uuid4()),
        "slug": "hf-wikitext",
        "name": "wikitext",
        "description": "Wikipedia text corpus.",
        "source_platform": "huggingface",
        "source_url": "https://huggingface.co/datasets/wikitext",
        "source_native_id": "wikitext",
        "license": "cc-by-sa-3.0",
        "license_type": LicenseType.PERMISSIVE,
        "access_type": AccessType.PUBLIC,
        "tags": ["language-modeling"],
        "modality": Modality.TEXT,
        "ml_task": [MLTask.GENERATION],
        "indexed_at": now,
        "last_seen_at": now,
    }
    base.update(overrides)
    return Dataset.model_validate(base)


def _make_model(**overrides: Any) -> Model:
    now = datetime.now(UTC)
    base: dict[str, Any] = {
        "model_id": str(uuid.uuid4()),
        "slug": f"hf-test-{uuid.uuid4().hex[:8]}",
        "name": "test/model",
        "description": "A test model.",
        "source_platform": ModelSourcePlatform.HUGGINGFACE,
        "source_url": "https://huggingface.co/test/model",
        "source_native_id": f"test/{uuid.uuid4().hex[:8]}",
        "access_type": AccessType.PUBLIC,
        "model_access": ModelAccessType.OPEN_WEIGHTS,
        "organization": "test-org",
        "parameters": 7_000_000_000,
        "indexed_at": now,
        "last_seen_at": now,
    }
    base.update(overrides)
    return Model.model_validate(base)


async def _seed_dataset(
    session: AsyncSession, **overrides: Any
) -> DatasetRow:
    """Insert a DatasetRow that the linker can find by slug."""
    now = datetime.now(UTC)
    overrides.setdefault("slug", "hf-wikitext")
    overrides.setdefault("name", "wikitext")
    overrides.setdefault("description", "Wikipedia text corpus.")
    overrides.setdefault("source_platform", SourcePlatform.HUGGINGFACE.value)
    overrides.setdefault(
        "source_url",
        f"https://huggingface.co/datasets/{overrides.get('slug')}",
    )
    overrides.setdefault(
        "source_native_id", overrides.get("slug", "wikitext")
    )
    overrides.setdefault("license", "cc-by-sa-3.0")
    overrides.setdefault("license_type", LicenseType.PERMISSIVE.value)
    overrides.setdefault("access_type", AccessType.PUBLIC.value)
    overrides.setdefault("modality", Modality.TEXT.value)
    overrides.setdefault("indexed_at", now)
    overrides.setdefault("last_seen_at", now)
    row = DatasetRow(**overrides)
    session.add(row)
    await session.flush()
    return row


async def _persist_model(session: AsyncSession, model: Model) -> uuid.UUID:
    """Persist a Model through ModelRepository and return its id."""
    repo = ModelRepository()
    row, _ = await repo.upsert_by_source(session, model)
    return row.id


# --------------------------------------------------------------------------
# Card-list path
# --------------------------------------------------------------------------


async def test_card_slugs_create_trained_on_links(session: AsyncSession) -> None:
    """``cardData.datasets=['wikitext','c4']`` lands 2 trained-on links
    when both datasets are indexed."""
    wikitext = await _seed_dataset(session, slug="hf-wikitext", name="wikitext")
    c4 = await _seed_dataset(
        session,
        slug="hf-allenai-c4",
        name="C4",
        source_native_id="allenai/c4",
    )
    model = _make_model(
        trained_on_dataset_slugs=["wikitext", "allenai/c4"],
    )
    model_id = await _persist_model(session, model)

    linker = ModelDatasetLinker()
    written = await linker.link(model, session, model_row_id=model_id)
    assert written == 2

    links_stmt = select(ModelDatasetLink).where(
        ModelDatasetLink.model_id == model_id
    )
    links = list((await session.execute(links_stmt)).scalars().all())
    assert {link.dataset_id for link in links} == {wikitext.id, c4.id}
    for link in links:
        assert link.relation_kind == ModelRelationKind.TRAINED_ON
        assert link.confidence == CONFIDENCE_CARD
        assert link.source == "hf-card"


async def test_missing_dataset_does_not_fail_enrichment(
    session: AsyncSession,
) -> None:
    """Card-supplied slug that doesn't exist in our DB is logged + skipped."""
    await _seed_dataset(session, slug="hf-wikitext", name="wikitext")
    model = _make_model(
        trained_on_dataset_slugs=["wikitext", "never-indexed-elsewhere"],
    )
    model_id = await _persist_model(session, model)

    linker = ModelDatasetLinker()
    written = await linker.link(model, session, model_row_id=model_id)
    assert written == 1  # only wikitext matched


async def test_finetuned_slugs_use_finetuned_relation(
    session: AsyncSession,
) -> None:
    """``cardData.finetuned_on`` lands as ``finetuned-on`` not ``trained-on``."""
    await _seed_dataset(
        session, slug="hf-databricks-dolly-15k", name="Dolly 15k"
    )
    model = _make_model(
        finetuned_on_dataset_slugs=["databricks/dolly-15k"],
    )
    model_id = await _persist_model(session, model)
    linker = ModelDatasetLinker()
    written = await linker.link(model, session, model_row_id=model_id)
    assert written == 1
    link = (
        await session.execute(
            select(ModelDatasetLink).where(
                ModelDatasetLink.model_id == model_id
            )
        )
    ).scalar_one()
    assert link.relation_kind == ModelRelationKind.FINETUNED_ON


async def test_idempotent_relink_does_not_duplicate(
    session: AsyncSession,
) -> None:
    """Re-running the linker on the same model + same dataset → no new row."""
    await _seed_dataset(session, slug="hf-wikitext", name="wikitext")
    model = _make_model(trained_on_dataset_slugs=["wikitext"])
    model_id = await _persist_model(session, model)
    linker = ModelDatasetLinker()
    first = await linker.link(model, session, model_row_id=model_id)
    second = await linker.link(model, session, model_row_id=model_id)
    assert first == 1
    assert second == 0  # already at full confidence, no upgrade


# --------------------------------------------------------------------------
# README parser
# --------------------------------------------------------------------------


async def test_readme_url_creates_link(session: AsyncSession) -> None:
    """An ``https://huggingface.co/datasets/<id>`` URL in the README
    is resolved to our slug and a link gets written."""
    await _seed_dataset(session, slug="hf-allenai-c4", name="C4")
    model = _make_model(
        long_description=(
            "The model was pretrained on the C4 corpus. See "
            "https://huggingface.co/datasets/allenai/c4 for details."
        ),
    )
    model_id = await _persist_model(session, model)
    linker = ModelDatasetLinker()
    written = await linker.link(model, session, model_row_id=model_id)
    assert written >= 1
    link = (
        await session.execute(
            select(ModelDatasetLink).where(
                ModelDatasetLink.model_id == model_id
            )
        )
    ).scalars().first()
    assert link is not None
    assert link.source == "readme-parse"
    assert link.confidence == CONFIDENCE_README


async def test_readme_prose_fuzzy_matches_dataset(
    session: AsyncSession,
) -> None:
    """`trained on the CommonCrawl dataset` should fuzzy-match the
    Common Crawl dataset in our DB."""
    await _seed_dataset(
        session, slug="hf-common-crawl", name="Common Crawl"
    )
    model = _make_model(
        long_description="This model was trained on Common Crawl.",
    )
    model_id = await _persist_model(session, model)
    linker = ModelDatasetLinker()
    written = await linker.link(model, session, model_row_id=model_id)
    assert written == 1
    link = (
        await session.execute(
            select(ModelDatasetLink).where(
                ModelDatasetLink.model_id == model_id
            )
        )
    ).scalar_one()
    assert link.source == "readme-parse"


async def test_card_link_supersedes_readme_match(
    session: AsyncSession,
) -> None:
    """When the same dataset appears in both card AND README, the card
    link wins (higher confidence)."""
    await _seed_dataset(
        session, slug="hf-allenai-c4", name="C4"
    )
    model = _make_model(
        trained_on_dataset_slugs=["allenai/c4"],
        long_description=(
            "Pretrained on https://huggingface.co/datasets/allenai/c4."
        ),
    )
    model_id = await _persist_model(session, model)
    linker = ModelDatasetLinker()
    written = await linker.link(model, session, model_row_id=model_id)
    assert written == 1
    link = (
        await session.execute(
            select(ModelDatasetLink).where(
                ModelDatasetLink.model_id == model_id
            )
        )
    ).scalar_one()
    # Highest-confidence write wins; card lands first and the README
    # follow-up is rejected because the existing confidence is higher.
    assert link.source == "hf-card"
    assert link.confidence == CONFIDENCE_CARD
