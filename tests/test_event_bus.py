"""Tests for the thread-safe EventBus."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from backend.services.event_bus import Event, EventBus, EventType


def test_subscribe_emit_and_unsubscribe(event_bus: EventBus) -> None:
    """Subscribers receive published events and stop receiving after unsubscribe."""
    received: list[Event] = []

    def handler(event: Event) -> None:
        received.append(event)

    event_bus.subscribe(EventType.MATCH_STARTED, handler)
    event_bus.subscribe(EventType.MATCH_STARTED, handler)  # Duplicate ignored
    assert event_bus.subscriber_count(EventType.MATCH_STARTED) == 1

    emitted = event_bus.emit(
        EventType.MATCH_STARTED,
        payload={"match": 1},
        source="test",
    )
    assert received == [emitted]
    assert emitted.payload == {"match": 1}

    event_bus.unsubscribe(EventType.MATCH_STARTED, handler)
    event_bus.emit(EventType.MATCH_STARTED)
    assert len(received) == 1


def test_subscriber_exception_is_isolated(event_bus: EventBus) -> None:
    """An exception in one subscriber does not prevent others from running."""
    called: list[str] = []

    def broken(_event: Event) -> None:
        raise RuntimeError("boom")

    def healthy(_event: Event) -> None:
        called.append("ok")

    event_bus.subscribe(EventType.FRAME_CAPTURED, broken)
    event_bus.subscribe(EventType.FRAME_CAPTURED, healthy)

    event_bus.emit(EventType.FRAME_CAPTURED)
    assert called == ["ok"]


def test_nested_publish_does_not_deadlock(event_bus: EventBus) -> None:
    """Publishing another event from inside a subscriber completes safely."""
    order: list[EventType] = []

    def on_match_started(_event: Event) -> None:
        order.append(EventType.MATCH_STARTED)
        event_bus.emit(EventType.FRAME_CAPTURED)

    def on_frame_captured(_event: Event) -> None:
        order.append(EventType.FRAME_CAPTURED)

    event_bus.subscribe(EventType.MATCH_STARTED, on_match_started)
    event_bus.subscribe(EventType.FRAME_CAPTURED, on_frame_captured)

    event_bus.emit(EventType.MATCH_STARTED)
    assert order == [EventType.MATCH_STARTED, EventType.FRAME_CAPTURED]


def test_concurrent_publish_is_thread_safe(event_bus: EventBus) -> None:
    """Concurrent emit calls from multiple threads deliver every event."""
    count = 0

    def counter(_event: Event) -> None:
        nonlocal count
        count += 1

    event_bus.subscribe(EventType.PHASE_CHANGED, counter)

    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = [
            pool.submit(event_bus.emit, EventType.PHASE_CHANGED) for _ in range(100)
        ]
        for future in futures:
            future.result()

    assert count == 100
