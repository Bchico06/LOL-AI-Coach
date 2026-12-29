# LOL AI Coach

Coach de IA para **League of Legends** diseñado para ejecutarse **100% en local**, con arquitectura modular y desacoplada orientada a baja latencia y calidad de producción.

## Características actuales (Sprints 1–6)

- **Infraestructura desacoplada (`Sprint 1`)**
  - Configuración tipada con YAML + Pydantic (`config/settings.yaml`, `backend/config/`).
  - Logging estructurado a consola y archivo (`backend/logging/logger.py`).
  - `EventBus` thread-safe con aislamiento de errores entre suscriptores (`backend/services/event_bus.py`).
  - `StateMachine` global thread-safe dirigida por eventos (`backend/app/state_machine.py`).
  - `ApplicationContext` centralizando dependencias compartidas (`backend/app/application_context.py`).
  - `BackgroundService` con ciclo gestionado, temporización sin deriva y parada inmediata (`backend/services/background_service.py`).
  - Orquestador `Application` (`backend/app/application.py`) con `main.py` minimalista.
- **Detección de League of Legends (`Sprint 2`)**
  - Integración con **League Client API (LCU)** mediante detección automática de argumentos del proceso `LeagueClientUx.exe` o `lockfile` (`backend/league/client_api.py`).
  - Integración con **Live Client Data API** (`https://127.0.0.1:2999/liveclientdata/gamestats`) para distinguir con precisión pantalla de carga vs. partida activa y soportar el modo *"Cerrar cliente durante la partida"*.
  - `LeagueWatcher` emitiendo eventos semánticos (`CLIENT_DETECTED`, `LOBBY_ENTERED`, `QUEUE_STARTED`, `CHAMP_SELECT_STARTED`, `LOADING_STARTED`, `MATCH_STARTED`, `MATCH_ENDED`, `CLIENT_CLOSED`).
- **Servicio de Ventanas (`Sprint 3`)**
  - `WindowService` (`backend/capture/window_detector.py`) con backend Win32 DPI-aware para obtener `HWND`, resolución del área cliente, posición en pantalla, monitor asignado y estado (`fullscreen`, `borderless`, `windowed`, `minimized`, `foreground`), ignorando el launcher del cliente.
- **Servicio de Captura (`Sprint 4`)**
  - `CaptureService` (`backend/capture/capture_manager.py`) basado en `mss` con captura única atómica a FPS configurable (por defecto `1 FPS`) activa únicamente durante partidas (`IN_GAME`).
  - Cálculo de regiones independientes de la resolución (`FULL`, `MINIMAP`, `HUD`, `SCOREBOARD`, `CUSTOM`) en `backend/capture/regions.py`.
  - Guardado opcional de capturas PNG en `logs/screenshots/`.
- **Capa de Visión (`Sprint 5`)**
  - Interfaz desacoplada `VisionProvider` y modelos `VisionAnalysis` / `MinimapObservation` (`backend/vision/vision_provider.py`).
  - Cliente local `LlamaClient` contra `llama.cpp` server OpenAI-compatible con redimensionado y compresión JPEG (`backend/vision/llama_client.py`).
  - `VisionPromptBuilder` (`backend/vision/prompts.py`), parser JSON tolerante a ruido `VisionResponseParser` (`backend/vision/parser.py`), `QwenProvider` (`backend/vision/qwen_provider.py`) y `VisionService` (`backend/vision/vision_service.py`) con buffer de último frame sin acumulación de latencia.
- **Datos de Partida (`Sprint 6`)**
  - `GameState` y `GameStateBuilder` (`backend/league/game_state.py`) poblando desde `/liveclientdata/allgamedata`: campeón, nivel, oro, CS, CS/min, objetos, hechizos, habilidades/cooldowns, KDA, tiempo, dragones, Barón, heraldos, voidgrubs, torres y timers de objetivos.
  - `LeagueDataService` (`backend/league/data_service.py`) publicando `GAME_STATE_UPDATED` solo durante partidas activas.

## Arquitectura

```text
Application
    │
    ├── ApplicationContext (settings, logger, event_bus, state_machine, window_service)
    │
    ├── LeagueWatcher ─────▶ EventBus ──▶ StateMachine
    │                           │
    │                    MATCH_STARTED / MATCH_ENDED
    │                     ┌─────┴────────────┐
    │                     ▼                  ▼
    ├── LeagueDataService ──▶ GAME_STATE_UPDATED ──┐
    ├── CaptureService ────▶ FRAME_CAPTURED ───────┤
    │                                              ▼
    └── VisionService ────────────────────▶ VISION_ANALYZED ──▶ [Rules / Coach -> Voice / Overlay]
```

## Requisitos

- Windows 10 / 11 (64-bit)
- Python 3.12+ (probado con Python 3.13)

## Instalación y ejecución

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

También podés usar los scripts [setup.bat](setup.bat) y [run.bat](run.bat).

## Configuración

Editá [config/settings.yaml](config/settings.yaml) para ajustar:

- `league.poll_interval`, `league.request_timeout`, `league.lockfile_paths`
- `capture.fps`, `capture.capture_only_foreground`, `capture.capture_minimap`, `capture.capture_hud`, `capture.capture_scoreboard`, `capture.save_screenshots`
- `logging.level`, `logging.file`

## Calidad y testing

```powershell
.\.venv\Scripts\python.exe -m pytest -v
.\.venv\Scripts\python.exe -m ruff check backend tests main.py
.\.venv\Scripts\python.exe -m mypy backend tests main.py
.\.venv\Scripts\python.exe -m black --check backend tests main.py
```

## Roadmap

Consultá [ROADMAP.md](ROADMAP.md) y [PROYECT_CONTEXT.md](PROYECT_CONTEXT.md) para el detalle de sprints y decisiones de diseño. Próximo hito: **Sprint 7 - Decision Engine** (`RuleEngine`) y **Sprint 8 - Coach Engine** (`CoachEngine`).
