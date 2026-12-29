"""Central dependency container shared across application services."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import TYPE_CHECKING

from backend.app.state_machine import StateMachine
from backend.config.settings import Settings
from backend.services.event_bus import EventBus

if TYPE_CHECKING:
    from backend.core.interfaces.window_service import WindowServiceInterface


@dataclass(frozen=True, slots=True)
class ApplicationContext:
    """Holds shared infrastructure dependencies injected into all services.

    Every service receives a single :class:`ApplicationContext` instance
    rather than multiple positional parameters.
    """

    settings: Settings
    logger: logging.Logger
    event_bus: EventBus
    state_machine: StateMachine
    window_service: WindowServiceInterface | None = None

    def get_logger(self, child_name: str) -> logging.Logger:
        """Return a namespaced child logger derived from the app logger."""
        return self.logger.getChild(child_name)
