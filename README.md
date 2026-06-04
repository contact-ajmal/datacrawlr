# 🌌 Datacrawlr — The Dataset and Model Intelligence Layer

Datacrawlr is a metadata indexing and discovery platform that maps datasets and machine learning models from across the open ML ecosystem into a unified catalog. It harvests metadata from Hugging Face, OpenML, Zenodo, Kaggle, CKAN portals, and academic registries to build a searchable knowledge graph connecting training data to model weights.

---

## ⚖️ Load-Bearing Principle: Metadata Only

Datacrawlr operates under a strict legal and compliance contract: **we index metadata only**.
* **No mirroring:** We never cache, replicate, or host dataset payloads.
* **No scraping behind walls:** All connectors target official, documented public APIs.
* **Full attribution:** Every dataset links directly back to its original repository and creators.
* **Robots.txt & limits:** Connectors respect rate-limiting headers, robots.txt rules, and ETags.

---

## 🛠️ System Architecture

Datacrawlr is organized as a modular, event-driven ingestion pipeline feeding a unified query surface:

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

* **Ingestion (Celery + Redis):** Scheduled background harvesting workers that parse dataset specifications.
* **Storage (PostgreSQL + pgvector):** Relational metadata store supporting high-performance cosine similarity searches.
* **Search Engine (OpenSearch):** Document index configured for stemmed, multi-match text searches and filtered aggregation facets.
* **Backend (FastAPI):** High-performance, async Python API service versioned at `/v1/`.
* **Frontend (Next.js 15):** React dashboard with Tailwind CSS v4 and Framer Motion transitions.

---

## 📂 Repository Structure

The codebase is structured as a monorepo containing both the api backend and the user interface dashboard:

```
datacrawlr/
├── apps/
│   ├── api/                     # Python FastAPI Backend
│   │   ├── src/datacrawlr/      # Ingest pipelines, normalizers, search, and routers
│   │   ├── alembic/             # PostgreSQL database migrations
│   │   ├── Dockerfile           # Multi-stage production build script
│   │   └── pyproject.toml       # Python package requirements (managed with uv)
│   └── web/                     # Next.js 15 Client Frontend
│       ├── app/                 # Client routes, styles, and page layouts
│       ├── components/          # Reusable React components & UI blocks
│       └── lib/                 # State management (Zustand), API fetchers, and types
├── docs/                        # Deployment and system design guidelines
├── docker-compose.yml           # Local orchestration for Postgres, Redis, OpenSearch, etc.
└── Makefile                     # CLI shortcuts for infrastructure management
```

---

## 🚀 Quickstart for Local Development

### Prerequisites
* Docker Desktop or Docker Compose
* Node.js v20+ and `pnpm`
* Python 3.12+ and `uv`

### 1. Ingest & Backend Services (Docker Compose)
From the `apps/api` directory:

```bash
cd apps/api
cp .env.example .env.local       # Fill in optional Hugging Face/Kaggle tokens if desired

make up                         # Boot Postgres, Redis, OpenSearch, and Flower
make migrate                    # Apply database migrations
```

To run the API reloading server on the host:
```bash
uv venv
source .venv/bin/activate
uv pip install -e ".[dev]"
uv run uvicorn datacrawlr.api.main:app --reload
```
The API Swagger documentation will be live at http://localhost:8000/docs.

### 2. Frontend Client Dashboard
From the `apps/web` directory:

```bash
cd ../web
cp .env.example .env.local

pnpm install
pnpm dev
```
Open http://localhost:3000 to launch the application. By default, it will fall back to rich, high-fidelity mock data if the local backend API is offline.

---

## 🧪 Testing & Linting

### Backend Checks
```bash
cd apps/api
uv run ruff check .             # Lint checking
uv run mypy                     # Strict type checking
uv run pytest                   # Run test suite
```

### Frontend Checks
```bash
cd apps/web
pnpm lint                       # ESLint checks
pnpm type-check                 # TypeScript compilation checks
```
