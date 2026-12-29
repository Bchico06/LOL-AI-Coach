"""Thread-safe publish/subscribe event bus for decoupled service communication."""

from __future__ import annotations

import logging
from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from threading import RLock
from typing import Any


class EventType(StrEnum):
    """Canonical event types exchanged between application modules."""

    # Application lifecycle and global state
    APP_STARTED = "app.started"
    APP_STOPPING = "app.stopping"
    STATE_CHANGED = "state.changed"

    # League client and match lifecycle
    CLIENT_DETECTED = "league.client_detected"
    CLIENT_CLOSED = "league.client_closed"
    CLIENT_IDLE = "league.client_idle"
    LOBBY_ENTERED = "league.lobby_entered"
    QUEUE_STARTED = "league.queue_started"
    CHAMP_SELECT_STARTED = "league.champ_select_started"
    LOADING_STARTED = "league.loading_started"
    MATCH_STARTED = "league.match_started"
    MATCH_ENDED = "league.match_ended"
    PHASE_CHANGED = "league.phase_changed"
    GAME_STATE_UPDATED = "league.game_state_updated"

    # Window and capture events
    GAME_WINDOW_FOUND = "window.game_found"
    GAME_WINDOW_LOST = "window.game_lost"
    FRAME_CAPTURED = "capture.frame_captured"

    # Future coaching pipeline events
    VISION_ANALYZED = "vision.analyzed"
    ADVICE_READY = "coach.advice_ready"

    # Interactive user control events (e.g., System Tray)
    TOGGLE_TTS = "control.toggle_tts"
    TOGGLE_OVERLAY = "control.toggle_overlay"
    SHUTDOWN_REQUESTED = "control.shutdown_requested"


@dataclass(frozen=True, slots=True)
class Event:
    """Immutable message dispatched through the :class:`EventBus`."""

    type: EventType
    payload: dict[str, Any] = field(default_factory=dict)
    source: str = ""
    timestamp: datetime = field(default_factory=lambda: datetime.now(UTC))


EventHandler = Callable[[Event], None]


class EventBus:
    """Thread-safe in-process event bus.

    Services subscribe to :class:`EventType` values and publish :class:`Event`
    instances without holding direct references to each other.
    """

    def __init__(self, logger: logging.Logger | None = None) -> None:
        """Initialize an empty event bus.

        Args:
            logger: Optional logger used to report subscriber exceptions.
        """
        self._logger = logger or logging.getLogger(__name__)
        self._lock = RLock()
        self._subscribers: dict[EventType, list[EventHandler]] = defaultdict(list)

    def subscribe(self, event_type: EventType, handler: EventHandler) -> None:
        """Register a callback for an event type.

        Duplicate registrations of the same handler for the same event type
        are ignored.
        """
        with self._lock:
            handlers = self._subscribers[event_type]
            if handler not in handlers:
                handlers.append(handler)

    def unsubscribe(self, event_type: EventType, handler: EventHandler) -> None:
        """Remove a previously registered callback for an event type."""
        with self._lock:
            handlers = self._subscribers.get(event_type)
            if handlers and handler in handlers:
                handlers.remove(handler)

    def publish(self, event: Event) -> None:
        """Dispatch an event to all subscribed handlers.

        Handlers execute outside the internal lock so nested subscriptions or
        publications cannot deadlock. Exceptions raised by individual handlers
        are logged and isolated so remaining subscribers still execute.
        """
        with self._lock:
            handlers = list(self._subscribers.get(event.type, ()))

        for handler in handlers:
            try:
                handler(event)
            except Exception:
                self._logger.exception(
                    "Unhandled exception in subscriber %r for event %s",
                    handler,
                    event.type.value,
                )

    def emit(
        self,
        event_type: EventType,
        payload: dict[str, Any] | None = None,
        source: str = "",
    ) -> Event:
        """Construct and publish an :class:`Event` in a single call.

        Returns:
            The published :class:`Event` instance.
        """
        event = Event(
            type=event_type,
            payload=dict(payload) if payload is not None else {},
            source=source,
        )
        self.publish(event)
        return event

    def subscriber_count(self, event_type: EventType | None = None) -> int:
        """Return the number of registered subscribers."""
        with self._lock:
            if event_type is not None:
                return len(self._subscribers.get(event_type, ()))
            return sum(len(handlers) for handlers in self._subscribers.values())

    def clear(self) -> None:
        """Remove all subscribers from the event bus."""
        with self._lock:
            self._subscribers.clear()
