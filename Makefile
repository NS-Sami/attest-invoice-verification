.DEFAULT_GOAL := help
SHELL := /bin/bash

# Local (no Docker) paths. `make dev` uses Docker; these are for running the
# suite and the harness directly on a workstation.
PY      := backend/.venv/Scripts/python.exe
ifeq (,$(wildcard backend/.venv/Scripts/python.exe))
PY      := backend/.venv/bin/python
endif

# Everything local runs on SQLite with the queue inline and the LLM mocked, so
# `make test` and `make eval` need no containers and no API key.
LOCAL_ENV := DATABASE_URL=sqlite:///./local.db \
             STORAGE_BACKEND=local \
             STORAGE_LOCAL_PATH=./.localdata \
             QUEUE_BACKEND=inline \
             LLM_PROVIDER=mock \
             APP_ENV=test \
             PYTHONIOENCODING=utf-8

.PHONY: help
help: ## Show this help
	@echo "Attest — make targets"
	@echo
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) \
	  | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[1m%-18s\033[0m %s\n", $$1, $$2}'

# ── the whole stack ────────────────────────────────────────────────────────

.PHONY: dev
dev: .env ## Bring the full stack up (postgres, redis, api, worker, frontend)
	docker compose up --build

.PHONY: down
down: ## Stop the stack
	docker compose down

.PHONY: clean
clean: ## Stop the stack and delete its volumes
	docker compose down -v
	rm -rf .localdata local.db backend/.localdata

.env:
	@cp .env.example .env
	@echo "Created .env from .env.example. Add LLM_API_KEY to use a real model."

# ── database ───────────────────────────────────────────────────────────────

.PHONY: migrate
migrate: ## Apply migrations inside the api container
	docker compose run --rm api alembic upgrade head

.PHONY: migration
migration: ## Autogenerate a migration:  make migration m="add x"
	docker compose run --rm api alembic revision --autogenerate -m "$(m)"

.PHONY: seed
seed: ## Populate a demo org with documents in every state
	docker compose run --rm -e QUEUE_BACKEND=inline -e LLM_PROVIDER=mock api python -m app.seed

.PHONY: seed-local
seed-local: local-schema ## Seed a local SQLite database (no Docker)
	cd backend && $(LOCAL_ENV) ../$(PY) -m app.seed --reset

# ── tests ──────────────────────────────────────────────────────────────────

.PHONY: test
test: test-backend test-frontend ## Run every test

.PHONY: test-backend
test-backend: ## Backend suite with coverage on pipeline/ and services/
	cd backend && $(LOCAL_ENV) ../$(PY) -m pytest app/tests -q \
	  --cov=app/pipeline --cov=app/services --cov-report=term-missing

.PHONY: test-frontend
test-frontend: ## Frontend component tests
	cd frontend && npm test

.PHONY: lint
lint: ## Ruff on the backend, tsc on the frontend
	cd backend && ../$(PY) -m ruff check app
	cd frontend && npx tsc --noEmit

.PHONY: format
format: ## Format the backend with ruff
	cd backend && ../$(PY) -m ruff format app
	cd backend && ../$(PY) -m ruff check --fix app

# ── evaluation ─────────────────────────────────────────────────────────────

.PHONY: eval-dataset
eval-dataset: ## Regenerate the synthetic corpus and its ground truth
	$(PY) eval/generate_dataset.py

.PHONY: eval
eval: ## Measure the detection layer against recorded responses (no API key)
	PYTHONIOENCODING=utf-8 $(PY) eval/run_eval.py --mode replay

.PHONY: eval-live
eval-live: ## Measure a real model. Costs money; needs LLM_API_KEY.
	PYTHONIOENCODING=utf-8 $(PY) eval/run_eval.py --mode live

# ── local (no Docker) ──────────────────────────────────────────────────────

.PHONY: local-schema
local-schema:
	@cd backend && $(LOCAL_ENV) ../$(PY) -c \
	  "from app.db.models import Base; from app.db.session import engine; Base.metadata.create_all(engine); print('schema ready')"

.PHONY: api-local
api-local: local-schema ## Run the API against local SQLite
	cd backend && $(LOCAL_ENV) ../$(PY) -m uvicorn app.main:app --reload --port 8000

.PHONY: web
web: ## Run the frontend dev server
	cd frontend && npm run dev

.PHONY: install
install: ## Install backend and frontend dependencies
	python -m venv backend/.venv
	$(PY) -m pip install --upgrade pip
	cd backend && ../$(PY) -m pip install -e ".[dev]"
	cd frontend && npm install

# ── deployment ─────────────────────────────────────────────────────────────

.PHONY: build
build: ## Build production images
	docker compose -f docker-compose.yml -f docker-compose.prod.yml build

.PHONY: deploy-migrate
deploy-migrate: ## Release step — run migrations before rolling out
	docker compose -f docker-compose.yml -f docker-compose.prod.yml run --rm api alembic upgrade head
