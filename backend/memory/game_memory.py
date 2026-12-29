"""Short-term match memory, cooldown enforcement, and advice deduplication."""

from __future__ import annotations

import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from backend.domain.advice import AdvicePriority, CoachingAdvice
from backend.league.game_state import GameState


@dataclass(frozen=True, slots=True)
class MemoryEvent:
    """Timestamped gameplay or coaching event stored in short-term memory."""

    name: str
    game_time: float = 0.0
    details: dict[str, Any] = field(default_factory=dict)
    recorded_at: datetime = field(default_factory=lambda: datetime.now(UTC))


class GameMemory:
    """Thread-safe short-term memory for a single League of Legends match.

    Tracks recent advices, per-rule and global cooldowns, recent events, and a
    rolling buffer of :class:`GameState` snapshots so rules and the CoachEngine
    avoid repeating recommendations and can detect state deltas.
    """

    def __init__(
        self,
        max_advice_history: int = 50,
        max_event_history: int = 100,
        max_state_history: int = 30,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        """Initialize bounded in-memory buffers."""
        self._lock = threading.RLock()
        self._clock = clock
        self._advice_history: deque[CoachingAdvice] = deque(maxlen=max_advice_history)
        self._event_history: deque[MemoryEvent] = deque(maxlen=max_event_history)
        self._state_history: deque[GameState] = deque(maxlen=max_state_history)
        self._rule_last_emitted: dict[str, float] = {}
        self._message_last_emitted: dict[str, float] = {}
        self._last_advice_monotonic: float | None = None

    def record_game_state(self, state: GameState) -> None:
        """Append the latest :class:`GameState` snapshot."""
        with self._lock:
            self._state_history.append(state)

    def latest_game_state(self) -> GameState | None:
        """Return the most recent :class:`GameState`, if any."""
        with self._lock:
            return self._state_history[-1] if self._state_history else None

    def previous_game_state(self) -> GameState | None:
        """Return the snapshot immediately preceding the latest one, if any."""
        with self._lock:
            if len(self._state_history) < 2:
                return None
            return self._state_history[-2]

    def record_event(
        self,
        name: str,
        details: dict[str, Any] | None = None,
        game_time: float = 0.0,
    ) -> MemoryEvent:
        """Record a notable event in short-term memory."""
        entry = MemoryEvent(
            name=name,
            game_time=game_time,
            details=dict(details) if details is not None else {},
        )
        with self._lock:
            self._event_history.append(entry)
        return entry

    def get_recent_events(self, limit: int = 10) -> list[MemoryEvent]:
        """Return up to ``limit`` most recent events (newest last)."""
        with self._lock:
            if limit <= 0:
                return []
            return list(self._event_history)[-limit:]

    def is_rule_on_cooldown(
        self,
        rule_id: str,
        cooldown_seconds: float,
    ) -> bool:
        """Return whether ``rule_id`` was emitted within ``cooldown_seconds``."""
        if cooldown_seconds <= 0:
            return False
        now = self._clock()
        with self._lock:
            last = self._rule_last_emitted.get(rule_id)
            if last is None:
                return False
            return (now - last) < cooldown_seconds

    def was_recently_said(
        self,
        message: str,
        repeat_window_seconds: float,
    ) -> bool:
        """Return whether an equivalent message was emitted recently."""
        if repeat_window_seconds <= 0:
            return False
        normalized = _normalize_message(message)
        if not normalized:
            return False
        now = self._clock()
        with self._lock:
            last = self._message_last_emitted.get(normalized)
            if last is None:
                return False
            return (now - last) < repeat_window_seconds

    def can_emit(
        self,
        advice: CoachingAdvice,
        global_min_interval: float = 0.0,
        repeat_window_seconds: float = 20.0,
    ) -> bool:
        """Check rule cooldown, message deduplication, and global cadence.

        :attr:`AdvicePriority.CRITICAL` recommendations bypass the global
        minimum interval while still honoring per-rule cooldowns and duplicate
        suppression.
        """
        if self.is_rule_on_cooldown(advice.rule_id, advice.cooldown_seconds):
            return False

        if self.was_recently_said(advice.message, repeat_window_seconds):
            return False

        if global_min_interval > 0 and advice.priority < AdvicePriority.CRITICAL:
            now = self._clock()
            with self._lock:
                if (
                    self._last_advice_monotonic is not None
                    and (now - self._last_advice_monotonic) < global_min_interval
                ):
                    return False

        return True

    def record_advice(self, advice: CoachingAdvice) -> None:
        """Record an emitted recommendation and update cooldown timestamps."""
        now = self._clock()
        normalized = _normalize_message(advice.message)
        with self._lock:
            self._advice_history.append(advice)
            self._rule_last_emitted[advice.rule_id] = now
            if normalized:
                self._message_last_emitted[normalized] = now
            self._last_advice_monotonic = now

    def get_recent_advice(self, limit: int = 10) -> list[CoachingAdvice]:
        """Return up to ``limit`` most recently emitted advices."""
        with self._lock:
            if limit <= 0:
                return []
            return list(self._advice_history)[-limit:]

    def reset(self) -> None:
        """Clear all match-scoped memory and cooldown state."""
        with self._lock:
            self._advice_history.clear()
            self._event_history.clear()
            self._state_history.clear()
            self._rule_last_emitted.clear()
            self._message_last_emitted.clear()
            self._last_advice_monotonic = None


def _normalize_message(text: str) -> str:
    """Normalize advice text for duplicate comparison."""
    return " ".join(text.lower().strip().split())
