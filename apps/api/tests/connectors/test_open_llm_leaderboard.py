"""Open LLM Leaderboard connector + composite-score tests.

The connector reads from a HuggingFace dataset; we monkey-patch
``datasets.load_dataset`` to return a small in-memory iterator so the
test stays offline.
"""

from __future__ import annotations

import sys
import types
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from datacrawlr.compliance.rate_limit import RateLimiter
from datacrawlr.connectors.base import ConnectorContext, RawBenchmarkScore
from datacrawlr.connectors.open_llm_leaderboard import (
    OpenLLMLeaderboardConnector,
)
from datacrawlr.enrichment.composite_score import compute_composite_score
from datacrawlr.models.enums import BenchmarkName, BenchmarkSource
from datacrawlr.utils.http import HttpClient

# Trimmed leaderboard fixture — column names + types mirror what
# ``open-llm-leaderboard/contents`` actually publishes.
LEADERBOARD_ROWS: list[dict[str, Any]] = [
    {
        "eval_name": "meta-llama/Llama-3.3-70B-Instruct",
        "submitted_time": "2026-04-10T12:00:00",
        "T": 72.4,
        "IFEval": 88.2,
        "MMLU-PRO": 64.5,
        "GPQA": 47.0,
        "MATH Lvl 5": 41.0,
        "MUSR": 51.2,
    },
    {
        "eval_name": "deepseek-ai/DeepSeek-R1",
        "submitted_time": "2026-05-01T09:00:00",
        "T": 81.5,
        "IFEval": 86.0,
        "MMLU-PRO": 71.2,
        "GPQA": 65.9,
        "MATH Lvl 5": 78.3,
        "MUSR": 55.4,
    },
    # Row with a stale timestamp — should be filtered when
    # ctx.last_run_at is set past it.
    {
        "eval_name": "meta-llama/Llama-2-7B",
        "submitted_time": "2024-01-01T00:00:00",
        "T": 31.0,
        "IFEval": 42.0,
        "MMLU-PRO": 25.0,
        "GPQA": 18.0,
        "MATH Lvl 5": 5.0,
        "MUSR": 22.0,
    },
    # Row with no model id — should be skipped.
    {"submitted_time": "2026-05-15T00:00:00", "T": 50.0, "IFEval": 50.0},
]


@pytest.fixture(autouse=True)
def _stub_datasets(monkeypatch: pytest.MonkeyPatch) -> None:
    """Replace ``datasets.load_dataset`` with a tiny iterator stub.

    The real library hits the network and pulls Parquet — we want
    determinism + offline execution.
    """

    def fake_load_dataset(
        dataset: str, *, split: str = "train", streaming: bool = False
    ) -> list[dict[str, Any]]:
        return list(LEADERBOARD_ROWS)

    fake_module = types.SimpleNamespace(load_dataset=fake_load_dataset)
    monkeypatch.setitem(sys.modules, "datasets", fake_module)


async def test_fetch_batch_emits_one_raw_per_benchmark_cell() -> None:
    async with HttpClient(base_url="https://huggingface.co") as http:
        connector = OpenLLMLeaderboardConnector(http, RateLimiter(rps=1000))
        ctx = ConnectorContext(source_id=uuid.uuid4())
        result = await connector.fetch_batch(ctx, batch_size=100)

    assert result.has_more is False
    # 3 rows with model ids x 5 benchmark columns (IFEval, MMLU-PRO,
    # GPQA, MATH Lvl 5, MUSR) = 15 score rows; row with no model id
    # is skipped.
    assert len(result.scores) == 15
    for raw in result.scores:
        assert isinstance(raw, RawBenchmarkScore)
        assert raw.source == BenchmarkSource.OPEN_LLM_LEADERBOARD
        assert raw.score_format == "percent"
        assert raw.measured_at.tzinfo is not None


async def test_fetch_batch_filters_rows_older_than_last_run() -> None:
    async with HttpClient(base_url="https://huggingface.co") as http:
        connector = OpenLLMLeaderboardConnector(http, RateLimiter(rps=1000))
        ctx = ConnectorContext(
            source_id=uuid.uuid4(),
            last_run_at=datetime(2026, 1, 1, tzinfo=UTC),
        )
        result = await connector.fetch_batch(ctx)

    # Stale Llama-2 row (Jan 2024) is excluded; the two 2026 rows
    # contribute 5 benchmarks each = 10 emitted scores.
    assert len(result.scores) == 10
    repos = {r.model_huggingface_repo for r in result.scores}
    assert "meta-llama/llama-2-7b" not in repos


