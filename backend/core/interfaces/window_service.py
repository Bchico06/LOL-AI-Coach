"""Protocol interface for operating-system window inspection services."""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from backend.capture.models import MonitorInfo, WindowInfo


class WindowServiceInterface(Protocol):
    """Contract for discovering and inspecting the game window."""

    def find_game_window(
        self,
        title: str | None = None,
        process_name: str | None = None,
    ) -> WindowInfo | None:
        """Locate the League of Legends game window if present."""
        ...

    def get_window_info(self, hwnd: int) -> WindowInfo | None:
        """Return geometry and display metadata for a window handle."""
        ...

    def list_monitors(self) -> list[MonitorInfo]:
        """Return metadata for all attached display monitors."""
        ...
