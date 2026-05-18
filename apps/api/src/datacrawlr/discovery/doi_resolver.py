"""Resolve a DOI to a :class:`RawDataset`.

Strategy:

    1. ``HEAD https://doi.org/{doi}`` follows the registrar redirect to
       the landing page URL. ``doi.org`` is the universal resolver — every
       major DOI registrar (Datacite, Crossref, mEDRA, ...) registers
       redirect targets there.
    2. Route on the landing-page host. We send the request to the
       matching platform connector when the host belongs to a source we
       already understand natively (Zenodo, Figshare, Harvard
       Dataverse). For everything else we fall back to schema.org/
       JSON-LD extraction against the landing page.
    3. Connectors are constructed *on the fly* with the right
       ``base_url`` / ``instance_name`` config so the resolver can reach
       every dataverse instance (not just Harvard) without further
       seeding.

The resolver is stateless. Callers (the citation-graph walker, the CLI)
construct one, feed it DOIs, and the resolver handles the platform
detection internally.
"""

from __future__ import annotations

import re
from collections.abc import Awaitable, Callable
from typing import Any
from urllib.parse import urlparse

from datacrawlr.compliance.rate_limit import RateLimiter
from datacrawlr.connectors.base import RawDataset
from datacrawlr.connectors.dataverse import DataverseConnector
from datacrawlr.connectors.figshare import FigshareConnector
from datacrawlr.connectors.schema_org import SchemaOrgConnector
from datacrawlr.connectors.zenodo import ZenodoConnector
from datacrawlr.utils.http import HttpClient
from datacrawlr.utils.logger import get_logger

log = get_logger(__name__)


# DOI shape: ``10.<registrant>/<suffix>``. We strip ``doi:``, full
# ``https://doi.org/`` URLs, and surrounding whitespace before matching.
_DOI_PATTERN = re.compile(r"\b(10\.\d{4,9}/[^\s\"'<>]+)", re.IGNORECASE)


