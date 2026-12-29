"""Structured League of Legends live match GameState models and builder."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, Field

DRAGON_FIRST_SPAWN_SECONDS = 300.0
DRAGON_RESPAWN_SECONDS = 300.0
ELDER_DRAGON_RESPAWN_SECONDS = 360.0
BARON_FIRST_SPAWN_SECONDS = 1200.0
BARON_RESPAWN_SECONDS = 360.0
TURRETS_PER_TEAM_SR = 11


class AbilityInfo(BaseModel):
    """State of a champion ability slot (Passive, Q, W, E, R)."""

    slot: str
    display_name: str = ""
    ability_id: str = ""
    level: int = Field(default=0, ge=0)


class SummonerSpellInfo(BaseModel):
    """Information about an equipped summoner spell (D or F)."""

    slot: str
    display_name: str = ""
    raw_description: str = ""


class ItemInfo(BaseModel):
    """Inventory item held by a player."""

    item_id: int
    display_name: str = ""
    count: int = Field(default=1, ge=0)
    price: int = Field(default=0, ge=0)
    slot: int = Field(default=0, ge=0)
    consumable: bool = False
    can_use: bool = False


class KDAScore(BaseModel):
    """Combat and farming scoreboard metrics for a player."""

    kills: int = Field(default=0, ge=0)
    deaths: int = Field(default=0, ge=0)
    assists: int = Field(default=0, ge=0)
    creep_score: int = Field(default=0, ge=0)
    ward_score: float = Field(default=0.0, ge=0.0)

    @property
    def kda_ratio(self) -> float:
        """Compute ``(kills + assists) / max(1, deaths)``."""
        return round((self.kills + self.assists) / max(1, self.deaths), 2)


class ChampionStats(BaseModel):
    """Live combat statistics of the active player's champion."""

    current_health: float = 0.0
    max_health: float = 0.0
    resource_value: float = 0.0
    resource_max: float = 0.0
    resource_type: str = ""
    attack_damage: float = 0.0
    ability_power: float = 0.0
    armor: float = 0.0
    magic_resist: float = 0.0
    move_speed: float = 0.0
    attack_speed: float = 0.0
    ability_haste: float = 0.0
    crit_chance: float = 0.0

    @property
    def health_percent(self) -> float:
        """Return current health percentage in ``[0.0, 100.0]``."""
        if self.max_health <= 0:
            return 0.0
        return round(
            max(0.0, min(100.0, (self.current_health / self.max_health) * 100.0)),
            1,
        )

    @property
    def resource_percent(self) -> float:
        """Return current resource (mana/energy) percentage in ``[0.0, 100.0]``."""
        if self.resource_max <= 0:
            return 0.0
        return round(
            max(0.0, min(100.0, (self.resource_value / self.resource_max) * 100.0)),
            1,
        )


class CooldownState(BaseModel):
    """Cooldown-related indicators available from the Live Client Data API."""

    ability_haste: float = 0.0
    cooldown_reduction_percent: float = 0.0
    respawn_timer: float = Field(default=0.0, ge=0.0)
    ultimate_learned: bool = False
    ability_levels: dict[str, int] = Field(default_factory=dict)


class PlayerState(BaseModel):
    """State of any player in the match (allied or enemy)."""

    summoner_name: str
    riot_id: str = ""
    champion_name: str = ""
    team: str = ""
    position: str = ""
    level: int = Field(default=1, ge=0)
    is_dead: bool = False
    respawn_timer: float = Field(default=0.0, ge=0.0)
    is_bot: bool = False
    kda: KDAScore = Field(default_factory=KDAScore)
    items: list[ItemInfo] = Field(default_factory=list)
    summoner_spells: list[SummonerSpellInfo] = Field(default_factory=list)


class ActivePlayerState(PlayerState):
    """Extended state for the local player including gold, stats, and abilities."""

    current_gold: float = Field(default=0.0, ge=0.0)
    stats: ChampionStats = Field(default_factory=ChampionStats)
    abilities: dict[str, AbilityInfo] = Field(default_factory=dict)
    cooldowns: CooldownState = Field(default_factory=CooldownState)


class ObjectiveTimers(BaseModel):
    """Estimated neutral objective availability and respawn countdowns."""

    dragon_alive: bool = False
    next_dragon_in_seconds: float | None = None
    baron_alive: bool = False
    next_baron_in_seconds: float | None = None


