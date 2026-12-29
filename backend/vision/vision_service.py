"""Background service orchestrating asynchronous visual analysis of game frames."""

from __future__ import annotations

import threading
import time
from typing import Any

from backend.app.application_context import ApplicationContext
from backend.capture.models import CaptureBundle
from backend.services.background_service import BackgroundService
from backend.services.event_bus import Event, EventType
from backend.vision.llama_client import LlamaServerError
from backend.vision.parser import VisionParseError
from backend.vision.qwen_provider import QwenProvider
from backend.vision.vision_provider import VisionAnalysis, VisionProvider


class VisionService(BackgroundService):
    """Consumes captured frames and publishes structured visual analyses.

    Uses a single-slot latest-frame buffer so slower local VLM inference never
    accumulates a backlog of stale screenshots.
    """

    def __init__(
        self,
        context: ApplicationContext,
        provider: VisionProvider | None = None,
    ) -> None:
        """Initialize VisionService from the shared :class:`ApplicationContext`."""
        logger = context.get_logger("VisionService")
        super().__init__(
            name="VisionService",
            interval=0.05,
            logger=logger,
        )
        self._context = context
        self._provider: VisionProvider = provider or QwenProvider(
            settings=context.settings.vision,
            language=context.settings.app.language,
            logger=context.get_logger("QwenProvider"),
        )
        self._lock = threading.Lock()
        self._pending_bundle: CaptureBundle | None = None
        self._game_context: dict[str, Any] | None = None
        self._last_analysis: VisionAnalysis | None = None
        self._last_analysis_monotonic: float = 0.0
        self._consecutive_errors: int = 0
        self._subscribed: bool = False
        self._subscribe_events()

    @property
    def last_analysis(self) -> VisionAnalysis | None:
        """Return the latest completed :class:`VisionAnalysis`."""
        with self._lock:
            return self._last_analysis

    def on_stop(self) -> None:
        """Unsubscribe from events and close the vision provider."""
        self._unsubscribe_events()
        self._provider.close()

    def step(self) -> None:
        """Analyze the latest queued frame when the throttle interval allows."""
        if not self._context.settings.vision.enabled:
            return

        now = time.monotonic()
        min_interval = self._context.settings.vision.min_analysis_interval

        with self._lock:
            if self._pending_bundle is None:
                return
            if (
                self._last_analysis_monotonic > 0.0
                and (now - self._last_analysis_monotonic) < min_interval
            ):
                return
            bundle = self._pending_bundle
            self._pending_bundle = None
            game_context = (
                dict(self._game_context) if self._game_context is not None else None
            )

        try:
            analysis = self._provider.analyze(bundle, game_context=game_context)
        except (LlamaServerError, VisionParseError) as exc:
            self._consecutive_errors += 1
            if self._consecutive_errors == 1 or self._consecutive_errors % 10 == 0:
                self._logger.warning(
                    "Vision analysis failed (attempt #%d): %s",
                    self._consecutive_errors,
                    exc,
                )
            with self._lock:
                self._last_analysis_monotonic = time.monotonic()
            return

        self._consecutive_errors = 0
        with self._lock:
            self._last_analysis = analysis
            self._last_analysis_monotonic = time.monotonic()

        self._logger.debug(
            "Vision analysis completed in %.1f ms (threat=%s, teamfight=%s).",
            analysis.latency_ms,
            analysis.threat_level.value,
            analysis.in_teamfight,
        )

        self._context.event_bus.emit(
            EventType.VISION_ANALYZED,
            payload={
                "analysis": analysis,
                "bundle": bundle,
                "provider": self._provider.name,
            },
            source=self.name,
        )

    def _subscribe_events(self) -> None:
        """Subscribe to frame capture, game state, and match teardown events."""
        if self._subscribed:
            return
        bus = self._context.event_bus
        bus.subscribe(EventType.FRAME_CAPTURED, self._handle_frame_captured)
        bus.subscribe(EventType.GAME_STATE_UPDATED, self._handle_game_state_updated)
        bus.subscribe(EventType.MATCH_ENDED, self._handle_match_inactive)
        bus.subscribe(EventType.CLIENT_CLOSED, self._handle_match_inactive)
        bus.subscribe(EventType.APP_STOPPING, self._handle_match_inactive)
        self._subscribed = True

    def _unsubscribe_events(self) -> None:
        """Remove all event bus subscriptions."""
        if not self._subscribed:
            return
        bus = self._context.event_bus
        bus.unsubscribe(EventType.FRAME_CAPTURED, self._handle_frame_captured)
        bus.unsubscribe(EventType.GAME_STATE_UPDATED, self._handle_game_state_updated)
        bus.unsubscribe(EventType.MATCH_ENDED, self._handle_match_inactive)
        bus.unsubscribe(EventType.CLIENT_CLOSED, self._handle_match_inactive)
        bus.unsubscribe(EventType.APP_STOPPING, self._handle_match_inactive)
        self._subscribed = False

    def _handle_frame_captured(self, event: Event) -> None:
        """Replace any unanalyzed frame with the newest CaptureBundle."""
        bundle = event.payload.get("bundle")
        if not isinstance(bundle, CaptureBundle):
            return
        with self._lock:
            self._pending_bundle = bundle

    def _handle_game_state_updated(self, event: Event) -> None:
        """Cache compact API context to enrich subsequent visual prompts."""
        game_state = event.payload.get("game_state")
        if game_state is None or not hasattr(game_state, "to_prompt_context"):
            return
        compact = game_state.to_prompt_context()
        if isinstance(compact, dict):
            with self._lock:
                self._game_context = compact

    def _handle_match_inactive(self, _event: Event) -> None:
        """Drop pending frames and match context once the game ends."""
        with self._lock:
            self._pending_bundle = None
            self._game_context = None
            self._last_analysis_monotonic = 0.0
