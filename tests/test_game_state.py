"""Tests for Sprint 6 League Data: GameStateBuilder and LeagueDataService."""

from __future__ import annotations

import logging
from typing import Any

import httpx

from backend.app.application_context import ApplicationContext
from backend.config.settings import LeagueSettings
from backend.league.client_api import LeagueClientAPI
from backend.league.data_service import LeagueDataService
from backend.league.game_state import GameState, GameStateBuilder
from backend.league.models import LeaguePhase, LeagueStatusSnapshot
from backend.services.event_bus import Event, EventType


def _sample_all_game_data(
    game_time: float = 920.0,
    map_number: int = 11,
) -> dict[str, Any]:
    """Realistic sample payload mirroring Riot /liveclientdata/allgamedata."""
    return {
        "activePlayer": {
            "abilities": {
                "Passive": {
                    "abilityLevel": 0,
                    "displayName": "Essence Theft",
                    "id": "AhriPassive",
                },
                "Q": {
                    "abilityLevel": 5,
                    "displayName": "Orb of Deception",
                    "id": "AhriQ",
                },
                "W": {
                    "abilityLevel": 3,
                    "displayName": "Fox-Fire",
                    "id": "AhriW",
                },
                "E": {
                    "abilityLevel": 1,
                    "displayName": "Charm",
                    "id": "AhriE",
                },
                "R": {
                    "abilityLevel": 2,
                    "displayName": "Spirit Rush",
                    "id": "AhriR",
                },
            },
            "championStats": {
                "abilityHaste": 25.0,
                "abilityPower": 185.0,
                "armor": 64.0,
                "attackDamage": 78.0,
                "attackSpeed": 0.85,
                "critChance": 0.0,
                "currentHealth": 1120.0,
                "magicResist": 44.0,
                "maxHealth": 1400.0,
                "moveSpeed": 385.0,
                "resourceMax": 900.0,
                "resourceType": "MANA",
                "resourceValue": 630.0,
            },
            "currentGold": 1625.5,
            "level": 11,
            "riotId": "Bautaa#LAS",
            "riotIdGameName": "Bautaa",
            "summonerName": "Bautaa#LAS",
        },
        "allPlayers": [
            {
                "championName": "Ahri",
                "isBot": False,
                "isDead": False,
                "items": [
                    {
                        "canUse": False,
                        "consumable": False,
                        "count": 1,
                        "displayName": "Malignance",
                        "itemID": 3118,
                        "price": 2700,
                        "slot": 0,
                    },
                    {
                        "canUse": True,
                        "consumable": True,
                        "count": 1,
                        "displayName": "Control Ward",
                        "itemID": 2055,
                        "price": 75,
                        "slot": 4,
                    },
                ],
                "level": 11,
                "position": "MIDDLE",
                "respawnTimer": 0.0,
                "riotId": "Bautaa#LAS",
                "riotIdGameName": "Bautaa",
                "scores": {
                    "assists": 6,
                    "creepScore": 124,
                    "deaths": 2,
                    "kills": 5,
                    "wardScore": 14.5,
                },
                "summonerName": "Bautaa#LAS",
                "summonerSpells": {
                    "summonerSpellOne": {
                        "displayName": "Flash",
                        "rawDescription": "Teleports your champion.",
                    },
                    "summonerSpellTwo": {
                        "displayName": "Ignite",
                        "rawDescription": "Ignites target enemy champion.",
                    },
                },
                "team": "ORDER",
            },
            {
                "championName": "Lee Sin",
                "isBot": False,
                "isDead": False,
                "items": [],
                "level": 10,
                "position": "JUNGLE",
                "respawnTimer": 0.0,
                "riotId": "AllyJungler#LAS",
                "riotIdGameName": "AllyJungler",
                "scores": {
                    "assists": 4,
                    "creepScore": 95,
                    "deaths": 1,
                    "kills": 3,
                    "wardScore": 18.0,
                },
                "summonerSpells": {},
                "team": "ORDER",
            },
            {
                "championName": "Syndra",
                "isBot": False,
                "isDead": True,
                "items": [],
                "level": 10,
                "position": "MIDDLE",
                "respawnTimer": 18.5,
                "riotId": "EnemyMid#LAS",
                "riotIdGameName": "EnemyMid",
                "scores": {
                    "assists": 2,
                    "creepScore": 110,
                    "deaths": 4,
                    "kills": 2,
                    "wardScore": 10.0,
                },
                "summonerSpells": {},
                "team": "CHAOS",
            },
        ],
        "events": {
            "Events": [
                {"EventID": 0, "EventName": "GameStart", "EventTime": 0.0},
                {
                    "EventID": 1,
                    "EventName": "DragonKill",
                    "EventTime": 360.0,
                    "DragonType": "Infernal",
                    "KillerName": "AllyJungler",
                },
                {
                    "EventID": 2,
                    "EventName": "DragonKill",
                    "EventTime": 700.0,
                    "DragonType": "Ocean",
                    "KillerName": "EnemyMid",
                },
                {
                    "EventID": 3,
                    "EventName": "HeraldKill",
                    "EventTime": 860.0,
                    "KillerName": "AllyJungler",
                },
                {
                    "EventID": 4,
                    "EventName": "TurretKilled",
                    "EventTime": 890.0,
                    "TurretKilled": "Turret_T2_C_05_A",
                    "KillerName": "Bautaa",
                },
                {
                    "EventID": 5,
                    "EventName": "TurretKilled",
                    "EventTime": 910.0,
                    "TurretKilled": "Turret_T1_R_03_A",
                    "KillerName": "EnemyMid",
                },
            ]
        },
        "gameData": {
            "gameMode": "CLASSIC",
            "gameTime": game_time,
            "mapName": "Map11",
            "mapNumber": map_number,
            "mapTerrain": "Ocean",
        },
    }


