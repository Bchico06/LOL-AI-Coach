"""League of Legends client detection, live data, and GameState package."""

from .champ_select import (
    ChampSelectAdvisor,
    ChampSelectClientInterface,
    ChampSelectService,
    ChampSelectState,
    RunePagePreset,
)
from .client_api import LeagueClientAPI, LockfileParser
from .data_service import LeagueDataService
from .game_state import (
    AbilityInfo,
    ActivePlayerState,
    ChampionStats,
    CooldownState,
    GameEventRecord,
    GameState,
    GameStateBuilder,
    ItemInfo,
    KDAScore,
    ObjectivesState,
    ObjectiveTimers,
    PlayerState,
    SummonerSpellInfo,
)
from .models import (
    LeaguePhase,
    LeagueStatusSnapshot,
    LiveGameStats,
    LockfileCredentials,
)
from .watcher import LeagueWatcher

__all__ = [
    "AbilityInfo",
    "ActivePlayerState",
    "ChampSelectAdvisor",
    "ChampSelectClientInterface",
    "ChampSelectService",
    "ChampSelectState",
    "ChampionStats",
    "CooldownState",
    "GameEventRecord",
    "GameState",
    "GameStateBuilder",
    "ItemInfo",
    "KDAScore",
    "LeagueClientAPI",
    "LeagueDataService",
    "LeaguePhase",
    "LeagueStatusSnapshot",
    "LeagueWatcher",
    "LiveGameStats",
    "LockfileCredentials",
    "LockfileParser",
    "ObjectiveTimers",
    "ObjectivesState",
    "PlayerState",
    "RunePagePreset",
    "SummonerSpellInfo",
]
