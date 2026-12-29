"""Coaching engine and EventBus dispatcher package."""

from .coach_engine import CoachEngine
from .event_dispatcher import CoachService
from .prompt_builder import CoachPromptBuilder

__all__ = [
    "CoachEngine",
    "CoachPromptBuilder",
    "CoachService",
]
