"""Live League of Legends item and build recommender by champion and enemy comp."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from backend.league.game_state import GameState, PlayerState


class ChampionArchetype(StrEnum):
    """Coarse build archetypes for fallback recommendations across all champions."""

    AD_BRUISER = "ad_bruiser"
    AD_ASSASSIN = "ad_assassin"
    AD_CARRY = "ad_carry"
    AP_MAGE = "ap_mage"
    AP_BRUISER = "ap_bruiser"
    TANK = "tank"
    ENCHANTER = "enchanter"


@dataclass(frozen=True, slots=True)
class ItemSpec:
    """Metadata for a League of Legends shop item using universal Riot item IDs."""

    item_id: int
    name_es: str
    name_en: str
    price: int
    component_id: int | None = None
    component_es: str = ""
    component_en: str = ""
    component_price: int = 0

    def display_name(self, language: str) -> str:
        """Return localized item name."""
        return self.name_en if language.lower().startswith("en") else self.name_es

    def component_name(self, language: str) -> str:
        """Return localized primary component name."""
        return (
            self.component_en
            if language.lower().startswith("en")
            else self.component_es
        )


@dataclass(frozen=True, slots=True)
class EnemyCompProfile:
    """Summary of enemy team damage profile and defensive threats."""

    heavy_ad: bool
    heavy_ap: bool
    heavy_healing: bool
    heavy_tanks: bool


@dataclass(frozen=True, slots=True)
class ItemRecommendation:
    """Actionable purchase suggestion for the active player's current gold."""

    item_name: str
    price: int
    reason: str
    is_full_item: bool
    suggest_control_ward: bool = False


