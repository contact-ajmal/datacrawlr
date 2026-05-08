"""OpenSearch index definition for the canonical Dataset shape.

The index is sized for single-node dev (1 shard, 1 replica). For production
deployments bump shards by total document count and replicas to ≥1 per HA
zone — see ``docs/02-backend-deployment-guide.md`` Phase 7 for guidance.

Embeddings are deliberately *not* mapped here; they live in pgvector.
OpenSearch handles BM25 + filtering + aggregations; pgvector handles
similarity. Splitting them keeps each system simple.
"""

from __future__ import annotations

from typing import Any

INDEX_NAME = "datacrawlr-datasets"

# Document property names whose value is a list of dicts. Indexers that
# accept ``DataclassRow`` rows can use this to spot fields that need a
# nested-mapping conversion.
NESTED_FIELDS = ("creators", "schema_fields")


# Synonyms scoped to common ML terminology. Keep tight — broad synonym
# lists explode recall and confuse facets. Bidirectional pairs use commas;
# expansion-only mappings use ``=>``.
ML_SYNONYMS: list[str] = [
    "nlp, natural language processing",
    "cv, computer vision",
    "asr, automatic speech recognition, speech recognition",
    "tts, text to speech, speech synthesis",
    "ner, named entity recognition",
    "ocr, optical character recognition",
    "qa, question answering",
    "rl, reinforcement learning",
    "ml, machine learning",
    "dl, deep learning",
    "ts, time series",
    "image, picture, photo",
]


INDEX_SETTINGS: dict[str, Any] = {
    "index": {
        "number_of_shards": 1,
        "number_of_replicas": 1,
        "max_result_window": 50_000,
    },
    "analysis": {
        "filter": {
            "english_stop": {"type": "stop", "stopwords": "_english_"},
            "english_stemmer": {"type": "stemmer", "language": "english"},
            "english_possessive_stemmer": {
                "type": "stemmer",
                "language": "possessive_english",
            },
            "ml_synonyms": {
                "type": "synonym",
                "synonyms": ML_SYNONYMS,
                "lenient": True,
            },
            "dataset_word_delimiter": {
                "type": "word_delimiter_graph",
                "preserve_original": True,
                "split_on_numerics": False,
                "split_on_case_change": True,
            },
        },
        "analyzer": {
            "english_dataset": {
                "type": "custom",
                "tokenizer": "standard",
                # Order matters: the synonym filter parses its dictionary
                # through every filter that *precedes* it, so any filter
                # producing multi-position graph tokens (notably
                # word_delimiter_graph) must come *after* it.
                "filter": [
                    "lowercase",
                    "asciifolding",
                    "english_possessive_stemmer",
                    "ml_synonyms",
                    "dataset_word_delimiter",
                    "english_stop",
                    "english_stemmer",
                ],
            }
        },
    },
}


# Notes on the mapping:
#  - ``schema`` is a JSON Schema field name in our Pydantic model but a
#    reserved keyword shadow in OpenSearch tooling; we index it under
#    ``schema_fields`` to avoid the collision.
#  - ``metadata_quality_score`` is shortened to ``quality_score`` in
#    OpenSearch since the index never carries the other "metadata_*"
#    fields the Pydantic name disambiguates against.
INDEX_MAPPINGS: dict[str, Any] = {
    # ``dynamic: false`` keeps unmapped fields in ``_source`` (so round-trips
    # via GET return them) without indexing them. This is the right default
    # while the canonical Dataset schema is still moving — flip to
    # ``"strict"`` once the shape stabilizes to force explicit mapping
    # decisions.
    "dynamic": "false",
    "properties": {
        # --- Identity --------------------------------------------------
        "dataset_id": {"type": "keyword"},
        "slug": {"type": "keyword"},
        "name": {
            "type": "text",
            "analyzer": "english_dataset",
            "fields": {"keyword": {"type": "keyword", "ignore_above": 512}},
        },
        "description": {"type": "text", "analyzer": "english_dataset"},
        "long_description": {"type": "text", "analyzer": "english_dataset"},
        # --- Source attribution ----------------------------------------
        "source_platform": {"type": "keyword"},
        "source_url": {"type": "keyword", "index": False},
        "source_native_id": {"type": "keyword"},
        "download_url": {"type": "keyword", "index": False},
        # --- Licensing -------------------------------------------------
        "license": {"type": "keyword"},
        "license_type": {"type": "keyword"},
        "access_type": {"type": "keyword"},
        # --- Citation --------------------------------------------------
        "citation": {"type": "text"},
        "doi": {"type": "keyword"},
        "organization": {"type": "keyword"},
        # --- Classification -------------------------------------------
        "tags": {"type": "keyword"},
        "modality": {"type": "keyword"},
        "ml_task": {"type": "keyword"},
        "domain": {"type": "keyword"},
        "file_formats": {"type": "keyword"},
        "language": {"type": "keyword"},
        "geographic_scope": {"type": "keyword"},
        # --- Size & shape ---------------------------------------------
        "size_bytes": {"type": "long"},
        "num_files": {"type": "long"},
        "num_rows": {"type": "long"},
        # --- Temporal -------------------------------------------------
        "created_at": {"type": "date"},
        "updated_at": {"type": "date"},
        "indexed_at": {"type": "date"},
        "last_seen_at": {"type": "date"},
        # --- Versioning -----------------------------------------------
        "version": {"type": "keyword"},
        "update_frequency": {"type": "keyword"},
        # --- Discovery signals ----------------------------------------
        "api_available": {"type": "boolean"},
        "benchmark_available": {"type": "boolean"},
        # --- Quality + popularity -------------------------------------
        "quality_score": {"type": "float"},
        "popularity_score": {"type": "float"},
        "freshness_score": {"type": "float"},
        "downloads_count": {"type": "long"},
        "citations_count": {"type": "integer"},
        # --- AI enrichment --------------------------------------------
        "ai_summary": {"type": "text", "analyzer": "english_dataset"},
        "ai_insights": {"type": "text"},
        # --- Nested ---------------------------------------------------
        "creators": {
            "type": "nested",
            "properties": {
                "name": {"type": "text", "fields": {"keyword": {"type": "keyword"}}},
                "affiliation": {"type": "keyword"},
                "orcid": {"type": "keyword"},
            },
        },
        "schema_fields": {
            "type": "nested",
            "properties": {
                "name": {"type": "keyword"},
                "type": {"type": "keyword"},
                "description": {"type": "text"},
                "nullable": {"type": "boolean"},
            },
        },
        # --- Lineage --------------------------------------------------
        "derived_from": {"type": "keyword"},
        "related_to": {"type": "keyword"},
    },
}


__all__ = [
    "INDEX_MAPPINGS",
    "INDEX_NAME",
    "INDEX_SETTINGS",
    "ML_SYNONYMS",
    "NESTED_FIELDS",
]