async def test_fetch_batch_emits_correct_benchmark_names() -> None:
    """Column-name normalisation maps display strings ("MATH Lvl 5",
    "MMLU-PRO") onto the canonical :class:`BenchmarkName` enums."""
    async with HttpClient(base_url="https://huggingface.co") as http:
        connector = OpenLLMLeaderboardConnector(http, RateLimiter(rps=1000))
        ctx = ConnectorContext(source_id=uuid.uuid4())
        result = await connector.fetch_batch(ctx)

    seen = {raw.benchmark for raw in result.scores}
    assert BenchmarkName.IFEVAL in seen
    assert BenchmarkName.MMLU_PRO in seen
    assert BenchmarkName.GPQA in seen
    assert BenchmarkName.MATH in seen
    assert BenchmarkName.MUSR in seen


async def test_fetch_batch_lowercases_repo_for_dedup_anchor() -> None:
    """``meta-llama/Llama-3.3-70B-Instruct`` → ``meta-llama/llama-3.3-70b-instruct``
    so the lookup against ModelRow.huggingface_repo lands."""
    async with HttpClient(base_url="https://huggingface.co") as http:
        connector = OpenLLMLeaderboardConnector(http, RateLimiter(rps=1000))
        ctx = ConnectorContext(source_id=uuid.uuid4())
        result = await connector.fetch_batch(ctx)
    assert "meta-llama/llama-3.3-70b-instruct" in {
        r.model_huggingface_repo for r in result.scores
    }


async def test_fetch_batch_sets_next_cursor_to_latest_timestamp() -> None:
    async with HttpClient(base_url="https://huggingface.co") as http:
        connector = OpenLLMLeaderboardConnector(http, RateLimiter(rps=1000))
        ctx = ConnectorContext(source_id=uuid.uuid4())
        result = await connector.fetch_batch(ctx)
    assert result.next_cursor is not None
    # The newest row in the fixture is the DeepSeek-R1 row at
    # 2026-05-01; the cursor should be at least that recent.
    parsed = datetime.fromisoformat(result.next_cursor)
    assert parsed >= datetime(2026, 5, 1, tzinfo=UTC) - timedelta(days=1)


# --------------------------------------------------------------------------
# compute_composite_score
# --------------------------------------------------------------------------


def test_composite_score_weighted_average_matches_hand_math() -> None:
    """Hand-computed: MMLU_PRO=70 (w=1.5) + GPQA=60 (w=1.5)
    + IFEVAL=80 (w=1.2) + MATH=50 (w=1.0)
    = (70*1.5 + 60*1.5 + 80*1.2 + 50*1.0) / (1.5+1.5+1.2+1.0)
    = (105 + 90 + 96 + 50) / 5.2
    = 341 / 5.2 = 65.58
    """
    score = compute_composite_score(
        [
            (BenchmarkName.MMLU_PRO, 70.0),
            (BenchmarkName.GPQA, 60.0),
            (BenchmarkName.IFEVAL, 80.0),
            (BenchmarkName.MATH, 50.0),
        ]
    )
    assert score is not None
    assert abs(score - 65.58) < 0.01


def test_composite_score_ignores_unknown_benchmarks() -> None:
    """Benchmarks not in the editorial roster don't contribute."""
    only_score = compute_composite_score([(BenchmarkName.MMLU_PRO, 80.0)])
    with_noise = compute_composite_score(
        [
            (BenchmarkName.MMLU_PRO, 80.0),
            # ARENA_ELO isn't on the weighted roster — should be ignored.
            (BenchmarkName.ARENA_ELO, 1500.0),
        ]
    )
    assert only_score == with_noise


def test_composite_score_returns_none_when_no_roster_match() -> None:
    """A model with only out-of-roster benchmarks gets no composite."""
    assert (
        compute_composite_score([(BenchmarkName.ARENA_ELO, 1400.0)]) is None
    )


def test_composite_score_clips_out_of_range_values() -> None:
    """A leaderboard reporting 110% on one benchmark shouldn't blow up
    the composite."""
    score = compute_composite_score(
        [
            (BenchmarkName.MMLU_PRO, 110.0),  # clipped to 100
            (BenchmarkName.GPQA, -5.0),  # clipped to 0
        ]
    )
    assert score == pytest.approx(50.0)
