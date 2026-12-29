"""Champion Select advisor and automatic LCU rune page configuration."""

from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Any, Protocol

from backend.app.application_context import ApplicationContext
from backend.app.states import AppState
from backend.domain.advice import AdviceCategory, AdvicePriority, CoachingAdvice
from backend.league.client_api import LeagueClientAPI
from backend.services.background_service import BackgroundService
from backend.services.event_bus import Event, EventType

# Verified 2026 League Client Update (LCU) Rune Style & Perk IDs
PRECISION = 8000
DOMINATION = 8100
SORCERY = 8200
INSPIRATION = 8300
RESOLVE = 8400


@dataclass(frozen=True, slots=True)
class RunePagePreset:
    """Verified 9-perk LCU rune page preset for a champion or role."""

    champion: str
    primary_style_id: int
    sub_style_id: int
    selected_perk_ids: tuple[int, ...]
    summary_es: str
    summary_en: str

    @property
    def page_name(self) -> str:
        """Return formatted rune page title written to the League client."""
        return f"LOL AI Coach - {self.champion}"


@dataclass(frozen=True, slots=True)
class ChampSelectState:
    """Normalized snapshot of an active LCU Champion Select session."""

    assigned_position: str
    local_champion_id: int
    local_champion_name: str
    local_locked: bool
    ally_champions: tuple[str, ...]
    enemy_champions: tuple[str, ...]
    banned_champions: tuple[str, ...]


class ChampSelectClientInterface(Protocol):
    """Minimal LCU contract required by :class:`ChampSelectService`."""

    def get_champ_select_session(self) -> dict[str, Any] | None:
        """Return active ``/lol-champ-select/v1/session`` payload or ``None``."""
        ...

    def get_champion_summary(self) -> dict[int, str]:
        """Return champion numeric ID -> canonical name map."""
        ...

    def apply_rune_page(
        self,
        name: str,
        primary_style_id: int,
        sub_style_id: int,
        selected_perk_ids: list[int],
    ) -> bool:
        """Write and activate a rune page in the local League client."""
        ...

    def close(self) -> None:
        """Release underlying HTTP resources."""
        ...


# Offline fallback map for common champions if LCU summary hasn't loaded yet
_FALLBACK_CHAMPION_NAMES: dict[int, str] = {
    11: "Master Yi",
    19: "Warwick",
    24: "Jax",
    32: "Amumu",
    51: "Caitlyn",
    56: "Nocturne",
    64: "Lee Sin",
    82: "Mordekaiser",
    99: "Lux",
    103: "Ahri",
    117: "Lulu",
    121: "Khazix",
    122: "Darius",
    131: "Diana",
    134: "Syndra",
    202: "Jhin",
    222: "Jinx",
    234: "Viego",
    238: "Zed",
    254: "Vi",
    266: "Aatrox",
    412: "Thresh",
}

