"""Global application lifecycle states."""

from __future__ import annotations

from enum import Enum, auto


class AppState(Enum):
    """Represents the high-level operational state of LOL AI Coach."""

    BOOTING = auto()
    WAITING_CLIENT = auto()
    CLIENT_READY = auto()
    IN_QUEUE = auto()
    CHAMP_SELECT = auto()
    LOADING = auto()
    IN_GAME = auto()
    POST_GAME = auto()
    SHUTDOWN = auto()
