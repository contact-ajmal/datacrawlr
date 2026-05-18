"""GitHub connector + adapter tests.

We mock both the search and the readme endpoints with a single
``httpx.MockTransport`` so the test runs offline. Cursor rotation,
README decode, the verified heuristic, and the rate-limit-driven 422
fallback all get exercised.
"""

from __future__ import annotations

import base64
import uuid
from typing import Any

import httpx

from datacrawlr.compliance.rate_limit import RateLimiter
from datacrawlr.connectors.base import ConnectorContext, RawDataset
from datacrawlr.connectors.github import (
    README_KEY,
    VERIFIED_KEY,
    GitHubConnector,
)
from datacrawlr.models.enums import LicenseType, Modality, SourcePlatform
from datacrawlr.normalization.adapters.github import adapt
from datacrawlr.utils.http import HttpClient

# --------------------------------------------------------------------------
# Fixtures
# --------------------------------------------------------------------------


def _repo(
    full_name: str = "owner/dataset-foo",
    *,
    description: str = "A research dataset.",
    stars: int = 1500,
    forks: int = 30,
    topics: list[str] | None = None,
    license_spdx: str = "MIT",
    pushed_at: str = "2026-04-12T10:00:00Z",
) -> dict[str, Any]:
    owner, _, repo = full_name.partition("/")
    return {
        "id": 1,
        "name": repo,
        "full_name": full_name,
        "html_url": f"https://github.com/{full_name}",
        "description": description,
        "owner": {"login": owner},
        "stargazers_count": stars,
        "forks_count": forks,
        "subscribers_count": 12,
        "topics": topics if topics is not None else ["dataset", "nlp-dataset"],
        "license": {
            "key": license_spdx.lower(),
            "spdx_id": license_spdx,
            "name": f"{license_spdx} License",
        },
        "created_at": "2024-01-01T00:00:00Z",
        "pushed_at": pushed_at,
        "updated_at": pushed_at,
        "default_branch": "main",
        "size": 2048,  # KB
    }


def _readme_body(text: str) -> dict[str, Any]:
    return {
        "name": "README.md",
        "encoding": "base64",
        "content": base64.b64encode(text.encode("utf-8")).decode("ascii"),
    }


def _make_handler(
    *,
    search_pages: dict[tuple[str, int], list[dict[str, Any]]],
    readmes: dict[str, str],
    total_count: int = 200,
) -> httpx.MockTransport:
    """Serve both search + readme endpoints offline.

    ``search_pages`` is keyed by (query string, page number). ``readmes``
    is keyed by ``full_name`` — missing entries return 404.
    """

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "/search/repositories" in url:
            params = request.url.params
            query = params.get("q", "")
            # Decode the `+` and %xx escapes the connector applied.
            decoded_query = (
                query.replace("+", " ").replace("%22", '"').replace("%2F", "/")
            )
            page = int(params.get("page", "1"))
            items = search_pages.get((decoded_query, page), [])
            return httpx.Response(
                200,
                json={"total_count": total_count, "incomplete_results": False, "items": items},
            )
        if "/repos/" in url and url.endswith("/readme?ref=HEAD"):
            # /repos/{owner}/{repo}/readme
            repo = url.split("/repos/", 1)[1].split("/readme")[0]
            if repo in readmes:
                return httpx.Response(200, json=_readme_body(readmes[repo]))
            return httpx.Response(404, json={"message": "Not Found"})
        if "/repos/" in url:  # single-repo fetch
            full = url.split("/repos/", 1)[1]
            for items in search_pages.values():
                for item in items:
                    if item["full_name"] == full:
                        return httpx.Response(200, json=item)
            return httpx.Response(404, json={"message": "Not Found"})
        return httpx.Response(404, json={"message": "unknown route"})

    return httpx.MockTransport(handler)


# --------------------------------------------------------------------------
# Connector: pagination + cursor rotation
# --------------------------------------------------------------------------


