"""Domain models for League of Legends client and match state detection."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class LeaguePhase(StrEnum):
    """Normalized League Client Update (LCU) gameflow phases."""

    DISCONNECTED = "Disconnected"
    NONE = "None"
    LOBBY = "Lobby"
    MATCHMAKING = "Matchmaking"
    CHECKED_INTO_TOURNAMENT = "CheckedIntoTournament"
    READY_CHECK = "ReadyCheck"
    CHAMP_SELECT = "ChampSelect"
    GAME_START = "GameStart"
    LOADING = "Loading"
    FAILED_TO_LAUNCH = "FailedToLaunch"
    IN_PROGRESS = "InProgress"
    RECONNECT = "Reconnect"
    WAITING_FOR_STATS = "WaitingForStats"
    PRE_END_OF_GAME = "PreEndOfGame"
    END_OF_GAME = "EndOfGame"
    TERMINATED_IN_ERROR = "TerminatedInError"
    UNKNOWN = "Unknown"

    @classmethod
    def from_lcu(cls, raw_phase: str | None) -> LeaguePhase:
        """Parse an LCU gameflow-phase string into a :class:`LeaguePhase`."""
        if not raw_phase:
            return cls.UNKNOWN
        cleaned = raw_phase.strip().strip('"')
        for member in cls:
            if member.value == cleaned:
                return member
        return cls.UNKNOWN


@dataclass(frozen=True, slots=True)
class LockfileCredentials:
    """Authentication details for the local League Client (LCU) HTTPS API."""

    process_name: str
    pid: int
    port: int
    password: str
    protocol: str = "https"

    @property
    def base_url(self) -> str:
        """Return the base URL for LCU requests."""
        return f"{self.protocol}://127.0.0.1:{self.port}"


@dataclass(frozen=True, slots=True)
class LiveGameStats:
    """Summary returned by Riot's Live Client Data ``/gamestats`` endpoint."""

    game_mode: str = ""
    game_time: float = 0.0
    map_name: str = ""
    map_number: int = 0
    map_terrain: str = ""


@dataclass(frozen=True, slots=True)
class LeagueStatusSnapshot:
    """Point-in-time snapshot of League client and active game detection."""

    client_running: bool
    phase: LeaguePhase
    in_game: bool = False
    live_stats: LiveGameStats | None = None
    queue_id: int | None = None
    source: str = "none"