class DOIResolver:
    """Resolve a single DOI to a :class:`RawDataset`, or ``None``."""

    def __init__(
        self,
        http: HttpClient | None = None,
        rate_limiter: RateLimiter | None = None,
    ) -> None:
        # Callers can share an HttpClient (for connection pool reuse) or
        # let us create a one-shot per ``resolve()`` call. The shared
        # path is preferred for batch use (citation graph walks).
        self._http = http
        self._rate_limiter = rate_limiter or RateLimiter(rps=2.0)

    async def resolve(self, doi: str) -> RawDataset | None:
        """Resolve ``doi`` to a ``RawDataset`` or return ``None``.

        Returns ``None`` when:
            * The DOI doesn't match the canonical ``10.x/y`` pattern.
            * doi.org has no redirect target (unregistered DOI).
            * The landing page doesn't expose a parseable dataset record
              via either the platform connector or schema.org markup.
        """
        clean = self._normalise_doi(doi)
        if not clean:
            return None

        async with self._client_context() as http:
            landing_url = await self._follow_doi_redirect(http, clean)
            if not landing_url:
                log.info("doi_resolve_no_redirect", doi=clean)
                return None

            host = (urlparse(landing_url).hostname or "").lower()
            log.info("doi_resolve_landing", doi=clean, host=host, url=landing_url)

            # Platform-specific routing first; schema.org as catch-all.
            for builder in self._platform_builders(host, landing_url):
                raw = await builder(http, landing_url, clean)
                if raw is not None:
                    return raw

            return await self._resolve_via_schema_org(http, landing_url)

    # ------------------------------------------------------------------
    # Platform routing
    # ------------------------------------------------------------------

    def _platform_builders(
        self,
        host: str,
        landing_url: str,
    ) -> list[Callable[[HttpClient, str, str], Awaitable[RawDataset | None]]]:
        """Return the list of platform-specific resolvers to try.

        Order matters: more specific hosts come first so a Dataverse
        record on ``dataverse.harvard.edu`` isn't accidentally handled
        as a generic schema.org page.
        """
        out: list[
            Callable[[HttpClient, str, str], Awaitable[RawDataset | None]]
        ] = []
        if host.endswith("zenodo.org"):
            out.append(self._resolve_via_zenodo)
        elif host.endswith("figshare.com") or host.endswith("api.figshare.com"):
            out.append(self._resolve_via_figshare)
        elif "dataverse" in host or "dvn" in host:
            # Heuristic: any host containing "dataverse" or "dvn" is
            # likely a Dataverse installation. The connector takes the
            # full origin as base_url.
            out.append(self._resolve_via_dataverse)
        return out

    async def _resolve_via_zenodo(
        self, http: HttpClient, landing_url: str, doi: str
    ) -> RawDataset | None:
        record_id = self._zenodo_record_id(landing_url)
        if not record_id:
            return None
        connector = ZenodoConnector(http, self._rate_limiter)
        try:
            return await connector.fetch_one(record_id)
        except Exception as exc:
            log.warning("doi_resolve_zenodo_failed", doi=doi, error=str(exc))
            return None

    async def _resolve_via_figshare(
        self, http: HttpClient, landing_url: str, doi: str
    ) -> RawDataset | None:
        article_id = self._figshare_article_id(landing_url)
        if not article_id:
            return None
        connector = FigshareConnector(http, self._rate_limiter)
        try:
            return await connector.fetch_one(article_id)
        except Exception as exc:
            log.warning("doi_resolve_figshare_failed", doi=doi, error=str(exc))
            return None

    async def _resolve_via_dataverse(
        self, http: HttpClient, landing_url: str, doi: str
    ) -> RawDataset | None:
        parsed = urlparse(landing_url)
        base_url = f"{parsed.scheme}://{parsed.netloc}"
        instance = (parsed.hostname or "dataverse").replace(".", "-")
        try:
            connector = DataverseConnector(
                http,
                self._rate_limiter,
                source_config={"base_url": base_url, "instance_name": instance},
            )
            return await connector.fetch_one(f"doi:{doi}")
        except Exception as exc:
            log.warning("doi_resolve_dataverse_failed", doi=doi, error=str(exc))
            return None

    async def _resolve_via_schema_org(
        self, http: HttpClient, landing_url: str
    ) -> RawDataset | None:
        """Final fallback: ask the schema.org connector to fetch + parse
        the landing page directly. The connector enforces robots.txt and
        returns ``None`` if no Dataset-typed JSON-LD is present."""
        try:
            connector = SchemaOrgConnector(
                http,
                self._rate_limiter,
                source_config={
                    "seed_sitemaps": [landing_url],  # dummy; not used
                    "portal_name": "doi-resolver",
                },
            )
        except ValueError:
            # If seed_sitemaps validation ever tightens, we still want
            # a graceful fallback.
            return None
        try:
            return await connector.fetch_one(landing_url)
        except Exception as exc:
            log.warning("doi_resolve_schema_org_failed", url=landing_url, error=str(exc))
            return None

    # ------------------------------------------------------------------
    # Internals
    # ------------------------------------------------------------------

    @staticmethod
    def _normalise_doi(raw: str | None) -> str | None:
        """Strip prefixes and noise; return ``10.x/y`` or ``None``."""
        if not raw:
            return None
        text = raw.strip()
        if not text:
            return None
        for prefix in ("https://doi.org/", "http://doi.org/", "doi:", "DOI:"):
            if text.lower().startswith(prefix.lower()):
                text = text[len(prefix) :].strip()
                break
        match = _DOI_PATTERN.search(text)
        if match:
            return match.group(1).rstrip(".,;)")
        return None

    async def _follow_doi_redirect(self, http: HttpClient, doi: str) -> str | None:
        """Resolve via ``https://doi.org/{doi}``.

        ``doi.org`` returns 30x with ``Location``. We don't follow the
        chain ourselves — httpx's ``follow_redirects=True`` does it for
        us — and read ``response.url`` once the chase is over. If doi.org
        responds 404 (unregistered DOI) we return ``None``.
        """
        url = f"https://doi.org/{doi}"
        try:
            response = await http.get(url)
        except Exception as exc:
            log.warning("doi_redirect_failed", doi=doi, error=str(exc))
            return None
        if response.status_code >= 400:
            return None
        final = str(response.url)
        # doi.org occasionally redirects to itself when unregistered.
        if "doi.org" in (urlparse(final).hostname or ""):
            return None
        return final

    @staticmethod
    def _zenodo_record_id(url: str) -> str | None:
        """``https://zenodo.org/records/123456`` → ``"123456"``."""
        parsed = urlparse(url)
        parts = [p for p in parsed.path.split("/") if p]
        for i, segment in enumerate(parts):
            if segment in {"record", "records", "deposit"} and i + 1 < len(parts):
                return parts[i + 1]
        # Fallback: numeric tail.
        if parts and parts[-1].isdigit():
            return parts[-1]
        return None

    @staticmethod
    def _figshare_article_id(url: str) -> str | None:
        """Figshare landing URLs follow ``/articles/{type}/_/{id}``.

        We pull the trailing digit-only segment, which works for every
        URL shape Figshare emits today.
        """
        parsed = urlparse(url)
        parts = [p for p in parsed.path.split("/") if p]
        # Walk back from the end — common URL: /articles/dataset/_/123456/4
        for segment in reversed(parts):
            if segment.isdigit():
                return segment
        return None

    def _client_context(self) -> Any:
        """Return either the caller-supplied HTTP client (as a no-op
        async context manager) or a freshly constructed one for one-shot
        use."""
        if self._http is not None:
            return _NullContext(self._http)
        return HttpClient()


class _NullContext:
    """Context manager that yields a pre-built object without owning it."""

    def __init__(self, value: Any) -> None:
        self._value = value

    async def __aenter__(self) -> Any:
        return self._value

    async def __aexit__(self, *exc: Any) -> None:
        return None


__all__ = ["DOIResolver"]
