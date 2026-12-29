"""Pydantic configuration models for LOL AI Coach."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class AppSettings(BaseModel):
    """General application metadata and runtime flags."""

    name: str
    version: str
    debug: bool = False
    language: Literal["es", "en"] = "es"
    profile: str = "balanced"
    check_updates: bool = False
    github_repo: str = "Bchico06/LOL-AI-Coach"


class LeagueSettings(BaseModel):
    """Configuration for League of Legends client and live game detection."""

    poll_interval: float = Field(default=2.0, gt=0)
    game_data_poll_interval: float = Field(default=1.0, gt=0)
    champ_select_poll_interval: float = Field(default=1.5, gt=0)
    auto_runes: bool = True
    request_timeout: float = Field(default=2.0, gt=0)
    live_client_url: str = "https://127.0.0.1:2999"
    lockfile_paths: list[str] = Field(
        default_factory=lambda: [
            r"C:\Riot Games\League of Legends\lockfile",
            r"D:\Riot Games\League of Legends\lockfile",
        ]
    )


class CaptureSettings(BaseModel):
    """Configuration for window detection and screen capture."""

    fps: float = Field(default=1.0, gt=0)
    monitor: int = Field(default=1, ge=1)
    window_title: str = "League of Legends (TM) Client"
    process_name: str = "League of Legends.exe"
    save_screenshots: bool = False
    screenshots_dir: str = "logs/screenshots"
    capture_only_foreground: bool = True
    capture_minimap: bool = True
    capture_hud: bool = True
    capture_scoreboard: bool = False


class VisionSettings(BaseModel):
    """Configuration for the local vision LLM server (llama.cpp or Ollama)."""

    enabled: bool = True
    endpoint: str
    timeout: int = Field(default=30, gt=0)
    model: str = "qwen2.5-vl"
    api_style: Literal["auto", "openai", "ollama"] = "auto"
    disable_thinking: bool = True
    max_tokens: int = Field(default=384, ge=32)
    temperature: float = Field(default=0.1, ge=0.0, le=2.0)
    jpeg_quality: int = Field(default=80, ge=10, le=100)
    max_image_width: int = Field(default=768, ge=128)
    min_analysis_interval: float = Field(default=2.0, ge=0.1)


class TTSSettings(BaseModel):
    """Configuration for local Piper text-to-speech output."""

    enabled: bool = True
    voice: str = "es_AR-daniela-high"
    piper_path: str = "models/piper/piper.exe"
    model_path: str = "models/piper/es_AR-daniela-high.onnx"
    volume: float = Field(default=0.85, ge=0.0, le=1.0)
    cooldown_seconds: float = Field(default=4.0, ge=0.0)
    repeat_window_seconds: float = Field(default=25.0, ge=0.0)
    max_queue_size: int = Field(default=8, ge=1)


class OverlaySettings(BaseModel):
    """Configuration for the PySide6 transparent click-through overlay."""

    enabled: bool = True
    opacity: float = Field(default=0.9, ge=0.1, le=1.0)
    alert_duration_seconds: float = Field(default=6.0, gt=0.0)
    show_indicators: bool = True
    show_minimap_alerts: bool = True
    refresh_hz: int = Field(default=10, ge=1, le=60)


class CoachSettings(BaseModel):
    """Configuration for the coaching decision and memory layer."""

    repeat_seconds: int = Field(default=20, ge=0)
    min_advice_interval: float = Field(default=5.0, ge=0.0)
    enable_vision_fusion: bool = True
    persist_history: bool = True
    database_path: str = "logs/coach_history.db"


class LoggingSettings(BaseModel):
    """Configuration for application logging."""

    level: str = "INFO"
    file: str = "logs/app.log"


class Settings(BaseModel):
    """Root application configuration loaded from YAML and optional profiles."""

    app: AppSettings
    league: LeagueSettings = Field(default_factory=LeagueSettings)
    capture: CaptureSettings
    vision: VisionSettings
    tts: TTSSettings
    overlay: OverlaySettings
    coach: CoachSettings
    logging: LoggingSettings
