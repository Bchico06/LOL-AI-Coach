"""Deterministic League of Legends Decision Engine (rules and prioritization)."""

from __future__ import annotations

import logging

from backend.domain.advice import (
    AdviceCategory,
    AdvicePriority,
    CoachingAdvice,
    MinimapAlert,
)
from backend.league.game_state import GameState
from backend.memory.game_memory import GameMemory
from backend.rules.base_rule import BaseRule, RuleContext
from backend.rules.item_advisor import ItemAdvisor
from backend.rules.ward_spots import (
    LANE_MINIMAP_COORDS,
    WARD_SPOTS,
    pick_recommended_ward_spot,
)
from backend.vision.vision_provider import VisionAnalysis, VisionThreatLevel


class DragonObjectiveRule(BaseRule):
    """Generates preparation and opportunity alerts around Dragon timers."""

    rule_id = "objective_dragon"
    category = AdviceCategory.OBJECTIVE
    priority = AdvicePriority.HIGH
    cooldown_seconds = 45.0

    def evaluate(self, ctx: RuleContext) -> CoachingAdvice | None:
        timers = ctx.game_state.objectives.timers
        remaining = timers.next_dragon_in_seconds
        if remaining is None:
            return None

        if (
            timers.dragon_alive
            and ctx.vision is not None
            and ctx.vision.minimap.enemy_jungler_side == "top"
            and not ctx.game_state.active_player.is_dead
        ):
            msg = self.localize(
                ctx.language,
                "El jungla enemigo se vio en top y el Dragón está vivo. "
                "Buscá prioridad en bot para hacerlo.",
                "Enemy jungler spotted top while Dragon is up. "
                "Look for bot priority to secure Dragon.",
            )
            short = self.localize(
                ctx.language,
                "Dragón libre (jungla enemigo en top)",
                "Free Dragon window (enemy JG top)",
            )
            return CoachingAdvice(
                rule_id=self.rule_id,
                category=self.category,
                priority=AdvicePriority.HIGH,
                message=msg,
                short_text=short,
                source="hybrid",
                cooldown_seconds=self.cooldown_seconds,
                minimap_alert=MinimapAlert(
                    label="WARD DRAGON",
                    color="#f59e0b",
                    x_ratio=WARD_SPOTS["dragon_river"].x_ratio,
                    y_ratio=WARD_SPOTS["dragon_river"].y_ratio,
                    marker_style="ward_spot",
                ),
                game_time=ctx.game_state.game_time,
            )

        if 15.0 <= remaining <= 60.0:
            secs = int(round(remaining))
            msg = self.localize(
                ctx.language,
                f"Dragón sale en {secs} segundos. Empujá oleada, comprá y "
                "posicioná visión en río bot.",
                f"Dragon spawns in {secs} seconds. Shove wave, reset, and "
                "set up bot river vision.",
            )
            short = self.localize(
                ctx.language,
                f"Dragón en {secs}s — prepará visión",
                f"Dragon in {secs}s — set vision",
            )
            return CoachingAdvice(
                rule_id=self.rule_id,
                category=self.category,
                priority=(
                    AdvicePriority.HIGH if remaining <= 30.0 else AdvicePriority.MEDIUM
                ),
                message=msg,
                short_text=short,
                source="rules",
                cooldown_seconds=self.cooldown_seconds,
                minimap_alert=MinimapAlert(
                    label="WARD DRAGON",
                    color="#f59e0b",
                    x_ratio=WARD_SPOTS["dragon_river"].x_ratio,
                    y_ratio=WARD_SPOTS["dragon_river"].y_ratio,
                    marker_style="ward_spot",
                ),
                game_time=ctx.game_state.game_time,
            )

        return None


