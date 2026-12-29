.PHONY: up down check test backend-check frontend-check backend-test frontend-test

up:
	docker compose up --build

down:
	docker compose down

check: backend-check frontend-check

backend-check:
	cd backend && uv run ruff check . && uv run ruff format --check . && uv run mypy app tests

frontend-check:
	cd frontend && npm run lint && npm run format:check && npm run typecheck

test: backend-test frontend-test

# Integration tests need PostgreSQL; the compose db service also creates crm_test.
backend-test:
	docker compose up -d --wait db
	cd backend && uv run pytest

frontend-test:
	cd frontend && npm test