# Core Riot item catalog (universal itemIDs work in any client language)
_ITEMS: dict[str, ItemSpec] = {
    # Boots
    "steelcaps": ItemSpec(3047, "Botas Blindadas", "Plated Steelcaps", 1200),
    "mercs": ItemSpec(3111, "Botas de Mercurio", "Mercury's Treads", 1300),
    "lucidity": ItemSpec(3158, "Botas Jonias de Lucidez", "Ionian Boots", 900),
    "sorcs": ItemSpec(3020, "Botas del Hechicero", "Sorcerer's Shoes", 1100),
    "zerkers": ItemSpec(3006, "Grebas de Berserker", "Berserker's Greaves", 1100),
    # AD Bruiser / Fighter
    "trinity": ItemSpec(
        3078,
        "Fuerza de la Trinidad",
        "Trinity Force",
        3333,
        3057,
        "Brillo",
        "Sheen",
        900,
    ),
    "sundered_sky": ItemSpec(
        6610,
        "Cielo Desgarrado",
        "Sundered Sky",
        3100,
        2021,
        "Túneles / Martillo de Caulfield",
        "Tunneler",
        1150,
    ),
    "steraks": ItemSpec(
        3053,
        "Guantelete de Sterak",
        "Sterak's Gage",
        3200,
        1028,
        "Jaurim's Fist",
        "Jaurim's Fist",
        1200,
    ),
    "deaths_dance": ItemSpec(
        6333,
        "Baile de la Muerte",
        "Death's Dance",
        3300,
        1031,
        "Cota de Malla",
        "Chain Vest",
        800,
    ),
    "cleaver": ItemSpec(
        3071,
        "Cuchilla Oscura",
        "Black Cleaver",
        3000,
        3044,
        "Bacteriófago",
        "Phage",
        1100,
    ),
    "bork": ItemSpec(
        3153,
        "Hoja del Rey Arruinado",
        "Blade of the Ruined King",
        3200,
        1053,
        "Cetro Vampírico",
        "Vampiric Scepter",
        900,
    ),
    "kraken": ItemSpec(
        6672,
        "Matakrakens",
        "Kraken Slayer",
        3100,
        1043,
        "Arco Recurvado",
        "Recurve Bow",
        700,
    ),
    "titanic": ItemSpec(
        3748,
        "Hidra Titánica",
        "Titanic Hydra",
        3300,
        3077,
        "Tiamat",
        "Tiamat",
        1200,
    ),
    "eclipse": ItemSpec(
        6692,
        "Eclipse",
        "Eclipse",
        2900,
        1037,
        "Picacha",
        "Pickaxe",
        875,
    ),
    "maw": ItemSpec(
        3156,
        "Fauces de Malmortius",
        "Maw of Malmortius",
        3100,
        3155,
        "Sorbehechizos",
        "Hexdrinker",
        1300,
    ),
    "wits_end": ItemSpec(
        3091,
        "Final del Ingenio",
        "Wit's End",
        2800,
        1057,
        "Capa de Negatrones",
        "Negatron Cloak",
        850,
    ),
    "ga": ItemSpec(
        3026,
        "Ángel Guardián",
        "Guardian Angel",
        3200,
        1038,
        "Espadón",
        "B.F. Sword",
        1300,
    ),
    # AD Assassin
    "youmuus": ItemSpec(
        3142,
        "Espada Fantasma de Youmuu",
        "Youmuu's Ghostblade",
        2800,
        3134,
        "Daga Serrada",
        "Serrated Dirk",
        1000,
    ),
    "hubris": ItemSpec(
        6697,
        "Soberbia",
        "Hubris",
        3000,
        3134,
        "Daga Serrada",
        "Serrated Dirk",
        1000,
    ),
    "serylda": ItemSpec(
        6694,
        "Rencor de Serylda",
        "Serylda's Grudge",
        3000,
        3035,
        "Último Suspiro",
        "Last Whisper",
        1450,
    ),
    # ADC
    "ie": ItemSpec(
        3031,
        "Filo del Infinito",
        "Infinity Edge",
        3600,
        1038,
        "Espadón",
        "B.F. Sword",
        1300,
    ),
    "collector": ItemSpec(
        6676,
        "La Recaudadora",
        "The Collector",
        3000,
        3134,
        "Daga Serrada",
        "Serrated Dirk",
        1000,
    ),
    "pd": ItemSpec(
        3046,
        "Bailarín Espectral",
        "Phantom Dancer",
        2650,
        3086,
        "Fervor",
        "Zeal",
        1200,
    ),
    "ldr": ItemSpec(
        3036,
        "Recuerdos de Lord Dominik",
        "Lord Dominik's Regards",
        3100,
        3035,
        "Último Suspiro",
        "Last Whisper",
        1450,
    ),
    # AP Mage / Bruiser
    "malignance": ItemSpec(
        3118,
        "Malignidad",
        "Malignance",
        2700,
        3802,
        "Capítulo Perdido",
        "Lost Chapter",
        1200,
    ),
    "ludens": ItemSpec(
        6655,
        "Compañero de Luden",
        "Luden's Companion",
        2850,
        3802,
        "Capítulo Perdido",
        "Lost Chapter",
        1200,
    ),
    "liandrys": ItemSpec(
        6653,
        "Tormento de Liandry",
        "Liandry's Torment",
        3000,
        3147,
        "Antifaz Embrujado",
        "Haunting Guise",
        1300,
    ),
    "shadowflame": ItemSpec(
        4645,
        "Llamasombría",
        "Shadowflame",
        3200,
        3145,
        "Alternador Hextech",
        "Hextech Alternator",
        1100,
    ),
    "zhonyas": ItemSpec(
        3157,
        "Reloj de Arena de Zhonya",
        "Zhonya's Hourglass",
        3250,
        2420,
        "Brazalete de la Buscadora",
        "Seeker's Armguard",
        1600,
    ),
    "rabadon": ItemSpec(
        3089,
        "Sombrero Mortífero de Rabadon",
        "Rabadon's Deathcap",
        3600,
        1058,
        "Vara Innecesariamente Grande",
        "Needlessly Large Rod",
        1200,
    ),
    "void_staff": ItemSpec(
        3135,
        "Báculo del Vacío",
        "Void Staff",
        3000,
        4630,
        "Joya de la Ruina",
        "Blighting Jewel",
        1100,
    ),
    "banshees": ItemSpec(
        3102,
        "Velo de la Banshee",
        "Banshee's Veil",
        3000,
        4632,
        "Barrera Verdeante",
        "Verdant Barrier",
        1600,
    ),
    "nashors": ItemSpec(
        3115,
        "Diente de Nashor",
        "Nashor's Tooth",
        2900,
        1043,
        "Arco Recurvado",
        "Recurve Bow",
        700,
    ),
    # Tank / Support
    "sunfire": ItemSpec(
        3068,
        "Égida de Fuego Solar",
        "Sunfire Aegis",
        2700,
        6660,
        "Rescoldo de Bami",
        "Bami's Cinder",
        900,
    ),
    "frozen_heart": ItemSpec(
        3110,
        "Corazón de Hielo",
        "Frozen Heart",
        2500,
        3082,
        "Cota del Guardabosques",
        "Warden's Mail",
        1000,
    ),
    "kaenic": ItemSpec(
        2504,
        "Yelmo Kaénico",
        "Kaenic Rookern",
        2900,
        1057,
        "Capa de Negatrones",
        "Negatron Cloak",
        850,
    ),
    "thornmail": ItemSpec(
        3075,
        "Cota de Espinas",
        "Thornmail",
        2450,
        3076,
        "Chaleco de Zarzas",
        "Bramble Vest",
        800,
    ),
    "locket": ItemSpec(
        3190,
        "Relicario de los Solari de Hierro",
        "Locket of the Iron Solari",
        2200,
        3105,
        "Égida de la Legión",
        "Aegis of the Legion",
        1100,
    ),
    "ardent": ItemSpec(
        3504,
        "Pebetero Ardiente",
        "Ardent Censer",
        2200,
        3114,
        "Ídolo Prohibido",
        "Forbidden Idol",
        600,
    ),
    "redemption": ItemSpec(
        3107,
        "Redención",
        "Redemption",
        2300,
        3114,
        "Ídolo Prohibido",
        "Forbidden Idol",
        600,
    ),
    # Anti-heal cheap components
    "executioners": ItemSpec(
        3123,
        "Llamado del Verdugo (corta curas)",
        "Executioner's Calling (anti-heal)",
        800,
    ),
    "oblivion_orb": ItemSpec(
        3916,
        "Orbe del Olvido (corta curas)",
        "Oblivion Orb (anti-heal)",
        800,
    ),
    "bramble": ItemSpec(
        3076,
        "Chaleco de Zarzas (corta curas)",
        "Bramble Vest (anti-heal)",
        800,
    ),
}

