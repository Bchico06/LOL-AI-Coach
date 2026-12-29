"""Tests for live ItemAdvisor and ItemBuildRule recommendations."""

from __future__ import annotations

from backend.domain.advice import AdviceCategory
from backend.league.game_state import (
    ActivePlayerState,
    ChampionStats,
    GameState,
    ItemInfo,
    PlayerState,
)
from backend.memory.game_memory import GameMemory
from backend.rules.base_rule import RuleContext
from backend.rules.item_advisor import ChampionArchetype, ItemAdvisor
from backend.rules.rule_engine import ItemBuildRule


def _build_state(
    *,
    champion: str = "Jax",
    position: str = "JUNGLE",
    gold: float = 1200.0,
    game_time: float = 420.0,
    is_dead: bool = False,
    hp: float = 1000.0,
    max_hp: float = 1000.0,
    ap: float = 0.0,
    ad: float = 95.0,
    owned_item_ids: list[int] | None = None,
    enemy_champs: list[str] | None = None,
) -> GameState:
    items = [
        ItemInfo(item_id=item_id, display_name=f"Item {item_id}", slot=idx)
        for idx, item_id in enumerate(owned_item_ids or [])
    ]
    enemies = [
        PlayerState(
            summoner_name=f"Enemy{idx}",
            champion_name=name,
            team="CHAOS",
        )
        for idx, name in enumerate(enemy_champs or [])
    ]
    return GameState(
        game_mode="CLASSIC",
        game_time=game_time,
        map_number=11,
        active_player=ActivePlayerState(
            summoner_name="Bautaa",
            champion_name=champion,
            team="ORDER",
            position=position,
            current_gold=gold,
            is_dead=is_dead,
            items=items,
            stats=ChampionStats(
                current_health=hp,
                max_health=max_hp,
                ability_power=ap,
                attack_damage=ad,
            ),
        ),
        enemies=enemies,
    )


def test_item_advisor_recommends_jax_core_and_components() -> None:
    """Jax recommends Sheen component early and full Trinity Force when affordable."""
    advisor = ItemAdvisor()

    # 950g -> Sheen component for Trinity Force
    early = _build_state(champion="Jax", gold=950.0, game_time=240.0)
    rec_early = advisor.recommend(early, language="es")
    assert rec_early is not None
    assert "Brillo" in rec_early.item_name
    assert rec_early.is_full_item is False

    # 3400g -> Full Trinity Force
    spike = _build_state(champion="Jax", gold=3450.0, game_time=540.0)
    rec_full = advisor.recommend(spike, language="es")
    assert rec_full is not None
    assert "Trinidad" in rec_full.item_name
    assert rec_full.is_full_item is True
    assert rec_full.suggest_control_ward is True

    # Already owns Trinity (3078) + boots (3047) -> Sundered Sky next
    second = _build_state(
        champion="Jax",
        gold=3200.0,
        game_time=900.0,
        owned_item_ids=[3078, 3047],
    )
    rec_second = advisor.recommend(second, language="en")
    assert rec_second is not None
    assert rec_second.item_name == "Sundered Sky"


def test_item_advisor_adapts_to_enemy_healing_and_ap_comp() -> None:
    """Recommends anti-heal vs healing comps and Mercury's vs heavy AP."""
    advisor = ItemAdvisor()

    healing_state = _build_state(
        champion="Jax",
        gold=900.0,
        game_time=480.0,
        enemy_champs=["Aatrox", "Warwick", "Soraka", "Jinx", "Zed"],
    )
    anti_heal = advisor.recommend(healing_state, language="es")
    assert anti_heal is not None
    assert "Verdugo" in anti_heal.item_name

    ap_heavy_state = _build_state(
        champion="Jax",
        gold=1400.0,
        game_time=480.0,
        owned_item_ids=[3057, 1036],
        enemy_champs=["Ahri", "Syndra", "Evelynn", "Lux", "Jinx"],
    )
    boots = advisor.recommend(ap_heavy_state, language="es")
    assert boots is not None
    assert "Mercurio" in boots.item_name


def test_item_advisor_infers_archetype_for_unlisted_champions() -> None:
    """Fallback archetype handles unlisted AP/ADC/Support champions cleanly."""
    advisor = ItemAdvisor()

    ap_mid = _build_state(
        champion="CustomMage",
        position="MIDDLE",
        ap=120.0,
        ad=60.0,
        gold=2900.0,
    )
    assert advisor.infer_archetype(ap_mid) == ChampionArchetype.AP_MAGE
    rec = advisor.recommend(ap_mid, language="en")
    assert rec is not None
    assert rec.item_name == "Luden's Companion"


def test_item_build_rule_fires_when_dead_or_holding_gold() -> None:
    """ItemBuildRule emits ITEMS advice while dead (>=700g) or rich (>=1100g)."""
    rule = ItemBuildRule()
    memory = GameMemory()

    # Too poor and alive -> no spam
    poor = _build_state(champion="Jax", gold=500.0, is_dead=False)
    assert rule.evaluate(RuleContext(poor, None, memory, "es")) is None

    # Dead with 950g -> suggests buying Sheen before respawning
    dead = _build_state(champion="Jax", gold=950.0, is_dead=True)
    advice = rule.evaluate(RuleContext(dead, None, memory, "es"))
    assert advice is not None
    assert advice.category == AdviceCategory.ITEMS
    assert "Brillo" in advice.message
