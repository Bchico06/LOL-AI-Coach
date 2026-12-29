"""Summoner's Rift normalized minimap coordinates for ward spots and lane pings."""

from __future__ import annotations

from dataclasses import dataclass

from backend.league.game_state import GameState


@dataclass(frozen=True, slots=True)
class WardSpot:
    """Normalized minimap target point ``(x_ratio, y_ratio)`` for ward placement."""

    spot_id: str
    label_es: str
    label_en: str
    x_ratio: float
    y_ratio: float

    def label(self, language: str) -> str:
        """Return localized ward location name."""
        return self.label_en if language.lower().startswith("en") else self.label_es


LANE_MINIMAP_COORDS: dict[str, tuple[float, float]] = {
    "top": (0.22, 0.18),
    "mid": (0.50, 0.50),
    "bot": (0.80, 0.82),
    "dragon": (0.66, 0.72),
    "baron": (0.34, 0.28),
}

WARD_SPOTS: dict[str, WardSpot] = {
    "dragon_river": WardSpot(
        spot_id="dragon_river",
        label_es="el río de Dragón",
        label_en="Dragon river brush",
        x_ratio=0.66,
        y_ratio=0.72,
    ),
    "baron_river": WardSpot(
        spot_id="baron_river",
        label_es="el río de Barón",
        label_en="Baron river brush",
        x_ratio=0.34,
        y_ratio=0.28,
    ),
    "bot_tribush_blue": WardSpot(
        spot_id="bot_tribush_blue",
        label_es="el tri-bush de bot",
        label_en="bot tri-brush",
        x_ratio=0.76,
        y_ratio=0.80,
    ),
    "bot_tribush_red": WardSpot(
        spot_id="bot_tribush_red",
        label_es="el tri-bush de bot",
        label_en="bot tri-brush",
        x_ratio=0.84,
        y_ratio=0.65,
    ),
    "mid_river_bot": WardSpot(
        spot_id="mid_river_bot",
        label_es="el arbusto del río en mid",
        label_en="mid river pixel brush",
        x_ratio=0.58,
        y_ratio=0.58,
    ),
    "enemy_raptors_blue": WardSpot(
        spot_id="enemy_raptors_blue",
        label_es="la entrada de picuchillos enemigos",
        label_en="enemy raptor entrance",
        x_ratio=0.56,
        y_ratio=0.36,
    ),
    "enemy_raptors_red": WardSpot(
        spot_id="enemy_raptors_red",
        label_es="la entrada de picuchillos enemigos",
        label_en="enemy raptor entrance",
        x_ratio=0.44,
        y_ratio=0.64,
    ),
}


def pick_recommended_ward_spot(game_state: GameState) -> WardSpot:
    """Select the highest-priority Summoner's Rift ward spot for current state."""
    timers = game_state.objectives.timers
    if (
        timers.next_baron_in_seconds is not None
        and timers.next_baron_in_seconds <= 90.0
    ):
        return WARD_SPOTS["baron_river"]

    if (
        timers.next_dragon_in_seconds is not None
        and timers.next_dragon_in_seconds <= 90.0
    ):
        return WARD_SPOTS["dragon_river"]

    role = game_state.active_player.position.upper()
    is_blue = game_state.active_player.team.upper() != "CHAOS"

    if role in ("BOTTOM", "UTILITY"):
        return (
            WARD_SPOTS["bot_tribush_blue"] if is_blue else WARD_SPOTS["bot_tribush_red"]
        )
    if role == "TOP":
        return WARD_SPOTS["baron_river"]
    if role == "JUNGLE":
        return (
            WARD_SPOTS["enemy_raptors_blue"]
            if is_blue
            else WARD_SPOTS["enemy_raptors_red"]
        )
    return WARD_SPOTS["mid_river_bot"]
