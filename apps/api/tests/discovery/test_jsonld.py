"""Tests for the JSON-LD extraction helper."""

from __future__ import annotations

from datacrawlr.discovery.jsonld import extract_datasets


def _page(*blocks: str) -> str:
    """Wrap a sequence of JSON strings in script tags + a minimal HTML shell."""
    scripts = "\n".join(
        f'<script type="application/ld+json">{b}</script>' for b in blocks
    )
    return f"<html><head>{scripts}</head><body><p>page</p></body></html>"


def test_top_level_dataset_extracted() -> None:
    html = _page(
        '{"@context":"https://schema.org","@type":"Dataset",'
        '"name":"Whale Sounds","identifier":"doi:10.5281/zenodo.123"}'
    )
    datasets = extract_datasets(html)
    assert len(datasets) == 1
    assert datasets[0]["name"] == "Whale Sounds"


def test_graph_wrapping_handled() -> None:
    html = _page(
        '{"@context":"https://schema.org",'
        '"@graph":['
        '{"@type":"WebPage","name":"landing"},'
        '{"@type":"Dataset","name":"Inside the Graph"}'
        ']}'
    )
    datasets = extract_datasets(html)
    assert len(datasets) == 1
    assert datasets[0]["name"] == "Inside the Graph"


def test_data_catalog_descended_into() -> None:
    html = _page(
        '{"@context":"https://schema.org","@type":"DataCatalog",'
        '"name":"Catalog X",'
        '"dataset":['
        '{"@type":"Dataset","name":"D1"},'
        '{"@type":"Dataset","name":"D2"}'
        ']}'
    )
    names = sorted(d["name"] for d in extract_datasets(html))
    assert names == ["D1", "D2"]


def test_multiple_script_tags_merged() -> None:
    html = _page(
        '{"@type":"Dataset","name":"A","@id":"id-a"}',
        '{"@type":"Dataset","name":"B","@id":"id-b"}',
    )
    names = sorted(d["name"] for d in extract_datasets(html))
    assert names == ["A", "B"]


def test_duplicate_ids_within_page_collapse() -> None:
    """Same dataset embedded twice (e.g. once as bare, once in @graph)."""
    html = _page(
        '{"@type":"Dataset","name":"Twice","@id":"same"}',
        '{"@graph":[{"@type":"Dataset","name":"Twice","@id":"same"}]}',
    )
    assert len(extract_datasets(html)) == 1


def test_full_url_type_tolerated() -> None:
    """Some publishers write ``@type: "https://schema.org/Dataset"``."""
    html = _page('{"@type":"https://schema.org/Dataset","name":"Full URL"}')
    datasets = extract_datasets(html)
    assert len(datasets) == 1
    assert datasets[0]["name"] == "Full URL"


def test_array_of_types_includes_dataset() -> None:
    html = _page('{"@type":["Thing","Dataset"],"name":"Multi-typed"}')
    datasets = extract_datasets(html)
    assert len(datasets) == 1
    assert datasets[0]["name"] == "Multi-typed"


def test_invalid_json_block_skipped_others_kept() -> None:
    html = _page(
        "not-json {",
        '{"@type":"Dataset","name":"Survivor"}',
    )
    datasets = extract_datasets(html)
    assert len(datasets) == 1
    assert datasets[0]["name"] == "Survivor"


def test_no_jsonld_returns_empty() -> None:
    html = "<html><body>nothing here</body></html>"
    assert extract_datasets(html) == []


def test_non_dataset_types_excluded() -> None:
    html = _page(
        '{"@type":"Article","name":"News story"}',
        '{"@type":"Organization","name":"Some Org"}',
    )
    assert extract_datasets(html) == []