class BaronObjectiveRule(BaseRule):
    """Generates preparation and power-play alerts around Baron Nashor."""

    rule_id = "objective_baron"
    category = AdviceCategory.OBJECTIVE
    priority = AdvicePriority.CRITICAL
    cooldown_seconds = 50.0

    def evaluate(self, ctx: RuleContext) -> CoachingAdvice | None:
        timers = ctx.game_state.objectives.timers
        remaining = timers.next_baron_in_seconds
        if remaining is None:
            return None

        dead_enemies = sum(1 for enemy in ctx.game_state.enemies if enemy.is_dead)
        if (
            timers.baron_alive
            and dead_enemies >= 2
            and not ctx.game_state.active_player.is_dead
        ):
            msg = self.localize(
                ctx.language,
                f"Hay {dead_enemies} enemigos muertos y Barón está vivo. "
                "Evaluá forzar Barón o presionar inhibidor.",
                f"{dead_enemies} enemies are dead while Baron is alive. "
                "Consider forcing Baron or pushing an inhibitor.",
            )
            short = self.localize(
                ctx.language,
                f"Ventana de Barón ({dead_enemies} enemigos muertos)",
                f"Baron window ({dead_enemies} enemies down)",
            )
            return CoachingAdvice(
                rule_id=self.rule_id,
                category=self.category,
                priority=AdvicePriority.CRITICAL,
                message=msg,
                short_text=short,
                source="rules",
                cooldown_seconds=self.cooldown_seconds,
                minimap_alert=MinimapAlert(
                    label="WARD BARON",
                    color="#a855f7",
                    x_ratio=WARD_SPOTS["baron_river"].x_ratio,
                    y_ratio=WARD_SPOTS["baron_river"].y_ratio,
                    marker_style="ward_spot",
                ),
                game_time=ctx.game_state.game_time,
            )

        if 15.0 <= remaining <= 60.0:
            secs = int(round(remaining))
            msg = self.localize(
                ctx.language,
                f"Barón sale en {secs} segundos. Asegurá visión en río top y "
                "evitá morir antes del objetivo.",
                f"Baron spawns in {secs} seconds. Secure top river vision and "
                "avoid getting picked before it spawns.",
            )
            short = self.localize(
                ctx.language,
                f"Barón en {secs}s — asegurá visión",
                f"Baron in {secs}s — secure vision",
            )
            return CoachingAdvice(
                rule_id=self.rule_id,
                category=self.category,
                priority=AdvicePriority.HIGH,
                message=msg,
                short_text=short,
                source="rules",
                cooldown_seconds=self.cooldown_seconds,
                minimap_alert=MinimapAlert(
                    label="WARD BARON",
                    color="#a855f7",
                    x_ratio=WARD_SPOTS["baron_river"].x_ratio,
                    y_ratio=WARD_SPOTS["baron_river"].y_ratio,
                    marker_style="ward_spot",
                ),
                game_time=ctx.game_state.game_time,
            )

        return None


class RecallTimingRule(BaseRule):
    """Recommends resetting when unspent gold or low health creates risk."""

    rule_id = "recall_timing"
    category = AdviceCategory.RECALL
    priority = AdvicePriority.MEDIUM
    cooldown_seconds = 60.0

    def evaluate(self, ctx: RuleContext) -> CoachingAdvice | None:
        player = ctx.game_state.active_player
        if player.is_dead:
            return None

        gold = player.current_gold
        hp_pct = player.stats.health_percent
        gold_threshold = 1300.0 if ctx.game_state.game_time < 840.0 else 1800.0

        if hp_pct > 0 and hp_pct <= 30.0 and gold >= 900.0:
            msg = self.localize(
                ctx.language,
                f"Estás bajo de vida ({int(hp_pct)}%) con {int(gold)} de oro. "
                "Buscá un recall seguro para gastar antes de pelear.",
                f"You are low HP ({int(hp_pct)}%) with {int(gold)} gold. "
                "Look for a safe recall to spend before fighting.",
            )
            short = self.localize(
                ctx.language,
                f"Recall seguro ({int(hp_pct)}% HP, {int(gold)}g)",
                f"Safe recall ({int(hp_pct)}% HP, {int(gold)}g)",
            )
            return CoachingAdvice(
                rule_id=self.rule_id,
                category=self.category,
                priority=AdvicePriority.HIGH,
                message=msg,
                short_text=short,
                source="rules",
                cooldown_seconds=self.cooldown_seconds,
                game_time=ctx.game_state.game_time,
            )

        if gold >= gold_threshold:
            msg = self.localize(
                ctx.language,
                f"Tenés {int(gold)} de oro sin gastar. Empujá la próxima "
                "oleada y hacé recall para aprovechar tu pico de poder.",
                f"You are sitting on {int(gold)} unspent gold. Shove the next "
                "wave and recall for your item spike.",
            )
            short = self.localize(
                ctx.language,
                f"Gastar oro ({int(gold)}g) — buscá recall",
                f"Spend {int(gold)}g — look for recall",
            )
            return CoachingAdvice(
                rule_id=self.rule_id,
                category=self.category,
                priority=AdvicePriority.MEDIUM,
                message=msg,
                short_text=short,
                source="rules",
                cooldown_seconds=self.cooldown_seconds,
                game_time=ctx.game_state.game_time,
            )

        return None