async def test_fetch_batch_paginates_first_query() -> None:
    transport = _make_handler(
        search_pages={
            ("topic:dataset", 1): [_repo("a/x"), _repo("b/y")],
        },
        readmes={"a/x": "# Hello", "b/y": "# World"},
        total_count=500,
    )
    async with HttpClient(base_url="https://api.github.com", transport=transport) as http:
        connector = GitHubConnector(http, RateLimiter(rps=1000))
        ctx = ConnectorContext(source_id=uuid.uuid4())
        result = await connector.fetch_batch(ctx, batch_size=2)

    assert len(result.datasets) == 2
    assert result.has_more is True
    # Still on the first query; next cursor advances the page.
    assert result.next_cursor == "0:2"
    # READMEs threaded into the payload.
    assert "Hello" in result.datasets[0].payload[README_KEY]


async def test_fetch_batch_rolls_to_next_query_when_exhausted() -> None:
    """When the first query returns < per_page items the cursor advances
    to the next search query, page 1."""
    transport = _make_handler(
        search_pages={("topic:dataset", 1): [_repo("a/x")]},  # only 1 item
        readmes={"a/x": "ok"},
        total_count=1,
    )
    async with HttpClient(base_url="https://api.github.com", transport=transport) as http:
        connector = GitHubConnector(http, RateLimiter(rps=1000))
        ctx = ConnectorContext(source_id=uuid.uuid4())
        result = await connector.fetch_batch(ctx, batch_size=10)
    # Advances to query_idx=1, page=1.
    assert result.next_cursor == "1:1"
    assert result.has_more is True


async def test_fetch_batch_returns_done_after_last_query() -> None:
    """Cursor with query_idx beyond range → empty batch + no more."""
    transport = _make_handler(search_pages={}, readmes={})
    async with HttpClient(base_url="https://api.github.com", transport=transport) as http:
        connector = GitHubConnector(http, RateLimiter(rps=1000))
        # Send a cursor past the last query.
        ctx = ConnectorContext(source_id=uuid.uuid4(), cursor="99:1")
        result = await connector.fetch_batch(ctx, batch_size=10)
    assert result.datasets == []
    assert result.has_more is False
    assert result.next_cursor is None