_BOOT_IDS: frozenset[int] = frozenset({3006, 3009, 3020, 3047, 3111, 3158, 3005})
_ANTI_HEAL_IDS: frozenset[int] = frozenset({3123, 3033, 6609, 3916, 3165, 3076, 3075})

_CHAMPION_BUILDS: dict[str, tuple[ChampionArchetype, str, tuple[str, ...]]] = {
    "jax": (
        ChampionArchetype.AD_BRUISER,
        "steelcaps",
        ("trinity", "sundered_sky", "steraks", "deaths_dance", "ga"),
    ),
    "viego": (
        ChampionArchetype.AD_BRUISER,
        "steelcaps",
        ("trinity", "kraken", "sundered_sky", "steraks", "deaths_dance"),
    ),
    "lee sin": (
        ChampionArchetype.AD_BRUISER,
        "steelcaps",
        ("eclipse", "sundered_sky", "cleaver", "steraks", "ga"),
    ),
    "vi": (
        ChampionArchetype.AD_BRUISER,
        "steelcaps",
        ("sundered_sky", "cleaver", "steraks", "deaths_dance", "ga"),
    ),
    "warwick": (
        ChampionArchetype.AD_BRUISER,
        "steelcaps",
        ("bork", "titanic", "steraks", "deaths_dance", "wits_end"),
    ),
    "master yi": (
        ChampionArchetype.AD_CARRY,
        "zerkers",
        ("bork", "kraken", "wits_end", "deaths_dance", "ga"),
    ),
    "nocturne": (
        ChampionArchetype.AD_BRUISER,
        "steelcaps",
        ("cleaver", "eclipse", "deaths_dance", "steraks", "ga"),
    ),
    "khazix": (
        ChampionArchetype.AD_ASSASSIN,
        "lucidity",
        ("youmuus", "hubris", "serylda", "eclipse", "ga"),
    ),
    "amumu": (
        ChampionArchetype.TANK,
        "steelcaps",
        ("liandrys", "sunfire", "thornmail", "frozen_heart", "kaenic"),
    ),
    "darius": (
        ChampionArchetype.AD_BRUISER,
        "steelcaps",
        ("trinity", "steraks", "deaths_dance", "cleaver", "kaenic"),
    ),
    "aatrox": (
        ChampionArchetype.AD_BRUISER,
        "steelcaps",
        ("eclipse", "sundered_sky", "cleaver", "steraks", "deaths_dance"),
    ),
    "ahri": (
        ChampionArchetype.AP_MAGE,
        "sorcs",
        ("malignance", "shadowflame", "zhonyas", "rabadon", "void_staff"),
    ),
    "syndra": (
        ChampionArchetype.AP_MAGE,
        "sorcs",
        ("ludens", "shadowflame", "rabadon", "zhonyas", "void_staff"),
    ),
    "lux": (
        ChampionArchetype.AP_MAGE,
        "sorcs",
        ("ludens", "shadowflame", "rabadon", "zhonyas", "void_staff"),
    ),
    "zed": (
        ChampionArchetype.AD_ASSASSIN,
        "lucidity",
        ("youmuus", "eclipse", "serylda", "hubris", "ga"),
    ),
    "jinx": (
        ChampionArchetype.AD_CARRY,
        "zerkers",
        ("kraken", "pd", "ie", "ldr", "ga"),
    ),
    "caitlyn": (
        ChampionArchetype.AD_CARRY,
        "zerkers",
        ("collector", "ie", "ldr", "pd", "ga"),
    ),
    "jhin": (
        ChampionArchetype.AD_CARRY,
        "zerkers",
        ("collector", "ie", "ldr", "pd", "ga"),
    ),
    "diana": (
        ChampionArchetype.AP_BRUISER,
        "sorcs",
        ("nashors", "liandrys", "zhonyas", "rabadon", "void_staff"),
    ),
    "mordekaiser": (
        ChampionArchetype.AP_BRUISER,
        "steelcaps",
        ("liandrys", "zhonyas", "thornmail", "kaenic", "rabadon"),
    ),
}

