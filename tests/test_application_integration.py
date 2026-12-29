"""End-to-end integration tests for Application orchestration."""

from __future__ import annotations

import threading
from dataclasses import replace

import numpy as np
from numpy.typing import NDArray

from backend.app.application import Application
from backend.app.application_context import ApplicationContext
from backend.app.states import AppState
from backend.capture.capture_manager import CaptureService
from backend.capture.models import (
    MonitorInfo,
    Rect,
    WindowDisplayMode,
    WindowInfo,
)
from backend.league.models import LeaguePhase, LeagueStatusSnapshot
from backend.league.watcher import LeagueWatcher
from backend.services.event_bus import Event, EventType


class _ScriptedLeagueClient:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._snapshot = LeagueStatusSnapshot(
            client_running=False,
            phase=LeaguePhase.DISCONNECTED,
        )

    def set_phase(
        self,
        phase: LeaguePhase,
        client_running: bool = True,
        in_game: bool = False,
    ) -> None:
        with self._lock:
            self._snapshot = LeagueStatusSnapshot(
                client_running=client_running,
                phase=phase,
                in_game=in_game,
            )

    def get_status(self) -> LeagueStatusSnapshot:
        with self._lock:
            return self._snapshot

    def close(self) -> None:
        pass


class _StaticWindowService:
    def __init__(self) -> None:
        monitor = MonitorInfo(
            index=1,
            bounds=Rect(left=0, top=0, width=1920, height=1080),
            work_area=Rect(left=0, top=0, width=1920, height=1040),
            is_primary=True,
        )
        self._window = WindowInfo(
            hwnd=777,
            title="League of Legends (TM) Client",
            pid=9001,
            process_name="League of Legends.exe",
            window_rect=Rect(left=0, top=0, width=1920, height=1080),
            client_rect=Rect(left=0, top=0, width=1920, height=1080),
            monitor=monitor,
            is_minimized=False,
            is_foreground=True,
            is_fullscreen=False,
            is_borderless=True,
            display_mode=WindowDisplayMode.BORDERLESS,
        )

    def find_game_window(
        self,
        title: str | None = None,
        process_name: str | None = None,
    ) -> WindowInfo | None:
        return self._window

    def get_window_info(self, hwnd: int) -> WindowInfo | None:
        return self._window if hwnd == 777 else None

    def list_monitors(self) -> list[MonitorInfo]:
        return [self._window.monitor]


class _FastGrabber:
    def grab(self, rect: Rect) -> NDArray[np.uint8]:
        return np.zeros((rect.height, rect.width, 3), dtype=np.uint8)

    def close(self) -> None:
        pass


def test_application_end_to_end_match_capture_pipeline(
    app_context: ApplicationContext,
) -> None:
    """Application wires LeagueWatcher -> EventBus -> StateMachine -> CaptureService."""
    context = replace(app_context, window_service=_StaticWindowService())
    league_client = _ScriptedLeagueClient()
    watcher = LeagueWatcher(context, client_api=league_client)
    capture = CaptureService(context, screen_grabber=_FastGrabber())

    frame_received = threading.Event()
    post_game_reached = threading.Event()

    def on_frame(_event: Event) -> None:
        frame_received.set()

    def on_state(event: Event) -> None:
        if event.payload["current_state"] == AppState.POST_GAME:
            post_game_reached.set()

    context.event_bus.subscribe(EventType.FRAME_CAPTURED, on_frame)
    context.event_bus.subscribe(EventType.STATE_CHANGED, on_state)

    app = Application(context=context, services=[watcher, capture])
    app.start()
    try:
        assert app.state_machine.get_state() == AppState.WAITING_CLIENT
        assert all(service.is_running() for service in app.services)

        league_client.set_phase(LeaguePhase.IN_PROGRESS, in_game=True)
        assert frame_received.wait(timeout=2.0)
        assert app.state_machine.get_state() == AppState.IN_GAME

        league_client.set_phase(LeaguePhase.END_OF_GAME, in_game=False)
        assert post_game_reached.wait(timeout=2.0)
        assert capture.is_capturing is False
    finally:
        app.stop()

    assert app.state_machine.get_state() == AppState.SHUTDOWN
    assert all(not service.is_running() for service in app.services)
