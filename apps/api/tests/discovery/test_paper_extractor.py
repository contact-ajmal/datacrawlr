"""Tests for the Semantic Scholar paper-reference DOI extractor."""

from __future__ import annotations

from typing import Any

import httpx

from datacrawlr.discovery.paper_extractor import PaperExtractor
from datacrawlr.utils.http import HttpClient


def _references(*entries: dict[str, Any], next_offset: int | None = None) -> dict[str, Any]:
    body: dict[str, Any] = {"data": list(entries)}
    if next_offset is not None:
        body["next"] = next_offset
    return body


def _ref(doi: str | None, *, title: str = "Cited Work") -> dict[str, Any]:
    cited: dict[str, Any] = {"title": title, "externalIds": {}}
    if doi is not None:
        cited["externalIds"]["DOI"] = doi
    return {"citedPaper": cited}


async def _collect(extractor: PaperExtractor, paper: str) -> list[str]:
    out: list[str] = []
    async for doi in extractor.references(paper):
        out.append(doi)
    return out


def _handler_for(pages: list[dict[str, Any]]) -> httpx.MockTransport:
    """Return a transport that serves successive ``/references`` pages
    in order, terminating with the last one in the list."""

    state = {"call": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        idx = state["call"]
        state["call"] += 1
        if idx < len(pages):
            return httpx.Response(200, json=pages[idx])
        return httpx.Response(200, json={"data": []})

    return httpx.MockTransport(handler)


async def test_yields_only_dois_present_in_external_ids() -> None:
    transport = _handler_for([
        _references(
            _ref("10.1234/a"),
            _ref(None),  # no DOI — skipped
            _ref("10.1234/b"),
        )
    ])
    async with HttpClient(
        base_url="https://api.semanticscholar.org", transport=transport
    ) as http:
        extractor = PaperExtractor(http=http)
        dois = await _collect(extractor, "doi:10.0/seed")
    assert dois == ["10.1234/a", "10.1234/b"]


async def test_pagination_follows_next_offset() -> None:
    transport = _handler_for([
        _references(_ref("10.1/x"), next_offset=100),
        _references(_ref("10.2/y")),
    ])
    async with HttpClient(
        base_url="https://api.semanticscholar.org", transport=transport
    ) as http:
        extractor = PaperExtractor(http=http)
        dois = await _collect(extractor, "doi:10.0/seed")
    assert dois == ["10.1/x", "10.2/y"]


async def test_non_200_response_stops_iteration() -> None:
    """S2 sometimes 429s — the extractor stops cleanly without raising."""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, json={"error": "rate limited"})

    transport = httpx.MockTransport(handler)
    async with HttpClient(
        base_url="https://api.semanticscholar.org", transport=transport
    ) as http:
        extractor = PaperExtractor(http=http)
        assert await _collect(extractor, "x") == []


async def test_malformed_response_terminates() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=[1, 2, 3])  # not a dict

    transport = httpx.MockTransport(handler)
    async with HttpClient(
        base_url="https://api.semanticscholar.org", transport=transport
    ) as http:
        extractor = PaperExtractor(http=http)
        assert await _collect(extractor, "x") == []