_ARCHETYPE_BUILDS: dict[ChampionArchetype, tuple[str, tuple[str, ...]]] = {
    ChampionArchetype.AD_BRUISER: (
        "steelcaps",
        ("trinity", "sundered_sky", "cleaver", "steraks", "deaths_dance"),
    ),
    ChampionArchetype.AD_ASSASSIN: (
        "lucidity",
        ("youmuus", "eclipse", "serylda", "hubris", "ga"),
    ),
    ChampionArchetype.AD_CARRY: (
        "zerkers",
        ("kraken", "ie", "pd", "ldr", "ga"),
    ),
    ChampionArchetype.AP_MAGE: (
        "sorcs",
        ("ludens", "shadowflame", "zhonyas", "rabadon", "void_staff"),
    ),
    ChampionArchetype.AP_BRUISER: (
        "sorcs",
        ("liandrys", "zhonyas", "shadowflame", "rabadon", "void_staff"),
    ),
    ChampionArchetype.TANK: (
        "steelcaps",
        ("sunfire", "thornmail", "frozen_heart", "kaenic", "locket"),
    ),
    ChampionArchetype.ENCHANTER: (
        "lucidity",
        ("ardent", "redemption", "locket", "zhonyas", "banshees"),
    ),
}

_HEALING_CHAMPIONS: frozenset[str] = frozenset(
    {
        "aatrox",
        "briar",
        "dr. mundo",
        "drmundo",
        "fiora",
        "illaoi",
        "kayn",
        "maokai",
        "nilah",
        "olaf",
        "soraka",
        "swain",
        "sylas",
        "vladimir",
        "volibear",
        "warwick",
        "yuumi",
        "zac",
    }
)

_TANK_CHAMPIONS: frozenset[str] = frozenset(
    {
        "alistar",
        "amumu",
        "braum",
        "cho'gath",
        "dr. mundo",
        "galio",
        "k'sante",
        "leona",
        "malphite",
        "maokai",
        "nautilus",
        "ornn",
        "poppy",
        "rammus",
        "sejuani",
        "shen",
        "sion",
        "skarner",
        "tahm kench",
        "zac",
    }
)

