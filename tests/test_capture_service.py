"""Tests for RegionCalculator and CaptureService."""

from __future__ import annotations

from dataclasses import replace

import cv2
import numpy as np
from numpy.typing import NDArray

from backend.app.application_context import ApplicationContext
from backend.capture.capture_manager import CaptureService
from backend.capture.models import (
    CaptureBundle,
    CaptureRegionType,
    MonitorInfo,
    Rect,
    WindowDisplayMode,
    WindowInfo,
)
from backend.capture.regions import RegionCalculator
from backend.services.event_bus import Event, EventType


class _FakeWindowService:
    def __init__(self, window: WindowInfo | None) -> None:
        self.window = window

    def find_game_window(
        self,
        title: str | None = None,
        process_name: str | None = None,
    ) -> WindowInfo | None:
        return self.window

    def get_window_info(self, hwnd: int) -> WindowInfo | None:
        if self.window and self.window.hwnd == hwnd:
            return self.window
        return None

    def list_monitors(self) -> list[MonitorInfo]:
        return [self.window.monitor] if self.window else []


class _FakeScreenGrabber:
    """Produces deterministic gradient images and records grab calls."""

    def __init__(self) -> None:
        self.calls: list[Rect] = []
        self.closed = False

    def grab(self, rect: Rect) -> NDArray[np.uint8]:
        self.calls.append(rect)
        image = np.zeros((rect.height, rect.width, 3), dtype=np.uint8)
        image[:, :, 0] = 30
        image[:, :, 1] = 120
        image[:, :, 2] = 210
        return image

    def close(self) -> None:
        self.closed = True


def _sample_window(
    is_foreground: bool = True,
    is_minimized: bool = False,
    left: int = 100,
    top: int = 50,
    width: int = 1280,
    height: int = 720,
) -> WindowInfo:
    monitor = MonitorInfo(
        index=1,
        bounds=Rect(left=0, top=0, width=1920, height=1080),
        work_area=Rect(left=0, top=0, width=1920, height=1040),
        is_primary=True,
    )
    client_rect = (
        Rect(left=0, top=0, width=0, height=0)
        if is_minimized
        else Rect(left=left, top=top, width=width, height=height)
    )
    return WindowInfo(
        hwnd=555,
        title="League of Legends (TM) Client",
        pid=4242,
        process_name="League of Legends.exe",
        window_rect=client_rect,
        client_rect=client_rect,
        monitor=monitor,
        is_minimized=is_minimized,
        is_foreground=is_foreground,
        is_fullscreen=False,
        is_borderless=False,
        display_mode=(
            WindowDisplayMode.MINIMIZED if is_minimized else WindowDisplayMode.WINDOWED
        ),
    )


def test_region_calculator_resolves_and_clamps_regions() -> None:
    """RegionCalculator computes offset-aware regions and clamps custom rects."""
    calc = RegionCalculator()
    client_rect = Rect(left=1920, top=0, width=1920, height=1080)

    minimap = calc.resolve(client_rect, CaptureRegionType.MINIMAP)
    hud = calc.resolve(client_rect, CaptureRegionType.HUD)
    scoreboard = calc.resolve(client_rect, CaptureRegionType.SCOREBOARD)

    assert minimap.left >= client_rect.left
    assert minimap.right == client_rect.right
    assert minimap.bottom == client_rect.bottom
    assert hud.bottom == client_rect.bottom
    assert scoreboard.width > 0 and scoreboard.height > 0

    overflow = Rect(left=1800, top=-50, width=400, height=200)
    clamped = calc.resolve(
        client_rect,
        CaptureRegionType.CUSTOM,
        custom_rect=overflow,
    )
    assert clamped.left == 1920
    assert clamped.top == 0
    assert clamped.right == 2200
    assert clamped.bottom == 150


def test_capture_service_only_captures_during_active_match(
    app_context: ApplicationContext,
) -> None:
    """CaptureService stays idle until MATCH_STARTED and stops on MATCH_ENDED."""
    window = _sample_window()
    context = replace(app_context, window_service=_FakeWindowService(window))
    grabber = _FakeScreenGrabber()
    service = CaptureService(context, screen_grabber=grabber)

    captured_events: list[Event] = []
    window_events: list[EventType] = []
    context.event_bus.subscribe(EventType.FRAME_CAPTURED, captured_events.append)
    context.event_bus.subscribe(
        EventType.GAME_WINDOW_FOUND,
        lambda e: window_events.append(e.type),
    )
    context.event_bus.subscribe(
        EventType.GAME_WINDOW_LOST,
        lambda e: window_events.append(e.type),
    )

    # Inactive before match starts
    service.step()
    assert grabber.calls == []
    assert captured_events == []

    # Active once match starts
    context.event_bus.emit(EventType.MATCH_STARTED)
    service.step()

    assert len(grabber.calls) == 1
    assert len(captured_events) == 1
    bundle: CaptureBundle = captured_events[0].payload["bundle"]
    assert CaptureRegionType.FULL in bundle.frames
    assert CaptureRegionType.MINIMAP in bundle.frames
    assert CaptureRegionType.HUD in bundle.frames
    assert CaptureRegionType.SCOREBOARD not in bundle.frames
    assert bundle.frames[CaptureRegionType.FULL].width == 1280
    assert bundle.frames[CaptureRegionType.FULL].height == 720
    assert window_events == [EventType.GAME_WINDOW_FOUND]

    # Stops capturing when match ends
    context.event_bus.emit(EventType.MATCH_ENDED)
    service.step()
    assert len(grabber.calls) == 1
    assert window_events == [
        EventType.GAME_WINDOW_FOUND,
        EventType.GAME_WINDOW_LOST,
    ]

    service.on_stop()
    assert grabber.closed is True


def test_capture_service_skips_minimized_or_background_windows(
    app_context: ApplicationContext,
) -> None:
    """CaptureService skips grabbing when window is minimized or unfocused."""
    fake_ws = _FakeWindowService(_sample_window(is_foreground=False))
    context = replace(app_context, window_service=fake_ws)
    grabber = _FakeScreenGrabber()
    service = CaptureService(context, screen_grabber=grabber)

    context.event_bus.emit(EventType.MATCH_STARTED)
    service.step()
    assert grabber.calls == []

    fake_ws.window = _sample_window(is_foreground=True, is_minimized=True)
    service.step()
    assert grabber.calls == []


def test_capture_service_saves_screenshots_and_supports_partial_capture(
    app_context: ApplicationContext,
) -> None:
    """Optional screenshot persistence writes readable PNG files."""
    capture_cfg = app_context.settings.capture.model_copy(
        update={
            "save_screenshots": True,
            "capture_scoreboard": True,
        }
    )
    settings = app_context.settings.model_copy(update={"capture": capture_cfg})
    window = _sample_window()
    context = replace(
        app_context,
        settings=settings,
        window_service=_FakeWindowService(window),
    )
    grabber = _FakeScreenGrabber()
    service = CaptureService(context, screen_grabber=grabber)

    bundle = service.capture_bundle(window)
    assert CaptureRegionType.SCOREBOARD in bundle.frames
    for frame in bundle.frames.values():
        assert frame.saved_path is not None
        assert frame.saved_path.is_file()
        loaded = cv2.imread(str(frame.saved_path))
        assert loaded is not None
        assert loaded.shape == frame.image.shape

    partial = service.capture_partial(
        window,
        Rect(left=120, top=70, width=200, height=100),
    )
    assert partial.region_type == CaptureRegionType.CUSTOM
    assert partial.width == 200
    assert partial.height == 100
