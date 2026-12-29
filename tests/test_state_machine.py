"""Tests for the event-driven global StateMachine."""

from __future__ import annotations

from backend.app.state_machine import StateMachine
from backend.app.states import AppState
from backend.services.event_bus import Event, EventBus, EventType


def test_full_lifecycle_transitions_via_events(
    event_bus: EventBus,
    state_machine: StateMachine,
) -> None:
    """StateMachine tracks the complete League lifecycle through EventBus."""
    transitions: list[tuple[AppState, AppState]] = []

    def on_state_changed(event: Event) -> None:
        transitions.append(
            (event.payload["previous_state"], event.payload["current_state"])
        )

    event_bus.subscribe(EventType.STATE_CHANGED, on_state_changed)

    assert state_machine.get_state() == AppState.BOOTING

    sequence = [
        (EventType.APP_STARTED, AppState.WAITING_CLIENT),
        (EventType.CLIENT_DETECTED, AppState.CLIENT_READY),
        (EventType.QUEUE_STARTED, AppState.IN_QUEUE),
        (EventType.CHAMP_SELECT_STARTED, AppState.CHAMP_SELECT),
        (EventType.LOADING_STARTED, AppState.LOADING),
        (EventType.MATCH_STARTED, AppState.IN_GAME),
        (EventType.MATCH_ENDED, AppState.POST_GAME),
        (EventType.CLIENT_IDLE, AppState.CLIENT_READY),
        (EventType.CLIENT_CLOSED, AppState.WAITING_CLIENT),
        (EventType.APP_STOPPING, AppState.SHUTDOWN),
    ]

    for event_type, expected_state in sequence:
        event_bus.emit(event_type)
        assert state_machine.get_state() == expected_state

    assert len(transitions) == len(sequence)
    assert transitions[0] == (AppState.BOOTING, AppState.WAITING_CLIENT)
    assert transitions[-1] == (AppState.WAITING_CLIENT, AppState.SHUTDOWN)


def test_shutdown_state_is_terminal(
    event_bus: EventBus,
    state_machine: StateMachine,
) -> None:
    """Once SHUTDOWN is reached, further transitions are rejected."""
    event_bus.emit(EventType.APP_STOPPING)
    assert state_machine.get_state() == AppState.SHUTDOWN

    changed = state_machine.set_state(AppState.IN_GAME, reason="late event")
    assert changed is False
    assert state_machine.get_state() == AppState.SHUTDOWN


def test_same_state_transition_is_noop(
    event_bus: EventBus,
    state_machine: StateMachine,
) -> None:
    """Setting the current state emits no STATE_CHANGED event."""
    events: list[Event] = []
    event_bus.subscribe(EventType.STATE_CHANGED, events.append)

    assert state_machine.set_state(AppState.BOOTING) is False
    assert events == []


def test_client_detected_does_not_override_in_game(
    event_bus: EventBus,
    state_machine: StateMachine,
) -> None:
    """CLIENT_DETECTED does not downgrade an already active match state."""
    state_machine.set_state(AppState.IN_GAME)
    event_bus.emit(EventType.CLIENT_DETECTED)
    assert state_machine.get_state() == AppState.IN_GAME
