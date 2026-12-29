"""Latency benchmark validating the <300 ms coaching pipeline budget."""

from __future__ import annotations

import logging
import sys
from pathlib import Path
from typing import Any

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.capture.models import Rect  # noqa: E402
from backend.capture.regions import RegionCalculator  # noqa: E402
from backend.coach.coach_engine import CoachEngine  # noqa: E402
from backend.config.settings import CoachSettings  # noqa: E402
from backend.league.game_state import GameStateBuilder  # noqa: E402
from backend.memory.game_memory import GameMemory  # noqa: E402
from backend.rules.rule_engine import RuleEngine  # noqa: E402
from backend.services.event_bus import EventBus, EventType  # noqa: E402
from backend.utils.performance import CycleProfiler  # noqa: E402
from backend.vision.vision_provider import (  # noqa: E402
    MinimapObservation,
    VisionAnalysis,
    VisionThreatLevel,
)


def _sample_payload() -> dict[str, Any]:
    return {
        "activePlayer": {
            "abilities": {
                "Q": {"abilityLevel": 5, "displayName": "Q"},
                "R": {"abilityLevel": 2, "displayName": "R"},
            },
            "championStats": {
                "abilityHaste": 20.0,
                "currentHealth": 320.0,
                "maxHealth": 1400.0,
            },
            "currentGold": 1850.0,
            "level": 11,
            "riotId": "Bench#LAS",
            "riotIdGameName": "Bench",
        },
        "allPlayers": [
            {
                "championName": "Ahri",
                "team": "ORDER",
                "position": "MIDDLE",
                "level": 11,
                "isDead": False,
                "riotId": "Bench#LAS",
                "riotIdGameName": "Bench",
                "scores": {"kills": 4, "deaths": 1, "assists": 5, "creepScore": 130},
                "items": [{"itemID": 2055, "displayName": "Control Ward", "slot": 4}],
                "summonerSpells": {},
            },
            {
                "championName": "Syndra",
                "team": "CHAOS",
                "position": "MIDDLE",
                "level": 10,
                "isDead": True,
                "riotId": "Enemy#LAS",
                "riotIdGameName": "Enemy",
                "scores": {"kills": 1, "deaths": 4, "assists": 2, "creepScore": 100},
                "items": [],
                "summonerSpells": {},
            },
        ],
        "events": {"Events": []},
        "gameData": {"gameMode": "CLASSIC", "gameTime": 920.0, "mapNumber": 11},
    }


def run_benchmark(iterations: int = 200, budget_ms: float = 300.0) -> CycleProfiler:
    """Measure end-to-end deterministic coaching cycle latency."""
    profiler = CycleProfiler(window_size=iterations)
    builder = GameStateBuilder()
    regions = RegionCalculator()
    memory = GameMemory()
    rules = RuleEngine()
    coach = CoachEngine(
        rule_engine=rules,
        memory=memory,
        settings=CoachSettings(repeat_seconds=0, min_advice_interval=0.0),
    )
    bus = EventBus()
    bus.subscribe(EventType.ADVICE_READY, lambda _event: None)

    raw_payload = _sample_payload()
    client_rect = Rect(left=0, top=0, width=1920, height=1080)
    vision = VisionAnalysis(
        summary="Enemies missing near mid.",
        threat_level=VisionThreatLevel.HIGH,
        minimap=MinimapObservation(
            visible_enemies=2,
            missing_enemies=3,
            enemy_jungler_side="top",
            wave_state="pushing",
        ),
        confidence=0.85,
    )

    for _ in range(iterations):
        memory.reset()
        with profiler.measure("total_cycle"):
            with profiler.measure("gamestate_build"):
                state = builder.build(raw_payload)
            with profiler.measure("regions_resolve"):
                regions.build_active_regions(client_rect)
            with profiler.measure("coach_decide"):
                advice = coach.decide(state, vision)
            with profiler.measure("event_dispatch"):
                bus.emit(EventType.ADVICE_READY, payload={"advice": advice})

    return profiler


def main() -> int:
    """Execute benchmark and log formatted latency metrics."""
    logging.basicConfig(
        level=logging.INFO,
        format="[%(levelname)s] %(message)s",
    )
    logger = logging.getLogger("benchmark")
    profiler = run_benchmark(iterations=200, budget_ms=300.0)

    logger.info("LOL AI Coach Pipeline Benchmark (200 iterations, budget <300ms):")
    for stage, metrics in profiler.report().items():
        logger.info(
            "  %-16s | avg=%6.3f ms | p95=%6.3f ms | max=%6.3f ms",
            stage,
            metrics.avg_ms,
            metrics.p95_ms,
            metrics.max_ms,
        )

    ok = profiler.within_budget(300.0)
    logger.info("Budget status (<300 ms): %s", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
