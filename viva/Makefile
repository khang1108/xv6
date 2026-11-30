.PHONY: dev dev-backend dev-frontend build start test test-backend test-frontend test-e2e gen-types

dev:
	@echo "Start backend & frontend concurrently:"
	@trap 'kill 0' EXIT; \
	(cd backend && uv run uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload) & \
	(cd frontend && pnpm dev --host 127.0.0.1 --port 5173) & \
	wait

dev-backend:
	cd backend && uv run uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload

dev-frontend:
	cd frontend && pnpm dev --host 127.0.0.1 --port 5173

build:
	cd frontend && pnpm run build

start: build
	cd backend && uv run uvicorn app.main:app --host 127.0.0.1 --port 8000

gen-types:
	cd backend && uv run python ../scripts/export_openapi.py
	cd frontend && pnpm run gen-types

test-backend:
	cd backend && uv run pytest -v

test-frontend:
	cd frontend && pnpm test

test-e2e: build
	cd frontend && pnpm exec playwright test

test: test-backend test-frontend
