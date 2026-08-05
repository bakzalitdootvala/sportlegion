# SportLegion — developer and operator command interface.
#
# This Makefile is the contract of commands that every contributor and every
# CI runner uses. Target names are stable; implementations may evolve.
#
# During the design-first phase, targets whose implementation depends on not-
# yet-written code print a descriptive TODO and the ROADMAP phase that will
# ship them. Once the underlying code lands, the TODO line is replaced with
# the real command. The target name does not change.
#
# Invoke `make help` to list everything with descriptions.

.DEFAULT_GOAL := help
.PHONY: help \
    install install-ci \
    up down restart logs status \
    test test-unit test-integration test-e2e test-slow coverage \
    lint fmt typecheck check \
    migrate migrate-all migrate-create migrate-rollback migrate-head \
    seed seed-catalog seed-few-shot seed-tenant-fixture \
    security-scan security-audit sbom \
    load-test-baseline load-test-stress load-test-spike load-test-soak load-test-failover \
    docs-check docs-links adr-check \
    shell-booking shell-bot shell-ai shell-payments shell-notifications shell-search shell-warehouse shell-realtime shell-marketing \
    marketing-audience-materialise marketing-experiment-analyse marketing-attribution-rebuild \
    dbt-build dbt-test dbt-docs dbt-snapshot \
    airflow-up airflow-down airflow-trigger \
    clean clean-all

# Services list — kept in one place so commands operate on all of them uniformly.
SERVICES := sportlegion_booking sportlegion_bot sportlegion_ai \
    sportlegion_payments sportlegion_notifications sportlegion_search \
    sportlegion_warehouse sportlegion_realtime sportlegion_marketing

# ---------------------------------------------------------------------------
# Help: parses target comments. Every target that should appear in `make help`
# carries a `## description` trailing comment on its recipe line.
# ---------------------------------------------------------------------------
help: ## Show this help
	@awk 'BEGIN {FS = ":.*?## "; print "Available targets:\n"} \
		/^[a-zA-Z0-9_-]+:.*?## / { printf "  \033[36m%-22s\033[0m %s\n", $$1, $$2 }' $(MAKEFILE_LIST)

# ---------------------------------------------------------------------------
# Setup
# ---------------------------------------------------------------------------
install: ## Install all dependencies including dev tooling
	uv sync --all-extras --dev
	uv run pre-commit install

install-ci: ## Install dependencies in CI mode (no pre-commit hooks)
	uv sync --all-extras --dev --frozen

# ---------------------------------------------------------------------------
# Local stack lifecycle (docker compose)
# ---------------------------------------------------------------------------
up: ## Start the local development stack
	@echo "TODO (ROADMAP Phase 1): docker compose -f ops/docker/compose.dev.yaml up -d"
	@exit 1

down: ## Stop the local stack
	@echo "TODO (ROADMAP Phase 1): docker compose -f ops/docker/compose.dev.yaml down"
	@exit 1

restart: down up ## Restart the local stack

logs: ## Follow logs from all services
	@echo "TODO (ROADMAP Phase 1): docker compose -f ops/docker/compose.dev.yaml logs -f"
	@exit 1

status: ## Show health of local stack services
	@echo "TODO (ROADMAP Phase 1): docker compose -f ops/docker/compose.dev.yaml ps"
	@exit 1

# ---------------------------------------------------------------------------
# Tests — pytest with markers per CONTRIBUTING.md §Testing standards
# ---------------------------------------------------------------------------
test: ## Run the full test suite
	uv run pytest

test-unit: ## Run only unit tests (no external deps)
	uv run pytest -m unit

test-integration: ## Run integration tests (testcontainers — Postgres, Redis)
	uv run pytest -m integration

test-e2e: ## Run end-to-end tests (full HTTP against a running stack)
	uv run pytest -m e2e

test-slow: ## Include slow tests (> 1s each)
	uv run pytest -m "slow or not slow"

coverage: ## Run tests with coverage report (fails under 80% branch coverage)
	uv run pytest --cov --cov-branch \
		--cov-report=term-missing --cov-report=xml --cov-report=html

