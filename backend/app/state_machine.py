"""Global thread-safe state machine driven by application events."""

from __future__ import annotations

import logging
from threading import RLock

from backend.app.states import AppState
from backend.services.event_bus import Event, EventBus, EventType


class StateMachine:
    """Tracks and transitions the global :class:`AppState`.

    The state machine reacts to domain events on the :class:`EventBus` without
    depending on concrete service implementations.
    """

    _DIRECT_EVENT_TRANSITIONS: dict[EventType, AppState] = {
        EventType.CLIENT_CLOSED: AppState.WAITING_CLIENT,
        EventType.CLIENT_IDLE: AppState.CLIENT_READY,
        EventType.LOBBY_ENTERED: AppState.CLIENT_READY,
        EventType.QUEUE_STARTED: AppState.IN_QUEUE,
        EventType.CHAMP_SELECT_STARTED: AppState.CHAMP_SELECT,
        EventType.LOADING_STARTED: AppState.LOADING,
        EventType.MATCH_STARTED: AppState.IN_GAME,
        EventType.MATCH_ENDED: AppState.POST_GAME,
        EventType.APP_STOPPING: AppState.SHUTDOWN,
    }

    def __init__(
        self,
        event_bus: EventBus | None = None,
        logger: logging.Logger | None = None,
    ) -> None:
        """Initialize the state machine in :attr:`AppState.BOOTING`."""
        self._state: AppState = AppState.BOOTING
        self._lock = RLock()
        self._event_bus: EventBus | None = None
        self._logger = logger or logging.getLogger(__name__)

        if event_bus is not None:
            self.bind_event_bus(event_bus)

    @property
    def state(self) -> AppState:
        """Return the current application state."""
        return self.get_state()

    def get_state(self) -> AppState:
        """Return the current application state in a thread-safe manner."""
        with self._lock:
            return self._state

    def set_state(self, state: AppState, reason: str = "") -> bool:
        """Transition to ``state`` and publish :attr:`EventType.STATE_CHANGED`.

        Returns:
            ``True`` if the state changed, ``False`` if it was unchanged or
            rejected (e.g., attempting to leave :attr:`AppState.SHUTDOWN`).
        """
        with self._lock:
            previous = self._state
            if state == previous:
                return False

            if previous == AppState.SHUTDOWN:
                self._logger.warning(
                    "Ignored transition from SHUTDOWN to %s (reason=%s).",
                    state.name,
                    reason or "none",
                )
                return False

            self._state = state

        self._logger.info(
            "State transition: %s -> %s%s",
            previous.name,
            state.name,
            f" ({reason})" if reason else "",
        )

        if self._event_bus is not None:
            self._event_bus.emit(
                EventType.STATE_CHANGED,
                payload={
                    "previous_state": previous,
                    "current_state": state,
                    "reason": reason,
                },
                source="StateMachine",
            )

        return True

    def bind_event_bus(self, event_bus: EventBus) -> None:
        """Subscribe the state machine to lifecycle events on ``event_bus``."""
        if self._event_bus is event_bus:
            return

        if self._event_bus is not None:
            self.unbind_event_bus()

        self._event_bus = event_bus
        event_bus.subscribe(EventType.APP_STARTED, self._handle_app_started)
        event_bus.subscribe(EventType.CLIENT_DETECTED, self._handle_client_detected)
        for event_type in self._DIRECT_EVENT_TRANSITIONS:
            event_bus.subscribe(event_type, self._handle_direct_event)

    def unbind_event_bus(self) -> None:
        """Unsubscribe from the currently bound :class:`EventBus`."""
        if self._event_bus is None:
            return

        self._event_bus.unsubscribe(EventType.APP_STARTED, self._handle_app_started)
        self._event_bus.unsubscribe(
            EventType.CLIENT_DETECTED,
            self._handle_client_detected,
        )
        for event_type in self._DIRECT_EVENT_TRANSITIONS:
            self._event_bus.unsubscribe(event_type, self._handle_direct_event)
        self._event_bus = None

    def update(self) -> None:
        """Periodic maintenance hook called by the application supervisor."""

    def _handle_app_started(self, event: Event) -> None:
        """Move from BOOTING to WAITING_CLIENT when the app finishes startup."""
        if self.get_state() == AppState.BOOTING:
            self.set_state(AppState.WAITING_CLIENT, reason=event.type.value)

    def _handle_client_detected(self, event: Event) -> None:
        """Move to CLIENT_READY when the client opens from idle states."""
        if self.get_state() in (AppState.BOOTING, AppState.WAITING_CLIENT):
            self.set_state(AppState.CLIENT_READY, reason=event.type.value)

    def _handle_direct_event(self, event: Event) -> None:
        """Translate direct domain events into target application states."""
        target = self._DIRECT_EVENT_TRANSITIONS.get(event.type)
        if target is not None:
            self.set_state(target, reason=event.type.value)
