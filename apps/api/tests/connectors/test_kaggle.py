"""Kaggle connector + adapter tests.

We swap a single ``httpx.MockTransport`` into the shared ``HttpClient``
so connector batches resolve against fixture JSON instead of the live
Kaggle API. Auth handling, skip rules, and adapter field mapping all
get verified end-to-end without leaving the test process.
"""

from __future__ import annotations

import base64
import uuid
from collections.abc import Iterator
from typing import Any

import httpx
import pytest

from datacrawlr.compliance.rate_limit import RateLimiter
from datacrawlr.connectors.base import ConnectorContext, RawDataset
from datacrawlr.connectors.kaggle import KaggleConnector
from datacrawlr.models.enums import (
    AccessType,
    LicenseType,
    Modality,
    SourcePlatform,
)
from datacrawlr.normalization.adapters.kaggle import adapt
from datacrawlr.settings import get_settings
from datacrawlr.utils.http import HttpClient

# --------------------------------------------------------------------------
# Fixtures
# --------------------------------------------------------------------------


def _entry(
    *,
    ref: str = "kaggle-owner/cool-dataset",
    title: str = "Cool Dataset",
    subtitle: str = "A small benchmark dataset.",
    license_name: str = "CC0",
    tags: list[Any] | None = None,
    total_bytes: int = 5_000_000,
    votes: int = 120,
    downloads: int = 3_400,
    views: int = 21_000,
    last_updated: str = "2026-04-21T10:11:12Z",
    is_private: bool = False,
    is_competition: bool = False,
    requires_auth: bool = False,
    categories: list[Any] | None = None,
    files: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return {
        "ref": ref,
        "title": title,
        "subtitle": subtitle,
        "description": "Full long-form description of the dataset.",
        "ownerName": "Kaggle Owner",
        "ownerRef": "kaggle-owner",
        "licenseName": license_name,
        "tags": tags
        if tags is not None
        else [{"name": "nlp"}, {"name": "text classification"}],
        "totalBytes": total_bytes,
        "voteCount": votes,
        "downloadCount": downloads,
        "viewCount": views,
        "lastUpdated": last_updated,
        "currentVersionNumber": 3,
        "isPrivate": is_private,
        "isCompetitionDataset": is_competition,
        "requiresAuthToView": requires_auth,
        "categories": categories if categories is not None else ["NLP"],
        "files": (
            files
            if files is not None
            else [
                {"name": "train.csv", "fileType": "csv"},
                {"name": "labels.json", "fileType": "json"},
            ]
        ),
        "url": f"https://www.kaggle.com/datasets/{ref}",
    }


# --------------------------------------------------------------------------
# Auth helpers
# --------------------------------------------------------------------------


@pytest.fixture
def kaggle_creds() -> Iterator[tuple[str, str]]:
    """Set + reset KAGGLE_USERNAME/KAGGLE_KEY on the cached Settings."""
    settings = get_settings()
    original_user = settings.kaggle_username
    original_key = settings.kaggle_key
    settings.kaggle_username = "test-user"
    settings.kaggle_key = "test-key"
    try:
        yield ("test-user", "test-key")
    finally:
        settings.kaggle_username = original_user
        settings.kaggle_key = original_key


def _expected_basic_header(username: str, key: str) -> str:
    raw = f"{username}:{key}".encode()
    return f"Basic {base64.b64encode(raw).decode('ascii')}"


# --------------------------------------------------------------------------
# Connector tests
# --------------------------------------------------------------------------


def _list_handler(
    pages: dict[int, list[dict[str, Any]]],
    *,
    expected_auth: str | None = None,
) -> httpx.MockTransport:
    """A MockTransport that serves ``pages[page]`` for any list request."""

    def handler(request: httpx.Request) -> httpx.Response:
        if expected_auth is not None:
            assert request.headers.get("authorization") == expected_auth
        page = int(request.url.params.get("page", "1"))
        return httpx.Response(200, json=pages.get(page, []))

    return httpx.MockTransport(handler)


async def test_fetch_batch_sends_basic_auth_and_returns_raw_datasets(
    kaggle_creds: tuple[str, str],
) -> None:
    transport = _list_handler(
        {1: [_entry(ref="owner/a"), _entry(ref="owner/b")]},
        expected_auth=_expected_basic_header(*kaggle_creds),
    )
    async with HttpClient(
        base_url="https://www.kaggle.com/api/v1", transport=transport
    ) as http:
        connector = KaggleConnector(http, RateLimiter(rps=1000))
        ctx = ConnectorContext(source_id=uuid.uuid4())
        result = await connector.fetch_batch(ctx, batch_size=2)

    assert len(result.datasets) == 2
    for raw in result.datasets:
        assert raw.source_platform == SourcePlatform.KAGGLE
        assert str(raw.source_url).startswith("https://www.kaggle.com/datasets/")


async def test_fetch_batch_missing_credentials_returns_empty(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """No creds → connector logs + returns an empty batch instead of 401-ing.

    Clear ``kaggle_api_token`` too — without it the bearer fallback path
    would still authenticate against the developer's real env token.
    """
    settings = get_settings()
    monkeypatch.setattr(settings, "kaggle_username", "")
    monkeypatch.setattr(settings, "kaggle_key", "")
    monkeypatch.setattr(settings, "kaggle_api_token", "")

    def _unused(_: httpx.Request) -> httpx.Response:  # pragma: no cover
        raise AssertionError("HTTP should not be called without creds")

    transport = httpx.MockTransport(_unused)
    async with HttpClient(
        base_url="https://www.kaggle.com/api/v1", transport=transport
    ) as http:
        connector = KaggleConnector(http, RateLimiter(rps=1000))
        ctx = ConnectorContext(source_id=uuid.uuid4())
        result = await connector.fetch_batch(ctx, batch_size=20)
    assert result.datasets == []
    assert result.has_more is False
    assert result.errors  # carries the explanation


async def test_pagination_stops_on_short_page(kaggle_creds: tuple[str, str]) -> None:
    """A page with fewer entries than ``pageSize`` ends pagination.

    Requesting ``batch_size=5`` ⇒ ``pageSize=5`` upstream; the handler
    returns only one entry, so the connector declares no more pages.
    """
    transport = _list_handler({1: [_entry(ref="owner/only")]})
    async with HttpClient(
        base_url="https://www.kaggle.com/api/v1", transport=transport
    ) as http:
        connector = KaggleConnector(http, RateLimiter(rps=1000))
        ctx = ConnectorContext(source_id=uuid.uuid4())
        result = await connector.fetch_batch(ctx, batch_size=5)

    assert result.has_more is False
    assert result.next_cursor is None


async def test_skip_competition_datasets(kaggle_creds: tuple[str, str]) -> None:
    transport = _list_handler(
        {
            1: [
                _entry(ref="owner/keeper"),
                _entry(ref="owner/comp", is_competition=True),
            ]
        }
    )
    async with HttpClient(
        base_url="https://www.kaggle.com/api/v1", transport=transport
    ) as http:
        connector = KaggleConnector(http, RateLimiter(rps=1000))
        ctx = ConnectorContext(source_id=uuid.uuid4())
        result = await connector.fetch_batch(ctx, batch_size=20)

    refs = {r.source_native_id for r in result.datasets}
    assert refs == {"owner/keeper"}


async def test_skip_private_with_unknown_license(kaggle_creds: tuple[str, str]) -> None:
    transport = _list_handler(
        {
            1: [
                _entry(
                    ref="owner/private",
                    is_private=True,
                    license_name="unknown",
                ),
                _entry(ref="owner/public"),
            ]
        }
    )
    async with HttpClient(
        base_url="https://www.kaggle.com/api/v1", transport=transport
    ) as http:
        connector = KaggleConnector(http, RateLimiter(rps=1000))
        ctx = ConnectorContext(source_id=uuid.uuid4())
        result = await connector.fetch_batch(ctx, batch_size=20)

    refs = {r.source_native_id for r in result.datasets}
    assert refs == {"owner/public"}


async def test_fetch_one_404(kaggle_creds: tuple[str, str]) -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"error": "not found"})

    transport = httpx.MockTransport(handler)
    async with HttpClient(
        base_url="https://www.kaggle.com/api/v1", transport=transport
    ) as http:
        connector = KaggleConnector(http, RateLimiter(rps=1000))
        result = await connector.fetch_one("owner/missing")
        assert result is None


