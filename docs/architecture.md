# AnomX Architecture

## Overview

AnomX is a pluggable anomaly detection engine. The codebase follows a strict **library vs. services** split:

- **`packages/anomx/`** — publishable Python library (no Dagster/FastAPI/Streamlit)
- **`services/api/`** — FastAPI + ARQ workers
- **`services/dashboard/`** — Streamlit UI
- **`services/orchestrator/`** — Dagster assets (Phase 7)

## Phase 7 Scope (current)

Dagster asset-centric orchestration (ADR 002):

| Asset | Wraps | Output |
|-------|-------|--------|
| `ingestion_run` | `IngestService.ingest()` | observations in Postgres |
| `detection_run` | `DetectService.detect_stream()` | scores + alerts + explanations |

**Jobs:** `stream_pipeline`, `sample_csv_pipeline`, `nab_pipeline`

**MVP trade-off:** Trigger assets manually through the UI or CLI; no sensors, schedules, or Dagster service in Docker Compose.

## Phase 8 Scope (current)

Event-driven ingestion via Redpanda/Kafka (ADR 004):

| Component | Role |
|-----------|------|
| `KafkaJsonSource` | Micro-batch consumer (JSON observations) |
| `StreamIngestService` | Persist micro-batch → Postgres |
| `services/stream-worker/` | CLI consumer loop |
| `scripts/publish_sample_to_kafka.py` | Demo producer (replays sample CSV) |

**MVP trade-off:** A micro-batch CLI replaces Phase 6 SQL polling for Stream C; no Debezium or exactly-once delivery.

## Phase 9 Scope (current)

MLOps + observability (ADR 005):

| Component | Role |
|-----------|------|
| `MlflowDetectTracker` | Log detect params/metrics to `./mlruns` |
| `RunService` | Pipeline run history (ingest + detect) |
| `GET /streams/{name}/runs` | Operational visibility |
| `GET /metrics` | Prometheus scrape endpoint |

**MVP trade-off:** File-based MLflow without a model registry or Grafana is sufficient for the portfolio demo.

## Phase 10 Scope (next)

Dashboard polish (optional Next.js), production hardening.

## Data Flow

```
Connectors → [ingestion_run] → observations → [detection_run] → scores/alerts
                                              ↘ Explain (inline)
Storage → API / Dashboard / ARQ notify
```

See `docs/decisions/` for Architecture Decision Records.
