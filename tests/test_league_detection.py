"""Tests for League Client API (LCU), Live Client Data, and LeagueWatcher."""

from __future__ import annotations

import logging
from typing import Any

import httpx

from backend.app.application_context import ApplicationContext
from backend.app.states import AppState
from backend.config.settings import LeagueSettings
from backend.league.client_api import LeagueClientAPI, LockfileParser
from backend.league.models import (
    LeaguePhase,
    LeagueStatusSnapshot,
    LiveGameStats,
    LockfileCredentials,
)
from backend.league.watcher import LeagueWatcher
from backend.services.event_bus import Event, EventType


class _FakeLeagueClient:
    """Deterministic fake LeagueClientInterface for watcher unit tests."""

    def __init__(self, snapshots: list[LeagueStatusSnapshot]) -> None:
        self._snapshots = list(snapshots)
        self._index = 0
        self.closed = False

    def get_status(self) -> LeagueStatusSnapshot:
        snapshot = self._snapshots[min(self._index, len(self._snapshots) - 1)]
        self._index += 1
        return snapshot

    def get_all_game_data(self) -> dict[str, Any] | None:
        return None

    def close(self) -> None:
        self.closed = True


def test_lockfile_parser_content() -> None:
    """Valid lockfile text produces structured LockfileCredentials."""
    creds = LockfileParser.parse_lockfile_content(
        "LeagueClient:4321:51234:secretToken123:https"
    )
    assert creds is not None
    assert creds.process_name == "LeagueClient"
    assert creds.pid == 4321
    assert creds.port == 51234
    assert creds.password == "secretToken123"
    assert creds.base_url == "https://127.0.0.1:51234"

    assert LockfileParser.parse_lockfile_content("invalid") is None
    assert LockfileParser.parse_lockfile_content("a:b:notaport:pw:https") is None


def test_lockfile_parser_cmdline() -> None:
    """LCU auth token and port are extracted from process command-line args."""
    cmdline = [
        r"C:\Riot Games\League of Legends\LeagueClientUx.exe",
        "--riotclient-auth-token=ignored",
        '--app-port="55111"',
        '--remoting-auth-token="mySecret"',
    ]
    creds = LockfileParser.parse_cmdline(cmdline, pid=999)
    assert creds is not None
    assert creds.port == 55111
    assert creds.password == "mySecret"
    assert creds.pid == 999

    assert LockfileParser.parse_cmdline(["--app-port=1234"]) is None


def test_league_phase_from_lcu() -> None:
    """LCU string values normalize cleanly into LeaguePhase members."""
    assert LeaguePhase.from_lcu("ChampSelect") == LeaguePhase.CHAMP_SELECT
    assert LeaguePhase.from_lcu('"InProgress"') == LeaguePhase.IN_PROGRESS
    assert LeaguePhase.from_lcu("SomethingNew") == LeaguePhase.UNKNOWN
    assert LeaguePhase.from_lcu(None) == LeaguePhase.UNKNOWN


def _build_mocked_api(
    lcu_phase: str | None,
    live_stats: dict[str, Any] | None,
    lobby_queue_id: int | None = None,
    logger: logging.Logger | None = None,
) -> LeagueClientAPI:
    """Create a LeagueClientAPI backed by an in-memory httpx.MockTransport."""

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.port == 2999:
            if live_stats is None:
                raise httpx.ConnectError("Live client not listening")
            return httpx.Response(200, json=live_stats)

        if request.url.path == "/lol-gameflow/v1/gameflow-phase":
            if lcu_phase is None:
                raise httpx.ConnectError("LCU not listening")
            return httpx.Response(200, json=lcu_phase)

        if request.url.path == "/lol-lobby/v2/lobby":
            if lobby_queue_id is None:
                return httpx.Response(404)
            return httpx.Response(
                200,
                json={"gameConfig": {"queueId": lobby_queue_id}},
            )

        return httpx.Response(404)

    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    api = LeagueClientAPI(
        settings=LeagueSettings(lockfile_paths=[]),
        logger=logger,
        http_client=http_client,
    )
    if lcu_phase is not None:
        api._credentials = LockfileCredentials(
            process_name="LeagueClientUx.exe",
            pid=100,
            port=50000,
            password="token",
        )
    else:
        api.discover_credentials = lambda: None  # type: ignore[method-assign]
        api.is_game_process_running = lambda: False  # type: ignore[method-assign]
    return api


def test_client_api_detects_lobby_with_queue_id(
    test_logger: logging.Logger,
) -> None:
    """Lobby status resolves phase and queueId from LCU endpoints."""
    api = _build_mocked_api(
        lcu_phase="Lobby",
        live_stats=None,
        lobby_queue_id=420,
        logger=test_logger,
    )
    status = api.get_status()

    assert status.client_running is True
    assert status.phase == LeaguePhase.LOBBY
    assert status.in_game is False
    assert status.queue_id == 420