class ObjectivesState(BaseModel):
    """Team-relative objective totals (dragons, barons, heralds, turrets)."""

    ally_dragons: int = 0
    enemy_dragons: int = 0
    dragon_types: list[str] = Field(default_factory=list)
    ally_barons: int = 0
    enemy_barons: int = 0
    ally_heralds: int = 0
    enemy_heralds: int = 0
    ally_voidgrubs: int = 0
    enemy_voidgrubs: int = 0
    ally_turrets_destroyed: int = 0
    enemy_turrets_destroyed: int = 0
    ally_turrets_remaining: int = TURRETS_PER_TEAM_SR
    enemy_turrets_remaining: int = TURRETS_PER_TEAM_SR
    timers: ObjectiveTimers = Field(default_factory=ObjectiveTimers)


class GameEventRecord(BaseModel):
    """Normalized record of a significant match event."""

    event_id: int
    event_name: str
    event_time: float
    details: dict[str, Any] = Field(default_factory=dict)


class GameState(BaseModel):
    """Complete authoritative snapshot of an active League of Legends match."""

    game_mode: str = ""
    game_time: float = Field(default=0.0, ge=0.0)
    map_name: str = ""
    map_number: int = 0
    map_terrain: str = ""
    active_player: ActivePlayerState
    allies: list[PlayerState] = Field(default_factory=list)
    enemies: list[PlayerState] = Field(default_factory=list)
    objectives: ObjectivesState = Field(default_factory=ObjectivesState)
    recent_events: list[GameEventRecord] = Field(default_factory=list)
    updated_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @property
    def formatted_time(self) -> str:
        """Return ``game_time`` formatted as ``MM:SS``."""
        total_seconds = max(0, int(self.game_time))
        minutes, seconds = divmod(total_seconds, 60)
        return f"{minutes:02d}:{seconds:02d}"

    @property
    def cs_per_minute(self) -> float:
        """Return active player CS per minute."""
        if self.game_time < 60.0:
            return float(self.active_player.kda.creep_score)
        return round(
            self.active_player.kda.creep_score / (self.game_time / 60.0),
            2,
        )

    @property
    def ally_kills(self) -> int:
        """Total kills across the allied team."""
        return sum(player.kda.kills for player in self.allies)

    @property
    def enemy_kills(self) -> int:
        """Total kills across the enemy team."""
        return sum(player.kda.kills for player in self.enemies)

    def to_prompt_context(self) -> dict[str, Any]:
        """Return a compact JSON-serializable summary for Vision/Coach prompts."""
        player = self.active_player
        return {
            "time": self.formatted_time,
            "mode": self.game_mode,
            "champion": player.champion_name,
            "role": player.position or "unknown",
            "level": player.level,
            "hp_pct": player.stats.health_percent,
            "gold": int(player.current_gold),
            "kda": (f"{player.kda.kills}/{player.kda.deaths}/{player.kda.assists}"),
            "cs": player.kda.creep_score,
            "is_dead": player.is_dead,
            "ally_dragons": self.objectives.ally_dragons,
            "enemy_dragons": self.objectives.enemy_dragons,
            "ally_barons": self.objectives.ally_barons,
            "enemy_barons": self.objectives.enemy_barons,
            "next_dragon_s": self.objectives.timers.next_dragon_in_seconds,
            "next_baron_s": self.objectives.timers.next_baron_in_seconds,
        }


