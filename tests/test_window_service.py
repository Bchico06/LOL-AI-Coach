"""Tests for WindowService and display mode classification."""

from __future__ import annotations

import logging
from dataclasses import dataclass

from backend.capture.models import (
    MonitorInfo,
    Rect,
    WindowDisplayMode,
)
from backend.capture.window_detector import (
    WS_CAPTION,
    WS_EX_TOPMOST,
    WS_POPUP,
    WS_THICKFRAME,
    WindowService,
    classify_display_mode,
)


@dataclass
class _FakeWindowRecord:
    hwnd: int
    title: str
    pid: int
    process_name: str
    window_rect: Rect
    client_rect: Rect
    is_minimized: bool
    style: int
    ex_style: int
    monitor_index: int = 1


class _FakeWindowBackend:
    """In-memory WindowBackendInterface for deterministic unit testing."""

    def __init__(
        self,
        windows: list[_FakeWindowRecord],
        monitors: list[MonitorInfo],
        foreground_hwnd: int,
    ) -> None:
        self._windows = {w.hwnd: w for w in windows}
        self._monitors = {m.index: m for m in monitors}
        self._foreground_hwnd = foreground_hwnd

    def enum_visible_windows(self) -> list[int]:
        return list(self._windows.keys())

    def is_window(self, hwnd: int) -> bool:
        return hwnd in self._windows

    def get_window_title(self, hwnd: int) -> str:
        return self._windows[hwnd].title

    def get_window_pid(self, hwnd: int) -> int:
        return self._windows[hwnd].pid

    def get_process_name(self, pid: int) -> str:
        for record in self._windows.values():
            if record.pid == pid:
                return record.process_name
        return ""

    def get_window_rect(self, hwnd: int) -> Rect:
        return self._windows[hwnd].window_rect

    def get_client_rect_screen(self, hwnd: int) -> Rect:
        return self._windows[hwnd].client_rect

    def is_minimized(self, hwnd: int) -> bool:
        return self._windows[hwnd].is_minimized

    def get_foreground_hwnd(self) -> int:
        return self._foreground_hwnd

    def get_window_styles(self, hwnd: int) -> tuple[int, int]:
        rec = self._windows[hwnd]
        return rec.style, rec.ex_style

    def list_monitors(self) -> list[MonitorInfo]:
        return list(self._monitors.values())

    def get_monitor_for_hwnd(self, hwnd: int) -> MonitorInfo:
        return self._monitors[self._windows[hwnd].monitor_index]


def test_classify_display_mode_variants() -> None:
    """Display classification separates fullscreen, borderless, windowed, minimized."""
    monitor = Rect(left=0, top=0, width=1920, height=1080)

    mode, is_fs, is_bl = classify_display_mode(
        window_rect=monitor,
        monitor_bounds=monitor,
        style=WS_POPUP,
        ex_style=WS_EX_TOPMOST,
        is_minimized=False,
    )
    assert (mode, is_fs, is_bl) == (WindowDisplayMode.FULLSCREEN, True, False)

    mode, is_fs, is_bl = classify_display_mode(
        window_rect=monitor,
        monitor_bounds=monitor,
        style=WS_POPUP,
        ex_style=0,
        is_minimized=False,
    )
    assert (mode, is_fs, is_bl) == (WindowDisplayMode.BORDERLESS, False, True)

    mode, is_fs, is_bl = classify_display_mode(
        window_rect=Rect(left=100, top=100, width=1280, height=720),
        monitor_bounds=monitor,
        style=WS_CAPTION | WS_THICKFRAME,
        ex_style=0,
        is_minimized=False,
    )
    assert (mode, is_fs, is_bl) == (WindowDisplayMode.WINDOWED, False, False)

    mode, is_fs, is_bl = classify_display_mode(
        window_rect=Rect(left=-32000, top=-32000, width=160, height=28),
        monitor_bounds=monitor,
        style=WS_POPUP,
        ex_style=0,
        is_minimized=True,
    )
    assert (mode, is_fs, is_bl) == (WindowDisplayMode.MINIMIZED, False, False)


def test_window_service_finds_game_window_ignoring_launcher(
    test_logger: logging.Logger,
) -> None:
    """WindowService prioritizes the game executable and reports full metadata."""
    primary = MonitorInfo(
        index=1,
        bounds=Rect(left=0, top=0, width=1920, height=1080),
        work_area=Rect(left=0, top=0, width=1920, height=1040),
        is_primary=True,
        device_name=r"\\.\DISPLAY1",
    )
    launcher = _FakeWindowRecord(
        hwnd=101,
        title="League of Legends",
        pid=1001,
        process_name="LeagueClientUx.exe",
        window_rect=Rect(left=200, top=100, width=1280, height=720),
        client_rect=Rect(left=200, top=100, width=1280, height=720),
        is_minimized=False,
        style=WS_POPUP,
        ex_style=0,
    )
    game = _FakeWindowRecord(
        hwnd=202,
        title="League of Legends (TM) Client",
        pid=2002,
        process_name="League of Legends.exe",
        window_rect=Rect(left=0, top=0, width=1920, height=1080),
        client_rect=Rect(left=0, top=0, width=1920, height=1080),
        is_minimized=False,
        style=WS_POPUP,
        ex_style=0,
    )
    backend = _FakeWindowBackend(
        windows=[launcher, game],
        monitors=[primary],
        foreground_hwnd=202,
    )
    service = WindowService(backend=backend, logger=test_logger)

    info = service.find_game_window()
    assert info is not None
    assert info.hwnd == 202
    assert info.pid == 2002
    assert info.width == 1920
    assert info.height == 1080
    assert info.monitor.index == 1
    assert info.is_foreground is True
    assert info.is_minimized is False
    assert info.is_borderless is True
    assert info.is_fullscreen is False
    assert info.is_capturable is True
    assert len(service.list_monitors()) == 1


def test_window_service_returns_none_when_only_launcher_is_open(
    test_logger: logging.Logger,
) -> None:
    """Launcher window alone is never misidentified as the in-game window."""
    primary = MonitorInfo(
        index=1,
        bounds=Rect(left=0, top=0, width=1920, height=1080),
        work_area=Rect(left=0, top=0, width=1920, height=1040),
        is_primary=True,
    )
    launcher = _FakeWindowRecord(
        hwnd=101,
        title="League of Legends (TM) Client",
        pid=1001,
        process_name="LeagueClientUx.exe",
        window_rect=Rect(left=0, top=0, width=1280, height=720),
        client_rect=Rect(left=0, top=0, width=1280, height=720),
        is_minimized=False,
        style=WS_CAPTION,
        ex_style=0,
    )
    backend = _FakeWindowBackend(
        windows=[launcher],
        monitors=[primary],
        foreground_hwnd=101,
    )
    service = WindowService(backend=backend, logger=test_logger)

    assert service.find_game_window() is None
    assert service.get_window_info(9999) is None
