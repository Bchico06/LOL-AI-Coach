"""Advice fusion and localized copy builder for the CoachEngine."""

from __future__ import annotations

from backend.domain.advice import (
    AdviceCategory,
    AdvicePriority,
    CoachingAdvice,
    MinimapAlert,
)
from backend.league.game_state import GameState
from backend.vision.vision_provider import VisionAnalysis, VisionThreatLevel


class CoachPromptBuilder:
    """Converts vision cues into advice and enriches rule advice with context."""

    _THREAT_TO_PRIORITY: dict[VisionThreatLevel, AdvicePriority] = {
        VisionThreatLevel.LOW: AdvicePriority.LOW,
        VisionThreatLevel.MEDIUM: AdvicePriority.MEDIUM,
        VisionThreatLevel.HIGH: AdvicePriority.HIGH,
        VisionThreatLevel.CRITICAL: AdvicePriority.CRITICAL,
    }

    def build_from_vision(
        self,
        vision: VisionAnalysis,
        game_state: GameState | None = None,
        language: str = "es",
    ) -> CoachingAdvice | None:
        """Build a coaching recommendation directly from a strong visual cue."""
        if vision.confidence < 0.6:
            return None

        action = vision.recommended_action.strip()
        focus = vision.recommended_focus.strip()
        summary = vision.summary.strip()
        if not action and not focus and not summary:
            return None

        priority = self._THREAT_TO_PRIORITY.get(
            vision.threat_level,
            AdvicePriority.LOW,
        )
        if action and priority < AdvicePriority.MEDIUM:
            priority = AdvicePriority.MEDIUM
        if priority < AdvicePriority.MEDIUM and not focus:
            return None

        if action:
            message = action
            short_text = action[:64]
        elif focus and summary and focus.lower() not in summary.lower():
            message = f"{summary} {focus}"
            short_text = focus[:64]
        else:
            message = focus or summary
            short_text = message[:64]

        minimap_alert = (
            MinimapAlert(label="ALERT", color="#f59e0b")
            if priority >= AdvicePriority.HIGH
            else None
        )
        category = (
            AdviceCategory.GANK
            if vision.gank_opportunity in ("top", "mid", "bot")
            else (
                AdviceCategory.TEAMFIGHT
                if vision.in_teamfight
                else (
                    AdviceCategory.ROTATION
                    if vision.minimap.missing_enemies >= 2
                    else AdviceCategory.GENERAL
                )
            )
        )

        return CoachingAdvice(
            rule_id=f"vision_{category.value}",
            category=category,
            priority=priority,
            message=message,
            short_text=short_text,
            source="vision",
            cooldown_seconds=25.0,
            minimap_alert=minimap_alert,
            game_time=game_state.game_time if game_state is not None else 0.0,
        )

    def enrich_rule_advice(
        self,
        advice: CoachingAdvice,
        vision: VisionAnalysis | None,
        language: str = "es",
    ) -> CoachingAdvice:
        """Augment a rule-based advice with complementary visual cues if relevant."""
        if vision is None or vision.confidence < 0.65 or advice.source == "hybrid":
            return advice

        jungler_side = vision.minimap.enemy_jungler_side
        if advice.category == AdviceCategory.OBJECTIVE and jungler_side in (
            "top",
            "mid",
            "bot",
        ):
            extra = (
                f" Enemy jungler last seen {jungler_side}."
                if language.lower().startswith("en")
                else f" Jungla enemigo visto por {jungler_side}."
            )
            return advice.model_copy(
                update={
                    "message": f"{advice.message}{extra}",
                    "source": "hybrid",
                }
            )

        return advice