async def test_fetch_one_bad_ref_returns_none(kaggle_creds: tuple[str, str]) -> None:
    def _unused(_: httpx.Request) -> httpx.Response:  # pragma: no cover
        raise AssertionError("HTTP should not be called for bad refs")

    transport = httpx.MockTransport(_unused)
    async with HttpClient(
        base_url="https://www.kaggle.com/api/v1", transport=transport
    ) as http:
        connector = KaggleConnector(http, RateLimiter(rps=1000))
        result = await connector.fetch_one("not-a-ref")
        assert result is None


# --------------------------------------------------------------------------
# Adapter tests
# --------------------------------------------------------------------------


def _raw_for(entry: dict[str, Any]) -> RawDataset:
    return RawDataset.model_validate(
        {
            "source_native_id": entry["ref"],
            "source_platform": SourcePlatform.KAGGLE,
            "payload": entry,
            "source_url": entry["url"],
        }
    )


def test_adapter_slug_and_basic_fields() -> None:
    raw = _raw_for(_entry(ref="kaggle-owner/Mixed_Case-Slug"))
    dataset = adapt(raw)
    # `/` becomes `-`, case is lowercased.
    assert dataset.slug == "kaggle-kaggle-owner-mixed_case-slug"
    assert dataset.source_platform == SourcePlatform.KAGGLE.value
    assert dataset.name == "Cool Dataset"
    assert dataset.description.startswith("A small benchmark")
    assert dataset.creators[0].name == "Kaggle Owner"
    assert dataset.version == "3"