# ---------------------------------------------------------------------------
# Code quality
# ---------------------------------------------------------------------------
lint: ## Run ruff linter
	uv run ruff check .

fmt: ## Format code with ruff
	uv run ruff format .
	uv run ruff check --fix .

typecheck: ## Run mypy strict-mode type checks across all services
	uv run mypy $(SERVICES)

check: lint typecheck test-unit ## Quick pre-commit check (lint + types + unit tests)

# ---------------------------------------------------------------------------
# Database migrations (Alembic) — see ADR-0007 migration safety policy.
# With ADR-0072 (database-per-service), each service has its own alembic tree.
# `make migrate svc=booking` runs that service's migrations only.
# `make migrate-all` runs every service's migrations sequentially.
# ---------------------------------------------------------------------------
migrate: ## Apply pending migrations for one service (svc=booking|payments|notifications|search|warehouse|realtime|marketing)
	@if [ -z "$(svc)" ]; then echo "Usage: make migrate svc=booking"; exit 1; fi
	@echo "TODO (ROADMAP Phase 1): uv run alembic -c sportlegion_$(svc)/alembic.ini upgrade head"
	@exit 1

migrate-all: ## Apply pending migrations for every service that owns a database
	@for svc in booking payments notifications search warehouse realtime marketing; do \
		echo "TODO (ROADMAP Phase 1): uv run alembic -c sportlegion_$$svc/alembic.ini upgrade head"; \
	done
	@exit 1

migrate-create: ## Create a new migration for one service (svc=booking name=add_foo_column)
	@if [ -z "$(svc)" ] || [ -z "$(name)" ]; then echo "Usage: make migrate-create svc=booking name=add_foo_column"; exit 1; fi
	@echo "TODO (ROADMAP Phase 1): uv run alembic -c sportlegion_$(svc)/alembic.ini revision --autogenerate -m \"$(name)\""
	@exit 1

migrate-rollback: ## Roll back the last migration for one service (svc=booking)
	@if [ -z "$(svc)" ]; then echo "Usage: make migrate-rollback svc=booking"; exit 1; fi
	@echo "TODO (ROADMAP Phase 1): uv run alembic -c sportlegion_$(svc)/alembic.ini downgrade -1"
	@exit 1

migrate-head: ## Show current migration head for one service (svc=booking)
	@if [ -z "$(svc)" ]; then echo "Usage: make migrate-head svc=booking"; exit 1; fi
	@echo "TODO (ROADMAP Phase 1): uv run alembic -c sportlegion_$(svc)/alembic.ini current"
	@exit 1

# ---------------------------------------------------------------------------
# Seed data
# ---------------------------------------------------------------------------
seed: seed-tenant-fixture seed-catalog seed-few-shot ## Seed all initial data

seed-tenant-fixture: ## Seed the default-tenant fixture used by integration tests (ADR-0073)
	@echo "TODO (ROADMAP Phase 1): uv run python -m sportlegion_booking.scripts.seed_tenant_fixture"
	@exit 1

seed-catalog: ## Seed catalogue (locations, services, trainers) under the default tenant
	@echo "TODO (ROADMAP Phase 4): uv run python -m sportlegion_booking.scripts.seed_catalog"
	@exit 1

seed-few-shot: ## Seed few-shot examples from gold-standard fixtures (ADR-0027)
	@echo "TODO (ROADMAP Phase 6): uv run python -m sportlegion_ai.scripts.seed_few_shot"
	@exit 1

# ---------------------------------------------------------------------------
# Security — see ADR-0037 dependency security and ADR-0038 secrets rotation
# ---------------------------------------------------------------------------
security-scan: ## Run pip-audit + osv-scanner + bandit + gitleaks across all services
	uv run pip-audit
	@command -v osv-scanner >/dev/null 2>&1 && osv-scanner -L uv.lock || echo "(osv-scanner not installed; install via: brew install osv-scanner)"
	uv run bandit -r $(SERVICES) -c pyproject.toml
	@command -v gitleaks >/dev/null 2>&1 && gitleaks detect --no-git || echo "(gitleaks not installed; install via: brew install gitleaks)"

