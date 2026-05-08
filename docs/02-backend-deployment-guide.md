# Datacrawlr Backend — Metadata Harvesting Deployment Guide

> **Project:** Datacrawlr Backend — A Compliant Dataset Metadata Indexing Engine
> **Mission:** Index dataset metadata from across the public internet — like Google Dataset Search, but with AI synthesis on top
> **Stack:** Python 3.12 · FastAPI · PostgreSQL 16 · OpenSearch · Redis · Celery · Docker · pgvector
> **Audience:** Solo developer extending the Datacrawlr frontend with a real backend
> **Goal:** Replace mock data with structured metadata harvested from real sources via legal, API-first ingestion

This guide is a **sequential script of prompts** to feed Claude Code. Each phase produces a working, committable state. Run them in order.

---

## Critical Principle (read before anything else)

Datacrawlr **harvests metadata only**. It is not a scraper farm. It does not mirror datasets, does not bypass auth, does not violate Terms of Service. Every connector follows this contract:

✅ Use official APIs first — always
✅ Respect robots.txt, rate limits, and ETag/Last-Modified headers
✅ Store attribution and license metadata for every dataset
✅ Link to the original host — never redistribute the data itself
✅ Honor takedown requests through a documented workflow

❌ Never mirror dataset payloads
❌ Never scrape behind logins or paywalls
❌ Never bypass authentication
❌ Never strip or omit license/attribution

If a request to Claude Code at any point asks the system to "just download the file" or "scrape past the login" — **reject it**. The product's value depends on being a trustworthy citizen of the open data ecosystem.

---

## Table of Contents

