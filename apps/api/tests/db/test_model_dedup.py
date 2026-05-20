"""Cross-source Model dedup tests against a live Postgres.

Same skip-if-no-postgres contract as the other tests in
``tests/db/`` — shared fixtures live in ``tests/db/conftest.py``.

Coverage:
    * HF and OpenRouter rows for the same Llama-3.3-70B model collapse
      to one canonical row via the huggingface_repo anchor.
    * Merge keeps parameters/likes from the HF side and pricing /
      free_tier from the OpenRouter side.
    * A non-primary :class:`ModelSourceLink` is added for the merged-in
      source.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from datacrawlr.db.repositories.model import ModelRepository
from datacrawlr.models.enums import (
    AccessType,
    LicenseType,
    Modality,
    ModelAccessType,
    ModelSourcePlatform,
)
from datacrawlr.models.model_card import Model, ModelPricing
from datacrawlr.models.orm import ModelSourceLink

pytestmark = pytest.mark.asyncio


@pytest.fixture
def fake_repo() -> str:
    """Per-test unique repo id so tests don't collide with prior data
    left behind by the live OpenRouter / HF Models smoke runs."""
    suffix = uuid.uuid4().hex[:10]
    return f"test-org/test-llama-{suffix}"


def _make_hf_model(repo: str, **overrides: Any) -> Model:
    """Mimic what the HF Models adapter produces for an open-weights model."""
    now = datetime.now(UTC)
    org, _, _name = repo.partition("/")
    base: dict[str, Any] = {
        "model_id": str(uuid.uuid4()),
        "slug": f"hf-{repo.replace('/', '-')}",
        "name": repo,
        "description": "Synthetic open-weights model for dedup tests.",
        "source_platform": ModelSourcePlatform.HUGGINGFACE,
        "source_url": f"https://huggingface.co/{repo}",
        "source_native_id": repo,
        "access_type": AccessType.GATED,
        "model_access": ModelAccessType.OPEN_WEIGHTS,
        "organization": org,
        "model_family": "llama",
        "modalities_input": [Modality.TEXT],
        "modalities_output": [Modality.TEXT],
        "parameters": 70_000_000_000,
        "context_window": 128_000,
        "huggingface_repo": repo.lower(),
        "downloads_count": 1_400_000,
        "likes_count": 2_500,
        "metadata_quality_score": 80.0,
        "indexed_at": now,
        "last_seen_at": now,
    }
    base.update(overrides)
    return Model.model_validate(base)


def _make_openrouter_model(repo: str, **overrides: Any) -> Model:
    """Mimic the OpenRouter adapter producing a row anchored to ``repo``."""
    now = datetime.now(UTC)
    org, _, name = repo.partition("/")
    base: dict[str, Any] = {
        "model_id": str(uuid.uuid4()),
        "slug": f"or-{repo.replace('/', '-')}",
        "name": name,
        "description": "Synthetic OpenRouter row for the same model.",
        "source_platform": ModelSourcePlatform.OPENROUTER,
        "source_url": f"https://openrouter.ai/{repo}",
        "source_native_id": repo,
        "access_type": AccessType.PUBLIC,
        "model_access": ModelAccessType.OPEN_WEIGHTS,
        "organization": org,
        "model_family": "llama",
        "modalities_input": [Modality.TEXT],
        "modalities_output": [Modality.TEXT],
        "context_window": 128_000,
        "huggingface_repo": repo.lower(),
        "license": "Llama Community License",
        "license_type": LicenseType.RESTRICTIVE,
        "pricing": ModelPricing(
            input_per_million_usd=0.59,
            output_per_million_usd=0.79,
        ),
        "free_tier_available": False,
        "metadata_quality_score": 70.0,
        "indexed_at": now,
        "last_seen_at": now,
    }
    base.update(overrides)
    return Model.model_validate(base)


async def test_hf_then_openrouter_collapse_via_huggingface_repo(
    session: AsyncSession,
    fake_repo: str,
) -> None:
    """First the HF model lands as primary; then the OpenRouter row
    merges in by matching ``huggingface_repo`` and a non-primary
    :class:`ModelSourceLink` gets attached."""
    repo = ModelRepository()

    hf = _make_hf_model(fake_repo)
    hf_row, hf_created = await repo.upsert_by_source(session, hf)
    assert hf_created is True

    openrouter = _make_openrouter_model(fake_repo)
    or_row, or_created = await repo.upsert_by_source(session, openrouter)
    assert or_created is False, "OpenRouter row should have merged into the HF row"
    assert or_row.id == hf_row.id

    # Pricing came from OpenRouter; parameters + downloads came from HF.
    assert or_row.pricing is not None
    assert or_row.pricing.get("input_per_million_usd") == 0.59
    assert or_row.pricing.get("output_per_million_usd") == 0.79
    assert or_row.parameters == 70_000_000_000
    assert or_row.downloads_count == 1_400_000
    assert or_row.likes_count == 2_500
    # License came in via the merge backfill (HF row had no license).
    assert or_row.license == "Llama Community License"

    # Source links: HF primary, OpenRouter secondary.
    links_stmt = select(ModelSourceLink).where(
        ModelSourceLink.model_id == hf_row.id
    )
    links = list((await session.execute(links_stmt)).scalars().all())
    assert len(links) == 2
    primary = [link for link in links if link.is_primary]
    assert len(primary) == 1
    assert primary[0].source_platform == "huggingface"
    others = [link for link in links if not link.is_primary]
    assert len(others) == 1
    assert others[0].source_platform == "openrouter"


async def test_openrouter_first_then_hf_still_collapses(
    session: AsyncSession,
    fake_repo: str,
) -> None:
    """Order-independence: OpenRouter row first, HF row second; same
    canonical row + both source links again."""
    repo = ModelRepository()

    or_row, _ = await repo.upsert_by_source(
        session, _make_openrouter_model(fake_repo)
    )
    hf_row, hf_created = await repo.upsert_by_source(
        session, _make_hf_model(fake_repo)
    )
    assert hf_created is False
    assert hf_row.id == or_row.id

    # parameters back-filled when HF merged into the existing OR row.
    assert hf_row.parameters == 70_000_000_000
    # Pricing originally came from OpenRouter (still there).
    assert hf_row.pricing is not None
    assert hf_row.pricing.get("input_per_million_usd") == 0.59


async def test_idempotent_resub_same_platform_does_not_double_link(
    session: AsyncSession,
    fake_repo: str,
) -> None:
    """Re-running the OpenRouter crawl twice does not create two source
    links for the same (platform, native_id) pair."""
    repo = ModelRepository()

    first, created_first = await repo.upsert_by_source(
        session, _make_openrouter_model(fake_repo)
    )
    assert created_first is True
    second, created_second = await repo.upsert_by_source(
        session, _make_openrouter_model(fake_repo)
    )
    assert created_second is False
    assert second.id == first.id

    links_stmt = select(ModelSourceLink).where(
        ModelSourceLink.model_id == first.id
    )
    links = list((await session.execute(links_stmt)).scalars().all())
    assert len(links) == 1
    assert links[0].source_platform == "openrouter"
