"""GitHub dataset-discovery connector.

GitHub isn't a dataset catalog — it's a code host that happens to be a
huge long-tail source of dataset releases, replication packages,
benchmark scaffolds, and academic supplements. This connector treats
the search API as a discovery layer: cycle a handful of dataset-shaped
search queries, paginate each, and lift the per-repo README into the
canonical Dataset so the adapter has enough to work with.

Confidence is intentionally lower per-record than HF/Zenodo: a repo
tagged ``dataset`` may be (a) the dataset itself, (b) a tool that
*consumes* datasets, or (c) someone's homework. We surface a
``verified`` boolean (CITATION.cff present + arXiv link in README) so
the adapter can pull the metadata-quality lever down for unverified
discoveries — the cross-source dedup pass should then prefer
HuggingFace/Zenodo when those exist.

Rate limits: unauthenticated search is 10/min, authenticated is 30/min.
``GITHUB_TOKEN`` is honored when set; the connector still runs without
it, just slower. Default ``default_rate_limit_rps = 0.3`` (≈18/min) is
the right floor for authenticated.
"""

from __future__ import annotations

import base64
from typing import Any, ClassVar

from datacrawlr.connectors.base import (
    BaseConnector,
    ConnectorContext,
    ConnectorResult,
    RawDataset,
)
from datacrawlr.models.enums import SourcePlatform
from datacrawlr.settings import get_settings
from datacrawlr.utils.logger import get_logger

log = get_logger(__name__)


# Private payload key — the adapter reads the README text from here.
README_KEY = "__readme__"
VERIFIED_KEY = "__verified__"


