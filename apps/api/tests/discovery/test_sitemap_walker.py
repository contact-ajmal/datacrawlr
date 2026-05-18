"""Tests for the recursive sitemap walker."""

from __future__ import annotations

from datacrawlr.discovery.sitemap_walker import SitemapWalker

# --------------------------------------------------------------------------
# Tiny HTTP shim that matches the surface SitemapWalker uses (.get returns
# something with .status_code + .text).
# --------------------------------------------------------------------------


class _Response:
    def __init__(self, status_code: int, text: str = "") -> None:
        self.status_code = status_code
        self.text = text


class _StubHttp:
    def __init__(self, pages: dict[str, _Response]) -> None:
        self.pages = pages
        self.calls: list[str] = []

    async def get(self, url: str) -> _Response:
        self.calls.append(url)
        return self.pages.get(url, _Response(404, ""))


def _urlset(*urls: str) -> str:
    locs = "".join(f"<url><loc>{u}</loc></url>" for u in urls)
    return f'<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{locs}</urlset>'


def _index(*sitemaps: str) -> str:
    locs = "".join(f"<sitemap><loc>{u}</loc></sitemap>" for u in sitemaps)
    return f'<?xml version="1.0"?><sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{locs}</sitemapindex>'


# --------------------------------------------------------------------------
# Tests
# --------------------------------------------------------------------------


async def _collect(walker: SitemapWalker, root: str) -> list[str]:
    out: list[str] = []
    async for url in walker.walk(root):
        out.append(url)
    return out


async def test_flat_urlset_yields_every_loc() -> None:
    http = _StubHttp({
        "https://example.test/sitemap.xml": _Response(
            200, _urlset("https://example.test/a", "https://example.test/b")
        )
    })
    walker = SitemapWalker(http)
    urls = await _collect(walker, "https://example.test/sitemap.xml")
    assert urls == ["https://example.test/a", "https://example.test/b"]


async def test_sitemap_index_descended() -> None:
    http = _StubHttp({
        "https://example.test/sitemap.xml": _Response(
            200,
            _index(
                "https://example.test/sm-1.xml",
                "https://example.test/sm-2.xml",
            ),
        ),
        "https://example.test/sm-1.xml": _Response(
            200, _urlset("https://example.test/a", "https://example.test/b")
        ),
        "https://example.test/sm-2.xml": _Response(
            200, _urlset("https://example.test/c")
        ),
    })
    walker = SitemapWalker(http)
    urls = await _collect(walker, "https://example.test/sitemap.xml")
    assert urls == [
        "https://example.test/a",
        "https://example.test/b",
        "https://example.test/c",
    ]


async def test_urls_deduplicate_across_sub_sitemaps() -> None:
    http = _StubHttp({
        "https://example.test/sitemap.xml": _Response(
            200,
            _index("https://example.test/sm-1.xml", "https://example.test/sm-2.xml"),
        ),
        "https://example.test/sm-1.xml": _Response(
            200, _urlset("https://example.test/shared", "https://example.test/a")
        ),
        "https://example.test/sm-2.xml": _Response(
            200, _urlset("https://example.test/shared", "https://example.test/b")
        ),
    })
    walker = SitemapWalker(http)
    urls = await _collect(walker, "https://example.test/sitemap.xml")
    assert urls == [
        "https://example.test/shared",
        "https://example.test/a",
        "https://example.test/b",
    ]


async def test_fetch_failure_does_not_raise() -> None:
    http = _StubHttp({})  # 404 for everything
    walker = SitemapWalker(http)
    urls = await _collect(walker, "https://example.test/missing.xml")
    assert urls == []


async def test_max_urls_caps_output() -> None:
    http = _StubHttp({
        "https://example.test/sitemap.xml": _Response(
            200,
            _urlset(*[f"https://example.test/{i}" for i in range(10)]),
        )
    })
    walker = SitemapWalker(http, max_urls=4)
    urls = await _collect(walker, "https://example.test/sitemap.xml")
    assert len(urls) == 4


async def test_max_depth_protects_against_circular_indexes() -> None:
    http = _StubHttp({
        "https://example.test/a.xml": _Response(
            200, _index("https://example.test/b.xml")
        ),
        "https://example.test/b.xml": _Response(
            200, _index("https://example.test/a.xml")
        ),
    })
    walker = SitemapWalker(http, max_depth=2)
    # No URLs found — the cycle bottoms out at the depth cap.
    urls = await _collect(walker, "https://example.test/a.xml")
    assert urls == []


async def test_unnamespaced_sitemap_handled() -> None:
    """Some older sitemap tools omit the namespace declaration."""
    body = '<?xml version="1.0"?><urlset><url><loc>https://x.test/a</loc></url></urlset>'
    http = _StubHttp({"https://x.test/sitemap.xml": _Response(200, body)})
    walker = SitemapWalker(http)
    urls = await _collect(walker, "https://x.test/sitemap.xml")
    assert urls == ["https://x.test/a"]


