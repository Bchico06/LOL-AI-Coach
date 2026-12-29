"""Tests for Sprint 7 Decision Engine (Rules) and Sprint 8 Coach Engine."""

from __future__ import annotations

import logging

from backend.app.application_context import ApplicationContext
from backend.coach.coach_engine import CoachEngine
from backend.coach.event_dispatcher import CoachService
from backend.coach.prompt_builder import CoachPromptBuilder
from backend.config.settings import CoachSettings
from backend.database.database import CoachDatabase
from backend.domain.advice import AdviceCategory, AdvicePriority, CoachingAdvice
from backend.league.game_state import (
    ActivePlayerState,
    ChampionStats,
    CooldownState,
    GameState,
    ItemInfo,
    KDAScore,
    ObjectivesState,
    ObjectiveTimers,
    PlayerState,
)
from backend.memory.game_memory import GameMemory
from backend.rules.base_rule import BaseRule, RuleContext
from backend.rules.rule_engine import RuleEngine
from backend.services.event_bus import Event, EventType
from backend.vision.vision_provider import (
    MinimapObservation,
    VisionAnalysis,
    VisionThreatLevel,
)


def _make_state(
    *,
    game_time: float = 600.0,
    hp: float = 1000.0,
    max_hp: float = 1000.0,
    gold: float = 500.0,
    level: int = 6,
    is_dead: bool = False,
    ult_learned: bool = True,
    next_dragon_s: float | None = 180.0,
    dragon_alive: bool = False,
    next_baron_s: float | None = 600.0,
    baron_alive: bool = False,
    dead_enemies: int = 0,
    has_control_ward: bool = False,
    ward_score: float = 10.0,
) -> GameState:
    items = (
        [ItemInfo(item_id=2055, display_name="Control Ward", slot=4)]
        if has_control_ward
        else []
    )
    enemies = [
        PlayerState(
            summoner_name=f"Enemy{i}",
            champion_name="Bot",
            team="CHAOS",
            is_dead=(i < dead_enemies),
        )
        for i in range(5)
    ]
    return GameState(
        game_mode="CLASSIC",
        game_time=game_time,
        map_number=11,
        active_player=ActivePlayerState(
            summoner_name="Bautaa",
            champion_name="Ahri",
            team="ORDER",
            position="MIDDLE",
            level=level,
            is_dead=is_dead,
            current_gold=gold,
            kda=KDAScore(
                kills=3, deaths=1, assists=2, creep_score=80, ward_score=ward_score
            ),
            items=items,
            stats=ChampionStats(current_health=hp, max_health=max_hp),
            cooldowns=CooldownState(ultimate_learned=ult_learned),
        ),
        enemies=enemies,
        objectives=ObjectivesState(
            timers=ObjectiveTimers(
                dragon_alive=dragon_alive,
                next_dragon_in_seconds=next_dragon_s,
                baron_alive=baron_alive,
                next_baron_in_seconds=next_baron_s,
            )
        ),
    )


class _BrokenRule(BaseRule):
    rule_id = "broken_rule"

    def evaluate(self, ctx: RuleContext) -> CoachingAdvice | None:
        raise RuntimeError("rule exploded")


def test_rule_engine_triggers_objectives_recall_danger_and_isolates_errors(
    test_logger: logging.Logger,
) -> None:
    """RuleEngine ranks critical survival/baron above recall and isolates errors."""
    engine = RuleEngine(logger=test_logger)
    engine.register(_BrokenRule())
    memory = GameMemory()

    # Dragon prep + high gold recall
    state = _make_state(gold=1500.0, next_dragon_s=25.0)
    advices = engine.evaluate(state, vision=None, memory=memory, language="es")
    rule_ids = [a.rule_id for a in advices]
    assert "objective_dragon" in rule_ids
    assert "recall_timing" in rule_ids
    assert advices[0].priority >= advices[-1].priority

    # Baron window with 2 dead enemies + low HP danger
    baron_state = _make_state(
        game_time=1400.0,
        hp=200.0,
        max_hp=1000.0,
        gold=1000.0,
        baron_alive=True,
        next_baron_s=0.0,
        dead_enemies=2,
    )
    danger_vision = VisionAnalysis(
        summary="Enemies collapsing mid",
        threat_level=VisionThreatLevel.CRITICAL,
        in_teamfight=True,
        minimap=MinimapObservation(
            visible_enemies=1,
            missing_enemies=3,
            enemy_jungler_side="top",
            wave_state="pushing",
        ),
        confidence=0.9,
    )
    urgent = engine.evaluate(
        baron_state, vision=danger_vision, memory=memory, language="en"
    )
    urgent_ids = {a.rule_id for a in urgent}
    assert "low_health_danger" in urgent_ids
    assert "objective_baron" in urgent_ids
    assert "teamfight_cue" in urgent_ids
    assert "rotation_alert" in urgent_ids
    assert urgent[0].priority == AdvicePriority.CRITICAL


