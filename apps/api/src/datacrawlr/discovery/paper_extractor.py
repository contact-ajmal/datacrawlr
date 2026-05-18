"""Semantic Scholar paper-reference DOI extraction.

API: https://api.semanticscholar.org/graph/v1

We use the public ``/paper/{paperId}/references`` endpoint, which lists
every work the given paper cites. For each cited work S2 reports an
``externalIds`` block; we surface the DOI when present so the
:class:`CitationGraph` walker can attempt to resolve it as a dataset.

We intentionally yield *every* DOI rather than try to filter by
registrar (Datacite vs Crossref). The Phase 10.2 spec calls out
"Datacite DOIs are usually datasets" — true, but the DOI registrar
isn't exposed in S2's payload, and the resolver already returns
``None`` for non-dataset DOIs (papers, software, etc.) so feeding it
extras is cheap.

Auth is optional; the unauthenticated endpoint is rate-limited at
~100 req / 5 min. We keep batch sizes small and let the connector
chain do the throttling.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

from datacrawlr.utils.http import HttpClient
from datacrawlr.utils.logger import get_logger

log = get_logger(__name__)


_BASE_URL = "https://api.semanticscholar.org/graph/v1"
_PER_PAGE = 100


class PaperExtractor:
    """Yield DOIs of works referenced by a Semantic Scholar paper."""

    def __init__(self, http: HttpClient | None = None) -> None:
        self._http = http

    async def references(self, paper_id: str) -> AsyncIterator[str]:
        """Async iterator over DOIs cited by ``paper_id``.

        ``paper_id`` can be any identifier S2 accepts: an S2 paper id, a
        DOI prefixed with ``DOI:``, an arXiv id prefixed with ``arXiv:``,
        etc. We pass it through verbatim.
        """
        offset = 0
        async with self._client_context() as http:
            while True:
                url = (
                    f"{_BASE_URL}/paper/{paper_id}/references"
                    f"?offset={offset}&limit={_PER_PAGE}"
                    "&fields=externalIds,title"
                )
                try:
                    response = await http.get(url)
                except Exception as exc:
                    log.warning(
                        "s2_references_failed",
                        paper=paper_id,
                        offset=offset,
                        error=str(exc),
                    )
                    return
                if response.status_code != 200:
                    log.info(
                        "s2_references_status",
                        paper=paper_id,
                        offset=offset,
                        status=response.status_code,
                    )
                    return
                body = response.json()
                if not isinstance(body, dict):
                    return
                items = body.get("data") or []
                if not items:
                    return
                for entry in items:
                    doi = _extract_doi(entry)
                    if doi:
                        yield doi
                # S2 paginates via ``next`` offset. When present, follow
                # it regardless of page size; without it, infer "done"
                # from a short page.
                next_offset = body.get("next")
                if isinstance(next_offset, int) and next_offset > offset:
                    offset = next_offset
                    continue
                if len(items) < _PER_PAGE:
                    return
                offset += len(items)

    def _client_context(self) -> Any:
        if self._http is not None:
            return _NullContext(self._http)
        return HttpClient()


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------


def _extract_doi(reference_entry: Any) -> str | None:
    """The S2 references payload nests cited-work metadata under
    ``citedPaper``. ``externalIds`` is a dict like ``{"DOI": "10.x/y",
    "ArXiv": "...", ...}`` — case-sensitive."""
    if not isinstance(reference_entry, dict):
        return None
    cited = reference_entry.get("citedPaper")
    if not isinstance(cited, dict):
        return None
    ids = cited.get("externalIds")
    if not isinstance(ids, dict):
        return None
    for key in ("DOI", "doi"):
        value = ids.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


class _NullContext:
    def __init__(self, value: Any) -> None:
        self._value = value

    async def __aenter__(self) -> Any:
        return self._value

    async def __aexit__(self, *exc: Any) -> None:
        return None


__all__ = ["PaperExtractor"]
