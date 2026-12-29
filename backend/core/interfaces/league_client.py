"""Protocol interface for League of Legends client status providers."""

from __future__ import annotations

from typing import TYPE_CHECKING, Protocol

if TYPE_CHECKING:
    from backend.league.models import LeagueStatusSnapshot


class LeagueClientInterface(Protocol):
    """Contract for querying the current League of Legends client and match status."""

    def get_status(self) -> LeagueStatusSnapshot:
        """Inspect local League APIs and return the current status snapshot."""
        ...

    def close(self) -> None:
        """Release underlying HTTP or OS resources."""
        ...
