"""YAML configuration loader for LOL AI Coach."""

from __future__ import annotations

from pathlib import Path

import yaml

from backend.config.settings import Settings


class ConfigLoader:
    """Loads and validates application settings from a YAML file."""

    @staticmethod
    def load(path: str | Path = "config/settings.yaml") -> Settings:
        """Read ``path`` and validate it into a :class:`Settings` instance."""
        config_path = Path(path)

        if not config_path.exists():
            raise FileNotFoundError(f"Configuration file not found: {config_path}")

        with config_path.open("r", encoding="utf-8") as file:
            data = yaml.safe_load(file) or {}

        return Settings.model_validate(data)
