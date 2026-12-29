"""Tests for Champion Select advisor, automatic LCU runes, and ChampSelectService."""

from __future__ import annotations

import logging
from typing import Any

import httpx

from backend.app.application_context import ApplicationContext
from backend.config.settings import LeagueSettings
from backend.league.champ_select import ChampSelectAdvisor, ChampSelectService
from backend.league.client_api import LeagueClientAPI
from backend.league.models import LockfileCredentials
from backend.services.event_bus import Event, EventType


class _FakeChampSelectClient:
    def __init__(self) -> None:
        self.session: dict[str, Any] | None = None
        self.applied_pages: list[tuple[str, int, int, list[int]]] = []
        self.closed = False

    def get_champ_select_session(self) -> dict[str, Any] | None:
        return self.session

    def get_champion_summary(self) -> dict[int, str]:
        return {24: "Jax", 103: "Ahri", 122: "Darius", 222: "Jinx", 131: "Diana"}

    def apply_rune_page(
        self,
        name: str,
        primary_style_id: int,
        sub_style_id: int,
        selected_perk_ids: list[int],
    ) -> bool:
        self.applied_pages.append(
            (name, primary_style_id, sub_style_id, list(selected_perk_ids))
        )
        return True

    def close(self) -> None:
        self.closed = True


def test_champ_select_advisor_suggests_ap_pick_when_team_is_full_ad() -> None:
    """Advisor recommends AP junglers when allies already picked AD champions."""
    advisor = ChampSelectAdvisor()
    session = {
        "localPlayerCellId": 1,
        "myTeam": [
            {"cellId": 0, "championId": 122, "assignedPosition": "top"},
            {"cellId": 1, "championId": 0, "assignedPosition": "jungle"},
            {"cellId": 2, "championId": 222, "assignedPosition": "bottom"},
        ],
        "theirTeam": [{"cellId": 5, "championId": 103}],
        "bans": {"myTeamBans": [131], "theirTeamBans": []},
        "actions": [],
    }
    state = advisor.parse_session(session)
    assert state.assigned_position == "JUNGLE"
    assert state.local_champion_id == 0
    assert "Darius" in state.ally_champions
    assert "Diana" in state.banned_champions

    advice = advisor.recommend_picks(state, language="es")
    assert advice is not None
    assert "daño mágico" in advice.message
    assert "Diana" not in advice.message  # excluded because banned
    assert "Amumu" in advice.message


def test_champ_select_advisor_returns_valid_9_perk_runes() -> None:
    """Known champions and role fallbacks always return 9 valid perk IDs."""
    advisor = ChampSelectAdvisor()

    jax = advisor.get_rune_preset("Jax", "JUNGLE")
    assert jax.primary_style_id == 8000
    assert jax.sub_style_id == 8300
    assert len(jax.selected_perk_ids) == 9

    khazix = advisor.get_rune_preset("Khazix", "JUNGLE")
    assert 8140 in khazix.selected_perk_ids  # 2026 Domination slot 2

    fallback = advisor.get_rune_preset("NewChamp2026", "MIDDLE")
    assert fallback.champion == "NewChamp2026"
    assert len(fallback.selected_perk_ids) == 9


def test_lcu_apply_rune_page_replaces_old_coach_page_and_selects_new(
    test_logger: logging.Logger,
) -> None:
    """apply_rune_page replaces old coach page, POSTs new page, and selects it."""
    calls: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.method, request.url.path))
        if request.method == "GET" and request.url.path == "/lol-perks/v1/pages":
            return httpx.Response(
                200,
                json=[
                    {
                        "id": 99,
                        "name": "LOL AI Coach - Old",
                        "isEditable": True,
                        "isDeletable": True,
                        "current": True,
                    }
                ],
            )
        if request.method == "DELETE" and request.url.path == "/lol-perks/v1/pages/99":
            return httpx.Response(204)
        if request.method == "POST" and request.url.path == "/lol-perks/v1/pages":
            return httpx.Response(200, json={"id": 123, "name": "LOL AI Coach - Jax"})
        if request.method == "PUT" and request.url.path == "/lol-perks/v1/currentpage":
            return httpx.Response(204)
        return httpx.Response(404)

    api = LeagueClientAPI(
        settings=LeagueSettings(lockfile_paths=[]),
        logger=test_logger,
        http_client=httpx.Client(transport=httpx.MockTransport(handler)),
    )
    api._credentials = LockfileCredentials("LeagueClientUx.exe", 1, 50000, "pw")

    ok = api.apply_rune_page(
        name="LOL AI Coach - Jax",
        primary_style_id=8000,
        sub_style_id=8300,
        selected_perk_ids=[8008, 9111, 9104, 8299, 8304, 8347, 5005, 5008, 5001],
    )
    assert ok is True
    assert ("DELETE", "/lol-perks/v1/pages/99") in calls
    assert ("POST", "/lol-perks/v1/pages") in calls
    assert ("PUT", "/lol-perks/v1/currentpage") in calls


def test_champ_select_service_suggests_picks_and_auto_applies_runes(
    app_context: ApplicationContext,
) -> None:
    """ChampSelectService emits pick advice then applies runes once per pick."""
    fake_client = _FakeChampSelectClient()
    service = ChampSelectService(app_context, client_api=fake_client)

    emitted: list[Event] = []
    app_context.event_bus.subscribe(EventType.ADVICE_READY, emitted.append)

    # Idle outside Champ Select
    fake_client.session = {
        "localPlayerCellId": 0,
        "myTeam": [{"cellId": 0, "championId": 0, "assignedPosition": "jungle"}],
        "theirTeam": [],
        "bans": {},
        "actions": [],
    }
    service.step()
    assert emitted == []

    # Enter Champ Select -> pick suggestion emitted once
    app_context.event_bus.emit(EventType.CHAMP_SELECT_STARTED)
    service.step()
    service.step()  # repeated poll before hovering does not duplicate advice
    assert len(emitted) == 1
    assert emitted[0].payload["advice"].rule_id == "champ_select_pick"

    # Player selects Jax (24) -> runes auto-applied once
    fake_client.session = {
        "localPlayerCellId": 0,
        "myTeam": [{"cellId": 0, "championId": 24, "assignedPosition": "jungle"}],
        "theirTeam": [],
        "bans": {},
        "actions": [],
    }
    service.step()
    service.step()  # repeated poll for same champion does not re-apply
    assert len(fake_client.applied_pages) == 1
    assert fake_client.applied_pages[0][0] == "LOL AI Coach - Jax"
    assert len(emitted) == 2
    assert "Jax" in emitted[1].payload["advice"].message

    app_context.event_bus.emit(EventType.MATCH_STARTED)
    assert service.is_active is False

    service.on_stop()
    assert fake_client.closed is True
