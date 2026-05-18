"""Seed list of sources + upsert helpers.

Lives inside the package (rather than under ``scripts/``) so it's importable
from the CLI and from the bare-script runner without touching ``PYTHONPATH``.
The thin runner at ``scripts/seed_sources.py`` delegates here.
"""

from __future__ import annotations

import asyncio
from typing import Any

from rich.console import Console
from rich.table import Table

from datacrawlr.db.repositories.source import SourceRepository
from datacrawlr.db.session import get_sessionmaker
from datacrawlr.models.enums import SourcePlatform
from datacrawlr.models.orm import SourceRow

console = Console()


SOURCES: list[dict[str, Any]] = [
    {
        "name": "huggingface",
        "platform": SourcePlatform.HUGGINGFACE,
        "base_url": "https://huggingface.co/api",
        "refresh_cadence_seconds": 3600,  # hourly
        "rate_limit_rps": 5.0,
        "config": {"sort": "lastModified", "full": True},
    },
    {
        "name": "openml",
        "platform": SourcePlatform.OPENML,
        "base_url": "https://www.openml.org/api/v1/json",
        "refresh_cadence_seconds": 86_400,  # daily — OpenML changes slowly
        "rate_limit_rps": 2.0,
        "config": {"status": "active"},
    },
    {
        "name": "zenodo",
        "platform": SourcePlatform.ZENODO,
        "base_url": "https://zenodo.org/api",
        "refresh_cadence_seconds": 21_600,  # 6 hours
        "rate_limit_rps": 1.0,  # 60/min anonymous
        "config": {"q": "type:dataset", "sort": "mostrecent"},
    },
    {
        "name": "kaggle",
        "platform": SourcePlatform.KAGGLE,
        "base_url": "https://www.kaggle.com/api/v1",
        "refresh_cadence_seconds": 21_600,  # 6 hours
        "rate_limit_rps": 1.0,
        "config": {"sort_by": "hottest"},
    },
    # ----- CKAN portals --------------------------------------------------
    # One :class:`CKANConnector` class, many parametrised instances. The
    # ``config.base_url`` + ``config.portal_name`` pair is what the
    # connector reads on construction to know which portal it's serving;
    # ``portal_name`` is also baked into every canonical slug so two
    # portals can have a ``traffic-stats`` package without colliding.
    # NOTE: the original Phase 9.2 spec named data.gov (US), the EU Open
    # Data Portal, and data.gov.au alongside the working portals below.
    # As of 2026, all three have moved off the standard CKAN API:
    #     * catalog.data.gov returns 404 on /api/3/action/* (platform
    #       rebuilt, CKAN deprecated)
    #     * data.europa.eu serves a bespoke /api/hub/repo surface
    #     * data.gov.au likewise dropped CKAN
    # The CKAN code path is unchanged; we just point the seed at portals
    # that still speak the dialect. Operators can re-add the historic
    # entries via /v1/admin once those upstreams stabilise on a new API.
    {
        "name": "Open Data Canada",
        "platform": SourcePlatform.CKAN,
        "base_url": "https://open.canada.ca/data/en",
        "refresh_cadence_seconds": 86_400,  # daily
        "rate_limit_rps": 1.0,
        "config": {
            "base_url": "https://open.canada.ca/data/en",
            "portal_name": "canada",
        },
    },
    {
        # data.gov.uk redirects to the backing CKAN host on every API
        # request; point straight at the direct host so we don't burn a
        # round-trip per page.
        "name": "data.gov.uk",
        "platform": SourcePlatform.CKAN,
        "base_url": "https://ckan.publishing.service.gov.uk",
        "refresh_cadence_seconds": 86_400,
        "rate_limit_rps": 1.0,
        "config": {
            "base_url": "https://ckan.publishing.service.gov.uk",
            "portal_name": "data-gov-uk",
        },
    },
    {
        "name": "London Datastore",
        "platform": SourcePlatform.CKAN,
        "base_url": "https://data.london.gov.uk",
        "refresh_cadence_seconds": 86_400,
        "rate_limit_rps": 1.0,
        "config": {
            "base_url": "https://data.london.gov.uk",
            "portal_name": "london",
        },
    },
    # ----- Figshare ------------------------------------------------------
    # Public articles only; ``item_type=3`` restricts the list endpoint to
    # datasets (vs figures/posters/etc).
    {
        "name": "figshare",
        "platform": SourcePlatform.FIGSHARE,
        "base_url": "https://api.figshare.com/v2",
        "refresh_cadence_seconds": 21_600,  # 6h
        "rate_limit_rps": 2.0,
        "config": {},
    },
    # ----- Dataverse instances ------------------------------------------
    # One :class:`DataverseConnector` class, many Dataverse installations.
    # Slugs are namespaced by ``instance_name`` so two instances can have
    # a ``replication-data`` dataset without colliding.
    {
        "name": "Harvard Dataverse",
        "platform": SourcePlatform.DATAVERSE,
        "base_url": "https://dataverse.harvard.edu",
        "refresh_cadence_seconds": 86_400,  # daily
        "rate_limit_rps": 1.0,
        "config": {
            "base_url": "https://dataverse.harvard.edu",
            "instance_name": "harvard",
        },
    },
    # ----- GitHub --------------------------------------------------------
    # Long-tail discovery layer. GITHUB_TOKEN bumps rate limits from
    # 10/min unauth to 30/min auth on the search endpoint; the connector
    # honours it when set, runs slower without.
    {
        "name": "github-discovery",
        "platform": SourcePlatform.GITHUB,
        "base_url": "https://api.github.com",
        "refresh_cadence_seconds": 43_200,  # 12 hours
        "rate_limit_rps": 0.3,
        "config": {},
    },
    # ----- Schema.org JSON-LD discovery ---------------------------------
    # Ships ``inactive`` because every "well-known" seed sitemap is
    # either dead (catalog.data.gov sitemap returns HTML, datacommons
    # has no sitemap) or duplicates API coverage we already have
    # (Zenodo, HuggingFace). The connector code is ready; the operator
    # opts in by populating ``config.seed_sitemaps`` and flipping the
    # status to "active" via the /v1/admin endpoints.
    {
        "name": "schema-org-discovery",
        "platform": SourcePlatform.SCHEMA_ORG,
        "base_url": "https://www.example.com",  # placeholder, never hit
        "refresh_cadence_seconds": 86_400,  # daily
        "rate_limit_rps": 0.5,
        "status": "inactive",
        "config": {
            "seed_sitemaps": [],
            "portal_name": "schemaorg",
            "max_pages_per_run": 200,
        },
    },
]


