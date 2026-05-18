"""Recursive ``sitemap.xml`` walker.

``SitemapWalker`` yields URLs from a sitemap, descending into sitemap-index
files when it encounters them. The parsing uses :mod:`xml.etree.ElementTree`
from the stdlib — sitemaps are tiny well-formed XML and pulling in an
external library would be overkill.

Design notes:

    * The walker fetches over the shared :class:`HttpClient` so retries,
      timeouts, and the project User-Agent are all consistent with the
      rest of the connector layer.
    * URLs are deduplicated across the whole walk. Sitemaps frequently
      cross-reference each other (or list the same URL under multiple
      paginated sub-sitemaps); we yield each unique URL exactly once.
    * Recursion is bounded by ``max_depth`` (default 4) so a circular
      sitemap-index can't loop forever.
    * Fetch errors are logged + skipped, never raised. A discovery
      crawl that fails one sitemap shouldn't abort the whole pass.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any
from xml.etree import ElementTree

from datacrawlr.utils.logger import get_logger

log = get_logger(__name__)


# The sitemap protocol namespace. Most sitemaps use it; some (Yahoo-era
# tools) omit it. We handle both via the local-name comparison below.
_SITEMAP_NS = "{http://www.sitemaps.org/schemas/sitemap/0.9}"


class SitemapWalker:
    """Walks a sitemap (or sitemap index) and yields page URLs.

    The ``http`` argument is anything supporting ``async get(url)``
    returning an object with ``status_code`` + ``text``. The real
    :class:`HttpClient` qualifies; tests pass a thin shim.
    """

    def __init__(self, http: Any, *, max_depth: int = 4, max_urls: int = 50_000) -> None:
        self._http = http
        self._max_depth = max_depth
        self._max_urls = max_urls
        self._seen: set[str] = set()

    async def walk(self, sitemap_url: str) -> AsyncIterator[str]:
        """Yield each unique URL found at or under ``sitemap_url``."""
        async for url in self._walk(sitemap_url, depth=0):
            yield url

    async def _walk(self, sitemap_url: str, *, depth: int) -> AsyncIterator[str]:
        if depth > self._max_depth:
            log.warning("sitemap_max_depth_exceeded", url=sitemap_url, depth=depth)
            return
        if len(self._seen) >= self._max_urls:
            return
        body = await self._fetch(sitemap_url)
        if not body:
            return
        try:
            root = ElementTree.fromstring(body)
        except ElementTree.ParseError as exc:
            log.warning("sitemap_parse_failed", url=sitemap_url, error=str(exc))
            return

        # Two valid root elements:
        #   <urlset>    — a leaf sitemap; <url><loc>... entries
        #   <sitemapindex> — a sitemap-of-sitemaps; <sitemap><loc>... entries
        tag = _local_name(root.tag)
        if tag == "urlset":
            for loc in _iter_locs(root, child="url"):
                if loc in self._seen:
                    continue
                self._seen.add(loc)
                yield loc
                if len(self._seen) >= self._max_urls:
                    return
        elif tag == "sitemapindex":
            for loc in _iter_locs(root, child="sitemap"):
                async for child_url in self._walk(loc, depth=depth + 1):
                    yield child_url
                    if len(self._seen) >= self._max_urls:
                        return
        else:
            log.warning("sitemap_unknown_root", url=sitemap_url, tag=tag)

    async def _fetch(self, url: str) -> str:
        try:
            response = await self._http.get(url)
        except Exception as exc:
            log.warning("sitemap_fetch_failed", url=url, error=str(exc))
            return ""
        status = getattr(response, "status_code", 0)
        if status != 200:
            log.warning("sitemap_fetch_status", url=url, status=status)
            return ""
        return getattr(response, "text", "") or ""


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------


def _local_name(tag: str) -> str:
    """``{ns}name`` → ``name``."""
    if tag.startswith("{"):
        return tag.split("}", 1)[-1]
    return tag


def _iter_locs(root: ElementTree.Element, *, child: str) -> list[str]:
    """Pull all ``<loc>`` text values out of ``<{child}>`` elements.

    Sitemaps may or may not declare the standard namespace; iterate via
    local-name comparison so both shapes work.
    """
    locs: list[str] = []
    for child_el in root:
        if _local_name(child_el.tag) != child:
            continue
        for grand in child_el:
            if _local_name(grand.tag) == "loc" and grand.text:
                value = grand.text.strip()
                if value:
                    locs.append(value)
    return locs


__all__ = ["SitemapWalker"]
