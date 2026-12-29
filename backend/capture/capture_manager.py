"""Background screen capture service powered by MSS for active League matches."""

from __future__ import annotations

import logging
import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol

import cv2
import mss
import numpy as np
from numpy.typing import NDArray

from backend.app.application_context import ApplicationContext
from backend.app.states import AppState
from backend.capture.models import (
    CaptureBundle,
    CapturedFrame,
    CaptureRegionType,
    Rect,
    WindowInfo,
)
from backend.capture.regions import RegionCalculator
from backend.capture.window_detector import WindowService
from backend.core.interfaces.window_service import WindowServiceInterface
from backend.services.background_service import BackgroundService
from backend.services.event_bus import Event, EventType


class ScreenGrabberInterface(Protocol):
    """Low-level screen grabber contract for capturing pixel rectangles."""

    def grab(self, rect: Rect) -> NDArray[np.uint8]:
        """Capture ``rect`` and return a BGR ``uint8`` NumPy array."""
        ...

    def close(self) -> None:
        """Release underlying OS graphics handles."""
        ...


class MSSScreenGrabber:
    """Thread-safe MSS screen grabber backed by thread-local GDI contexts."""

    def __init__(self) -> None:
        """Initialize thread-local storage for per-thread MSS instances."""
        self._local = threading.local()

    def _get_sct(self) -> Any:
        """Lazily create an ``mss.mss()`` instance bound to the current thread."""
        sct = getattr(self._local, "sct", None)
        if sct is None:
            sct = mss.mss()
            self._local.sct = sct
        return sct

    def grab(self, rect: Rect) -> NDArray[np.uint8]:
        """Capture ``rect`` using MSS and convert BGRA pixels to BGR."""
        if not rect.is_valid:
            raise ValueError("Cannot grab an empty or negative capture rectangle.")

        raw = self._get_sct().grab(rect.to_mss_monitor())
        bgra = np.asarray(raw, dtype=np.uint8)
        return np.ascontiguousarray(bgra[:, :, :3])

    def close(self) -> None:
        """Close the current thread's MSS instance if initialized."""
        sct = getattr(self._local, "sct", None)
        if sct is not None:
            sct.close()
            self._local.sct = None


class ScreenshotSaver:
    """Persists captured BGR frames to disk when screenshot saving is enabled."""

    def __init__(
        self,
        output_dir: str | Path,
        logger: logging.Logger | None = None,
    ) -> None:
        """Initialize the saver with a target directory."""
        self._output_dir = Path(output_dir)
        self._logger = logger or logging.getLogger(__name__)

    def save(self, frame: CapturedFrame) -> Path | None:
        """Write ``frame`` as a PNG file and return its path on success."""
        self._output_dir.mkdir(parents=True, exist_ok=True)
        stamp = frame.timestamp.strftime("%Y%m%d_%H%M%S_%f")
        file_path = self._output_dir / f"{stamp}_{frame.region_type.value}.png"
        success = cv2.imwrite(str(file_path), frame.image)
        if not success:
            self._logger.warning("Failed to save screenshot to %s.", file_path)
            return None
        return file_path