_AP_CHAMPIONS: frozenset[str] = frozenset(
    {
        "ahri",
        "akali",
        "anivia",
        "annie",
        "aurelion sol",
        "aurora",
        "azir",
        "brand",
        "cassiopeia",
        "diana",
        "ekko",
        "elise",
        "evelynn",
        "fiddlesticks",
        "fizz",
        "gwen",
        "heimerdinger",
        "hwei",
        "karthus",
        "kassadin",
        "katarina",
        "kennen",
        "leblanc",
        "lillia",
        "lissandra",
        "lux",
        "malzahar",
        "mel",
        "mordekaiser",
        "morgana",
        "neeko",
        "nidalee",
        "orianna",
        "rumble",
        "ryze",
        "seraphine",
        "swain",
        "sylas",
        "syndra",
        "taliyah",
        "teemo",
        "twisted fate",
        "veigar",
        "vel'koz",
        "vex",
        "viktor",
        "vladimir",
        "xerath",
        "ziggs",
        "zoe",
        "zyra",
    }
)


class ItemAdvisor:
    """Recommends concrete League of Legends purchases from live GameState."""

    def analyze_enemy_comp(self, enemies: list[PlayerState]) -> EnemyCompProfile:
        """Classify enemy damage types, healing threats, and tankiness."""
        ap_count = 0
        ad_count = 0
        healer_count = 0
        tank_count = 0

        for enemy in enemies:
            champ = enemy.champion_name.strip().lower()
            if not champ:
                continue
            if champ in _AP_CHAMPIONS:
                ap_count += 1
            else:
                ad_count += 1
            if champ in _HEALING_CHAMPIONS:
                healer_count += 1
            if champ in _TANK_CHAMPIONS:
                tank_count += 1

        return EnemyCompProfile(
            heavy_ad=ad_count >= 3,
            heavy_ap=ap_count >= 3,
            heavy_healing=healer_count >= 2,
            heavy_tanks=tank_count >= 2,
        )

    def infer_archetype(self, game_state: GameState) -> ChampionArchetype:
        """Determine build archetype from champion catalog or live stats/role."""
        player = game_state.active_player
        champ = player.champion_name.strip().lower()
        if champ in _CHAMPION_BUILDS:
            return _CHAMPION_BUILDS[champ][0]

        if champ in _TANK_CHAMPIONS:
            return ChampionArchetype.TANK
        if champ in _AP_CHAMPIONS:
            if player.position in ("TOP", "JUNGLE"):
                return ChampionArchetype.AP_BRUISER
            return ChampionArchetype.AP_MAGE

        if player.stats.ability_power > max(40.0, player.stats.attack_damage * 0.6):
            return ChampionArchetype.AP_MAGE
        if player.position == "BOTTOM":
            return ChampionArchetype.AD_CARRY
        if player.position == "UTILITY":
            return ChampionArchetype.ENCHANTER
        return ChampionArchetype.AD_BRUISER

    def recommend(
        self,
        game_state: GameState,
        language: str = "es",
    ) -> ItemRecommendation | None:
        """Return the highest-value affordable item purchase right now, if any."""
        player = game_state.active_player
        gold = int(player.current_gold)
        owned_ids = {item.item_id for item in player.items}
        enemy_comp = self.analyze_enemy_comp(game_state.enemies)
        archetype = self.infer_archetype(game_state)
        is_en = language.lower().startswith("en")

        # 1. Situational Anti-Heal when facing heavy healing after minute 6
        if (
            enemy_comp.heavy_healing
            and game_state.game_time >= 360.0
            and not (owned_ids & _ANTI_HEAL_IDS)
            and gold >= 800
        ):
            anti_key = (
                "oblivion_orb"
                if archetype
                in (
                    ChampionArchetype.AP_MAGE,
                    ChampionArchetype.AP_BRUISER,
                    ChampionArchetype.ENCHANTER,
                )
                else (
                    "bramble" if archetype == ChampionArchetype.TANK else "executioners"
                )
            )
            spec = _ITEMS[anti_key]
            reason = (
                "Enemy comp has heavy healing."
                if is_en
                else "El equipo rival tiene mucha curación."
            )
            return ItemRecommendation(
                item_name=spec.display_name(language),
                price=spec.price,
                reason=reason,
                is_full_item=True,
                suggest_control_ward=gold >= spec.price + 75,
            )

        # 2. Resolve champion/archetype boot + core build list
        champ = player.champion_name.strip().lower()
        if champ in _CHAMPION_BUILDS:
            _, default_boots, core_keys = _CHAMPION_BUILDS[champ]
        else:
            default_boots, core_keys = _ARCHETYPE_BUILDS[archetype]

        build_keys = list(core_keys)
        if enemy_comp.heavy_tanks:
            if archetype in (
                ChampionArchetype.AP_MAGE,
                ChampionArchetype.AP_BRUISER,
            ):
                self._prioritize(build_keys, "void_staff", index=2)
            elif archetype == ChampionArchetype.AD_CARRY:
                self._prioritize(build_keys, "ldr", index=2)
            elif archetype == ChampionArchetype.AD_BRUISER:
                self._prioritize(build_keys, "cleaver", index=2)
        if enemy_comp.heavy_ap and archetype in (
            ChampionArchetype.AD_BRUISER,
            ChampionArchetype.AD_ASSASSIN,
        ):
            self._prioritize(build_keys, "maw", index=2)
        if enemy_comp.heavy_ad and archetype in (
            ChampionArchetype.AP_MAGE,
            ChampionArchetype.AP_BRUISER,
        ):
            self._prioritize(build_keys, "zhonyas", index=1)

        # 3. Tier-2 Boots recommendation after minute 5 if not yet purchased
        if game_state.game_time >= 300.0 and not (owned_ids & _BOOT_IDS):
            boot_key = default_boots
            boot_reason = (
                "Mobility and lane/jungle tempo."
                if is_en
                else "Movilidad y tempo en mapa."
            )
            if enemy_comp.heavy_ad and archetype not in (
                ChampionArchetype.AP_MAGE,
                ChampionArchetype.AD_CARRY,
            ):
                boot_key = "steelcaps"
                boot_reason = (
                    "Enemy team is heavy AD."
                    if is_en
                    else "Mucho daño físico (AD) enemigo."
                )
            elif enemy_comp.heavy_ap:
                boot_key = "mercs"
                boot_reason = (
                    "Enemy team has heavy AP / CC."
                    if is_en
                    else "Mucho daño mágico (AP) o CC enemigo."
                )
            boot_spec = _ITEMS[boot_key]
            if gold >= boot_spec.price and len(owned_ids) >= 2:
                return ItemRecommendation(
                    item_name=boot_spec.display_name(language),
                    price=boot_spec.price,
                    reason=boot_reason,
                    is_full_item=True,
                    suggest_control_ward=gold >= boot_spec.price + 75,
                )

        # 4. Next unowned core item or its key affordable component
        for key in build_keys:
            spec = _ITEMS[key]
            if spec.item_id in owned_ids:
                continue

            if gold >= spec.price:
                reason = (
                    "Next core power spike."
                    if is_en
                    else "Siguiente objeto core de tu build."
                )
                return ItemRecommendation(
                    item_name=spec.display_name(language),
                    price=spec.price,
                    reason=reason,
                    is_full_item=True,
                    suggest_control_ward=gold >= spec.price + 75,
                )

            if (
                spec.component_id is not None
                and spec.component_id not in owned_ids
                and spec.component_price > 0
                and gold >= spec.component_price
            ):
                reason = (
                    f"Component for {spec.display_name(language)}."
                    if is_en
                    else f"Componente para {spec.display_name(language)}."
                )
                return ItemRecommendation(
                    item_name=spec.component_name(language),
                    price=spec.component_price,
                    reason=reason,
                    is_full_item=False,
                    suggest_control_ward=gold >= spec.component_price + 75,
                )
            break

        return None

    @staticmethod
    def _prioritize(keys: list[str], item_key: str, index: int) -> None:
        """Insert or promote ``item_key`` near ``index`` in the build order."""
        if item_key in keys:
            keys.remove(item_key)
        keys.insert(min(index, len(keys)), item_key)
