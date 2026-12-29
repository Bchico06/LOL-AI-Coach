"""Abstract base rule and evaluation context for the Decision Engine."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

from backend.domain.advice import AdviceCategory, AdvicePriority, CoachingAdvice
from backend.league.game_state import GameState
from backend.memory.game_memory import GameMemory
from backend.vision.vision_provider import VisionAnalysis


@dataclass(frozen=True, slots=True)
class RuleContext:
    """Read-only inputs passed to every tactical coaching rule."""

    game_state: GameState
    vision: VisionAnalysis | None
    memory: GameMemory
    language: str = "es"


class BaseRule(ABC):
    """Contract for deterministic coaching rules that run without an LLM."""

    rule_id: str = "base_rule"
    category: AdviceCategory = AdviceCategory.GENERAL
    priority: AdvicePriority = AdvicePriority.LOW
    cooldown_seconds: float = 45.0

    @abstractmethod
    def evaluate(self, ctx: RuleContext) -> CoachingAdvice | None:
        """Return a :class:`CoachingAdvice` if this rule triggers, else ``None``."""

    @staticmethod
    def localize(language: str, es: str, en: str) -> str:
        """Select Spanish or English copy based on configured app language."""
        return en if language.lower().startswith("en") else es