class GitHubConnector(BaseConnector):
    source_platform = SourcePlatform.GITHUB
    source_name = "GitHub dataset discovery"
    requires_auth = False
    default_rate_limit_rps = 0.3
    BASE_URL = "https://api.github.com"

    #: Search queries rotated through on successive batches. Each is
    #: paginated independently — once we exhaust one query we move to
    #: the next. The repos a query surfaces overlap with neighbours; the
    #: canonical store dedupes on source_native_id so re-visits are
    #: cheap upserts rather than dupes.
    SEARCH_QUERIES: ClassVar[tuple[str, ...]] = (
        "topic:dataset",
        "topic:datasets",
        "topic:machine-learning-dataset",
        "topic:nlp-dataset",
        "topic:computer-vision-dataset",
        'in:readme "This dataset"',
    )

    # GitHub caps ``per_page`` at 100.
    _MAX_PER_PAGE = 100

    # README excerpt cap matches the Phase 9.4 spec (5 KB cleaned).
    _README_MAX_BYTES = 5 * 1024

    async def fetch_batch(
        self, ctx: ConnectorContext, batch_size: int = 100
    ) -> ConnectorResult:
        query_idx, page = self._decode_cursor(ctx.cursor)
        if query_idx >= len(self.SEARCH_QUERIES):
            return ConnectorResult(datasets=[], next_cursor=None, has_more=False)

        query = self.SEARCH_QUERIES[query_idx]
        per_page = min(batch_size, self._MAX_PER_PAGE)
        url = (
            f"{self.BASE_URL}/search/repositories"
            f"?q={self._quote(query)}&sort=stars&order=desc"
            f"&per_page={per_page}&page={page}"
        )
        await self.rate_limiter.acquire_for(url)
        response = await self.http.get(url, headers=self._auth_headers())
        # GitHub returns 422 when ``page * per_page`` exceeds 1000 — its
        # hard cap on search-result depth. Treat as "no more pages on
        # this query" and roll over to the next.
        if response.status_code == 422:
            log.info("github_page_limit", query=query, page=page)
            return ConnectorResult(
                datasets=[],
                next_cursor=self._encode_cursor(query_idx + 1, 1),
                has_more=True,
            )
        response.raise_for_status()
        body = response.json()
        if not isinstance(body, dict):
            log.warning("github_unexpected_envelope", query=query, page=page)
            return ConnectorResult(datasets=[], next_cursor=None, has_more=False)

        items = body.get("items") or []
        total = int(body.get("total_count") or 0)

        kept: list[RawDataset] = []
        for item in items:
            if not isinstance(item, dict):
                continue
            raw = await self._hydrate(item)
            if raw is not None:
                kept.append(raw)

        # Pagination: if the current query has more results, advance the
        # page. Otherwise move to the next query (page 1). When all
        # queries have been exhausted, stop.
        consumed = page * per_page
        if len(items) >= per_page and consumed < min(total, 1000):
            next_cursor = self._encode_cursor(query_idx, page + 1)
            has_more = True
        elif query_idx + 1 < len(self.SEARCH_QUERIES):
            next_cursor = self._encode_cursor(query_idx + 1, 1)
            has_more = True
        else:
            next_cursor = None
            has_more = False

        log.info(
            "github_batch",
            query=query,
            page=page,
            received=len(items),
            kept=len(kept),
            total=total,
            has_more=has_more,
        )
        return ConnectorResult(datasets=kept, next_cursor=next_cursor, has_more=has_more)

    async def fetch_one(self, source_native_id: str) -> RawDataset | None:
        """``source_native_id`` is ``owner/repo``."""
        if "/" not in source_native_id:
            return None
        url = f"{self.BASE_URL}/repos/{source_native_id}"
        await self.rate_limiter.acquire_for(url)
        response = await self.http.get(url, headers=self._auth_headers())
        if response.status_code == 404:
            return None
        response.raise_for_status()
        item = response.json()
        if not isinstance(item, dict):
            return None
        return await self._hydrate(item)

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    async def _hydrate(self, item: dict[str, Any]) -> RawDataset | None:
        full_name = item.get("full_name")
        if not isinstance(full_name, str) or "/" not in full_name:
            return None
        readme_text = await self._fetch_readme(full_name)
        verified = _check_verified(readme_text)
        item[README_KEY] = readme_text
        item[VERIFIED_KEY] = verified
        return RawDataset.model_validate(
            {
                "source_native_id": full_name,
                "source_platform": self.source_platform,
                "payload": item,
                "source_url": item.get("html_url")
                or f"https://github.com/{full_name}",
            }
        )

    async def _fetch_readme(self, full_name: str) -> str:
        """Best-effort README fetch. Returns ``""`` on any failure.

        We don't use the rate limiter here because the *contents* API
        is on a separate, much higher quota (5,000/hr authenticated)
        than search.
        """
        url = (
            f"{self.BASE_URL}/repos/{full_name}/readme"
            "?ref=HEAD"  # head ref — works whether default branch is main or master
        )
        try:
            response = await self.http.get(url, headers=self._auth_headers())
        except Exception as exc:
            log.warning("github_readme_failed", repo=full_name, error=str(exc))
            return ""
        if response.status_code != 200:
            return ""
        try:
            body = response.json()
        except Exception:
            return ""
        if not isinstance(body, dict):
            return ""
        encoded = body.get("content")
        if not isinstance(encoded, str):
            return ""
        try:
            decoded = base64.b64decode(encoded, validate=False).decode("utf-8", errors="replace")
        except Exception:
            return ""
        if len(decoded.encode("utf-8")) > self._README_MAX_BYTES:
            # Truncate at the byte level to honour the cap, then back-off
            # to the last newline so we don't cut a fenced block in half.
            byte_slice = decoded.encode("utf-8")[: self._README_MAX_BYTES]
            decoded = byte_slice.decode("utf-8", errors="ignore")
            newline = decoded.rfind("\n")
            if newline > 0:
                decoded = decoded[:newline]
        return decoded

    @staticmethod
    def _auth_headers() -> dict[str, str]:
        """Always send the standard GitHub headers; add bearer when
        ``GITHUB_TOKEN`` is configured."""
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        token = get_settings().github_token
        if token:
            headers["Authorization"] = f"Bearer {token}"
        return headers

    @staticmethod
    def _encode_cursor(query_idx: int, page: int) -> str:
        return f"{query_idx}:{page}"

    @staticmethod
    def _decode_cursor(cursor: str | None) -> tuple[int, int]:
        if not cursor:
            return 0, 1
        try:
            qi, p = cursor.split(":", 1)
            return int(qi), int(p)
        except (ValueError, IndexError):
            return 0, 1

    @staticmethod
    def _quote(value: str) -> str:
        """URL-encode the search query without pulling in urllib at top
        level — keep import cost off the hot path. Spaces, colons, and
        quotes are the only things GitHub's search syntax cares about
        here; treat ``+`` as the space encoding."""
        return (
            value.replace(" ", "+")
            .replace('"', "%22")
            .replace("/", "%2F")
        )


# --------------------------------------------------------------------------
# README-driven heuristics
# --------------------------------------------------------------------------


_ARXIV_TOKENS = ("arxiv.org/abs/", "arxiv.org/pdf/")
_CITATION_TOKENS = ("citation.cff", "@dataset{", "@misc{", "doi.org/")


def _check_verified(readme: str) -> bool:
    """Flag a discovery as ``verified`` when the README contains either
    a CITATION.cff reference or an arXiv link. The signal is intentionally
    cheap — a real verification pipeline would parse the file — but it
    correlates well with "this is an actual dataset release", and that's
    enough to gate the metadata-quality penalty downstream."""
    if not readme:
        return False
    lower = readme.lower()
    return any(t in lower for t in _ARXIV_TOKENS) or any(
        t in lower for t in _CITATION_TOKENS
    )


__all__ = ["README_KEY", "VERIFIED_KEY", "GitHubConnector"]
