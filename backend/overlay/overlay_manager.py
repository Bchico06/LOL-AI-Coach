"""Non-blocking transparent click-through PySide6 overlay and OverlayService."""

from __future__ import annotations

import json
import logging
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

from backend.app.application_context import ApplicationContext
from backend.app.states import AppState
from backend.capture.models import CaptureRegionType, Rect, WindowInfo
from backend.capture.regions import RegionCalculator
from backend.config.settings import OverlaySettings
from backend.domain.advice import AdvicePriority, CoachingAdvice
from backend.league.game_state import GameState
from backend.services.background_service import BackgroundService
from backend.services.event_bus import Event, EventType

_PRIORITY_COLORS: dict[AdvicePriority, str] = {
    AdvicePriority.LOW: "#64748b",
    AdvicePriority.MEDIUM: "#38bdf8",
    AdvicePriority.HIGH: "#f59e0b",
    AdvicePriority.CRITICAL: "#ef4444",
}

_STATE_COLORS: dict[AppState, str] = {
    AppState.BOOTING: "#94a3b8",
    AppState.WAITING_CLIENT: "#94a3b8",
    AppState.CLIENT_READY: "#38bdf8",
    AppState.IN_QUEUE: "#a855f7",
    AppState.CHAMP_SELECT: "#f59e0b",
    AppState.LOADING: "#f59e0b",
    AppState.IN_GAME: "#22c55e",
    AppState.POST_GAME: "#38bdf8",
    AppState.SHUTDOWN: "#ef4444",
}


@dataclass(frozen=True, slots=True)
class OverlayAlert:
    """Visual coaching toast card displayed on the overlay."""

    advice_id: str
    text: str
    priority: AdvicePriority
    category: str
    color: str
    expires_at: float


@dataclass(frozen=True, slots=True)
class OverlayMinimapMarker:
    """Highlight badge or exact target pin drawn over the game's minimap region."""

    label: str
    color: str
    region: Rect
    expires_at: float
    x_ratio: float | None = None
    y_ratio: float | None = None
    marker_style: str = "border"


@dataclass(frozen=True, slots=True)
class OverlayIndicators:
    """Compact tactical HUD metrics synced from authoritative GameState."""

    champion: str
    game_time: str
    kda: str
    cs: int
    gold: int
    next_dragon_s: float | None = None
    next_baron_s: float | None = None


@dataclass(frozen=True, slots=True)
class OverlaySnapshot:
    """Immutable frame snapshot consumed by the overlay renderer."""

    coach_state: AppState
    alerts: tuple[OverlayAlert, ...]
    minimap_marker: OverlayMinimapMarker | None
    indicators: OverlayIndicators | None
    target_rect: Rect | None
    visible: bool
    user_hidden: bool = False
    tts_muted: bool = False


