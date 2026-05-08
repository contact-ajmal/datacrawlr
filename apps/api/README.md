# Datacrawlr — Backend (`apps/api/`)

Python/FastAPI service that powers Datacrawlr, a metadata indexing platform
that harvests dataset metadata from HuggingFace, OpenML, Zenodo, Kaggle,
CKAN portals, and other public dataset registries.

This package is the **backend** half of the Datacrawlr monorepo. The Next.js
frontend lives at [`../web/`](../web/) and consumes the API contract defined
under `src/datacrawlr/api/schemas/`.

## Critical principle — metadata only

Datacrawlr **only** harvests metadata, **only** through official APIs.

- No mirroring of dataset payloads.
- No scraping behind authentication walls.
- No bypassing of robots.txt, Terms of Service, or rate limits.
- Every connector targets the source's documented public API.

This constraint is load-bearing for compliance and is enforced by the
connector base class and the audit log.

## Quickstart

```bash
# From the monorepo root:
cd apps/api
cp .env.example .env.local      # then fill in any optional API tokens

make up                         # starts Postgres + Redis + OpenSearch
make migrate                    # applies Alembic migrations
```

The API will be available at <http://localhost:8000> and the frontend at
<http://localhost:3000> (started separately from `apps/web/`).

## Local development

```bash
uv venv
uv pip install -e ".[dev]"
uv run uvicorn datacrawlr.api.main:app --reload
```

Lint & type-check:

```bash
uv run ruff check .
uv run ruff format .
uv run mypy
uv run pytest
```

## Environment variables

`.env.example` is the source of truth. Copy it to `.env.local` (gitignored)
and fill in real values; never commit secrets.

| Variable | Purpose |
| --- | --- |
| `DATABASE_URL` | Async PostgreSQL DSN (must use `postgresql+asyncpg://`). |
| `REDIS_URL` | Redis instance for Celery broker + cache. |
| `OPENSEARCH_URL` | OpenSearch cluster URL. |
| `OPENSEARCH_USERNAME` / `OPENSEARCH_PASSWORD` | OpenSearch credentials. |
| `HUGGINGFACE_TOKEN` | Optional. Lifts HF rate limits. |
| `GITHUB_TOKEN` | Optional. Read-only PAT for repo discovery. |
| `KAGGLE_API_TOKEN` | Modern Kaggle PAT (preferred). |
| `KAGGLE_USERNAME` / `KAGGLE_KEY` | Legacy Kaggle credentials (fallback). |
| `APP_ENV` | `development`, `staging`, `production`, or `test`. |
| `LOG_LEVEL` | `DEBUG`, `INFO`, `WARNING`, `ERROR`, `CRITICAL`. |
| `USER_AGENT` | UA string sent to every upstream API. |
| `DEFAULT_RATE_LIMIT_RPS` | Per-connector RPS ceiling. |
| `DEFAULT_TIMEOUT_SECONDS` | HTTP client timeout. |
| `FRONTEND_URLS` | Comma-separated CORS allowlist (default `http://localhost:3000`). |

## Layout

See [`docs/02-backend-deployment-guide.md`](../../docs/02-backend-deployment-guide.md)
section 1.3 for the full directory layout and phasing plan. High-level:

```
src/datacrawlr/
├── api/            # FastAPI app, routers, request/response schemas
├── connectors/     # One module per source (HF, OpenML, Zenodo, ...)
├── normalization/  # Source-specific adapters → canonical Dataset
├── enrichment/     # ML task classifier, modality detector, embeddings
├── search/         # OpenSearch indexer + query builder
├── compliance/     # robots.txt, rate limiting, audit log
├── tasks/          # Celery jobs (crawl, normalize, enrich, schedules)
├── db/             # SQLAlchemy session + repositories
├── models/         # Canonical Pydantic + ORM models
└── utils/          # HTTP client, logger, slug helpers
```

## Conventions

- Commit prefix: `(api):` — e.g. `feat(api): canonical Dataset schema`.
- Python ≥ 3.12, ruff for lint/format, mypy in strict mode.
- All public functions are typed; tests live under `tests/` mirroring the source tree.
