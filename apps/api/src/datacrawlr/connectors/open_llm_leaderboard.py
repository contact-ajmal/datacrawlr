"""Open LLM Leaderboard benchmark harvester.

The leaderboard publishes its scores as a public HuggingFace dataset
(``open-llm-leaderboard/contents``). We consume that table directly
rather than scraping the UI — same data, less load on the upstream,
and a stable Parquet/Arrow format.

CRITICAL: This is metadata harvesting from a published dataset.
Attribution stays intact via ``BenchmarkSource.OPEN_LLM_LEADERBOARD``
on every score we emit; we never re-host the leaderboard's raw rows.

The connector streams the dataset (no full download) and emits one
:class:`RawBenchmarkScore` per (model, benchmark) cell. Models the
leaderboard scored that we *don't* have indexed yet are silently
skipped at the normalizer step — they'll get scored on the next
harvest after the HF Models crawler picks them up.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from datacrawlr.connectors.base import (
    BaseConnector,
    ConnectorContext,
    ConnectorResult,
    RawBenchmarkScore,
    RawModel,
)
from datacrawlr.models.enums import (
    BenchmarkName,
    BenchmarkSource,
    ModelSourcePlatform,
    SourceKind,
)
from datacrawlr.utils.logger import get_logger

log = get_logger(__name__)


# Column → BenchmarkName mapping. The leaderboard names rotate
# subtly across revisions ("MATH Lvl 5" vs "math-lvl-5" vs "math")
# and ship paired "Raw" siblings alongside each normalised score; we
# only want the normalised column. ``_norm_col`` folds whitespace,
# punctuation, and the trailing "raw" marker so both variants land
# on the same key. The "raw" suffix is then filtered out at lookup.
_COLUMN_TO_BENCHMARK: dict[str, BenchmarkName] = {
    "ifeval": BenchmarkName.IFEVAL,
    "musr": BenchmarkName.MUSR,
    "math": BenchmarkName.MATH,
    "mathlvl5": BenchmarkName.MATH,
    "gpqa": BenchmarkName.GPQA,
    "mmlupro": BenchmarkName.MMLU_PRO,
    "mmlu": BenchmarkName.MMLU,
}

# Column whose value is the overall composite the leaderboard reports.
# We don't store it as a benchmark — the project's
# :func:`compute_composite_score` re-derives it from individual
# rows with project-specific weighting.
_COMPOSITE_COLUMN = "T"

# Timestamp column. Different revisions of the dataset have used
# slightly different names; try them in order. ``Submission Date`` is
# the live leaderboard's current header; the lowercase variants
# survive older fixtures.
_TIMESTAMP_COLUMNS = (
    "Submission Date",
    "Upload To Hub Date",
    "submitted_time",
    "submission_date",
    "date",
    "updated_at",
)

# Model id column. Order matters — ``fullname`` is the live
# leaderboard's HF repo id (matches our ``models.huggingface_repo``),
# while ``eval_name`` carries a precision suffix that won't.
_MODEL_ID_COLUMNS = ("fullname", "model_name", "model", "eval_name")


def _norm_col(name: str) -> str:
    """Fold leaderboard column names so spacing/punctuation differences
    don't break the mapping."""
    return (
        name.lower()
        .replace(" ", "")
        .replace("-", "")
        .replace("_", "")
        .replace(".", "")
    )


