"""Background service that builds and publishes live GameState snapshots."""

from __future__ import annotations

import threading

from backend.app.application_context import ApplicationContext
from backend.app.states import AppState
from backend.core.interfaces.league_client import LeagueClientInterface
from backend.league.client_api import LeagueClientAPI
from backend.league.game_state import GameState, GameStateBuilder
from backend.services.background_service import BackgroundService
from backend.services.event_bus import Event, EventType


class LeagueDataService(BackgroundService):
    """Polls Live Client Data API during active matches and emits GameState.

    Remains completely idle outside :attr:`AppState.IN_GAME`, subscribes to
    match lifecycle events on ``context.event_bus``, and publishes
    :attr:`EventType.GAME_STATE_UPDATED`.
    """

    def __init__(
        self,
        context: ApplicationContext,
        client_api: LeagueClientInterface | None = None,
        builder: GameStateBuilder | None = None,
    ) -> None:
        """Initialize the service from the shared :class:`ApplicationContext`."""
        logger = context.get_logger("LeagueDataService")
        super().__init__(
            name="LeagueDataService",
            interval=context.settings.league.game_data_poll_interval,
            logger=logger,
        )
        self._context = context
        self._client_api: LeagueClientInterface = client_api or LeagueClientAPI(
            settings=context.settings.league,
            logger=context.get_logger("LeagueDataAPI"),
        )
        self._builder = builder or GameStateBuilder()
        self._lock = threading.Lock()
        self._match_active: bool = context.state_machine.get_state() == AppState.IN_GAME
        self._latest_state: GameState | None = None
        self._subscribed: bool = False
        self._subscribe_events()

    @property
    def is_active(self) -> bool:
        """Return whether live match data polling is currently enabled."""
        with self._lock:
            return self._match_active

    @property
    def latest_state(self) -> GameState | None:
        """Return the most recently built :class:`GameState` snapshot."""
        with self._lock:
            return self._latest_state

    def on_stop(self) -> None:
        """Unsubscribe from events and release the League API client."""
        self._unsubscribe_events()
        self._client_api.close()

    def step(self) -> None:
        """Poll ``allgamedata`` once during an active match and emit GameState."""
        if not self.is_active:
            return

        raw_data = self._client_api.get_all_game_data()
        if raw_data is None:
            self._logger.debug("Live Client allgamedata not currently available.")
            return

        game_state = self._builder.build(raw_data)
        with self._lock:
            self._latest_state = game_state

        self._context.event_bus.emit(
            EventType.GAME_STATE_UPDATED,
            payload={"game_state": game_state},
            source=self.name,
        )

    def _subscribe_events(self) -> None:
        """Bind match lifecycle handlers onto the event bus."""
        if self._subscribed:
            return
        bus = self._context.event_bus
        bus.subscribe(EventType.MATCH_STARTED, self._handle_match_started)
        bus.subscribe(EventType.MATCH_ENDED, self._handle_match_stopped)
        bus.subscribe(EventType.CLIENT_CLOSED, self._handle_match_stopped)
        bus.subscribe(EventType.APP_STOPPING, self._handle_match_stopped)
        self._subscribed = True

    def _unsubscribe_events(self) -> None:
        """Remove match lifecycle handlers from the event bus."""
        if not self._subscribed:
            return
        bus = self._context.event_bus
        bus.unsubscribe(EventType.MATCH_STARTED, self._handle_match_started)
        bus.unsubscribe(EventType.MATCH_ENDED, self._handle_match_stopped)
        bus.unsubscribe(EventType.CLIENT_CLOSED, self._handle_match_stopped)
        bus.unsubscribe(EventType.APP_STOPPING, self._handle_match_stopped)
        self._subscribed = False

    def _handle_match_started(self, _event: Event) -> None:
        """Enable live GameState polling when a match starts."""
        with self._lock:
            self._match_active = True
        self._logger.info("Match started: live GameState polling enabled.")

    def _handle_match_stopped(self, _event: Event) -> None:
        """Pause polling and clear cached match data once a match ends."""
        with self._lock:
            was_active = self._match_active
            self._match_active = False
            self._latest_state = None
        if was_active:
            self._logger.info("Match inactive: live GameState polling paused.")