**Part 1 — Reference (read once)**
- [1.1 System Architecture](#11-system-architecture)
- [1.2 Universal Metadata Schema](#12-universal-metadata-schema)
- [1.3 Repository Layout](#13-repository-layout)
- [1.4 Source Priority & Phasing](#14-source-priority--phasing)
- [1.5 Frontend Integration Strategy](#15-frontend-integration-strategy)

**Part 2 — Sequential Prompts**
- [Phase 0 — Pre-flight](#phase-0--pre-flight-manual-steps)
- [Phase 1 — Repo, types, infra](#phase-1--repository-types-and-infrastructure) (Prompts 1.1, 1.2, 1.3)
- [Phase 2 — Storage layer](#phase-2--storage-layer) (Prompts 2.1, 2.2)
- [Phase 3 — Connector framework](#phase-3--connector-framework) (Prompts 3.1, 3.2)
- [Phase 4 — First connectors](#phase-4--first-connectors-huggingface-openml-zenodo) (Prompts 4.1, 4.2, 4.3)
- [Phase 5 — Normalization & dedup](#phase-5--normalization-and-deduplication) (Prompts 5.1, 5.2)
- [Phase 6 — Enrichment pipeline](#phase-6--enrichment-pipeline) (Prompts 6.1, 6.2, 6.3)
- [Phase 7 — API layer](#phase-7--api-layer) (Prompts 7.1, 7.2, 7.3)
- [Phase 8 — Frontend integration](#phase-8--frontend-integration) (Prompts 8.1, 8.2)
- [Phase 9 — More connectors](#phase-9--more-connectors) (Prompts 9.1, 9.2, 9.3, 9.4)
- [Phase 10 — Discovery engine](#phase-10--continuous-discovery-engine) (Prompts 10.1, 10.2)
- [Phase 11 — Compliance & ops](#phase-11--compliance-governance-observability) (Prompts 11.1, 11.2, 11.3)
- [Phase 12 — Deployment](#phase-12--deployment) (Prompts 12.1, 12.2)

**Part 3 — Reference**
- [Connector Interface Spec](#reference--connector-interface-spec)
- [Operating Notes](#operating-notes)

---

# PART 1 — Reference

## 1.1 System Architecture

Datacrawlr is a **modular event-driven pipeline**. Data flows in one direction:

```
┌────────────────────┐       ┌─────────────────┐       ┌────────────────┐
│  Source Discovery  │  →    │   Connectors    │  →    │ Normalization  │
│  (registry, sched) │       │ (HF, OpenML, …) │       │ (raw → schema) │
└────────────────────┘       └─────────────────┘       └────────┬───────┘
                                                                │
┌────────────────────┐       ┌─────────────────┐       ┌────────▼───────┐
│   API (FastAPI)    │  ←    │ Search Indexes  │  ←    │   Enrichment   │
│  (REST + GraphQL)  │       │ (OpenSearch +   │       │  (AI, quality, │
│                    │       │  pgvector)      │       │   licenses)    │
└────────────────────┘       └─────────────────┘       └────────────────┘
        ▲
        │
┌───────┴────────┐
│   Frontend     │
│  (Next.js app) │
└────────────────┘
```

**Key components:**

- **Source Registry** — declarative config of all sources, refresh cadence, rate limits.
- **Connectors** — isolated Python modules implementing a common interface. Each runs in its own Celery worker pool.
- **Scheduler** — Celery Beat triggers connector runs by cadence.
- **Normalization Engine** — adapters per source map raw payloads to the canonical `Dataset` schema.
- **Deduplication** — fingerprint-based (DOI, URL, title+creators hash) clustering of duplicate datasets.
- **Enrichment** — pipeline of pluggable enrichers: ML task classification, modality detection, license risk, embedding generation, quality scoring.
- **Storage** — PostgreSQL 16 (canonical store), pgvector (embeddings), OpenSearch (full-text + filters), Redis (queues, cache).
- **API** — FastAPI service exposing search/detail/graph endpoints. Versioned at `/v1/`.
- **Compliance Layer** — robots.txt cache, takedown workflow, audit log of every crawl.

**Why this stack:**

- **Python** — the metadata ecosystem (CKAN, datasets, schema.org parsers) is Python-first.
- **FastAPI** — fast, typed, OpenAPI-native; integrates cleanly with Pydantic models the connectors already use.
- **PostgreSQL + pgvector** — one database for canonical storage and vector search; cheaper than Pinecone/Weaviate for a solo dev.
- **OpenSearch** — open-source Elastic fork; gives us BM25 + filters + facets without paying Elastic.
- **Celery + Redis** — battle-tested distributed task queue; Redis doubles as cache.
- **Docker Compose** — one command to run the whole stack locally; same compose file deploys to any VPS.

## 1.2 Universal Metadata Schema

Everything normalizes to this. Connectors emit raw JSON; adapters translate to this schema.

```python
class Dataset(BaseModel):
    # Identity
    dataset_id: str                      # internal canonical ID (UUID)
    slug: str                            # URL-safe identifier
    name: str
    description: str                     # 1-line summary
    long_description: str | None         # full markdown description

    # Source attribution
    source_platform: str                 # 'huggingface', 'kaggle', 'zenodo', etc
    source_url: HttpUrl                  # canonical landing page on source
    source_native_id: str                # ID on the source platform
    download_url: HttpUrl | None         # link to data; never used to download

    # Licensing & access
    license: str | None                  # raw license string from source
    license_type: LicenseType | None     # normalized: 'permissive', 'restrictive', etc
    license_intelligence: LicenseIntelligence | None
    access_type: AccessType              # 'public', 'gated', 'requires_auth'

    # Citation & provenance
    citation: str | None
    doi: str | None
    creators: list[Creator]
    organization: str | None

    # Content classification
    tags: list[str]
    modality: Modality                   # text/image/audio/video/tabular/multimodal
    ml_task: list[MLTask]                # classification/regression/etc
    domain: list[str]                    # medical/finance/etc
    file_formats: list[str]              # csv, parquet, json, etc
    language: list[str]                  # ISO 639-1 codes
    geographic_scope: list[str] | None   # ISO 3166-1 codes

    # Size & shape
    size_bytes: int | None
    num_files: int | None
    num_rows: int | None
    schema: list[SchemaField] | None

    # Temporal
    created_at: datetime | None          # source-reported creation
    updated_at: datetime | None          # source-reported update
    indexed_at: datetime                 # when we first indexed
    last_seen_at: datetime               # last successful re-fetch

    # Versioning
    version: str | None
    update_frequency: str | None         # 'daily', 'weekly', etc

    # Discovery signals
    api_available: bool = False
    benchmark_available: bool = False
    checksum: str | None

    # Quality & enrichment (computed)
    metadata_quality_score: float        # 0-100
    popularity_score: float              # 0-100
    freshness_score: float               # 0-100
    citations_count: int = 0
    downloads_count: int | None
    embedding: list[float] | None        # 768-dim vector

    # AI enrichment (computed)
    ai_summary: str | None
    ai_insights: list[str] | None
    warnings: list[Warning]

    # Lineage
    derived_from: list[str] = []         # dataset_ids
    related_to: list[str] = []           # dataset_ids
```

The full Pydantic definitions land in Phase 1.

## 1.3 Repository Layout

```
datacrawlr-backend/
├── docker-compose.yml
├── Dockerfile
├── pyproject.toml
├── alembic.ini
├── .env.example
├── README.md
├── alembic/                    # DB migrations
│   └── versions/
├── src/
│   └── datacrawlr/
│       ├── __init__.py
│       ├── settings.py         # pydantic-settings config
│       ├── models/             # SQLAlchemy + Pydantic models
│       │   ├── dataset.py
│       │   ├── source.py
│       │   ├── crawl_log.py
│       │   └── enums.py
│       ├── db/
│       │   ├── session.py
│       │   └── base.py
│       ├── connectors/
│       │   ├── base.py         # BaseConnector ABC
│       │   ├── registry.py     # Source registry
│       │   ├── huggingface.py
│       │   ├── openml.py
│       │   ├── zenodo.py
│       │   ├── kaggle.py
│       │   ├── ckan.py
│       │   ├── figshare.py
│       │   ├── dataverse.py
│       │   ├── github.py
│       │   └── schema_org.py
│       ├── normalization/
│       │   ├── adapters/       # one adapter per source
│       │   ├── pipeline.py
│       │   └── dedup.py
│       ├── enrichment/
│       │   ├── pipeline.py
│       │   ├── ml_task_classifier.py
│       │   ├── modality_detector.py
│       │   ├── license_analyzer.py
│       │   ├── embedding.py
│       │   ├── quality.py
│       │   └── ai_summary.py
│       ├── search/
│       │   ├── opensearch_client.py
│       │   ├── indexer.py
│       │   └── query_builder.py
│       ├── compliance/
│       │   ├── robots.py
│       │   ├── rate_limit.py
│       │   ├── takedown.py
│       │   └── audit.py
│       ├── tasks/              # Celery tasks
│       │   ├── celery_app.py
│       │   ├── crawl.py
│       │   ├── normalize.py
│       │   ├── enrich.py
│       │   └── schedules.py
│       ├── api/
│       │   ├── main.py         # FastAPI app
│       │   ├── routers/
│       │   │   ├── datasets.py
│       │   │   ├── search.py
│       │   │   ├── graph.py
│       │   │   ├── sources.py
│       │   │   └── admin.py
│       │   ├── schemas/        # API request/response models
│       │   └── deps.py
│       └── utils/
│           ├── http.py         # async HTTP client with retry
│           ├── slug.py
│           └── logger.py
├── tests/
│   ├── conftest.py
│   ├── connectors/
│   ├── normalization/
│   ├── enrichment/
│   └── api/
└── scripts/
    ├── seed_sources.py
    ├── reindex_opensearch.py
    └── recompute_embeddings.py
```

## 1.4 Source Priority & Phasing

Don't try to ship all connectors at once. Order matters:

**Phase 4 (MVP, weeks 1–2):** HuggingFace, OpenML, Zenodo
- Why: All have excellent official APIs, no auth required for read-only access, structured metadata, ~500K datasets between them. This alone validates the system end-to-end.

**Phase 9.1 (week 3):** Kaggle
- Requires API key auth. Do this once HF/OpenML/Zenodo are clean.

**Phase 9.2 (week 3):** CKAN-compatible portals (data.gov, EU open data, hundreds of municipal portals)
- One generic CKAN connector covers hundreds of sources. Massive leverage.

**Phase 9.3 (week 4):** Figshare, Harvard Dataverse, Dataverse network
- Academic long tail. APIs are stable but smaller catalogs.

**Phase 9.4 (week 4):** GitHub dataset discovery
- README parsing + topic search. More heuristic; lower confidence per dataset.

**Phase 10 (week 5+):** Schema.org/JSON-LD discovery, DOI graph traversal
- The real "discover the long tail of the open web" engine. Most ambitious.

## 1.5 Frontend Integration Strategy

The frontend already has a `lib/data.ts` re-export layer that flips between mock and real data based on `NEXT_PUBLIC_USE_MOCK_DATA`. This guide implements `lib/api-client.ts` to mirror the mock function signatures **exactly**:

```ts
// Functions the backend must serve, matching frontend mock signatures:
searchDatasets(q, filters?) → Promise<SearchResult[]>
getDatasetBySlug(slug) → Promise<Dataset | null>
getRelatedDatasets(slug, limit?) → Promise<Dataset[]>
getGraph(focusSlug?) → Promise<{nodes, edges}>
getTrendingDatasets(limit?) → Promise<Dataset[]>
getRecentlyUpdated(limit?) → Promise<Dataset[]>
```

The Pydantic `Dataset` model returns JSON whose shape matches the TypeScript `Dataset` type. Field names align deliberately. Phase 8 wires this together.

---

# PART 2 — Sequential Prompts

Copy each prompt block into Claude Code, run, verify, commit, then proceed.

---

## Phase 0 — Pre-flight (Manual Steps)

Before opening Claude Code:

1. **Sign up for source API access.** Most are free, no key needed. The exceptions:
   - **Kaggle:** create an API token at kaggle.com/settings/account → download `kaggle.json`. Save securely.
   - **GitHub:** create a personal access token (read-only public repos) at github.com/settings/tokens. Save.
   - **HuggingFace:** optional read token at huggingface.co/settings/tokens. Improves rate limits.
   - **Zenodo, OpenML, figshare, Dataverse, CKAN, data.gov:** no key needed for read-only public metadata.

2. **Install Docker Desktop** (or Docker + Compose on Linux). Confirm `docker compose version` works.

3. **Install Python 3.12+** and **uv** (modern Python package manager): `curl -LsSf https://astral.sh/uv/install.sh | sh`

4. **Create the directory** alongside your existing frontend repo:
   ```
   mkdir datacrawlr-backend && cd datacrawlr-backend
   git init && git branch -M main
   ```

5. **Open the directory** in your terminal and start Claude Code.

---

## Phase 1 — Repository, Types, and Infrastructure

**Goal:** A repo with the canonical schema, Docker Compose stack, and a hello-world FastAPI service that talks to the database.

---

### PROMPT 1.1 — Project scaffold + dependencies

```
You are setting up the backend for "Datacrawlr" — a metadata indexing platform that harvests dataset metadata from sources like HuggingFace, OpenML, Zenodo, Kaggle, and CKAN portals. The backend serves a Next.js frontend that already exists.

CRITICAL CONSTRAINT: This system harvests METADATA ONLY via official APIs. It NEVER mirrors datasets, NEVER scrapes behind auth, NEVER bypasses ToS. Every connector must use the official API of its source.

Tasks:

1. Create pyproject.toml using uv with these dependencies:

   Runtime:
   - fastapi[standard]
   - uvicorn[standard]
   - pydantic
   - pydantic-settings
   - sqlalchemy[asyncio]
   - asyncpg
   - alembic
   - celery[redis]
   - redis
   - httpx
   - tenacity                          # retry logic
   - python-dotenv
   - structlog
   - opensearch-py
   - pgvector
   - sentence-transformers             # embeddings
   - python-slugify
   - python-dateutil
   - rich                              # CLI output
   - typer                             # CLI
   - aiofiles
   - protego                           # robots.txt parsing

   Dev:
   - pytest
   - pytest-asyncio
   - pytest-cov
   - httpx[cli]
   - ruff
   - mypy
   - types-python-dateutil

   Set Python version >= 3.12.

2. Create the full directory structure (empty __init__.py files) per the layout in section 1.3 of the deployment guide:
   src/datacrawlr/{models,db,connectors,normalization,enrichment,search,compliance,tasks,api,utils}/__init__.py
   tests/{connectors,normalization,enrichment,api}/__init__.py
   scripts/

3. Create .env.example with these vars (all values placeholder/empty):
   # Database
   DATABASE_URL=postgresql+asyncpg://datacrawlr:datacrawlr@localhost:5432/datacrawlr
   # Redis
   REDIS_URL=redis://localhost:6379/0
   # OpenSearch
   OPENSEARCH_URL=http://localhost:9200
   OPENSEARCH_USERNAME=admin
   OPENSEARCH_PASSWORD=
   # API keys (optional for read-only, improve rate limits)
   HUGGINGFACE_TOKEN=
   GITHUB_TOKEN=
   KAGGLE_USERNAME=
   KAGGLE_KEY=
   # App
   APP_ENV=development
   LOG_LEVEL=INFO
   USER_AGENT=Datacrawlr/0.1 (+https://datacrawlr.com/bot)
   # Crawl politeness
   DEFAULT_RATE_LIMIT_RPS=2
   DEFAULT_TIMEOUT_SECONDS=30

4. Create src/datacrawlr/settings.py using pydantic-settings:
   - Settings class with all env vars typed
   - get_settings() cached function
   - Validation for URLs and required fields

5. Create src/datacrawlr/utils/logger.py using structlog:
   - JSON formatter in production, pretty console in development (based on APP_ENV)
   - Bind common context: source, connector_name, dataset_id when available
   - Export get_logger() function

6. Create README.md with project description, the critical principle (metadata only, no scraping), quickstart commands, and environment variable reference.

7. Create .gitignore (Python standard + .env + __pycache__ + .venv + .ruff_cache + .pytest_cache).

8. Create pyproject.toml [tool.ruff] config: line-length 100, target Python 3.12, select = ["E", "F", "I", "B", "UP", "RUF"], format with ruff format.

9. Create pyproject.toml [tool.mypy] config: strict = true, python_version = "3.12", ignore_missing_imports for libraries without stubs.

10. Run `uv venv && uv pip install -e ".[dev]"` and confirm dependencies resolve.

Deliverable: A scaffolded Python project ready for the canonical schema. Commit: "chore: scaffold datacrawlr backend"
```

---

### PROMPT 1.2 — Canonical schema (Pydantic + SQLAlchemy)

```
Build the canonical Dataset schema for Datacrawlr — the single source of truth that all connectors normalize to.

1. Create src/datacrawlr/models/enums.py with these enums:

   - Modality: TEXT, IMAGE, AUDIO, VIDEO, TABULAR, MULTIMODAL, GRAPH, TIME_SERIES, OTHER
   - MLTask: CLASSIFICATION, REGRESSION, CLUSTERING, GENERATION, SUMMARIZATION, TRANSLATION, QA, NER, OBJECT_DETECTION, SEGMENTATION, ASR, TTS, REINFORCEMENT_LEARNING, OTHER
   - LicenseType: PERMISSIVE, COPYLEFT, NON_COMMERCIAL, RESTRICTIVE, PROPRIETARY, PUBLIC_DOMAIN, UNKNOWN
   - AccessType: PUBLIC, GATED, REQUIRES_AUTH, RESTRICTED
   - WarningLevel: INFO, WARN, DANGER
   - SourcePlatform: HUGGINGFACE, KAGGLE, OPENML, ZENODO, FIGSHARE, DATAVERSE, CKAN, GITHUB, SCHEMA_ORG, ARXIV, OTHER
   - EdgeKind: DERIVED, SIMILAR, BENCHMARK, CITES

   All enums inherit from str + Enum so they serialize cleanly to JSON.

2. Create src/datacrawlr/models/dataset.py with Pydantic v2 models:

   class Creator(BaseModel):
       name: str
       affiliation: str | None = None
       orcid: str | None = None

   class SchemaField(BaseModel):
       name: str
       type: str
       description: str | None = None
       nullable: bool = False

   class Warning(BaseModel):
       level: WarningLevel
       title: str
       body: str

   class Citation(BaseModel):
       title: str
       authors: list[str]
       venue: str | None = None
       year: int | None = None
       url: str | None = None
       doi: str | None = None

   class LicenseIntelligence(BaseModel):
       commercial_use: bool | None = None
       attribution_required: bool | None = None
       redistribution_allowed: bool | None = None
       modification_allowed: bool | None = None
       risk_level: str  # 'low', 'medium', 'high', 'unknown'
       notes: str | None = None

   class Dataset(BaseModel):
       """Canonical dataset metadata."""
       # ... ALL fields from section 1.2 of the deployment guide ...

       model_config = ConfigDict(from_attributes=True, use_enum_values=True)

   Implement EVERY field listed in section 1.2 of the guide with correct types.

3. Create src/datacrawlr/db/base.py:
   - SQLAlchemy DeclarativeBase
   - Common timestamp mixin (created_at, updated_at)
   - UUID primary key mixin

4. Create src/datacrawlr/db/session.py:
   - async engine via create_async_engine using settings.DATABASE_URL
   - async_sessionmaker
   - get_session() async dependency

5. Create src/datacrawlr/models/orm.py with SQLAlchemy ORM models that mirror the Pydantic schema:

   class DatasetRow(Base):
       __tablename__ = "datasets"
       # All scalar fields as Mapped[T] columns
       # JSON fields for: creators, schema, warnings, ai_insights, derived_from, related_to, license_intelligence
       # tags: ARRAY(String)
       # modality: Enum(Modality)
       # ml_task: ARRAY(Enum(MLTask))
       # embedding: Vector(768) using pgvector.sqlalchemy.Vector
       # Indexes: source_platform, slug (unique), doi, created_at, updated_at, popularity_score
       # Composite index on (source_platform, source_native_id) for upsert lookups

   class SourceRow(Base):
       __tablename__ = "sources"
       id, name, platform, base_url, refresh_cadence_seconds, rate_limit_rps,
       last_run_at, last_success_at, total_datasets, status, config (JSONB)

   class CrawlLogRow(Base):
       __tablename__ = "crawl_logs"
       id, source_id, started_at, finished_at, status, datasets_seen,
       datasets_new, datasets_updated, errors_count, error_summary, metadata (JSONB)

   class TakedownRow(Base):
       __tablename__ = "takedowns"
       id, dataset_id, requested_by, reason, status, requested_at, resolved_at, notes

6. Set up alembic:
   - Run `alembic init alembic`
   - Configure alembic/env.py to import Base from src.datacrawlr.db.base and use settings.DATABASE_URL
   - Generate the initial migration: `alembic revision --autogenerate -m "initial schema"`
   - Make sure the migration enables the pgvector extension at the top: `op.execute("CREATE EXTENSION IF NOT EXISTS vector")`

7. Create tests/test_models.py with basic tests:
   - Pydantic Dataset round-trips through JSON
   - SQLAlchemy DatasetRow can be instantiated with valid data
   - Enums serialize to their string values

Deliverable: The canonical schema, ready to be filled by connectors. Commit: "feat: canonical Dataset schema (Pydantic + SQLAlchemy)"
```

---

### PROMPT 1.3 — Docker Compose stack + hello-world API

```
Build the local development stack for Datacrawlr using Docker Compose, plus a minimal FastAPI service to verify everything wires together.

1. Create Dockerfile (Python 3.12 slim, multi-stage):
   - Stage 1: builder — install uv, copy pyproject.toml + uv.lock, install deps to /opt/venv
   - Stage 2: runtime — copy /opt/venv, copy src/, set WORKDIR, set PATH to include venv
   - Default CMD: uvicorn datacrawlr.api.main:app --host 0.0.0.0 --port 8000
   - Add a non-root user `app` and chown the app directory

2. Create docker-compose.yml with these services:

   - postgres: pgvector/pgvector:pg16 image, env: POSTGRES_USER=datacrawlr POSTGRES_PASSWORD=datacrawlr POSTGRES_DB=datacrawlr, port 5432, volume datacrawlr_pg_data:/var/lib/postgresql/data, healthcheck pg_isready

   - redis: redis:7-alpine, port 6379, volume datacrawlr_redis_data:/data, healthcheck redis-cli ping

   - opensearch: opensearchproject/opensearch:2.13.0, single-node, env: discovery.type=single-node DISABLE_SECURITY_PLUGIN=true, port 9200, volume datacrawlr_os_data:/usr/share/opensearch/data, healthcheck curl localhost:9200

   - opensearch-dashboards: opensearchproject/opensearch-dashboards:2.13.0 (optional, for inspection), port 5601, depends on opensearch

   - api: build context ., depends_on postgres+redis+opensearch (with health conditions), env_file .env, ports 8000:8000, command "uvicorn datacrawlr.api.main:app --host 0.0.0.0 --port 8000 --reload", volumes ./src:/app/src for hot reload

   - worker: same build, command "celery -A datacrawlr.tasks.celery_app worker --loglevel=info", depends_on same services

   - beat: same build, command "celery -A datacrawlr.tasks.celery_app beat --loglevel=info", depends_on same services

   - flower (optional): mher/flower image, port 5555, env CELERY_BROKER_URL=redis://redis:6379/0

   Use a network "datacrawlr_net" for all services.
   Volumes declared at the bottom: datacrawlr_pg_data, datacrawlr_redis_data, datacrawlr_os_data.

3. Create src/datacrawlr/api/main.py:
   - FastAPI app with title="Datacrawlr API", version="0.1.0", description from README
   - CORS middleware allowing http://localhost:3000 (Next.js dev) and the production domain
   - Include a health router at /health that checks: postgres connectivity, redis ping, opensearch ping. Return per-dependency status.
   - Include a /v1 sub-app where all v1 routers will mount
   - On startup: log app version, env, and resolved service URLs (mask passwords)
   - On shutdown: dispose async engine

4. Create src/datacrawlr/api/routers/health.py:
   - GET /health → returns aggregate status
   - GET /health/ready → readiness (all deps reachable)
   - GET /health/live → liveness (just process up)
   - GET /v1 → version info: { name, version, env, build_sha (from env), uptime_seconds }

5. Create src/datacrawlr/tasks/celery_app.py:
   - Celery instance named "datacrawlr"
   - Broker = settings.REDIS_URL
   - Backend = settings.REDIS_URL
   - Task discovery: include = ["datacrawlr.tasks.crawl", "datacrawlr.tasks.normalize", "datacrawlr.tasks.enrich"]
   - Beat schedule: empty for now, will populate in later phases
   - Sensible config: task_acks_late=True, worker_prefetch_multiplier=1, task_time_limit=3600, broker_connection_retry_on_startup=True

6. Add a Makefile at the project root with these targets:
   - up: docker compose up -d
   - down: docker compose down
   - logs: docker compose logs -f api worker beat
   - migrate: docker compose exec api alembic upgrade head
   - revision: docker compose exec api alembic revision --autogenerate -m "$(m)"
   - shell: docker compose exec api bash
   - psql: docker compose exec postgres psql -U datacrawlr datacrawlr
   - test: docker compose exec api pytest -v
   - lint: ruff check src tests && ruff format --check src tests && mypy src
   - format: ruff format src tests && ruff check --fix src tests

7. Verify the stack:
   - Copy .env.example to .env
   - Run `make up`, wait ~30s, run `make migrate`
   - Visit http://localhost:8000/health → should return all-healthy
   - Visit http://localhost:8000/docs → should show OpenAPI UI
   - Visit http://localhost:5601 → OpenSearch Dashboards
   - Visit http://localhost:5555 → Flower (Celery monitoring)

Deliverable: A full local stack that boots with one command. Commit: "feat: docker compose stack + minimal API"
```

---

## Phase 2 — Storage Layer

**Goal:** Robust persistence for datasets, sources, and crawl logs with proper indexes and upsert semantics.

---

### PROMPT 2.1 — Repository pattern + upsert logic

```
Build the storage layer for Datacrawlr — repository classes that handle dataset persistence, upserts, and source-aware lookups.

1. Create src/datacrawlr/db/repositories/base.py:
   - Generic AsyncRepository[T] class
   - Methods: get(id), get_by(field, value), list(filters, limit, offset), create(model), update(id, fields), delete(id), count(filters)
   - All methods take an AsyncSession parameter

2. Create src/datacrawlr/db/repositories/dataset.py — DatasetRepository(AsyncRepository[DatasetRow]):

   Additional methods specific to datasets:

   - async def upsert_by_source(self, session, dataset: Dataset) -> tuple[DatasetRow, bool]:
     Look up existing row by (source_platform, source_native_id). If exists:
       - Update only fields that have changed (compute diff)
       - Bump last_seen_at
       - Update updated_at if source-reported updated_at changed
     If not exists:
       - Create new row, set indexed_at = now, last_seen_at = now
     Return (row, was_created).

   - async def get_by_slug(self, session, slug: str) -> DatasetRow | None

   - async def get_related(self, session, dataset_id: UUID, limit: int = 10) -> list[DatasetRow]:
     Find related via vector similarity using pgvector. SQL:
       SELECT * FROM datasets
       WHERE dataset_id != :id AND embedding IS NOT NULL
       ORDER BY embedding <=> (SELECT embedding FROM datasets WHERE dataset_id = :id) ASC
       LIMIT :limit

   - async def search_text(self, session, query: str, filters: SearchFilters, limit: int, offset: int) -> tuple[list[DatasetRow], int]:
     Stub for now — uses ILIKE on name + description. Real search uses OpenSearch (Phase 7).

   - async def trending(self, session, days: int = 7, limit: int = 20) -> list[DatasetRow]:
     ORDER BY popularity_score DESC, downloads_count DESC NULLS LAST.
     Filter to recently updated within `days` if possible.

   - async def recently_updated(self, session, limit: int = 20) -> list[DatasetRow]:
     ORDER BY updated_at DESC NULLS LAST.

   - async def stats(self, session) -> dict:
     Returns counts: total datasets, by_source_platform, by_modality, total sources, last_indexed_at.

3. Create src/datacrawlr/db/repositories/source.py — SourceRepository:

   - async def get_by_name(name) -> SourceRow | None
   - async def list_due_for_refresh(now: datetime) -> list[SourceRow]:
     Returns sources where last_run_at IS NULL OR last_run_at + refresh_cadence_seconds < now AND status = 'active'
   - async def mark_run_started(source_id) -> CrawlLogRow
   - async def mark_run_completed(crawl_log_id, stats: dict)

4. Create src/datacrawlr/db/repositories/__init__.py exporting DatasetRepository, SourceRepository, CrawlLogRepository.

5. Add a SearchFilters Pydantic model in src/datacrawlr/api/schemas/search.py with all the filter fields the frontend uses (modality list, license list, source list, min/max size, min quality, updated_within enum).

6. Generate an alembic migration adding indexes:
   - GIN index on tags
   - B-tree on (source_platform, source_native_id) UNIQUE
   - B-tree on slug UNIQUE
   - B-tree on doi
   - B-tree on popularity_score DESC
   - B-tree on updated_at DESC
   - HNSW index on embedding (pgvector): `CREATE INDEX ON datasets USING hnsw (embedding vector_cosine_ops)`
   - GIN index on long_description (for full-text search fallback): `CREATE INDEX ON datasets USING gin (to_tsvector('english', coalesce(name,'') || ' ' || coalesce(description,'') || ' ' || coalesce(long_description,'')))`

7. Write tests in tests/db/test_dataset_repository.py:
   - Upsert creates a new row when source ID is unseen
   - Upsert updates an existing row when same source ID re-appears
   - Diff detection: only changed fields actually update
   - get_by_slug returns None for unknown slugs
   - trending and recently_updated honor limits
   - stats returns expected aggregations

Deliverable: A repository layer that handles upserts, lookups, and aggregations correctly. Commit: "feat: storage repositories with upsert semantics"
```

---

### PROMPT 2.2 — OpenSearch indexer

```
Build the OpenSearch indexing layer for Datacrawlr.

1. Create src/datacrawlr/search/opensearch_client.py:
   - get_opensearch_client() returns an opensearchpy.AsyncOpenSearch instance
   - Configured from settings (URL, optional auth)
   - Connection pooling, sensible timeouts (10s)

2. Create src/datacrawlr/search/index_definition.py:
   - INDEX_NAME = "datacrawlr-datasets"
   - INDEX_SETTINGS dict with:
     - 1 shard, 1 replica (single-node dev; bump for prod)
     - Custom analyzer "english_dataset" — lowercase + stemmer + stop words + word delimiter
     - Synonym filter for ML terms (e.g., "nlp" ⇄ "natural language processing", "cv" ⇄ "computer vision")
   - INDEX_MAPPINGS dict with explicit field types:
     - dataset_id: keyword
     - slug: keyword
     - name: text (analyzer english_dataset, with .keyword sub-field)
     - description: text
     - long_description: text
     - tags: keyword
     - modality: keyword
     - ml_task: keyword
     - source_platform: keyword
     - license: keyword
     - license_type: keyword
     - language: keyword
     - file_formats: keyword
     - size_bytes: long
     - num_rows: long
     - popularity_score: float
     - quality_score: float
     - freshness_score: float
     - downloads_count: long
     - citations_count: integer
     - created_at, updated_at, indexed_at: date
     - creators: nested with name + affiliation
     - schema_fields: nested with name + type + description (renamed to avoid keyword collision)

3. Create src/datacrawlr/search/indexer.py:

   class DatasetIndexer:
       def __init__(self, client): ...

       async def ensure_index(self): ...
         # Create index if not exists with our settings + mappings.

       async def index_dataset(self, dataset: Dataset): ...
         # PUT /datacrawlr-datasets/_doc/{slug}
         # Build doc from Dataset Pydantic model.
         # Exclude embedding (lives in pgvector, not OpenSearch — OS doesn't need it for BM25).

       async def index_bulk(self, datasets: list[Dataset]): ...
         # Use opensearchpy.helpers.async_bulk for batched indexing.
         # Yield action dicts.

       async def delete_dataset(self, slug: str): ...

       async def reindex_all(self, repo: DatasetRepository, batch_size: int = 500): ...
         # Stream all datasets from postgres, re-index in batches.

4. Create src/datacrawlr/search/query_builder.py:

   def build_search_query(q: str, filters: SearchFilters, sort: str, page: int, page_size: int) -> dict:
       """Build an OpenSearch query body."""
       Returns a dict with:
       - query: bool with must (multi_match across name^3, description^2, long_description, tags^2) and filter (terms for each active filter)
       - sort: based on sort param ("relevance" → _score, "newest" → updated_at desc, "most_cited" → citations_count desc, etc)
       - from_/size for pagination
       - highlight on name + description
       - aggs: facets on modality, license_type, source_platform, language (bucket counts for filter UI)

5. Create scripts/reindex_opensearch.py:
   - Typer CLI script: `python -m scripts.reindex_opensearch [--clean]`
   - --clean drops and recreates the index first
   - Otherwise just upserts all datasets

6. Add a Celery task src/datacrawlr/tasks/index.py:
   - @shared_task: index_dataset_task(dataset_id) — fetches from postgres, indexes to OS
   - @shared_task: bulk_reindex_task() — runs reindex_all

7. Tests in tests/search/test_indexer.py (use a test OpenSearch container or mock):
   - ensure_index creates the index
   - index_dataset round-trips correctly
   - delete_dataset removes the doc
   - bulk indexing handles 100 documents

Deliverable: A search indexing layer ready to be populated. Commit: "feat: opensearch indexer"
```

---

## Phase 3 — Connector Framework

**Goal:** A clean abstract connector base class so adding new sources is trivial. Includes rate limiting, retry, robots.txt enforcement, audit logging.

---

### PROMPT 3.1 — Base connector + rate limiting + robots.txt

```
Build the connector framework for Datacrawlr — the abstraction every source connector inherits.

1. Create src/datacrawlr/utils/http.py:

   class HttpClient:
       """Async HTTP client with retry, timeout, and User-Agent."""
       def __init__(self, base_url: str | None = None, headers: dict | None = None, timeout: float = 30.0): ...

       async def get(self, url: str, params: dict | None = None, headers: dict | None = None) -> httpx.Response: ...
         # Uses httpx AsyncClient
         # Retries 3x with exponential backoff via tenacity (only on connection errors and 5xx)
         # Always sends User-Agent from settings.USER_AGENT
         # Logs every request via structlog (url, status, duration_ms, attempt)
         # Raises on 4xx (except 429 which retries with longer backoff)

       async def get_json(self, url, **kwargs) -> dict: ...
         # Convenience wrapper that .raise_for_status() and returns .json()

       async def close(self): ...

   Use as async context manager: `async with HttpClient(...) as client:`.

2. Create src/datacrawlr/compliance/rate_limit.py:

   class RateLimiter:
       """Per-host rate limiter using a token bucket."""
       def __init__(self, rps: float = 2.0): ...

       async def acquire(self, host: str): ...
         # Wait until a token is available for this host.
         # Each host has its own bucket.

   Implement using asyncio.Semaphore + sleep tracking, or use the `aiolimiter` lib if simpler.

3. Create src/datacrawlr/compliance/robots.py:

   class RobotsCache:
       """Caches and enforces robots.txt for hosts."""
       def __init__(self, ttl_seconds: int = 3600): ...

       async def can_fetch(self, url: str, user_agent: str) -> bool: ...
         # Fetches /robots.txt for the host (if not cached or stale)
         # Uses `protego` library to parse
         # Returns False if disallowed for our user agent
         # On fetch failure: log and default to False (be conservative)

       async def crawl_delay(self, url: str, user_agent: str) -> float | None: ...

   Note: For sources we use via official APIs (HF, OpenML, etc), we don't need robots.txt — the API contract is the agreement. This module is for schema.org/JSON-LD discovery and other web crawling phases.

4. Create src/datacrawlr/compliance/audit.py:

   class AuditLog:
       async def record_fetch(self, source: str, url: str, status: int, duration_ms: int, datasets_seen: int): ...
       async def record_takedown(self, dataset_id: str, reason: str, requested_by: str): ...

   These persist to crawl_logs and takedowns tables.

5. Create src/datacrawlr/connectors/base.py — the BaseConnector ABC:

   class ConnectorContext(BaseModel):
       """State passed to a connector run."""
       source_id: UUID
       last_run_at: datetime | None
       cursor: str | None  # opaque resume token
       config: dict  # source-specific config

   class ConnectorResult(BaseModel):
       datasets: list[RawDataset]  # raw from source, unnormalized
       next_cursor: str | None
       has_more: bool
       errors: list[str] = []

   class RawDataset(BaseModel):
       """Raw payload from a source — no canonical fields yet."""
       source_native_id: str
       source_platform: SourcePlatform
       payload: dict  # the raw JSON
       source_url: HttpUrl

   class BaseConnector(ABC):
       """All connectors inherit from this."""

       source_platform: ClassVar[SourcePlatform]
       source_name: ClassVar[str]
       requires_auth: ClassVar[bool] = False
       default_rate_limit_rps: ClassVar[float] = 2.0

       def __init__(self, http: HttpClient, rate_limiter: RateLimiter): ...

       @abstractmethod
       async def fetch_batch(self, ctx: ConnectorContext, batch_size: int = 100) -> ConnectorResult:
           """Fetch one batch of datasets. Connectors paginate via ctx.cursor."""

       @abstractmethod
       async def fetch_one(self, source_native_id: str) -> RawDataset | None:
           """Fetch a single dataset's metadata by native ID (for refresh)."""

       async def health_check(self) -> bool:
           """Check if the source is reachable. Default: ping the base URL."""
           ...

       def __init_subclass__(cls, **kwargs):
           """Auto-register subclasses in the registry."""
           super().__init_subclass__(**kwargs)
           if not getattr(cls, '__abstractmethods__', None):
               from datacrawlr.connectors.registry import register
               register(cls)

6. Create src/datacrawlr/connectors/registry.py:

   _CONNECTORS: dict[SourcePlatform, type[BaseConnector]] = {}

   def register(connector_cls: type[BaseConnector]) -> None: ...
   def get_connector(platform: SourcePlatform) -> type[BaseConnector]: ...
   def list_connectors() -> dict[SourcePlatform, type[BaseConnector]]: ...

7. Tests in tests/connectors/test_base.py:
   - Mock connector subclass auto-registers
   - Registry returns the right class by platform
   - HttpClient retries on 503 then succeeds
   - HttpClient does not retry on 404
   - RateLimiter spaces requests correctly under load
   - RobotsCache respects Disallow

Deliverable: The connector framework. Commit: "feat: connector framework + rate limiting + robots.txt"
```

---

### PROMPT 3.2 — Crawl orchestration + Celery tasks

```
Build the crawl orchestration layer — Celery tasks that drive connectors, persist results, and track progress.

1. Create src/datacrawlr/tasks/crawl.py:

   @celery_app.task(name="crawl.run_source", bind=True, max_retries=3, default_retry_delay=300)
   def run_source_crawl(self, source_id: str, batch_size: int = 100, max_batches: int | None = None):
       """Run a full crawl of one source.
       Loops fetching batches until has_more=False or max_batches reached.
       For each batch:
         - Pass each RawDataset to the normalization queue.
         - Update cursor on success.
       On failure: retry with backoff.
       Persist crawl_log row at start and end.
       """

   @celery_app.task(name="crawl.refresh_dataset")
   def refresh_dataset_task(dataset_id: str):
       """Refresh a single dataset's metadata from its source."""

   This task runs synchronously inside the worker; use asyncio.run() to drive the async connector code. Provide an async helper _run_source_crawl_async(source_id, batch_size, max_batches) that does the actual work, and the celery task wraps it.

2. Create src/datacrawlr/tasks/normalize.py:

   @celery_app.task(name="normalize.dataset")
   def normalize_dataset_task(raw_payload: dict, source_platform: str):
       """Take a RawDataset payload, run through adapter, upsert to DB, enqueue enrichment."""
       # Phase 5 implements adapters. For now, stub the adapter call.

3. Create src/datacrawlr/tasks/schedules.py:
   Define celery_app.conf.beat_schedule with placeholder entries:

   "refresh-due-sources": {
       "task": "crawl.tick_scheduler",
       "schedule": crontab(minute="*/15"),  # every 15 min
   }

4. Create the tick_scheduler task:

   @celery_app.task(name="crawl.tick_scheduler")
   def tick_scheduler():
       """Find sources due for refresh and enqueue run_source_crawl for each."""
       # Use SourceRepository.list_due_for_refresh

5. Add CLI commands using Typer in src/datacrawlr/cli.py:

   app = typer.Typer()

   @app.command()
   def crawl(source: str, max_batches: int = 1, dry_run: bool = False):
       """Run a one-off crawl from the CLI: `datacrawlr crawl huggingface --max-batches 2`"""

   @app.command()
   def list_sources(): ...

   @app.command()
   def health(): ...

   @app.command()
   def stats(): ...

   Wire the CLI as a project script in pyproject.toml: [project.scripts] datacrawlr = "datacrawlr.cli:app"

6. Update Makefile:
   - crawl: docker compose exec api python -m datacrawlr.cli crawl $(s)
   - sources: docker compose exec api python -m datacrawlr.cli list-sources

7. Tests in tests/tasks/test_crawl.py:
   - run_source_crawl invokes the right connector and persists results
   - On connector exception, the crawl_log records the failure and retry happens
   - tick_scheduler enqueues only due sources

Deliverable: An orchestration layer. We can now write a connector and the system will crawl it on schedule. Commit: "feat: crawl orchestration + Celery tasks"
```

---

## Phase 4 — First Connectors (HuggingFace, OpenML, Zenodo)

**Goal:** Three working connectors pulling real metadata into the canonical schema.

---

### PROMPT 4.1 — HuggingFace Datasets connector

```
Build the HuggingFace Datasets connector — our first real source.

API reference: https://huggingface.co/docs/hub/api
- List datasets: GET https://huggingface.co/api/datasets?full=true&limit=N&direction=-1&sort=lastModified
- Single dataset: GET https://huggingface.co/api/datasets/{repo_id}
- Pagination: cursor-based via `?next=...` in the Link header (or via offset, but cursor is preferred).
- Optional auth: Authorization: Bearer <HF_TOKEN> for higher rate limits.

1. Create src/datacrawlr/connectors/huggingface.py:

   class HuggingFaceConnector(BaseConnector):
       source_platform = SourcePlatform.HUGGINGFACE
       source_name = "HuggingFace Datasets"
       requires_auth = False
       default_rate_limit_rps = 5.0  # HF is generous
       BASE_URL = "https://huggingface.co/api"

       async def fetch_batch(self, ctx: ConnectorContext, batch_size: int = 100) -> ConnectorResult:
           """Paginate through HF datasets sorted by lastModified desc.
           ctx.cursor stores the next URL or offset.
           Each item from /api/datasets is a summary; for full metadata, fetch /api/datasets/{repo_id}.

           Strategy:
           - First call: GET /api/datasets?full=true&limit=batch_size&direction=-1&sort=lastModified
           - Parse the response, build RawDataset list.
           - For each summary, also fetch /api/datasets/{repo_id} for full README/cardData if `full=true` doesn't include it.
           - Use the Link header next URL for pagination.

           Optimization: use `full=true` once and skip the per-dataset call unless cardData is missing.

           Stop when ctx.last_run_at is older than the dataset's lastModified to enable incremental refresh.
           """

       async def fetch_one(self, source_native_id: str) -> RawDataset | None:
           """GET /api/datasets/{source_native_id}"""

       def _build_raw(self, item: dict) -> RawDataset:
           return RawDataset(
               source_native_id=item["id"],
               source_platform=self.source_platform,
               payload=item,
               source_url=f"https://huggingface.co/datasets/{item['id']}",
           )

   Add HF token from settings.HUGGINGFACE_TOKEN as Authorization header if present.

2. Add a HuggingFaceAdapter at src/datacrawlr/normalization/adapters/huggingface.py (stub for now — Phase 5 fleshes out all adapters):

   def adapt(raw: RawDataset) -> Dataset:
       """Map raw HF payload to canonical Dataset.
       Field mappings:
         - raw.payload["id"] → name (also extract author from "{org}/{name}" format)
         - raw.payload["description"] → description
         - raw.payload["cardData"]["license"] → license
         - raw.payload["tags"] → tags + extract modality + ml_task hints from prefixes (task_categories:..., language:...)
         - raw.payload["downloads"] → downloads_count
         - raw.payload["likes"] → contributes to popularity_score
         - raw.payload["lastModified"] → updated_at
         - raw.payload["createdAt"] → created_at
         - raw.payload["citation"] → citation
         - raw.payload["paperswithcode_id"] → benchmark_available = True
         - raw.payload["cardData"]["dataset_info"] → schema if structured

       Compute slug: f"hf-{raw.payload['id'].replace('/', '-').lower()}"
       Set access_type = "gated" if raw.payload.get("gated") else "public"
       Set api_available = True (HF has a Datasets library API)
       """

3. Add a seed entry for HuggingFace in scripts/seed_sources.py:

   from src.datacrawlr.models.enums import SourcePlatform

   SOURCES = [
       {
           "name": "HuggingFace Datasets",
           "platform": SourcePlatform.HUGGINGFACE,
           "base_url": "https://huggingface.co/api/datasets",
           "refresh_cadence_seconds": 3600,  # hourly
           "rate_limit_rps": 5.0,
           "config": {"sort": "lastModified", "full": True},
       },
       # OpenML and Zenodo will be added in 4.2 and 4.3
   ]

   async def main():
       """Upsert each SOURCES entry into the sources table."""

   Wire into the CLI: `datacrawlr seed-sources`.

4. Tests in tests/connectors/test_huggingface.py:
   - Mock httpx with a saved fixture from a real /api/datasets response
   - fetch_batch returns RawDatasets with correct shape
   - Pagination cursor advances
   - fetch_one returns None for 404
   - adapter produces a Dataset with all required fields filled

5. Run an end-to-end test:
   - `make up && make migrate`
   - `datacrawlr seed-sources`
   - `datacrawlr crawl huggingface --max-batches 1` → fetches ~100 datasets, prints a summary
   - `datacrawlr stats` → shows total count > 0
   - Inspect a row: `make psql` then `SELECT slug, name, modality, license FROM datasets LIMIT 5;`

Deliverable: First real metadata in the database. Commit: "feat: HuggingFace Datasets connector"
```

---

### PROMPT 4.2 — OpenML connector

```
Build the OpenML connector for Datacrawlr.

API reference: https://docs.openml.org/Python-API/ and https://openml.org/api/v1/
- List datasets: GET https://www.openml.org/api/v1/json/data/list (returns list of summaries — large!)
- Filter by status: ...?status=active (recommended)
- Pagination: ?offset=N&limit=M (1000 max per call)
- Single dataset: GET https://www.openml.org/api/v1/json/data/{id} — full metadata
- Features (schema): GET https://www.openml.org/api/v1/json/data/features/{id}
- Qualities (stats): GET https://www.openml.org/api/v1/json/data/qualities/{id}

OpenML datasets are tabular ML benchmarks with rich schema metadata — perfect for Datacrawlr.

1. Create src/datacrawlr/connectors/openml.py:

   class OpenMLConnector(BaseConnector):
       source_platform = SourcePlatform.OPENML
       source_name = "OpenML"
       requires_auth = False
       default_rate_limit_rps = 2.0
       BASE_URL = "https://www.openml.org/api/v1/json"

       async def fetch_batch(self, ctx, batch_size=100):
           """Fetch summary list, then for each summary fetch full data + features.

           Strategy:
           - GET /data/list?status=active&limit={batch_size}&offset={cursor}
           - Parse the "data" array from response
           - For each entry, fetch /data/{did} and /data/features/{did} concurrently
           - Build RawDataset with combined payload

           Cursor: integer offset, advanced by batch_size each call.
           Stop when the response returns < batch_size items.
           """

       async def fetch_one(self, source_native_id):
           """GET /data/{id} + /data/features/{id} merged."""

       async def _fetch_full(self, did: str) -> dict:
           """Fetch /data/{did} + /data/features/{did} concurrently and merge."""

2. Create src/datacrawlr/normalization/adapters/openml.py with the OpenML→Dataset mapping:

   - data_set_description.name → name
   - data_set_description.description → long_description
   - data_set_description.creator → creators (split on comma, build Creator objects)
   - data_set_description.licence → license
   - data_set_description.tag → tags (list)
   - data_set_description.upload_date → created_at
   - data_set_description.processing_date → updated_at
   - data_set_description.format → file_formats (e.g., "ARFF")
   - data_set_description.citation → citation
   - data_set_description.url → download_url (link to download — store but never use to download)
   - features array → schema (list of SchemaField with name, data_type, description)
   - modality = TABULAR (always for OpenML)
   - ml_task: infer from default_target_attribute presence (CLASSIFICATION if categorical, REGRESSION if numeric)
   - source_url = f"https://www.openml.org/d/{did}"
   - slug = f"openml-{did}"
   - access_type = PUBLIC

3. Add the OpenML source to scripts/seed_sources.py:

   {
       "name": "OpenML",
       "platform": SourcePlatform.OPENML,
       "base_url": "https://www.openml.org/api/v1/json",
       "refresh_cadence_seconds": 86400,  # daily — OpenML changes slowly
       "rate_limit_rps": 2.0,
       "config": {"status": "active"},
   }

4. Tests in tests/connectors/test_openml.py:
   - Mock httpx with fixtures
   - fetch_batch returns RawDatasets
   - Adapter produces correct schema fields list
   - Modality always TABULAR
   - ML task inference works

5. End-to-end:
   - `datacrawlr seed-sources` (re-runs, idempotent)
   - `datacrawlr crawl openml --max-batches 1`
   - Verify: `SELECT slug, name, modality, num_rows, license FROM datasets WHERE source_platform='openml' LIMIT 5;`

Deliverable: OpenML connector live. Commit: "feat: OpenML connector"
```

---

### PROMPT 4.3 — Zenodo connector

```
Build the Zenodo connector for Datacrawlr.

API reference: https://developers.zenodo.org/
- Search records: GET https://zenodo.org/api/records?q=type:dataset&size=100&page=N&sort=mostrecent
- Single record: GET https://zenodo.org/api/records/{id}
- No auth required for public records.
- Rate limit: 60/minute, 2000/hour anonymous.

Zenodo is a CERN-operated open research data repository — high-quality scientific datasets with DOIs.

1. Create src/datacrawlr/connectors/zenodo.py:

   class ZenodoConnector(BaseConnector):
       source_platform = SourcePlatform.ZENODO
       source_name = "Zenodo"
       requires_auth = False
       default_rate_limit_rps = 1.0  # respect 60/min limit
       BASE_URL = "https://zenodo.org/api"

       async def fetch_batch(self, ctx, batch_size=100):
           """Search records with type:dataset, paginate by page number.

           Strategy:
           - GET /records?q=type:dataset&size={batch_size}&page={cursor}&sort=mostrecent
           - Parse response.hits.hits array
           - For each hit, the metadata is already complete in the search response — no per-record call needed
           - Cursor: integer page number, starts at 1, increments

           Use response.hits.total to set has_more = (page * size < total).
           """

       async def fetch_one(self, source_native_id):
           """GET /records/{id}"""

2. Create src/datacrawlr/normalization/adapters/zenodo.py:

   Mapping from Zenodo metadata:
   - metadata.title → name
   - metadata.description → long_description (Zenodo descriptions are HTML — strip tags or convert to markdown using a simple library like html2text)
   - metadata.creators → creators (each has name, affiliation, orcid)
   - metadata.license.id → license (standard SPDX-ish identifier)
   - metadata.keywords → tags
   - metadata.publication_date → created_at
   - metadata.access_right → access_type ("open" → PUBLIC, "restricted" → RESTRICTED, etc)
   - doi field → doi
   - metadata.related_identifiers → derived_from / cites (kind from relation: "isDerivedFrom", "cites", "isSupplementTo")
   - files array → num_files, sum of size → size_bytes, file types → file_formats
   - metadata.communities → domain hints (e.g., "biodiversity" → ["biology"])
   - source_url = links.html
   - slug = f"zenodo-{record_id}"
   - api_available = True (Zenodo has REST + OAI-PMH)

   Modality detection: heuristic from file_formats:
   - .csv, .tsv, .xlsx, .parquet → TABULAR
   - .jpg, .png, .tiff → IMAGE
   - .wav, .mp3, .flac → AUDIO
   - .mp4, .avi → VIDEO
   - mixed → MULTIMODAL
   - text files / .json / .txt → TEXT
   - default OTHER

3. Add Zenodo source to scripts/seed_sources.py:

   {
       "name": "Zenodo",
       "platform": SourcePlatform.ZENODO,
       "base_url": "https://zenodo.org/api/records",
       "refresh_cadence_seconds": 21600,  # 6 hours
       "rate_limit_rps": 1.0,
       "config": {"q": "type:dataset", "sort": "mostrecent"},
   }

4. Tests in tests/connectors/test_zenodo.py:
   - fetch_batch returns RawDatasets from a fixture
   - HTML descriptions are properly stripped
   - DOI is captured
   - Related identifiers populate derived_from/related_to
   - File-format-based modality detection

5. End-to-end smoke test:
   - `datacrawlr crawl zenodo --max-batches 1`
   - `SELECT slug, name, doi, modality, num_files, size_bytes FROM datasets WHERE source_platform='zenodo' LIMIT 5;`

Deliverable: Three connectors live. We're indexing real metadata from real sources. Commit: "feat: Zenodo connector"
```

---

## Phase 5 — Normalization and Deduplication

**Goal:** Robust adapter pipeline with confidence scoring and dedup that catches the same dataset appearing on multiple platforms.

---

### PROMPT 5.1 — Normalization pipeline + adapter validation

```
Harden the normalization pipeline for Datacrawlr.

1. Create src/datacrawlr/normalization/pipeline.py:

   class NormalizationPipeline:
       """Routes raw datasets through the right adapter and validates output."""

       def __init__(self): ...
         # Auto-discover adapters in normalization.adapters via __init_subclass__ or registry pattern

       async def normalize(self, raw: RawDataset) -> NormalizationResult:
           """
           1. Find adapter for raw.source_platform.
           2. Call adapter.adapt(raw) → Dataset.
           3. Run validate(dataset) → list[ValidationIssue].
           4. Compute metadata_quality_score from completeness.
           5. Compute initial popularity_score from raw signals (downloads, likes, citations).
           6. Compute freshness_score from updated_at vs now.
           7. Return NormalizationResult(dataset, issues, quality_score).
           """

   class NormalizationResult(BaseModel):
       dataset: Dataset
       issues: list[ValidationIssue]
       success: bool

   class ValidationIssue(BaseModel):
       field: str
       severity: str  # 'error' | 'warning' | 'info'
       message: str

2. Create src/datacrawlr/normalization/adapters/base.py:

   class BaseAdapter(ABC):
       source_platform: ClassVar[SourcePlatform]

       @abstractmethod
       def adapt(self, raw: RawDataset) -> Dataset: ...

       def __init_subclass__(cls, **kwargs):
           super().__init_subclass__(**kwargs)
           if not getattr(cls, '__abstractmethods__', None):
               from datacrawlr.normalization.pipeline import register_adapter
               register_adapter(cls)

3. Refactor the adapters from Phase 4.1/4.2/4.3 to inherit from BaseAdapter:
   - HuggingFaceAdapter, OpenMLAdapter, ZenodoAdapter
   Each must:
   - Be safe against missing fields (use .get() with defaults; log warnings via structlog when expected fields are missing)
   - Cap string fields at sane lengths (e.g., name ≤ 500, description ≤ 1000, long_description ≤ 50000)
   - Strip HTML from any descriptions (use the `bleach` library or a simple html2text)
   - Normalize licenses through a license alias map (next prompt)

4. Create src/datacrawlr/normalization/validators.py:

   def validate(dataset: Dataset) -> list[ValidationIssue]:
       """Run all validators."""
       issues = []
       issues.extend(_validate_required(dataset))
       issues.extend(_validate_urls(dataset))
       issues.extend(_validate_lengths(dataset))
       issues.extend(_validate_consistency(dataset))
       issues.extend(_validate_dates(dataset))
       return issues

   Required fields: name, source_platform, source_url, source_native_id, slug.
   URL validators: source_url and download_url must parse.
   Date consistency: created_at <= updated_at <= now.

5. Create src/datacrawlr/normalization/quality.py:

   def compute_quality_score(dataset: Dataset, issues: list[ValidationIssue]) -> float:
       """Returns 0-100 quality score based on:
       - Completeness (which optional fields are present): 50% weight
       - Validation issues (penalize errors): 25% weight
       - License clarity (known license vs unknown): 10% weight
       - Citation/DOI presence: 10% weight
       - Schema presence: 5% weight
       """

6. Create src/datacrawlr/normalization/license_map.py:

   LICENSE_ALIASES = {
       "mit": "MIT",
       "apache-2.0": "Apache-2.0",
       "apache 2.0": "Apache-2.0",
       "cc-by-4.0": "CC-BY-4.0",
       "cc-by-sa-4.0": "CC-BY-SA-4.0",
       "cc0-1.0": "CC0-1.0",
       "creative commons attribution": "CC-BY-4.0",
       "gpl-3.0": "GPL-3.0",
       # ... 30-40 common aliases
   }

   LICENSE_TYPES = {
       "MIT": LicenseType.PERMISSIVE,
       "Apache-2.0": LicenseType.PERMISSIVE,
       "BSD-3-Clause": LicenseType.PERMISSIVE,
       "CC-BY-4.0": LicenseType.PERMISSIVE,
       "CC-BY-SA-4.0": LicenseType.COPYLEFT,
       "CC-BY-NC-4.0": LicenseType.NON_COMMERCIAL,
       "CC0-1.0": LicenseType.PUBLIC_DOMAIN,
       "GPL-3.0": LicenseType.COPYLEFT,
       # ... etc
   }

   def normalize_license(raw: str | None) -> tuple[str | None, LicenseType]: ...

7. Update the normalize_dataset_task in tasks/normalize.py to:
   - Call NormalizationPipeline.normalize(raw_dataset)
   - On success: call DatasetRepository.upsert_by_source(session, result.dataset)
   - Log validation issues
   - Enqueue enrichment task (Phase 6) for the dataset_id

8. Tests in tests/normalization/:
   - test_pipeline.py: end-to-end normalize for each adapter
   - test_validators.py: every validator path
   - test_quality.py: scores hit expected ranges
   - test_license_map.py: aliases resolve correctly

Deliverable: A robust normalization pipeline that produces clean canonical Datasets. Commit: "feat: normalization pipeline + validators + license intelligence"
```

---

### PROMPT 5.2 — Deduplication

```
Build the deduplication system for Datacrawlr — same dataset appearing on multiple platforms (e.g., a Zenodo dataset cross-listed on HuggingFace) should resolve to one canonical record with multiple sources.

Approach: a Dataset record can have multiple source links. We promote one source as primary and link others.

1. Add a new ORM model src/datacrawlr/models/orm.py:

   class DatasetSourceLink(Base):
       __tablename__ = "dataset_source_links"
       id, dataset_id (FK), source_platform, source_native_id, source_url, primary (bool), discovered_at
       UNIQUE constraint on (source_platform, source_native_id)

   Generate alembic migration.

2. Refactor DatasetRow:
   - Keep source_platform / source_native_id / source_url on the row as the PRIMARY source's values (denormalized for query speed)
   - The `dataset_source_links` table is the source of truth for all source associations

3. Create src/datacrawlr/normalization/dedup.py:

   class Deduplicator:
       """Find existing canonical datasets that match a new incoming dataset."""

       async def find_match(self, session, dataset: Dataset) -> DatasetRow | None:
           """
           Returns an existing DatasetRow if the new dataset is a duplicate.
           Match strategies in order of confidence:
             1. Same DOI (highest confidence)
             2. Same checksum
             3. Same (normalized title + first creator name)
             4. Title similarity > 0.92 + same modality + same primary creator (fuzzy)
           """

       def _normalize_title(self, name: str) -> str:
           """Lowercase, strip punctuation, collapse whitespace."""

       def _title_similarity(self, a: str, b: str) -> float:
           """Use rapidfuzz.fuzz.token_sort_ratio / 100."""

       async def merge(self, session, existing: DatasetRow, new: Dataset, raw: RawDataset) -> DatasetRow:
           """
           Merge `new` into `existing`:
             - Add a new dataset_source_links row for the new source.
             - Use field-by-field promotion: prefer non-null over null, prefer higher quality_score source.
             - Append unique tags, creators, related_identifiers.
             - Keep primary source unchanged unless new source has materially better metadata.
           """

   Install rapidfuzz: `uv pip install rapidfuzz`.

4. Update DatasetRepository.upsert_by_source to consult Deduplicator:
   - If a row exists by (source_platform, source_native_id) → update it normally.
   - Else → call Deduplicator.find_match(dataset).
     - If match found → call Deduplicator.merge → return merged row.
     - If no match → create a fresh row + a primary source link.

5. Add a `merged_from` audit field on dataset_source_links to record provenance.

6. Tests in tests/normalization/test_dedup.py:
   - DOI match wins
   - Title similarity threshold tuning (use parameterized test cases)
   - Merge respects field-level priority
   - merge does not lose tags from either side

7. Add a CLI command:
   `datacrawlr dedup --dry-run` — scans existing DB for likely duplicates among already-stored datasets and reports them. Without `--dry-run`, performs the merge.

Deliverable: Cross-platform dedup. The same dataset on HF and Zenodo resolves to one entity with two source links. Commit: "feat: cross-source deduplication"
```

---

## Phase 6 — Enrichment Pipeline

**Goal:** Take a normalized Dataset and add AI-derived signals: ML task classification, modality detection refinement, license intelligence, embeddings, AI summaries, quality scores.

---

### PROMPT 6.1 — Enrichment framework + ML task classifier + modality refinement

```
Build the enrichment pipeline for Datacrawlr.

1. Create src/datacrawlr/enrichment/pipeline.py:

   class Enricher(ABC):
       name: ClassVar[str]
       priority: ClassVar[int] = 100  # lower runs first

       @abstractmethod
       async def enrich(self, dataset: Dataset) -> Dataset:
           """Return an updated copy of the dataset with this enricher's contributions."""

   class EnrichmentPipeline:
       def __init__(self, enrichers: list[Enricher]): ...
       async def run(self, dataset: Dataset) -> Dataset: ...
         # Run enrichers in priority order, passing the dataset through each.
         # Catch exceptions per-enricher so one failure doesn't break the chain — log and continue.

2. Create src/datacrawlr/enrichment/ml_task_classifier.py:

   class MLTaskClassifier(Enricher):
       name = "ml_task_classifier"
       priority = 10

       Strategy: rule-based first, ML later.
       Rules look at:
       - Existing tags (e.g., "task_categories:image-classification" → CLASSIFICATION + IMAGE)
       - Schema target columns (numeric → REGRESSION, categorical → CLASSIFICATION)
       - Description keywords (regex patterns: "object detection", "named entity", "summarization", "translation")
       - HuggingFace cardData if present

       Build a dict of regex → MLTask. Apply each pattern; collect matches; deduplicate.
       Confidence: 1.0 for explicit tag, 0.7 for cardData, 0.5 for regex hit.
       Only set ml_task if at least one rule fires; never overwrite existing.

3. Create src/datacrawlr/enrichment/modality_detector.py:

   class ModalityRefiner(Enricher):
       name = "modality_refiner"
       priority = 20

       Refine the modality assigned by the adapter. Use:
       - file_formats (already used in adapters)
       - ml_task hints (CV tasks → IMAGE, ASR/TTS → AUDIO)
       - tags (vision/cv → IMAGE, nlp/text → TEXT)
       - schema (presence of "image_url" or "audio_path" columns)

       If multiple modalities detected with high confidence → MULTIMODAL.
       Only override if existing modality is OTHER or confidence is significantly higher.

4. Create src/datacrawlr/enrichment/license_analyzer.py:

   class LicenseAnalyzer(Enricher):
       name = "license_analyzer"
       priority = 30

       Compute LicenseIntelligence:
       - commercial_use, attribution_required, redistribution_allowed, modification_allowed
       - risk_level: 'low' (permissive + clear), 'medium' (copyleft or NC), 'high' (proprietary or unclear), 'unknown'

       Use a static knowledge table of well-known licenses (extend the LICENSE_TYPES from 5.1).

5. Create src/datacrawlr/enrichment/quality.py:

   class QualityScorer(Enricher):
       name = "quality_scorer"
       priority = 40

       Update quality, popularity, and freshness scores using the latest data.
       Run at the end of the chain to use other enricher contributions.

6. Update normalize_dataset_task to chain into an enrich_dataset_task:

   @celery_app.task(name="enrich.dataset")
   def enrich_dataset_task(dataset_id: str):
       """Load dataset, run enrichment pipeline, save back, queue indexing."""

   Wire the chain: normalize → enrich → index.

7. Tests in tests/enrichment/:
   - test_ml_task_classifier.py: verify each rule path
   - test_modality_detector.py: image/audio/multimodal cases
   - test_license_analyzer.py: known license risk levels
   - test_quality_scorer.py: high-quality dataset gets a high score

Deliverable: Datasets get classified ML tasks, refined modalities, license intelligence, and quality scores after normalization. Commit: "feat: ML task classification + modality refinement + license intelligence"
```

---

### PROMPT 6.2 — Embedding generation

```
Add semantic embeddings to enable vector search and "related datasets" features.

1. Create src/datacrawlr/enrichment/embedding.py:

   class EmbeddingEnricher(Enricher):
       name = "embedding_enricher"
       priority = 50

       def __init__(self, model_name: str = "BAAI/bge-small-en-v1.5"):
           # Lazy-load model on first use
           ...

       async def enrich(self, dataset: Dataset) -> Dataset:
           """Build a representation string and embed it. Set dataset.embedding."""
           text = self._build_representation(dataset)
           embedding = await self._embed(text)
           return dataset.model_copy(update={"embedding": embedding})

       def _build_representation(self, dataset: Dataset) -> str:
           """Concatenate name, description, tags, modality, ml_task, domain into a single string. Cap at ~512 tokens worth (~2000 chars)."""

       async def _embed(self, text: str) -> list[float]:
           """Run sentence-transformers model. Run in a thread executor to not block the event loop."""

   Use `BAAI/bge-small-en-v1.5` — 384 dimensions, fast on CPU, strong retrieval performance. (Update Vector(768) on the ORM to Vector(384), and adjust the migration.)

2. Add a `embedding_model_version` field to DatasetRow to track which model generated the embedding (so we can re-embed when we upgrade).

3. Update the HNSW index migration to use vector_cosine_ops (cosine similarity is more standard for sentence transformers than L2).

4. Add a Celery task:

   @celery_app.task(name="enrich.embed")
   def embed_dataset_task(dataset_id: str):
       """Standalone task to (re)compute embedding for one dataset."""

5. Add a CLI command:
   `datacrawlr recompute-embeddings [--missing-only] [--model BAAI/bge-small-en-v1.5]`
   - --missing-only: only datasets where embedding IS NULL
   - Otherwise: re-embed everything (use with care)

6. Update DatasetRepository.get_related to use cosine distance via pgvector's `<=>` operator with the HNSW index.

7. Tests in tests/enrichment/test_embedding.py:
   - Embeddings are 384-dim
   - Two datasets about the same topic have higher cosine sim than unrelated ones
   - get_related returns ordered nearest neighbors

8. Performance: in production, embedding ~1000 datasets takes ~30-60s on CPU. Acceptable for our scale.

Deliverable: Vector embeddings live; vector search works. Commit: "feat: dataset embeddings via bge-small + pgvector"
```

---

### PROMPT 6.3 — AI summary generation

```
Add AI-generated summaries that explain WHY an ML engineer would use each dataset and WHAT to watch out for.

This replaces the mock `aiSummary` field with a real one, generated via an LLM.

1. Add a settings field for the LLM provider:
   - LLM_PROVIDER: "anthropic" | "openai" | "local" | "none" (default "none" for solo dev)
   - ANTHROPIC_API_KEY (optional)
   - OPENAI_API_KEY (optional)
   - LLM_MODEL (default "claude-haiku-4-5-20251001" for Anthropic)

2. Create src/datacrawlr/enrichment/llm_client.py:

   class LLMClient(ABC):
       @abstractmethod
       async def complete(self, system: str, user: str, max_tokens: int = 500) -> str: ...

   class AnthropicClient(LLMClient): ...  # uses anthropic SDK
   class OpenAIClient(LLMClient): ...  # uses openai SDK
   class NoOpClient(LLMClient): ...  # returns deterministic placeholder text — used when LLM_PROVIDER=none

   def get_llm() -> LLMClient: ...
     # factory based on settings

3. Create src/datacrawlr/enrichment/ai_summary.py:

   class AISummaryEnricher(Enricher):
       name = "ai_summary"
       priority = 60

       async def enrich(self, dataset: Dataset) -> Dataset:
           """Generate ai_summary and ai_insights using the LLM."""
           if dataset.ai_summary:  # Already exists; skip unless forced
               return dataset

           prompt = self._build_prompt(dataset)
           response = await self.llm.complete(SYSTEM_PROMPT, prompt, max_tokens=600)
           summary, insights = self._parse_response(response)
           return dataset.model_copy(update={"ai_summary": summary, "ai_insights": insights})

   SYSTEM_PROMPT = """You are a senior ML engineer reviewing datasets. For each dataset:
1. Write a 3-4 sentence synthesis explaining WHY an ML engineer might choose this dataset and WHAT to watch out for.
2. List 3-4 key insights as bullet points: gotchas, recommended use cases, known limitations.

Be concrete and technical. Avoid marketing language. If a known concern exists for this kind of dataset (PII, label noise, class imbalance, license restrictions), call it out."""

   USER_PROMPT_TEMPLATE = """Dataset: {name}

Description: {description}

Modality: {modality}
ML Tasks: {ml_task}
Size: {size}
License: {license}
Tags: {tags}

Generate the synthesis and 3-4 insights. Format your response as:

SUMMARY:
<3-4 sentences>

INSIGHTS:
- <insight 1>
- <insight 2>
- <insight 3>"""

   The parser splits on "INSIGHTS:" and trims.

4. Add a Celery task:

   @celery_app.task(name="enrich.ai_summary", rate_limit="60/m")  # respect LLM rate limits
   def ai_summary_task(dataset_id: str): ...

5. Add a CLI command:
   `datacrawlr generate-summaries [--missing-only] [--limit 100]`

6. Cost guardrail: keep an in-memory + Redis-backed daily budget. If LLM calls > $X for the day, log and skip.

7. Tests:
   - With NoOpClient, summaries are deterministic placeholders
   - Parser handles malformed LLM responses gracefully (returns whatever it can extract)
   - Token budget guard halts further calls when exceeded

Deliverable: Real AI summaries on every dataset. Commit: "feat: AI summary enrichment via LLM"
```

---

## Phase 7 — API Layer

**Goal:** Replace every mock function the frontend uses with a real HTTP endpoint.

---

### PROMPT 7.1 — Search and detail endpoints

```
Build the public API for Datacrawlr. All endpoints under /v1.

The frontend's mock signatures (match exactly):
- searchDatasets(q, filters?) → SearchResult[]
- getDatasetBySlug(slug) → Dataset | null
- getRelatedDatasets(slug, limit?) → Dataset[]
- getTrendingDatasets(limit?) → Dataset[]
- getRecentlyUpdated(limit?) → Dataset[]

1. Create src/datacrawlr/api/schemas/dataset.py with response models:

   - DatasetResponse: matches the frontend's Dataset TypeScript type EXACTLY (camelCase via Pydantic alias_generator=to_camel)
   - SearchResultResponse: DatasetResponse + matchExplanation + matchScore
   - SearchResponse: { results: list[SearchResultResponse], total: int, facets: dict, query: str }
   - DatasetListResponse: { items: list[DatasetResponse], total: int }

   Use Pydantic v2 with model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True) so JSON output is camelCase but Python is snake_case.

2. Create src/datacrawlr/api/routers/datasets.py:

   router = APIRouter(prefix="/datasets", tags=["datasets"])

   @router.get("/{slug}", response_model=DatasetResponse)
   async def get_dataset(slug: str, session = Depends(get_session)):
       row = await DatasetRepository(session).get_by_slug(slug)
       if not row:
           raise HTTPException(404, detail="Dataset not found")
       return DatasetResponse.model_validate(row)

   @router.get("/{slug}/related", response_model=DatasetListResponse)
   async def get_related(slug: str, limit: int = 10, session = Depends(get_session)):
       repo = DatasetRepository(session)
       row = await repo.get_by_slug(slug)
       if not row:
           raise HTTPException(404)
       related = await repo.get_related(row.dataset_id, limit=limit)
       return DatasetListResponse(items=related, total=len(related))

   @router.get("/", response_model=DatasetListResponse)
   async def list_datasets(
       limit: int = 20,
       offset: int = 0,
       sort: str = "popular",  # "popular" | "newest" | "trending"
       session = Depends(get_session),
   ): ...

3. Create src/datacrawlr/api/routers/search.py:

   router = APIRouter(prefix="/search", tags=["search"])

   @router.get("/", response_model=SearchResponse)
   async def search(
       q: str = Query(..., min_length=1),
       modality: list[Modality] | None = Query(None),
       license_type: list[LicenseType] | None = Query(None),
       source: list[SourcePlatform] | None = Query(None),
       min_size: int | None = None,
       max_size: int | None = None,
       min_quality: float = 0,
       updated_within: str = "any",
       sort: str = "relevance",
       page: int = 1,
       page_size: int = 20,
       session = Depends(get_session),
   ):
       """
       1. Build SearchFilters from query params.
       2. Build OpenSearch query body via query_builder.
       3. Execute against OS.
       4. Hydrate hits — fetch full Dataset rows from postgres by slug.
       5. Compute matchExplanation per hit (from BM25 highlight or a templated string mentioning matched fields).
       6. Compute matchScore from _score normalized to 0-100.
       7. Return SearchResponse with results, total, and facets from OS aggs.
       """

   @router.get("/trending", response_model=DatasetListResponse)
   async def trending(limit: int = 20, session = Depends(get_session)): ...

   @router.get("/recent", response_model=DatasetListResponse)
   async def recently_updated(limit: int = 20, session = Depends(get_session)): ...

   @router.get("/suggest", response_model=list[str])
   async def suggest(q: str, limit: int = 8): ...
       """Autocomplete suggestions via OpenSearch completion suggester (or simple prefix match for MVP)."""

4. Mount both routers at /v1 in src/datacrawlr/api/main.py.

5. Add response caching for hot paths:
   - GET /v1/search/trending: cache 5 minutes (Redis)
   - GET /v1/search/recent: cache 5 minutes
   - GET /v1/datasets/{slug}: cache 60 seconds; invalidate on dataset update

   Use fastapi-cache2 or implement a small Redis-backed dependency.

6. CORS:
   - Origins from env: NEXT_PUBLIC_FRONTEND_URLS (comma-separated)
   - Default: http://localhost:3000

7. Tests in tests/api/test_search.py and tests/api/test_datasets.py:
   - Search returns expected ordering
   - Filters narrow results correctly
   - Facets are populated
   - Detail endpoint returns 404 for unknown slug
   - Related endpoint returns ordered neighbors

Deliverable: Functional search and detail API. Commit: "feat: search + dataset API endpoints"
```

---

### PROMPT 7.2 — Graph and sources endpoints

```
Build the graph and sources endpoints for Datacrawlr.

The frontend uses:
- getGraph(focusSlug?) → { nodes: GraphNode[], edges: GraphEdge[] }
- A list of source platforms surfaced in filters and the explore page

1. Add a new ORM table for explicit dataset relationships beyond just embeddings:

   class DatasetRelationshipRow(Base):
       __tablename__ = "dataset_relationships"
       id, source_dataset_id (FK), target_dataset_id (FK), kind (Enum EdgeKind), weight float (0-1), discovered_via str, discovered_at

   Generate alembic migration. Add indexes on both FK columns.

2. Populate relationships during normalization:
   - Zenodo: from related_identifiers (already partially done — finalize)
   - HuggingFace: from cardData.dataset_info or paperswithcode_id (for benchmark)
   - DOI matching: when normalizing, if dataset.doi matches an existing dataset's derived_from DOI, create a 'derived' edge
   - Citation graph: when a dataset's citation field references another known dataset's DOI, add 'cites' edge

3. Create src/datacrawlr/api/routers/graph.py:

   router = APIRouter(prefix="/graph", tags=["graph"])

   @router.get("/", response_model=GraphResponse)
   async def get_graph(
       focus: str | None = Query(None, description="Slug to center the graph on"),
       depth: int = Query(2, ge=1, le=3),
       max_nodes: int = Query(150, ge=10, le=500),
       session = Depends(get_session),
   ):
       """
       If focus is None: return top-N nodes globally (by popularity) + their direct edges.
       If focus is set: BFS from focus to depth N, capped at max_nodes nodes.

       Use a recursive CTE in postgres for efficient BFS.

       Returns:
         GraphResponse {
           nodes: [{ id, slug, label, modality, size }, ...],
           edges: [{ source, target, kind, weight }, ...]
         }
       """

   class GraphNode(BaseModel):
       id: str
       slug: str
       label: str
       modality: Modality
       size: int  # mapped from popularity_score 0-100 to a display size

   class GraphEdge(BaseModel):
       source: str
       target: str
       kind: EdgeKind
       weight: float

4. Create src/datacrawlr/api/routers/sources.py:

   router = APIRouter(prefix="/sources", tags=["sources"])

   @router.get("/", response_model=list[SourceResponse])
   async def list_sources(session = Depends(get_session)):
       """Return all active sources with stats (total datasets indexed, last update)."""

   @router.get("/{platform}/health", response_model=SourceHealthResponse)
   async def source_health(platform: str): ...

5. Add a /v1/stats endpoint for the frontend's hero strip (147K+ datasets indexed, 23 sources, 4.2M relations, etc):

   @router.get("/v1/stats")
   async def public_stats(session = Depends(get_session)):
       return {
           "total_datasets": ...,
           "total_sources": ...,
           "total_relationships": ...,
           "last_updated_at": ...,
       }

6. Tests:
   - Graph BFS respects depth
   - Graph is capped at max_nodes
   - Sources endpoint returns expected platforms

Deliverable: Graph and sources endpoints. Commit: "feat: graph + sources API endpoints"
```

---

### PROMPT 7.3 — Admin endpoints + API key auth (optional for MVP)

```
Add admin endpoints for the Datacrawlr operator (you) to manage the system.

1. Create src/datacrawlr/api/routers/admin.py:

   router = APIRouter(prefix="/admin", tags=["admin"], dependencies=[Depends(require_admin_key)])

   @router.post("/sources/{platform}/crawl")
   async def trigger_crawl(platform: SourcePlatform, max_batches: int = 1):
       """Manually trigger a crawl. Enqueues run_source_crawl Celery task."""

   @router.post("/datasets/{slug}/refresh")
   async def refresh_dataset(slug: str):
       """Re-fetch a single dataset from its primary source."""

   @router.post("/datasets/{slug}/reindex")
   async def reindex_dataset(slug: str): ...

   @router.post("/datasets/{slug}/regenerate-summary")
   async def regenerate_summary(slug: str): ...

   @router.post("/takedowns")
   async def create_takedown(request: TakedownRequest): ...

   @router.get("/crawl-logs", response_model=list[CrawlLogResponse])
   async def list_crawl_logs(source: str | None = None, limit: int = 50): ...

   @router.get("/system/info", response_model=SystemInfoResponse)
   async def system_info():
       """Returns DB size, OpenSearch index stats, Celery queue depth, recent error counts."""

2. Add a simple admin auth dependency:

   async def require_admin_key(x_admin_key: str = Header(...)):
       if x_admin_key != settings.ADMIN_API_KEY:
           raise HTTPException(403, "Forbidden")

   Add ADMIN_API_KEY to settings + .env.example. Generate one on first install.

3. Add OpenAPI security scheme so /docs shows the X-Admin-Key field for admin endpoints.

4. Tests in tests/api/test_admin.py:
   - 403 without admin key
   - 200 with correct key
   - Trigger-crawl actually enqueues a task

Deliverable: Operator endpoints. Commit: "feat: admin API + auth"
```

---

## Phase 8 — Frontend Integration

**Goal:** Switch the Next.js frontend from mock data to the live API.

---

### PROMPT 8.1 — Build the frontend api-client + data switch

```
Wire the Datacrawlr Next.js frontend to the backend API. This prompt runs in the FRONTEND repo (the existing datacrawlr Next.js project), not the backend.

1. Create lib/api-client.ts in the frontend repo:

   import { Dataset, SearchResult, SearchFilters, Collection } from "./types";

   const BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://localhost:8000";
   const API_BASE = `${BASE_URL}/v1`;

   async function apiFetch<T>(path: string, init?: RequestInit): Promise<T> {
       const res = await fetch(`${API_BASE}${path}`, {
           ...init,
           headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
           cache: "no-store",
       });
       if (!res.ok) {
           if (res.status === 404) return null as T;
           throw new Error(`API error ${res.status}: ${await res.text()}`);
       }
       return res.json();
   }

   export async function searchDatasets(q: string, filters?: SearchFilters): Promise<SearchResult[]> {
       const params = new URLSearchParams({ q });
       if (filters?.modality) filters.modality.forEach(m => params.append("modality", m));
       if (filters?.license) filters.license.forEach(l => params.append("license_type", l));
       if (filters?.source) filters.source.forEach(s => params.append("source", s));
       if (filters?.minSize !== undefined) params.set("min_size", String(filters.minSize));
       if (filters?.maxSize !== undefined) params.set("max_size", String(filters.maxSize));
       if (filters?.minQuality !== undefined) params.set("min_quality", String(filters.minQuality));
       if (filters?.updatedWithin) params.set("updated_within", filters.updatedWithin);

       const data = await apiFetch<{ results: SearchResult[]; total: number; facets: any }>(`/search?${params}`);
       return data?.results ?? [];
   }

   export async function getDatasetBySlug(slug: string): Promise<Dataset | null> {
       return apiFetch<Dataset | null>(`/datasets/${slug}`);
   }

   export async function getRelatedDatasets(slug: string, limit = 10): Promise<Dataset[]> {
       const data = await apiFetch<{ items: Dataset[] }>(`/datasets/${slug}/related?limit=${limit}`);
       return data?.items ?? [];
   }

   export async function getGraph(focusSlug?: string): Promise<{ nodes: GraphNode[]; edges: GraphEdge[] }> {
       const params = new URLSearchParams();
       if (focusSlug) params.set("focus", focusSlug);
       params.set("max_nodes", "150");
       return apiFetch(`/graph?${params}`);
   }

   export async function getTrendingDatasets(limit = 8): Promise<Dataset[]> {
       const data = await apiFetch<{ items: Dataset[] }>(`/search/trending?limit=${limit}`);
       return data?.items ?? [];
   }

   export async function getRecentlyUpdated(limit = 6): Promise<Dataset[]> {
       const data = await apiFetch<{ items: Dataset[] }>(`/search/recent?limit=${limit}`);
       return data?.items ?? [];
   }

   export async function getStats(): Promise<{ totalDatasets: number; totalSources: number; totalRelationships: number; lastUpdatedAt: string }> {
       return apiFetch(`/stats`);
   }

2. Create lib/data.ts as the swap layer:

   import * as mock from "./mock-data";
   import * as api from "./api-client";

   const useMock = process.env.NEXT_PUBLIC_USE_MOCK_DATA === "true";

   export const searchDatasets = useMock ? mock.searchDatasets : api.searchDatasets;
   export const getDatasetBySlug = useMock ? mock.getDatasetBySlug : api.getDatasetBySlug;
   export const getRelatedDatasets = useMock ? mock.getRelatedDatasets : api.getRelatedDatasets;
   export const getGraph = useMock ? mock.getGraph : api.getGraph;
   export const getTrendingDatasets = useMock ? mock.getTrendingDatasets : api.getTrendingDatasets;
   export const getRecentlyUpdated = useMock ? mock.getRecentlyUpdated : api.getRecentlyUpdated;
   export const getStats = useMock ? null : api.getStats;  // mock doesn't have this; build a fallback

3. Update every component that imports from "@/lib/mock-data" to import from "@/lib/data" instead. Search the codebase and refactor:
   - app/(marketing)/page.tsx
   - app/search/page.tsx
   - app/datasets/[slug]/page.tsx
   - app/explore/page.tsx
   - app/collections/[slug]/page.tsx (if Phase 11.2 was completed)

   Important: components calling these are now potentially async + I/O bound. Server Components handle this naturally with `await`. Client components must use a data-fetching hook or pre-fetch in the parent server component and pass props.

4. Update the hero stats strip on the homepage to call getStats() (server-side) and display real numbers, falling back to "—" if the API call fails.

5. Add error boundaries around each top-level route's async data fetches:
   - If API fails → show ErrorState with retry button (links back to /).
   - If a specific dataset 404s → call notFound() (already wired).

6. Update .env.example in the frontend:
   ```
   NEXT_PUBLIC_API_BASE_URL=http://localhost:8000
   NEXT_PUBLIC_USE_MOCK_DATA=false
   NEXT_PUBLIC_SITE_URL=http://localhost:3000
   ```

7. Update CORS on the backend to include the frontend's URL.

8. Smoke test the full integration:
   - Backend: `make up && make migrate && datacrawlr seed-sources && datacrawlr crawl huggingface --max-batches 2`
   - Wait for normalization + enrichment to complete (watch Flower at :5555)
   - Frontend: `pnpm dev`
   - Open http://localhost:3000 — homepage should show real datasets
   - Click into a dataset — detail page should render
   - Try search — results should appear
   - Open /explore — graph should populate (will be sparse at first)

Deliverable: Frontend serves real data from the backend. Commit (in frontend repo): "feat: wire frontend to live backend API"
```

---

### PROMPT 8.2 — Production fetch optimizations + ISR

```
Optimize how the frontend fetches data from the backend in production.

1. Convert dataset detail pages to use Incremental Static Regeneration (ISR):

   In app/datasets/[slug]/page.tsx:

   export const revalidate = 3600;  // Revalidate hourly

   export async function generateStaticParams() {
       // Pre-render the top 1000 most popular datasets at build time.
       const trending = await getTrendingDatasets(1000);
       return trending.map(d => ({ slug: d.slug }));
   }

   For datasets not pre-rendered, Next.js will render on-demand and cache for `revalidate` seconds.

2. Use React's cache() / Next's data cache for shared fetches within a single request:

   import { cache } from "react";

   export const getDatasetBySlug = cache(async (slug: string) => {
       return apiFetch<Dataset | null>(`/datasets/${slug}`);
   });

3. Add `next: { revalidate: N }` to fetch() calls based on data freshness needs:
   - Search results: revalidate 60 (results change as new datasets are added)
   - Trending: revalidate 300
   - Stats: revalidate 600

4. Add streaming for the search page using React Suspense:
   - The AI synthesis card and the result list can resolve independently.
   - Wrap each in <Suspense fallback={<Skeleton />}>.
   - Search results stream in as the API responds.

5. Add a loading.tsx at every async route that doesn't already have one. (Most are already in place from frontend Phase 9.)

6. Error handling:
   - Add app/datasets/[slug]/error.tsx that catches API errors specifically and shows a "We couldn't load this dataset" state with a retry button.

7. Performance check:
   - Run `pnpm build` and check the build output — note which routes are static vs dynamic.
   - Verify the Next.js cache is being hit (check headers for x-nextjs-cache).
   - Run Lighthouse on the production build.

Deliverable: Production-ready data fetching. Commit (frontend): "perf: ISR + React cache for backend integration"
```

---

## Phase 9 — More Connectors

These can be built in parallel by Claude Code in any order. Each is independent.

---

### PROMPT 9.1 — Kaggle connector

```
Build the Kaggle Datasets connector.

API reference: https://www.kaggle.com/docs/api
- Auth required: Kaggle API token (KAGGLE_USERNAME + KAGGLE_KEY)
- List datasets: GET https://www.kaggle.com/api/v1/datasets/list?page=N&pageSize=20&sortBy=hottest
- Single dataset: GET https://www.kaggle.com/api/v1/datasets/view/{owner}/{slug}
- Rate limit: respectful; 1-2 rps recommended

1. Create src/datacrawlr/connectors/kaggle.py:
   - KaggleConnector(BaseConnector) with requires_auth = True
   - HTTP basic auth using KAGGLE_USERNAME:KAGGLE_KEY
   - Pagination by page number
   - Cursor: page number int

2. Create src/datacrawlr/normalization/adapters/kaggle.py:
   - title → name
   - subtitle → description
   - description → long_description
   - ownerName → creators[0].name
   - licenseName → license
   - tags → tags
   - totalBytes → size_bytes
   - currentVersionNumber → version
   - lastUpdated → updated_at
   - voteCount, downloadCount, viewCount → contributions to popularity_score
   - URL: f"https://www.kaggle.com/datasets/{ref}"
   - slug: f"kaggle-{owner}-{slug}"
   - access_type = PUBLIC (gated kaggle datasets are skipped for now — requires_auth_to_view = True → access_type = REQUIRES_AUTH)

3. Skip datasets behind competitions or with license = "unknown" + ownerName == private. Log skips.

4. Add to seed_sources.py with refresh cadence 6 hours, rate 1.0 rps.

5. Tests + smoke test as before.

Deliverable: Kaggle datasets indexed. Commit: "feat: Kaggle connector"
```

---

### PROMPT 9.2 — Generic CKAN connector

```
Build a single reusable CKAN connector that handles data.gov, EU open data portal, and hundreds of municipal CKAN portals.

CKAN API reference: https://docs.ckan.org/en/latest/api/
- List packages: GET {base_url}/api/3/action/package_list (returns ID list)
- Or paginated search: GET {base_url}/api/3/action/package_search?rows=100&start=N
- Single package: GET {base_url}/api/3/action/package_show?id={id}
- All public, no auth.

1. Create src/datacrawlr/connectors/ckan.py:

   class CKANConnector(BaseConnector):
       source_platform = SourcePlatform.CKAN
       requires_auth = False
       default_rate_limit_rps = 2.0

       def __init__(self, http, rate_limiter, *, base_url: str, portal_name: str):
           """A CKAN connector is parametrized by base_url — one Python class, many portal instances."""
           self.base_url = base_url
           self.portal_name = portal_name
           super().__init__(http, rate_limiter)

       async def fetch_batch(self, ctx, batch_size=100):
           """Use package_search for pagination."""

   The connector is instantiated per-source from the source row's config.base_url.

2. Update the connector registry to support source-config-driven instantiation:
   - Sources of platform=CKAN have config.base_url
   - registry.get_connector(SourcePlatform.CKAN, source_config) returns CKANConnector(base_url=source_config.base_url, portal_name=source_config.portal_name)

3. Create src/datacrawlr/normalization/adapters/ckan.py:
   - title → name
   - notes → long_description (often markdown — preserve)
   - tags[].name → tags
   - groups[].title → domain
   - resources[] → file_formats (resource.format), num_files = len(resources), download_url from first resource
   - license_id → license
   - organization.title → organization
   - metadata_created → created_at
   - metadata_modified → updated_at
   - extras[] (geographic_coverage, frequency, etc) → various fields
   - source_url = f"{base_url}/dataset/{name}"
   - slug = f"ckan-{portal_name}-{id}"

4. Seed multiple CKAN portals:

   {"name": "data.gov (US)", "platform": SourcePlatform.CKAN, "config": {"base_url": "https://catalog.data.gov", "portal_name": "data-gov"}},
   {"name": "EU Open Data Portal", "platform": SourcePlatform.CKAN, "config": {"base_url": "https://data.europa.eu/data", "portal_name": "europa"}},
   {"name": "data.gov.uk", "platform": SourcePlatform.CKAN, "config": {"base_url": "https://data.gov.uk", "portal_name": "data-gov-uk"}},
   {"name": "Open Data Canada", "platform": SourcePlatform.CKAN, "config": {"base_url": "https://open.canada.ca/data/en", "portal_name": "canada"}},
   {"name": "data.gov.au", "platform": SourcePlatform.CKAN, "config": {"base_url": "https://data.gov.au", "portal_name": "data-gov-au"}}

   Cadence 24 hours each, rate 1.0 rps.

5. Tests + smoke test.

Deliverable: One connector class, hundreds of portals. Commit: "feat: generic CKAN connector for data.gov + EU + UK + more"
```

---

### PROMPT 9.3 — Figshare and Dataverse connectors

```
Build figshare and Harvard Dataverse connectors.

## Figshare

API: https://docs.figshare.com/
- List articles: GET https://api.figshare.com/v2/articles?item_type=3&page=N&page_size=100 (item_type=3 = dataset)
- Single article: GET https://api.figshare.com/v2/articles/{id}
- No auth required for public articles.

1. Create src/datacrawlr/connectors/figshare.py with FigshareConnector.
2. Create src/datacrawlr/normalization/adapters/figshare.py:
   - title → name
   - description → long_description (HTML — strip)
   - authors[].full_name → creators
   - license.value → license
   - tags → tags
   - categories[].title → domain
   - files[] → num_files, size_bytes, file_formats
   - doi → doi
   - source_url = url
   - slug = f"figshare-{id}"

## Harvard Dataverse

API: https://guides.dataverse.org/en/latest/api/
- Search datasets: GET https://dataverse.harvard.edu/api/search?q=*&type=dataset&per_page=100&start=N
- Single dataset: GET https://dataverse.harvard.edu/api/datasets/{id}
- Public, no auth.

3. Create src/datacrawlr/connectors/dataverse.py — DataverseConnector parametrized by base_url so it works for any Dataverse instance.

4. Create the adapter:
   - name → name
   - description → long_description
   - authors → creators
   - keywords → tags
   - subjects → domain
   - publicationDate → created_at
   - global_id (DOI) → doi

5. Seed sources for both, with appropriate cadences.

6. Tests + smoke tests.

Deliverable: Two more high-quality academic data sources. Commit: "feat: figshare + Harvard Dataverse connectors"
```

---

### PROMPT 9.4 — GitHub dataset discovery connector

```
Build a GitHub connector that discovers repos that ARE datasets or CONTAIN dataset metadata.

This is heuristic — confidence is lower per item than HF/Zenodo. But the long tail is large.

API reference: https://docs.github.com/en/rest
- Search repos: GET https://api.github.com/search/repositories?q=topic:dataset&sort=stars&per_page=100&page=N
- Repo contents: GET https://api.github.com/repos/{owner}/{repo}/contents/README.md
- Auth: GITHUB_TOKEN (recommended for higher rate limits — 30 vs 60/hr unauth)

1. Create src/datacrawlr/connectors/github.py:

   class GitHubConnector(BaseConnector):
       requires_auth = False  # works without token, slower
       SEARCH_QUERIES = [
           "topic:dataset",
           "topic:datasets",
           "topic:machine-learning-dataset",
           "topic:nlp-dataset",
           "topic:computer-vision-dataset",
           "in:readme \"This dataset\"",
       ]

       async def fetch_batch(self, ctx, batch_size=100):
           """Cycle through SEARCH_QUERIES, paginate each, collect repos.
           For each repo:
             - Fetch README.md (best-effort).
             - Extract dataset-relevant content via regex (links to data, sample tables, schema mentions).
             - Build RawDataset with the GH repo metadata + extracted README hints.
           """

2. Create src/datacrawlr/normalization/adapters/github.py:

   - full_name → name (use repo full name)
   - description → description
   - README excerpt → long_description (first 5KB of cleaned markdown)
   - license.spdx_id → license
   - topics → tags
   - owner.login → creators[0].name
   - stargazers_count → contributes to popularity_score
   - pushed_at → updated_at
   - source_url = html_url
   - slug = f"github-{owner}-{repo}".lower()

   Modality detection: heuristic from README + topics. If unclear, flag as OTHER and reduce quality_score (we want HF to win on dedup later).

3. Confidence flag: GitHub-discovered datasets get an additional metadata_quality penalty unless they have a CITATION.cff file or arXiv link in the README — these signal a serious dataset release. Implement a `verified` boolean.

4. Seed the source with cadence 12 hours, rate 0.3 rps (GitHub is strict).

5. Tests + smoke test (use a small batch — GitHub rate limits are real).

Deliverable: GitHub long-tail discovery. Commit: "feat: GitHub dataset discovery connector"
```

---

## Phase 10 — Continuous Discovery Engine

**Goal:** Discover datasets we don't know about — by following DOIs, schema.org markup, paper citations, and sitemaps.

---

### PROMPT 10.1 — Schema.org / JSON-LD dataset discovery

```
Build a discovery engine that finds Dataset markup on the open web.

Background: schema.org/Dataset is a structured metadata vocabulary used by thousands of sites (research labs, government portals, news organizations). Google Dataset Search uses this exclusively.

1. Create src/datacrawlr/connectors/schema_org.py:

   This connector takes a *seed list of URLs* (sites known to publish dataset markup). For each URL:
     - Fetch the page (respect robots.txt!)
     - Parse JSON-LD blocks via beautifulsoup4 + extruct (`uv pip install extruct`)
     - Filter to @type == "Dataset" or "DataCatalog" → "dataset"
     - Build RawDataset

   Sources of seed URLs:
     - Sitemaps of known dataset publishers (use the `sitemap-parser` library)
     - DOI-resolver target URLs from Zenodo/figshare datasets
     - GitHub README outbound links to papers/landing pages

2. Create src/datacrawlr/discovery/sitemap_walker.py:

   class SitemapWalker:
       async def walk(self, sitemap_url: str) -> AsyncIterator[str]:
           """Yield URLs from a sitemap, recursing into sitemap indexes."""

3. Create src/datacrawlr/normalization/adapters/schema_org.py:
   The schema.org Dataset spec is well-defined:
     - name → name
     - description → description
     - creator/author → creators
     - license → license
     - keywords → tags
     - datePublished → created_at
     - dateModified → updated_at
     - distribution → file_formats + download_url
     - identifier (DOI) → doi
     - includedInDataCatalog → organization
     - measurementTechnique, variableMeasured → schema hints

   slug = f"schemaorg-{hash_url(source_url)[:16]}"

4. STRICT robots.txt enforcement for this connector. Every fetch goes through RobotsCache.can_fetch.

5. Add the connector to the registry with a special config: it doesn't have a single base URL — it's parametrized by a list of seed sitemaps in source.config.seed_sitemaps.

6. Seed 5-10 known datasets-rich sitemaps:
   - https://catalog.data.gov/sitemap.xml (covered by CKAN — skip duplicates)
   - https://datasetsearch.research.google.com/sitemap.xml (no — Google's own page, skip)
   - https://datacommons.org/sitemap.xml
   - Various academic lab portals

   Start small.

7. Heavy dedup: schema.org markup often comes from the same dataset already indexed via API. Run dedup carefully and prefer API source as primary.

8. Tests + smoke test on a small fixture.

Deliverable: Schema.org discovery in service of the long tail. Commit: "feat: schema.org JSON-LD dataset discovery"
```

---

### PROMPT 10.2 — DOI graph traversal + paper extraction

```
Use DOI relationships to discover datasets adjacent to ones we already index.

1. Create src/datacrawlr/discovery/doi_resolver.py:

   class DOIResolver:
       """Resolve DOI to source-platform-specific records when possible."""
       async def resolve(self, doi: str) -> RawDataset | None:
           """
           1. doi.org/{doi} → follow redirect to landing page URL.
           2. If URL is on Zenodo / figshare / Dataverse / Datacite → use the corresponding connector to fetch metadata.
           3. Else: fetch the landing page and try schema.org extraction.
           """

2. Create src/datacrawlr/discovery/citation_graph.py:

   For every dataset in our DB that has citations, citations.doi or related_identifiers references DOIs of OTHER datasets. Walk this graph:

   @celery_app.task(name="discover.expand_citation_graph")
   def expand_citation_graph_task(seed_dataset_id: str | None = None, depth: int = 2):
       """
       From a seed dataset (or all datasets if None), follow DOI references.
       For each unseen DOI:
         - Resolve via DOIResolver
         - If a RawDataset is returned, normalize + persist + enqueue enrichment
         - Add a 'cites' edge between the seed and the new dataset

       Cap at depth N hops and total expansions per run.
       """

3. Create src/datacrawlr/discovery/paper_extractor.py:

   For arXiv / OpenAlex / Semantic Scholar API integration:
   - GET https://api.semanticscholar.org/graph/v1/paper/{paperId}/references — returns referenced works
   - Filter references where externalIds.DOI is set and is a Datacite DOI (datacite DOIs are usually datasets)
   - Yield candidate DOIs to expand_citation_graph_task

4. Schedule the citation graph expansion task to run weekly:

   celery_app.conf.beat_schedule["citation-graph-expand"] = {
       "task": "discover.expand_citation_graph",
       "schedule": crontab(day_of_week=0, hour=2),  # Sunday 2am
       "kwargs": {"seed_dataset_id": None, "depth": 1},
   }

5. Add a CLI:
   `datacrawlr discover --doi 10.5281/zenodo.1234 --depth 2`

6. Tests with mocked DOI resolution.

Deliverable: A discovery engine that finds new datasets without us seeding them. Commit: "feat: DOI graph + citation-driven discovery"
```

---

## Phase 11 — Compliance, Governance, Observability

---

### PROMPT 11.1 — Takedown workflow + license violation detection

```
Build the compliance backbone for Datacrawlr.

1. Build the takedown workflow:

   class TakedownRequest(BaseModel):
       dataset_id: str | None
       slug: str | None
       requester_email: EmailStr
       requester_name: str
       reason: str  # 'copyright' | 'license_violation' | 'incorrect_metadata' | 'other'
       details: str
       evidence_url: str | None

   POST /v1/takedowns (public endpoint, rate-limited):
   - Stores a TakedownRow with status="pending"
   - Sends an email to the operator (use a transactional email service, or just log for MVP)

   Admin endpoint:
   POST /v1/admin/takedowns/{id}/approve
   - Marks dataset.access_type = RESTRICTED, sets a tombstone flag
   - Removes from OpenSearch index (datasets with access_type=RESTRICTED are excluded from public search)
   - Keeps the row in postgres for audit
   - Sets status="resolved"

   POST /v1/admin/takedowns/{id}/reject
   - Marks rejected, with notes

2. Build license violation detection:

   - Background task that scans datasets weekly
   - Checks if dataset.license_intelligence.risk_level == "high" and dataset.access_type == "PUBLIC" → flag for review
   - Operator sees these in /v1/admin/license-flags

3. Add a public /v1/transparency endpoint:
   - Returns aggregate transparency stats: total takedowns processed, datasets removed (count, no PII), top reasons.

4. Tests:
   - Takedown flow end-to-end
   - Removed dataset is not in search results

Deliverable: Compliance workflow. Commit: "feat: takedown workflow + license violation detection"
```

---

### PROMPT 11.2 — Observability (metrics, tracing, dashboards)

```
Add observability to Datacrawlr.

1. Add Prometheus metrics:

   - Install prometheus-client + starlette-prometheus
   - Expose /metrics endpoint on the API
   - Expose Celery worker metrics via celery-prometheus-exporter

   Custom metrics to track:
   - datacrawlr_datasets_total (gauge)
   - datacrawlr_crawl_runs_total{source, status} (counter)
   - datacrawlr_crawl_duration_seconds{source} (histogram)
   - datacrawlr_normalization_errors_total{source, error_kind} (counter)
   - datacrawlr_enrichment_errors_total{enricher} (counter)
   - datacrawlr_search_requests_total (counter)
   - datacrawlr_search_latency_seconds (histogram)
   - datacrawlr_llm_tokens_total{model} (counter, for cost tracking)

2. Add structlog → JSON logs in production. Standardize keys: timestamp, level, logger, source, dataset_id, request_id.

3. Add a docker-compose service for local Prometheus + Grafana:

   - prometheus: prom/prometheus, scrape config in prometheus.yml targeting api:8000/metrics
   - grafana: grafana/grafana, port 3001, with a pre-provisioned datasource (Prometheus) and 1 starter dashboard JSON in grafana/provisioning/

4. Pre-build a starter Grafana dashboard JSON with panels:
   - Total datasets indexed (stat)
   - Datasets by source (pie)
   - Crawl success rate over time (graph)
   - p95 search latency (graph)
   - Celery queue depth (graph)
   - LLM tokens used today (stat with cost estimate)

5. Add a /admin/system/metrics endpoint that exposes a summary in JSON for the operator's eyes (subset of Prometheus data).

6. Add tracing optionally with OpenTelemetry — instrument FastAPI + httpx + SQLAlchemy. Export to Jaeger (docker-compose service) for local. Skip if it bloats the stack.

Deliverable: Local Grafana at :3001 with live system health. Commit: "feat: observability — Prometheus + Grafana"
```

---

### PROMPT 11.3 — Source health monitoring + alerting

```
Monitor connector health and surface failures.

1. Update SourceRow with a `status` field: 'active' | 'degraded' | 'failing' | 'paused'.

2. Health update logic in run_source_crawl:
   - After 3 consecutive failures → status='failing', stop scheduling
   - After 1 failure followed by success → status='degraded' for 24h then back to 'active'
   - Manual reset via admin endpoint

3. Add a /v1/admin/sources/health endpoint that lists source status + last 5 crawl logs.

4. Add a connector unit test framework:

   class ConnectorContractTest:
       """Parametrized contract tests every connector must pass."""
       - Connector instantiates without error
       - health_check() returns True
       - fetch_batch returns at least 1 RawDataset (against a recorded fixture)
       - fetch_one returns expected shape
       - Adapter produces a Dataset with required fields filled

   Run all connectors through this in CI.

5. Add admin email alerts (or webhook to a Slack/Discord channel) for status changes:
   - On status transition active → degraded → failing
   - Send to settings.OPS_WEBHOOK_URL if configured
   - Include the last 3 errors

6. Add an /admin/dashboard route that serves a simple HTML status page (server-rendered, no JS) with system summary — useful for on-call without needing Grafana.

Deliverable: Operator visibility into connector health. Commit: "feat: source health monitoring + alerting"
```

---

## Phase 12 — Deployment

---

### PROMPT 12.1 — Production Docker setup + Caddy reverse proxy

```
Prepare Datacrawlr for production deployment on a single VPS.

1. Create docker-compose.prod.yml as an override:
   - Remove the dev volume mounts (./src:/app/src)
   - Use specific image tags (no :latest)
   - Add resource limits (mem_limit, cpus)
   - Add restart: unless-stopped
   - Postgres: increase shared_buffers, work_mem; persistent volume on host
   - OpenSearch: bootstrap.memory_lock=true, increase heap to 2g (-Xms2g -Xmx2g), persistent volume
   - Redis: appendonly yes for durability
   - Add a Caddy service for TLS + reverse proxy

2. Create Caddyfile:

   api.datacrawlr.com {
       reverse_proxy api:8000
       encode gzip
       header {
           Strict-Transport-Security "max-age=31536000; includeSubDomains; preload"
           X-Content-Type-Options "nosniff"
           Referrer-Policy "strict-origin-when-cross-origin"
       }
   }

   grafana.datacrawlr.com {
       reverse_proxy grafana:3000
       basic_auth {
           admin <bcrypt-hash>
       }
   }

3. Create scripts/deploy.sh:
   - Pulls latest images / rebuilds local
   - Runs alembic upgrade head
   - Restarts services with zero-downtime where possible
   - Health-checks the API
   - Rolls back on failure

4. Create a backup script scripts/backup.sh:
   - pg_dump postgres → /backups/datacrawlr-$(date).sql.gz
   - Snapshot OpenSearch indices via API
   - Rotate keeping last 7 daily + 4 weekly

   Run via cron on the host: `0 3 * * * /path/to/backup.sh`

5. Add a README section "Deployment":
   - VPS sizing recommendation: 4 vCPU / 8 GB RAM minimum (OpenSearch is the heavy one). Consider Hetzner CX22 for ~€5/mo if testing, CX32 for serious.
   - DNS setup
   - Initial SSH-hardening
   - Caddy auto-TLS just works
   - First-run: clone, .env setup, docker compose up -d, alembic upgrade, seed sources

6. Frontend deploys independently to Vercel. The frontend's NEXT_PUBLIC_API_BASE_URL points to https://api.datacrawlr.com.

Deliverable: A production-ready deployment recipe. Commit: "chore: production docker compose + Caddy + backup scripts"
```

---

### PROMPT 12.2 — CI/CD with GitHub Actions

```
Add CI/CD for Datacrawlr backend.

1. Create .github/workflows/ci.yml:
   - Triggers on push and PR
   - Jobs:
     a. lint: ruff check + ruff format --check + mypy
     b. test: spin up postgres + redis services, run pytest with coverage, upload coverage to codecov
     c. build: build Docker image, push to ghcr.io/<your-org>/datacrawlr-backend:sha-{commit} and :latest

2. Create .github/workflows/deploy.yml:
   - Trigger: manual workflow_dispatch (you choose when to deploy)
   - Steps:
     - SSH to the VPS using a deploy key (from GH secrets)
     - Pull the new image
     - Run alembic migrate
     - Rolling restart of api + worker
     - Health-check after deploy
     - On failure: rollback to previous image tag

3. Add pre-commit hooks (.pre-commit-config.yaml):
   - ruff format
   - ruff check --fix
   - mypy on staged files
   - check for committed secrets (use detect-secrets)

4. Document deployment runbook in DEPLOYMENT.md:
   - First-time deploy
   - Day-2: how to deploy a new version
   - Incident response: how to rollback, how to pause a misbehaving connector
   - Disaster recovery: restore from backup

Deliverable: A repeatable deploy. Commit: "ci: GitHub Actions for lint, test, build, deploy"
```

---

# Reference — Connector Interface Spec

Every connector MUST:

1. **Subclass `BaseConnector`** in `src/datacrawlr/connectors/`.
2. **Set class attributes:** `source_platform`, `source_name`, `requires_auth`, `default_rate_limit_rps`.
3. **Implement `fetch_batch(ctx, batch_size)`** returning `ConnectorResult`.
4. **Implement `fetch_one(source_native_id)`** returning `RawDataset | None`.
5. **Have a corresponding adapter** in `src/datacrawlr/normalization/adapters/` that subclasses `BaseAdapter` and implements `adapt(raw) -> Dataset`.
6. **Use the official API** of the source; never scrape behind login or paywall.
7. **Respect rate limits** via the injected RateLimiter.
8. **Respect robots.txt** (only relevant for non-API sources like schema.org discovery).
9. **Pass contract tests** (Phase 11.3).
10. **Be registered** in seed_sources.py with a refresh cadence and config.

---

# Operating Notes

**Pacing.** One prompt per Claude Code session. Each one produces 5-15 files; review and commit before moving on.

**Testing real data.** After Phase 4, the system pulls real metadata. Be careful with rate limits — Kaggle, GitHub, and Zenodo will throttle you. The `--max-batches` flag is your friend during dev.

**Cost guardrails.** Phase 6.3 uses an LLM. Set `LLM_PROVIDER=none` until you're ready to spend money. The NoOp client returns deterministic placeholder summaries that are good enough for testing.

**Storage growth.** OpenSearch + pgvector + Postgres together will consume real disk. Estimate ~5 KB metadata + 1.5 KB embedding per dataset = ~6.5 KB/dataset. 100K datasets = ~650 MB. 1M = ~6.5 GB. Plan accordingly.

**Total estimated effort.** 50-80 hours of Claude Code time spread over 4-6 weeks for the full backend. The MVP (Phases 0-8) is 25-35 hours.

**Frontend cutover.** Don't flip `NEXT_PUBLIC_USE_MOCK_DATA=false` in production until you've crawled at least 5,000 datasets. An empty database makes the homepage look broken.

**Order of cuts if you run out of time.** Build through Phase 8 (frontend integration) at minimum. Then 9.1 (Kaggle) and 9.2 (CKAN) for breadth. Phase 10 (discovery) and Phase 11 (compliance) can wait until you have users.

You're building the metadata layer for ML's open data ecosystem. Build it like it'll be cited by the people whose datasets you index.
