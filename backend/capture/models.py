"""Domain models for window inspection and screen capture."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path

import numpy as np
from numpy.typing import NDArray


class WindowDisplayMode(StrEnum):
    """Display presentation mode of a detected window."""

    WINDOWED = "windowed"
    BORDERLESS = "borderless"
    FULLSCREEN = "fullscreen"
    MINIMIZED = "minimized"
    UNKNOWN = "unknown"


class CaptureRegionType(StrEnum):
    """Logical screen regions captured from the League of Legends window."""

    FULL = "full"
    MINIMAP = "minimap"
    HUD = "hud"
    SCOREBOARD = "scoreboard"
    CUSTOM = "custom"


@dataclass(frozen=True, slots=True)
class Rect:
    """Screen-space rectangle defined by origin and dimensions in pixels."""

    left: int
    top: int
    width: int
    height: int

    @property
    def right(self) -> int:
        """Right-edge X coordinate in screen pixels."""
        return self.left + self.width

    @property
    def bottom(self) -> int:
        """Bottom-edge Y coordinate in screen pixels."""
        return self.top + self.height

    @property
    def is_valid(self) -> bool:
        """Return whether the rectangle has strictly positive dimensions."""
        return self.width > 0 and self.height > 0

    def to_mss_monitor(self) -> dict[str, int]:
        """Convert to the dictionary format expected by ``mss.grab``."""
        return {
            "left": self.left,
            "top": self.top,
            "width": self.width,
            "height": self.height,
        }

    @classmethod
    def from_ltrb(cls, left: int, top: int, right: int, bottom: int) -> Rect:
        """Construct a :class:`Rect` from ``(left, top, right, bottom)`` edges."""
        return cls(
            left=left,
            top=top,
            width=max(0, right - left),
            height=max(0, bottom - top),
        )


@dataclass(frozen=True, slots=True)
class MonitorInfo:
    """Geometry and identification metadata for a physical display monitor."""

    index: int
    bounds: Rect
    work_area: Rect
    is_primary: bool
    device_name: str = ""


@dataclass(frozen=True, slots=True)
class WindowInfo:
    """Geometry and presentation state of a top-level OS window."""

    hwnd: int
    title: str
    pid: int
    process_name: str
    window_rect: Rect
    client_rect: Rect
    monitor: MonitorInfo
    is_minimized: bool
    is_foreground: bool
    is_fullscreen: bool
    is_borderless: bool
    display_mode: WindowDisplayMode

    @property
    def width(self) -> int:
        """Drawable client-area width in pixels."""
        return self.client_rect.width

    @property
    def height(self) -> int:
        """Drawable client-area height in pixels."""
        return self.client_rect.height

    @property
    def left(self) -> int:
        """Drawable client-area left coordinate in screen pixels."""
        return self.client_rect.left

    @property
    def top(self) -> int:
        """Drawable client-area top coordinate in screen pixels."""
        return self.client_rect.top

    @property
    def is_capturable(self) -> bool:
        """Return whether the window currently exposes a valid capture area."""
        return not self.is_minimized and self.client_rect.is_valid


@dataclass(frozen=True, slots=True)
class CapturedFrame:
    """Single captured image region stored in BGR format."""

    region_type: CaptureRegionType
    region: Rect
    image: NDArray[np.uint8]
    timestamp: datetime = field(default_factory=lambda: datetime.now(UTC))
    saved_path: Path | None = None

    @property
    def width(self) -> int:
        """Captured image width in pixels."""
        return int(self.image.shape[1]) if self.image.ndim >= 2 else 0

    @property
    def height(self) -> int:
        """Captured image height in pixels."""
        return int(self.image.shape[0]) if self.image.ndim >= 2 else 0


@dataclass(frozen=True, slots=True)
class CaptureBundle:
    """Atomic set of captured regions extracted from a single game frame."""

    window: WindowInfo
    frames: dict[CaptureRegionType, CapturedFrame]
    captured_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    duration_ms: float = 0.0
