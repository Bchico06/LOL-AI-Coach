"""League of Legends client detection and API integration package."""

from .client_api import LeagueClientAPI, LockfileParser
from .models import (
    LeaguePhase,
    LeagueStatusSnapshot,
    LiveGameStats,
    LockfileCredentials,
)
from .watcher import LeagueWatcher

__all__ = [
    "LeagueClientAPI",
    "LeaguePhase",
    "LeagueStatusSnapshot",
    "LeagueWatcher",
    "LiveGameStats",
    "LockfileCredentials",
    "LockfileParser",
]