_CHAMPION_RUNES: dict[str, RunePagePreset] = {
    "jax": RunePagePreset(
        "Jax",
        PRECISION,
        INSPIRATION,
        (8008, 9111, 9104, 8299, 8304, 8347, 5005, 5008, 5001),
        "Compás Letal + Inspiración",
        "Lethal Tempo + Inspiration",
    ),
    "viego": RunePagePreset(
        "Viego",
        PRECISION,
        INSPIRATION,
        (8010, 9111, 9104, 8014, 8304, 8347, 5005, 5008, 5001),
        "Conquistador + Inspiración",
        "Conqueror + Inspiration",
    ),
    "lee sin": RunePagePreset(
        "Lee Sin",
        PRECISION,
        INSPIRATION,
        (8010, 9111, 9104, 8014, 8304, 8347, 5008, 5008, 5001),
        "Conquistador + Inspiración",
        "Conqueror + Inspiration",
    ),
    "vi": RunePagePreset(
        "Vi",
        PRECISION,
        INSPIRATION,
        (8010, 9111, 9104, 8014, 8304, 8347, 5005, 5008, 5001),
        "Conquistador + Inspiración",
        "Conqueror + Inspiration",
    ),
    "warwick": RunePagePreset(
        "Warwick",
        PRECISION,
        SORCERY,
        (8005, 9111, 9104, 8299, 8234, 8232, 5005, 5008, 5001),
        "Ataque Intensificado + Brujería",
        "Press the Attack + Sorcery",
    ),
    "master yi": RunePagePreset(
        "Master Yi",
        PRECISION,
        DOMINATION,
        (8008, 9111, 9104, 8014, 8143, 8135, 5005, 5008, 5001),
        "Compás Letal + Dominación",
        "Lethal Tempo + Domination",
    ),
    "nocturne": RunePagePreset(
        "Nocturne",
        PRECISION,
        DOMINATION,
        (8008, 9111, 9104, 8014, 8143, 8106, 5005, 5008, 5001),
        "Compás Letal + Cazador Definitivo",
        "Lethal Tempo + Ultimate Hunter",
    ),
    "khazix": RunePagePreset(
        "Khazix",
        DOMINATION,
        INSPIRATION,
        (8128, 8143, 8140, 8135, 8304, 8347, 5008, 5008, 5001),
        "Cosecha Oscura + Inspiración",
        "Dark Harvest + Inspiration",
    ),
    "amumu": RunePagePreset(
        "Amumu",
        PRECISION,
        DOMINATION,
        (8010, 9111, 9105, 8299, 8126, 8106, 5005, 5008, 5001),
        "Conquistador + Cazador Definitivo",
        "Conqueror + Ultimate Hunter",
    ),
    "diana": RunePagePreset(
        "Diana",
        PRECISION,
        INSPIRATION,
        (8010, 9111, 9104, 8014, 8304, 8347, 5005, 5008, 5001),
        "Conquistador + Inspiración",
        "Conqueror + Inspiration",
    ),
    "ahri": RunePagePreset(
        "Ahri",
        DOMINATION,
        SORCERY,
        (8112, 8139, 8140, 8106, 8226, 8210, 5005, 5008, 5001),
        "Electrocutar + Brujería",
        "Electrocute + Sorcery",
    ),
    "syndra": RunePagePreset(
        "Syndra",
        SORCERY,
        INSPIRATION,
        (8229, 8226, 8210, 8237, 8345, 8347, 5007, 5008, 5001),
        "Cometa Arcano + Inspiración",
        "Arcane Comet + Inspiration",
    ),
    "lux": RunePagePreset(
        "Lux",
        SORCERY,
        INSPIRATION,
        (8229, 8226, 8210, 8237, 8345, 8347, 5007, 5008, 5001),
        "Cometa Arcano + Inspiración",
        "Arcane Comet + Inspiration",
    ),
    "zed": RunePagePreset(
        "Zed",
        DOMINATION,
        SORCERY,
        (8112, 8139, 8140, 8106, 8210, 8237, 5008, 5008, 5001),
        "Electrocutar + Brujería",
        "Electrocute + Sorcery",
    ),
    "darius": RunePagePreset(
        "Darius",
        PRECISION,
        RESOLVE,
        (8010, 9111, 9104, 8299, 8473, 8451, 5005, 5008, 5001),
        "Conquistador + Valor",
        "Conqueror + Resolve",
    ),
    "aatrox": RunePagePreset(
        "Aatrox",
        PRECISION,
        RESOLVE,
        (8010, 9111, 9104, 8299, 8473, 8451, 5008, 5008, 5001),
        "Conquistador + Valor",
        "Conqueror + Resolve",
    ),
    "mordekaiser": RunePagePreset(
        "Mordekaiser",
        PRECISION,
        RESOLVE,
        (8010, 9111, 9104, 8299, 8473, 8453, 5005, 5008, 5001),
        "Conquistador + Valor",
        "Conqueror + Resolve",
    ),
    "jinx": RunePagePreset(
        "Jinx",
        PRECISION,
        INSPIRATION,
        (8008, 9101, 9103, 8017, 8304, 8345, 5005, 5008, 5001),
        "Compás Letal + Inspiración",
        "Lethal Tempo + Inspiration",
    ),
    "caitlyn": RunePagePreset(
        "Caitlyn",
        PRECISION,
        INSPIRATION,
        (8021, 9101, 9103, 8014, 8304, 8345, 5005, 5008, 5001),
        "Sobre la Marcha + Inspiración",
        "Fleet Footwork + Inspiration",
    ),
    "jhin": RunePagePreset(
        "Jhin",
        PRECISION,
        SORCERY,
        (8021, 8009, 9103, 8014, 8234, 8236, 5008, 5008, 5001),
        "Sobre la Marcha + Brujería",
        "Fleet Footwork + Sorcery",
    ),
    "thresh": RunePagePreset(
        "Thresh",
        RESOLVE,
        INSPIRATION,
        (8439, 8463, 8473, 8451, 8345, 8347, 5007, 5010, 5011),
        "Réplica + Inspiración",
        "Aftershock + Inspiration",
    ),
    "lulu": RunePagePreset(
        "Lulu",
        SORCERY,
        INSPIRATION,
        (8214, 8226, 8210, 8237, 8345, 8347, 5007, 5008, 5011),
        "Aery + Inspiración",
        "Summon Aery + Inspiration",
    ),
}