class GameStateBuilder:
    """Transforms raw Riot ``/liveclientdata/allgamedata`` JSON into GameState."""

    def build(self, raw_data: dict[str, Any]) -> GameState:
        """Parse an ``allgamedata`` payload into a structured :class:`GameState`."""
        game_data = _as_dict(raw_data.get("gameData"))
        active_raw = _as_dict(raw_data.get("activePlayer"))
        players_raw = _as_list(raw_data.get("allPlayers"))
        events_wrapper = _as_dict(raw_data.get("events"))
        events_raw = _as_list(events_wrapper.get("Events"))

        game_time = _as_float(game_data.get("gameTime"), 0.0)
        game_mode = str(game_data.get("gameMode", ""))
        map_name = str(game_data.get("mapName", ""))
        map_number = _as_int(game_data.get("mapNumber"), 0)
        map_terrain = str(game_data.get("mapTerrain", ""))

        players = [
            self._parse_player(_as_dict(item))
            for item in players_raw
            if isinstance(item, dict)
        ]
        team_lookup = self._build_player_team_lookup(players)
        matched_player = self._find_active_player(active_raw, players)

        active_player = self._build_active_player(active_raw, matched_player)
        ally_team = active_player.team or "ORDER"

        allies = [p for p in players if p.team == ally_team]
        enemies = [p for p in players if p.team and p.team != ally_team]

        objectives = self._compute_objectives(
            events_raw=events_raw,
            ally_team=ally_team,
            team_lookup=team_lookup,
            game_time=game_time,
            map_number=map_number,
        )
        recent_events = self._parse_recent_events(events_raw, limit=15)

        return GameState(
            game_mode=game_mode,
            game_time=game_time,
            map_name=map_name,
            map_number=map_number,
            map_terrain=map_terrain,
            active_player=active_player,
            allies=allies,
            enemies=enemies,
            objectives=objectives,
            recent_events=recent_events,
        )

    def _parse_player(self, raw: dict[str, Any]) -> PlayerState:
        """Convert one ``allPlayers`` entry into :class:`PlayerState`."""
        scores = _as_dict(raw.get("scores"))
        kda = KDAScore(
            kills=_as_int(scores.get("kills"), 0),
            deaths=_as_int(scores.get("deaths"), 0),
            assists=_as_int(scores.get("assists"), 0),
            creep_score=_as_int(scores.get("creepScore"), 0),
            ward_score=_as_float(scores.get("wardScore"), 0.0),
        )

        items = [
            ItemInfo(
                item_id=_as_int(item.get("itemID"), 0),
                display_name=str(item.get("displayName", "")),
                count=_as_int(item.get("count"), 1),
                price=_as_int(item.get("price"), 0),
                slot=_as_int(item.get("slot"), 0),
                consumable=bool(item.get("consumable", False)),
                can_use=bool(item.get("canUse", False)),
            )
            for item in _as_list(raw.get("items"))
            if isinstance(item, dict)
        ]

        spells_raw = _as_dict(raw.get("summonerSpells"))
        summoner_spells: list[SummonerSpellInfo] = []
        for slot, key in (("D", "summonerSpellOne"), ("F", "summonerSpellTwo")):
            spell_data = _as_dict(spells_raw.get(key))
            if spell_data:
                summoner_spells.append(
                    SummonerSpellInfo(
                        slot=slot,
                        display_name=str(spell_data.get("displayName", "")),
                        raw_description=str(spell_data.get("rawDescription", "")),
                    )
                )

        riot_id = str(raw.get("riotId", ""))
        summoner_name = str(
            raw.get("riotIdGameName")
            or raw.get("summonerName")
            or riot_id.split("#", maxsplit=1)[0]
        )

        return PlayerState(
            summoner_name=summoner_name,
            riot_id=riot_id,
            champion_name=str(raw.get("championName", "")),
            team=str(raw.get("team", "")).upper(),
            position=str(raw.get("position", "")).upper(),
            level=_as_int(raw.get("level"), 1),
            is_dead=bool(raw.get("isDead", False)),
            respawn_timer=max(0.0, _as_float(raw.get("respawnTimer"), 0.0)),
            is_bot=bool(raw.get("isBot", False)),
            kda=kda,
            items=items,
            summoner_spells=summoner_spells,
        )

    def _build_active_player(
        self,
        active_raw: dict[str, Any],
        matched: PlayerState | None,
    ) -> ActivePlayerState:
        """Merge ``activePlayer`` details with the matching ``allPlayers`` row."""
        stats_raw = _as_dict(active_raw.get("championStats"))
        ability_haste = _as_float(stats_raw.get("abilityHaste"), 0.0)
        stats = ChampionStats(
            current_health=_as_float(stats_raw.get("currentHealth"), 0.0),
            max_health=_as_float(stats_raw.get("maxHealth"), 0.0),
            resource_value=_as_float(stats_raw.get("resourceValue"), 0.0),
            resource_max=_as_float(stats_raw.get("resourceMax"), 0.0),
            resource_type=str(stats_raw.get("resourceType", "")),
            attack_damage=_as_float(stats_raw.get("attackDamage"), 0.0),
            ability_power=_as_float(stats_raw.get("abilityPower"), 0.0),
            armor=_as_float(stats_raw.get("armor"), 0.0),
            magic_resist=_as_float(stats_raw.get("magicResist"), 0.0),
            move_speed=_as_float(stats_raw.get("moveSpeed"), 0.0),
            attack_speed=_as_float(stats_raw.get("attackSpeed"), 0.0),
            ability_haste=ability_haste,
            crit_chance=_as_float(stats_raw.get("critChance"), 0.0),
        )

        abilities_raw = _as_dict(active_raw.get("abilities"))
        abilities: dict[str, AbilityInfo] = {}
        for slot in ("Passive", "Q", "W", "E", "R"):
            entry = _as_dict(abilities_raw.get(slot))
            if entry:
                abilities[slot] = AbilityInfo(
                    slot=slot,
                    display_name=str(entry.get("displayName", "")),
                    ability_id=str(entry.get("id", "")),
                    level=_as_int(entry.get("abilityLevel"), 0),
                )

        cdr_pct = (
            round((ability_haste / (ability_haste + 100.0)) * 100.0, 1)
            if ability_haste > 0
            else 0.0
        )
        ability_levels = {
            slot: abilities[slot].level
            for slot in ("Q", "W", "E", "R")
            if slot in abilities
        }
        respawn_timer = matched.respawn_timer if matched is not None else 0.0
        cooldowns = CooldownState(
            ability_haste=ability_haste,
            cooldown_reduction_percent=cdr_pct,
            respawn_timer=respawn_timer,
            ultimate_learned=ability_levels.get("R", 0) > 0,
            ability_levels=ability_levels,
        )

        riot_id = str(active_raw.get("riotId") or (matched.riot_id if matched else ""))
        summoner_name = str(
            active_raw.get("riotIdGameName")
            or active_raw.get("summonerName")
            or (matched.summoner_name if matched else "")
            or riot_id.split("#", maxsplit=1)[0]
        )

        return ActivePlayerState(
            summoner_name=summoner_name,
            riot_id=riot_id,
            champion_name=matched.champion_name if matched else "",
            team=matched.team if matched else "",
            position=matched.position if matched else "",
            level=_as_int(
                active_raw.get("level"),
                matched.level if matched else 1,
            ),
            is_dead=matched.is_dead if matched else False,
            respawn_timer=respawn_timer,
            is_bot=matched.is_bot if matched else False,
            kda=matched.kda if matched else KDAScore(),
            items=list(matched.items) if matched else [],
            summoner_spells=list(matched.summoner_spells) if matched else [],
            current_gold=max(0.0, _as_float(active_raw.get("currentGold"), 0.0)),
            stats=stats,
            abilities=abilities,
            cooldowns=cooldowns,
        )

    def _find_active_player(
        self,
        active_raw: dict[str, Any],
        players: list[PlayerState],
    ) -> PlayerState | None:
        """Locate the active player's record inside ``allPlayers``."""
        candidates = {
            _normalize_name(active_raw.get("riotId")),
            _normalize_name(active_raw.get("riotIdGameName")),
            _normalize_name(active_raw.get("summonerName")),
        }
        candidates.discard("")

        for player in players:
            player_keys = {
                _normalize_name(player.riot_id),
                _normalize_name(player.summoner_name),
            }
            if candidates & player_keys:
                return player

        return players[0] if len(players) == 1 else None

    @staticmethod
    def _build_player_team_lookup(
        players: list[PlayerState],
    ) -> dict[str, str]:
        """Map normalized player identifiers to their team (ORDER/CHAOS)."""
        lookup: dict[str, str] = {}
        for player in players:
            if not player.team:
                continue
            for raw_key in (player.riot_id, player.summoner_name):
                key = _normalize_name(raw_key)
                if key:
                    lookup[key] = player.team
        return lookup

    def _compute_objectives(
        self,
        events_raw: list[Any],
        ally_team: str,
        team_lookup: dict[str, str],
        game_time: float,
        map_number: int,
    ) -> ObjectivesState:
        """Aggregate dragon, baron, herald, voidgrub, and turret events."""
        ally_dragons = 0
        enemy_dragons = 0
        dragon_types: list[str] = []
        last_dragon_kill_time: float | None = None

        ally_barons = 0
        enemy_barons = 0
        last_baron_kill_time: float | None = None

        ally_heralds = 0
        enemy_heralds = 0
        ally_voidgrubs = 0
        enemy_voidgrubs = 0

        ally_turrets_destroyed = 0
        enemy_turrets_destroyed = 0

        for item in events_raw:
            if not isinstance(item, dict):
                continue
            event_name = str(item.get("EventName", ""))
            event_time = _as_float(item.get("EventTime"), 0.0)
            killer_team = team_lookup.get(
                _normalize_name(item.get("KillerName")),
                "",
            )

            if event_name == "DragonKill":
                last_dragon_kill_time = event_time
                dragon_type = str(item.get("DragonType", ""))
                if dragon_type:
                    dragon_types.append(dragon_type)
                if killer_team == ally_team:
                    ally_dragons += 1
                elif killer_team:
                    enemy_dragons += 1

            elif event_name == "BaronKill":
                last_baron_kill_time = event_time
                if killer_team == ally_team:
                    ally_barons += 1
                elif killer_team:
                    enemy_barons += 1

            elif event_name == "HeraldKill":
                if killer_team == ally_team:
                    ally_heralds += 1
                elif killer_team:
                    enemy_heralds += 1

            elif event_name == "HordeKill":
                if killer_team == ally_team:
                    ally_voidgrubs += 1
                elif killer_team:
                    enemy_voidgrubs += 1

            elif event_name == "TurretKilled":
                lost_team = _parse_turret_owner(str(item.get("TurretKilled", "")))
                if lost_team == ally_team:
                    enemy_turrets_destroyed += 1
                elif lost_team:
                    ally_turrets_destroyed += 1
                elif killer_team == ally_team:
                    ally_turrets_destroyed += 1
                elif killer_team:
                    enemy_turrets_destroyed += 1

        timers = self._compute_objective_timers(
            game_time=game_time,
            map_number=map_number,
            last_dragon_kill_time=last_dragon_kill_time,
            soul_claimed=(ally_dragons >= 4 or enemy_dragons >= 4),
            last_baron_kill_time=last_baron_kill_time,
        )

        return ObjectivesState(
            ally_dragons=ally_dragons,
            enemy_dragons=enemy_dragons,
            dragon_types=dragon_types,
            ally_barons=ally_barons,
            enemy_barons=enemy_barons,
            ally_heralds=ally_heralds,
            enemy_heralds=enemy_heralds,
            ally_voidgrubs=ally_voidgrubs,
            enemy_voidgrubs=enemy_voidgrubs,
            ally_turrets_destroyed=ally_turrets_destroyed,
            enemy_turrets_destroyed=enemy_turrets_destroyed,
            ally_turrets_remaining=max(
                0,
                TURRETS_PER_TEAM_SR - enemy_turrets_destroyed,
            ),
            enemy_turrets_remaining=max(
                0,
                TURRETS_PER_TEAM_SR - ally_turrets_destroyed,
            ),
            timers=timers,
        )

    @staticmethod
    def _compute_objective_timers(
        game_time: float,
        map_number: int,
        last_dragon_kill_time: float | None,
        soul_claimed: bool,
        last_baron_kill_time: float | None,
    ) -> ObjectiveTimers:
        """Compute Dragon and Baron spawn countdowns on Summoner's Rift."""
        if map_number not in (0, 11):
            return ObjectiveTimers()

        if last_dragon_kill_time is None:
            dragon_spawn = DRAGON_FIRST_SPAWN_SECONDS
        else:
            respawn = (
                ELDER_DRAGON_RESPAWN_SECONDS if soul_claimed else DRAGON_RESPAWN_SECONDS
            )
            dragon_spawn = last_dragon_kill_time + respawn

        dragon_remaining = max(0.0, round(dragon_spawn - game_time, 1))
        dragon_alive = dragon_remaining <= 0.0

        if last_baron_kill_time is None:
            baron_spawn = BARON_FIRST_SPAWN_SECONDS
        else:
            baron_spawn = last_baron_kill_time + BARON_RESPAWN_SECONDS

        baron_remaining = max(0.0, round(baron_spawn - game_time, 1))
        baron_alive = baron_remaining <= 0.0

        return ObjectiveTimers(
            dragon_alive=dragon_alive,
            next_dragon_in_seconds=dragon_remaining,
            baron_alive=baron_alive,
            next_baron_in_seconds=baron_remaining,
        )

    @staticmethod
    def _parse_recent_events(
        events_raw: list[Any],
        limit: int = 15,
    ) -> list[GameEventRecord]:
        """Parse the most recent match events."""
        records: list[GameEventRecord] = []
        for item in events_raw[-limit:]:
            if not isinstance(item, dict):
                continue
            details = {
                key: value
                for key, value in item.items()
                if key not in ("EventID", "EventName", "EventTime")
            }
            records.append(
                GameEventRecord(
                    event_id=_as_int(item.get("EventID"), 0),
                    event_name=str(item.get("EventName", "")),
                    event_time=_as_float(item.get("EventTime"), 0.0),
                    details=details,
                )
            )
        return records


def _normalize_name(raw: Any) -> str:
    """Normalize Riot IDs / summoner names by stripping tags and lowercasing."""
    if not raw:
        return ""
    text = str(raw).strip().lower()
    return text.split("#", maxsplit=1)[0].strip()


def _parse_turret_owner(turret_name: str) -> str:
    """Infer the owning team (ORDER/CHAOS) from a Riot turret identifier."""
    upper = turret_name.upper()
    if "_T1_" in upper:
        return "ORDER"
    if "_T2_" in upper:
        return "CHAOS"
    return ""


def _as_dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _as_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _as_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return default