def test_adapter_license_normalizes() -> None:
    raw = _raw_for(_entry(license_name="CC0"))
    dataset = adapt(raw)
    assert dataset.license_type == LicenseType.PUBLIC_DOMAIN.value


def test_adapter_modality_from_categories() -> None:
    raw = _raw_for(_entry(categories=["Computer Vision"], files=[]))
    dataset = adapt(raw)
    assert dataset.modality == Modality.IMAGE.value


def test_adapter_modality_falls_back_to_files() -> None:
    raw = _raw_for(
        _entry(
            categories=[],
            files=[{"name": "audio.wav", "fileType": "wav"}],
        )
    )
    dataset = adapt(raw)
    assert dataset.modality == Modality.AUDIO.value


def test_adapter_popularity_ranks_votes_above_views() -> None:
    high_votes = adapt(
        _raw_for(_entry(votes=10_000, downloads=0, views=0))
    )
    high_views = adapt(
        _raw_for(_entry(votes=0, downloads=0, views=10_000))
    )
    assert high_votes.popularity_score > high_views.popularity_score


def test_adapter_access_type_when_auth_required() -> None:
    raw = _raw_for(_entry(requires_auth=True))
    dataset = adapt(raw)
    assert dataset.access_type == AccessType.REQUIRES_AUTH.value


def test_adapter_tags_merge_categories_without_duplicates() -> None:
    raw = _raw_for(
        _entry(
            tags=[{"name": "nlp"}, {"name": "benchmark"}],
            categories=["NLP", "benchmark"],
        )
    )
    dataset = adapt(raw)
    # First-seen wins; duplicates dropped.
    assert dataset.tags[:2] == ["nlp", "benchmark"]
    # Categories whose normalized form differs are still appended.
    assert "NLP" in dataset.tags