def test_ultimate_spike_dragon_free_and_vision_control_rules() -> None:
    """Delta-based ultimate spike, free dragon hybrid, and control ward rules fire."""
    engine = RuleEngine()
    memory = GameMemory()

    # Transition from level 5 (no R) to level 6 (R learned)
    memory.record_game_state(_make_state(level=5, ult_learned=False, game_time=340.0))
    lvl6_state = _make_state(
        level=6,
        ult_learned=True,
        game_time=520.0,
        dragon_alive=True,
        next_dragon_s=0.0,
        has_control_ward=True,
        ward_score=1.0,
    )
    memory.record_game_state(lvl6_state)
    top_jg_vision = VisionAnalysis(
        minimap=MinimapObservation(enemy_jungler_side="top"),
        confidence=0.85,
    )

    advices = engine.evaluate(lvl6_state, vision=top_jg_vision, memory=memory)
    ids = {a.rule_id for a in advices}
    assert "cooldown_ultimate_spike" in ids
    assert "objective_dragon" in ids
    assert "vision_control" in ids


def test_coach_engine_fuses_vision_and_deduplicates() -> None:
    """CoachEngine fuses vision into rule advice, falls back to vision, and dedups."""
    memory = GameMemory()
    coach = CoachEngine(
        memory=memory,
        prompt_builder=CoachPromptBuilder(),
        settings=CoachSettings(
            repeat_seconds=30,
            min_advice_interval=0.0,
            enable_vision_fusion=True,
        ),
        language="es",
    )

    # Objective rule enriched with enemy jungler side from vision -> hybrid
    state = _make_state(next_dragon_s=40.0)
    vision = VisionAnalysis(
        summary="Enemy jungler seen near top scuttle",
        threat_level=VisionThreatLevel.MEDIUM,
        minimap=MinimapObservation(enemy_jungler_side="top"),
        recommended_focus="Control bot river",
        confidence=0.85,
    )
    first = coach.decide(state, vision)
    assert first is not None
    assert first.category == AdviceCategory.OBJECTIVE
    assert first.source == "hybrid"
    assert "top" in first.message.lower()

    # Objective rule on cooldown -> vision fallback fires next
    second = coach.decide(state, vision)
    assert second is not None
    assert second.source == "vision"

    # Third immediate call: both on cooldown -> None
    assert coach.decide(state, vision) is None


def test_coach_service_emits_advice_ready_and_persists_history(
    app_context: ApplicationContext,
) -> None:
    """CoachService consumes GAME_STATE_UPDATED and emits ADVICE_READY."""
    db = CoachDatabase(":memory:")
    service = CoachService(app_context, database=db)

    emitted: list[Event] = []
    app_context.event_bus.subscribe(EventType.ADVICE_READY, emitted.append)

    app_context.event_bus.emit(EventType.MATCH_STARTED)
    app_context.event_bus.emit(
        EventType.GAME_STATE_UPDATED,
        payload={"game_state": _make_state(gold=2000.0)},
    )

    service.step()

    assert len(emitted) == 1
    advice: CoachingAdvice = emitted[0].payload["advice"]
    assert advice.category in (AdviceCategory.ITEMS, AdviceCategory.RECALL)
    assert service.last_advice is advice
    assert len(db.list_recent_advice()) == 1

    app_context.event_bus.emit(EventType.MATCH_ENDED)
    service.on_stop()
    db.close()


