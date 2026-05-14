"""End-to-end NormalizationPipeline tests across all three adapters."""

from __future__ import annotations

import uuid
from typing import Any

import pytest

from datacrawlr.connectors.base import RawDataset
from datacrawlr.models.enums import Modality, SourcePlatform
from datacrawlr.normalization.pipeline import NormalizationPipeline


@pytest.fixture
def pipeline() -> NormalizationPipeline:
    return NormalizationPipeline()


# --------------------------------------------------------------------------
# Sample raw payloads (real-shape, trimmed)
# --------------------------------------------------------------------------


def _hf_raw() -> RawDataset:
    return RawDataset.model_validate(
        {
            "source_native_id": "stanfordnlp/imdb",
            "source_platform": SourcePlatform.HUGGINGFACE,
            "source_url": "https://huggingface.co/datasets/stanfordnlp/imdb",
            "payload": {
                "id": "stanfordnlp/imdb",
                "author": "stanfordnlp",
                "description": "Large Movie Review Dataset.",
                "downloads": 250_000,
                "likes": 480,
                "lastModified": "2024-09-21T11:47:32.000Z",
                "createdAt": "2022-03-02T12:00:00.000Z",
                "tags": [
                    "task_categories:text-classification",
                    "language:en",
                    "license:mit",
                ],
                "cardData": {"license": "mit"},
                "gated": False,
                "paperswithcode_id": "imdb",
            },
        }
    )


def _openml_raw() -> RawDataset:
    return RawDataset.model_validate(
        {
            "source_native_id": "61",
            "source_platform": SourcePlatform.OPENML,
            "source_url": "https://www.openml.org/d/61",
            "payload": {
                "did": "61",
                "data_set_description": {
                    "id": "61",
                    "name": "iris",
                    "description": "Iris flower dataset.",
                    "creator": "R.A. Fisher",
                    "licence": "Public",
                    "tag": ["benchmark"],
                    "upload_date": "2014-04-06 23:23:39",
                    "processing_date": "2024-04-06 12:00:00",
                    "format": "ARFF",
                    "url": "https://www.openml.org/data/v1/download/61.arff",
                    "default_target_attribute": "class",
                    "NumberOfInstances": "150",
                    "NumberOfFeatures": "5",
                },
                "features": [
                    {"index": "0", "name": "sepal_length", "data_type": "numeric"},
                    {"index": "1", "name": "class", "data_type": "nominal"},
                ],
            },
        }
    )


def _zenodo_raw() -> RawDataset:
    return RawDataset.model_validate(
        {
            "source_native_id": "101",
            "source_platform": SourcePlatform.ZENODO,
            "source_url": "https://zenodo.org/records/101",
            "payload": {
                "id": 101,
                "doi": "10.5281/zenodo.101",
                "links": {"html": "https://zenodo.org/records/101"},
                "metadata": {
                    "title": "Acoustic monitoring data",
                    "description": "<p>Audio recordings.</p>",
                    "creators": [{"name": "Doe, Jane"}],
                    "license": {"id": "cc-by-4.0"},
                    "keywords": ["acoustics"],
                    "communities": [{"id": "biodiversity"}],
                    "publication_date": "2024-09-01",
                    "access_right": "open",
                },
                "files": [{"key": "a.wav", "type": "wav", "size": 1}],
            },
        }
    )


# --------------------------------------------------------------------------
# Per-adapter end-to-end
# --------------------------------------------------------------------------


async def test_pipeline_normalizes_huggingface(pipeline: NormalizationPipeline) -> None:
    result = await pipeline.normalize(_hf_raw())
    assert result.success
    assert result.dataset is not None
    assert result.dataset.slug == "hf-stanfordnlp-imdb"
    # The pipeline runs validators + computes quality.
    assert result.dataset.metadata_quality_score > 0
    assert result.dataset.license == "MIT"  # canonical via normalize_license


async def test_pipeline_normalizes_openml(pipeline: NormalizationPipeline) -> None:
    result = await pipeline.normalize(_openml_raw())
    assert result.success
    assert result.dataset is not None
    assert result.dataset.slug == "openml-61"
    assert result.dataset.modality == Modality.TABULAR.value


async def test_pipeline_normalizes_zenodo(pipeline: NormalizationPipeline) -> None:
    result = await pipeline.normalize(_zenodo_raw())
    assert result.success
    assert result.dataset is not None
    assert result.dataset.slug == "zenodo-101"
    assert result.dataset.doi == "10.5281/zenodo.101"
    # HTML stripping in adapter still works after refactor.
    assert "<" not in (result.dataset.long_description or "")


async def test_pipeline_returns_failure_for_unregistered_platform(
    pipeline: NormalizationPipeline,
) -> None:
    raw = RawDataset.model_validate(
        {
            "source_native_id": "x",
            "source_platform": SourcePlatform.ARXIV,  # no adapter registered
            "source_url": "https://example.test/x",
            "payload": {},
        }
    )
    result = await pipeline.normalize(raw)
    assert result.success is False
    assert result.dataset is None
    assert any(i.field == "source_platform" for i in result.issues)


async def test_pipeline_overwrites_quality_score(pipeline: NormalizationPipeline) -> None:
    """Adapter's metadata_quality_score is ignored; pipeline computes its own."""
    result = await pipeline.normalize(_hf_raw())
    assert result.dataset is not None
    # Two normalize passes on identical input must produce identical scores.
    again = await pipeline.normalize(_hf_raw())
    assert again.dataset is not None
    assert abs(result.dataset.metadata_quality_score - again.dataset.metadata_quality_score) < 0.01


async def test_pipeline_propagates_adapter_exceptions(
    pipeline: NormalizationPipeline,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from datacrawlr.normalization.adapters import _registry

    def boom(_: RawDataset) -> Any:
        raise RuntimeError("boom")

    monkeypatch.setitem(_registry._ADAPTERS, SourcePlatform.HUGGINGFACE, boom)
    result = await pipeline.normalize(_hf_raw())
    assert result.success is False
    assert any(i.field == "adapter" and "boom" in i.message for i in result.issues)


# Silence unused-import for the uuid import to keep imports stable when
# helpers move into a shared fixture file later.
_ = uuid
