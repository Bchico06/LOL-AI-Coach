"""Tests for BackgroundService lifecycle and error isolation."""

from __future__ import annotations

import logging
import threading
import time

import pytest

from backend.services.background_service import BackgroundService


class _CountingService(BackgroundService):
    def __init__(
        self,
        interval: float,
        logger: logging.Logger,
        fail_first: bool = False,
    ) -> None:
        super().__init__("CountingService", interval=interval, logger=logger)
        self.events: list[str] = []
        self.step_count = 0
        self._fail_first = fail_first
        self.step_signal = threading.Event()

    def on_start(self) -> None:
        self.events.append("start")

    def step(self) -> None:
        self.step_count += 1
        self.events.append(f"step:{self.step_count}")
        if self.step_count >= 2:
            self.step_signal.set()
        if self._fail_first and self.step_count == 1:
            raise RuntimeError("transient error")

    def on_stop(self) -> None:
        self.events.append("stop")


def test_background_service_runs_and_recovers_from_step_errors(
    test_logger: logging.Logger,
) -> None:
    """Service continues executing cycles after an exception and calls hooks."""
    service = _CountingService(interval=0.01, logger=test_logger, fail_first=True)
    service.start()

    assert service.step_signal.wait(timeout=1.0)
    service.stop()

    assert not service.is_running()
    assert service.events[0] == "start"
    assert service.events[-1] == "stop"
    assert service.step_count >= 2


def test_stop_interrupts_long_sleep_immediately(
    test_logger: logging.Logger,
) -> None:
    """Calling stop() wakes the worker thread without waiting for interval."""
    service = _CountingService(interval=30.0, logger=test_logger)
    service.start()
    time.sleep(0.05)

    started_stop = time.perf_counter()
    service.stop(timeout=2.0)
    elapsed = time.perf_counter() - started_stop

    assert not service.is_running()
    assert elapsed < 0.5


def test_negative_interval_raises(test_logger: logging.Logger) -> None:
    """Negative polling intervals are rejected."""
    with pytest.raises(ValueError):
        _CountingService(interval=-1.0, logger=test_logger)