async def upsert_all() -> list[tuple[str, str]]:
    sm = get_sessionmaker()
    sources = SourceRepository()
    actions: list[tuple[str, str]] = []
    async with sm() as session:
        for entry in SOURCES:
            existing = await sources.get_by_name(session, entry["name"])
            status = entry.get("status", "active")
            if existing is None:
                row = SourceRow(
                    name=entry["name"],
                    platform=entry["platform"],
                    base_url=entry["base_url"],
                    refresh_cadence_seconds=entry["refresh_cadence_seconds"],
                    rate_limit_rps=entry["rate_limit_rps"],
                    config=entry.get("config", {}),
                    status=status,
                )
                session.add(row)
                actions.append((entry["name"], "created"))
            else:
                existing.platform = entry["platform"]
                existing.base_url = entry["base_url"]
                existing.refresh_cadence_seconds = entry["refresh_cadence_seconds"]
                existing.rate_limit_rps = entry["rate_limit_rps"]
                merged = dict(existing.config or {})
                merged.update(entry.get("config", {}))
                existing.config = merged
                # Honour ``status`` only on first creation — re-seeding
                # shouldn't reset whatever the operator set via /v1/admin.
                actions.append((entry["name"], "updated"))
        await session.commit()
    return actions


def run() -> None:
    actions = asyncio.run(upsert_all())
    table = Table(title="Seeded sources", header_style="bold")
    table.add_column("Source")
    table.add_column("Action")
    for name, action in actions:
        table.add_row(name, action)
    console.print(table)