async def test_fetch_batch_422_rolls_to_next_query() -> None:
    """GitHub's hard 1000-result depth cap returns 422 — connector treats
    it as "no more pages on this query"."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(422, json={"message": "depth limited"})

    transport = httpx.MockTransport(handler)
    async with HttpClient(base_url="https://api.github.com", transport=transport) as http:
        connector = GitHubConnector(http, RateLimiter(rps=1000))
        ctx = ConnectorContext(source_id=uuid.uuid4())
        result = await connector.fetch_batch(ctx, batch_size=100)
    # Rolled to query_idx=1, page=1.
    assert result.next_cursor == "1:1"
    assert result.has_more is True


async def test_readme_404_does_not_block_dataset() -> None:
    transport = _make_handler(
        search_pages={("topic:dataset", 1): [_repo("a/x"), _repo("b/y")]},
        readmes={"a/x": "ok"},  # b/y returns 404
        total_count=2,
    )
    async with HttpClient(base_url="https://api.github.com", transport=transport) as http:
        connector = GitHubConnector(http, RateLimiter(rps=1000))
        ctx = ConnectorContext(source_id=uuid.uuid4())
        result = await connector.fetch_batch(ctx, batch_size=10)
    # Both still kept, b/y just has an empty readme.
    by_name = {r.source_native_id: r for r in result.datasets}
    assert set(by_name) == {"a/x", "b/y"}
    assert by_name["b/y"].payload[README_KEY] == ""


async def test_fetch_one_404() -> None:
    transport = _make_handler(search_pages={}, readmes={})
    async with HttpClient(base_url="https://api.github.com", transport=transport) as http:
        connector = GitHubConnector(http, RateLimiter(rps=1000))
        assert await connector.fetch_one("missing/repo") is None


# --------------------------------------------------------------------------
# verified detection
# --------------------------------------------------------------------------


async def test_verified_flag_when_arxiv_link_in_readme() -> None:
    transport = _make_handler(
        search_pages={("topic:dataset", 1): [_repo("a/x")]},
        readmes={"a/x": "See arxiv.org/abs/2401.12345 for details."},
        total_count=1,
    )
    async with HttpClient(base_url="https://api.github.com", transport=transport) as http:
        connector = GitHubConnector(http, RateLimiter(rps=1000))
        ctx = ConnectorContext(source_id=uuid.uuid4())
        result = await connector.fetch_batch(ctx, batch_size=10)
    assert result.datasets[0].payload[VERIFIED_KEY] is True


async def test_verified_flag_when_citation_block_in_readme() -> None:
    transport = _make_handler(
        search_pages={("topic:dataset", 1): [_repo("a/x")]},
        readmes={"a/x": "@dataset{foo, year=2025}"},
        total_count=1,
    )
    async with HttpClient(base_url="https://api.github.com", transport=transport) as http:
        connector = GitHubConnector(http, RateLimiter(rps=1000))
        ctx = ConnectorContext(source_id=uuid.uuid4())
        result = await connector.fetch_batch(ctx, batch_size=10)
    assert result.datasets[0].payload[VERIFIED_KEY] is True


async def test_unverified_when_readme_has_no_signal() -> None:
    transport = _make_handler(
        search_pages={("topic:dataset", 1): [_repo("a/x")]},
        readmes={"a/x": "A friendly project README with no scholarly markers."},
        total_count=1,
    )
    async with HttpClient(base_url="https://api.github.com", transport=transport) as http:
        connector = GitHubConnector(http, RateLimiter(rps=1000))
        ctx = ConnectorContext(source_id=uuid.uuid4())
        result = await connector.fetch_batch(ctx, batch_size=10)
    assert result.datasets[0].payload[VERIFIED_KEY] is False


# --------------------------------------------------------------------------
# Adapter
# --------------------------------------------------------------------------


def _raw_for(item: dict[str, Any], readme: str = "", verified: bool = False) -> RawDataset:
    item = dict(item)
    item[README_KEY] = readme
    item[VERIFIED_KEY] = verified
    return RawDataset.model_validate(
        {
            "source_native_id": item["full_name"],
            "source_platform": SourcePlatform.GITHUB,
            "payload": item,
            "source_url": item["html_url"],
        }
    )


def test_adapter_slug_format() -> None:
    dataset = adapt(_raw_for(_repo("Org/Mixed-Case-Repo")))
    assert dataset.slug == "github-org-mixed-case-repo"


def test_adapter_maps_license_from_spdx() -> None:
    dataset = adapt(_raw_for(_repo(license_spdx="Apache-2.0")))
    assert dataset.license_type == LicenseType.PERMISSIVE.value


def test_adapter_topics_become_tags() -> None:
    dataset = adapt(
        _raw_for(_repo(topics=["dataset", "computer-vision-dataset", "benchmark"]))
    )
    assert set(dataset.tags) >= {"dataset", "computer-vision-dataset", "benchmark"}


def test_adapter_modality_from_topic() -> None:
    dataset = adapt(_raw_for(_repo(topics=["computer-vision-dataset"])))
    assert dataset.modality == Modality.IMAGE.value


def test_adapter_modality_other_when_no_signal() -> None:
    dataset = adapt(_raw_for(_repo(topics=["dataset"])))
    assert dataset.modality == Modality.OTHER.value


def test_adapter_popularity_grows_with_stars() -> None:
    high = adapt(_raw_for(_repo(stars=10_000, forks=100)))
    low = adapt(_raw_for(_repo(stars=10, forks=1)))
    assert high.popularity_score > low.popularity_score


def test_adapter_readme_excerpt_strips_markdown() -> None:
    readme = "# Heading\n\nA [link](https://x.test) with <b>HTML</b> noise."
    dataset = adapt(_raw_for(_repo(), readme=readme))
    long_desc = dataset.long_description or ""
    assert "#" not in long_desc
    assert "<b>" not in long_desc
    assert "link" in long_desc


def test_adapter_size_in_bytes_from_kb() -> None:
    """GitHub reports ``size`` in KB; adapter stores bytes."""
    dataset = adapt(_raw_for(_repo()))
    assert dataset.size_bytes == 2048 * 1024
