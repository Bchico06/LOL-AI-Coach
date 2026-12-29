"""Transparent click-through PySide6 overlay package."""

from .overlay_manager import (
    HeadlessOverlayBackend,
    OverlayAlert,
    OverlayBackendInterface,
    OverlayIndicators,
    OverlayMinimapMarker,
    OverlayService,
    OverlaySnapshot,
    OverlayStateStore,
    PySide6OverlayBackend,
    serialize_snapshot,
)

__all__ = [
    "HeadlessOverlayBackend",
    "OverlayAlert",
    "OverlayBackendInterface",
    "OverlayIndicators",
    "OverlayMinimapMarker",
    "OverlayService",
    "OverlaySnapshot",
    "OverlayStateStore",
    "PySide6OverlayBackend",
    "serialize_snapshot",
]
