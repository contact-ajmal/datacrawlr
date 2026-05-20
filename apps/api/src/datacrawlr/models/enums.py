"""Canonical enums for Datacrawlr.

All enums inherit from :class:`enum.StrEnum` (Python 3.11+) so they serialize
cleanly to JSON and round-trip through Pydantic and SQLAlchemy without
explicit converters.
"""

from __future__ import annotations

from enum import StrEnum


class Modality(StrEnum):
    TEXT = "text"
    IMAGE = "image"
    AUDIO = "audio"
    VIDEO = "video"
    TABULAR = "tabular"
    MULTIMODAL = "multimodal"
    GRAPH = "graph"
    TIME_SERIES = "time_series"
    OTHER = "other"


class MLTask(StrEnum):
    CLASSIFICATION = "classification"
    REGRESSION = "regression"
    CLUSTERING = "clustering"
    GENERATION = "generation"
    SUMMARIZATION = "summarization"
    TRANSLATION = "translation"
    QA = "qa"
    NER = "ner"
    OBJECT_DETECTION = "object_detection"
    SEGMENTATION = "segmentation"
    ASR = "asr"
    TTS = "tts"
    REINFORCEMENT_LEARNING = "reinforcement_learning"
    OTHER = "other"


class LicenseType(StrEnum):
    PERMISSIVE = "permissive"
    COPYLEFT = "copyleft"
    NON_COMMERCIAL = "non_commercial"
    RESTRICTIVE = "restrictive"
    PROPRIETARY = "proprietary"
    PUBLIC_DOMAIN = "public_domain"
    UNKNOWN = "unknown"


class AccessType(StrEnum):
    PUBLIC = "public"
    GATED = "gated"
    REQUIRES_AUTH = "requires_auth"
    RESTRICTED = "restricted"


class WarningLevel(StrEnum):
    INFO = "info"
    WARN = "warn"
    DANGER = "danger"


class SourcePlatform(StrEnum):
    HUGGINGFACE = "huggingface"
    KAGGLE = "kaggle"
    OPENML = "openml"
    ZENODO = "zenodo"
    FIGSHARE = "figshare"
    DATAVERSE = "dataverse"
    CKAN = "ckan"
    GITHUB = "github"
    SCHEMA_ORG = "schema_org"
    ARXIV = "arxiv"
    OTHER = "other"


class EdgeKind(StrEnum):
    DERIVED = "derived"
    SIMILAR = "similar"
    BENCHMARK = "benchmark"
    CITES = "cites"


# ---------------------------------------------------------------------------
# Models (Phase E5 — LLM index alongside the dataset catalog)
# ---------------------------------------------------------------------------


class SourceKind(StrEnum):
    """What a :class:`SourceRow` is configured to ingest.

    ``datasets`` keeps the historic behaviour (every existing source
    row defaults to this on the migration); ``models`` and
    ``benchmarks`` are the new model-index lanes.
    """

    DATASETS = "datasets"
    MODELS = "models"
    BENCHMARKS = "benchmarks"


class ModelSourcePlatform(StrEnum):
    """Upstream registries we index models from.

    Reuses the dataset-side ``huggingface`` value verbatim — HF serves
    both surfaces from the same API host. Pricing-only / API-only
    vendors (Anthropic, OpenAI, Google) get their own values.
    """

    HUGGINGFACE = "huggingface"
    OPENROUTER = "openrouter"
    ANTHROPIC = "anthropic"
    OPENAI = "openai"
    GOOGLE = "google"
    META = "meta"
    MISTRAL = "mistral"
    DEEPSEEK = "deepseek"
    QWEN = "qwen"
    OTHER = "other"


class ModelAccessType(StrEnum):
    """How the model itself can be consumed.

    ``open-weights`` — weights publicly downloadable (most HF models).
    ``open-source`` — weights *and* training code/data published with a
        compatible license (Pythia, OLMo, etc).
    ``commercial-api`` — accessible only via a paid endpoint (Anthropic,
        OpenAI API products, Vertex AI).
    ``closed-weights`` — weights are gated or undisclosed but the model
        is known to exist (mostly research artefacts).
    """

    OPEN_WEIGHTS = "open-weights"
    OPEN_SOURCE = "open-source"
    COMMERCIAL_API = "commercial-api"
    CLOSED_WEIGHTS = "closed-weights"


class BenchmarkName(StrEnum):
    """Canonical benchmark identifiers we track scores against.

    Values are lower-kebab so they survive the URL / cache-key / JSON
    round-trip unchanged. ``mmlu`` (legacy, lower trust) coexists with
    ``mmlu-pro`` so we can keep historic scores without conflating them.
    """

    MMLU_PRO = "mmlu-pro"
    GPQA = "gpqa"
    HUMANEVAL = "humaneval"
    MATH = "math"
    IFEVAL = "ifeval"
    MUSR = "musr"
    BFCL = "bfcl"
    ARENA_ELO = "arena-elo"
    MMLU = "mmlu"
    AIME = "aime"
    SWE_BENCH = "swe-bench-verified"
    LIVECODEBENCH = "livecodebench"


class BenchmarkSource(StrEnum):
    """Who reported a given benchmark score.

    ``vendor-reported`` / ``paper-reported`` numbers ride on
    self-attestation and should be displayed with provenance; the
    leaderboard sources go through a third-party harness.
    """

    OPEN_LLM_LEADERBOARD = "open-llm-leaderboard"
    ARTIFICIAL_ANALYSIS = "artificial-analysis"
    LMSYS_ARENA = "lmsys-arena"
    VENDOR_REPORTED = "vendor-reported"
    PAPER_REPORTED = "paper-reported"
    OTHER = "other"


class ModelRelationKind(StrEnum):
    """How a model relates to a dataset.

    ``trained-on``      — base pretraining corpus.
    ``finetuned-on``    — instruction / preference / SFT dataset.
    ``evaluated-on``    — used as a test set; not in training data.
    ``distilled-from``  — student model trained on outputs of a teacher
                          that was trained on this dataset.
    """

    TRAINED_ON = "trained-on"
    FINETUNED_ON = "finetuned-on"
    EVALUATED_ON = "evaluated-on"
    DISTILLED_FROM = "distilled-from"
