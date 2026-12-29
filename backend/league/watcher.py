"""Background service that monitors League of Legends client and match state."""

from __future__ import annotations

from backend.app.application_context import ApplicationContext
from backend.core.interfaces.league_client import LeagueClientInterface
from backend.league.client_api import LeagueClientAPI
from backend.league.models import LeaguePhase, LeagueStatusSnapshot
from backend.services.background_service import BackgroundService
from backend.services.event_bus import EventType


class LeagueWatcher(BackgroundService):
    """Detects League of Legends lifecycle transitions and publishes events.

    This service only inspects client/game state through
    :class:`LeagueClientInterface` and emits events onto
    ``context.event_bus``. It never interacts directly with capture, vision,
    coach, voice, or overlay services.
    """

    _PHASE_TO_EVENT: dict[LeaguePhase, EventType] = {
        LeaguePhase.NONE: EventType.CLIENT_IDLE,
        LeaguePhase.TERMINATED_IN_ERROR: EventType.CLIENT_IDLE,
        LeaguePhase.FAILED_TO_LAUNCH: EventType.CLIENT_IDLE,
        LeaguePhase.LOBBY: EventType.LOBBY_ENTERED,
        LeaguePhase.CHECKED_INTO_TOURNAMENT: EventType.LOBBY_ENTERED,
        LeaguePhase.MATCHMAKING: EventType.QUEUE_STARTED,
        LeaguePhase.READY_CHECK: EventType.QUEUE_STARTED,
        LeaguePhase.CHAMP_SELECT: EventType.CHAMP_SELECT_STARTED,
        LeaguePhase.GAME_START: EventType.LOADING_STARTED,
        LeaguePhase.LOADING: EventType.LOADING_STARTED,
        LeaguePhase.RECONNECT: EventType.LOADING_STARTED,
        LeaguePhase.IN_PROGRESS: EventType.MATCH_STARTED,
        LeaguePhase.WAITING_FOR_STATS: EventType.MATCH_ENDED,
        LeaguePhase.PRE_END_OF_GAME: EventType.MATCH_ENDED,
        LeaguePhase.END_OF_GAME: EventType.MATCH_ENDED,
    }

    def __init__(
        self,
        context: ApplicationContext,
        client_api: LeagueClientInterface | None = None,
    ) -> None:
        """Initialize the watcher from the shared :class:`ApplicationContext`."""
        logger = context.get_logger("LeagueWatcher")
        super().__init__(
            name="LeagueWatcher",
            interval=context.settings.league.poll_interval,
            logger=logger,
        )
        self._context = context
        self._client_api: LeagueClientInterface = client_api or LeagueClientAPI(
            settings=context.settings.league,
            logger=context.get_logger("LeagueClientAPI"),
        )
        self._last_snapshot: LeagueStatusSnapshot | None = None

    @property
    def last_snapshot(self) -> LeagueStatusSnapshot | None:
        """Return the most recently observed League status snapshot."""
        return self._last_snapshot

    def step(self) -> None:
        """Poll League status once and emit domain events for any transition."""
        current = self._client_api.get_status()
        previous = self._last_snapshot
        self._last_snapshot = current

        if previous is None:
            self._handle_initial_snapshot(current)
            return

        self._handle_transition(previous, current)

    def on_stop(self) -> None:
        """Close the League API client when the watcher stops."""
        self._client_api.close()

    def _handle_initial_snapshot(self, current: LeagueStatusSnapshot) -> None:
        """Emit initial events on the very first poll."""
        if current.phase == LeaguePhase.DISCONNECTED:
            self._logger.info("Waiting for League Client...")
            return

        if current.client_running:
            self._emit(EventType.CLIENT_DETECTED, current)

        self._emit_phase_event(current, previous_phase=LeaguePhase.DISCONNECTED)

    def _handle_transition(
        self,
        previous: LeagueStatusSnapshot,
        current: LeagueStatusSnapshot,
    ) -> None:
        """Emit events when client availability or gameflow phase changes."""
        if previous.phase == current.phase and (
            previous.client_running == current.client_running
        ):
            return

        # Client opened or closed transitions
        if not previous.client_running and current.client_running:
            self._emit(EventType.CLIENT_DETECTED, current)

        if current.phase == LeaguePhase.DISCONNECTED:
            if previous.phase != LeaguePhase.DISCONNECTED:
                self._emit(EventType.CLIENT_CLOSED, current)
                self._emit_phase_changed(previous.phase, current)
            return

        if previous.phase != current.phase:
            self._emit_phase_event(current, previous_phase=previous.phase)

    def _emit_phase_event(
        self,
        current: LeagueStatusSnapshot,
        previous_phase: LeaguePhase,
    ) -> None:
        """Emit both the specific semantic event and generic PHASE_CHANGED."""
        event_type = self._PHASE_TO_EVENT.get(current.phase)
        if event_type is not None:
            # Avoid duplicate events for phases that map to the same state
            # (e.g., Matchmaking -> ReadyCheck or WaitingForStats -> EndOfGame).
            previous_event = self._PHASE_TO_EVENT.get(previous_phase)
            if event_type != previous_event:
                self._emit(event_type, current)

        self._emit_phase_changed(previous_phase, current)

    def _emit_phase_changed(
        self,
        previous_phase: LeaguePhase,
        current: LeagueStatusSnapshot,
    ) -> None:
        """Publish the granular PHASE_CHANGED notification."""
        self._context.event_bus.emit(
            EventType.PHASE_CHANGED,
            payload={
                "previous_phase": previous_phase,
                "current_phase": current.phase,
                "snapshot": current,
            },
            source=self.name,
        )

    def _emit(self, event_type: EventType, snapshot: LeagueStatusSnapshot) -> None:
        """Log and publish a League lifecycle event."""
        self._logger.info(
            "League event detected: %s (phase=%s, source=%s)",
            event_type.value,
            snapshot.phase.value,
            snapshot.source,
        )
        self._context.event_bus.emit(
            event_type,
            payload={"snapshot": snapshot},
            source=self.name,
        )
