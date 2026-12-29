"""Local League Client API (LCU) and Live Client Data API integration."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import httpx
import psutil

from backend.config.settings import LeagueSettings
from backend.league.models import (
    LeaguePhase,
    LeagueStatusSnapshot,
    LiveGameStats,
    LockfileCredentials,
)


class LockfileParser:
    """Parses LCU credentials from lockfile contents or process arguments."""

    @staticmethod
    def parse_lockfile_content(content: str) -> LockfileCredentials | None:
        """Parse ``name:pid:port:password:protocol`` lockfile text."""
        parts = content.strip().split(":")
        if len(parts) < 5:
            return None

        process_name, pid_raw, port_raw, password, protocol = parts[:5]
        try:
            pid = int(pid_raw)
            port = int(port_raw)
        except ValueError:
            return None

        if port <= 0 or not password:
            return None

        return LockfileCredentials(
            process_name=process_name,
            pid=pid,
            port=port,
            password=password,
            protocol=protocol or "https",
        )

    @staticmethod
    def parse_cmdline(
        cmdline: list[str],
        pid: int = 0,
        process_name: str = "LeagueClientUx.exe",
    ) -> LockfileCredentials | None:
        """Extract ``--app-port`` and ``--remoting-auth-token`` from args."""
        port: int | None = None
        password: str | None = None

        for arg in cmdline:
            if arg.startswith("--app-port="):
                raw_port = arg.split("=", maxsplit=1)[1].strip('"')
                try:
                    port = int(raw_port)
                except ValueError:
                    return None
            elif arg.startswith("--remoting-auth-token="):
                password = arg.split("=", maxsplit=1)[1].strip('"')

        if port is None or port <= 0 or not password:
            return None

        return LockfileCredentials(
            process_name=process_name,
            pid=pid,
            port=port,
            password=password,
            protocol="https",
        )


class LeagueClientAPI:
    """Queries the local League Client (LCU) and Live Client Data APIs.

    Both Riot local APIs run on ``127.0.0.1`` with self-signed TLS
    certificates. Network errors are handled gracefully because the client
    and game processes may start or exit at any time.
    """

    _LCU_PROCESS_NAMES: frozenset[str] = frozenset(
        {"leagueclientux.exe", "leagueclient.exe"}
    )
    _GAME_PROCESS_NAMES: frozenset[str] = frozenset({"league of legends.exe"})

    def __init__(
        self,
        settings: LeagueSettings | None = None,
        logger: logging.Logger | None = None,
        http_client: httpx.Client | None = None,
    ) -> None:
        """Initialize the API client with local endpoint configuration."""
        self._settings = settings or LeagueSettings()
        self._logger = logger or logging.getLogger(__name__)
        self._owns_client = http_client is None
        self._http_client = http_client or httpx.Client(
            verify=False,
            timeout=self._settings.request_timeout,
        )
        self._credentials: LockfileCredentials | None = None
        self._champion_summary: dict[int, str] | None = None

    def close(self) -> None:
        """Close the underlying HTTP client if owned by this instance."""
        if self._owns_client:
            self._http_client.close()

    def discover_credentials(self) -> LockfileCredentials | None:
        """Discover active LCU credentials via running process or lockfile."""
        credentials = self._discover_from_processes()
        if credentials is not None:
            return credentials

        for candidate in self._settings.lockfile_paths:
            credentials = self._read_lockfile(Path(candidate))
            if credentials is not None:
                return credentials

        return None

    def get_gameflow_phase(
        self,
        credentials: LockfileCredentials,
    ) -> LeaguePhase | None:
        """Query ``/lol-gameflow/v1/gameflow-phase`` from the LCU API."""
        data = self._lcu_get(credentials, "/lol-gameflow/v1/gameflow-phase")
        if data is None:
            return None
        if isinstance(data, str):
            return LeaguePhase.from_lcu(data)
        return LeaguePhase.UNKNOWN

    def get_lobby_queue_id(
        self,
        credentials: LockfileCredentials,
    ) -> int | None:
        """Query ``/lol-lobby/v2/lobby`` to obtain the active queue identifier."""
        data = self._lcu_get(credentials, "/lol-lobby/v2/lobby")
        if not isinstance(data, dict):
            return None
        game_config = data.get("gameConfig")
        if not isinstance(game_config, dict):
            return None
        queue_id = game_config.get("queueId")
        return queue_id if isinstance(queue_id, int) else None

    def get_live_game_stats(self) -> LiveGameStats | None:
        """Query Riot's Live Client Data ``/liveclientdata/gamestats`` API."""
        url = (
            f"{self._settings.live_client_url.rstrip('/')}" "/liveclientdata/gamestats"
        )
        try:
            response = self._http_client.get(url)
        except httpx.HTTPError:
            return None

        if response.status_code != 200:
            return None

        try:
            payload = response.json()
        except ValueError:
            return None

        if not isinstance(payload, dict):
            return None

        return LiveGameStats(
            game_mode=str(payload.get("gameMode", "")),
            game_time=float(payload.get("gameTime", 0.0)),
            map_name=str(payload.get("mapName", "")),
            map_number=int(payload.get("mapNumber", 0)),
            map_terrain=str(payload.get("mapTerrain", "")),
        )

    def get_all_game_data(self) -> dict[str, Any] | None:
        """Query Riot's Live Client Data ``/liveclientdata/allgamedata`` API."""
        url = (
            f"{self._settings.live_client_url.rstrip('/')}"
            "/liveclientdata/allgamedata"
        )
        try:
            response = self._http_client.get(url)
        except httpx.HTTPError:
            return None

        if response.status_code != 200:
            return None

        try:
            payload = response.json()
        except ValueError:
            return None

        return payload if isinstance(payload, dict) else None

    def get_champ_select_session(self) -> dict[str, Any] | None:
        """Query LCU ``/lol-champ-select/v1/session`` during Champion Select."""
        creds = self._ensure_credentials()
        if creds is None:
            return None
        data = self._lcu_get(creds, "/lol-champ-select/v1/session")
        return data if isinstance(data, dict) else None

    def get_champion_summary(self) -> dict[int, str]:
        """Fetch and cache the local LCU champion ID -> name catalog."""
        if self._champion_summary is not None:
            return dict(self._champion_summary)
        creds = self._ensure_credentials()
        if creds is None:
            return {}
        data = self._lcu_get(
            creds,
            "/lol-game-data/assets/v1/champion-summary.json",
        )
        if not isinstance(data, list):
            return {}
        mapping: dict[int, str] = {}
        for item in data:
            if not isinstance(item, dict):
                continue
            try:
                champ_id = int(item.get("id", 0))
            except (TypeError, ValueError):
                continue
            name = str(item.get("name", "")).strip()
            if champ_id > 0 and name:
                mapping[champ_id] = name
        if mapping:
            self._champion_summary = mapping
        return dict(mapping)

    def apply_rune_page(
        self,
        name: str,
        primary_style_id: int,
        sub_style_id: int,
        selected_perk_ids: list[int],
    ) -> bool:
        """Create/replace an editable LCU rune page and select it as current."""
        creds = self._ensure_credentials()
        if creds is None:
            return False

        pages = self._lcu_get(creds, "/lol-perks/v1/pages")
        editable_pages: list[dict[str, Any]] = [
            page
            for page in (pages if isinstance(pages, list) else [])
            if isinstance(page, dict)
            and page.get("isEditable")
            and page.get("isDeletable")
        ]

        # Clean up any previous page created by LOL AI Coach first
        for page in editable_pages:
            if str(page.get("name", "")).startswith("LOL AI Coach"):
                self._lcu_request(
                    creds,
                    "DELETE",
                    f"/lol-perks/v1/pages/{page['id']}",
                )

        body = {
            "name": name,
            "primaryStyleId": primary_style_id,
            "subStyleId": sub_style_id,
            "selectedPerkIds": list(selected_perk_ids),
            "current": True,
        }
        status, created = self._lcu_request(
            creds,
            "POST",
            "/lol-perks/v1/pages",
            json_body=body,
        )

        # If rune page slots are full, replace the currently active editable page
        if status not in (200, 201) and editable_pages:
            target_page = next(
                (p for p in editable_pages if p.get("current")),
                editable_pages[-1],
            )
            self._lcu_request(
                creds,
                "DELETE",
                f"/lol-perks/v1/pages/{target_page['id']}",
            )
            status, created = self._lcu_request(
                creds,
                "POST",
                "/lol-perks/v1/pages",
                json_body=body,
            )

        if status not in (200, 201) or not isinstance(created, dict):
            self._logger.warning(
                "LCU rejected automatic rune page '%s' (HTTP %s).",
                name,
                status,
            )
            return False

        page_id = created.get("id")
        if page_id is not None:
            self._lcu_request(
                creds,
                "PUT",
                "/lol-perks/v1/currentpage",
                json_body=page_id,
            )
        return True

    def _ensure_credentials(self) -> LockfileCredentials | None:
        """Return cached or freshly discovered LCU credentials."""
        if self._credentials is not None:
            return self._credentials
        self._credentials = self.discover_credentials()
        return self._credentials

    def is_game_process_running(self) -> bool:
        """Return whether the League game executable process is running."""
        for proc in psutil.process_iter(["name"]):
            try:
                name = (proc.info.get("name") or "").lower()
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
            if name in self._GAME_PROCESS_NAMES:
                return True
        return False

    def get_status(self) -> LeagueStatusSnapshot:
        """Determine the unified League client and match status snapshot."""
        credentials = self._credentials or self.discover_credentials()
        lcu_phase: LeaguePhase | None = None

        if credentials is not None:
            lcu_phase = self.get_gameflow_phase(credentials)
            if lcu_phase is None:
                # Cached credentials may be stale after a client restart.
                self._credentials = None
                refreshed = self.discover_credentials()
                if refreshed is not None and refreshed != credentials:
                    credentials = refreshed
                    lcu_phase = self.get_gameflow_phase(credentials)

            if lcu_phase is not None:
                self._credentials = credentials

        if lcu_phase is None:
            # Handle Riot's "Close client during game" mode via Live Client API.
            live_stats = self.get_live_game_stats()
            if live_stats is not None:
                return LeagueStatusSnapshot(
                    client_running=False,
                    phase=LeaguePhase.IN_PROGRESS,
                    in_game=True,
                    live_stats=live_stats,
                    source="live_client",
                )

            if self.is_game_process_running():
                return LeagueStatusSnapshot(
                    client_running=False,
                    phase=LeaguePhase.LOADING,
                    in_game=False,
                    source="process",
                )

            return LeagueStatusSnapshot(
                client_running=False,
                phase=LeaguePhase.DISCONNECTED,
                in_game=False,
                source="none",
            )

        queue_id: int | None = None
        if credentials is not None and lcu_phase in (
            LeaguePhase.LOBBY,
            LeaguePhase.MATCHMAKING,
            LeaguePhase.READY_CHECK,
        ):
            queue_id = self.get_lobby_queue_id(credentials)

        if lcu_phase == LeaguePhase.IN_PROGRESS:
            live_stats = self.get_live_game_stats()
            if live_stats is not None:
                return LeagueStatusSnapshot(
                    client_running=True,
                    phase=LeaguePhase.IN_PROGRESS,
                    in_game=True,
                    live_stats=live_stats,
                    queue_id=queue_id,
                    source="lcu+live_client",
                )
            # LCU frequently reports InProgress before the loading screen ends.
            return LeagueStatusSnapshot(
                client_running=True,
                phase=LeaguePhase.LOADING,
                in_game=False,
                queue_id=queue_id,
                source="lcu",
            )

        if lcu_phase in (LeaguePhase.GAME_START, LeaguePhase.RECONNECT):
            live_stats = self.get_live_game_stats()
            if live_stats is not None:
                return LeagueStatusSnapshot(
                    client_running=True,
                    phase=LeaguePhase.IN_PROGRESS,
                    in_game=True,
                    live_stats=live_stats,
                    queue_id=queue_id,
                    source="lcu+live_client",
                )
            return LeagueStatusSnapshot(
                client_running=True,
                phase=LeaguePhase.LOADING,
                in_game=False,
                queue_id=queue_id,
                source="lcu",
            )

        return LeagueStatusSnapshot(
            client_running=True,
            phase=lcu_phase,
            in_game=False,
            queue_id=queue_id,
            source="lcu",
        )

    def _lcu_get(
        self,
        credentials: LockfileCredentials,
        endpoint: str,
    ) -> Any:
        """Send an authenticated GET request to the LCU API."""
        status, data = self._lcu_request(credentials, "GET", endpoint)
        return data if status == 200 else None

    def _lcu_request(
        self,
        credentials: LockfileCredentials,
        method: str,
        endpoint: str,
        json_body: Any = None,
    ) -> tuple[int, Any]:
        """Send an authenticated HTTP request to the local LCU API."""
        url = f"{credentials.base_url}{endpoint}"
        try:
            response = self._http_client.request(
                method=method,
                url=url,
                auth=("riot", credentials.password),
                json=json_body,
            )
        except httpx.HTTPError as exc:
            self._logger.debug("LCU %s %s failed: %s", method, endpoint, exc)
            return 0, None

        if response.status_code not in (200, 201, 204):
            self._logger.debug(
                "LCU %s %s returned status %s.",
                method,
                endpoint,
                response.status_code,
            )
            return response.status_code, None

        if response.status_code == 204 or not response.content:
            return response.status_code, None

        try:
            return response.status_code, response.json()
        except ValueError:
            self._logger.debug("Invalid JSON returned by LCU %s %s.", method, endpoint)
            return response.status_code, None

    def _discover_from_processes(self) -> LockfileCredentials | None:
        """Inspect running League processes for LCU auth arguments or lockfile."""
        for proc in psutil.process_iter(["pid", "name", "cmdline", "exe"]):
            try:
                name = (proc.info.get("name") or "").lower()
                if name not in self._LCU_PROCESS_NAMES:
                    continue

                cmdline = proc.info.get("cmdline") or []
                if cmdline:
                    creds = LockfileParser.parse_cmdline(
                        cmdline=cmdline,
                        pid=int(proc.info.get("pid") or 0),
                        process_name=proc.info.get("name") or "LeagueClientUx.exe",
                    )
                    if creds is not None:
                        return creds

                exe_path = proc.info.get("exe")
                if exe_path:
                    lockfile = Path(exe_path).parent / "lockfile"
                    creds = self._read_lockfile(lockfile)
                    if creds is not None:
                        return creds
            except (psutil.NoSuchProcess, psutil.AccessDenied, OSError):
                continue

        return None

    def _read_lockfile(self, path: Path) -> LockfileCredentials | None:
        """Read and parse an LCU lockfile if present and readable."""
        if not path.is_file():
            return None
        try:
            content = path.read_text(encoding="utf-8")
        except OSError as exc:
            self._logger.debug("Unable to read lockfile %s: %s", path, exc)
            return None
        return LockfileParser.parse_lockfile_content(content)
