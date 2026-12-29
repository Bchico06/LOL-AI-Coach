"""Lightweight GitHub Releases update checker for LOL AI Coach."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass

import httpx

_SEMVER_RE = re.compile(r"v?(\d+)\.(\d+)\.(\d+)")


@dataclass(frozen=True, slots=True)
class UpdateInfo:
    """Result of checking for a newer published application release."""

    current_version: str
    latest_version: str
    update_available: bool
    release_url: str = ""
    release_notes: str = ""


def parse_semver(version: str) -> tuple[int, int, int]:
    """Parse ``major.minor.patch`` from a version or git tag string."""
    match = _SEMVER_RE.search(version.strip())
    if match is None:
        return (0, 0, 0)
    return (int(match.group(1)), int(match.group(2)), int(match.group(3)))


class AutoUpdater:
    """Checks GitHub Releases for newer semantic versions without modifying files."""

    def __init__(
        self,
        current_version: str,
        github_repo: str = "Bchico06/LOL-AI-Coach",
        timeout: float = 5.0,
        logger: logging.Logger | None = None,
        http_client: httpx.Client | None = None,
    ) -> None:
        """Initialize the release checker."""
        self._current_version = current_version
        self._github_repo = github_repo.strip("/")
        self._logger = logger or logging.getLogger(__name__)
        self._owns_client = http_client is None
        self._http_client = http_client or httpx.Client(
            timeout=timeout,
            headers={
                "Accept": "application/vnd.github+json",
                "User-Agent": f"LOL-AI-Coach/{current_version}",
            },
        )

    def close(self) -> None:
        """Close the underlying HTTP client if owned by this instance."""
        if self._owns_client:
            self._http_client.close()

    def check_for_updates(self) -> UpdateInfo | None:
        """Query the latest GitHub release and compare against current version."""
        url = f"https://api.github.com/repos/{self._github_repo}/releases/latest"
        try:
            response = self._http_client.get(url)
        except httpx.HTTPError as exc:
            self._logger.debug("Update check failed: %s", exc)
            return None

        if response.status_code != 200:
            self._logger.debug(
                "Update check returned HTTP %s.",
                response.status_code,
            )
            return None

        try:
            payload = response.json()
        except ValueError:
            return None

        if not isinstance(payload, dict):
            return None

        latest_tag = str(payload.get("tag_name", "")).strip()
        if not latest_tag:
            return None

        current_tuple = parse_semver(self._current_version)
        latest_tuple = parse_semver(latest_tag)

        return UpdateInfo(
            current_version=self._current_version,
            latest_version=latest_tag.lstrip("vV"),
            update_available=latest_tuple > current_tuple,
            release_url=str(payload.get("html_url", "")),
            release_notes=str(payload.get("body", "")),
        )
