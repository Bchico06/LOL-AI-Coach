"""Main application orchestrator managing shared context and service lifecycle."""

from __future__ import annotations

import threading
from pathlib import Path
from threading import Event as ThreadEvent

from backend.app.application_context import ApplicationContext
from backend.app.state_machine import StateMachine
from backend.capture.capture_manager import CaptureService
from backend.capture.window_detector import WindowService
from backend.coach.event_dispatcher import CoachService
from backend.config import ConfigLoader
from backend.league.champ_select import ChampSelectService
from backend.league.data_service import LeagueDataService
from backend.league.watcher import LeagueWatcher
from backend.logging.logger import LoggerFactory
from backend.overlay.overlay_manager import OverlayService
from backend.services.background_service import BackgroundService
from backend.services.event_bus import EventBus, EventType
from backend.tts.voice_manager import VoiceService
from backend.utils.updater import AutoUpdater
from backend.vision.vision_service import VisionService


class Application:
    """Orchestrates configuration, shared context, and background services.

    Keeps orchestration completely independent from League-specific business
    logic, delegating work to decoupled :class:`BackgroundService` instances
    communicating through :class:`EventBus`.
    """

    def __init__(
        self,
        config_path: str | Path = "config/settings.yaml",
        profile: str | None = None,
        context: ApplicationContext | None = None,
        services: list[BackgroundService] | None = None,
    ) -> None:
        """Initialize the application and register background services."""
        if context is None:
            settings = ConfigLoader.load(config_path, profile=profile)
            logger = LoggerFactory.create(
                name=settings.app.name,
                level=settings.logging.level,
                log_file=settings.logging.file,
            )
            event_bus = EventBus(logger=logger.getChild("EventBus"))
            state_machine = StateMachine(
                event_bus=event_bus,
                logger=logger.getChild("StateMachine"),
            )
            window_service = WindowService(
                logger=logger.getChild("WindowService"),
            )
            context = ApplicationContext(
                settings=settings,
                logger=logger,
                event_bus=event_bus,
                state_machine=state_machine,
                window_service=window_service,
            )

        self.context = context
        self.settings = context.settings
        self.logger = context.logger
        self.event_bus = context.event_bus
        self.state_machine = context.state_machine
        self._stop_event = ThreadEvent()
        self._running = False
        self.event_bus.subscribe(
            EventType.SHUTDOWN_REQUESTED,
            self._handle_shutdown_requested,
        )

        self._services: list[BackgroundService] = (
            list(services)
            if services is not None
            else self._build_default_services(context)
        )

    @property
    def services(self) -> tuple[BackgroundService, ...]:
        """Return registered background services in startup order."""
        return tuple(self._services)

    def start(self) -> None:
        """Start all registered background services."""
        if self._running:
            return

        self._stop_event.clear()
        self._running = True

        self.logger.info("=" * 60)
        self.logger.info(
            "%s v%s (profile=%s, lang=%s)",
            self.settings.app.name,
            self.settings.app.version,
            self.settings.app.profile,
            self.settings.app.language,
        )
        self.logger.info("=" * 60)
        self.logger.info("Starting application...")

        self.event_bus.emit(EventType.APP_STARTED, source="Application")

        for service in self._services:
            service.start()

        if self.settings.app.check_updates:
            self._spawn_update_check()

    def stop(self) -> None:
        """Gracefully stop all background services and shut down the app."""
        self._stop_event.set()
        if not self._running:
            return

        self._running = False
        self.logger.info("Stopping application...")
        self.event_bus.emit(EventType.APP_STOPPING, source="Application")

        for service in reversed(self._services):
            service.stop()

        self.event_bus.unsubscribe(
            EventType.SHUTDOWN_REQUESTED,
            self._handle_shutdown_requested,
        )
        self.state_machine.unbind_event_bus()
        self.logger.info("Application closed.")

    def _handle_shutdown_requested(self, _event: object) -> None:
        """Handle graceful shutdown requests emitted by System Tray or UI."""
        self.logger.info("Shutdown requested via control event.")
        self._stop_event.set()

    def run(self) -> None:
        """Run the application lifecycle until interrupted or stopped."""
        self.start()
        try:
            while not self._stop_event.is_set():
                self.state_machine.update()
                self._stop_event.wait(timeout=1.0)
        except KeyboardInterrupt:
            self.logger.info("Shutdown requested via keyboard interrupt.")
        finally:
            self.stop()

    def _spawn_update_check(self) -> None:
        """Run a non-blocking GitHub release check on a daemon thread."""

        def _check() -> None:
            updater = AutoUpdater(
                current_version=self.settings.app.version,
                github_repo=self.settings.app.github_repo,
                logger=self.context.get_logger("AutoUpdater"),
            )
            try:
                info = updater.check_for_updates()
                if info is not None and info.update_available:
                    self.logger.info(
                        "Update available: v%s -> v%s (%s)",
                        info.current_version,
                        info.latest_version,
                        info.release_url,
                    )
            finally:
                updater.close()

        threading.Thread(
            target=_check,
            name="AutoUpdater",
            daemon=True,
        ).start()

    @staticmethod
    def _build_default_services(
        context: ApplicationContext,
    ) -> list[BackgroundService]:
        """Instantiate all v1.0 background services from ``context``."""
        return [
            LeagueWatcher(context),
            ChampSelectService(context),
            LeagueDataService(context),
            CaptureService(context),
            VisionService(context),
            CoachService(context),
            VoiceService(context),
            OverlayService(context),
        ]
