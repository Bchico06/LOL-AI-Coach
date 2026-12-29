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
    """Builds concise, JSON-strict prompts for League visual analysis."""

    _SYSTEM_PROMPT = (
        "You are a League of Legends visual analyzer running locally. "
        "Your ONLY job is to inspect gameplay screenshots (especially the "
        "minimap, positioning, wards, waves, and teamfights) and return a "
        "single valid JSON object without markdown fences or extra text. "
        "Do not invent stats that are not visible; use 'unknown' when unsure."
    )

    _SCHEMA_DESCRIPTION = (
        "Return ONLY valid JSON with this exact schema:\n"
        "{\n"
        '  "summary": "short 1-sentence tactical scene description",\n'
        '  "phase_hint": "laning|skirmish|teamfight|objective|recall|unknown",\n'
        '  "threat_level": "low|medium|high|critical",\n'
        '  "in_teamfight": true or false,\n'
        '  "minimap": {\n'
        '    "visible_enemies": integer 0-5,\n'
        '    "missing_enemies": integer 0-5,\n'
        '    "enemy_jungler_side": "top|mid|bot|unknown",\n'
        '    "wave_state": "pushing|frozen|under_ally_tower|neutral|unknown",\n'
        '    "wards_visible": integer >= 0\n'
        "  },\n"
        '  "key_observations": ["up to 3 short factual visual cues"],\n'
        '  "recommended_focus": "single concise focus area",\n'
        '  "confidence": number between 0.0 and 1.0\n'
        "}"
    )

    def build(
        self,
        regions: list[CaptureRegionType],
        game_context: dict[str, Any] | None = None,
    ) -> VisionPrompt:
        """Build a system/user prompt tailored to the attached image regions."""
        region_names = ", ".join(region.value for region in regions) or "full"
        parts = [
            f"Attached image regions in order: {region_names}.",
            (
                "Focus strictly on visual information unavailable from the "
                "League Client API: minimap enemy visibility, probable enemy "
                "jungler side, lane wave state, visible wards, and active "
                "skirmishes or teamfights."
            ),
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
            system_prompt=self._SYSTEM_PROMPT,
            user_prompt="\n\n".join(parts),
        )