_ROLE_FALLBACK_RUNES: dict[str, RunePagePreset] = {
    "TOP": RunePagePreset(
        "Top",
        PRECISION,
        RESOLVE,
        (8010, 9111, 9104, 8299, 8473, 8451, 5005, 5008, 5001),
        "Conquistador + Valor",
        "Conqueror + Resolve",
    ),
    "JUNGLE": RunePagePreset(
        "Jungle",
        PRECISION,
        INSPIRATION,
        (8010, 9111, 9104, 8014, 8304, 8347, 5005, 5008, 5001),
        "Conquistador + Inspiración",
        "Conqueror + Inspiration",
    ),
    "MIDDLE": RunePagePreset(
        "Mid",
        SORCERY,
        INSPIRATION,
        (8229, 8226, 8210, 8237, 8345, 8347, 5007, 5008, 5001),
        "Cometa Arcano + Inspiración",
        "Arcane Comet + Inspiration",
    ),
    "BOTTOM": RunePagePreset(
        "ADC",
        PRECISION,
        INSPIRATION,
        (8008, 9101, 9103, 8014, 8304, 8345, 5005, 5008, 5001),
        "Compás Letal + Inspiración",
        "Lethal Tempo + Inspiration",
    ),
    "UTILITY": RunePagePreset(
        "Support",
        RESOLVE,
        INSPIRATION,
        (8439, 8463, 8473, 8451, 8345, 8347, 5007, 5010, 5011),
        "Réplica + Inspiración",
        "Aftershock + Inspiration",
    ),
}

_AP_POOL: frozenset[str] = frozenset(
    {
        "ahri",
        "amumu",
        "diana",
        "ekko",
        "evelynn",
        "fiddlesticks",
        "gwen",
        "lillia",
        "lux",
        "mordekaiser",
        "morgana",
        "orianna",
        "syndra",
        "viktor",
        "vladimir",
    }
)

_ROLE_SUGGESTIONS: dict[str, dict[str, tuple[str, ...]]] = {
    "JUNGLE": {
        "ap": ("Diana", "Amumu", "Lillia"),
        "frontline": ("Amumu", "Vi", "Jax"),
        "default": ("Jax", "Viego", "Vi"),
    },
    "TOP": {
        "ap": ("Mordekaiser", "Gwen", "Rumble"),
        "frontline": ("Ornn", "Darius", "Jax"),
        "default": ("Jax", "Darius", "Aatrox"),
    },
    "MIDDLE": {
        "ap": ("Ahri", "Syndra", "Orianna"),
        "frontline": ("Galio", "Sylas", "Ahri"),
        "default": ("Ahri", "Syndra", "Zed"),
    },
    "BOTTOM": {
        "ap": ("Kai'Sa", "Ziggs", "Jinx"),
        "frontline": ("Jinx", "Caitlyn", "Ashe"),
        "default": ("Jinx", "Caitlyn", "Jhin"),
    },
    "UTILITY": {
        "ap": ("Lux", "Morgana", "Zyra"),
        "frontline": ("Nautilus", "Thresh", "Leona"),
        "default": ("Thresh", "Nautilus", "Lulu"),
    },
}


