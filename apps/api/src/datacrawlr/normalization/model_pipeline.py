"""End-to-end normalization pipeline for the Model lane.

Parallel to :class:`~datacrawlr.normalization.pipeline.NormalizationPipeline`
on the dataset side. Routes a :class:`RawModel` through the model-side
adapter registry, runs a minimal quality check, and returns a result the
orchestrator can turn into a DB upsert.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict

from datacrawlr.connectors.base import RawModel
from datacrawlr.models.model_card import Model
from datacrawlr.normalization.adapters._model_registry import dispatch_model
from datacrawlr.normalization.validators import ValidationIssue
from datacrawlr.utils.logger import get_logger

log = get_logger(__name__)


class ModelNormalizationResult(BaseModel):
    """One model-adapter pass — canonical Model plus diagnostics."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    model: Model | None = None
    issues: list[ValidationIssue] = []
    success: bool = False


class ModelNormalizationPipeline:
    """Coordinates adapter dispatch + quality scoring for the model lane.

    The dataset pipeline ships a full validators / quality module; the
    model lane reuses the structural ``ValidationIssue`` type for shape
    consistency but defers richer validators until a follow-up phase.
    For now: adapter dispatch + a basic "required field present" check
    keeps the catalogue from filling with empty rows.
    """

    async def normalize(self, raw: RawModel) -> ModelNormalizationResult:
        try:
            model = dispatch_model(raw)
        except Exception as exc:
            log.error(
                "model_adapter_raised",
                source_platform=str(raw.source_platform),
                source_native_id=raw.source_native_id,
                error=str(exc),
            )
            return ModelNormalizationResult(
                model=None,
                issues=[
                    ValidationIssue(
                        field="adapter",
                        severity="error",
                        message=f"adapter raised: {type(exc).__name__}: {exc!s}",
                    )
                ],
                success=False,
            )

        if model is None:
            return ModelNormalizationResult(
                model=None,
                issues=[
                    ValidationIssue(
                        field="source_platform",
                        severity="error",
                        message=(
                            f"no model adapter registered for {raw.source_platform!s}"
                        ),
                    )
                ],
                success=False,
            )

        issues: list[ValidationIssue] = []
        if not model.slug:
            issues.append(
                ValidationIssue(
                    field="slug", severity="error", message="empty slug"
                )
            )
        if not model.name:
            issues.append(
                ValidationIssue(
                    field="name", severity="error", message="empty name"
                )
            )

        has_errors = any(i.severity == "error" for i in issues)
        return ModelNormalizationResult(
            model=model, issues=issues, success=not has_errors
        )


__all__ = ["ModelNormalizationPipeline", "ModelNormalizationResult"]
