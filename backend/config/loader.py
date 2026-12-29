"""YAML configuration loader with profile override support."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from backend.config.settings import Settings


class ConfigLoader:
    """Loads, merges profile overrides, and validates YAML settings."""

    @staticmethod
    def load(
        path: str | Path = "config/settings.yaml",
        profile: str | None = None,
    ) -> Settings:
        """Load base settings from ``path`` and optionally merge a profile.

        Args:
            path: Path to the base YAML configuration file.
            profile: Optional profile name overriding ``app.profile`` (e.g.,
                ``performance``, ``balanced``, ``detailed``).

        Returns:
            Validated :class:`Settings` instance.
        """
        config_path = Path(path)
        if not config_path.exists():
            raise FileNotFoundError(f"Configuration file not found: {config_path}")

        base_data = ConfigLoader._read_yaml(config_path)
        app_section = base_data.get("app")
        configured_profile = (
            app_section.get("profile") if isinstance(app_section, dict) else None
        )
        selected_profile = profile if profile is not None else configured_profile

        if selected_profile:
            profile_path = config_path.parent / "profiles" / f"{selected_profile}.yaml"
            if profile_path.is_file():
                profile_data = ConfigLoader._read_yaml(profile_path)
                base_data = ConfigLoader._deep_merge(base_data, profile_data)
            elif profile is not None:
                raise FileNotFoundError(
                    f"Configuration profile not found: {profile_path}"
                )

            if isinstance(base_data.get("app"), dict):
                base_data["app"]["profile"] = selected_profile

        return Settings.model_validate(base_data)

    @staticmethod
    def list_profiles(config_dir: str | Path = "config") -> list[str]:
        """Return sorted names of available YAML configuration profiles."""
        profiles_dir = Path(config_dir) / "profiles"
        if not profiles_dir.is_dir():
            return []
        return sorted(p.stem for p in profiles_dir.glob("*.yaml"))

    @staticmethod
    def _read_yaml(path: Path) -> dict[str, Any]:
        with path.open("r", encoding="utf-8") as file:
            raw = yaml.safe_load(file)
        return raw if isinstance(raw, dict) else {}

    @staticmethod
    def _deep_merge(
        base: dict[str, Any],
        override: dict[str, Any],
    ) -> dict[str, Any]:
        """Recursively merge ``override`` into a shallow copy of ``base``."""
        merged: dict[str, Any] = dict(base)
        for key, value in override.items():
            existing = merged.get(key)
            if isinstance(existing, dict) and isinstance(value, dict):
                merged[key] = ConfigLoader._deep_merge(existing, value)
            else:
                merged[key] = value
        return merged