class CaptureService(BackgroundService):
    """Captures the League of Legends game window exclusively during matches.

    Subscribes to match lifecycle events on ``context.event_bus``, queries
    window geometry through ``context.window_service``, captures full and
    derived UI regions at the configured FPS, and emits
    :attr:`EventType.FRAME_CAPTURED`.
    """

    def __init__(
        self,
        context: ApplicationContext,
        screen_grabber: ScreenGrabberInterface | None = None,
        region_calculator: RegionCalculator | None = None,
    ) -> None:
        """Initialize the capture service from :class:`ApplicationContext`."""
        logger = context.get_logger("CaptureService")
        interval = 1.0 / context.settings.capture.fps
        super().__init__(
            name="CaptureService",
            interval=interval,
            logger=logger,
        )
        self._context = context
        self._window_service: WindowServiceInterface = (
            context.window_service
            or WindowService(logger=context.get_logger("WindowService"))
        )
        self._grabber: ScreenGrabberInterface = screen_grabber or MSSScreenGrabber()
        self._regions = region_calculator or RegionCalculator()
        self._saver = ScreenshotSaver(
            output_dir=context.settings.capture.screenshots_dir,
            logger=logger,
        )

        self._lock = threading.Lock()
        self._match_active: bool = context.state_machine.get_state() == AppState.IN_GAME
        self._window_present: bool = False
        self._subscribed: bool = False
        self._subscribe_events()

    @property
    def is_capturing(self) -> bool:
        """Return whether match capture mode is currently active."""
        with self._lock:
            return self._match_active

    def on_stop(self) -> None:
        """Unsubscribe from events and release screen grabber handles."""
        self._unsubscribe_events()
        self._grabber.close()

    def step(self) -> None:
        """Execute one capture cycle if a match is currently active."""
        if not self.is_capturing:
            return

        capture_cfg = self._context.settings.capture
        window = self._window_service.find_game_window(
            title=capture_cfg.window_title,
            process_name=capture_cfg.process_name,
        )

        if window is None:
            self._update_window_presence(found=False, window=None)
            self._logger.debug("Game window not found during active match.")
            return

        self._update_window_presence(found=True, window=window)

        if not window.is_capturable:
            self._logger.debug(
                "Skipping capture: window is minimized or has invalid size."
            )
            return

        if capture_cfg.capture_only_foreground and not window.is_foreground:
            self._logger.debug("Skipping capture: game window is not foreground.")
            return

        bundle = self.capture_bundle(window)
        self._context.event_bus.emit(
            EventType.FRAME_CAPTURED,
            payload={
                "bundle": bundle,
                "window": window,
                "regions": list(bundle.frames.keys()),
                "duration_ms": bundle.duration_ms,
            },
            source=self.name,
        )

    def capture_full(self, window: WindowInfo) -> CapturedFrame:
        """Capture the complete drawable client area of ``window``."""
        region = self._regions.resolve(window.client_rect, CaptureRegionType.FULL)
        return self._grab_and_package(CaptureRegionType.FULL, region)

    def capture_partial(self, window: WindowInfo, region: Rect) -> CapturedFrame:
        """Capture a custom screen rectangle clamped to ``window.client_rect``."""
        clamped = self._regions.resolve(
            window.client_rect,
            CaptureRegionType.CUSTOM,
            custom_rect=region,
        )
        return self._grab_and_package(CaptureRegionType.CUSTOM, clamped)

    def capture_named_region(
        self,
        window: WindowInfo,
        region_type: CaptureRegionType,
    ) -> CapturedFrame:
        """Capture a specific predefined UI region directly."""
        target_rect = self._regions.resolve(window.client_rect, region_type)
        return self._grab_and_package(region_type, target_rect)

    def capture_bundle(self, window: WindowInfo) -> CaptureBundle:
        """Capture the full game client frame once and slice configured regions.

        Capturing the full client area in a single grab avoids inter-region
        tearing and minimizes OS capture overhead.
        """
        started_at = time.perf_counter()
        captured_at = datetime.now(UTC)
        capture_cfg = self._context.settings.capture

        active_regions = self._regions.build_active_regions(
            client_rect=window.client_rect,
            include_minimap=capture_cfg.capture_minimap,
            include_hud=capture_cfg.capture_hud,
            include_scoreboard=capture_cfg.capture_scoreboard,
        )

        full_rect = active_regions[CaptureRegionType.FULL]
        full_image = self._grabber.grab(full_rect)

        frames: dict[CaptureRegionType, CapturedFrame] = {}
        for region_type, rect in active_regions.items():
            if region_type == CaptureRegionType.FULL:
                region_image = full_image
            else:
                x1, y1, x2, y2 = self._regions.to_relative_slice(rect, full_rect)
                region_image = np.ascontiguousarray(full_image[y1:y2, x1:x2])

            frame = CapturedFrame(
                region_type=region_type,
                region=rect,
                image=region_image,
                timestamp=captured_at,
            )
            if capture_cfg.save_screenshots:
                saved_path = self._saver.save(frame)
                frame = CapturedFrame(
                    region_type=frame.region_type,
                    region=frame.region,
                    image=frame.image,
                    timestamp=frame.timestamp,
                    saved_path=saved_path,
                )
            frames[region_type] = frame

        duration_ms = (time.perf_counter() - started_at) * 1000.0
        return CaptureBundle(
            window=window,
            frames=frames,
            captured_at=captured_at,
            duration_ms=duration_ms,
        )

    def _grab_and_package(
        self,
        region_type: CaptureRegionType,
        rect: Rect,
    ) -> CapturedFrame:
        """Grab a single region and optionally persist it to disk."""
        image = self._grabber.grab(rect)
        frame = CapturedFrame(
            region_type=region_type,
            region=rect,
            image=image,
        )
        if self._context.settings.capture.save_screenshots:
            saved_path = self._saver.save(frame)
            frame = CapturedFrame(
                region_type=frame.region_type,
                region=frame.region,
                image=frame.image,
                timestamp=frame.timestamp,
                saved_path=saved_path,
            )
        return frame

    def _subscribe_events(self) -> None:
        """Bind match lifecycle handlers to the shared event bus."""
        if self._subscribed:
            return
        bus = self._context.event_bus
        bus.subscribe(EventType.MATCH_STARTED, self._handle_match_started)
        bus.subscribe(EventType.MATCH_ENDED, self._handle_match_stopped)
        bus.subscribe(EventType.CLIENT_CLOSED, self._handle_match_stopped)
        bus.subscribe(EventType.APP_STOPPING, self._handle_match_stopped)
        self._subscribed = True

    def _unsubscribe_events(self) -> None:
        """Unbind match lifecycle handlers from the shared event bus."""
        if not self._subscribed:
            return
        bus = self._context.event_bus
        bus.unsubscribe(EventType.MATCH_STARTED, self._handle_match_started)
        bus.unsubscribe(EventType.MATCH_ENDED, self._handle_match_stopped)
        bus.unsubscribe(EventType.CLIENT_CLOSED, self._handle_match_stopped)
        bus.unsubscribe(EventType.APP_STOPPING, self._handle_match_stopped)
        self._subscribed = False

    def _handle_match_started(self, _event: Event) -> None:
        """Enable capture when a match starts."""
        with self._lock:
            self._match_active = True
        self._logger.info("Match started: screen capture enabled.")

    def _handle_match_stopped(self, _event: Event) -> None:
        """Disable capture when a match ends or the app shuts down."""
        with self._lock:
            was_active = self._match_active
            self._match_active = False
        if was_active:
            self._logger.info("Match inactive: screen capture paused.")
        self._update_window_presence(found=False, window=None)

    def _update_window_presence(
        self,
        found: bool,
        window: WindowInfo | None,
    ) -> None:
        """Emit window found/lost events only when presence changes."""
        if found == self._window_present:
            return
        self._window_present = found
        if found and window is not None:
            self._context.event_bus.emit(
                EventType.GAME_WINDOW_FOUND,
                payload={"window": window},
                source=self.name,
            )
        else:
            self._context.event_bus.emit(
                EventType.GAME_WINDOW_LOST,
                payload={},
                source=self.name,
            )
