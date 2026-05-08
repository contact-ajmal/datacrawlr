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
