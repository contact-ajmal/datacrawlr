"""Zenodo connector + adapter tests."""

from __future__ import annotations

import uuid
from typing import Any

import httpx

from datacrawlr.compliance.rate_limit import RateLimiter
from datacrawlr.connectors.base import ConnectorContext, RawDataset
from datacrawlr.connectors.zenodo import ZenodoConnector
from datacrawlr.models.enums import (
    AccessType,
    LicenseType,
    Modality,
    SourcePlatform,
)
from datacrawlr.normalization.adapters.zenodo import adapt
from datacrawlr.utils.http import HttpClient

# --------------------------------------------------------------------------
# Saved fixtures (trimmed real-shape Zenodo records)
# --------------------------------------------------------------------------


def _hit(
    record_id: int,
    *,
    title: str = "Whale acoustic monitoring data",
    description: str = (
        "<p>This is a <strong>scientific</strong> dataset of <em>whale</em> calls.</p>"
    ),
    files: list[dict[str, Any]] | None = None,
    license_id: str = "cc-by-4.0",
    doi: str = "10.5281/zenodo.1234567",
    access_right: str = "open",
    related: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return {
        "id": record_id,
        "doi": doi,
        "links": {"html": f"https://zenodo.org/records/{record_id}"},
        "created": "2024-09-01T08:00:00.000000+00:00",
        "updated": "2024-09-21T11:47:32.000000+00:00",
        "stats": {"downloads": 4500, "views": 12_000},
        "metadata": {
            "title": title,
            "description": description,
            "creators": [
                {"name": "Doe, Jane", "affiliation": "MIT"},
                {"name": "Smith, John", "orcid": "0000-0000-0000-0000"},
            ],
            "license": {"id": license_id},
            "keywords": ["acoustics", "marine", "whales"],
            "communities": [{"id": "biodiversity"}, {"id": "audio"}],
            "publication_date": "2024-09-01",
            "access_right": access_right,
            "doi": doi,
            "related_identifiers": related or [],
        },
        "files": files
        or [
            {"key": "calls.wav", "size": 12_345, "type": "wav"},
            {"key": "annotations.csv", "size": 3_456, "type": "csv"},
        ],
    }


def _list_response(records: list[dict[str, Any]], total: int | None = None) -> dict[str, Any]:
    return {
        "hits": {
            "hits": records,
            "total": {"value": total if total is not None else len(records)},
        }
    }


# --------------------------------------------------------------------------
# Connector tests
# --------------------------------------------------------------------------


def _make_handler(pages: dict[int, list[dict[str, Any]]], total: int) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        page = int(request.url.params.get("page", "1"))
        records = pages.get(page, [])
        return httpx.Response(200, json=_list_response(records, total=total))

    return httpx.MockTransport(handler)


async def test_fetch_batch_returns_raw_datasets() -> None:
    transport = _make_handler({1: [_hit(101), _hit(102)]}, total=5)
    async with HttpClient(base_url="https://zenodo.org/api", transport=transport) as http:
        connector = ZenodoConnector(http, RateLimiter(rps=1000))
        ctx = ConnectorContext(source_id=uuid.uuid4())
        result = await connector.fetch_batch(ctx, batch_size=2)

    assert len(result.datasets) == 2
    assert result.has_more is True
    assert result.next_cursor == "2"
    for raw in result.datasets:
        assert raw.source_platform == SourcePlatform.ZENODO
        assert str(raw.source_url).startswith("https://zenodo.org/records/")


async def test_pagination_stops_when_consumed_total() -> None:
    transport = _make_handler({1: [_hit(201), _hit(202)]}, total=2)
    async with HttpClient(base_url="https://zenodo.org/api", transport=transport) as http:
        connector = ZenodoConnector(http, RateLimiter(rps=1000))
        ctx = ConnectorContext(source_id=uuid.uuid4())
        result = await connector.fetch_batch(ctx, batch_size=2)

    assert result.has_more is False
    assert result.next_cursor is None


async def test_fetch_one_404() -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"error": "missing"})

    transport = httpx.MockTransport(handler)
    async with HttpClient(base_url="https://zenodo.org/api", transport=transport) as http:
        connector = ZenodoConnector(http, RateLimiter(rps=1000))
        result = await connector.fetch_one("999999")
        assert result is None


