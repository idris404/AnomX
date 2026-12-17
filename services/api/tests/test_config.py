"""API settings path resolution tests."""

from pathlib import Path
from unittest.mock import patch

from anomx.config.loader import load_app_settings
from app.config import Settings


def test_default_settings_load_from_api_directory(monkeypatch) -> None:
    root = Path(__file__).resolve().parents[3]
    monkeypatch.chdir(root / "services" / "api")
    settings = Settings()

    with patch("app.config.load_app_settings", wraps=load_app_settings) as load:
        settings.database_settings()
        settings.alerting_settings()

    assert load.call_count == 2
    assert all(call.args[0] == root / "config/settings.yaml" for call in load.call_args_list)
