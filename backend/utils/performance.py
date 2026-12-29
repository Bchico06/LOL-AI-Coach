"""Cycle latency profiler and performance budget monitoring."""

from __future__ import annotations

import threading
import time
from collections import defaultdict, deque
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class StageMetrics:
    """Latency summary statistics in milliseconds for a profiled stage."""

    stage: str
    count: int
    min_ms: float
    avg_ms: float
    p95_ms: float
    max_ms: float


class CycleProfiler:
    """Thread-safe rolling latency tracker for pipeline stages."""

    def __init__(self, window_size: int = 200) -> None:
        """Initialize with a bounded rolling sample window per stage."""
        if window_size < 1:
            raise ValueError("window_size must be at least 1.")
        self._window_size = window_size
        self._lock = threading.Lock()
        self._samples: dict[str, deque[float]] = defaultdict(
            lambda: deque(maxlen=self._window_size)
        )

    def record(self, stage: str, duration_ms: float) -> None:
        """Record a single stage execution time in milliseconds."""
        with self._lock:
            self._samples[stage].append(max(0.0, float(duration_ms)))

    @contextmanager
    def measure(self, stage: str) -> Iterator[None]:
        """Context manager measuring and recording ``stage`` elapsed time."""
        started = time.perf_counter()
        try:
            yield
        finally:
            elapsed_ms = (time.perf_counter() - started) * 1000.0
            self.record(stage, elapsed_ms)

    def summary(self, stage: str) -> StageMetrics | None:
        """Compute latency statistics for a single stage."""
        with self._lock:
            values = list(self._samples.get(stage, ()))

        if not values:
            return None

        ordered = sorted(values)
        count = len(ordered)
        p95_index = min(count - 1, max(0, int(round(0.95 * (count - 1)))))

        return StageMetrics(
            stage=stage,
            count=count,
            min_ms=round(ordered[0], 3),
            avg_ms=round(sum(ordered) / count, 3),
            p95_ms=round(ordered[p95_index], 3),
            max_ms=round(ordered[-1], 3),
        )

    def report(self) -> dict[str, StageMetrics]:
        """Return latency metrics for all recorded stages."""
        with self._lock:
            stages = list(self._samples.keys())

        metrics: dict[str, StageMetrics] = {}
        for stage in stages:
            stage_summary = self.summary(stage)
            if stage_summary is not None:
                metrics[stage] = stage_summary
        return metrics

    def within_budget(self, budget_ms: float = 300.0) -> bool:
        """Return whether every profiled stage has ``p95_ms <= budget_ms``."""
        return all(metric.p95_ms <= budget_ms for metric in self.report().values())

    def reset(self) -> None:
        """Clear all recorded latency samples."""
        with self._lock:
            self._samples.clear()
