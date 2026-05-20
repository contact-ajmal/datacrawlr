"""``BaseConnector`` — the abstract contract every source connector implements.

A connector knows how to talk to one specific upstream catalog. It returns
*raw* payloads; turning those into the canonical ``Dataset`` shape is the
job of the matching adapter in :mod:`datacrawlr.normalization.adapters`.

Subclasses register themselves automatically: as soon as a class supplies
all the abstract methods, ``__init_subclass__`` adds it to the registry
keyed by ``source_platform``. Intermediate abstract subclasses (those
that themselves still have unimplemented abstracts) are skipped.
"""

from __future__ import annotations

import uuid
from abc import ABC, abstractmethod
from datetime import datetime
from typing import Any, ClassVar

from pydantic import BaseModel, ConfigDict, HttpUrl

from datacrawlr.compliance.rate_limit import RateLimiter
from datacrawlr.models.enums import (
    BenchmarkName,
    BenchmarkSource,
    ModelSourcePlatform,
    SourceKind,
    SourcePlatform,
)
from datacrawlr.utils.http import HttpClient
from datacrawlr.utils.logger import get_logger

log = get_logger(__name__)


# ---------------------------------------------------------------------------
# Pydantic models — input/output for the connector contract.
# ---------------------------------------------------------------------------


class RawDataset(BaseModel):
    """A pre-normalization dataset payload, exactly as the source returned it."""

    model_config = ConfigDict(extra="ignore")

    source_native_id: str
    source_platform: SourcePlatform
    payload: dict[str, Any]
    source_url: HttpUrl


class RawModel(BaseModel):
    """A pre-normalization model payload, exactly as the source returned it.

    Parallels :class:`RawDataset` for the Model index lane; lives on the
    same module so connectors can return either shape without an extra
    import boundary.
    """

    model_config = ConfigDict(extra="ignore")

    source_native_id: str
    source_platform: ModelSourcePlatform
    payload: dict[str, Any]
    source_url: HttpUrl


class RawBenchmarkScore(BaseModel):
    """One pre-normalization benchmark result.

    The benchmark lane never creates models; the normalizer looks the
    model up by :attr:`model_huggingface_repo` and silently skips when
    no match exists (the score will be picked up on the next pass
    once the model connector has indexed the row).

    ``raw_row`` carries the full upstream record for audit so the
    operator can drill into a score that looks wrong.
    """

    model_config = ConfigDict(extra="ignore")

    model_huggingface_repo: str
    benchmark: BenchmarkName
    score: float
    score_format: str = "percent"
    source: BenchmarkSource
    measured_at: datetime
    raw_row: dict[str, Any] = {}


class ConnectorContext(BaseModel):
    """State passed into a connector run.

    ``cursor`` is opaque to callers — each connector chooses its own
    representation (page tokens, ``since=`` cursors, ISO timestamps...)
    and is responsible for validating it on input.
    """

    model_config = ConfigDict(extra="ignore")

    source_id: uuid.UUID
    last_run_at: datetime | None = None
    cursor: str | None = None
    config: dict[str, Any] = {}


class ConnectorResult(BaseModel):
    """One batch of fetched items plus paging state.

    Dataset connectors populate ``datasets``; model connectors populate
    ``models``; benchmark connectors populate ``scores``. The three
    lists are independent so a single result object can carry any
    kind without a discriminator at the call site.
    """

    model_config = ConfigDict(extra="ignore")

    datasets: list[RawDataset] = []
    models: list[RawModel] = []
    scores: list[RawBenchmarkScore] = []
    next_cursor: str | None = None
    has_more: bool = False
    errors: list[str] = []


# ---------------------------------------------------------------------------
# Abstract base class.
# ---------------------------------------------------------------------------


