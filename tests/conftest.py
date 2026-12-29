"""Shared pytest fixtures for LOL AI Coach unit and integration tests."""

from __future__ import annotations

import logging
from pathlib import Path

import pytest

from backend.app.application_context import ApplicationContext
from backend.app.state_machine import StateMachine
from backend.config.settings import (
    AppSettings,
    CaptureSettings,
    CoachSettings,
    LeagueSettings,
    LoggingSettings,
    OverlaySettings,
    Settings,
    TTSSettings,
    VisionSettings,
)
from backend.services.event_bus import EventBus


@pytest.fixture
def test_settings(tmp_path: Path) -> Settings:
    """Provide fast, isolated settings targeting temporary directories."""
    return Settings(
        app=AppSettings(name="LOL AI Coach Test", version="0.1.0", debug=True),
        league=LeagueSettings(
            poll_interval=0.05,
            game_data_poll_interval=0.05,
            request_timeout=0.5,
        ),
        capture=CaptureSettings(
            fps=20.0,
            monitor=1,
            save_screenshots=False,
            screenshots_dir=str(tmp_path / "screenshots"),
            capture_only_foreground=True,
            capture_minimap=True,
            capture_hud=True,
            capture_scoreboard=False,
        ),
        vision=VisionSettings(
            enabled=True,
            endpoint="http://127.0.0.1:8080",
            timeout=5,
            min_analysis_interval=0.1,
        ),
        tts=TTSSettings(enabled=False),
        overlay=OverlaySettings(enabled=False),
        coach=CoachSettings(
            repeat_seconds=5,
            min_advice_interval=0.0,
            persist_history=False,
            database_path=str(tmp_path / "coach.db"),
        ),
        logging=LoggingSettings(level="DEBUG", file=str(tmp_path / "test.log")),
    )


@pytest.fixture
def test_logger() -> logging.Logger:
    """Provide an isolated null logger for tests."""
    logger = logging.getLogger("lol_ai_coach.tests")
    logger.handlers.clear()
    logger.addHandler(logging.NullHandler())
    logger.setLevel(logging.DEBUG)
    logger.propagate = False
    return logger


@pytest.fixture
def event_bus(test_logger: logging.Logger) -> EventBus:
    """Provide a fresh EventBus instance."""
    return EventBus(logger=test_logger)


@pytest.fixture
def state_machine(
    event_bus: EventBus,
    test_logger: logging.Logger,
) -> StateMachine:
    """Provide a StateMachine bound to the test EventBus."""
    return StateMachine(event_bus=event_bus, logger=test_logger)


@pytest.fixture
def app_context(
    test_settings: Settings,
    test_logger: logging.Logger,
    event_bus: EventBus,
    state_machine: StateMachine,
) -> ApplicationContext:
    """Provide a complete ApplicationContext without OS dependencies."""
    return ApplicationContext(
        settings=test_settings,
        logger=test_logger,
        event_bus=event_bus,
        state_machine=state_machine,
        window_service=None,
    )