class LowHealthDangerRule(BaseRule):
    """Warns when low HP overlaps with missing enemies or high visual threat."""

    rule_id = "low_health_danger"
    category = AdviceCategory.SURVIVAL
    priority = AdvicePriority.CRITICAL
    cooldown_seconds = 30.0

    def evaluate(self, ctx: RuleContext) -> CoachingAdvice | None:
        player = ctx.game_state.active_player
        hp_pct = player.stats.health_percent
        if player.is_dead or hp_pct <= 0 or hp_pct > 25.0:
            return None

        vision = ctx.vision
        high_risk = vision is not None and (
            vision.threat_level in (VisionThreatLevel.HIGH, VisionThreatLevel.CRITICAL)
            or vision.minimap.missing_enemies >= 2
        )
        if not high_risk:
            return None

        msg = self.localize(
            ctx.language,
            f"Peligro: vida crítica ({int(hp_pct)}%) y enemigos sin visión. "
            "Retrocedé a torre o hacé recall inmediato.",
            f"Danger: critical HP ({int(hp_pct)}%) with enemies missing. "
            "Fall back under turret or recall immediately.",
        )
        short = self.localize(
            ctx.language,
            f"¡Peligro! {int(hp_pct)}% HP — retrocedé",
            f"Danger! {int(hp_pct)}% HP — fall back",
        )
        return CoachingAdvice(
            rule_id=self.rule_id,
            category=self.category,
            priority=AdvicePriority.CRITICAL,
            message=msg,
            short_text=short,
            source="hybrid",
            cooldown_seconds=self.cooldown_seconds,
            minimap_alert=MinimapAlert(label="DANGER", color="#ef4444"),
            game_time=ctx.game_state.game_time,
        )


class RotationOpportunityRule(BaseRule):
    """Detects missing-enemy gank threats or roam windows from minimap vision."""

    rule_id = "rotation_alert"
    category = AdviceCategory.ROTATION
    priority = AdvicePriority.HIGH
    cooldown_seconds = 35.0

    def evaluate(self, ctx: RuleContext) -> CoachingAdvice | None:
        if ctx.vision is None or ctx.game_state.active_player.is_dead:
            return None

        missing = ctx.vision.minimap.missing_enemies
        wave_state = ctx.vision.minimap.wave_state
        if missing >= 3 and wave_state == "pushing":
            msg = self.localize(
                ctx.language,
                f"Hay {missing} enemigos desaparecidos del minimapa mientras "
                "estás empujando. Respetá posible gank o rotación.",
                f"{missing} enemies are missing from the minimap while you "
                "are pushing. Respect a collapse or gank.",
            )
            short = self.localize(
                ctx.language,
                f"Cuidado: {missing} enemigos MIA",
                f"Watch out: {missing} enemies MIA",
            )
            return CoachingAdvice(
                rule_id=self.rule_id,
                category=self.category,
                priority=AdvicePriority.HIGH,
                message=msg,
                short_text=short,
                source="hybrid",
                cooldown_seconds=self.cooldown_seconds,
                minimap_alert=MinimapAlert(label="MIA", color="#ef4444"),
                game_time=ctx.game_state.game_time,
            )

        return None