class OpenLLMLeaderboardConnector(BaseConnector):
    """Harvest benchmark scores from the Open LLM Leaderboard dataset."""

    source_platform = ModelSourcePlatform.HUGGINGFACE
    source_name = "Open LLM Leaderboard"
    kind = SourceKind.BENCHMARKS.value
    requires_auth = False
    default_rate_limit_rps = 1.0
    HF_DATASET = "open-llm-leaderboard/contents"

    async def fetch_batch(
        self, ctx: ConnectorContext, batch_size: int = 500
    ) -> ConnectorResult:
        """Stream the leaderboard dataset and emit one score per (model, benchmark).

        Streaming mode avoids loading the whole table into memory —
        the dataset is hundreds of MB once a couple of years' worth
        of submissions have accumulated. We bail after ``batch_size``
        emitted scores so the orchestrator can flush + fan out before
        we walk the rest.

        Cursor: ISO-formatted ``submitted_time`` of the most recent
        row processed. Rows older than ``ctx.last_run_at`` are
        skipped — they were already harvested on a previous run.
        """
        from datasets import load_dataset

        dataset_name = (
            self.source_config.get("hf_dataset")
            or ctx.config.get("hf_dataset")
            or self.HF_DATASET
        )

        # Eager import + load. ``streaming=True`` keeps the iterator
        # lazy so we can cap on batch_size without pulling the rest.
        try:
            stream = load_dataset(
                dataset_name, split="train", streaming=True
            )
        except Exception as exc:
            log.error(
                "open_llm_leaderboard_load_failed",
                dataset=dataset_name,
                error=str(exc),
                error_type=type(exc).__name__,
            )
            return ConnectorResult(scores=[], errors=[str(exc)])

        cutoff = ctx.last_run_at
        scores: list[RawBenchmarkScore] = []
        seen_rows = 0
        skipped_old = 0
        skipped_unknown_model = 0
        latest_seen: datetime | None = None

        for row in stream:
            if seen_rows >= batch_size * 10:
                # Hard ceiling — we walked far enough to fill the
                # emission budget without finding new rows; bail so a
                # full table doesn't lock the connector for an hour.
                break
            seen_rows += 1

            if not isinstance(row, dict):
                continue

            measured_at = _row_timestamp(row)
            if measured_at is None:
                # Without a timestamp we can't dedup across runs;
                # use ``now`` so the first index lands but we don't
                # re-emit the same score on every refresh.
                measured_at = datetime.now(UTC)
            elif cutoff is not None and measured_at < cutoff:
                skipped_old += 1
                continue

            latest_seen = measured_at if latest_seen is None else max(
                latest_seen, measured_at
            )

            repo_id = _row_model_id(row)
            if not repo_id:
                skipped_unknown_model += 1
                continue

            for col, value in row.items():
                col_name = str(col)
                # The leaderboard ships paired "X Raw" columns alongside
                # the normalised score; skip the raw siblings so each
                # benchmark contributes exactly one row.
                if col_name.lower().endswith(" raw"):
                    continue
                benchmark = _COLUMN_TO_BENCHMARK.get(_norm_col(col_name))
                if benchmark is None:
                    continue
                numeric = _coerce_float(value)
                if numeric is None:
                    continue
                scores.append(
                    RawBenchmarkScore(
                        model_huggingface_repo=repo_id.lower(),
                        benchmark=benchmark,
                        score=numeric,
                        score_format="percent",
                        source=BenchmarkSource.OPEN_LLM_LEADERBOARD,
                        measured_at=measured_at,
                        raw_row={
                            "eval_name": repo_id,
                            "column": col,
                            "value": value,
                            "composite": row.get(_COMPOSITE_COLUMN),
                        },
                    )
                )
                if len(scores) >= batch_size:
                    break
            if len(scores) >= batch_size:
                break

        next_cursor = (
            latest_seen.isoformat() if latest_seen is not None else None
        )
        log.info(
            "open_llm_leaderboard_batch",
            dataset=dataset_name,
            rows_seen=seen_rows,
            scores_emitted=len(scores),
            skipped_old=skipped_old,
            skipped_unknown_model=skipped_unknown_model,
            next_cursor=next_cursor,
        )
        # has_more=False because we don't paginate within one run —
        # each tick re-streams from the top using the timestamp
        # cutoff. Reasonable since the harvest cadence is daily and
        # the new-row count between runs is small.
        return ConnectorResult(
            scores=scores,
            next_cursor=next_cursor,
            has_more=False,
        )

    async def fetch_one(self, source_native_id: str) -> RawModel | None:
        """No single-model fetch — the leaderboard is read in batch."""
        return None


# --------------------------------------------------------------------------
# Helpers
# --------------------------------------------------------------------------


def _row_timestamp(row: dict[str, Any]) -> datetime | None:
    for col in _TIMESTAMP_COLUMNS:
        if col in row:
            parsed = _parse_iso(row[col])
            if parsed is not None:
                return parsed
    return None


def _row_model_id(row: dict[str, Any]) -> str | None:
    for col in _MODEL_ID_COLUMNS:
        value = row.get(col)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _parse_iso(value: object) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        # Treat naive datetimes as UTC — leaderboard timestamps are
        # always in UTC even when they elide the suffix.
        parsed = parsed.replace(tzinfo=UTC)
    return parsed


def _coerce_float(value: object) -> float | None:
    """Pull a sensible numeric out of leaderboard cell values.

    Cells are usually ``float``; occasionally ``None`` (no score) or
    ``str`` ("N/A", "—"). Non-numerics are skipped.
    """
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        return float(value)
    if isinstance(value, str):
        cleaned = value.strip().rstrip("%")
        if not cleaned or cleaned.lower() in {"n/a", "na", "—", "-"}:
            return None
        try:
            return float(cleaned)
        except ValueError:
            return None
    return None


__all__ = ["OpenLLMLeaderboardConnector"]