class ChampSelectAdvisor:
    """Parses Champion Select sessions, suggests draft picks, and chooses runes."""

    def parse_session(
        self,
        session: dict[str, Any],
        champion_map: dict[int, str] | None = None,
    ) -> ChampSelectState:
        """Normalize LCU ``/lol-champ-select/v1/session`` JSON."""
        catalog = dict(_FALLBACK_CHAMPION_NAMES)
        if champion_map:
            catalog.update(champion_map)

        local_cell_id = int(session.get("localPlayerCellId", -1))
        my_team = session.get("myTeam") or []
        their_team = session.get("theirTeam") or []
        bans_obj = session.get("bans") or {}
        actions = session.get("actions") or []

        assigned_position = ""
        local_champion_id = 0
        ally_names: list[str] = []
        enemy_names: list[str] = []

        for member in my_team:
            if not isinstance(member, dict):
                continue
            champ_id = int(
                member.get("championId") or member.get("championPickIntent") or 0
            )
            if int(member.get("cellId", -2)) == local_cell_id:
                assigned_position = str(member.get("assignedPosition", "")).upper()
                local_champion_id = champ_id
            elif champ_id > 0:
                ally_names.append(catalog.get(champ_id, f"Champ#{champ_id}"))

        for member in their_team:
            if not isinstance(member, dict):
                continue
            champ_id = int(member.get("championId") or 0)
            if champ_id > 0:
                enemy_names.append(catalog.get(champ_id, f"Champ#{champ_id}"))

        local_locked = False
        for group in actions:
            if not isinstance(group, list):
                continue
            for act in group:
                if (
                    isinstance(act, dict)
                    and int(act.get("actorCellId", -2)) == local_cell_id
                    and act.get("type") == "pick"
                    and bool(act.get("completed"))
                ):
                    local_locked = True
                    act_champ = int(act.get("championId") or 0)
                    if act_champ > 0:
                        local_champion_id = act_champ

        banned_ids = list(bans_obj.get("myTeamBans") or []) + list(
            bans_obj.get("theirTeamBans") or []
        )
        banned_names = [
            catalog[int(cid)]
            for cid in banned_ids
            if isinstance(cid, int) and cid in catalog
        ]

        local_name = (
            catalog.get(local_champion_id, f"Champ#{local_champion_id}")
            if local_champion_id > 0
            else ""
        )

        return ChampSelectState(
            assigned_position=assigned_position or "JUNGLE",
            local_champion_id=local_champion_id,
            local_champion_name=local_name,
            local_locked=local_locked,
            ally_champions=tuple(ally_names),
            enemy_champions=tuple(enemy_names),
            banned_champions=tuple(banned_names),
        )

    def recommend_picks(
        self,
        state: ChampSelectState,
        language: str = "es",
    ) -> CoachingAdvice | None:
        """Suggest 2–3 strong champions matching assigned role and team comp."""
        role = state.assigned_position.upper()
        role_table = _ROLE_SUGGESTIONS.get(role, _ROLE_SUGGESTIONS["JUNGLE"])
        unavailable = {
            name.lower()
            for name in (
                state.ally_champions + state.enemy_champions + state.banned_champions
            )
        }

        ally_ap = sum(1 for name in state.ally_champions if name.lower() in _AP_POOL)
        ally_ad = len(state.ally_champions) - ally_ap

        is_en = language.lower().startswith("en")
        if ally_ad >= 2 and ally_ap == 0:
            pool = role_table["ap"]
            reason = (
                "your team needs AP damage"
                if is_en
                else "al equipo le falta daño mágico"
            )
        elif len(state.ally_champions) >= 2 and role in ("JUNGLE", "TOP", "UTILITY"):
            pool = role_table["frontline"]
            reason = (
                "solid engage and frontline"
                if is_en
                else "buen inicio y aguante para peleas"
            )
        else:
            pool = role_table["default"]
            reason = (
                "strong solo-queue impact" if is_en else "fuerte impacto en solo queue"
            )

        available = [champ for champ in pool if champ.lower() not in unavailable]
        if not available:
            available = list(pool)

        picks_str = ", ".join(available[:3])
        if is_en:
            msg = (
                f"Champ Select ({role}): {reason}. " f"Recommended picks: {picks_str}."
            )
            short = f"Draft ({role}): {picks_str}"
        else:
            msg = (
                f"Selección de campeón en {role.lower()}: {reason}. "
                f"Buenas opciones: {picks_str}."
            )
            short = f"Draft ({role}): {picks_str}"

        return CoachingAdvice(
            rule_id="champ_select_pick",
            category=AdviceCategory.GENERAL,
            priority=AdvicePriority.MEDIUM,
            message=msg,
            short_text=short,
            source="rules",
            cooldown_seconds=60.0,
        )

    def get_rune_preset(
        self,
        champion_name: str,
        position: str = "JUNGLE",
    ) -> RunePagePreset:
        """Return a verified 2026 9-perk rune page for ``champion_name``."""
        key = champion_name.strip().lower()
        if key in _CHAMPION_RUNES:
            return _CHAMPION_RUNES[key]

        base = _ROLE_FALLBACK_RUNES.get(
            position.upper(),
            _ROLE_FALLBACK_RUNES["JUNGLE"],
        )
        return RunePagePreset(
            champion=champion_name or base.champion,
            primary_style_id=base.primary_style_id,
            sub_style_id=base.sub_style_id,
            selected_perk_ids=base.selected_perk_ids,
            summary_es=base.summary_es,
            summary_en=base.summary_en,
        )