class TeamfightRule(BaseRule):
    """Provides concise positioning cue when Vision detects an active teamfight."""

    rule_id = "teamfight_cue"
    category = AdviceCategory.TEAMFIGHT
    priority = AdvicePriority.HIGH
    cooldown_seconds = 25.0

    def evaluate(self, ctx: RuleContext) -> CoachingAdvice | None:
        if (
            ctx.vision is None
            or not ctx.vision.in_teamfight
            or ctx.game_state.active_player.is_dead
        ):
            return None

        has_ult = ctx.game_state.active_player.cooldowns.ultimate_learned
        if has_ult:
            msg = self.localize(
                ctx.language,
                "Teamfight activa: cuidá tu posicionamiento y buscá valor "
                "con tu definitiva sobre objetivos prioritarios.",
                "Teamfight active: watch your positioning and look for high "
                "value with your ultimate on priority targets.",
            )
        else:
            msg = self.localize(
                ctx.language,
                "Pelea en curso: jugá alrededor de tus cooldowns básicos y "
                "evitá sobreextenderte.",
                "Fight underway: play around your basic cooldowns and avoid "
                "overextending.",
            )

        short = self.localize(
            ctx.language,
            "Teamfight — cuidá posicionamiento",
            "Teamfight — watch positioning",
        )
        return CoachingAdvice(
            rule_id=self.rule_id,
            category=self.category,
            priority=AdvicePriority.HIGH,
            message=msg,
            short_text=short,
            source="hybrid",
            cooldown_seconds=self.cooldown_seconds,
            game_time=ctx.game_state.game_time,
        )


class UltimatePowerSpikeRule(BaseRule):
    """Alerts when the player unlocks level-6 ultimate for the first time."""

    rule_id = "cooldown_ultimate_spike"
    category = AdviceCategory.COOLDOWN
    priority = AdvicePriority.MEDIUM
    cooldown_seconds = 600.0

    def evaluate(self, ctx: RuleContext) -> CoachingAdvice | None:
        prev = ctx.memory.previous_game_state()
        if prev is None:
            return None

        had_ult = prev.active_player.cooldowns.ultimate_learned
        has_ult = ctx.game_state.active_player.cooldowns.ultimate_learned
        if not had_ult and has_ult:
            msg = self.localize(
                ctx.language,
                "¡Nivel 6 y definitiva desbloqueada! Buscá una ventana de "
                "intercambio o rotación para aprovechar tu pico de poder.",
                "Level 6 ultimate unlocked! Look for an all-in window or "
                "roam to press your power spike.",
            )
            short = self.localize(
                ctx.language,
                "Definitiva desbloqueada (Nivel 6)",
                "Ultimate unlocked (Level 6)",
            )
            return CoachingAdvice(
                rule_id=self.rule_id,
                category=self.category,
                priority=AdvicePriority.MEDIUM,
                message=msg,
                short_text=short,
                source="rules",
                cooldown_seconds=self.cooldown_seconds,
                game_time=ctx.game_state.game_time,
            )

        return None


class VisionControlRule(BaseRule):
    """Guides ward placement with exact minimap pin markers."""

    rule_id = "vision_control"
    category = AdviceCategory.VISION
    priority = AdvicePriority.MEDIUM
    cooldown_seconds = 110.0

    def evaluate(self, ctx: RuleContext) -> CoachingAdvice | None:
        if ctx.game_state.game_time < 240.0 or ctx.game_state.active_player.is_dead:
            return None

        player = ctx.game_state.active_player
        has_control_ward = any(item.item_id == 2055 for item in player.items)
        expected_min_wards = ctx.game_state.game_time / 140.0
        low_wards_visible = (
            ctx.vision is not None and ctx.vision.minimap.wards_visible == 0
        )

        if not (
            has_control_ward
            or (player.kda.ward_score < expected_min_wards and low_wards_visible)
        ):
            return None

        spot = pick_recommended_ward_spot(ctx.game_state)
        spot_label = spot.label(ctx.language)

        if has_control_ward:
            msg = self.localize(
                ctx.language,
                f"Llevás un Centinela de Control. Colocalo en {spot_label} "
                "para asegurar visión clave.",
                f"You are carrying a Control Ward. Place it in {spot_label} "
                "for key vision control.",
            )
            short = self.localize(
                ctx.language,
                f"Poné Ward en {spot_label}",
                f"Ward {spot_label}",
            )
        else:
            msg = self.localize(
                ctx.language,
                f"Falta visión en el mapa. Poné un ward en {spot_label}.",
                f"Map vision is low. Drop a ward in {spot_label}.",
            )
            short = self.localize(
                ctx.language,
                f"Ward recomendado: {spot_label}",
                f"Ward spot: {spot_label}",
            )

        return CoachingAdvice(
            rule_id=self.rule_id,
            category=self.category,
            priority=AdvicePriority.MEDIUM if has_control_ward else AdvicePriority.LOW,
            message=msg,
            short_text=short,
            source="rules",
            cooldown_seconds=self.cooldown_seconds,
            minimap_alert=MinimapAlert(
                label="WARD",
                color="#38bdf8",
                duration_seconds=8.0,
                x_ratio=spot.x_ratio,
                y_ratio=spot.y_ratio,
                marker_style="ward_spot",
            ),
            game_time=ctx.game_state.game_time,
        )


