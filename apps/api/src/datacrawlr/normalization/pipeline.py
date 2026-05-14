"""End-to-end normalization pipeline.

Routes a ``RawDataset`` through the registered adapter for its
``source_platform``, runs the validators, computes the metadata-quality
score, and returns a ``NormalizationResult`` for the orchestrator.

Adapters auto-register on import (see ``adapters/base.py``); the pipeline
itself stays stateless and cheap to instantiate.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from datacrawlr.connectors.base import RawDataset
from datacrawlr.models.dataset import Dataset
from datacrawlr.normalization.adapters._registry import dispatch
from datacrawlr.normalization.quality import compute_quality_score
from datacrawlr.normalization.validators import ValidationIssue, validate
from datacrawlr.utils.logger import get_logger

log = get_logger(__name__)


class NormalizationResult(BaseModel):
    """One adapter pass — dataset plus diagnostics."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    dataset: Dataset | None = None
    issues: list[ValidationIssue] = []
    success: bool = False


class NormalizationPipeline:
    """Coordinates adapter dispatch + validation + quality scoring.

    Side-effect-free except for the structured-log emit in error paths.
    """

    async def normalize(self, raw: RawDataset) -> NormalizationResult:
        try:
            dataset = dispatch(raw)
        except Exception as exc:
            log.error(
                "adapter_raised",
                source_platform=str(raw.source_platform),
                source_native_id=raw.source_native_id,
                error=str(exc),
            )
            return NormalizationResult(
                dataset=None,
                issues=[
                    ValidationIssue(
                        field="adapter",
                        severity="error",
                        message=f"adapter raised: {type(exc).__name__}: {exc!s}",
                    )
                ],
                success=False,
            )

        if dataset is None:
            return NormalizationResult(
                dataset=None,
                issues=[
                    ValidationIssue(
                        field="source_platform",
                        severity="error",
                        message=f"no adapter registered for {raw.source_platform!s}",
                    )
                ],
                success=False,
            )

        issues = validate(dataset)
        quality = compute_quality_score(dataset, issues)
        dataset = dataset.model_copy(update={"metadata_quality_score": quality})

        has_errors = any(issue.severity == "error" for issue in issues)
        return NormalizationResult(dataset=dataset, issues=issues, success=not has_errors)


__all__ = ["NormalizationPipeline", "NormalizationResult"]