class OverlayStateStore:
    """Thread-safe view-model storing live alerts, indicators, and window geometry."""

    def __init__(
        self,
        max_alerts: int = 3,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        """Initialize the store with default idle state."""
        self._lock = threading.Lock()
        self._clock = clock
        self._max_alerts = max_alerts
        self._coach_state: AppState = AppState.BOOTING
        self._alerts: list[OverlayAlert] = []
        self._minimap_marker: OverlayMinimapMarker | None = None
        self._indicators: OverlayIndicators | None = None
        self._target_rect: Rect | None = None
        self._visible: bool = False
        self._user_hidden: bool = False
        self._tts_muted: bool = False

    def toggle_user_hidden(self, hidden: bool | None = None) -> bool:
        """Toggle or explicitly set user-controlled overlay visibility override."""
        with self._lock:
            self._user_hidden = (
                bool(hidden) if isinstance(hidden, bool) else not self._user_hidden
            )
            return self._user_hidden

    def set_tts_muted(self, muted: bool | None = None) -> bool:
        """Toggle or explicitly record TTS mute state for tray menu sync."""
        with self._lock:
            self._tts_muted = (
                bool(muted) if isinstance(muted, bool) else not self._tts_muted
            )
            return self._tts_muted

    def set_coach_state(self, state: AppState) -> None:
        """Update displayed coach lifecycle state."""
        with self._lock:
            self._coach_state = state
            if state != AppState.IN_GAME:
                self._visible = False
                self._alerts.clear()
                self._minimap_marker = None
                self._indicators = None

    def set_target_window(self, window: WindowInfo | None) -> None:
        """Sync overlay bounds with the game window client area."""
        with self._lock:
            if window is None or not window.is_capturable:
                self._target_rect = None
                self._visible = False
            else:
                self._target_rect = window.client_rect
                self._visible = self._coach_state == AppState.IN_GAME

    def set_indicators(self, game_state: GameState) -> None:
        """Update HUD metric indicators from the latest :class:`GameState`."""
        player = game_state.active_player
        indicators = OverlayIndicators(
            champion=player.champion_name or "Champion",
            game_time=game_state.formatted_time,
            kda=f"{player.kda.kills}/{player.kda.deaths}/{player.kda.assists}",
            cs=player.kda.creep_score,
            gold=int(player.current_gold),
            next_dragon_s=game_state.objectives.timers.next_dragon_in_seconds,
            next_baron_s=game_state.objectives.timers.next_baron_in_seconds,
        )
        with self._lock:
            self._indicators = indicators

    def push_advice(
        self,
        advice: CoachingAdvice,
        alert_duration: float,
        region_calculator: RegionCalculator,
    ) -> None:
        """Add an alert banner and optional minimap highlight from ``advice``."""
        now = self._clock()
        alert = OverlayAlert(
            advice_id=advice.advice_id,
            text=advice.display_text,
            priority=advice.priority,
            category=advice.category.value,
            color=_PRIORITY_COLORS.get(advice.priority, "#38bdf8"),
            expires_at=now + alert_duration,
        )
        with self._lock:
            self._alerts.append(alert)
            if len(self._alerts) > self._max_alerts:
                self._alerts = self._alerts[-self._max_alerts :]

            if advice.minimap_alert is not None and self._target_rect is not None:
                minimap_rect = region_calculator.resolve(
                    self._target_rect,
                    CaptureRegionType.MINIMAP,
                )
                self._minimap_marker = OverlayMinimapMarker(
                    label=advice.minimap_alert.label,
                    color=advice.minimap_alert.color,
                    region=minimap_rect,
                    expires_at=now + advice.minimap_alert.duration_seconds,
                    x_ratio=advice.minimap_alert.x_ratio,
                    y_ratio=advice.minimap_alert.y_ratio,
                    marker_style=advice.minimap_alert.marker_style,
                )

    def prune_expired(self) -> None:
        """Drop expired alerts and minimap markers."""
        now = self._clock()
        with self._lock:
            self._alerts = [a for a in self._alerts if a.expires_at > now]
            if (
                self._minimap_marker is not None
                and self._minimap_marker.expires_at <= now
            ):
                self._minimap_marker = None

    def snapshot(self) -> OverlaySnapshot:
        """Return an immutable snapshot safe for cross-thread rendering."""
        self.prune_expired()
        with self._lock:
            return OverlaySnapshot(
                coach_state=self._coach_state,
                alerts=tuple(self._alerts),
                minimap_marker=self._minimap_marker,
                indicators=self._indicators,
                target_rect=self._target_rect,
                visible=self._visible and not self._user_hidden,
                user_hidden=self._user_hidden,
                tts_muted=self._tts_muted,
            )


TrayCommandCallback = Callable[[dict[str, Any]], None]


class OverlayBackendInterface(Protocol):
    """Contract for GUI or headless overlay rendering backends."""

    def start(
        self,
        store: OverlayStateStore,
        settings: OverlaySettings,
        on_command: TrayCommandCallback | None = None,
    ) -> None:
        """Start rendering snapshots from ``store`` without blocking caller."""
        ...

    def stop(self) -> None:
        """Shut down the overlay window/loop cleanly."""
        ...

    def is_running(self) -> bool:
        """Return whether the overlay renderer is currently active."""
        ...


class HeadlessOverlayBackend:
    """No-GUI overlay backend useful for tests and headless environments."""

    def __init__(self) -> None:
        """Initialize headless tracker."""
        self._running = False
        self._store: OverlayStateStore | None = None
        self._on_command: TrayCommandCallback | None = None

    def start(
        self,
        store: OverlayStateStore,
        settings: OverlaySettings,
        on_command: TrayCommandCallback | None = None,
    ) -> None:
        """Mark backend as running and retain the state store."""
        self._store = store
        self._on_command = on_command
        self._running = True

    def simulate_command(self, command: dict[str, Any]) -> None:
        """Invoke the registered tray command callback (for testing)."""
        if self._on_command is not None:
            self._on_command(command)

    def stop(self) -> None:
        """Mark backend as stopped."""
        self._running = False

    def is_running(self) -> bool:
        """Return whether the backend is active."""
        return self._running

    def latest_snapshot(self) -> OverlaySnapshot | None:
        """Return the latest rendered snapshot if started."""
        return self._store.snapshot() if self._store is not None else None


def serialize_snapshot(
    snapshot: OverlaySnapshot,
    settings: OverlaySettings,
) -> dict[str, Any]:
    """Serialize an :class:`OverlaySnapshot` into a JSON-compatible payload."""
    target_rect = (
        {
            "left": snapshot.target_rect.left,
            "top": snapshot.target_rect.top,
            "width": snapshot.target_rect.width,
            "height": snapshot.target_rect.height,
        }
        if snapshot.target_rect is not None
        else None
    )
    indicators = (
        {
            "champion": snapshot.indicators.champion,
            "game_time": snapshot.indicators.game_time,
            "kda": snapshot.indicators.kda,
            "cs": snapshot.indicators.cs,
            "gold": snapshot.indicators.gold,
            "next_dragon_s": snapshot.indicators.next_dragon_s,
            "next_baron_s": snapshot.indicators.next_baron_s,
        }
        if snapshot.indicators is not None
        else None
    )
    minimap_marker = (
        {
            "label": snapshot.minimap_marker.label,
            "color": snapshot.minimap_marker.color,
            "x_ratio": snapshot.minimap_marker.x_ratio,
            "y_ratio": snapshot.minimap_marker.y_ratio,
            "marker_style": snapshot.minimap_marker.marker_style,
            "region": {
                "left": snapshot.minimap_marker.region.left,
                "top": snapshot.minimap_marker.region.top,
                "width": snapshot.minimap_marker.region.width,
                "height": snapshot.minimap_marker.region.height,
            },
        }
        if snapshot.minimap_marker is not None
        else None
    )
    return {
        "coach_state": snapshot.coach_state.name,
        "state_color": _STATE_COLORS.get(snapshot.coach_state, "#38bdf8"),
        "visible": snapshot.visible,
        "user_hidden": snapshot.user_hidden,
        "tts_muted": snapshot.tts_muted,
        "opacity": settings.opacity,
        "show_indicators": settings.show_indicators,
        "show_minimap_alerts": settings.show_minimap_alerts,
        "target_rect": target_rect,
        "indicators": indicators,
        "alerts": [
            {
                "advice_id": alert.advice_id,
                "text": alert.text,
                "color": alert.color,
                "priority": int(alert.priority),
            }
            for alert in snapshot.alerts
        ],
        "minimap_marker": minimap_marker,
    }


class PySide6OverlayBackend:
    """Transparent, frameless, always-on-top, click-through PySide6 overlay.

    Spawns :mod:`backend.overlay.qt_runner` as a dedicated child process so Qt
    always runs on its own main thread without blocking or conflicting with
    Win32 DPI initialization.
    """

    def __init__(self, logger: logging.Logger | None = None) -> None:
        """Initialize the PySide6 overlay process controller."""
        self._logger = logger or logging.getLogger(__name__)
        self._process: subprocess.Popen[str] | None = None
        self._pump_thread: threading.Thread | None = None
        self._cmd_thread: threading.Thread | None = None
        self._stop_event = threading.Event()

    def start(
        self,
        store: OverlayStateStore,
        settings: OverlaySettings,
        on_command: TrayCommandCallback | None = None,
    ) -> None:
        """Launch the PySide6 overlay + System Tray child process."""
        if self.is_running():
            return

        self._stop_event.clear()
        try:
            self._process = subprocess.Popen(
                [sys.executable, "-m", "backend.overlay.qt_runner"],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
            )
        except OSError as exc:
            self._logger.warning("Could not start PySide6 overlay process: %s", exc)
            self._process = None
            return

        self._pump_thread = threading.Thread(
            target=self._pump_snapshots,
            args=(store, settings),
            name="PySide6OverlayPump",
            daemon=True,
        )
        self._pump_thread.start()

        if on_command is not None:
            self._cmd_thread = threading.Thread(
                target=self._read_commands,
                args=(on_command,),
                name="PySide6TrayCommands",
                daemon=True,
            )
            self._cmd_thread.start()

    def stop(self) -> None:
        """Gracefully terminate the PySide6 overlay child process."""
        self._stop_event.set()

        if self._pump_thread is not None and self._pump_thread.is_alive():
            self._pump_thread.join(timeout=1.5)

        proc = self._process
        self._process = None
        if proc is None:
            return

        try:
            if proc.stdin is not None and not proc.stdin.closed:
                proc.stdin.write('{"command":"quit"}\n')
                proc.stdin.flush()
                proc.stdin.close()
        except OSError:
            pass

        try:
            proc.wait(timeout=2.0)
        except subprocess.TimeoutExpired:
            proc.terminate()
            try:
                proc.wait(timeout=1.0)
            except subprocess.TimeoutExpired:
                proc.kill()

        if self._cmd_thread is not None and self._cmd_thread.is_alive():
            self._cmd_thread.join(timeout=1.0)

    def _read_commands(self, on_command: TrayCommandCallback) -> None:
        """Read newline-delimited JSON tray commands from child stdout."""
        proc = self._process
        if proc is None or proc.stdout is None:
            return
        try:
            for raw_line in proc.stdout:
                if self._stop_event.is_set():
                    break
                line = raw_line.strip()
                if not line:
                    continue
                try:
                    cmd = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(cmd, dict):
                    try:
                        on_command(cmd)
                    except Exception:
                        self._logger.exception("Error handling tray command: %s", cmd)
        except OSError:
            pass

    def is_running(self) -> bool:
        """Return whether the PySide6 overlay child process is alive."""
        return self._process is not None and self._process.poll() is None

    def _pump_snapshots(
        self,
        store: OverlayStateStore,
        settings: OverlaySettings,
    ) -> None:
        """Stream serialized overlay snapshots to the child process stdin."""
        interval = max(0.02, 1.0 / settings.refresh_hz)
        last_payload = ""

        while not self._stop_event.is_set():
            proc = self._process
            if proc is None or proc.poll() is not None or proc.stdin is None:
                break

            payload = json.dumps(
                serialize_snapshot(store.snapshot(), settings),
                separators=(",", ":"),
            )
            if payload != last_payload:
                try:
                    proc.stdin.write(f"{payload}\n")
                    proc.stdin.flush()
                    last_payload = payload
                except OSError:
                    break

            self._stop_event.wait(timeout=interval)


class OverlayService(BackgroundService):
    """Subscribes to EventBus updates and feeds the non-blocking GUI overlay."""

    def __init__(
        self,
        context: ApplicationContext,
        backend: OverlayBackendInterface | None = None,
        region_calculator: RegionCalculator | None = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        """Initialize OverlayService from :class:`ApplicationContext`."""
        logger = context.get_logger("OverlayService")
        super().__init__(
            name="OverlayService",
            interval=0.25,
            logger=logger,
        )
        self._context = context
        self._store = OverlayStateStore(clock=clock)
        self._store.set_coach_state(context.state_machine.get_state())
        self._regions = region_calculator or RegionCalculator()
        self._backend: OverlayBackendInterface = backend or PySide6OverlayBackend(
            logger=logger
        )
        self._subscribed = False
        self._subscribe_events()

    @property
    def store(self) -> OverlayStateStore:
        """Expose the overlay state store for inspection and testing."""
        return self._store

    def on_start(self) -> None:
        """Start the configured overlay rendering backend if enabled."""
        if self._context.settings.overlay.enabled:
            self._backend.start(
                self._store,
                self._context.settings.overlay,
                on_command=self._handle_tray_command,
            )

    def on_stop(self) -> None:
        """Unsubscribe from events and shut down the overlay backend."""
        self._unsubscribe_events()
        self._backend.stop()

    def step(self) -> None:
        """Periodically prune expired alerts and minimap markers."""
        self._store.prune_expired()

    def _subscribe_events(self) -> None:
        """Subscribe to state, window, game data, and advice events."""
        if self._subscribed:
            return
        bus = self._context.event_bus
        bus.subscribe(EventType.STATE_CHANGED, self._handle_state_changed)
        bus.subscribe(EventType.GAME_WINDOW_FOUND, self._handle_window_found)
        bus.subscribe(EventType.GAME_WINDOW_LOST, self._handle_window_lost)
        bus.subscribe(EventType.GAME_STATE_UPDATED, self._handle_game_state)
        bus.subscribe(EventType.ADVICE_READY, self._handle_advice_ready)
        bus.subscribe(EventType.TOGGLE_OVERLAY, self._handle_toggle_overlay)
        bus.subscribe(EventType.TOGGLE_TTS, self._handle_toggle_tts)
        bus.subscribe(EventType.MATCH_ENDED, self._handle_window_lost)
        bus.subscribe(EventType.CLIENT_CLOSED, self._handle_window_lost)
        self._subscribed = True

    def _unsubscribe_events(self) -> None:
        """Remove all event bus subscriptions."""
        if not self._subscribed:
            return
        bus = self._context.event_bus
        bus.unsubscribe(EventType.STATE_CHANGED, self._handle_state_changed)
        bus.unsubscribe(EventType.GAME_WINDOW_FOUND, self._handle_window_found)
        bus.unsubscribe(EventType.GAME_WINDOW_LOST, self._handle_window_lost)
        bus.unsubscribe(EventType.GAME_STATE_UPDATED, self._handle_game_state)
        bus.unsubscribe(EventType.ADVICE_READY, self._handle_advice_ready)
        bus.unsubscribe(EventType.TOGGLE_OVERLAY, self._handle_toggle_overlay)
        bus.unsubscribe(EventType.TOGGLE_TTS, self._handle_toggle_tts)
        bus.unsubscribe(EventType.MATCH_ENDED, self._handle_window_lost)
        bus.unsubscribe(EventType.CLIENT_CLOSED, self._handle_window_lost)
        self._subscribed = False

    def _handle_state_changed(self, event: Event) -> None:
        state = event.payload.get("current_state")
        if isinstance(state, AppState):
            self._store.set_coach_state(state)

    def _handle_window_found(self, event: Event) -> None:
        window = event.payload.get("window")
        if isinstance(window, WindowInfo):
            self._store.set_target_window(window)

    def _handle_window_lost(self, _event: Event) -> None:
        self._store.set_target_window(None)

    def _handle_game_state(self, event: Event) -> None:
        game_state = event.payload.get("game_state")
        if isinstance(game_state, GameState):
            self._store.set_indicators(game_state)

    def _handle_advice_ready(self, event: Event) -> None:
        advice = event.payload.get("advice")
        if isinstance(advice, CoachingAdvice):
            self._store.push_advice(
                advice=advice,
                alert_duration=self._context.settings.overlay.alert_duration_seconds,
                region_calculator=self._regions,
            )

    def _handle_toggle_overlay(self, event: Event) -> None:
        hidden = event.payload.get("hidden")
        new_hidden = self._store.toggle_user_hidden(
            hidden=hidden if isinstance(hidden, bool) else None
        )
        self._logger.info(
            "Overlay %s by user.",
            "hidden" if new_hidden else "shown",
        )

    def _handle_toggle_tts(self, event: Event) -> None:
        muted = event.payload.get("muted")
        self._store.set_tts_muted(muted=muted if isinstance(muted, bool) else None)

    def _handle_tray_command(self, command: dict[str, Any]) -> None:
        """Translate System Tray commands into decoupled EventBus events."""
        action = str(command.get("action", "")).strip().lower()
        if action == "toggle_overlay":
            self._context.event_bus.emit(
                EventType.TOGGLE_OVERLAY,
                source="SystemTray",
            )
        elif action == "toggle_tts":
            self._context.event_bus.emit(
                EventType.TOGGLE_TTS,
                source="SystemTray",
            )
        elif action == "quit":
            self._context.event_bus.emit(
                EventType.SHUTDOWN_REQUESTED,
                source="SystemTray",
            )
