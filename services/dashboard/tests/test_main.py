"""Dashboard API client and formatting tests."""

from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from unittest.mock import Mock

import httpx
import pytest

module_path = Path(__file__).resolve().parents[1] / "app" / "main.py"
spec = spec_from_file_location("dashboard_main", module_path)
assert spec is not None and spec.loader is not None
dashboard_main = module_from_spec(spec)
spec.loader.exec_module(dashboard_main)


def test_get_json_uses_api_url_and_returns_mapping(monkeypatch: pytest.MonkeyPatch) -> None:
    response = Mock()
    response.json.return_value = {"streams": []}
    get = Mock(return_value=response)
    monkeypatch.setattr(dashboard_main.httpx, "get", get)

    assert dashboard_main._get_json("/streams") == {"streams": []}
    get.assert_called_once_with("http://localhost:8000/streams", timeout=10.0)
    response.raise_for_status.assert_called_once_with()


def test_get_json_rejects_bad_response_and_propagates_http_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    response = Mock()
    response.json.return_value = ["unexpected"]
    monkeypatch.setattr(dashboard_main.httpx, "get", Mock(return_value=response))
    with pytest.raises(TypeError, match="Unexpected API response"):
        dashboard_main._get_json("/streams")

    response.raise_for_status.side_effect = httpx.HTTPStatusError(
        "bad status",
        request=httpx.Request("GET", "http://localhost:8000/streams"),
        response=httpx.Response(503),
    )
    with pytest.raises(httpx.HTTPStatusError):
        dashboard_main._get_json("/streams")


def test_alert_and_explanation_display_values() -> None:
    assert dashboard_main._stream_names([{"name": "sample_csv"}, None]) == ["sample_csv"]
    alert = {
        "observed_at": "2026-01-01T00:00:00Z",
        "score": 0.43826,
        "summary": "Anomaly",
        "alert_id": "alert-1",
        "ensemble_threshold": 0.32155,
        "value": 12.345,
        "feature_contributions": {"value": 0.25},
    }
    assert dashboard_main._alert_table_rows([None, alert]) == [
        {
            "observed_at": "2026-01-01T00:00:00Z",
            "score": 0.43826,
            "summary": "Anomaly",
            "alert_id": "alert-1",
        }
    ]
    assert dashboard_main._alert_metric_values(alert) == ("0.438", "0.322", "12.35")
    assert dashboard_main._alert_metric_values({}) == ("0.000", None, None)
