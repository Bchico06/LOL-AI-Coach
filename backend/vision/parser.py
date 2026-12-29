"""Fault-tolerant JSON parser for vision LLM responses."""

from __future__ import annotations

import json
import re
from typing import Any

from pydantic import ValidationError

from backend.vision.vision_provider import (
    MinimapObservation,
    VisionAnalysis,
    VisionThreatLevel,
)


class VisionParseError(ValueError):
    """Raised when a vision model response cannot be parsed into valid JSON."""


class VisionResponseParser:
    """Extracts and validates :class:`VisionAnalysis` payloads from raw text."""

    _FENCE_PATTERN = re.compile(
        r"```(?:json)?\s*(\{.*?\})\s*```",
        re.DOTALL | re.IGNORECASE,
    )

    def parse(
        self,
        raw_text: str,
        provider: str = "",
        model: str = "",
        latency_ms: float = 0.0,
    ) -> VisionAnalysis:
        """Parse ``raw_text`` into a validated :class:`VisionAnalysis`."""
        payload = self._extract_json_dict(raw_text)
        normalized = self._normalize_payload(payload)
        normalized["provider"] = provider
        normalized["model"] = model
        normalized["latency_ms"] = max(0.0, float(latency_ms))
        normalized["raw_response"] = raw_text

        try:
            return VisionAnalysis.model_validate(normalized)
        except ValidationError as exc:
            raise VisionParseError(
                f"Vision JSON failed schema validation: {exc}"
            ) from exc

    def _extract_json_dict(self, raw_text: str) -> dict[str, Any]:
        """Extract the first valid JSON object from raw model output."""
        cleaned = raw_text.strip()
        if not cleaned:
            raise VisionParseError("Vision model returned an empty response.")

        candidates: list[str] = [cleaned]
        fence_match = self._FENCE_PATTERN.search(cleaned)
        if fence_match is not None:
            candidates.insert(0, fence_match.group(1).strip())

        for extracted in self._iter_balanced_objects(cleaned):
            if extracted not in candidates:
                candidates.append(extracted)

        for candidate in candidates:
            try:
                parsed = json.loads(candidate)
            except json.JSONDecodeError:
                continue
            if isinstance(parsed, dict):
                return parsed

        raise VisionParseError("No valid JSON object found in vision response.")

    @staticmethod
    def _iter_balanced_objects(text: str) -> list[str]:
        """Locate all balanced top-level ``{...}`` blocks ignoring braced strings."""
        objects: list[str] = []
        search_pos = 0

        while search_pos < len(text):
            start = text.find("{", search_pos)
            if start == -1:
                break

            depth = 0
            in_string = False
            escaped = False
            found_end: int | None = None

            for idx in range(start, len(text)):
                ch = text[idx]
                if escaped:
                    escaped = False
                    continue
                if ch == "\\" and in_string:
                    escaped = True
                    continue
                if ch == '"':
                    in_string = not in_string
                    continue
                if in_string:
                    continue
                if ch == "{":
                    depth += 1
                elif ch == "}":
                    depth -= 1
                    if depth == 0:
                        found_end = idx
                        break

            if found_end is None:
                break

            objects.append(text[start : found_end + 1])
            search_pos = found_end + 1

        return objects

    @staticmethod
    def _normalize_payload(payload: dict[str, Any]) -> dict[str, Any]:
        """Coerce minor LLM formatting quirks into clean schema values."""
        data = dict(payload)

        raw_threat = str(data.get("threat_level", "low")).strip().lower()
        valid_threats = {member.value for member in VisionThreatLevel}
        data["threat_level"] = (
            raw_threat if raw_threat in valid_threats else VisionThreatLevel.LOW.value
        )

        raw_gank = str(data.get("gank_opportunity", "none")).strip().lower()
        data["gank_opportunity"] = (
            raw_gank if raw_gank in ("top", "mid", "bot", "none") else "none"
        )
        data["gank_ping_detected"] = bool(data.get("gank_ping_detected", False))
        raw_pinged = str(data.get("pinged_lane", "none")).strip().lower()
        data["pinged_lane"] = (
            raw_pinged if raw_pinged in ("top", "mid", "bot", "none") else "none"
        )
        raw_verdict = str(data.get("gank_verdict", "unknown")).strip().lower()
        data["gank_verdict"] = (
            raw_verdict if raw_verdict in ("gank", "farm", "unknown") else "unknown"
        )
        data["recommended_action"] = str(data.get("recommended_action", "")).strip()

        raw_confidence = data.get("confidence", 0.5)
        try:
            confidence = float(raw_confidence)
        except (TypeError, ValueError):
            confidence = 0.0
        data["confidence"] = max(0.0, min(1.0, confidence))

        raw_obs = data.get("key_observations", [])
        if isinstance(raw_obs, str):
            data["key_observations"] = [raw_obs] if raw_obs.strip() else []
        elif isinstance(raw_obs, list):
            data["key_observations"] = [
                str(item).strip() for item in raw_obs if str(item).strip()
            ]
        else:
            data["key_observations"] = []

        raw_minimap = data.get("minimap")
        if isinstance(raw_minimap, dict):
            minimap = dict(raw_minimap)
            minimap["visible_enemies"] = _clamp_int(
                minimap.get("visible_enemies", 0),
                0,
                5,
            )
            minimap["missing_enemies"] = _clamp_int(
                minimap.get("missing_enemies", 0),
                0,
                5,
            )
            minimap["wards_visible"] = max(
                0,
                _clamp_int(minimap.get("wards_visible", 0), 0, 50),
            )
            data["minimap"] = minimap
        else:
            data["minimap"] = MinimapObservation().model_dump()

        return data


def _clamp_int(value: Any, low: int, high: int) -> int:
    """Safely convert ``value`` to an integer clamped to ``[low, high]``."""
    try:
        numeric = int(value)
    except (TypeError, ValueError):
        return low
    return max(low, min(high, numeric))
