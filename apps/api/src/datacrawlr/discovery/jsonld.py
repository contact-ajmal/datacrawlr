"""JSON-LD extraction for schema.org Dataset markup.

Why our own helper instead of ``extruct``:

    * ``extruct`` pulls in a hefty dependency chain (microdata, RDFa,
      OpenGraph, ...) when all we need is a couple of script-tag reads.
    * The JSON-LD shape we care about is small: a Dataset block, possibly
      wrapped in ``@graph``, possibly nested under a DataCatalog. A
      ~40-line walker handles every flavour we've seen in the wild.

The public surface is one function: :func:`extract_datasets`, which
returns the list of dataset-shaped dicts found in an HTML payload.
"""

from __future__ import annotations

import json
from typing import Any

from bs4 import BeautifulSoup

from datacrawlr.utils.logger import get_logger

log = get_logger(__name__)


# Schema.org @type values we treat as "the document is a dataset".
DATASET_TYPES = frozenset({"Dataset"})

# Catalog wrappers we descend into to find embedded datasets.
CATALOG_TYPES = frozenset({"DataCatalog", "Catalog"})


def extract_datasets(html: str) -> list[dict[str, Any]]:
    """Return every Dataset-typed JSON-LD object found in ``html``.

    Tolerant of every common shape:

        * A single Dataset object at the top level
        * An ``@graph`` array containing mixed types — we filter to Datasets
        * A DataCatalog with a ``dataset`` property holding the list
        * A list at the top level (rare but seen on data.gov-style pages)
        * Multiple ``<script type="application/ld+json">`` blocks; we
          visit every one

    Bad JSON in any single block is logged + skipped; other blocks still
    contribute.
    """
    if not html:
        return []
    try:
        soup = BeautifulSoup(html, "html.parser")
    except Exception as exc:  # pragma: no cover — bs4 is permissive
        log.warning("jsonld_html_parse_failed", error=str(exc))
        return []

    datasets: list[dict[str, Any]] = []
    seen: set[str] = set()

    for script in soup.find_all("script", attrs={"type": "application/ld+json"}):
        text = (script.string or script.get_text() or "").strip()
        if not text:
            continue
        try:
            blob = json.loads(text)
        except json.JSONDecodeError as exc:
            log.warning("jsonld_decode_failed", error=str(exc))
            continue
        for ds in _walk_blob(blob):
            key = _dedup_key(ds)
            if key in seen:
                continue
            seen.add(key)
            datasets.append(ds)
    return datasets


# --------------------------------------------------------------------------
# Internals
# --------------------------------------------------------------------------


def _walk_blob(blob: Any) -> list[dict[str, Any]]:
    """Find every Dataset-typed object reachable from ``blob``."""
    found: list[dict[str, Any]] = []

    def _visit(node: Any) -> None:
        if isinstance(node, list):
            for item in node:
                _visit(item)
            return
        if not isinstance(node, dict):
            return
        types = _normalise_types(node.get("@type"))
        # Datasets land in the result directly.
        if types & DATASET_TYPES:
            found.append(node)
        # ``@graph`` wraps a list of typed entities — descend.
        graph = node.get("@graph")
        if isinstance(graph, list):
            for child in graph:
                _visit(child)
        # ``DataCatalog`` exposes its datasets under ``dataset``.
        if types & CATALOG_TYPES:
            inner = node.get("dataset")
            if isinstance(inner, list):
                for child in inner:
                    _visit(child)
            elif isinstance(inner, dict):
                _visit(inner)

    _visit(blob)
    return found


def _normalise_types(value: Any) -> set[str]:
    """``@type`` may be a string, a list, or absent."""
    if isinstance(value, str):
        return {value.split("/")[-1]}  # tolerate "https://schema.org/Dataset"
    if isinstance(value, list):
        out: set[str] = set()
        for item in value:
            if isinstance(item, str):
                out.add(item.split("/")[-1])
        return out
    return set()


def _dedup_key(dataset: dict[str, Any]) -> str:
    """Stable de-duplication key. Prefer ``@id`` / ``url`` / ``identifier``;
    fall back to a hash of name + description so blocks without explicit
    identifiers still de-dup within a page."""
    for key in ("@id", "url", "identifier"):
        value = dataset.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
        if isinstance(value, list) and value:
            first = value[0]
            if isinstance(first, str) and first.strip():
                return first.strip()
    name = str(dataset.get("name") or "")
    desc = str(dataset.get("description") or "")[:200]
    return f"{name}|{desc}"


__all__ = ["CATALOG_TYPES", "DATASET_TYPES", "extract_datasets"]
