"""Tests for Sprint 10 OverlayStateStore, HeadlessOverlayBackend, and OverlayService."""

from __future__ import annotations

from dataclasses import replace

from backend.app.application_context import ApplicationContext
from backend.app.states import AppState
from backend.capture.models import (
    MonitorInfo,
    Rect,
    WindowDisplayMode,
    WindowInfo,
)
from backend.config.settings import OverlaySettings
from backend.domain.advice import (
    AdviceCategory,
    AdvicePriority,
    CoachingAdvice,
    MinimapAlert,
)
from backend.league.game_state import (
    ActivePlayerState,
    GameState,
    KDAScore,
    ObjectivesState,
    ObjectiveTimers,
)
from backend.overlay.overlay_manager import (
    HeadlessOverlayBackend,
    OverlayService,
    serialize_snapshot,
)
from backend.services.event_bus import EventType


class _MutableClock:
    def __init__(self, start: float = 10.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def _sample_window() -> WindowInfo:
    monitor = MonitorInfo(
        index=1,
        bounds=Rect(left=0, top=0, width=1920, height=1080),
        work_area=Rect(left=0, top=0, width=1920, height=1040),
        is_primary=True,
    )
    rect = Rect(left=0, top=0, width=1920, height=1080)
    return WindowInfo(
        hwnd=42,
        title="League of Legends (TM) Client",
        pid=999,
        process_name="League of Legends.exe",
        window_rect=rect,
        client_rect=rect,
        monitor=monitor,
        is_minimized=False,
        is_foreground=True,
        is_fullscreen=False,
        is_borderless=True,
        display_mode=WindowDisplayMode.BORDERLESS,
    )


def test_overlay_service_tracks_state_indicators_alerts_and_expiry(
    app_context: ApplicationContext,
) -> None:
    """OverlayService syncs state, window rect, indicators, alerts, and minimap."""
    clock = _MutableClock(100.0)
    overlay_cfg = OverlaySettings(enabled=True, alert_duration_seconds=5.0)
    settings = app_context.settings.model_copy(update={"overlay": overlay_cfg})
    context = replace(app_context, settings=settings)

    backend = HeadlessOverlayBackend()
    service = OverlayService(context, backend=backend, clock=clock)
    service.on_start()
    assert backend.is_running() is True

    # Move into IN_GAME and report game window
    context.event_bus.emit(EventType.MATCH_STARTED)
    context.event_bus.emit(
        EventType.GAME_WINDOW_FOUND,
        payload={"window": _sample_window()},
    )
    context.event_bus.emit(
        EventType.GAME_STATE_UPDATED,
        payload={
            "game_state": GameState(
                game_mode="CLASSIC",
                game_time=750.0,
                active_player=ActivePlayerState(
                    summoner_name="Bautaa",
                    champion_name="Viego",
                    current_gold=1420.0,
                    kda=KDAScore(kills=4, deaths=1, assists=3, creep_score=105),
                ),
                objectives=ObjectivesState(
                    timers=ObjectiveTimers(
                        next_dragon_in_seconds=45.0,
                        next_baron_in_seconds=450.0,
                    )
                ),
            )
        },
    )
    context.event_bus.emit(
        EventType.ADVICE_READY,
        payload={
            "advice": CoachingAdvice(
                rule_id="objective_dragon",
                category=AdviceCategory.OBJECTIVE,
                priority=AdvicePriority.HIGH,
                message="Prepare Dragon in 45s",
                short_text="Dragon in 45s",
                minimap_alert=MinimapAlert(
                    label="DRAGON",
                    color="#f59e0b",
                    duration_seconds=3.0,
                    x_ratio=0.66,
                    y_ratio=0.72,
                    marker_style="ward_spot",
                ),
            )
        },
    )

    snap = backend.latest_snapshot()
    assert snap is not None
    assert snap.visible is True
    assert snap.coach_state == AppState.IN_GAME
    assert snap.indicators is not None
    assert snap.indicators.champion == "Viego"
    assert snap.indicators.kda == "4/1/3"
    assert len(snap.alerts) == 1
    assert snap.alerts[0].text == "Dragon in 45s"
    assert snap.minimap_marker is not None
    assert snap.minimap_marker.label == "DRAGON"
    assert snap.minimap_marker.region.right == 1920

    serialized = serialize_snapshot(snap, overlay_cfg)
    assert serialized["coach_state"] == "IN_GAME"
    assert serialized["indicators"]["champion"] == "Viego"
    assert serialized["alerts"][0]["text"] == "Dragon in 45s"
    assert serialized["minimap_marker"]["label"] == "DRAGON"
    assert serialized["minimap_marker"]["marker_style"] == "ward_spot"
    assert serialized["minimap_marker"]["x_ratio"] == 0.66
    assert serialized["minimap_marker"]["y_ratio"] == 0.72

    # Minimap marker expires at +3s, alert expires at +5s
    clock.advance(3.5)
    service.step()
    mid_snap = service.store.snapshot()
    assert mid_snap.minimap_marker is None
    assert len(mid_snap.alerts) == 1

    clock.advance(2.5)
    service.step()
    late_snap = service.store.snapshot()
    assert late_snap.alerts == ()

    # Match ends -> overlay hides and clears
    context.event_bus.emit(EventType.MATCH_ENDED)
    end_snap = service.store.snapshot()
    assert end_snap.visible is False
    assert end_snap.indicators is None

    service.on_stop()
    assert backend.is_running() is False


def test_overlay_system_tray_commands_emit_control_events(
    app_context: ApplicationContext,
) -> None:
    """Tray actions emit TOGGLE_OVERLAY, TOGGLE_TTS, and SHUTDOWN_REQUESTED."""
    overlay_cfg = OverlaySettings(enabled=True)
    settings = app_context.settings.model_copy(update={"overlay": overlay_cfg})
    context = replace(app_context, settings=settings)

    backend = HeadlessOverlayBackend()
    service = OverlayService(context, backend=backend)
    service.on_start()

    seen: list[EventType] = []
    for ev_type in (
        EventType.TOGGLE_OVERLAY,
        EventType.TOGGLE_TTS,
        EventType.SHUTDOWN_REQUESTED,
    ):
        context.event_bus.subscribe(ev_type, lambda e: seen.append(e.type))

    context.event_bus.emit(EventType.MATCH_STARTED)
    context.event_bus.emit(
        EventType.GAME_WINDOW_FOUND,
        payload={"window": _sample_window()},
    )
    assert service.store.snapshot().visible is True

    backend.simulate_command({"action": "toggle_overlay"})
    assert service.store.snapshot().user_hidden is True
    assert service.store.snapshot().visible is False

    backend.simulate_command({"action": "toggle_overlay"})
    assert service.store.snapshot().user_hidden is False
    assert service.store.snapshot().visible is True

    backend.simulate_command({"action": "toggle_tts"})
    assert service.store.snapshot().tts_muted is True

    backend.simulate_command({"action": "quit"})
    assert seen == [
        EventType.TOGGLE_OVERLAY,
        EventType.TOGGLE_OVERLAY,
        EventType.TOGGLE_TTS,
        EventType.SHUTDOWN_REQUESTED,
    ]
    service.on_stop()
