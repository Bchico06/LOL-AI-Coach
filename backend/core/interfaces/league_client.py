"""Protocol interface for League of Legends client status and live data providers."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Protocol

if TYPE_CHECKING:
    from backend.league.models import LeagueStatusSnapshot


class LeagueClientInterface(Protocol):
    """Contract for querying League client lifecycle and live match data."""

    def get_status(self) -> LeagueStatusSnapshot:
        """Inspect local League APIs and return the current status snapshot."""
        ...

    def get_all_game_data(self) -> dict[str, Any] | None:
        """Query Riot's ``/liveclientdata/allgamedata`` endpoint if in match."""
        ...

    def close(self) -> None:
        """Release underlying HTTP or OS resources."""
        ...
