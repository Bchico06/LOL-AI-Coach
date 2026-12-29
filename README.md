# LOL AI Coach v1.0.0

Coach de IA para **League of Legends** diseñado para ejecutarse **100% en local** (sin APIs externas pagas), con arquitectura modular, desacoplada por eventos y orientada a baja latencia.

## Características (v1.0.0 — Sprints 1–15)

- **Infraestructura Core (`Sprint 1`)**: configuración YAML + Pydantic, logging a consola y archivo, `EventBus` thread-safe, `StateMachine` dirigida por eventos, `ApplicationContext`, `BackgroundService` sin deriva y `Application` desacoplado.
- **Detección de League, Draft y Runas Automáticas (`Sprint 2+`)**: integración LCU (detección automática por proceso `LeagueClientUx.exe` o `lockfile`) + Live Client Data API (`127.0.0.1:2999`) + `ChampSelectService` (recomendación de picks según rol/composición y aplicación automática de página de runas verificadas 2026 vía `/lol-perks/v1/pages`).
- **Window Service (`Sprint 3`)**: backend Win32 DPI-aware (`HWND`, área cliente, posición, monitor, `fullscreen`, `borderless`, `windowed`, `minimized`, `foreground`) con caché TTL de nombres de proceso.
- **Capture Service (`Sprint 4`)**: captura atómica por `mss` solo en `IN_GAME` a FPS configurable, regiones independientes de resolución (`FULL`, `MINIMAP`, `HUD`, `SCOREBOARD`, `CUSTOM`) y guardado opcional de PNG.
- **Vision (`Sprint 5`)**: interfaz `VisionProvider` -> `QwenProvider` -> `LlamaClient` compatible con `llama.cpp` (`/v1/chat/completions`) y `Ollama` nativo (`/api/chat` con `think: false` y `keep_alive`), prompts tácticos 100% en español conscientes del rol (detección de pings de gank, oportunidades de gank, oleadas, enemigos MIA) y buffer de último frame sin cola atrasada.
- **League Data (`Sprint 6`)**: `GameState` completo y `LeagueDataService` desde `/liveclientdata/allgamedata` (campeón, nivel, oro, CS/min, objetos, hechizos D/F, habilidades Q/W/E/R, ability haste/CDR, KDA, dragones, Barón, heraldos, voidgrubs, torres y timers de respawn).
- **Decision Engine (`Sprint 7`)**: `RuleEngine` determinístico (<1 ms) con 11 reglas tácticas localizadas (`es`/`en`): Dragón, Barón, **Evaluación de ping de gank vs. farmeo** (`GankPingEvaluationRule`), **Pines visuales de Wards en minimapa** (`ward_spots.py`), **Recomendador de ítems/builds en vivo** (`ItemAdvisor` + `ItemBuildRule`), Ganks, Recall, Peligro por baja vida, Rotaciones/MIA, Teamfights y Nivel 6.
- **Coach Engine & Memory (`Sprints 8 & 11`)**: `CoachEngine` fusionando `GameState` + `VisionAnalysis` + `GameMemory` (cooldowns por regla, anti-repetición y bypass para alertas `CRITICAL`), más historial persistido en SQLite (`CoachDatabase`).
- **Piper TTS (`Sprint 9`)**: `VoiceService` con `VoiceQueue` por prioridades, deduplicación, cooldown, escalado de volumen PCM, reproducción asíncrona en Windows y preempción/cancelación inmediata ante alertas críticas.
- **Overlay PySide6 y System Tray (`Sprint 10`)**: overlay transparente, sin bordes, *always-on-top* y *click-through* en subproceso dedicado que no bloquea la aplicación ni roba foco al juego; muestra alertas, indicadores en vivo, estado del coach, resaltado sobre el minimapa e ícono en bandeja del sistema para ocultar overlay, silenciar voz o salir.
- **Optimización y Perfiles (`Sprints 12 & 13`)**: `TTLCache`, `CycleProfiler`, benchmark automatizado (`scripts/benchmark.py`, ciclo completo <1 ms frente al presupuesto de 300 ms), idioma `es`/`en` y perfiles YAML (`balanced`, `performance`, `detailed`).
- **Testing y Packaging (`Sprints 14 & 15`)**: cobertura >80% en `backend/`, spec de PyInstaller (`lol_ai_coach.spec`), script de build (`scripts/build_exe.py`), instalador Windows Inno Setup (`scripts/installer.iss`), `setup.bat`/`run.bat` y `AutoUpdater` contra GitHub Releases.

## Arquitectura

```text
Application
    │
    ├── ApplicationContext (settings, logger, event_bus, state_machine, window_service)
    │
    ├── LeagueWatcher ────────▶ EventBus ──▶ StateMachine
    │                              │
    │                       MATCH_STARTED / MATCH_ENDED
    │                        ┌─────┴─────────────┐
    │                        ▼                   ▼
    ├── LeagueDataService ─▶ GAME_STATE_UPDATED ─┼──▶ CoachService (RuleEngine + GameMemory + SQLite)
    ├── CaptureService ───▶ FRAME_CAPTURED ──────┤          │
    └── VisionService ────▶ VISION_ANALYZED ─────┘     ADVICE_READY
                                                        ┌───┴────┐
                                                        ▼        ▼
                                                  VoiceService  OverlayService
                                                  (Piper TTS)   (PySide6 HUD)
```

## Requisitos e instalación

- Windows 10 / 11 (64-bit) y Python 3.12+ (probado en Python 3.13)
- *(Opcional para IA visual local)* `llama-server` sirviendo Qwen2.5-VL en `http://127.0.0.1:8080`
- *(Opcional para voz local)* binario de Piper y modelo `.onnx` en `models/piper/`

```powershell
# Instalación rápida
.\setup.bat

# O manualmente
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

# Ejecución
.\.venv\Scripts\python.exe main.py
```

## Configuración y perfiles

Editá [config/settings.yaml](config/settings.yaml) o elegí un perfil en `app.profile`:

- `balanced` ([config/profiles/balanced.yaml](config/profiles/balanced.yaml))
- `performance` ([config/profiles/performance.yaml](config/profiles/performance.yaml))
- `detailed` ([config/profiles/detailed.yaml](config/profiles/detailed.yaml))

## Calidad, cobertura, benchmark y packaging

```powershell
# Tests y cobertura (>80%)
.\.venv\Scripts\python.exe -m pytest --cov=backend --cov-report=term-missing -v

# Linter, tipado y formato
.\.venv\Scripts\python.exe -m ruff check backend tests scripts main.py
.\.venv\Scripts\python.exe -m mypy backend tests scripts main.py
.\.venv\Scripts\python.exe -m black --check backend tests scripts main.py

# Benchmark de latencia (<300 ms)
.\.venv\Scripts\python.exe scripts/benchmark.py

# Empaquetado Windows (requiere pip install pyinstaller)
.\.venv\Scripts\python.exe scripts/build_exe.py

# Verificar o instalar modelos locales (Piper TTS + Ollama)
.\.venv\Scripts\python.exe scripts/setup_models.py --check
.\.venv\Scripts\python.exe scripts/setup_models.py --piper
```