security-audit: ## Full security audit (scan + license check)
	$(MAKE) security-scan
	uv run pip-licenses --from=mixed --format=markdown --output-file=docs/security/licenses.md
	@echo "Review docs/security/licenses.md against ops/security/licenses.allowlist.yaml"

sbom: ## Generate CycloneDX SBOM for the current lockfile
	@echo "TODO (ROADMAP Phase 8): uv run cyclonedx-py lock --output-file=ops/security/sbom-history/sbom-$$(date +%Y-%m-%d).cdx.json"
	@exit 1

# ---------------------------------------------------------------------------
# Load testing — see ADR-0030
# ---------------------------------------------------------------------------
load-test-baseline: ## Run baseline load scenario (100 RPS, 30 min)
	@echo "TODO (ROADMAP Phase 8): ops/load/run.sh baseline"
	@exit 1

load-test-stress: ## Ramp to failure, measure ceiling
	@echo "TODO (ROADMAP Phase 8): ops/load/run.sh stress"
	@exit 1

load-test-spike: ## Step-up spike test
	@echo "TODO (ROADMAP Phase 8): ops/load/run.sh spike"
	@exit 1

load-test-soak: ## 6-hour sustained test
	@echo "TODO (ROADMAP Phase 8): ops/load/run.sh soak"
	@exit 1

load-test-failover: ## Run baseline then kill primary mid-test (validates ADR-0019 RTO)
	@echo "TODO (ROADMAP Phase 8): ops/load/run.sh failover"
	@exit 1

# ---------------------------------------------------------------------------
# Documentation discipline
# ---------------------------------------------------------------------------
docs-check: adr-check docs-links ## Verify documentation consistency

adr-check: ## Verify ADR index is in sync with docs/adr/*.md files
	@echo "TODO: ops/scripts/check_adr_index.py — verify every ADR file appears in both README.md and README.ru.md"
	@exit 1

docs-links: ## Check that relative links in docs/ resolve
	@echo "TODO: lychee docs/ README.md CONTRIBUTING.md"
	@exit 1

# ---------------------------------------------------------------------------
# Service shells (for debugging in a running stack)
# ---------------------------------------------------------------------------
shell-booking: ## Open a Python shell with booking context loaded
	@echo "TODO (ROADMAP Phase 1): uv run python -m sportlegion_booking.shell"
	@exit 1

shell-bot: ## Open a shell with bot context loaded
	@echo "TODO (ROADMAP Phase 5): uv run python -m sportlegion_bot.shell"
	@exit 1

shell-ai: ## Open a shell with AI service context loaded
	@echo "TODO (ROADMAP Phase 6): uv run python -m sportlegion_ai.shell"
	@exit 1

shell-payments: ## Open a shell with payments context loaded
	@echo "TODO: uv run python -m sportlegion_payments.shell"
	@exit 1

shell-notifications: ## Open a shell with notifications context loaded
	@echo "TODO: uv run python -m sportlegion_notifications.shell"
	@exit 1

shell-search: ## Open a shell with search context loaded
	@echo "TODO: uv run python -m sportlegion_search.shell"
	@exit 1

shell-warehouse: ## Open a shell with warehouse context loaded
	@echo "TODO: uv run python -m sportlegion_warehouse.shell"
	@exit 1

shell-realtime: ## Open a shell with realtime context loaded
	@echo "TODO: uv run python -m sportlegion_realtime.shell"
	@exit 1

shell-marketing: ## Open a shell with marketing service context loaded
	@echo "TODO: uv run python -m sportlegion_marketing.shell"
	@exit 1

# ---------------------------------------------------------------------------
# Marketing platform — campaigns, audiences, experiments (ADR-0107)
# ---------------------------------------------------------------------------
marketing-audience-materialise: ## Materialise an audience cohort from warehouse marts (audience=<id>)
	@if [ -z "$(audience)" ]; then echo "Usage: make marketing-audience-materialise audience=<id>"; exit 1; fi
	@echo "TODO: uv run python -m sportlegion_marketing.scripts.materialise_audience --id=$(audience)"
	@exit 1

