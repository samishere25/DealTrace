# DealTrace developer commands (docs/BACKEND_SPEC.md sections 4, 14, 15) for Linux, macOS or WSL.
# On Windows use scripts/dev.ps1, which has the same commands.
SHELL := /bin/bash
.DEFAULT_GOAL := help

ENV_FILE := backend/.env
# Services read backend/.env themselves; compose reads only the optional root .env (project name, ports).
COMPOSE := docker compose
UV := cd backend && uv run

.PHONY: help up down logs ps secrets migrate seed check lint typecheck test types replay-demo tamper-demo tamper-pack restore-pack _env

help: ## List targets
	@grep -E '^[a-z-]+:.*## ' $(MAKEFILE_LIST) | awk -F':.*## ' '{printf "  %-14s %s\n", $$1, $$2}'

_env:
	@test -f $(ENV_FILE) || { echo "backend/.env is missing. Run 'make secrets' first."; exit 1; }

secrets: ## Create backend/.env and fill generated values (never Groq or Open States keys)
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

types: ## OpenAPI TypeScript types into frontend/src/types/api.gen.ts, then the contract check (tsc --noEmit)
	$(UV) dealtrace openapi-ts --out ../frontend/src/types/api.gen.ts
	cd frontend && npx tsc --noEmit -p tsconfig.app.json

replay-demo: _env ## Offline demo: scenarios ca_cars_act and ftc_cars_withdrawal (REGWATCH_MODE=replay, LLM_CACHE_MODE=read)
	$(COMPOSE) exec -T -e REGWATCH_MODE=replay -e LLM_CACHE_MODE=read api dealtrace demo replay

tamper-demo: _env ## Change one hero-deal event, show the broken seq, then restore it
	$(COMPOSE) exec -T api dealtrace demo tamper

tamper-pack: _env ## Put a changed copy of DT-10482's latest evidence pack on top of the locked original
	$(COMPOSE) exec -T api dealtrace demo tamper-pack

restore-pack: _env ## Remove the changed evidence-pack copy again
	$(COMPOSE) exec -T api dealtrace demo tamper-pack --restore
