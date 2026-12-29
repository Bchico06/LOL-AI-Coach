"""Thread-safe priority queue with deduplication for spoken coaching advice."""

from __future__ import annotations

import heapq
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

from backend.domain.advice import AdvicePriority


@dataclass(frozen=True, slots=True)
class VoiceItem:
    """Single queued text utterance waiting for TTS playback."""

    text: str
    priority: AdvicePriority
    advice_id: str
    sequence: int
    created_at: float


class VoiceQueue:
    """Bounded thread-safe priority queue preventing repeated speech output."""

    def __init__(
        self,
        max_size: int = 8,
        repeat_window_seconds: float = 25.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        """Initialize the voice queue with capacity and deduplication window."""
        if max_size < 1:
            raise ValueError("max_size must be at least 1.")
        self._max_size = max_size
        self._repeat_window = max(0.0, repeat_window_seconds)
        self._clock = clock
        self._lock = threading.Lock()
        self._heap: list[tuple[int, int, VoiceItem]] = []
        self._sequence = 0
        self._queued_texts: set[str] = set()
        self._spoken_timestamps: dict[str, float] = {}

    def enqueue(
        self,
        text: str,
        priority: AdvicePriority,
        advice_id: str = "",
    ) -> bool:
        """Add ``text`` to the queue if not duplicate and capacity permits."""
        cleaned = " ".join(text.strip().split())
        if not cleaned:
            return False

        normalized = cleaned.lower()
        now = self._clock()

        with self._lock:
            if normalized in self._queued_texts:
                return False

            last_spoken = self._spoken_timestamps.get(normalized)
            if (
                self._repeat_window > 0.0
                and last_spoken is not None
                and (now - last_spoken) < self._repeat_window
            ):
                return False

            if len(self._heap) >= self._max_size:
                if not self._evict_lower_priority(priority):
                    return False

            self._sequence += 1
            item = VoiceItem(
                text=cleaned,
                priority=priority,
                advice_id=advice_id,
                sequence=self._sequence,
                created_at=now,
            )
            heapq.heappush(self._heap, (-int(priority), self._sequence, item))
            self._queued_texts.add(normalized)
            return True

    def dequeue(self) -> VoiceItem | None:
        """Pop and return the highest-priority pending :class:`VoiceItem`."""
        with self._lock:
            if not self._heap:
                return None
            _, _, item = heapq.heappop(self._heap)
            self._queued_texts.discard(item.text.lower())
            return item

    def peek(self) -> VoiceItem | None:
        """Return the highest-priority item without removing it."""
        with self._lock:
            if not self._heap:
                return None
            return self._heap[0][2]

    def mark_spoken(self, text: str) -> None:
        """Record that ``text`` was spoken at the current timestamp."""
        normalized = " ".join(text.strip().split()).lower()
        if not normalized:
            return
        with self._lock:
            self._spoken_timestamps[normalized] = self._clock()

    def clear(self) -> int:
        """Remove all pending items and return how many were dropped."""
        with self._lock:
            dropped = len(self._heap)
            self._heap.clear()
            self._queued_texts.clear()
            return dropped

    def size(self) -> int:
        """Return the number of currently queued items."""
        with self._lock:
            return len(self._heap)

    def _evict_lower_priority(self, incoming_priority: AdvicePriority) -> bool:
        """Evict the lowest-priority queued item if strictly lower than incoming."""
        if not self._heap:
            return True

        worst_idx = max(
            range(len(self._heap)),
            key=lambda idx: (self._heap[idx][0], -self._heap[idx][1]),
        )
        worst_item = self._heap[worst_idx][2]
        if int(worst_item.priority) >= int(incoming_priority):
            return False

        self._queued_texts.discard(worst_item.text.lower())
        self._heap.pop(worst_idx)
        heapq.heapify(self._heap)
        return True
