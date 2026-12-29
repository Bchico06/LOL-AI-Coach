"""Abstract VisionProvider contract and structured visual analysis models."""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field

from backend.capture.models import CaptureBundle


class VisionThreatLevel(StrEnum):
    """Perceived immediate tactical risk derived from visual scene context."""

    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class MinimapObservation(BaseModel):
    """Structured minimap cues extracted by the vision model."""

    visible_enemies: int = Field(default=0, ge=0, le=5)
    missing_enemies: int = Field(default=0, ge=0, le=5)
    enemy_jungler_side: str = "unknown"
    wave_state: str = "unknown"
    wards_visible: int = Field(default=0, ge=0)


class VisionAnalysis(BaseModel):
    """Structured output returned by any :class:`VisionProvider`."""

    summary: str = ""
    phase_hint: str = "unknown"
    threat_level: VisionThreatLevel = VisionThreatLevel.LOW
    in_teamfight: bool = False
    gank_opportunity: str = "none"
    gank_ping_detected: bool = False
    pinged_lane: str = "none"
    gank_verdict: str = "unknown"
    recommended_action: str = ""
    minimap: MinimapObservation = Field(default_factory=MinimapObservation)
    key_observations: list[str] = Field(default_factory=list)
    recommended_focus: str = ""
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)
    provider: str = ""
    model: str = ""
    latency_ms: float = Field(default=0.0, ge=0.0)
    raw_response: str = ""
    analyzed_at: datetime = Field(default_factory=lambda: datetime.now(UTC))


class VisionProvider(ABC):
    """Abstract interface isolating AI vision backends from the application.

    Concrete providers (e.g., :class:`QwenProvider` over ``llama.cpp`` or
    local Ollama) must implement this interface so models can be swapped
    without affecting any other module.
    """

    @property
    @abstractmethod
    def name(self) -> str:
        """Return the canonical identifier of this provider."""

    @abstractmethod
    def analyze(
        self,
        bundle: CaptureBundle,
        game_context: dict[str, Any] | None = None,
    ) -> VisionAnalysis:
        """Analyze a captured frame bundle and return structured visual data."""

    @abstractmethod
    def is_available(self) -> bool:
        """Return whether the underlying model backend is reachable."""

    def close(self) -> None:  # noqa: B027
        """Release resources held by the provider."""