class ChampSelectService(BackgroundService):
    """Assists draft picks and applies automatic LCU runes during Champ Select."""

    def __init__(
        self,
        context: ApplicationContext,
        client_api: ChampSelectClientInterface | None = None,
        advisor: ChampSelectAdvisor | None = None,
    ) -> None:
        """Initialize ChampSelectService from :class:`ApplicationContext`."""
        logger = context.get_logger("ChampSelectService")
        super().__init__(
            name="ChampSelectService",
            interval=context.settings.league.champ_select_poll_interval,
            logger=logger,
        )
        self._context = context
        self._client: ChampSelectClientInterface = client_api or LeagueClientAPI(
            settings=context.settings.league,
            logger=context.get_logger("ChampSelectAPI"),
        )
        self._advisor = advisor or ChampSelectAdvisor()
        self._lock = threading.Lock()
        self._in_champ_select: bool = (
            context.state_machine.get_state() == AppState.CHAMP_SELECT
        )
        self._pick_suggested = False
        self._applied_champion_id: int = 0
        self._subscribed = False
        self._subscribe_events()

    @property
    def is_active(self) -> bool:
        """Return whether Champion Select monitoring is currently active."""
        with self._lock:
            return self._in_champ_select

    def on_stop(self) -> None:
        """Unsubscribe from events and release the LCU HTTP client."""
        self._unsubscribe_events()
        self._client.close()

    def step(self) -> None:
        """Inspect active Champion Select session, suggest picks, and set runes."""
        if not self.is_active:
            return

        session = self._client.get_champ_select_session()
        if session is None:
            return

        champ_map = self._client.get_champion_summary()
        state = self._advisor.parse_session(session, champion_map=champ_map)
        language = self._context.settings.app.language

        # 1. Suggest champion picks once before player hovers/locks a champion
        if state.local_champion_id == 0 and not self._pick_suggested:
            advice = self._advisor.recommend_picks(state, language=language)
            self._pick_suggested = True
            if advice is not None:
                self._logger.info("Champ Select advice: %s", advice.display_text)
                self._context.event_bus.emit(
                    EventType.ADVICE_READY,
                    payload={"advice": advice},
                    source=self.name,
                )
            return

        # 2. Apply automatic runes when player selects or switches champion
        if (
            state.local_champion_id > 0
            and state.local_champion_id != self._applied_champion_id
        ):
            self._applied_champion_id = state.local_champion_id
            preset = self._advisor.get_rune_preset(
                champion_name=state.local_champion_name,
                position=state.assigned_position,
            )
            applied = False
            if self._context.settings.league.auto_runes:
                applied = self._client.apply_rune_page(
                    name=preset.page_name,
                    primary_style_id=preset.primary_style_id,
                    sub_style_id=preset.sub_style_id,
                    selected_perk_ids=list(preset.selected_perk_ids),
                )

            is_en = language.lower().startswith("en")
            summary = preset.summary_en if is_en else preset.summary_es
            if applied:
                msg = (
                    f"Auto-runes applied for {preset.champion}: {summary}."
                    if is_en
                    else f"Runas aplicadas automáticamente para {preset.champion}: "
                    f"{summary}."
                )
                short = (
                    f"Runes ready: {preset.champion} ({summary})"
                    if is_en
                    else f"Runas listas: {preset.champion} ({summary})"
                )
            else:
                msg = (
                    f"Recommended runes for {preset.champion}: {summary}."
                    if is_en
                    else f"Runas recomendadas para {preset.champion}: {summary}."
                )
                short = f"Runas: {preset.champion} ({summary})"

            self._logger.info(
                "Champ Select %s -> %s (auto_applied=%s)",
                preset.champion,
                summary,
                applied,
            )
            advice = CoachingAdvice(
                rule_id="champ_select_runes",
                category=AdviceCategory.GENERAL,
                priority=AdvicePriority.HIGH,
                message=msg,
                short_text=short,
                source="rules",
                cooldown_seconds=5.0,
            )
            self._context.event_bus.emit(
                EventType.ADVICE_READY,
                payload={"advice": advice},
                source=self.name,
            )

    def _subscribe_events(self) -> None:
        if self._subscribed:
            return
        bus = self._context.event_bus
        bus.subscribe(EventType.CHAMP_SELECT_STARTED, self._handle_started)
        bus.subscribe(EventType.LOADING_STARTED, self._handle_stopped)
        bus.subscribe(EventType.MATCH_STARTED, self._handle_stopped)
        bus.subscribe(EventType.LOBBY_ENTERED, self._handle_stopped)
        bus.subscribe(EventType.CLIENT_IDLE, self._handle_stopped)
        bus.subscribe(EventType.CLIENT_CLOSED, self._handle_stopped)
        bus.subscribe(EventType.APP_STOPPING, self._handle_stopped)
        self._subscribed = True

    def _unsubscribe_events(self) -> None:
        if not self._subscribed:
            return
        bus = self._context.event_bus
        bus.unsubscribe(EventType.CHAMP_SELECT_STARTED, self._handle_started)
        bus.unsubscribe(EventType.LOADING_STARTED, self._handle_stopped)
        bus.unsubscribe(EventType.MATCH_STARTED, self._handle_stopped)
        bus.unsubscribe(EventType.LOBBY_ENTERED, self._handle_stopped)
        bus.unsubscribe(EventType.CLIENT_IDLE, self._handle_stopped)
        bus.unsubscribe(EventType.CLIENT_CLOSED, self._handle_stopped)
        bus.unsubscribe(EventType.APP_STOPPING, self._handle_stopped)
        self._subscribed = False

    def _handle_started(self, _event: Event) -> None:
        with self._lock:
            self._in_champ_select = True
            self._pick_suggested = False
            self._applied_champion_id = 0
        self._logger.info(
            "Champion Select detected: draft advisor & auto-runes active."
        )

    def _handle_stopped(self, _event: Event) -> None:
        with self._lock:
            self._in_champ_select = False
            self._pick_suggested = False
            self._applied_champion_id = 0
