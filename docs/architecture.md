# AnomX architecture

AnomX separates a Python library (`packages/anomx`) from four service entry points. PostgreSQL 16 stores observations, runs, scores, alerts, and explanations. The local Docker Compose file starts PostgreSQL, Redis, and Redpanda; it does not deploy the application services.

## Components and data flow

```mermaid
flowchart LR
    CSV["csv_batch"] --> Ingest
    NAB["nab_batch"] --> Ingest
    SQL["postgres_query"] --> Ingest
    Kafka["kafka_json / Redpanda"] --> StreamWorker["services/stream-worker<br/>bounded micro-batch"] --> Ingest

    subgraph Core["packages/anomx · core library"]
        Ingest["Ingestion<br/>Polars + Pandera"]
        Detect["Detection<br/>MAD + Isolation Forest<br/>calibrated ensemble"]
        Explain["Explanations<br/>rules + normalized feature attribution"]
        Tracker["MLflow tracking"]
        Detect --> Explain
        Detect --> Tracker
    end

    Ingest --> PG[(PostgreSQL 16<br/>runs + observations + scores + alerts)]
    PG -->|"latest completed ingestion run per stream"| Detect
    Detect --> PG
    PG --> API["services/api<br/>FastAPI + ARQ worker"]
    API --> Dashboard["services/dashboard<br/>Streamlit"]
    API --> Metrics["/metrics<br/>route-template HTTP labels"]
    API --> Redis[(Redis)] --> ARQ["ARQ notifications<br/>webhook / Slack"]
    Tracker --> MLflow[(workspace-root mlruns/mlflow.db)]
    Dagster["services/orchestrator<br/>Dagster assets and jobs"] -.->|"manual triggers"| Ingest
    Dagster -.->|"manual triggers"| Detect
```

### Core library and storage

- **Ingestion:** CSV, NAB, and PostgreSQL query connectors use the shared ingestion service; the Kafka connector is driven by the stream worker. File time-series connectors use Polars with Pandera validation, while retail aggregation uses Polars and SQL/Kafka sources validate their own fields. Batch file ingestion records a content hash and skips an identical completed run. Kafka offsets are committed after database persistence.
- **Detection:** MAD and Isolation Forest feed a weighted ensemble calibrated on the fit window. Detection scores the latest completed ingestion run for a stream. Repeating detection for that source run replaces earlier score rows and upserts matching alerts. Alert explanations include MAD rules and an Isolation Forest median-replacement heuristic; feature changes are aggregated in weighted normalized score units. These are diagnostic explanations, not causal attribution.
- **Storage and tracking:** PostgreSQL holds pipeline state. The local MLflow SQLite tracking URI resolves to `mlruns/mlflow.db` at the workspace root, including when a service runs from a subdirectory. MLflow records detection parameters, counts, and the detector configuration artifact.

### Services

| Service | Role |
|---|---|
| `services/api` | FastAPI reads streams, runs, and alerts. Its ARQ worker uses Redis for asynchronous webhook or Slack notifications. `/metrics` exposes HTTP request counts and latency using matched route templates as labels. |
| `services/dashboard` | Streamlit reads the API to show streams, alerts, rules, and per-detector explanations. |
| `services/orchestrator` | Dagster wraps ingestion and detection as `ingestion_run` and `detection_run` assets, with `stream_pipeline`, `sample_csv_pipeline`, and `nab_pipeline` jobs. |
| `services/stream-worker` | Consumes one bounded Redpanda/Kafka JSON micro-batch, persists it, and can trigger detection. |

## Scope and MVP trade-offs

- MLflow uses a local SQLite/file store. There is no model registry, shared tracking server, or Grafana deployment.
- Kafka ingestion is a manually started micro-batch consumer. It does not use Debezium or provide exactly-once delivery or a continuously supervised worker.
- Dagster assets and jobs are triggered manually from its UI or CLI; there are no sensors or schedules, and Dagster is not in Docker Compose.
- Detection processes the latest completed ingestion run for each stream, rather than continuously scoring every historical observation.
- Docker Compose is a single-node local development stack. Its loopback-bound ports and sample credentials are not a production deployment.

The design decisions are documented in [ADR 001: Polars over Spark](decisions/001-polars-over-spark.md), [ADR 002: Dagster assets](decisions/002-dagster-asset-centric.md), [ADR 003: library and services split](decisions/003-lib-vs-services-split.md), [ADR 004: Redpanda ingestion](decisions/004-redpanda-kafka-ingest.md), and [ADR 005: MLflow and Prometheus](decisions/005-mlflow-prometheus-observability.md).
