"""Composite score + rank derivation for models.

Two surfaces:

    :func:`compute_composite_score`  — pure function. Weighted
        average over the six benchmarks Datacrawlr considers
        editorially load-bearing. Re-derived from the per-benchmark
        rows on every benchmark upsert so the on-row aggregate stays
        fresh between full passes.

    :func:`recompute_all_ranks`      — batch. ORDER BY composite_score
        DESC NULLS LAST; writes ``models.composite_rank``. Too
        expensive to maintain on every per-score upsert, so the
        rank backfills nightly via :func:`recompute_composite_ranks`
        Celery task.

The weights are editorial — they reflect what Datacrawlr displays
"best model" by, not any one benchmark's own scoring. Easy to tweak
in :data:`_BENCHMARK_WEIGHTS` later without touching schema.
"""

from __future__ import annotations

from collections.abc import Iterable

from datacrawlr.models.enums import BenchmarkName

# Editorial weights — see :func:`compute_composite_score` for the
# rationale. Benchmarks not listed here are NOT factored into the
# composite (we'd rather under-weight unknown benchmarks than guess
# their meaning). When a model only carries a subset of these
# benchmarks the weighted average normalises by the weights it does
# have, so a partial roster still produces a fair score.
_BENCHMARK_WEIGHTS: dict[BenchmarkName, float] = {
    BenchmarkName.MMLU_PRO: 1.5,
    BenchmarkName.GPQA: 1.5,
    BenchmarkName.HUMANEVAL: 1.0,
    BenchmarkName.BFCL: 1.0,
    BenchmarkName.MATH: 1.0,
    BenchmarkName.AIME: 1.0,
    BenchmarkName.IFEVAL: 1.2,
    BenchmarkName.MUSR: 0.8,
}


def compute_composite_score(
    scores: Iterable[tuple[BenchmarkName | str, float]],
) -> float | None:
    """Weighted average over the editorial benchmark roster.

    ``scores`` is an iterable of ``(benchmark, raw_score)`` pairs —
    the caller supplies whatever scores the model carries. Returns
    ``None`` when none of the supplied benchmarks are in the
    editorial roster (we don't fabricate a score from nothing).

    All scores are assumed to be on the 0-100 scale that the major
    leaderboards publish. Out-of-range values are clipped — better
    a slightly-truncated score than an outlier pulling the average
    to a nonsense number.
    """
    weighted_sum = 0.0
    weight_total = 0.0
    for benchmark, raw_score in scores:
        try:
            bench_enum = (
                benchmark
                if isinstance(benchmark, BenchmarkName)
                else BenchmarkName(benchmark)
            )
        except ValueError:
            continue
        weight = _BENCHMARK_WEIGHTS.get(bench_enum)
        if weight is None:
            continue
        if raw_score is None:
            continue
        clipped = max(0.0, min(100.0, float(raw_score)))
        weighted_sum += clipped * weight
        weight_total += weight

    if weight_total == 0.0:
        return None
    return round(weighted_sum / weight_total, 2)


__all__ = ["compute_composite_score"]
