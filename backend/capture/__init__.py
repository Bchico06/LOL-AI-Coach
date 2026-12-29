"""Window detection and screen capture package."""

from .capture_manager import (
    CaptureService,
    MSSScreenGrabber,
    ScreenGrabberInterface,
    ScreenshotSaver,
)
from .models import (
    CaptureBundle,
    CapturedFrame,
    CaptureRegionType,
    MonitorInfo,
    Rect,
    WindowDisplayMode,
    WindowInfo,
)
from .regions import DEFAULT_LOL_REGIONS, NormalizedRegion, RegionCalculator
from .window_detector import (
    Win32WindowBackend,
    WindowBackendInterface,
    WindowService,
    classify_display_mode,
)

__all__ = [
    "CaptureBundle",
    "CaptureRegionType",
    "CaptureService",
    "CapturedFrame",
    "DEFAULT_LOL_REGIONS",
    "MSSScreenGrabber",
    "MonitorInfo",
    "NormalizedRegion",
    "Rect",
    "RegionCalculator",
    "ScreenGrabberInterface",
    "ScreenshotSaver",
    "Win32WindowBackend",
    "WindowBackendInterface",
    "WindowDisplayMode",
    "WindowInfo",
    "WindowService",
    "classify_display_mode",
]
