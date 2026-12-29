"""Background service connecting EventBus signals to CoachEngine decisions."""

from __future__ import annotations

import threading

from backend.app.application_context import ApplicationContext
from backend.app.states import AppState
from backend.coach.coach_engine import CoachEngine
from backend.database.database import CoachDatabase
from backend.domain.advice import CoachingAdvice
from backend.league.game_state import GameState
from backend.services.background_service import BackgroundService
from backend.services.event_bus import Event, EventType
from backend.vision.vision_provider import VisionAnalysis


class CoachService(BackgroundService):
    """Dispatches GameState + VisionAnalysis into CoachEngine and emits ADVICE_READY.

    Communicates exclusively through ``context.event_bus`` and never imports or
    invokes TTS or Overlay services directly.
    """

    def __init__(
        self,
        context: ApplicationContext,
        coach_engine: CoachEngine | None = None,
        database: CoachDatabase | None = None,
    ) -> None:
        """Initialize CoachService from the shared :class:`ApplicationContext`."""
        logger = context.get_logger("CoachService")
        super().__init__(
            name="CoachService",
            interval=0.1,
            logger=logger,
        )
        self._context = context
        self._engine = coach_engine or CoachEngine(
            settings=context.settings.coach,
            language=context.settings.app.language,
            logger=context.get_logger("CoachEngine"),
        )
        self._owns_database = (
            database is None and context.settings.coach.persist_history
        )
        self._database: CoachDatabase | None = (
            database
            if database is not None
            else (
                CoachDatabase(context.settings.coach.database_path)
                if context.settings.coach.persist_history
                else None
            )
        )

        self._lock = threading.Lock()
        self._match_active: bool = context.state_machine.get_state() == AppState.IN_GAME
        self._latest_game_state: GameState | None = None
        self._latest_vision: VisionAnalysis | None = None
        self._has_pending_update: bool = False
        self._current_match_id: int | None = None
        self._last_advice: CoachingAdvice | None = None
        self._subscribed: bool = False
        self._subscribe_events()

    @property
    def last_advice(self) -> CoachingAdvice | None:
        """Return the most recently emitted :class:`CoachingAdvice`."""
        with self._lock:
            return self._last_advice

    @property
    def engine(self) -> CoachEngine:
        """Return the underlying :class:`CoachEngine`."""
        return self._engine

    def on_stop(self) -> None:
        """Unsubscribe from events and cleanly close database persistence."""
        self._unsubscribe_events()
        self._finish_match_record()
        if self._owns_database and self._database is not None:
            self._database.close()

    def step(self) -> None:
        """Evaluate coaching decisions whenever new state or vision arrived."""
        with self._lock:
            if not self._match_active or not self._has_pending_update:
                return
            game_state = self._latest_game_state
            vision = self._latest_vision
            self._has_pending_update = False

        advice = self._engine.decide(game_state=game_state, vision=vision)
        if advice is None:
            return

        with self._lock:
            self._last_advice = advice
            match_id = self._current_match_id

        if self._database is not None:
            try:
                if match_id is None and game_state is not None:
                    match_id = self._database.start_match(
                        champion=game_state.active_player.champion_name,
                        game_mode=game_state.game_mode,
                    )
                    with self._lock:
                        self._current_match_id = match_id
                self._database.record_advice(advice, match_id=match_id)
            except Exception:
                self._logger.exception("Failed to persist advice to database.")

        self._logger.info(
            "Advice ready [%s|%s]: %s",
            advice.priority.name,
            advice.category.value,
            advice.display_text,
        )
        self._context.event_bus.emit(
            EventType.ADVICE_READY,
            payload={
                "advice": advice,
                "game_state": game_state,
                "vision": vision,
            },
            source=self.name,
        )

    def _subscribe_events(self) -> None:
        """Bind input and match lifecycle handlers onto the event bus."""
        if self._subscribed:
            return
        bus = self._context.event_bus
        bus.subscribe(EventType.MATCH_STARTED, self._handle_match_started)
        bus.subscribe(EventType.MATCH_ENDED, self._handle_match_stopped)
        bus.subscribe(EventType.CLIENT_CLOSED, self._handle_match_stopped)
        bus.subscribe(EventType.APP_STOPPING, self._handle_match_stopped)
        bus.subscribe(EventType.GAME_STATE_UPDATED, self._handle_game_state)
        bus.subscribe(EventType.VISION_ANALYZED, self._handle_vision)
        self._subscribed = True

    def _unsubscribe_events(self) -> None:
        """Remove all event bus subscriptions."""
        if not self._subscribed:
            return
        bus = self._context.event_bus
        bus.unsubscribe(EventType.MATCH_STARTED, self._handle_match_started)
        bus.unsubscribe(EventType.MATCH_ENDED, self._handle_match_stopped)
        bus.unsubscribe(EventType.CLIENT_CLOSED, self._handle_match_stopped)
        bus.unsubscribe(EventType.APP_STOPPING, self._handle_match_stopped)
        bus.unsubscribe(EventType.GAME_STATE_UPDATED, self._handle_game_state)
        bus.unsubscribe(EventType.VISION_ANALYZED, self._handle_vision)
        self._subscribed = False

    def _handle_match_started(self, _event: Event) -> None:
        """Reset memory and enable coaching evaluation for the new match."""
        self._engine.reset_match()
        with self._lock:
            self._match_active = True
            self._latest_game_state = None
            self._latest_vision = None
            self._has_pending_update = False
            self._current_match_id = None

    def _handle_match_stopped(self, _event: Event) -> None:
        """Disable evaluation and finalize persisted match metadata."""
        with self._lock:
            self._match_active = False
            self._has_pending_update = False
            self._latest_game_state = None
            self._latest_vision = None
        self._finish_match_record()

    def _handle_game_state(self, event: Event) -> None:
        """Store the newest GameState snapshot and schedule evaluation."""
        state = event.payload.get("game_state")
        if not isinstance(state, GameState):
            return
        with self._lock:
            self._latest_game_state = state
            self._has_pending_update = True

    def _handle_vision(self, event: Event) -> None:
        """Store the newest VisionAnalysis and schedule evaluation."""
        analysis = event.payload.get("analysis")
        if not isinstance(analysis, VisionAnalysis):
            return
        with self._lock:
            self._latest_vision = analysis
            self._has_pending_update = True

    def _finish_match_record(self) -> None:
        """Close the active database match record if one was opened."""
        with self._lock:
            match_id = self._current_match_id
            self._current_match_id = None
        if match_id is not None and self._database is not None:
            try:
                self._database.end_match(match_id)
            except Exception:
                self._logger.exception("Failed to finalize match record.")
