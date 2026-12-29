"""Core service interfaces for decoupled architecture."""

from .league_client import LeagueClientInterface
from .window_service import WindowServiceInterface

__all__ = [
    "LeagueClientInterface",
    "WindowServiceInterface",
]
