"""Tests for YAML configuration loading and logger creation."""

from __future__ import annotations

import logging
from pathlib import Path

import pytest

from backend.config import ConfigLoader
from backend.logging.logger import LoggerFactory


def test_load_default_settings_yaml() -> None:
    """Default config/settings.yaml validates with all expected sections."""
    settings = ConfigLoader.load("config/settings.yaml")

    assert settings.app.name == "LOL AI Coach"
    assert settings.capture.fps == 1
    assert settings.league.poll_interval > 0
    assert settings.vision.endpoint.startswith("http://127.0.0.1:")


def test_load_minimal_yaml_uses_league_and_capture_defaults(tmp_path: Path) -> None:
    """Legacy YAML omitting league section still validates via defaults."""
    yaml_file = tmp_path / "minimal.yaml"
    yaml_file.write_text(
        """
app:
  name: Test
  version: 0.1.0
capture:
  fps: 1
  monitor: 1
vision:
  endpoint: http://127.0.0.1:8080
tts:
  enabled: true
overlay:
  enabled: true
coach:
  repeat_seconds: 10
logging:
  level: INFO
  file: logs/app.log
""".strip(),
        encoding="utf-8",
    )

    settings = ConfigLoader.load(yaml_file)

    assert settings.league.poll_interval == 2.0
    assert settings.capture.window_title == "League of Legends (TM) Client"
    assert settings.capture.save_screenshots is False


def test_load_missing_file_raises(tmp_path: Path) -> None:
    """Loading a non-existent YAML file raises FileNotFoundError."""
    with pytest.raises(FileNotFoundError):
        ConfigLoader.load(tmp_path / "does_not_exist.yaml")


def test_logger_factory_creates_handlers_once(tmp_path: Path) -> None:
    """LoggerFactory creates console + file handlers and avoids duplicates."""
    log_file = tmp_path / "nested" / "app.log"
    logger_name = f"test_logger_{tmp_path.name}"

    logger_a = LoggerFactory.create(logger_name, "debug", log_file)
    logger_b = LoggerFactory.create(logger_name, "info", log_file)

    try:
        assert logger_a is logger_b
        assert len(logger_a.handlers) == 2
        assert logger_a.level == logging.INFO
        assert logger_a.propagate is False
        logger_a.info("logger works")
        assert log_file.exists()
        assert "logger works" in log_file.read_text(encoding="utf-8")
    finally:
        for handler in list(logger_a.handlers):
            handler.close()
            logger_a.removeHandler(handler)
