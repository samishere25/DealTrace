# DealTrace developer commands (docs/BACKEND_SPEC.md sections 4, 14, 15). Run from the repo root inside WSL.
SHELL := /bin/bash
.DEFAULT_GOAL := help

ENV_FILE := backend/.env
COMPOSE := docker compose --env-file $(ENV_FILE)
UV := cd backend && uv run

.PHONY: help up down logs ps secrets migrate seed check lint typecheck test types replay-demo tamper-demo _env

help: ## List targets
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-14s %s\n", $$1, $$2}'

_env:
	@test -f $(ENV_FILE) || { echo "backend/.env is missing. Run 'make secrets' first."; exit 1; }

secrets: ## Create backend/.env and fill generated values (never Mistral or Open States keys)
	@python3 backend/scripts/make_secrets.py

up: _env ## Build and start every service, wait until healthy
	$(COMPOSE) up -d --build --wait --wait-timeout 300

down: ## Stop every service (data volumes are kept)
	$(COMPOSE) down

logs: ## Follow logs (make logs s=api for one service)
	$(COMPOSE) logs -f --tail=200 $(s)

ps: ## Service status
	$(COMPOSE) ps -a

migrate: _env ## alembic upgrade head as dealtrace_owner
	$(COMPOSE) run --rm migrate

seed: _env ## Load demo data: tenant, users, hero deal and batch synthetic_v1 through the ingestion API
	$(COMPOSE) exec -T api dealtrace seed

lint: ## Ruff lint and format check
	$(UV) ruff check . && uv run ruff format --check .

typecheck: ## mypy --strict on app/
	$(UV) mypy

test: ## Pytest (live tests excluded)
	$(UV) pytest -m "not live"

check: lint typecheck test ## Ruff, mypy and pytest: the gate for every phase

types: ## OpenAPI TypeScript types for the frontend (phase 11)
	@echo "make types: not available yet; it is built in phase 11 (docs/BACKEND_SPEC.md section 15)."; exit 1

replay-demo: ## Offline demo replay (phase 11)
	@echo "make replay-demo: not available yet; it is built in phase 11 (docs/BACKEND_SPEC.md section 14.4)."; exit 1

tamper-demo: ## Hash-chain tamper demo (phase 11)
	@echo "make tamper-demo: not available yet; it is built in phase 11 (docs/BACKEND_SPEC.md section 14.4)."; exit 1
