"""End-to-end integration tests for the complete v1.0 Application pipeline."""

from __future__ import annotations

import threading
import wave
from dataclasses import replace
from pathlib import Path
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
from backend.coach.event_dispatcher import CoachService
from backend.config.settings import OverlaySettings, TTSSettings
from backend.league.data_service import LeagueDataService
from backend.league.models import LeaguePhase, LeagueStatusSnapshot
from backend.league.watcher import LeagueWatcher
from backend.overlay.overlay_manager import HeadlessOverlayBackend, OverlayService
from backend.services.event_bus import Event, EventType
from backend.tts.voice_manager import VoiceService
from backend.vision.vision_provider import (
    MinimapObservation,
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
            summary="Enemy jungler seen topside.",
            threat_level=VisionThreatLevel.MEDIUM,
            minimap=MinimapObservation(enemy_jungler_side="top"),
            recommended_focus="Set up bot river vision",
            confidence=0.9,
            provider=self.name,
            model="test-vlm",
        )

    def is_available(self) -> bool:
        return True


class _FastSynthesizer:
    def __init__(self, spoken_event: threading.Event) -> None:
        self.texts: list[str] = []
        self._spoken_event = spoken_event

    def is_available(self) -> bool:
        return True

    def synthesize_to_wav(self, text: str, output_path: Path) -> Path:
        self.texts.append(text)
        with wave.open(str(output_path), "wb") as writer:
            writer.setnchannels(1)
            writer.setsampwidth(2)
            writer.setframerate(16000)
            writer.writeframes(np.zeros(800, dtype=np.int16).tobytes())
        self._spoken_event.set()
        return output_path


class _SilentPlayer:
    def play(self, wav_path: Path, volume: float = 1.0) -> None:
        pass

    def stop(self) -> None:
        pass

    def is_playing(self) -> bool:
        return False


def test_application_end_to_end_full_v1_coaching_pipeline(
    app_context: ApplicationContext,
) -> None:
    """Full v1.0 flow: Watcher -> Data+Capture -> Vision -> Coach -> Voice+Overlay."""
    settings = app_context.settings.model_copy(
        update={
            "tts": TTSSettings(enabled=True, cooldown_seconds=0.0),
            "overlay": OverlaySettings(enabled=True, alert_duration_seconds=10.0),
        }
    )
    context = replace(
        app_context,
        settings=settings,
        window_service=_StaticWindowService(),
    )

    league_client = _ScriptedLeagueClient()
    spoken_event = threading.Event()
    synth = _FastSynthesizer(spoken_event)
    overlay_backend = HeadlessOverlayBackend()

    watcher = LeagueWatcher(context, client_api=league_client)
    data_service = LeagueDataService(context, client_api=league_client)
    capture = CaptureService(context, screen_grabber=_FastGrabber())
    vision = VisionService(context, provider=_FastVisionProvider())
    coach = CoachService(context)
    voice = VoiceService(context, synthesizer=synth, player=_SilentPlayer())
    overlay = OverlayService(context, backend=overlay_backend)

    advice_received = threading.Event()
    vision_received = threading.Event()
    post_game_reached = threading.Event()

    def on_advice(_event: Event) -> None:
        advice_received.set()

    def on_vision(_event: Event) -> None:
        vision_received.set()

    def on_state(event: Event) -> None:
        if event.payload["current_state"] == AppState.POST_GAME:
            post_game_reached.set()

    context.event_bus.subscribe(EventType.ADVICE_READY, on_advice)
    context.event_bus.subscribe(EventType.VISION_ANALYZED, on_vision)
    context.event_bus.subscribe(EventType.STATE_CHANGED, on_state)

    sample_game_data: dict[str, Any] = {
        "activePlayer": {
            "riotId": "Bautaa#LAS",
            "riotIdGameName": "Bautaa",
            "level": 9,
            "currentGold": 1850.0,
            "championStats": {"currentHealth": 1100.0, "maxHealth": 1200.0},
            "abilities": {"R": {"abilityLevel": 1, "displayName": "Spirit Rush"}},
        },
        "allPlayers": [
            {
                "championName": "Ahri",
                "riotId": "Bautaa#LAS",
                "riotIdGameName": "Bautaa",
                "team": "ORDER",
                "position": "MIDDLE",
                "level": 9,
                "scores": {"kills": 3, "deaths": 0, "assists": 4, "creepScore": 92},
            }
        ],
        "events": {"Events": []},
        "gameData": {"gameMode": "CLASSIC", "gameTime": 270.0, "mapNumber": 11},
    }

    app = Application(
        context=context,
        services=[watcher, data_service, capture, vision, coach, voice, overlay],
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
        assert vision_received.wait(timeout=2.0)
        assert advice_received.wait(timeout=2.0)
        assert spoken_event.wait(timeout=2.0)

        snap = overlay_backend.latest_snapshot()
        assert snap is not None
        assert snap.visible is True
        assert snap.indicators is not None
        assert snap.indicators.champion == "Ahri"
        assert len(snap.alerts) >= 1
        assert len(synth.texts) >= 1

        league_client.set_phase(LeaguePhase.END_OF_GAME, in_game=False)
        assert post_game_reached.wait(timeout=2.0)
        assert capture.is_capturing is False
        assert data_service.is_active is False
    finally:
        app.stop()

    assert app.state_machine.get_state() == AppState.SHUTDOWN
    assert all(not service.is_running() for service in app.services)
    assert overlay_backend.is_running() is False


def test_application_stops_on_shutdown_requested_event(
    app_context: ApplicationContext,
) -> None:
    """Emitting SHUTDOWN_REQUESTED from System Tray exits Application.run() cleanly."""
    app = Application(context=app_context, services=[])

    def trigger_shutdown() -> None:
        app_context.event_bus.emit(
            EventType.SHUTDOWN_REQUESTED,
            source="SystemTray",
        )

    timer = threading.Timer(0.05, trigger_shutdown)
    timer.start()
    try:
        app.run()
    finally:
        timer.cancel()

    assert app.state_machine.get_state() == AppState.SHUTDOWN
