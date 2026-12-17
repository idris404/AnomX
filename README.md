# AnomX

AnomX is a local reference implementation for time-series anomaly detection. It ingests observations, scores them with MAD and Isolation Forest, stores alerts and explanations in PostgreSQL, and exposes the results through a CLI, FastAPI, and Streamlit. The explanations are diagnostic aids, not causal attributions.

[![CI](https://github.com/idris404/AnomX/actions/workflows/ci.yml/badge.svg)](https://github.com/idris404/AnomX/actions/workflows/ci.yml) [![Python 3.11](https://img.shields.io/badge/python-3.11-blue.svg)](https://www.python.org/downloads/) [![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

## System at a glance

```mermaid
flowchart LR
    Sources["CSV · NAB · PostgreSQL query"] --> Core["packages/anomx<br/>ingest · detect · explain"]
    Core <--> PG[(PostgreSQL 16)]
    Core --> MLflow[(local MLflow SQLite)]
    PG --> API["FastAPI + ARQ/Redis"] --> Dashboard[Streamlit]
    Dagster[Dagster jobs] -.-> Core
    Kafka[Redpanda] --> Worker[stream-worker] --> Core
```

The [architecture guide](docs/architecture.md) details the data flow, service boundaries, and MVP trade-offs. `docker-compose.yml` runs PostgreSQL, Redis, and Redpanda locally; the API, dashboard, Dagster, and stream worker are started separately.

## Requirements and quick start

- Python 3.11, [uv](https://docs.astral.sh/uv/), Docker with Compose, and GNU Make. On Windows, use PowerShell and GnuWin32 Make; ensure `uv`, `docker`, and `make` are on `PATH`. The same Make targets work on Linux and macOS.
- Start Docker before running the commands below. Compose binds PostgreSQL to `127.0.0.1:5433`, Redis to `127.0.0.1:6379`, and Redpanda to `127.0.0.1:19092`.

```text
git clone https://github.com/idris404/AnomX.git
cd AnomX
make install
make docker-up
make mlops-demo
```

`make mlops-demo` generates the 200-row sample, ingests it, detects anomalies, writes a local MLflow run, and prints pipeline run history. The first run needs PostgreSQL to finish starting; check `docker compose ps` if a connection is refused. Re-ingesting an unchanged batch skips the completed content hash. Re-running detection replaces scores for that ingestion run and updates matching alerts.

Start the API and dashboard in separate terminals:

```text
make api          # http://127.0.0.1:8000/docs
make dashboard    # http://127.0.0.1:8501
```

From another terminal, run `curl http://127.0.0.1:8000/health` (or `curl.exe` in PowerShell) and visit `/streams/sample_csv/alerts`. `/health` confirms that the API process is up; data routes also need PostgreSQL. The dashboard reads the API to show alerts, rules, feature contributions, and per-detector explanations. It does not show MLflow charts or run history.

For a command-by-command walkthrough, see the [demo script](docs/demo-script.md).

## Data sources and benchmark scope

| Source | What it contains |
|---|---|
| `sample_csv` | Generated demo CSV: 200 rows with 10 injected spikes. `make sample-data` creates it locally. |
| `online_retail_daily` | Generated retail-like invoice sample aggregated into 120 daily rows by the connector. `make retail-data` creates the sample; it is **not** the original UCI Online Retail II file. |
| Kafka demo | Replays `sample_csv` through Redpanda into a bounded stream-worker micro-batch. It is not an independent dataset. |
| `nab_cpu_utilization` | A real NAB dataset downloaded by `scripts/download_nab_sample.py`. Its ground-truth window labels are stored in observation payloads, but the current benchmark harness does not evaluate those labels. |
| `anomx benchmark` | A synthetic generator using seed 42 by default. `config/benchmark.yaml` configures 1,000 observations and 50 injected events; drift events label five-point windows, so the verified run reported 133 labelled points. Evaluation covers the full series, including the fit window. |

No production data is included. Benchmark reports under `reports/` describe this synthetic evaluation; they are not claims about production detection quality.

## Common commands

Run these from the repository root. `make help` lists every target.

| Command | Purpose |
|---|---|
| `make docker-up` / `make docker-down` | Start or stop the local PostgreSQL, Redis, and Redpanda services. |
| `make explain-demo` | Generate and ingest the sample CSV, detect, then print explanations. |
| `make nab-demo` / `make retail-demo` | Download the NAB sample or generate the retail-like sample, then ingest and detect. |
| `make kafka-demo` | Publish the sample to Redpanda, consume one bounded batch, and detect. |
| `make orchestrator-demo` | Run the `sample_csv_pipeline` Dagster job. |
| `make benchmark` | Run the configured synthetic benchmark and write JSON/Markdown reports. |
| `make repair-venv` | Recreate the local virtual environment if it becomes unusable; stop running project processes first. |
| `make build` | Build all workspace packages. |

The CLI also supports individual steps:

```text
uv run --locked anomx ingest --config config/sources/sample_csv.yaml
uv run --locked anomx detect --stream sample_csv --config config/detectors.yaml
uv run --locked anomx explain --stream sample_csv --limit 5
uv run --locked anomx runs --stream sample_csv --limit 10
uv run --locked anomx benchmark
```

Detection scores the latest completed ingestion run per stream. The stream worker can trigger detection after persisting a Kafka batch and commits offsets after persistence. It is a manually started micro-batch consumer, without exactly-once delivery or a continuously supervised loop.

## API, tracking, and deployment scope

FastAPI serves `/health`, `/metrics`, `/streams`, `/streams/{stream_name}/alerts`, `/streams/{stream_name}/runs`, `/alerts/{alert_id}`, and `POST /alerts/{alert_id}/notify`. The notification endpoint uses configured webhook or Slack channels; asynchronous dispatch needs Redis and `make worker` (the ARQ worker). `/metrics` exposes API request counts and latency with route-template labels. It does not measure model quality or Kafka lag.

When enabled in `config/settings.yaml`, detection logs parameters, counts, and the detector configuration artifact to MLflow. The default local SQLite path is `mlruns/mlflow.db` at the repository root, including when the stream worker starts from its service directory. There is no shared tracking server, model registry, or Grafana deployment. The optional MLflow UI requires the full `mlflow` package; `mlflow-skinny` alone does not provide it.

The API image can be checked with `docker build -f docker/Dockerfile.api -t anomx-api .`. It is not part of `docker-compose.yml`. Compose uses local sample credentials and loopback-bound ports; it is a single-node development stack, not a production deployment.

## Testing and CI

The pytest suite covers all five workspace packages: `packages/anomx` and `services/api`, `services/dashboard`, `services/orchestrator`, and `services/stream-worker`. Unit tests use fakes where possible; marked integration tests need PostgreSQL and, for Kafka ingestion, Redpanda.

```text
uv run --locked pytest -m "not integration"
make docker-up
uv run --locked pytest
uv run --locked ruff check packages/anomx services/api services/dashboard services/orchestrator services/stream-worker
uv run --locked ruff format --check packages/anomx services/api services/dashboard services/orchestrator services/stream-worker
uv run --locked mypy packages/anomx/anomx
uv build --all-packages
```

GitHub Actions has three jobs: `lint-and-test` checks Ruff, mypy, unit tests, and package builds; `integration-tests` starts PostgreSQL, Redis, and Redpanda and runs the full suite with zero skipped tests; `api-docker-build` builds the API image and requires HTTP 200 from `/health`.

## Project layout and decisions

| Path | Role |
|---|---|
| `packages/anomx/` | Connectors, ingestion, detectors, explanations, storage, benchmark, and CLI. |
| `services/api/` | FastAPI routes and ARQ notification worker. |
| `services/dashboard/` | Streamlit alert viewer. |
| `services/orchestrator/` | Dagster assets and jobs. |
| `services/stream-worker/` | Kafka micro-batch entry point. |
| `config/` and `configs/streams/` | Local source, detector, settings, and stream definitions. |
| `docs/decisions/` | [Architecture decision records](docs/decisions/). |

## License

MIT — see [LICENSE](LICENSE).