# --------------------------------------------------------------------------
# Adapter tests
# --------------------------------------------------------------------------


def _raw_for(hit: dict[str, Any]) -> RawDataset:
    return RawDataset.model_validate(
        {
            "source_native_id": str(hit["id"]),
            "source_platform": SourcePlatform.ZENODO,
            "payload": hit,
            "source_url": f"https://zenodo.org/records/{hit['id']}",
        }
    )


def test_adapter_strips_html_from_description() -> None:
    raw = _raw_for(_hit(101))
    dataset = adapt(raw)
    assert dataset.long_description == "This is a scientific dataset of whale calls."
    assert "<" not in (dataset.long_description or "")
    assert "<" not in dataset.description


def test_adapter_captures_doi_and_creators() -> None:
    raw = _raw_for(_hit(101))
    dataset = adapt(raw)
    assert dataset.doi == "10.5281/zenodo.1234567"
    assert {c.name for c in dataset.creators} == {"Doe, Jane", "Smith, John"}
    assert any(c.affiliation == "MIT" for c in dataset.creators)
    assert any(c.orcid == "0000-0000-0000-0000" for c in dataset.creators)


def test_adapter_partitions_related_identifiers() -> None:
    related = [
        {"identifier": "10.5281/parent.1", "relation": "isDerivedFrom", "scheme": "doi"},
        {"identifier": "10.5281/sibling.2", "relation": "isSupplementTo", "scheme": "doi"},
        {"identifier": "10.5281/cited.3", "relation": "cites", "scheme": "doi"},
    ]
    raw = _raw_for(_hit(101, related=related))
    dataset = adapt(raw)
    assert dataset.derived_from == ["10.5281/parent.1"]
    assert set(dataset.related_to) == {"10.5281/sibling.2", "10.5281/cited.3"}


def test_adapter_modality_audio_only() -> None:
    files = [
        {"key": "a.wav", "type": "wav", "size": 1},
        {"key": "b.flac", "type": "flac", "size": 1},
    ]
    raw = _raw_for(_hit(101, files=files))
    dataset = adapt(raw)
    assert dataset.modality == Modality.AUDIO


def test_adapter_modality_multimodal_when_mixed_kinds() -> None:
    files = [
        {"key": "x.csv", "type": "csv", "size": 1},
        {"key": "y.wav", "type": "wav", "size": 1},
    ]
    raw = _raw_for(_hit(101, files=files))
    dataset = adapt(raw)
    assert dataset.modality == Modality.MULTIMODAL


def test_adapter_modality_other_when_no_recognized_files() -> None:
    files = [{"key": "weird.bin", "type": "bin", "size": 1}]
    raw = _raw_for(_hit(101, files=files))
    dataset = adapt(raw)
    assert dataset.modality == Modality.OTHER


def test_adapter_basic_fields() -> None:
    raw = _raw_for(_hit(101))
    dataset = adapt(raw)
    assert dataset.slug == "zenodo-101"
    assert dataset.source_platform == SourcePlatform.ZENODO.value
    assert dataset.access_type == AccessType.PUBLIC.value
    # normalize_license canonicalises the raw "cc-by-4.0" identifier.
    assert dataset.license == "CC-BY-4.0"
    assert dataset.license_type == LicenseType.PERMISSIVE.value
    assert dataset.api_available is True
    assert "biodiversity" in dataset.domain
    assert dataset.size_bytes == 12_345 + 3_456
    assert dataset.num_files == 2
    assert {"wav", "csv"} <= set(dataset.file_formats)
