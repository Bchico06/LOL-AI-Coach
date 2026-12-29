"""Windows OS window inspection service for locating the League game window."""

from __future__ import annotations

import ctypes
import logging
import sys
from typing import Protocol

import psutil

from backend.capture.models import MonitorInfo, Rect, WindowDisplayMode, WindowInfo
from backend.utils.cache import TTLCache

WS_CAPTION = 0x00C00000
WS_THICKFRAME = 0x00040000
WS_POPUP = 0x80000000
WS_EX_TOPMOST = 0x00000008
MONITORINFOF_PRIMARY = 0x00000001
_DEFAULT_GAME_TITLE = "League of Legends (TM) Client"
_DEFAULT_GAME_PROCESS = "League of Legends.exe"
_EXCLUDED_LAUNCHER_PROCESSES: frozenset[str] = frozenset(
    {"leagueclientux.exe", "leagueclient.exe"}
)


def classify_display_mode(
    window_rect: Rect,
    monitor_bounds: Rect,
    style: int,
    ex_style: int,
    is_minimized: bool,
    tolerance_px: int = 2,
) -> tuple[WindowDisplayMode, bool, bool]:
    """Classify a window's display mode from its geometry and Win32 styles.

    Returns:
        A tuple ``(display_mode, is_fullscreen, is_borderless)``.
    """
    if is_minimized:
        return WindowDisplayMode.MINIMIZED, False, False

    if not window_rect.is_valid:
        return WindowDisplayMode.UNKNOWN, False, False

    covers_monitor = (
        monitor_bounds.is_valid
        and abs(window_rect.left - monitor_bounds.left) <= tolerance_px
        and abs(window_rect.top - monitor_bounds.top) <= tolerance_px
        and abs(window_rect.width - monitor_bounds.width) <= tolerance_px
        and abs(window_rect.height - monitor_bounds.height) <= tolerance_px
    )
    has_chrome = bool(style & (WS_CAPTION | WS_THICKFRAME))

    if covers_monitor and not has_chrome:
        if bool(ex_style & WS_EX_TOPMOST):
            return WindowDisplayMode.FULLSCREEN, True, False
        return WindowDisplayMode.BORDERLESS, False, True

    return WindowDisplayMode.WINDOWED, False, False


class WindowBackendInterface(Protocol):
    """Low-level OS adapter contract used by :class:`WindowService`."""

    def enum_visible_windows(self) -> list[int]:
        """Return handles of all visible top-level windows."""
        ...

    def is_window(self, hwnd: int) -> bool:
        """Return whether ``hwnd`` is a valid OS window handle."""
        ...

    def get_window_title(self, hwnd: int) -> str:
        """Return the window title text for ``hwnd``."""
        ...

    def get_window_pid(self, hwnd: int) -> int:
        """Return the owning process ID for ``hwnd``."""
        ...

    def get_process_name(self, pid: int) -> str:
        """Return the executable name for ``pid``."""
        ...

    def get_window_rect(self, hwnd: int) -> Rect:
        """Return outer window bounds in physical screen pixels."""
        ...

    def get_client_rect_screen(self, hwnd: int) -> Rect:
        """Return drawable client area bounds in physical screen pixels."""
        ...

    def is_minimized(self, hwnd: int) -> bool:
        """Return whether ``hwnd`` is minimized."""
        ...

    def get_foreground_hwnd(self) -> int:
        """Return the currently active foreground window handle."""
        ...

    def get_window_styles(self, hwnd: int) -> tuple[int, int]:
        """Return ``(GWL_STYLE, GWL_EXSTYLE)`` bitmasks for ``hwnd``."""
        ...

    def list_monitors(self) -> list[MonitorInfo]:
        """Return metadata for all attached display monitors."""
        ...

    def get_monitor_for_hwnd(self, hwnd: int) -> MonitorInfo:
        """Return metadata for the monitor containing ``hwnd``."""
        ...


