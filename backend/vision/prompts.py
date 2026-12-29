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
        "Sos un coach profesional de League of Legends analizando capturas en vivo "
        "(minimapa y pantalla de juego). Respondé ÚNICAMENTE con un objeto JSON "
        "válido sin markdown ni texto extra. TODOS los textos libres ('summary', "
        "'recommended_action', 'recommended_focus', 'key_observations') DEBEN estar "
        "100% en español rioplatense natural, corto y directo (máximo 14 palabras), "
        "NUNCA en inglés. No inventes datos que no se vean."
    )

    _SYSTEM_PROMPT_EN = (
        "You are an expert League of Legends live coach analyzing gameplay "
        "screenshots (minimap and full game screen). Return ONLY a single valid "
        "JSON object with no markdown or extra prose. Keep 'summary', "
        "'recommended_action', and 'recommended_focus' short and actionable "
        "(under 14 words). Do not invent unseen facts; use 'unknown' or 'none'."
    )

    _SCHEMA_ES = (
        "Devolvé ÚNICAMENTE JSON válido con este esquema exacto:\n"
        "{\n"
        '  "summary": "descripción táctica breve en español",\n'
        '  "phase_hint": "laning|skirmish|teamfight|objective|recall|unknown",\n'
        '  "threat_level": "low|medium|high|critical",\n'
        '  "in_teamfight": true o false,\n'
        '  "gank_opportunity": "top|mid|bot|none",\n'
        '  "gank_ping_detected": true o false,\n'
        '  "pinged_lane": "top|mid|bot|none",\n'
        '  "gank_verdict": "gank|farm|unknown",\n'
        '  "recommended_action": "una sola orden concreta en español",\n'
        '  "minimap": {\n'
        '    "visible_enemies": entero 0-5,\n'
        '    "missing_enemies": entero 0-5,\n'
        '    "enemy_jungler_side": "top|mid|bot|unknown",\n'
        '    "wave_state": "pushing|frozen|under_ally_tower|neutral|unknown",\n'
        '    "wards_visible": entero >= 0\n'
        "  },\n"
        '  "key_observations": ["hasta 2 datos visuales breves en español"],\n'
        '  "recommended_focus": "foco breve en español",\n'
        '  "confidence": número entre 0.0 y 1.0\n'
        "}"
    )

    _SCHEMA_EN = (
        "Return ONLY valid JSON with this exact schema:\n"
        "{\n"
        '  "summary": "short 1-sentence tactical scene description",\n'
        '  "phase_hint": "laning|skirmish|teamfight|objective|recall|unknown",\n'
        '  "threat_level": "low|medium|high|critical",\n'
        '  "in_teamfight": true or false,\n'
        '  "gank_opportunity": "top|mid|bot|none",\n'
        '  "gank_ping_detected": true or false,\n'
        '  "pinged_lane": "top|mid|bot|none",\n'
        '  "gank_verdict": "gank|farm|unknown",\n'
        '  "recommended_action": "single concrete call to do right now",\n'
        '  "minimap": {\n'
        '    "visible_enemies": integer 0-5,\n'
        '    "missing_enemies": integer 0-5,\n'
        '    "enemy_jungler_side": "top|mid|bot|unknown",\n'
        '    "wave_state": "pushing|frozen|under_ally_tower|neutral|unknown",\n'
        '    "wards_visible": integer >= 0\n'
        "  },\n"
        '  "key_observations": ["up to 2 short factual visual cues"],\n'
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

        if is_en:
            if role == "JUNGLE":
                role_guidance = (
                    "The player is JUNGLE. Inspect the minimap for overextended "
                    "enemy lanes (gank_opportunity) AND check if the player or "
                    "team pinged a lane with On My Way / Assist pings "
                    "(gank_ping_detected + pinged_lane). Decide gank_verdict "
                    "('gank' if worth forcing, 'farm' if farming camps is better)."
                )
            else:
                role_guidance = (
                    f"The player's role is {role}. Inspect minimap and screen for "
                    "wave state, enemy jungler threat, roam/gank pings, wards, "
                    "and teamfights."
                )
            parts = [f"Attached image regions in order: {region_names}.", role_guidance]
            if game_context:
                compact = json.dumps(
                    game_context, ensure_ascii=True, separators=(",", ":")
                )
                parts.append(f"Authoritative live API context: {compact}")
            parts.append(self._SCHEMA_EN)
        else:
            if role == "JUNGLE":
                role_guidance = (
                    "El jugador es JUNGLA. Revisá el minimapa para detectar: "
                    "1) Si hay un ping azul ('Voy en camino') o amarillo ('Ayuda') "
                    "en top/mid/bot (marcá gank_ping_detected=true, pinged_lane y "
                    "decidí gank_verdict='gank' si vale la pena o 'farm' si "
                    "conviene farmear campamentos). "
                    "2) Qué línea enemiga está adelantada (gank_opportunity) y "
                    "dónde se vio al jungla rival. Escribí recommended_action "
                    "100% en español."
                )
            else:
                role_guidance = (
                    f"El rol del jugador es {role}. Revisá minimapa y pantalla "
                    "buscando pings de gank (gank_ping_detected/pinged_lane), "
                    "estado de oleada, amenaza del jungla rival, wards y peleas. "
                    "Escribí recommended_action 100% en español."
                )
            parts = [
                f"Regiones de imagen adjuntas en orden: {region_names}.",
                role_guidance,
            ]
            if game_context:
                compact = json.dumps(
                    game_context, ensure_ascii=False, separators=(",", ":")
                )
                parts.append(f"Datos exactos de la API del juego: {compact}")
            parts.append(self._SCHEMA_ES)

        return VisionPrompt(
            system_prompt=system_prompt,
            user_prompt="\n\n".join(parts),
        )