marketing-experiment-analyse: ## Analyse A/B experiment results (experiment=<id>)
	@if [ -z "$(experiment)" ]; then echo "Usage: make marketing-experiment-analyse experiment=<id>"; exit 1; fi
	@echo "TODO: uv run python -m sportlegion_marketing.scripts.analyse_experiment --id=$(experiment)"
	@exit 1

marketing-attribution-rebuild: ## Rebuild attribution paths for window (window=30d)
	@echo "TODO: uv run python -m sportlegion_marketing.scripts.rebuild_attribution --window=$${window:-30d}"
	@exit 1

# ---------------------------------------------------------------------------
# Data platform — dbt and Airflow (ADR-0084, ADR-0085)
# ---------------------------------------------------------------------------
dbt-build: ## Run dbt build on the warehouse project (state-aware in CI)
	@echo "TODO: uv run dbt build --project-dir sportlegion_warehouse/dbt"
	@exit 1

dbt-test: ## Run dbt tests only
	@echo "TODO: uv run dbt test --project-dir sportlegion_warehouse/dbt"
	@exit 1

dbt-docs: ## Generate and serve dbt documentation
	@echo "TODO: uv run dbt docs generate --project-dir sportlegion_warehouse/dbt && uv run dbt docs serve --project-dir sportlegion_warehouse/dbt"
	@exit 1

dbt-snapshot: ## Run dbt snapshots (SCD Type 2 dimensions per ADR-0083)
	@echo "TODO: uv run dbt snapshot --project-dir sportlegion_warehouse/dbt"
	@exit 1

airflow-up: ## Bring up local Airflow stack (webserver + scheduler + worker)
	@echo "TODO: docker compose -f ops/docker/compose.airflow.yaml up -d"
	@exit 1

airflow-down: ## Tear down local Airflow stack
	@echo "TODO: docker compose -f ops/docker/compose.airflow.yaml down"
	@exit 1

airflow-trigger: ## Manually trigger an Airflow DAG (dag=dbt_marts_daily)
	@if [ -z "$(dag)" ]; then echo "Usage: make airflow-trigger dag=dbt_marts_daily"; exit 1; fi
	@echo "TODO: airflow dags trigger $(dag)"
	@exit 1

# ---------------------------------------------------------------------------
# Search platform — ElasticSearch (ADR-0092)
# ---------------------------------------------------------------------------
elasticsearch-up: ## Bring up local ElasticSearch cluster (3 nodes for parity with prod)
	@echo "TODO: docker compose -f ops/docker/compose.elasticsearch.yaml up -d"
	@exit 1

elasticsearch-down: ## Tear down local ElasticSearch cluster
	@echo "TODO: docker compose -f ops/docker/compose.elasticsearch.yaml down"
	@exit 1

search-reindex: ## Reindex one tenant's catalog into ElasticSearch (tenant=<uuid>)
	@if [ -z "$(tenant)" ]; then echo "Usage: make search-reindex tenant=<uuid>"; exit 1; fi
	@echo "TODO: uv run python -m sportlegion_search.scripts.reindex --tenant=$(tenant)"
	@exit 1

search-reconcile: ## Reconcile ES doc counts with Postgres source-of-truth (alerts on drift > 0.1%)
	@echo "TODO: uv run python -m sportlegion_search.scripts.reconcile"
	@exit 1

search-bootstrap-templates: ## Apply ES index templates and ILM policies for all entity types
	@echo "TODO: uv run python -m sportlegion_search.scripts.bootstrap_templates"
	@exit 1

# ---------------------------------------------------------------------------
# Cleanup
# ---------------------------------------------------------------------------
clean: ## Remove caches and build artefacts
	find . -type d -name "__pycache__" -prune -exec rm -rf {} +
	find . -type d -name ".pytest_cache" -prune -exec rm -rf {} +
	find . -type d -name ".ruff_cache" -prune -exec rm -rf {} +
	find . -type d -name ".mypy_cache" -prune -exec rm -rf {} +
	find . -type d -name "htmlcov" -prune -exec rm -rf {} +
	rm -f coverage.xml .coverage

clean-all: clean ## Also remove the local virtualenv and docker volumes
	rm -rf .venv
	@echo "TODO (ROADMAP Phase 1): docker compose -f ops/docker/compose.dev.yaml down -v"