class Win32WindowBackend:
    """Win32 API implementation of :class:`WindowBackendInterface`."""

    def __init__(self, logger: logging.Logger | None = None) -> None:
        """Initialize the Win32 backend and enable per-monitor DPI awareness."""
        self._logger = logger or logging.getLogger(__name__)
        self._pid_cache: TTLCache[int, str] = TTLCache(
            max_size=256,
            ttl_seconds=10.0,
        )
        self._enable_dpi_awareness()

    def _enable_dpi_awareness(self) -> None:
        """Request Per-Monitor DPI Awareness so Win32 matches MSS coordinates."""
        if sys.platform != "win32":
            return
        try:
            # PROCESS_PER_MONITOR_DPI_AWARE = 2
            ctypes.windll.shcore.SetProcessDpiAwareness(2)  # type: ignore[attr-defined]
        except (AttributeError, OSError):
            try:
                ctypes.windll.user32.SetProcessDPIAware()  # type: ignore[attr-defined]
            except (AttributeError, OSError):
                self._logger.debug("Could not enable Windows DPI awareness.")

    def enum_visible_windows(self) -> list[int]:
        """Enumerate all visible top-level windows."""
        import win32gui  # type: ignore[import-untyped]

        handles: list[int] = []

        def _callback(hwnd: int, _extra: object) -> bool:
            if win32gui.IsWindowVisible(hwnd):
                handles.append(hwnd)
            return True

        win32gui.EnumWindows(_callback, None)
        return handles

    def is_window(self, hwnd: int) -> bool:
        """Return whether ``hwnd`` refers to an existing window."""
        import win32gui  # type: ignore[import-untyped]

        return bool(win32gui.IsWindow(hwnd))

    def get_window_title(self, hwnd: int) -> str:
        """Return the title text of ``hwnd``."""
        import win32gui  # type: ignore[import-untyped]

        return str(win32gui.GetWindowText(hwnd))

    def get_window_pid(self, hwnd: int) -> int:
        """Return the process ID owning ``hwnd``."""
        import win32process  # type: ignore[import-untyped]

        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        return int(pid)

    def get_process_name(self, pid: int) -> str:
        """Resolve the process executable name via cached ``psutil`` lookup."""
        if pid <= 0:
            return ""
        cached = self._pid_cache.get(pid)
        if cached is not None:
            return cached
        try:
            name = str(psutil.Process(pid).name())
        except (psutil.NoSuchProcess, psutil.AccessDenied, OSError):
            return ""
        self._pid_cache.set(pid, name)
        return name

    def get_window_rect(self, hwnd: int) -> Rect:
        """Return outer window coordinates in screen pixels."""
        import win32gui  # type: ignore[import-untyped]

        left, top, right, bottom = win32gui.GetWindowRect(hwnd)
        return Rect.from_ltrb(left, top, right, bottom)

    def get_client_rect_screen(self, hwnd: int) -> Rect:
        """Return client-area coordinates mapped to screen pixels."""
        import win32gui  # type: ignore[import-untyped]

        c_left, c_top, c_right, c_bottom = win32gui.GetClientRect(hwnd)
        screen_left, screen_top = win32gui.ClientToScreen(hwnd, (c_left, c_top))
        return Rect(
            left=int(screen_left),
            top=int(screen_top),
            width=max(0, int(c_right - c_left)),
            height=max(0, int(c_bottom - c_top)),
        )

    def is_minimized(self, hwnd: int) -> bool:
        """Return whether ``hwnd`` is iconic (minimized)."""
        import win32gui  # type: ignore[import-untyped]

        return bool(win32gui.IsIconic(hwnd))

    def get_foreground_hwnd(self) -> int:
        """Return the currently active foreground window handle."""
        import win32gui  # type: ignore[import-untyped]

        return int(win32gui.GetForegroundWindow())

    def get_window_styles(self, hwnd: int) -> tuple[int, int]:
        """Return standard and extended Win32 window style bitmasks."""
        import win32con  # type: ignore[import-untyped]
        import win32gui  # type: ignore[import-untyped]

        style = int(win32gui.GetWindowLong(hwnd, win32con.GWL_STYLE))
        ex_style = int(win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE))
        return style, ex_style

    def list_monitors(self) -> list[MonitorInfo]:
        """Enumerate attached monitors with 1-based indexing (primary first)."""
        entries = self._enumerate_monitor_entries()
        return [monitor for _, monitor in entries]

    def get_monitor_for_hwnd(self, hwnd: int) -> MonitorInfo:
        """Return metadata for the monitor nearest to ``hwnd``."""
        import win32api  # type: ignore[import-untyped]
        import win32con  # type: ignore[import-untyped]

        entries = self._enumerate_monitor_entries()
        target_handle = int(
            win32api.MonitorFromWindow(hwnd, win32con.MONITOR_DEFAULTTONEAREST)
        )
        for handle, monitor in entries:
            if handle == target_handle:
                return monitor

        if entries:
            return entries[0][1]

        empty_rect = Rect(left=0, top=0, width=0, height=0)
        return MonitorInfo(
            index=1,
            bounds=empty_rect,
            work_area=empty_rect,
            is_primary=True,
        )

    def _enumerate_monitor_entries(self) -> list[tuple[int, MonitorInfo]]:
        """Enumerate display monitors paired with their raw Win32 handles."""
        import win32api  # type: ignore[import-untyped]

        raw_entries: list[tuple[int, bool, Rect, Rect, str]] = []
        for h_monitor, _hdc, _rect in win32api.EnumDisplayMonitors(None, None):
            info = win32api.GetMonitorInfo(h_monitor)
            bounds = Rect.from_ltrb(*info["Monitor"])
            work_area = Rect.from_ltrb(*info["Work"])
            is_primary = bool(info.get("Flags", 0) & MONITORINFOF_PRIMARY)
            device_name = str(info.get("Device", ""))
            raw_entries.append(
                (int(h_monitor), is_primary, bounds, work_area, device_name)
            )

        raw_entries.sort(key=lambda item: (not item[1], item[2].left, item[2].top))

        result: list[tuple[int, MonitorInfo]] = []
        for idx, (handle, is_primary, bounds, work_area, device_name) in enumerate(
            raw_entries,
            start=1,
        ):
            result.append(
                (
                    handle,
                    MonitorInfo(
                        index=idx,
                        bounds=bounds,
                        work_area=work_area,
                        is_primary=is_primary,
                        device_name=device_name,
                    ),
                )
            )
        return result