def test_client_api_distinguishes_loading_from_in_game(
    test_logger: logging.Logger,
) -> None:
    """InProgress without Live Client Data stays LOADING until live API replies."""
    loading_api = _build_mocked_api(
        lcu_phase="InProgress",
        live_stats=None,
        logger=test_logger,
    )
    loading_status = loading_api.get_status()
    assert loading_status.phase == LeaguePhase.LOADING
    assert loading_status.in_game is False

    live_api = _build_mocked_api(
        lcu_phase="InProgress",
        live_stats={
            "gameMode": "CLASSIC",
            "gameTime": 42.5,
            "mapName": "Map11",
            "mapNumber": 11,
            "mapTerrain": "Default",
        },
        logger=test_logger,
    )
    live_status = live_api.get_status()
    assert live_status.phase == LeaguePhase.IN_PROGRESS
    assert live_status.in_game is True
    assert live_status.live_stats == LiveGameStats(
        game_mode="CLASSIC",
        game_time=42.5,
        map_name="Map11",
        map_number=11,
        map_terrain="Default",
    )


def test_client_api_handles_closed_client_during_game(
    test_logger: logging.Logger,
) -> None:
    """Live Client Data API still reports IN_PROGRESS when LCU is closed."""
    api = _build_mocked_api(
        lcu_phase=None,
        live_stats={"gameMode": "ARAM", "gameTime": 120.0},
        logger=test_logger,
    )
    status = api.get_status()

    assert status.client_running is False
    assert status.phase == LeaguePhase.IN_PROGRESS
    assert status.in_game is True
    assert status.source == "live_client"


def test_league_watcher_emits_lifecycle_events_and_drives_state_machine(
    app_context: ApplicationContext,
) -> None:
    """LeagueWatcher emits deduplicated events across the entire match flow."""
    snapshots = [
        LeagueStatusSnapshot(client_running=False, phase=LeaguePhase.DISCONNECTED),
        LeagueStatusSnapshot(client_running=False, phase=LeaguePhase.DISCONNECTED),
        LeagueStatusSnapshot(client_running=True, phase=LeaguePhase.NONE),
        LeagueStatusSnapshot(client_running=True, phase=LeaguePhase.LOBBY),
        LeagueStatusSnapshot(client_running=True, phase=LeaguePhase.MATCHMAKING),
        LeagueStatusSnapshot(client_running=True, phase=LeaguePhase.READY_CHECK),
        LeagueStatusSnapshot(client_running=True, phase=LeaguePhase.CHAMP_SELECT),
        LeagueStatusSnapshot(client_running=True, phase=LeaguePhase.LOADING),
        LeagueStatusSnapshot(
            client_running=True,
            phase=LeaguePhase.IN_PROGRESS,
            in_game=True,
        ),
        LeagueStatusSnapshot(
            client_running=True,
            phase=LeaguePhase.IN_PROGRESS,
            in_game=True,
        ),
        LeagueStatusSnapshot(
            client_running=True,
            phase=LeaguePhase.WAITING_FOR_STATS,
        ),
        LeagueStatusSnapshot(client_running=True, phase=LeaguePhase.END_OF_GAME),
        LeagueStatusSnapshot(client_running=False, phase=LeaguePhase.DISCONNECTED),
    ]
    fake_client = _FakeLeagueClient(snapshots)
    watcher = LeagueWatcher(app_context, client_api=fake_client)

    emitted: list[EventType] = []
    for event_type in (
        EventType.CLIENT_DETECTED,
        EventType.CLIENT_IDLE,
        EventType.LOBBY_ENTERED,
        EventType.QUEUE_STARTED,
        EventType.CHAMP_SELECT_STARTED,
        EventType.LOADING_STARTED,
        EventType.MATCH_STARTED,
        EventType.MATCH_ENDED,
        EventType.CLIENT_CLOSED,
    ):
        app_context.event_bus.subscribe(
            event_type,
            lambda e: emitted.append(e.type),
        )

    app_context.event_bus.emit(EventType.APP_STARTED)
    assert app_context.state_machine.get_state() == AppState.WAITING_CLIENT

    for _ in snapshots:
        watcher.step()

    assert emitted == [
        EventType.CLIENT_DETECTED,
        EventType.CLIENT_IDLE,
        EventType.LOBBY_ENTERED,
        EventType.QUEUE_STARTED,
        EventType.CHAMP_SELECT_STARTED,
        EventType.LOADING_STARTED,
        EventType.MATCH_STARTED,
        EventType.MATCH_ENDED,
        EventType.CLIENT_CLOSED,
    ]
    assert app_context.state_machine.get_state() == AppState.WAITING_CLIENT

    watcher.on_stop()
    assert fake_client.closed is True


def test_league_watcher_initial_in_game_snapshot_emits_match_started(
    app_context: ApplicationContext,
) -> None:
    """Starting the app mid-match transitions straight to IN_GAME."""
    fake_client = _FakeLeagueClient(
        [
            LeagueStatusSnapshot(
                client_running=True,
                phase=LeaguePhase.IN_PROGRESS,
                in_game=True,
            )
        ]
    )
    watcher = LeagueWatcher(app_context, client_api=fake_client)

    seen: list[Event] = []
    app_context.event_bus.subscribe(EventType.MATCH_STARTED, seen.append)

    watcher.step()
    assert len(seen) == 1
    assert app_context.state_machine.get_state() == AppState.IN_GAME
