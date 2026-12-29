"""End-to-end integration tests for Application orchestration (Sprints 1-6)."""

from __future__ import annotations

import threading
from dataclasses import replace
from typing import Any

import numpy as np
from numpy.typing import NDArray

from backend.app.application import Application
from backend.app.application_context import ApplicationContext
from backend.app.states import AppState
from backend.capture.capture_manager import CaptureService
from backend.capture.models import (
    CaptureBundle,
    MonitorInfo,
    Rect,
    WindowDisplayMode,
    WindowInfo,
)
from backend.league.data_service import LeagueDataService
from backend.league.models import LeaguePhase, LeagueStatusSnapshot
from backend.league.watcher import LeagueWatcher
from backend.services.event_bus import Event, EventType
from backend.vision.vision_provider import (
    VisionAnalysis,
    VisionProvider,
    VisionThreatLevel,
)
from backend.vision.vision_service import VisionService


class _ScriptedLeagueClient:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._snapshot = LeagueStatusSnapshot(
            client_running=False,
            phase=LeaguePhase.DISCONNECTED,
        )
        self._all_game_data: dict[str, Any] | None = None

    def set_phase(
        self,
        phase: LeaguePhase,
        client_running: bool = True,
        in_game: bool = False,
        all_game_data: dict[str, Any] | None = None,
    ) -> None:
        with self._lock:
            self._snapshot = LeagueStatusSnapshot(
                client_running=client_running,
                phase=phase,
                in_game=in_game,
            )
            self._all_game_data = all_game_data

    def get_status(self) -> LeagueStatusSnapshot:
        with self._lock:
            return self._snapshot

    def get_all_game_data(self) -> dict[str, Any] | None:
        with self._lock:
            return self._all_game_data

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


class _FastVisionProvider(VisionProvider):
    @property
    def name(self) -> str:
        return "fast-test"

    def analyze(
        self,
        bundle: CaptureBundle,
        game_context: dict[str, Any] | None = None,
    ) -> VisionAnalysis:
        return VisionAnalysis(
            summary="Safe laning state",
            threat_level=VisionThreatLevel.LOW,
            confidence=0.9,
            provider=self.name,
            model="test-vlm",
        )

    def is_available(self) -> bool:
        return True


def test_application_end_to_end_match_capture_data_and_vision_pipeline(
    app_context: ApplicationContext,
) -> None:
    """Application wires Watcher -> DataService + CaptureService -> VisionService."""
    context = replace(app_context, window_service=_StaticWindowService())
    league_client = _ScriptedLeagueClient()
    watcher = LeagueWatcher(context, client_api=league_client)
    data_service = LeagueDataService(context, client_api=league_client)
    capture = CaptureService(context, screen_grabber=_FastGrabber())
    vision = VisionService(context, provider=_FastVisionProvider())

    frame_received = threading.Event()
    game_state_received = threading.Event()
    vision_received = threading.Event()
    post_game_reached = threading.Event()

    def on_frame(_event: Event) -> None:
        frame_received.set()

    def on_game_state(_event: Event) -> None:
        game_state_received.set()

    def on_vision(_event: Event) -> None:
        vision_received.set()

    def on_state(event: Event) -> None:
        if event.payload["current_state"] == AppState.POST_GAME:
            post_game_reached.set()

    context.event_bus.subscribe(EventType.FRAME_CAPTURED, on_frame)
    context.event_bus.subscribe(EventType.GAME_STATE_UPDATED, on_game_state)
    context.event_bus.subscribe(EventType.VISION_ANALYZED, on_vision)
    context.event_bus.subscribe(EventType.STATE_CHANGED, on_state)

    sample_game_data: dict[str, Any] = {
        "activePlayer": {
            "riotId": "Bautaa#LAS",
            "riotIdGameName": "Bautaa",
            "level": 6,
            "currentGold": 900.0,
            "championStats": {"currentHealth": 800.0, "maxHealth": 1000.0},
            "abilities": {"R": {"abilityLevel": 1, "displayName": "Spirit Rush"}},
        },
        "allPlayers": [
            {
                "championName": "Ahri",
                "riotId": "Bautaa#LAS",
                "riotIdGameName": "Bautaa",
                "team": "ORDER",
                "position": "MIDDLE",
                "level": 6,
                "scores": {"kills": 1, "deaths": 0, "assists": 2, "creepScore": 45},
            }
        ],
        "events": {"Events": []},
        "gameData": {"gameMode": "CLASSIC", "gameTime": 360.0, "mapNumber": 11},
    }

    app = Application(
        context=context,
        services=[watcher, data_service, capture, vision],
    )
    app.start()
    try:
        assert app.state_machine.get_state() == AppState.WAITING_CLIENT
        assert all(service.is_running() for service in app.services)

        league_client.set_phase(
            LeaguePhase.IN_PROGRESS,
            in_game=True,
            all_game_data=sample_game_data,
        )
        assert frame_received.wait(timeout=2.0)
        assert game_state_received.wait(timeout=2.0)
        assert vision_received.wait(timeout=2.0)
        assert app.state_machine.get_state() == AppState.IN_GAME
        assert data_service.latest_state is not None
        assert data_service.latest_state.active_player.champion_name == "Ahri"
        assert vision.last_analysis is not None

        league_client.set_phase(LeaguePhase.END_OF_GAME, in_game=False)
        assert post_game_reached.wait(timeout=2.0)
        assert capture.is_capturing is False
        assert data_service.is_active is False
    finally:
        app.stop()

    assert app.state_machine.get_state() == AppState.SHUTDOWN
    assert all(not service.is_running() for service in app.services)