class _FakeLiveDataClient:
    def __init__(self, payload: dict[str, Any] | None) -> None:
        self.payload = payload
        self.closed = False

    def get_status(self) -> LeagueStatusSnapshot:
        return LeagueStatusSnapshot(
            client_running=True,
            phase=LeaguePhase.IN_PROGRESS,
            in_game=True,
        )

    def get_all_game_data(self) -> dict[str, Any] | None:
        return self.payload

    def close(self) -> None:
        self.closed = True


def test_game_state_builder_populates_all_fields() -> None:
    """GameStateBuilder extracts champion, stats, items, spells, objectives, timers."""
    builder = GameStateBuilder()
    state = builder.build(_sample_all_game_data(game_time=920.0))

    assert state.game_mode == "CLASSIC"
    assert state.formatted_time == "15:20"
    assert state.active_player.champion_name == "Ahri"
    assert state.active_player.level == 11
    assert state.active_player.current_gold == 1625.5
    assert state.active_player.kda.kills == 5
    assert state.active_player.kda.deaths == 2
    assert state.active_player.kda.assists == 6
    assert state.active_player.kda.kda_ratio == 5.5
    assert state.active_player.kda.creep_score == 124
    assert state.cs_per_minute == 8.09

    # Stats & cooldowns
    assert state.active_player.stats.health_percent == 80.0
    assert state.active_player.stats.resource_percent == 70.0
    assert state.active_player.cooldowns.ability_haste == 25.0
    assert state.active_player.cooldowns.cooldown_reduction_percent == 20.0
    assert state.active_player.cooldowns.ultimate_learned is True
    assert state.active_player.cooldowns.ability_levels["Q"] == 5

    # Items & summoner spells
    assert [item.display_name for item in state.active_player.items] == [
        "Malignance",
        "Control Ward",
    ]
    assert [spell.display_name for spell in state.active_player.summoner_spells] == [
        "Flash",
        "Ignite",
    ]

    # Teams & objectives
    assert len(state.allies) == 2
    assert len(state.enemies) == 1
    assert state.ally_kills == 8
    assert state.enemy_kills == 2
    assert state.objectives.ally_dragons == 1
    assert state.objectives.enemy_dragons == 1
    assert state.objectives.dragon_types == ["Infernal", "Ocean"]
    assert state.objectives.ally_heralds == 1
    assert state.objectives.ally_turrets_destroyed == 1
    assert state.objectives.enemy_turrets_destroyed == 1
    assert state.objectives.ally_turrets_remaining == 10
    assert state.objectives.enemy_turrets_remaining == 10

    # Last dragon at 700s -> respawns at 1000s -> 80s remaining at 920s
    assert state.objectives.timers.dragon_alive is False
    assert state.objectives.timers.next_dragon_in_seconds == 80.0
    # First baron at 1200s -> 280s remaining at 920s
    assert state.objectives.timers.baron_alive is False
    assert state.objectives.timers.next_baron_in_seconds == 280.0

    context = state.to_prompt_context()
    assert context["champion"] == "Ahri"
    assert context["kda"] == "5/2/6"
    assert context["next_dragon_s"] == 80.0


def test_game_state_builder_skips_sr_timers_on_aram() -> None:
    """Non-Summoner's Rift maps (e.g., ARAM map 12) omit Dragon/Baron timers."""
    state = GameStateBuilder().build(
        _sample_all_game_data(game_time=600.0, map_number=12)
    )
    assert state.objectives.timers.next_dragon_in_seconds is None
    assert state.objectives.timers.next_baron_in_seconds is None


def test_client_api_fetches_all_game_data(test_logger: logging.Logger) -> None:
    """LeagueClientAPI.get_all_game_data() decodes /liveclientdata/allgamedata."""
    payload = _sample_all_game_data()

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/liveclientdata/allgamedata":
            return httpx.Response(200, json=payload)
        return httpx.Response(404)

    api = LeagueClientAPI(
        settings=LeagueSettings(lockfile_paths=[]),
        logger=test_logger,
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    result = api.get_all_game_data()
    assert result is not None
    assert result["gameData"]["gameMode"] == "CLASSIC"


def test_league_data_service_polls_only_during_active_match(
    app_context: ApplicationContext,
) -> None:
    """LeagueDataService activates on MATCH_STARTED and clears state on MATCH_ENDED."""
    fake_client = _FakeLiveDataClient(_sample_all_game_data())
    service = LeagueDataService(app_context, client_api=fake_client)

    updates: list[Event] = []
    app_context.event_bus.subscribe(EventType.GAME_STATE_UPDATED, updates.append)

    # Idle before match starts
    service.step()
    assert updates == []
    assert service.latest_state is None

    # Active once match starts
    app_context.event_bus.emit(EventType.MATCH_STARTED)
    service.step()
    assert len(updates) == 1
    state: GameState = updates[0].payload["game_state"]
    assert state.active_player.champion_name == "Ahri"
    assert service.latest_state is state

    # Paused and cleared on match end
    app_context.event_bus.emit(EventType.MATCH_ENDED)
    assert service.is_active is False
    assert service.latest_state is None

    service.on_stop()
    assert fake_client.closed is True
