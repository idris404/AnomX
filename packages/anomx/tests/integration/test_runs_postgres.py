"""Integration tests for run history queries."""

from __future__ import annotations

import time
from uuid import uuid4

import psycopg
import pytest

from anomx.config.models import CsvBatchSourceConfig, DatabaseSettings
from anomx.detect.service import DetectService
from anomx.ingest.service import IngestService
from anomx.runs.service import RunService
from anomx.storage.detection import DetectionRepository
from anomx.storage.ingestion import IngestionRepository
from tests.helpers import cleanup_stream, generate_timeseries_csv


@pytest.mark.integration
def test_list_runs_for_stream(require_postgres: str, tmp_path) -> None:
    stream_name = f"test_runs_{uuid4().hex[:8]}"
    csv_path = tmp_path / "runs.csv"
    generate_timeseries_csv(csv_path, rows=50)

    config = CsvBatchSourceConfig(
        name=stream_name,
        source_type="csv_batch",
        path=csv_path,
        timestamp_column="timestamp",
        value_column="value",
    )
    settings = DatabaseSettings()
    detect_config_path = tmp_path / "detectors.yaml"
    detect_config_path.write_text(
        "defaults:\n  calibration:\n    method: percentile\n    percentile: 95.0\n"
        "  fit_ratio: 0.8\n  value_key: value\ndetectors:\n"
        "  - name: mad\n    type: mad\n    weight: 1.0\n    params:\n      value_key: value\n",
        encoding="utf-8",
    )

    from anomx.config.loader import load_detect_config

    try:
        IngestService(database=settings).ingest(config)
        DetectService(database=settings).detect_stream(
            stream_name,
            load_detect_config(detect_config_path),
        )

        runs = RunService(database=settings).list_runs_for_stream(stream_name, limit=10)
        assert len(runs) >= 2
        run_types = {run.run_type for run in runs}
        assert "ingestion" in run_types
        assert "detection" in run_types
    finally:
        import psycopg

        with psycopg.connect(require_postgres) as connection:
            cleanup_stream(connection, stream_name)


@pytest.mark.integration
def test_completed_runs_record_elapsed_wall_time(require_postgres: str) -> None:
    stream_name = f"test_run_duration_{uuid4().hex[:8]}"
    try:
        with psycopg.connect(require_postgres, row_factory=psycopg.rows.dict_row) as connection:
            ingestion = IngestionRepository(connection)
            stream_id = ingestion.get_or_create_stream(stream_name, "csv_batch", {})
            source_run_id = ingestion.create_run(stream_id, {})
            time.sleep(0.02)
            ingestion.complete_run(source_run_id, {}, row_count=0)
            detection = DetectionRepository(connection)
            detection_run_id = detection.create_detection_run(stream_id, source_run_id, {})
            time.sleep(0.02)
            detection.complete_detection_run(detection_run_id, {})
            rows = connection.execute(
                "SELECT started_at, finished_at FROM runs WHERE id IN (%s, %s)",
                (source_run_id, detection_run_id),
            ).fetchall()
            assert len(rows) == 2
            assert all(row["finished_at"] > row["started_at"] for row in rows)
    finally:
        with psycopg.connect(require_postgres) as connection:
            cleanup_stream(connection, stream_name)
