"""Abstract base class for background services running on dedicated threads."""

from __future__ import annotations

import logging
import time
from abc import ABC, abstractmethod
from threading import Event, Thread


class BackgroundService(ABC):
    """Base class for all threaded background services.

    Centralizes thread lifecycle management, the main execution loop,
    interruptible sleeping, and exception isolation so concrete services only
    implement single-cycle logic in :meth:`step`.
    """

    def __init__(
        self,
        name: str,
        interval: float = 1.0,
        logger: logging.Logger | None = None,
    ) -> None:
        """Initialize the background service.

        Args:
            name: Human-readable service and thread name.
            interval: Seconds to wait between consecutive :meth:`step` calls.
            logger: Optional logger for lifecycle and error reporting.
        """
        if interval < 0:
            raise ValueError("interval must be non-negative")

        self.name = name
        self._interval = interval
        self._logger = logger or logging.getLogger(name)
        self._thread: Thread | None = None
        self._stop_event = Event()

    @property
    def interval(self) -> float:
        """Seconds between execution cycles."""
        return self._interval

    def start(self) -> None:
        """Start the service in a daemon thread if not already running."""
        if self.is_running():
            return

        self._stop_event.clear()
        self._thread = Thread(
            target=self.run,
            name=self.name,
            daemon=True,
        )
        self._thread.start()

    def stop(self, timeout: float = 3.0) -> None:
        """Signal the service to stop and wait for its thread to finish."""
        self._stop_event.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=timeout)

    def is_running(self) -> bool:
        """Return whether the background thread is currently alive."""
        return self._thread is not None and self._thread.is_alive()

    @property
    def stopped(self) -> bool:
        """Return whether a stop signal has been issued."""
        return self._stop_event.is_set()

    def sleep(self, seconds: float) -> bool:
        """Wait for up to ``seconds`` or until :meth:`stop` is called.

        Returns:
            ``True`` if interrupted by a stop signal, ``False`` if the timeout
            elapsed normally.
        """
        if seconds <= 0:
            return self.stopped
        return self._stop_event.wait(timeout=seconds)

    def on_start(self) -> None:  # noqa: B027
        """Hook executed once on the worker thread before the main loop."""

    def on_stop(self) -> None:  # noqa: B027
        """Hook executed once on the worker thread after the main loop exits."""

    @abstractmethod
    def step(self) -> None:
        """Execute one unit of work for this service."""

    def run(self) -> None:
        """Run the managed service loop until :meth:`stop` is requested."""
        self._logger.info("%s started.", self.name)
        try:
            self.on_start()
            while not self.stopped:
                cycle_start = time.monotonic()
                try:
                    self.step()
                except Exception:
                    self._logger.exception(
                        "Unhandled error during %s cycle.",
                        self.name,
                    )

                if self.stopped:
                    break

                elapsed = time.monotonic() - cycle_start
                remaining = max(0.0, self._interval - elapsed)
                self.sleep(remaining)
        finally:
            try:
                self.on_stop()
            except Exception:
                self._logger.exception(
                    "Unhandled error while stopping %s.",
                    self.name,
                )
            self._logger.info("%s stopped.", self.name)