class GankPingEvaluationRule(BaseRule):
    """Evaluates ally gank pings (gank vs. farm) using Vision + GameState."""

    rule_id = "gank_ping_evaluation"
    category = AdviceCategory.GANK
    priority = AdvicePriority.HIGH
    cooldown_seconds = 20.0

    _LANE_POSITIONS: dict[str, set[str]] = {
        "top": {"TOP"},
        "mid": {"MIDDLE"},
        "bot": {"BOTTOM", "UTILITY"},
    }

    def evaluate(self, ctx: RuleContext) -> CoachingAdvice | None:
        if ctx.vision is None or ctx.game_state.active_player.is_dead:
            return None

        if not ctx.vision.gank_ping_detected:
            return None

        lane = ctx.vision.pinged_lane.strip().lower()
        if lane not in ("top", "mid", "bot"):
            return None

        player = ctx.game_state.active_player
        hp_pct = player.stats.health_percent
        gold = int(player.current_gold)

        target_positions = self._LANE_POSITIONS[lane]
        lane_enemies = [
            e for e in ctx.game_state.enemies if e.position.upper() in target_positions
        ]
        all_targets_dead = bool(lane_enemies) and all(e.is_dead for e in lane_enemies)
        fed_target = any(
            (not e.is_dead)
            and (e.level >= player.level + 2 or (e.kda.kills - e.kda.deaths) >= 4)
            for e in lane_enemies
        )

        farm_reason_es: str | None = None
        farm_reason_en: str | None = None

        if all_targets_dead:
            farm_reason_es = (
                f"No gankees {lane}, el rival ya está muerto. "
                "Te conviene farmear campamentos."
            )
            farm_reason_en = (
                f"Skip ganking {lane}, the enemy is already dead. "
                "Farm camps instead."
            )
        elif 0 < hp_pct < 45.0:
            farm_reason_es = (
                f"Con {int(hp_pct)}% de vida no conviene gankear {lane}. "
                "Te conviene farmear seguro o hacer recall."
            )
            farm_reason_en = (
                f"At {int(hp_pct)}% HP, don't force {lane}. "
                "Farm safely or recall instead."
            )
        elif gold >= 1600:
            farm_reason_es = (
                f"Tenés {gold} de oro encima; en vez de forzar {lane}, "
                "limpiá un campamento y hacé recall para comprar."
            )
            farm_reason_en = (
                f"You're sitting on {gold} gold; instead of forcing {lane}, "
                "clear a camp and recall to spend."
            )
        elif fed_target:
            farm_reason_es = (
                f"Ojo en {lane}, el enemigo está muy fedeado. "
                "Te conviene farmear y buscar jugadas del otro lado."
            )
            farm_reason_en = (
                f"Be careful in {lane}, the enemy laner is very fed. "
                "Farm camps and play the opposite side."
            )
        elif ctx.vision.gank_verdict == "farm":
            farm_reason_es = (
                f"No vale la pena forzar el gank en {lane} ahora. "
                "Te conviene seguir farmeando campamentos."
            )
            farm_reason_en = (
                f"Not worth forcing the gank in {lane} right now. "
                "Keep farming camps instead."
            )

        coords = LANE_MINIMAP_COORDS[lane]
        if farm_reason_es is not None and farm_reason_en is not None:
            msg = self.localize(ctx.language, farm_reason_es, farm_reason_en)
            short = self.localize(
                ctx.language,
                f"Mejor farmear (no forzar {lane.upper()})",
                f"Farm instead (skip {lane.upper()})",
            )
            return CoachingAdvice(
                rule_id=self.rule_id,
                category=self.category,
                priority=AdvicePriority.HIGH,
                message=msg,
                short_text=short,
                source="hybrid",
                cooldown_seconds=self.cooldown_seconds,
                minimap_alert=MinimapAlert(
                    label="FARM",
                    color="#f59e0b",
                    duration_seconds=5.0,
                    x_ratio=coords[0],
                    y_ratio=coords[1],
                    marker_style="ping",
                ),
                game_time=ctx.game_state.game_time,
            )

        msg = self.localize(
            ctx.language,
            f"¡Sí, vale la pena gankear {lane} ahora! Tenés buena vida "
            "y ventana favorable.",
            f"Yes, ganking {lane} is worth it now! Good HP and strong angle.",
        )
        short = self.localize(
            ctx.language,
            f"¡Gank rentable en {lane.upper()}!",
            f"Good gank in {lane.upper()}!",
        )
        return CoachingAdvice(
            rule_id=self.rule_id,
            category=self.category,
            priority=AdvicePriority.HIGH,
            message=msg,
            short_text=short,
            source="hybrid",
            cooldown_seconds=self.cooldown_seconds,
            minimap_alert=MinimapAlert(
                label=f"GANK {lane.upper()}",
                color="#22c55e",
                duration_seconds=6.0,
                x_ratio=coords[0],
                y_ratio=coords[1],
                marker_style="ping",
            ),
            game_time=ctx.game_state.game_time,
        )


