# Datacrawlr backend — common dev commands.
#
# Run from this directory (apps/api/). The compose project name is set in
# docker-compose.yml so service names stay consistent across machines.

SHELL := /bin/bash

COMPOSE ?= docker compose
SERVICE ?= api

.PHONY: help up down restart logs ps build pull \
        migrate revision shell psql redis-cli \
        test lint format typecheck \
        clean nuke

help: ## Show this help.
	@awk 'BEGIN {FS = ":.*##"; printf "Targets:\n"} /^[a-zA-Z_-]+:.*##/ { printf "  \033[36m%-12s\033[0m %s\n", $$1, $$2 }' $(MAKEFILE_LIST)

# ---------------------------------------------------------------------------
# Stack lifecycle
# ---------------------------------------------------------------------------

up: ## Start the full stack in the background.
	$(COMPOSE) up -d

down: ## Stop the stack (keeps volumes).
	$(COMPOSE) down

restart: ## Restart all services.
	$(COMPOSE) restart

logs: ## Tail logs for api + worker + beat.
	$(COMPOSE) logs -f api worker beat

ps: ## Show running services.
	$(COMPOSE) ps

build: ## Rebuild the api image.
	$(COMPOSE) build api worker beat

pull: ## Pull infra images (postgres, redis, opensearch...).
	$(COMPOSE) pull postgres redis opensearch opensearch-dashboards flower

# ---------------------------------------------------------------------------
# Database
# ---------------------------------------------------------------------------

migrate: ## Apply Alembic migrations to head.
	$(COMPOSE) exec $(SERVICE) alembic upgrade head

revision: ## Generate a new autogenerate revision: `make revision m="add foo"`.
	$(COMPOSE) exec $(SERVICE) alembic revision --autogenerate -m "$(m)"

psql: ## Open a psql shell against the local postgres.
	$(COMPOSE) exec postgres psql -U datacrawlr datacrawlr

redis-cli: ## Open a redis-cli shell.
	$(COMPOSE) exec redis redis-cli

# ---------------------------------------------------------------------------
# Container shells
# ---------------------------------------------------------------------------

shell: ## Bash shell inside the api container.
	$(COMPOSE) exec $(SERVICE) bash

# ---------------------------------------------------------------------------
# Tests + quality gates
# ---------------------------------------------------------------------------

test: ## Run the test suite inside the api container.
	$(COMPOSE) exec $(SERVICE) pytest -v

# ---------------------------------------------------------------------------
# Operations
# ---------------------------------------------------------------------------

crawl: ## Run a one-off crawl: `make crawl s=<source-name> [n=<max-batches>]`
	@if [ -z "$(s)" ]; then echo "usage: make crawl s=<source-name> [n=<max-batches>]"; exit 1; fi
	$(COMPOSE) exec $(SERVICE) python -m datacrawlr.cli crawl $(s) $(if $(n),--max-batches $(n),)

sources: ## List configured sources and which connectors are wired up.
	$(COMPOSE) exec $(SERVICE) python -m datacrawlr.cli list-sources

api-health: ## Print backend dependency health from inside the container.
	$(COMPOSE) exec $(SERVICE) python -m datacrawlr.cli health

api-stats: ## Print dataset and source aggregates.
	$(COMPOSE) exec $(SERVICE) python -m datacrawlr.cli stats

lint: ## ruff check + ruff format --check + mypy (host venv).
	uv run --no-sync ruff check src tests
	uv run --no-sync ruff format --check src tests
	uv run --no-sync mypy src

format: ## Auto-format and apply ruff fixes.
	uv run --no-sync ruff format src tests
	uv run --no-sync ruff check --fix src tests

typecheck: ## Run mypy only.
	uv run --no-sync mypy src

# ---------------------------------------------------------------------------
# Cleanup
# ---------------------------------------------------------------------------

clean: ## Stop services and remove containers (keeps volumes).
	$(COMPOSE) down --remove-orphans

nuke: ## Stop services AND remove volumes (drops all local data).
	$(COMPOSE) down -v --remove-orphans