class BaseConnector(ABC):
    """Abstract contract for every Datacrawlr source connector.

    ``kind`` chooses which registry the connector lands in:

        * ``"datasets"`` (default) — registers in the dataset connector
          registry; ``source_platform`` should be a :class:`SourcePlatform`.
        * ``"models"`` — registers in the model connector registry;
          ``source_platform`` should be a :class:`ModelSourcePlatform`.
        * ``"benchmarks"`` — registers in the benchmark connector
          registry (used by the leaderboard ingester).

    This keeps the dataset code path utterly untouched: the model lane
    only sees the model registry, the dataset lane only the dataset
    registry, and the two never collide on the shared ``"huggingface"``
    string value.
    """

    # Class-level metadata; must be declared on every concrete subclass.
    source_platform: ClassVar[SourcePlatform | ModelSourcePlatform]
    source_name: ClassVar[str]
    kind: ClassVar[str] = SourceKind.DATASETS.value
    requires_auth: ClassVar[bool] = False
    default_rate_limit_rps: ClassVar[float] = 2.0

    def __init__(
        self,
        http: HttpClient,
        rate_limiter: RateLimiter,
        *,
        source_config: dict[str, Any] | None = None,
    ) -> None:
        self.http = http
        self.rate_limiter = rate_limiter
        # ``source_config`` is the per-source row's ``config`` JSONB. Most
        # connectors ignore it; parametrised connectors (CKAN — one class
        # for many portals) read the discriminator out of here.
        self.source_config: dict[str, Any] = dict(source_config or {})

    # ------------------------------------------------------------------
    # Required interface
    # ------------------------------------------------------------------

    @abstractmethod
    async def fetch_batch(self, ctx: ConnectorContext, batch_size: int = 100) -> ConnectorResult:
        """Fetch one batch of datasets. Subclasses paginate via ``ctx.cursor``."""

    @abstractmethod
    async def fetch_one(self, source_native_id: str) -> RawDataset | None:
        """Refresh a single dataset's metadata by its source-native id."""

    # ------------------------------------------------------------------
    # Optional helpers (sensible defaults; concrete connectors can override).
    # ------------------------------------------------------------------

    async def health_check(self) -> bool:
        """Probe the source. Default implementation pings the configured base URL."""
        base_url = getattr(self.http, "_client", None)
        if base_url is None:  # pragma: no cover — defensive
            return False
        try:
            response = await self.http.get("/")
        except Exception as exc:
            log.warning(
                "connector_health_check_failed",
                source=self.source_name,
                error=str(exc),
            )
            return False
        return 200 <= response.status_code < 500

    # ------------------------------------------------------------------
    # Auto-registration
    # ------------------------------------------------------------------

    def __init_subclass__(cls, **kwargs: Any) -> None:
        super().__init_subclass__(**kwargs)
        # ``__abstractmethods__`` isn't populated yet at __init_subclass__
        # time — ABCMeta computes it after the metaclass __new__ returns.
        # Walk the resolved attributes ourselves and skip registration if
        # any abstract method is still unimplemented.
        has_unimplemented = any(
            getattr(getattr(cls, name, None), "__isabstractmethod__", False) for name in dir(cls)
        )
        if has_unimplemented:
            return
        if not hasattr(cls, "source_platform"):
            return
        # Lazy import to dodge the registry → base circular dep. Pick
        # the registry that matches the connector's declared ``kind`` —
        # the dataset and model registries are separate so the shared
        # "huggingface" string doesn't collide.
        kind = getattr(cls, "kind", SourceKind.DATASETS.value)
        if kind == SourceKind.MODELS.value:
            from datacrawlr.connectors.registry import register_model_connector

            register_model_connector(cls)
        elif kind == SourceKind.BENCHMARKS.value:
            # Benchmark connectors live in their own registry — they
            # share the ``"huggingface"`` platform string with the HF
            # Models connector, but the source_platform value alone
            # isn't enough to disambiguate, so we key benchmarks by
            # (platform, source_name) under the hood.
            from datacrawlr.connectors.registry import register_benchmark_connector

            register_benchmark_connector(cls)
        else:
            from datacrawlr.connectors.registry import register

            register(cls)