class GankOpportunityRule(BaseRule):
    """Highlights gankable lanes detected by local Vision on the minimap."""

    rule_id = "gank_opportunity"
    category = AdviceCategory.GANK
    priority = AdvicePriority.HIGH
    cooldown_seconds = 55.0

    _LANE_NAMES_ES: dict[str, str] = {
        "top": "top",
        "mid": "mid",
        "bot": "bot",
    }

    def evaluate(self, ctx: RuleContext) -> CoachingAdvice | None:
        if (
            ctx.vision is None
            or ctx.game_state.active_player.is_dead
            or ctx.vision.gank_ping_detected
        ):
            return None

        lane = ctx.vision.gank_opportunity.strip().lower()
        if lane not in ("top", "mid", "bot") or ctx.vision.confidence < 0.65:
            return None

        role = ctx.game_state.active_player.position.upper()
        if role not in ("JUNGLE", "MIDDLE", "UTILITY", ""):
            return None

        action = ctx.vision.recommended_action.strip()
        if action:
            msg = action
        else:
            msg = self.localize(
                ctx.language,
                f"Oportunidad de gank en {self._LANE_NAMES_ES[lane]}: el rival "
                "está adelantado. Buscá el ángulo ahora.",
                f"Gank window open in {lane}: enemy is overextended. "
                "Look for an angle now.",
            )

        coords = LANE_MINIMAP_COORDS[lane]
        short = self.localize(
            ctx.language,
            f"Gank disponible en {lane.upper()}",
            f"Gank window: {lane.upper()}",
        )
        return CoachingAdvice(
            rule_id=self.rule_id,
            category=self.category,
            priority=AdvicePriority.HIGH,
            message=msg,
            short_text=short,
            source="hybrid",
            cooldown_seconds=self.cooldown_seconds,
            minimap_alert=MinimapAlert(
                label=f"GANK {lane.upper()}",
                color="#22c55e",
                duration_seconds=6.0,
                x_ratio=coords[0],
                y_ratio=coords[1],
                marker_style="ping",
            ),
            game_time=ctx.game_state.game_time,
        )


