.PHONY: install test test-unit lint typecheck build api worker dashboard orchestrator stream-worker docker-up docker-down db-migrate db-reset sample-data ingest-demo detect-demo benchmark explain-demo api-demo mlops-demo clean repair-venv help nab-data retail-data nab-demo postgres-demo orchestrator-demo kafka-demo

UV ?= uv

help:
	@echo AnomX — available targets:
	@echo   install      Sync all workspace dependencies with uv
	@echo   repair-venv  Kill locked .venv processes and reinstall deps
	@echo   test         Run pytest across all packages
	@echo   test-unit    Run tests without external services
	@echo   lint         Run ruff linter
	@echo   typecheck    Run mypy strict on anomx core
	@echo   build        Build all workspace packages
	@echo   api          Start FastAPI dev server on port 8000
	@echo   worker       Start ARQ worker for async alert notifications
	@echo   dashboard    Start Streamlit dashboard on port 8501
	@echo   orchestrator Start Dagster UI on port 3000
	@echo   stream-worker Consume one Kafka micro-batch (see kafka-demo)
	@echo   docker-up    Start Postgres, Redis, and Redpanda
	@echo   docker-down  Stop and remove containers
	@echo   db-migrate   Apply Phase 1 Postgres migration (existing DBs)
	@echo   sample-data  Generate data/samples/example.csv
	@echo   ingest-demo  Ingest sample CSV into Postgres
	@echo   detect-demo  Ingest + run anomaly detection on sample_csv
	@echo   benchmark    Run synthetic benchmark and write reports/
	@echo   explain-demo Ingest + detect + show alert explanations
	@echo   nab-data       Download NAB sample CSV + labels
	@echo   retail-data    Generate Online Retail II-like sample CSV
	@echo   nab-demo       Download NAB sample + ingest + detect
	@echo   retail-demo    Generate retail sample + ingest + detect
	@echo   postgres-demo  Ingest hourly aggregate from sample_csv observations
	@echo   orchestrator-demo Materialize sample_csv pipeline via Dagster job
	@echo   kafka-demo     Publish sample CSV to Redpanda + ingest + detect
	@echo   mlops-demo     Detect + MLflow tracking + run history
	@echo   api-demo     explain-demo + curl-style API smoke hints
	@echo   clean        Remove caches and build artifacts

install:
	$(UV) sync --locked --all-packages --group dev

repair-venv:
ifeq ($(OS),Windows_NT)
	powershell -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { $$_.ExecutablePath -like '*AnomX\\.venv*' } | ForEach-Object { Stop-Process -Id $$_.ProcessId -Force -ErrorAction SilentlyContinue }"
	if exist .venv rmdir /s /q .venv
else
	rm -rf .venv
endif
	$(UV) sync --locked --all-packages --group dev --link-mode=copy

test:
	$(UV) run --locked pytest

test-unit:
	$(UV) run --locked pytest -m 'not integration'

lint:
	$(UV) run --locked ruff check packages/anomx services/api services/dashboard services/orchestrator services/stream-worker

typecheck:
	$(UV) run --locked mypy packages/anomx/anomx

build:
	$(UV) build --all-packages

api:
	uv run --directory services/api uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload

worker:
	uv run --directory services/api arq app.workers.settings.WorkerSettings

dashboard:
	uv run --directory services/dashboard streamlit run app/main.py --server.address 127.0.0.1 --server.port 8501

orchestrator:
	@echo Open Dagster UI at http://127.0.0.1:3000 (keep this terminal running)
	uv run --directory services/orchestrator dagster dev -m anomx_orchestrator.definitions -h 127.0.0.1 -p 3000

orchestrator-demo: sample-data
	uv run --directory services/orchestrator dagster job execute -m anomx_orchestrator.definitions -j sample_csv_pipeline

stream-worker:
	uv run --no-sync --directory services/stream-worker python -m anomx_stream_worker.main --detect

kafka-demo: sample-data docker-up
	uv run python scripts/publish_sample_to_kafka.py
	uv run --directory services/stream-worker python -m anomx_stream_worker.main --detect --group-id anomx-demo-run
	uv run anomx explain --stream kafka_sample --limit 3

mlops-demo: detect-demo
	uv run anomx runs --stream sample_csv --limit 5
	@echo Tracking store: ./mlruns/mlflow.db
	@echo Optional MLflow UI: uv pip install mlflow
	@echo Then run: uv run mlflow ui --backend-store-uri sqlite:///mlruns/mlflow.db

docker-up:
	docker compose up -d

docker-down:
	docker compose down

db-reset:
	docker compose down -v
	docker compose up -d

db-migrate:
	docker exec -i anomx-postgres psql -U anomx -d anomx < infra/postgres/migrations/001_phase1_ingestion.sql

sample-data:
	uv run python scripts/generate_sample_csv.py

ingest-demo: sample-data
	uv run anomx ingest --config config/sources/sample_csv.yaml

detect-demo: ingest-demo
	uv run anomx detect --stream sample_csv --config config/detectors.yaml

benchmark:
	uv run anomx benchmark --config config/benchmark.yaml

explain-demo: detect-demo
	uv run anomx explain --stream sample_csv --limit 3

api-demo: explain-demo
	@echo Open http://localhost:8000/streams/sample_csv/alerts after `make api`

nab-data:
	uv run python scripts/download_nab_sample.py

retail-data:
	uv run python scripts/generate_online_retail_sample.py

nab-demo: nab-data
	uv run anomx ingest --config config/sources/nab_cpu_utilization.yaml
	uv run anomx detect --stream nab_cpu_utilization --config config/detectors.yaml

retail-demo: retail-data
	uv run anomx ingest --config config/sources/online_retail_daily.yaml
	uv run anomx detect --stream online_retail_daily --config config/detectors.yaml

postgres-demo: explain-demo
	uv run anomx ingest --config config/sources/postgres_observations_hourly.yaml
	uv run anomx detect --stream postgres_observations_hourly --config config/detectors.yaml

clean:
ifeq ($(OS),Windows_NT)
	if exist .pytest_cache rmdir /s /q .pytest_cache
	if exist .mypy_cache rmdir /s /q .mypy_cache
	if exist .ruff_cache rmdir /s /q .ruff_cache
else
	rm -rf .pytest_cache .mypy_cache .ruff_cache
endif
