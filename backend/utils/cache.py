"""Thread-safe bounded TTL cache for hot-path lookups."""

from __future__ import annotations

import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class CacheStats:
    """Snapshot of cache hit/miss counters."""

    hits: int
    misses: int
    size: int

    @property
    def hit_rate(self) -> float:
        """Return cache hit ratio in ``[0.0, 1.0]``."""
        total = self.hits + self.misses
        return (self.hits / total) if total > 0 else 0.0


class TTLCache[K, V]:
    """Thread-safe bounded LRU cache with per-entry time-to-live expiration."""

    def __init__(
        self,
        max_size: int = 128,
        ttl_seconds: float = 5.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        """Initialize the cache with capacity and expiration window."""
        if max_size < 1:
            raise ValueError("max_size must be at least 1.")
        if ttl_seconds <= 0:
            raise ValueError("ttl_seconds must be positive.")

        self._max_size = max_size
        self._ttl = ttl_seconds
        self._clock = clock
        self._lock = threading.Lock()
        self._entries: OrderedDict[K, tuple[float, V]] = OrderedDict()
        self._hits = 0
        self._misses = 0

    def get(self, key: K) -> V | None:
        """Return cached value for ``key`` if present and unexpired."""
        now = self._clock()
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                self._misses += 1
                return None

            expires_at, value = entry
            if expires_at <= now:
                del self._entries[key]
                self._misses += 1
                return None

            self._entries.move_to_end(key)
            self._hits += 1
            return value

    def set(self, key: K, value: V) -> None:
        """Insert or refresh ``key`` with the configured TTL."""
        expires_at = self._clock() + self._ttl
        with self._lock:
            self._entries[key] = (expires_at, value)
            self._entries.move_to_end(key)
            while len(self._entries) > self._max_size:
                self._entries.popitem(last=False)

    def get_or_set(self, key: K, factory: Callable[[], V]) -> V:
        """Return cached value or compute, store, and return ``factory()``."""
        cached = self.get(key)
        if cached is not None:
            return cached
        value = factory()
        self.set(key, value)
        return value

    def invalidate(self, key: K) -> None:
        """Remove ``key`` from the cache if present."""
        with self._lock:
            self._entries.pop(key, None)

    def clear(self) -> None:
        """Evict all entries and reset hit/miss counters."""
        with self._lock:
            self._entries.clear()
            self._hits = 0
            self._misses = 0

    def stats(self) -> CacheStats:
        """Return current cache utilization statistics."""
        with self._lock:
            return CacheStats(
                hits=self._hits,
                misses=self._misses,
                size=len(self._entries),
            )