class ItemBuildRule(BaseRule):
    """Recommends concrete items to buy based on champion, gold, and enemy comp."""

    rule_id = "item_build_recommendation"
    category = AdviceCategory.ITEMS
    priority = AdvicePriority.MEDIUM
    cooldown_seconds = 75.0

    def __init__(self, advisor: ItemAdvisor | None = None) -> None:
        """Initialize with an :class:`ItemAdvisor` instance."""
        self._advisor = advisor or ItemAdvisor()

    def evaluate(self, ctx: RuleContext) -> CoachingAdvice | None:
        player = ctx.game_state.active_player
        gold = player.current_gold
        hp_pct = player.stats.health_percent

        # Trigger while dead (ideal shop planning moment) or holding real buy gold
        should_suggest = (
            (player.is_dead and gold >= 700.0)
            or (gold >= 1100.0)
            or (0 < hp_pct <= 40.0 and gold >= 800.0)
        )
        if not should_suggest:
            return None

        rec = self._advisor.recommend(ctx.game_state, language=ctx.language)
        if rec is None:
            return None

        ward_hint = (
            self.localize(
                ctx.language,
                " Sumá un Centinela de Control si tenés espacio.",
                " Grab a Control Ward if you have a slot.",
            )
            if rec.suggest_control_ward
            else ""
        )
        msg = self.localize(
            ctx.language,
            f"En base comprá {rec.item_name} ({rec.price}g). {rec.reason}{ward_hint}",
            f"Buy {rec.item_name} ({rec.price}g). {rec.reason}{ward_hint}",
        )
        short = self.localize(
            ctx.language,
            f"Comprar: {rec.item_name} ({rec.price}g)",
            f"Buy: {rec.item_name} ({rec.price}g)",
        )
        return CoachingAdvice(
            rule_id=self.rule_id,
            category=self.category,
            priority=AdvicePriority.MEDIUM,
            message=msg,
            short_text=short,
            source="rules",
            cooldown_seconds=self.cooldown_seconds,
            game_time=ctx.game_state.game_time,
        )


class RuleEngine:
    """Evaluates registered tactical rules and ranks triggered advices."""

    def __init__(
        self,
        rules: list[BaseRule] | None = None,
        logger: logging.Logger | None = None,
    ) -> None:
        """Initialize with default League coaching rules or a custom list."""
        self._logger = logger or logging.getLogger(__name__)
        self._rules: list[BaseRule] = (
            list(rules) if rules is not None else self.default_rules()
        )

    @staticmethod
    def default_rules() -> list[BaseRule]:
        """Return the built-in suite of deterministic coaching rules."""
        return [
            LowHealthDangerRule(),
            BaronObjectiveRule(),
            DragonObjectiveRule(),
            GankPingEvaluationRule(),
            TeamfightRule(),
            GankOpportunityRule(),
            RotationOpportunityRule(),
            ItemBuildRule(),
            RecallTimingRule(),
            UltimatePowerSpikeRule(),
            VisionControlRule(),
        ]

    @property
    def rules(self) -> tuple[BaseRule, ...]:
        """Return registered rules."""
        return tuple(self._rules)

    def register(self, rule: BaseRule) -> None:
        """Register an additional coaching rule."""
        self._rules.append(rule)

    def evaluate(
        self,
        game_state: GameState,
        vision: VisionAnalysis | None,
        memory: GameMemory,
        language: str = "es",
    ) -> list[CoachingAdvice]:
        """Evaluate all non-cooling rules and return advice sorted by priority."""
        ctx = RuleContext(
            game_state=game_state,
            vision=vision,
            memory=memory,
            language=language,
        )
        triggered: list[CoachingAdvice] = []

        for rule in self._rules:
            if memory.is_rule_on_cooldown(rule.rule_id, rule.cooldown_seconds):
                continue
            try:
                advice = rule.evaluate(ctx)
            except Exception:
                self._logger.exception(
                    "Unhandled error while evaluating rule %s.",
                    rule.rule_id,
                )
                continue

            if advice is not None:
                triggered.append(advice)

        triggered.sort(key=lambda item: (-int(item.priority), item.rule_id))
        return triggered
