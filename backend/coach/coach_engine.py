"""CoachEngine fusing GameState, VisionAnalysis, and GameMemory into single advice."""

from __future__ import annotations

import logging

from backend.coach.prompt_builder import CoachPromptBuilder
from backend.config.settings import CoachSettings
from backend.domain.advice import CoachingAdvice
from backend.league.game_state import GameState
from backend.memory.game_memory import GameMemory
from backend.rules.rule_engine import RuleEngine
from backend.vision.vision_provider import VisionAnalysis


class CoachEngine:
    """Produces a single, deduplicated coaching recommendation per decision cycle.

    Combines authoritative League API data (:class:`GameState`), local visual
    observations (:class:`VisionAnalysis`), deterministic rules
    (:class:`RuleEngine`), and short-term match memory (:class:`GameMemory`).
    Never communicates directly with TTS or Overlay modules.
    """

    def __init__(
        self,
        rule_engine: RuleEngine | None = None,
        memory: GameMemory | None = None,
        prompt_builder: CoachPromptBuilder | None = None,
        settings: CoachSettings | None = None,
        language: str = "es",
        logger: logging.Logger | None = None,
    ) -> None:
        """Initialize the CoachEngine with collaborating components."""
        self._logger = logger or logging.getLogger(__name__)
        self._rule_engine = rule_engine or RuleEngine(logger=self._logger)
        self._memory = memory or GameMemory()
        self._prompt_builder = prompt_builder or CoachPromptBuilder()
        self._settings = settings or CoachSettings()
        self._language = language

    @property
    def memory(self) -> GameMemory:
        """Expose the associated match memory instance."""
        return self._memory

    def reset_match(self) -> None:
        """Reset short-term memory when a match begins or ends."""
        self._memory.reset()

    def decide(
        self,
        game_state: GameState | None,
        vision: VisionAnalysis | None = None,
    ) -> CoachingAdvice | None:
        """Select the highest-priority valid recommendation, if any."""
        candidates: list[CoachingAdvice] = []

        if game_state is not None:
            self._memory.record_game_state(game_state)
            rule_candidates = self._rule_engine.evaluate(
                game_state=game_state,
                vision=vision,
                memory=self._memory,
                language=self._language,
            )
            for advice in rule_candidates:
                if self._settings.enable_vision_fusion:
                    advice = self._prompt_builder.enrich_rule_advice(
                        advice=advice,
                        vision=vision,
                        language=self._language,
                    )
                candidates.append(advice)

        if self._settings.enable_vision_fusion and vision is not None:
            vision_advice = self._prompt_builder.build_from_vision(
                vision=vision,
                game_state=game_state,
                language=self._language,
            )
            if vision_advice is not None:
                candidates.append(vision_advice)

        if not candidates:
            return None

        # Prefer higher priority; on ties prefer rules/hybrid over vision-only.
        source_rank = {"hybrid": 0, "rules": 1, "vision": 2}
        candidates.sort(
            key=lambda item: (
                -int(item.priority),
                source_rank.get(item.source, 3),
                item.rule_id,
            )
        )

        for candidate in candidates:
            if self._memory.can_emit(
                advice=candidate,
                global_min_interval=self._settings.min_advice_interval,
                repeat_window_seconds=float(self._settings.repeat_seconds),
            ):
                self._memory.record_advice(candidate)
                self._memory.record_event(
                    name=f"advice:{candidate.rule_id}",
                    details={
                        "category": candidate.category.value,
                        "priority": int(candidate.priority),
                        "source": candidate.source,
                    },
                    game_time=candidate.game_time,
                )
                return candidate

        return None
