"""Application orchestration package."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from .application_context import ApplicationContext
from .state_machine import StateMachine
from .states import AppState

if TYPE_CHECKING:
    from .application import Application

__all__ = [
    "AppState",
    "Application",
    "ApplicationContext",
    "StateMachine",
]


def __getattr__(name: str) -> Any:
    """Lazily import Application to avoid circular imports with services."""
    if name == "Application":
        from .application import Application

        return Application
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