def test_gank_opportunity_rule_fires_for_jungler_from_vision() -> None:
    """GankOpportunityRule emits HIGH GANK advice + minimap alert from vision."""
    engine = RuleEngine()
    memory = GameMemory()
    state = _make_state(gold=400.0, next_dragon_s=200.0)
    state = state.model_copy(
        update={
            "active_player": state.active_player.model_copy(
                update={"champion_name": "Jax", "position": "JUNGLE"}
            )
        }
    )
    vision = VisionAnalysis(
        summary="Top rival empujando sin wards.",
        gank_opportunity="top",
        recommended_action="Gankeá top ahora, el enemigo está muy adelantado.",
        threat_level=VisionThreatLevel.MEDIUM,
        confidence=0.85,
    )

    advices = engine.evaluate(state, vision=vision, memory=memory, language="es")
    ganks = [a for a in advices if a.rule_id == "gank_opportunity"]
    assert len(ganks) == 1
    assert ganks[0].category == AdviceCategory.GANK
    assert ganks[0].minimap_alert is not None
    assert ganks[0].minimap_alert.label == "GANK TOP"
    assert "Gankeá top" in ganks[0].message


def test_gank_ping_evaluation_rule_decides_gank_vs_farm() -> None:
    """GankPingEvaluationRule decides gank vs farm from HP, gold, and target."""
    engine = RuleEngine()
    memory = GameMemory()

    # Healthy jungler pinging top -> worth ganking
    healthy_state = _make_state(
        hp=900.0, max_hp=1000.0, gold=500.0, next_dragon_s=200.0
    )
    ping_vision = VisionAnalysis(
        gank_ping_detected=True,
        pinged_lane="top",
        gank_verdict="gank",
        confidence=0.85,
    )
    advices = engine.evaluate(healthy_state, vision=ping_vision, memory=memory)
    evals = [a for a in advices if a.rule_id == "gank_ping_evaluation"]
    assert len(evals) == 1
    assert "vale la pena gankear top" in evals[0].message.lower()
    assert evals[0].minimap_alert is not None
    assert evals[0].minimap_alert.x_ratio is not None

    # Low HP jungler pinging top -> advise farming/recalling instead
    low_hp_state = _make_state(hp=300.0, max_hp=1000.0, gold=500.0, next_dragon_s=200.0)
    advices_low = engine.evaluate(low_hp_state, vision=ping_vision, memory=memory)
    evals_low = [a for a in advices_low if a.rule_id == "gank_ping_evaluation"]
    assert len(evals_low) == 1
    assert "farmear" in evals_low[0].message.lower()
    assert evals_low[0].minimap_alert is not None
    assert evals_low[0].minimap_alert.label == "FARM"

    # Vision says farm -> advise farming camps
    farm_vision = VisionAnalysis(
        gank_ping_detected=True,
        pinged_lane="mid",
        gank_verdict="farm",
        confidence=0.85,
    )
    advices_farm = engine.evaluate(healthy_state, vision=farm_vision, memory=memory)
    evals_farm = [a for a in advices_farm if a.rule_id == "gank_ping_evaluation"]
    assert len(evals_farm) == 1
    assert "farmeando" in evals_farm[0].message.lower()


def test_vision_control_rule_emits_exact_minimap_ward_spot_coordinates() -> None:
    """VisionControlRule sets normalized x_ratio/y_ratio and ward_spot style."""
    engine = RuleEngine()
    memory = GameMemory()
    state = _make_state(
        game_time=300.0,
        next_dragon_s=45.0,
        has_control_ward=True,
        ward_score=0.0,
    )
    advices = engine.evaluate(state, vision=None, memory=memory, language="es")
    ward_advices = [a for a in advices if a.rule_id == "vision_control"]
    assert len(ward_advices) == 1
    alert = ward_advices[0].minimap_alert
    assert alert is not None
    assert alert.marker_style == "ward_spot"
    assert alert.x_ratio is not None and alert.y_ratio is not None
