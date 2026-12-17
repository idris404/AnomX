"""Stream worker parsing and batch lifecycle tests."""

from __future__ import annotations

import asyncio
import json
from contextlib import contextmanager
from datetime import UTC, datetime
from unittest.mock import Mock
from uuid import uuid4

import pytest

from anomx.config.models import DatabaseSettings, KafkaJsonSourceConfig
from anomx.connectors.kafka_json import parse_kafka_json_message
from anomx.ingest import stream_service
from anomx.ingest.stream_service import StreamIngestResult, StreamIngestService
from anomx_stream_worker import main as worker


def _config() -> KafkaJsonSourceConfig:
    return KafkaJsonSourceConfig(
        name="worker_test",
        source_type="kafka_json",
        bootstrap_servers="127.0.0.1:19092",
        topic="worker.test",
        group_id="worker-test",
    )


def test_valid_message_maps_value_timestamp_and_offset() -> None:
    record = parse_kafka_json_message(
        {"timestamp": "2026-01-01T00:00:00Z", "value": "4.5", "device": "sensor-1"},
        timestamp_field="timestamp",
        value_field="value",
        topic="worker.test",
        partition=2,
        offset=8,
    )
    assert record["observed_at"] == datetime(2026, 1, 1, tzinfo=UTC)
    assert record["payload"] == {
        "value": 4.5,
        "device": "sensor-1",
        "kafka": {"topic": "worker.test", "partition": 2, "offset": 8},
    }


@pytest.mark.parametrize(
    ("payload", "error"),
    [
        ({"value": 1}, "Missing timestamp field"),
        ({"timestamp": "2026-01-01T00:00:00Z"}, "Missing value field"),
        ({"timestamp": "2026-01-01T00:00:00Z", "value": "nan"}, "Non-finite value"),
    ],
)
def test_malformed_message_is_rejected(payload: dict[str, object], error: str) -> None:
    with pytest.raises(ValueError, match=error):
        parse_kafka_json_message(
            payload,
            timestamp_field="timestamp",
            value_field="value",
            topic="worker.test",
            partition=0,
            offset=1,
        )


def test_empty_batch_closes_consumer_without_database_or_commit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events: list[str] = []

    class EmptySource:
        async def poll_batch(self, **_kwargs):
            events.append("poll")
            return [], []

        async def commit(self):
            events.append("commit")

        async def close(self):
            events.append("close")

    monkeypatch.setattr(stream_service, "KafkaJsonSource", lambda **_kwargs: EmptySource())
    monkeypatch.setattr(
        stream_service,
        "postgres_connection",
        lambda _dsn: pytest.fail("empty batch must not open PostgreSQL"),
    )

    result = asyncio.run(StreamIngestService(DatabaseSettings()).consume_batch(_config()))
    assert result.empty_batch is True
    assert result.records_written == 0
    assert events == ["poll", "close"]


def test_persisted_batch_commits_offset_after_database_write(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events: list[str] = []
    stream_id, run_id = uuid4(), uuid4()
    record = {
        "observed_at": datetime(2026, 1, 1, tzinfo=UTC),
        "payload": {"value": 4.5},
    }
    offsets = [{"topic": "worker.test", "partition": 0, "offset": 8}]

    class Source:
        async def poll_batch(self, **_kwargs):
            events.append("poll")
            return [record], offsets

        async def commit(self):
            events.append("commit")

        async def close(self):
            events.append("close")

    class Repository:
        def __init__(self, _connection):
            pass

        def get_or_create_stream(self, **_kwargs):
            events.append("stream")
            return stream_id

        def create_run(self, **_kwargs):
            events.append("run")
            return run_id

        def insert_observations(self, _run_id, _stream_id, records):
            assert len(records) == 1
            events.append("insert")
            return 1

        def complete_run(self, _run_id, _metadata, *, row_count):
            assert row_count == 1
            events.append("complete")

    @contextmanager
    def connection(_dsn):
        events.append("begin")
        yield object()
        events.append("db_close")

    monkeypatch.setattr(stream_service, "KafkaJsonSource", lambda **_kwargs: Source())
    monkeypatch.setattr(stream_service, "IngestionRepository", Repository)
    monkeypatch.setattr(stream_service, "postgres_connection", connection)

    result = asyncio.run(StreamIngestService(DatabaseSettings()).consume_batch(_config()))
    assert result.records_written == 1
    assert result.kafka_offsets == offsets
    assert events == [
        "poll",
        "begin",
        "stream",
        "run",
        "insert",
        "complete",
        "db_close",
        "commit",
        "close",
    ]


def test_worker_forwards_detect_trigger_and_truncates_offset_output(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    offsets = [{"topic": "worker.test", "partition": 0, "offset": n} for n in range(5)]
    result = StreamIngestResult(
        stream_name="worker_test",
        records_read=5,
        records_written=5,
        kafka_offsets=offsets,
        detect_run_id=uuid4(),
        alerts_created=2,
    )
    consume = Mock()

    class Service:
        def __init__(self, *, database):
            assert database == DatabaseSettings()

        async def consume_batch(self, config, **kwargs):
            consume(config, **kwargs)
            return result

    monkeypatch.setattr(worker, "StreamIngestService", Service)
    assert (
        asyncio.run(
            worker.run_once(
                "configs/streams/kafka_sample.yaml",
                max_messages=10,
                timeout_ms=100,
                detect_after=True,
                settings_path="config/settings.yaml",
                detect_config_path="config/detectors.yaml",
                group_id="override-group",
            )
        )
        == 0
    )
    assert consume.call_args.args[0].group_id == "override-group"
    assert consume.call_args.kwargs["detect_after"] is True
    payload = json.loads(capsys.readouterr().out)
    assert len(payload["kafka_offsets"]) == 3
    assert payload["kafka_offsets_total"] == 5