class WindowService:
    """Provides geometry, monitor, and display mode info for the game window.

    This service only inspects OS windows and does not detect League match
    states or capture pixels.
    """

    def __init__(
        self,
        backend: WindowBackendInterface | None = None,
        logger: logging.Logger | None = None,
    ) -> None:
        """Initialize the service with an OS window backend."""
        self._logger = logger or logging.getLogger(__name__)
        self._backend: WindowBackendInterface = backend or Win32WindowBackend(
            logger=self._logger
        )

    def list_monitors(self) -> list[MonitorInfo]:
        """Return metadata for all attached display monitors."""
        return self._backend.list_monitors()

    def get_window_info(self, hwnd: int) -> WindowInfo | None:
        """Build a :class:`WindowInfo` snapshot for ``hwnd``."""
        if not hwnd or not self._backend.is_window(hwnd):
            return None

        try:
            title = self._backend.get_window_title(hwnd)
            pid = self._backend.get_window_pid(hwnd)
            process_name = self._backend.get_process_name(pid)
            is_minimized = self._backend.is_minimized(hwnd)
            is_foreground = self._backend.get_foreground_hwnd() == hwnd
            window_rect = self._backend.get_window_rect(hwnd)
            client_rect = (
                Rect(left=0, top=0, width=0, height=0)
                if is_minimized
                else self._backend.get_client_rect_screen(hwnd)
            )
            monitor = self._backend.get_monitor_for_hwnd(hwnd)
            style, ex_style = self._backend.get_window_styles(hwnd)
        except Exception as exc:
            self._logger.debug("Failed to inspect window hwnd=%s: %s", hwnd, exc)
            return None

        display_mode, is_fullscreen, is_borderless = classify_display_mode(
            window_rect=window_rect,
            monitor_bounds=monitor.bounds,
            style=style,
            ex_style=ex_style,
            is_minimized=is_minimized,
        )

        return WindowInfo(
            hwnd=hwnd,
            title=title,
            pid=pid,
            process_name=process_name,
            window_rect=window_rect,
            client_rect=client_rect,
            monitor=monitor,
            is_minimized=is_minimized,
            is_foreground=is_foreground,
            is_fullscreen=is_fullscreen,
            is_borderless=is_borderless,
            display_mode=display_mode,
        )

    def find_game_window(
        self,
        title: str | None = None,
        process_name: str | None = None,
    ) -> WindowInfo | None:
        """Locate the League of Legends game window using prioritized matching.

        Matching order:
        1. Exact process name and exact window title.
        2. Exact process name.
        3. Exact window title (excluding League Client launcher processes).
        """
        target_title = (title or _DEFAULT_GAME_TITLE).strip().lower()
        target_process = (process_name or _DEFAULT_GAME_PROCESS).strip().lower()

        best_candidate: tuple[int, WindowInfo] | None = None

        for hwnd in self._backend.enum_visible_windows():
            raw_title = self._backend.get_window_title(hwnd).strip()
            pid = self._backend.get_window_pid(hwnd)
            proc_name = self._backend.get_process_name(pid).strip()

            title_match = bool(target_title) and raw_title.lower() == target_title
            process_match = bool(target_process) and proc_name.lower() == target_process

            if not title_match and not process_match:
                continue

            if not process_match and proc_name.lower() in _EXCLUDED_LAUNCHER_PROCESSES:
                continue

            score = (2 if process_match else 0) + (1 if title_match else 0)
            if best_candidate is not None and score <= best_candidate[0]:
                continue

            info = self.get_window_info(hwnd)
            if info is None:
                continue

            best_candidate = (score, info)
            if score == 3:
                break

        return best_candidate[1] if best_candidate is not None else None
