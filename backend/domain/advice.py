"""Shared coaching advice domain models used across backend services."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import IntEnum, StrEnum
from uuid import uuid4

from pydantic import BaseModel, Field


class AdvicePriority(IntEnum):
    """Urgency levels governing rule ranking, voice preemption, and alert styling."""

    LOW = 1
    MEDIUM = 2
    HIGH = 3
    CRITICAL = 4


class AdviceCategory(StrEnum):
    """Tactical category of a coaching recommendation."""

    OBJECTIVE = "objective"
    RECALL = "recall"
    ITEMS = "items"
    GANK = "gank"
    ROTATION = "rotation"
    TEAMFIGHT = "teamfight"
    COOLDOWN = "cooldown"
    VISION = "vision"
    SURVIVAL = "survival"
    FARMING = "farming"
    GENERAL = "general"


class MinimapAlert(BaseModel):
    """Optional visual highlight or pin rendered on top of the game minimap."""

    label: str
    zone: str = "minimap"
    color: str = "#ff4d4f"
    duration_seconds: float = Field(default=5.0, gt=0)
    x_ratio: float | None = Field(default=None, ge=0.0, le=1.0)
    y_ratio: float | None = Field(default=None, ge=0.0, le=1.0)
    marker_style: str = "border"


class CoachingAdvice(BaseModel):
    """Single actionable recommendation emitted onto the EventBus."""

    advice_id: str = Field(default_factory=lambda: uuid4().hex[:12])
    rule_id: str
    category: AdviceCategory
    priority: AdvicePriority
    message: str
    short_text: str = ""
    source: str = "rules"
    cooldown_seconds: float = Field(default=30.0, ge=0.0)
    minimap_alert: MinimapAlert | None = None
    game_time: float = Field(default=0.0, ge=0.0)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @property
    def display_text(self) -> str:
        """Return compact banner text, falling back to full message."""
        return self.short_text or self.message
