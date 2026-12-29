"""Tests for Sprint 11 GameMemory and SQLite CoachDatabase."""

from __future__ import annotations

from pathlib import Path

from backend.database.database import CoachDatabase
from backend.domain.advice import AdviceCategory, AdvicePriority, CoachingAdvice
from backend.league.game_state import ActivePlayerState, GameState
from backend.memory.game_memory import GameMemory


class _MutableClock:
    def __init__(self, start: float = 100.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def _state(level: int, game_time: float = 300.0) -> GameState:
    return GameState(
        game_mode="CLASSIC",
        game_time=game_time,
        active_player=ActivePlayerState(
            summoner_name="Bautaa",
            champion_name="Ahri",
            level=level,
        ),
    )


def _advice(
    rule_id: str = "rule_a",
    message: str = "Recall now",
    priority: AdvicePriority = AdvicePriority.MEDIUM,
    cooldown: float = 30.0,
) -> CoachingAdvice:
    return CoachingAdvice(
        rule_id=rule_id,
        category=AdviceCategory.RECALL,
        priority=priority,
        message=message,
        cooldown_seconds=cooldown,
        game_time=400.0,
    )


def test_game_memory_tracks_states_events_and_cooldowns() -> None:
    """GameMemory enforces rule cooldowns, message dedup, and critical bypass."""
    clock = _MutableClock(100.0)
    memory = GameMemory(clock=clock)

    assert memory.latest_game_state() is None
    assert memory.previous_game_state() is None

    s1 = _state(level=5, game_time=300.0)
    s2 = _state(level=6, game_time=310.0)
    memory.record_game_state(s1)
    memory.record_game_state(s2)

    assert memory.previous_game_state() is s1
    assert memory.latest_game_state() is s2

    memory.record_event("dragon_spawn", {"dragon": "Infernal"}, game_time=300.0)
    assert len(memory.get_recent_events(limit=5)) == 1
    assert memory.get_recent_events(limit=0) == []

    first = _advice(rule_id="recall", message="Recall now", cooldown=30.0)
    assert memory.can_emit(first, global_min_interval=10.0, repeat_window_seconds=20.0)
    memory.record_advice(first)
    assert len(memory.get_recent_advice(limit=5)) == 1
    assert memory.get_recent_advice(limit=0) == []

    # Same rule blocked by cooldown
    assert not memory.can_emit(first, global_min_interval=0.0)

    # Different rule blocked by global interval for non-critical priority
    second = _advice(rule_id="vision", message="Place ward", cooldown=10.0)
    assert not memory.can_emit(second, global_min_interval=10.0)

    # CRITICAL bypasses global interval if rule & message are fresh
    critical = _advice(
        rule_id="danger",
        message="Fall back immediately",
        priority=AdvicePriority.CRITICAL,
        cooldown=10.0,
    )
    assert memory.can_emit(critical, global_min_interval=10.0)

    # Duplicate message blocked even under different rule_id within repeat window
    dup_msg = _advice(rule_id="other_rule", message="  RECALL   now ", cooldown=1.0)
    clock.advance(12.0)
    assert not memory.can_emit(
        dup_msg, global_min_interval=5.0, repeat_window_seconds=20.0
    )

    # After cooldown & repeat window elapse, allowed again
    clock.advance(25.0)
    assert memory.can_emit(first, global_min_interval=5.0, repeat_window_seconds=20.0)

    memory.reset()
    assert memory.latest_game_state() is None
    assert memory.get_recent_advice() == []


def test_coach_database_persists_matches_and_advice(tmp_path: Path) -> None:
    """CoachDatabase stores match sessions and advice rows cleanly in SQLite."""
    db_file = tmp_path / "history.db"
    db = CoachDatabase(db_file)
    try:
        match_id = db.start_match(champion="Ahri", game_mode="CLASSIC")
        assert match_id >= 1

        first = _advice(rule_id="r1", message="First advice")
        second = _advice(rule_id="r2", message="Second advice")
        db.record_advice(first, match_id=match_id)
        db.record_advice(second, match_id=match_id)
        db.end_match(match_id)

        rows = db.list_recent_advice(limit=10)
        assert len(rows) == 2
        assert rows[0]["rule_id"] == "r2"
        assert rows[1]["rule_id"] == "r1"
    finally:
        db.close()
