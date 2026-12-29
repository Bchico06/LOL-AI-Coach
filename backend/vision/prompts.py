"""Prompt construction for League of Legends visual frame analysis."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from backend.capture.models import CaptureRegionType


@dataclass(frozen=True, slots=True)
class VisionPrompt:
    """System and user prompt pair sent to a multimodal vision model."""

    system_prompt: str
    user_prompt: str


class VisionPromptBuilder:
    """Builds concise, role-aware, JSON-strict prompts for League visual coaching."""

    _SYSTEM_PROMPT_ES = (
        "Sos un coach experto de League of Legends analizando capturas en vivo "
        "(minimapa y pantalla de juego). Respondé ÚNICAMENTE con un objeto JSON "
        "válido sin markdown ni texto extra. Los campos 'summary', "
        "'recommended_action' y 'recommended_focus' deben estar en español "
        "rioplatense natural, corto y directo (máximo 15 palabras). No inventes "
        "datos que no se vean; usá 'unknown' o 'none' si no estás seguro."
    )

    _SYSTEM_PROMPT_EN = (
        "You are an expert League of Legends live coach analyzing gameplay "
        "screenshots (minimap and full game screen). Return ONLY a single valid "
        "JSON object with no markdown or extra prose. Keep 'summary', "
        "'recommended_action', and 'recommended_focus' short and actionable "
        "(under 15 words). Do not invent unseen facts; use 'unknown' or 'none'."
    )

    _SCHEMA_DESCRIPTION = (
        "Return ONLY valid JSON with this exact schema:\n"
        "{\n"
        '  "summary": "short 1-sentence tactical scene description",\n'
        '  "phase_hint": "laning|skirmish|teamfight|objective|recall|unknown",\n'
        '  "threat_level": "low|medium|high|critical",\n'
        '  "in_teamfight": true or false,\n'
        '  "gank_opportunity": "top|mid|bot|none",\n'
        '  "recommended_action": "single concrete call to do right now",\n'
        '  "minimap": {\n'
        '    "visible_enemies": integer 0-5,\n'
        '    "missing_enemies": integer 0-5,\n'
        '    "enemy_jungler_side": "top|mid|bot|unknown",\n'
        '    "wave_state": "pushing|frozen|under_ally_tower|neutral|unknown",\n'
        '    "wards_visible": integer >= 0\n'
        "  },\n"
        '  "key_observations": ["up to 3 short factual visual cues"],\n'
        '  "recommended_focus": "short focus area",\n'
        '  "confidence": number between 0.0 and 1.0\n'
        "}"
    )

    def build(
        self,
        regions: list[CaptureRegionType],
        game_context: dict[str, Any] | None = None,
        language: str = "es",
    ) -> VisionPrompt:
        """Build a system/user prompt tailored to the player's role and regions."""
        is_en = language.lower().startswith("en")
        system_prompt = self._SYSTEM_PROMPT_EN if is_en else self._SYSTEM_PROMPT_ES
        region_names = ", ".join(region.value for region in regions) or "full"
        role = str((game_context or {}).get("role", "unknown")).upper()

        if role == "JUNGLE":
            role_guidance = (
                "The player is JUNGLE. Inspect the minimap carefully to spot "
                "overextended enemy lanes for ganks (set gank_opportunity to "
                "top/mid/bot or none), locate the enemy jungler, and give a "
                "clear next macro call in recommended_action (gank lane, "
                "counter-gank, farm camps, invade, or set up Dragon/Baron)."
            )
        else:
            role_guidance = (
                f"The player's role is {role}. Inspect the minimap and screen "
                "for wave state, enemy jungler threat, roam/gank opportunities, "
                "wards, and teamfights, then give one concise tactical call in "
                "recommended_action."
            )

        parts = [
            f"Attached image regions in order: {region_names}.",
            role_guidance,
        ]

        if game_context:
            compact_context = json.dumps(
                game_context,
                ensure_ascii=True,
                separators=(",", ":"),
            )
            parts.append(f"Authoritative live API context: {compact_context}")

        parts.append(self._SCHEMA_DESCRIPTION)

        return VisionPrompt(
            system_prompt=system_prompt,
            user_prompt="\n\n".join(parts),
        )
