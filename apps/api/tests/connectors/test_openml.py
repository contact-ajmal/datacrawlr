"""OpenML connector + adapter tests."""

from __future__ import annotations

import uuid
from typing import Any

import httpx

from datacrawlr.compliance.rate_limit import RateLimiter
from datacrawlr.connectors.base import ConnectorContext, RawDataset
from datacrawlr.connectors.openml import OpenMLConnector
from datacrawlr.models.enums import LicenseType, MLTask, Modality, SourcePlatform
from datacrawlr.normalization.adapters.openml import adapt
from datacrawlr.utils.http import HttpClient

# --------------------------------------------------------------------------
# Fixtures
# --------------------------------------------------------------------------


def _list_response(dids: list[str]) -> dict[str, Any]:
    return {
        "data": {
            "dataset": [{"did": did, "name": f"openml-{did}", "status": "active"} for did in dids]
        }
    }


def _description(did: str, *, target: str, target_type: str = "nominal") -> dict[str, Any]:
    return {
        "data_set_description": {
            "id": did,
            "name": f"openml-{did}",
            "description": f"Synthetic dataset {did}.",
            "creator": "Alice, Bob",
            "licence": "cc-by",
            "tag": ["benchmark", "uci"],
            "upload_date": "2020-01-01 12:00:00",
            "processing_date": "2024-06-01 12:00:00",
            "format": "ARFF",
            "url": f"https://www.openml.org/data/v1/download/{did}.arff",
            "default_target_attribute": target,
            "NumberOfInstances": "150",
            "NumberOfFeatures": "5",
        }
    }


def _features(target: str, target_type: str) -> dict[str, Any]:
    return {
        "data_features": {
            "feature": [
                {"index": "0", "name": "petal_length", "data_type": "numeric"},
                {"index": "1", "name": "petal_width", "data_type": "numeric"},
                {"index": "2", "name": target, "data_type": target_type},
            ]
        }
    }


def _make_handler(
    dids: list[str], *, target_type: str = "nominal", target: str = "class"
) -> httpx.MockTransport:
    """Build a mock transport that handles list + per-id description + features."""

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path.endswith("/data/list"):
            # Mimic OpenML's real behaviour: it ignores limit/offset and
            # returns the full catalogue every call. The connector slices
            # client-side.
            return httpx.Response(200, json=_list_response(dids))
        if "/data/features/" in path:
            did = path.rsplit("/", 1)[-1]
            return httpx.Response(200, json=_features(target, target_type))
        if "/data/" in path and not path.endswith("/list"):
            did = path.rsplit("/", 1)[-1]
            return httpx.Response(
                200, json=_description(did, target=target, target_type=target_type)
            )
        return httpx.Response(404, json={"error": "unknown route"})

    return httpx.MockTransport(handler)


# --------------------------------------------------------------------------
# Connector tests
# --------------------------------------------------------------------------


async def test_fetch_batch_returns_raw_datasets() -> None:
    # Catalog has 5 entries; batch_size=3 should return the first three and
    # signal "more" via the cursor. OpenML's `/data/list` ignores limit, so
    # the connector slices client-side.
    transport = _make_handler(["1", "2", "3", "4", "5"])
    async with HttpClient(
        base_url="https://www.openml.org/api/v1/json", transport=transport
    ) as http:
        connector = OpenMLConnector(http, RateLimiter(rps=1000))
        ctx = ConnectorContext(source_id=uuid.uuid4())
        result = await connector.fetch_batch(ctx, batch_size=3)

    assert len(result.datasets) == 3
    ids = sorted(r.source_native_id for r in result.datasets)
    assert ids == ["1", "2", "3"]
    for raw in result.datasets:
        assert raw.source_platform == SourcePlatform.OPENML
        assert "data_set_description" in raw.payload
        assert raw.payload["features"]
        assert str(raw.source_url).endswith(f"/d/{raw.source_native_id}")
    assert result.has_more is True
    assert result.next_cursor == "3"


async def test_fetch_batch_stops_when_partial_page() -> None:
    transport = _make_handler(["10", "11"])
    async with HttpClient(
        base_url="https://www.openml.org/api/v1/json", transport=transport
    ) as http:
        connector = OpenMLConnector(http, RateLimiter(rps=1000))
        ctx = ConnectorContext(source_id=uuid.uuid4())
        result = await connector.fetch_batch(ctx, batch_size=10)

    assert len(result.datasets) == 2
    assert result.has_more is False
    assert result.next_cursor is None


async def test_fetch_one_returns_none_on_404() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, json={"error": "missing"})

    transport = httpx.MockTransport(handler)
    async with HttpClient(
        base_url="https://www.openml.org/api/v1/json", transport=transport
    ) as http:
        connector = OpenMLConnector(http, RateLimiter(rps=1000))
        result = await connector.fetch_one("999999")
        assert result is None


# --------------------------------------------------------------------------
# Adapter tests
# --------------------------------------------------------------------------


def _build_payload(*, target: str, target_type: str) -> RawDataset:
    return RawDataset.model_validate(
        {
            "source_native_id": "1",
            "source_platform": SourcePlatform.OPENML,
            "source_url": "https://www.openml.org/d/1",
            "payload": {
                "did": "1",
                **_description("1", target=target, target_type=target_type),
                "features": _features(target, target_type)["data_features"]["feature"],
            },
        }
    )


def test_adapter_modality_is_always_tabular() -> None:
    raw = _build_payload(target="class", target_type="nominal")
    dataset = adapt(raw)
    assert dataset.modality == Modality.TABULAR


def test_adapter_infers_classification_for_nominal_target() -> None:
    raw = _build_payload(target="class", target_type="nominal")
    dataset = adapt(raw)
    assert MLTask.CLASSIFICATION in dataset.ml_task
    assert MLTask.REGRESSION not in dataset.ml_task


def test_adapter_infers_regression_for_numeric_target() -> None:
    raw = _build_payload(target="price", target_type="numeric")
    dataset = adapt(raw)
    assert MLTask.REGRESSION in dataset.ml_task
    assert MLTask.CLASSIFICATION not in dataset.ml_task


def test_adapter_produces_schema_field_list() -> None:
    raw = _build_payload(target="class", target_type="nominal")
    dataset = adapt(raw)
    assert dataset.schema is not None
    schema_names = [f.name for f in dataset.schema]
    assert "petal_length" in schema_names
    assert "class" in schema_names
    assert dataset.num_rows == 150


def test_adapter_basic_field_mapping() -> None:
    raw = _build_payload(target="class", target_type="nominal")
    dataset = adapt(raw)
    assert dataset.slug == "openml-1"
    assert dataset.source_platform == SourcePlatform.OPENML.value
    assert "Alice" in [c.name for c in dataset.creators]
    # normalize_license maps the raw "cc-by" onto the canonical 4.0 identifier.
    assert dataset.license == "CC-BY-4.0"
    assert dataset.license_type == LicenseType.PERMISSIVE.value
    assert dataset.file_formats == ["ARFF"]
    assert dataset.benchmark_available is True
    assert dataset.api_available is True
    assert dataset.tags == ["benchmark", "uci"]
    assert dataset.created_at is not None
    assert dataset.updated_at is not None
    # metadata_quality_score is computed by the pipeline (not the adapter)
    # — covered by tests/normalization/test_pipeline.py.
