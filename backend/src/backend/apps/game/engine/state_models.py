"""Pydantic-модели состояния партии (типизация Game.state).

Хранение остаётся JSON в БД (`Game.state`), но доступ — через модели:
`Model.model_validate(dict)` → работа → `model_dump()`.

Зачем: `Game.state` — сырой JSON-dict, формат вложенных объектов задаётся
вручную в разных местах. Это уже привело к багу: состояния
(`inventory["conditions"]`) в одних местах хранились СТРОКОЙ (`"Долг"`),
в других — dict `{"card_id", "name", "side"}`. Модели дают единый формат
и ловят такие расхождения на входе.

`extra="allow"` на переходный период: неизвестные поля не теряются при
`model_validate` → `model_dump`.
"""

from __future__ import annotations

from enum import Enum
from typing import Annotated, Any, Generic, Literal, TypeVar, Union

from pydantic import BaseModel, ConfigDict, Field, field_validator

from apps.game.engine.traits import TraitTag


class Skill(str, Enum):
    """Базовые навыки сыщика (строковые значения — как в данных карт).

    Используется в DSL (`check`, `modify_skill`, условие `skill_at_least`)
    и в проверках монстров (`MonsterCheck`): опечатка в разметке теперь
    ошибка валидации, а не молчаливая проверка «в 1 кубик».
    `use_enum_values=True` у моделей оставляет в JSON прежние строки.
    """

    KNOWLEDGE = "Знания"
    COMMUNICATION = "Общение"
    OBSERVATION = "Внимание"
    STRENGTH = "Сила"
    WILL = "Воля"


# Навыки в порядке для UI (совпадает с прежним state.SKILL_NAMES).
SKILL_NAMES = tuple(skill.value for skill in Skill)

# Виды транспорта для билетов (жетон `TicketItem.transport`).
# Базовые: поезд/корабль; дополнения добавляют дирижабль/караван.
Transport = Literal["train", "ship", "airship", "caravan"]
# Виды предметов инвентаря (корзины Inventory; соответствие — ITEM_BUCKETS)
# `unique` — уникальные активы/задачи: отдельная колода `unique_deck` и
# отдельная корзина `Inventory.uniques` (не смешиваются с обычными активами).
ItemType = Literal["asset", "spell", "artifact", "condition", "unique"]
# Итог партии по правилам (`GameState.outcome`): победа/поражение сыщиков.
GameOutcome = Literal["victory", "defeat"]


class LocationType(str, Enum):
    """Тип локации поля (world.json: city/wild/sea).

    Наследуется от str: в JSON (`Game.state`, разметка) остаются прежние
    строки, сравнения со строками работают. `use_enum_values=True` у
    моделей-потребителей (`WorldLocation`, DSL-шаги) пишет строку.
    """

    CITY = "city"
    WILD = "wild"
    SEA = "sea"


class Phase(str, Enum):
    """Фаза раунда (`TurnState.phase`, `Game.current_phase`).

    Порядок фаз — `phases.PHASE_ORDER` (действия → контакты → миф).
    """

    ACTION = "action"
    ENCOUNTER = "encounter"
    MYTHOS = "mythos"


class Choice(BaseModel):
    """Произвольный выбор игрока (ключи задаёт разметка карты).

    Например `{"location": "arkham", "token_id": 7}` — карта ссылается
    на них как `$choice.location` / `$choice.token_id`. Это lookup-мешок,
    а не фиксированная сущность, поэтому модель с `extra="allow"`.
    """

    model_config = ConfigDict(extra="allow")


class EncounterDeck(str, Enum):
    """Колоды контактов: код колоды (как в world.json/state) + тип карт.

    Наследуемся от str, чтобы значение (value) оставалось строкой —
    совместимо с world.json и JSON-полем state. card_type — тип карт
    (Card.card_type), из которых собирается колода.
    """

    # Базовые колоды локаций (из world.json)
    GENERAL = ("general", "Общий контакт")
    AMERICA = ("america", "Контакт в Америке")
    EUROPE = ("europe", "Контакт в Европе")
    ASIA = ("asia", "Контакт в Азии и Австралии")
    EGYPT = ("egypt", "Контакт в Египте")
    AFRICA = ("africa", "Контакт в Африке")
    DREAMLAND = ("dreamland", "Контакт в Мире грёз")
    DREAMQUEST = ("dreamquest", "Сновидческий контакт")
    MOUNTAINS = ("mountains", "Контакт в горах")
    OUTPOST = ("outpost", "Контакт в Мискатоникской экспедиции")
    ANTARCTICA = ("antarctica", "Поисковый контакт в Антарктиде")
    EXPEDITION = ("expedition", "Экспедиционный контакт")
    # Динамические колоды (добавляются по состоянию поля)
    OTHERWORLD = ("otherworld", "Контакт в Ином мире")
    SPECIAL = ("special", "Особый контакт")
    RUINS = ("ruins", "Контакт в таинственных руинах")
    SEARCH = ("search", "Поисковый контакт")
    DESTROYED = ("destroyed", "Контакт в разрушенном городе")

    def __new__(cls, code: str, card_type: str):
        obj = str.__new__(cls, code)
        obj._value_ = code
        obj.card_type = card_type
        return obj

    @property
    def code(self) -> str:
        return self.value


class ConditionCode(str, Enum):
    """Код типа состояния (meta.code в данных карт).

    Названия состояний дублируются между дополнениями («Долг» есть в
    core/mom/soc/…), поэтому для поиска в колоде используем стабильный
    код. Значение (value) — строка, совпадает с meta.code карты.
    """

    AMNESIA = "amnesia"
    CON_MAN = "con_man"
    RUTHLESSNESS = "ruthlessness"
    BLESSING = "blessing"
    COMBAT_PROWESS = "combat_prowess"
    VISIONS = "visions"
    INTERNAL_INJURY = "internal_injury"
    ENDURANCE = "endurance"
    HALLUCINATIONS = "hallucinations"
    HARMONY = "harmony"
    HUNGER = "hunger"
    PACT = "pact"
    DEBT = "debt"
    LIVING_LINK = "living_link"
    HARDINESS = "hardiness"
    IMPRISONMENT = "imprisonment"
    LOST_IN_TIME = "lost_in_time"
    INFECTION = "infection"
    ELOQUENT = "eloquent"
    QUICK_LEARNER = "quick_learner"
    MEDITATION = "meditation"
    OBSESSION_UTP = "obsession_utp"
    ELUSIVENESS = "elusiveness"
    PROMISE_OF_POWER = "promise_of_power"
    POSSESSION = "possession"
    EXPERIENCE = "experience"
    VALOR = "valor"
    POISONING = "poisoning"
    DESPAIR = "despair"
    PARANOIA = "paranoia"
    HYPOTHERMIA = "hypothermia"
    CORRUPTION = "corruption"
    ABDUCTION = "abduction"
    RIGHTEOUSNESS = "righteousness"
    HUNTED = "hunted"
    DILIGENCE = "diligence"
    CURSE = "curse"
    INSIGHT = "insight"
    WANTED = "wanted"
    FEAR = "fear"
    STUBBORNNESS = "stubbornness"
    HEAD_INJURY = "head_injury"
    LEG_INJURY = "leg_injury"
    BACK_INJURY = "back_injury"
    DARK_PACT = "dark_pact"
    FUNDING = "funding"
    ILLNESS = "illness"
    COMPOSURE = "composure"
    BRAVERY = "bravery"


class CardItem(BaseModel):
    """Общая база карты-предмета в инвентаре.

    Актив, уникальный актив/задача, заклинание, артефакт и состояние —
    это карты (у них всегда есть `card_id`), но с разными правилами
    получения/сброса. Поэтому у каждого вида своя модель-наследник
    (`AssetItem`, `UniqueItem`, `SpellItem`, `ArtifactItem`,
    `ConditionItem`), а общие поля объявлены здесь.

    `side` — активная сторона (0 лицо, 1 оборот). `subtype` — сырой
    признак карты (`Card.subtype`, например «Союзник — Персонаж»); по
    нему фильтруются цены/эффекты, см. `traits.parse_traits`.
    """

    model_config = ConfigDict(extra="allow")

    card_id: int
    name: str = ""
    side: int = 0
    subtype: str = ""
    # Вид предмета (у наследников — конкретный Literal). Нужен, чтобы
    # карта была самоописываемой (логи/обмен/сериализация).
    kind: str = ""

    @field_validator("card_id", mode="before")
    @classmethod
    def _coerce_card_id(cls, v: Any) -> Any:
        if v is None or v == "":
            raise ValueError("У карты-предмета обязателен card_id")
        return int(v)

    @field_validator("side", mode="before")
    @classmethod
    def _coerce_side(cls, v: Any) -> int:
        if v is None or v == "":
            return 0
        return int(v)


class AssetItem(CardItem):
    """Обычный актив (покупается в городе из резерва)."""

    kind: Literal["asset"] = "asset"


class UniqueItem(CardItem):
    """Уникальный актив или «Задача» (личное задание)."""

    kind: Literal["unique"] = "unique"


class SpellItem(CardItem):
    """Заклинание (Ореол/Чары/Ритуал; не более одной копии каждого)."""

    kind: Literal["spell"] = "spell"


class ArtifactItem(CardItem):
    """Артефакт."""

    kind: Literal["artifact"] = "artifact"


class ConditionItem(CardItem):
    """Состояние (Талант/Безумие/Дар/Соглашение/… ).

    `code` — код типа состояния (`Card.data.meta.code`: "debt", "blessing",
    "curse", …). Стабильнее имени карты: одинаковые состояния из разных
    дополнений могут называться по-разному, но код один.
    """

    kind: Literal["condition"] = "condition"
    code: str = ""


# Вид предмета → модель карты (для `gain_item`/обмена/логов).
ITEM_CLASSES: dict[str, type[CardItem]] = {
    "asset": AssetItem,
    "unique": UniqueItem,
    "spell": SpellItem,
    "artifact": ArtifactItem,
    "condition": ConditionItem,
}

# Вид предмета → корзина инвентаря (`Inventory`). Единый источник для
# `actions`/`effects`/`effect_hooks`/`reactions` (раньше словарь
# дублировался в каждом модуле).
ITEM_BUCKETS: dict[str, str] = {
    "asset": "assets",
    "unique": "uniques",
    "spell": "spells",
    "artifact": "artifacts",
    "condition": "conditions",
}
# Корзины карт инвентаря (в порядке `ITEM_BUCKETS`) — для обхода/передачи.
INVENTORY_BUCKETS: tuple[str, ...] = tuple(ITEM_BUCKETS.values())
# Корзины карт-предметов (без состояний) — для фильтров «вещи»/«заклинания»
# в разметке, когда вид предмета не задан явно (`op=discard_items`,
# `op=count what="items"`: «сбросьте сколько угодно своих вещей» — «Вещь»
# встречается и у активов, и у артефактов).
ITEM_CARD_BUCKETS: tuple[str, ...] = tuple(
    ITEM_BUCKETS[key] for key in ("asset", "unique", "spell", "artifact")
)
# Все корзины инвентаря, обнуляемые при сбросе имущества сыщика
# (карты + жетоны: билеты, улики, собранность, ресурсы).
INVENTORY_ALL_BUCKETS: tuple[str, ...] = INVENTORY_BUCKETS + (
    "tickets", "clues", "focus", "resources",
)


def make_card_item(
    item_type: str,
    *,
    card_id: int,
    name: str = "",
    side: int = 0,
    subtype: str = "",
) -> CardItem:
    """Создаёт карту-предмет нужного класса по виду (`ItemType`).

    Единая точка создания: `gain_item`, покупка активов, состояния.
    Неизвестный вид — `ValueError` (лучше упасть, чем положить в
    неправильную корзину).
    """
    cls = ITEM_CLASSES.get(item_type)
    if cls is None:
        raise ValueError(f"Неизвестный вид предмета: {item_type}")
    return cls(card_id=card_id, name=name, side=side, subtype=subtype)


class TokenItem(BaseModel):
    """Базовый жетон инвентаря (НЕ карта — нет card_id).

    Общие поля для всех жетонов. Конкретные виды — наследники:
    `TicketItem` (билет), `ClueItem` (улика), `FocusItem` (собранность).
    """

    model_config = ConfigDict(extra="allow")


class TicketItem(TokenItem):
    """Билет: жетон транспорта (`Transport`: train/ship/airship/caravan)."""

    transport: Transport


class ClueItem(TokenItem):
    """Улика: жетон с id локации, куда она выкладывается."""

    location_id: str


class FocusItem(TokenItem):
    """Собранность: жетон без дополнительных свойств."""


class ResourceItem(TokenItem):
    """Ресурс: жетон без дополнительных свойств (Максимум 2 одновременно)."""


class CardTokenKind(str, Enum):
    """Вид жетона на карте (активная карта Мифа, личная история).

    Единый источник для `CardTokens`, `ongoing.CARD_TOKEN_KINDS`,
    `personal.TOKEN_KINDS` и DSL (`place_card_token`/`discard_card_token`/
    `count`/`card_tokens_at_least`). Значение (value) — строка, совпадает
    с полем модели `CardTokens` и с `kind` в разметке карт.

    - `CLUE` — улика («положите улику на эту карту»);
    - `ELDER` — жетон Древних;
    - `HEALTH` — жетон здоровья;
    - `SANITY` — жетон рассудка;
    - `MONSTER` — побеждённый монстр (3046 «Возвращение Древних»);
    - `FOCUS` — жетон собранности (4450 «Исследовать руины»).
    """

    CLUE = "clue"
    ELDER = "elder"
    HEALTH = "health"
    SANITY = "sanity"
    MONSTER = "monster"
    FOCUS = "focus"


# Все виды жетонов карты (для проверок/переборов; порядок — как в enum).
CARD_TOKEN_KINDS = tuple(kind.value for kind in CardTokenKind)


class CardTokens(BaseModel):
    """Жетоны на карте (активная карта Мифа, личная история).

    Поля — виды жетонов `CardTokenKind`: `clue` — улики («положите улику
    на эту карту»), `elder` — жетоны Древних, `health` — жетоны здоровья,
    `sanity` — жетоны рассудка (по текстам карт: «каждый жетон
    здоровья/рассудка на этой карте»), `monster` — побеждённые монстры,
    положенные на карту («положите этого монстра на эту карту», 3046),
    `focus` — жетоны собранности (4450 «Исследовать руины»).
    """

    model_config = ConfigDict(extra="allow")

    clue: int = 0
    elder: int = 0
    health: int = 0
    sanity: int = 0
    monster: int = 0
    focus: int = 0


# Максимум жетонов собранности у сыщика одновременно (правило
# «Собранность»: «У сыщика не может быть более двух жетонов собранности
# одновременно»).
MAX_FOCUS = 2


class Inventory(BaseModel):
    """Инвентарь сыщика: корзины карт + жетоны.

    Ресурсы (деньги) здесь НЕ хранятся: они получаются при приобретении
    активов и сразу тратятся на покупку (временная валюта в рамках
    действия).
    """

    model_config = ConfigDict(extra="allow")

    assets: list[AssetItem] = Field(default_factory=list)
    # Уникальные активы/задачи (колода `unique_deck`) — отдельно от обычных
    # активов: у них свои правила появления (по Древнему/локации), они не
    # покупаются в городе. «Задача» — личное задание (не предмет).
    uniques: list[UniqueItem] = Field(default_factory=list)
    spells: list[SpellItem] = Field(default_factory=list)
    artifacts: list[ArtifactItem] = Field(default_factory=list)
    conditions: list[ConditionItem] = Field(default_factory=list)
    tickets: list[TicketItem] = Field(default_factory=list)
    clues: list[ClueItem] = Field(default_factory=list)
    focus: list[FocusItem] = Field(default_factory=list)
    # Жетоны ресурсов (Маски Ньярлатхотепа; не больше 2 одновременно)
    resources: list[ResourceItem] = Field(default_factory=list)

    # --- Работа с состояниями (единый формат ConditionItem) ---

    def has_condition(self, name: str) -> bool:
        """Есть ли состояние с данным именем."""
        return any(c.name == name for c in self.conditions)

    def add_condition(
        self, name: str, *, card_id: int, side: int = 0, subtype: str = "",
        code: str = "",
    ) -> ConditionItem:
        """Добавляет состояние (карту). Возвращает добавленный элемент.

        `subtype` — сырой признак карты («Безумие», «Дар», «Соглашение —
        Обычное») для сброса/поиска по категории.
        `code` — код типа состояния (`Card.data.meta.code`: "debt",
        "blessing", "curse", …) — стабильный идентификатор для правил.
        """
        item = ConditionItem(
            card_id=card_id, name=name, side=side, subtype=subtype,
            code=code)
        self.conditions.append(item)
        return item

    def remove_condition(self, name: str) -> bool:
        """Удаляет первое состояние с данным именем. True — если удалено."""
        for i, c in enumerate(self.conditions):
            if c.name == name:
                self.conditions.pop(i)
                return True
        return False

    def condition_names(self) -> list[str]:
        """Имена всех состояний (для условий/проверок)."""
        return [c.name for c in self.conditions]

    # --- Работа с жетонами ---

    def clue_count(self) -> int:
        return len(self.clues)

    def focus_count(self) -> int:
        return len(self.focus)

    def resource_count(self) -> int:
        return len(self.resources)

    def add_resources(self, count: int) -> None:
        """Добавляет жетоны ресурсов."""
        for _ in range(max(0, count)):
            self.resources.append(ResourceItem())

    def spend_resources(self, count: int) -> None:
        """Убирает жетоны ресурсов. Ошибка, если не хватает."""
        if len(self.resources) < count:
            raise ValueError("Недостаточно ресурсов")
        del self.resources[:count]

    def ticket_transports(self) -> list[str]:
        """Типы транспорта имеющихся билетов ("train"/"ship")."""
        return [t.transport for t in self.tickets]

    def add_clues(self, count: int, *, location: str = "") -> None:
        """Добавляет улики (жетоны)."""
        for _ in range(max(0, count)):
            self.clues.append(ClueItem(location_id=location))

    def spend_clues(self, count: int) -> None:
        """Убирает улики (жетоны). Ошибка, если не хватает."""
        if len(self.clues) < count:
            raise ValueError("Недостаточно улик")
        del self.clues[:count]

    def add_focus(self, count: int) -> None:
        """Добавляет жетоны собранности (не больше `MAX_FOCUS` = 2)."""
        free = max(0, MAX_FOCUS - len(self.focus))
        for _ in range(min(max(0, count), free)):
            self.focus.append(FocusItem())

    def spend_focus(self, count: int) -> None:
        """Убирает жетоны собранности. Ошибка, если не хватает."""
        if len(self.focus) < count:
            raise ValueError("Недостаточно собранности")
        del self.focus[:count]


class PersonalStoryState(BaseModel):
    """Личная история сыщика (карта «Личное задание» и её исход).

    `card_id`/`name` — карта задания; `investigator_name` — сыщик на
    карте («Личное задание»); `outcome_card_id`/`outcome_name` — карта
    награды или последствия (двусторонняя: `Награда` — сторона 0,
    `Последствие` — сторона 1); `outcome_kind` — "reward"/"consequence"
    после разрешения; `tokens` — жетоны на карте задания («положите
    жетон Древних на эту карту»).
    """

    model_config = ConfigDict(extra="allow")

    card_id: int
    name: str = ""
    investigator_name: str = ""
    outcome_card_id: int | None = None
    outcome_name: str = ""
    outcome_kind: Literal["reward", "consequence"] | None = None
    tokens: CardTokens = Field(default_factory=CardTokens)


class InvestigatorState(BaseModel):
    """Состояние сыщика в партии."""

    model_config = ConfigDict(extra="allow")

    card_id: int | None = None
    name: str = ""
    location_id: str = ""
    health: int = 0
    max_health: int = 0
    sanity: int = 0
    max_sanity: int = 0
    skills: dict[str, int] = Field(default_factory=dict)
    # Жетоны навыков (улучшения/ухудшения): навык → знаковое значение
    # двустороннего жетона `+1/+2/−1/−2` (нет ключа — жетона нет). Один
    # жетон на навык; улучшение и ухудшение нейтрализуют друг друга
    # (см. `engine/skill_tokens.py`).
    skill_tokens: dict[str, int] = Field(default_factory=dict)
    # Временные модификаторы навыков (выданное действие: `grant_action`) —
    # НЕ жетоны, живут на время действия; в `skill_tokens` не попадают.
    temp_skill_modifiers: dict[str, int] = Field(default_factory=dict)
    # Зеркало нетто (жетон + временный модификатор) для API/совместимости:
    # пересчитывается `skill_tokens.sync_modifiers`, читается
    # `state.effective_skill`. Источник правды — `skill_tokens`.
    skill_modifiers: dict[str, int] = Field(default_factory=dict)
    # Миграция старых партий (легаси `improvement_tokens`/`skill_modifiers`)
    # в `skill_tokens` уже выполнена (один раз).
    skill_tokens_migrated: bool = False
    inventory: Inventory = Field(default_factory=Inventory)
    defeated: bool = False
    delayed: bool = False
    local_actions_used: list[str] = Field(default_factory=list)
    local_paths_used: bool = False
    # Запрет контактов в этой фазе контактов (op=forbid_encounter: Гуг и
    # т.п. «вы не можете вступить в другой контакт»). Сбрасывается при
    # входе в новую фазу контактов/новый раунд.
    encounters_locked: bool = False
    # Личная история (карта «Личное задание» данного сыщика)
    personal_story: PersonalStoryState | None = None


class MonsterCheck(BaseModel):
    """Проверка ужаса/ущерба монстра: навык, модификатор, величина.

    `skill` — любой навык (Воля, Сила, …); `amount` — потеря при провале
    (недостача успехов). Используется в `Monster` и в DSL
    (`spawn_monster`).
    """

    model_config = ConfigDict(extra="allow", use_enum_values=True)

    skill: Skill
    modifier: int = 0
    amount: int = 0


class Monster(BaseModel):
    """Монстр на поле.

    `current_health` — НАКОПЛЕННЫЙ урон (раны), а не текущее здоровье.
    `horror`/`damage` — модели `MonsterCheck` или None.
    """

    model_config = ConfigDict(extra="allow")

    token_id: int = 0
    card_id: int | None = None
    name: str = ""
    location_id: str = ""
    toughness: int = 1
    current_health: int = 0
    horror: MonsterCheck | None = None
    damage: MonsterCheck | None = None
    epic: bool = False
    abilities: list[Any] = Field(default_factory=list)
    # Монстр напал из засады (op=ambush): в обычном бою он НЕ остаётся
    # на поле — сбрасывается по окончании боевого контакта (см. combat).
    ambush: bool = False
    # Устойчивость монстра (текст оборота карты: «Физическое/Магическое
    # сопротивление» / «... устойчивость»). Влияет на бонусы имущества в
    # бою (см. effect_hooks.inventory_combat_bonus):
    # - physical_resistance: работают только бонусы заклинаний/волшебного;
    # - magical_resistance: нельзя бонусы заклинаний и волшебного имущества.
    physical_resistance: bool = False
    magical_resistance: bool = False


class GateToken(BaseModel):
    """Жетон врат (стопка/сброс): локация на лице и знак знамения.

    `location_id` — локация, указанная на лицевой стороне жетона.
    `face_up` — жетон перевёрнут лицом вверх прямо в стопке (эффекты
    Мира грёз): лежит так, пока жетон не возьмут из стопки или стопку
    не перемешают (`tokens.shuffle_gate_stack`).
    """

    model_config = ConfigDict(extra="allow")

    location_id: str
    symbol: str = ""
    # В JSON пишется только при True (лицом вверх в стопке Мира грёз)
    face_up: bool = Field(default=False, exclude_if=lambda v: not v)


class DreamPortal(BaseModel):
    """Жетон портала в Мир грёз (`GameState.portals`).

    `location_id` — локация основного поля, где лежит портал;
    `dreamlands_location_id` — локация Мира грёз, указанная на жетоне
    портала: связана с `location_id` местным путём, а врата с локации
    портала открываются именно там (см. engine/portals.py).
    """

    model_config = ConfigDict(extra="allow")

    location_id: str
    dreamlands_location_id: str


class ClueToken(BaseModel):
    """Жетон улики (банк/сброс): на лицевой стороне указана локация."""

    model_config = ConfigDict(extra="allow")

    location_id: str


class Gate(BaseModel):
    """Открытые врата на поле (Game.state["gates"]).

    `symbol` — символ древнего знака (совпадает с omen_symbol).
    `token_location_id` — локация жетона врат, из которого открыты врата
    (None — врата открыты без жетона, напр. в тестовых состояниях).
    """

    model_config = ConfigDict(extra="allow")

    location_id: str
    symbol: str = ""
    token_location_id: str | None = None


class ClueOnBoard(BaseModel):
    """Улика на поле (Game.state["clues_on_board"]).

    `location_id` — где лежит улика; `token_location_id` — локация,
    указанная на лицевой стороне жетона (для возврата в сброс при
    сбросе/получении; может отличаться, если улику выложили в
    конкретную локацию, игнорируя лицо).
    """

    model_config = ConfigDict(extra="allow")

    location_id: str
    token_location_id: str = ""


class GrantedAction(BaseModel):
    """Выданное дополнительное действие (кредит в `TurnState.granted_actions`).

    `count` — сколько действий осталось; `action` — ограничение на вид
    действия (None — любое; например, «acquire»); `skill`/`modifier` —
    временный модификатор навыка на время этого действия (Дженни Барнс:
    +2 Общение при приобретении активов).
    """

    model_config = ConfigDict(extra="allow")

    count: int = 1
    action: str | None = None
    skill: str | None = None
    modifier: int | None = None


class TurnState(BaseModel):
    """Прогресс фаз/ходов (Game.state["turn"])."""

    model_config = ConfigDict(extra="allow", use_enum_values=True)

    phase: Phase | Literal[""] = ""
    active_player_id: int | None = None
    actions_done: list[str] = Field(default_factory=list)
    passed: list[int] = Field(default_factory=list)
    # Выданные дополнительные действия (player_id -> список GrantedAction):
    # Чарли Кейн / Дженни Барнс / эффекты «немедленно совершить действие».
    granted_actions: dict[int, list[GrantedAction]] = Field(
        default_factory=dict)


T = TypeVar("T")


class Deck(BaseModel, Generic[T]):
    """Колода: неоткрытые элементы + сброс (единая модель для колод и жетонов).

    `cards` — ещё НЕ открытые элементы; порядок = порядок вытягивания:
    `cards[0]` — верх, `cards[-1]` — низ (для двусторонних колод —
    заклинания/состояния/уникальные активы — случайная карта берётся с
    низа, лицо верхней при этом видно).

    `discard` — сброс лицом вверх (последняя сброшенная карта — в конце),
    его можно просматривать/искать по правилам. Когда `cards` пусты,
    сброс перемешивается и становится новой колодой.

    Используется и для карт (`Deck[int]` — id карт), и для жетонов:
    `Deck[GateToken]` — стопка врат, `Deck[ClueToken]` — банк улик
    (те же правила «верх/сброс/перетасовка при исчерпании»).

    Раньше в модели был `index` («сколько уже вытянуто» из общего списка):
    это смешивало неоткрытые и вытянутые карты и позволяло поиску вернуть
    уже вытянутую карту. Старых партий нет — формат сразу новый.
    """

    model_config = ConfigDict(extra="forbid")

    cards: list[T] = Field(default_factory=list)
    discard: list[T] = Field(default_factory=list)

    # --- Операции с колодой ---

    def reshuffle(self, rng) -> bool:
        """Если неоткрытых карт нет — сброс становится колодой. True — тасовали."""
        if self.cards or not self.discard:
            return False
        self.cards = list(self.discard)
        self.discard = []
        rng.shuffle(self.cards)
        return True

    def take_top(self, rng) -> T | None:
        """Берёт верхний элемент (cards[0]); при исчерпании тасует сброс."""
        self.reshuffle(rng)
        return self.cards.pop(0) if self.cards else None

    def take_bottom(self, rng) -> T | None:
        """Берёт нижний элемент (cards[-1]) — для двусторонних колод."""
        self.reshuffle(rng)
        return self.cards.pop() if self.cards else None

    def take_by_id(self, card_id: int) -> bool:
        """Забирает конкретную карту из неоткрытых или сброса. True — найдена."""
        if card_id in self.cards:
            self.cards.remove(card_id)
            return True
        if card_id in self.discard:
            self.discard.remove(card_id)
            return True
        return False

    def take_at(self, index: int) -> T | None:
        """Забирает элемент по индексу из неоткрытых (cards). None — нет."""
        if 0 <= index < len(self.cards):
            return self.cards.pop(index)
        return None

    def peek_top(self, count: int) -> list[T]:
        """Верхние `count` элементов без извлечения (копия списка)."""
        return list(self.cards[:max(0, int(count))])

    def put_top(self, item: T) -> None:
        """Кладёт элемент на верх колоды (cards[0])."""
        self.cards.insert(0, item)

    def put_bottom(self, item: T) -> None:
        """Кладёт элемент под низ колоды (cards[-1])."""
        self.cards.append(item)

    def ensure_cards(self, count: int, rng) -> None:
        """Добирает cards до `count` из сброса (перемешанным) ПОД низ.

        Правило для эффектов, которым нужно несколько верхних элементов
        (напр. посмотреть 2 верхних жетона врат): если в колоде не хватает,
        перемешайте сброс и положите его под низ колоды.
        """
        need = max(0, int(count) - len(self.cards))
        if need <= 0 or not self.discard:
            return
        extra = list(self.discard)
        self.discard = []
        rng.shuffle(extra)
        self.cards.extend(extra)

    def is_empty(self) -> bool:
        """Нет ни неоткрытых карт, ни сброса."""
        return not self.cards and not self.discard


# Число или ссылка "$ctx.x"/"$choice.x" (разметка цены «можете»).
# Ссылки в цене разрешаются в `effects._op_optional` ДО сохранения
# pending, поэтому в `Game.state` попадают только числа.
CostAmount = int | Annotated[str, Field(pattern=r"^\$")]


class OptionalCost(BaseModel):
    """Цена необязательного шага (`op=optional`, `PendingChoice.cost`).

    `None` означает «цены нет»; 0 — явно указанный ноль (`paid=True`).
    `clues` — потратить улики, `focus` — собранность, `resources` —
    жетоны ресурсов («можете потратить 1 ресурс, чтобы …»: 1242, 1248);
    `item_type` — сбросить 1 предмет указанного вида (заклинание и т.п.);
    `subtype` — уточнение предмета по признаку («Союзник», «оружие»,
    «Ореол»; см. `traits.parse_traits`). Если подходящего предмета нет,
    шаг не предлагается.

    Количества цены могут быть ссылками `$ctx.*` (например, «потратить
    улики в количестве, равном половине [число сыщиков]»: контакт слуха
    3042/3047/3048/3050) — в движке они разрешаются до проверки цены и
    до записи pending, так что в `Game.state` остаются числа.
    """

    model_config = ConfigDict(extra="allow", use_enum_values=True)

    clues: CostAmount | None = None
    focus: CostAmount | None = None
    resources: CostAmount | None = None
    # Цена здоровьем/рассудком («теряет здоровье, равное …»): при
    # `joint=true` платит группа (см. `OptionalStep.joint_exclude_self`;
    # 3154 «Вместе мы выстоим»), иначе — сам сыщик.
    health: CostAmount | None = None
    sanity: CostAmount | None = None
    item_type: ItemType | None = None
    subtype: TraitTag | None = None


class CombatResume(BaseModel):
    """Данные продолжения боя после реакции (`PendingChoice.resume`).

    `stage` — где остановились (ужас/ущерб); `token_id` — монстр;
    `loss` — сколько потери ещё под угрозой.
    """

    model_config = ConfigDict(extra="allow")

    kind: Literal["combat"] = "combat"
    stage: Literal["horror", "damage"]
    token_id: int
    loss: int = 0
    # Способность монстра запретила проверку ущерба (например, 3628)
    skip_damage: bool = False


class EffectLossResume(BaseModel):
    """Данные продолжения потери вне боя (`PendingChoice.resume`).

    `target_player_id` — кто теряет; `event` — health_lost/sanity_lost.
    """

    model_config = ConfigDict(extra="allow")

    kind: Literal["effect_loss"] = "effect_loss"
    target_player_id: int
    event: str


# Данные продолжения — union по полю kind (см. ниже после моделей).
class CheckOffer(BaseModel):
    """Вариант переброса кубиков в приостановленной проверке.

    Собирается из карт инвентаря (`op=reroll_dice`), правила улик и
    правила собранности. `kind`: `"card"` — способность карты
    (одноразовая в рамках проверки), `"clue"` — потратить улику,
    `"focus"` — потратить жетон собранности (1 жетон — переброс 1 кубика,
    можно тратить любое число жетонов). `mode`: `"one"` (N худших
    промахов), `"any"` (все промахи), `"match"` (пара промахов с
    одинаковым значением). `cost`/`discard_self` — цена, показывается
    игроку и списывается при согласии.
    """

    model_config = ConfigDict(extra="allow", use_enum_values=True)

    id: str
    label: str = ""
    description: str = ""
    kind: Literal["card", "clue", "focus"] = "card"
    card_id: int | None = None
    amount: int = 1
    mode: Literal["one", "any", "match"] = "one"
    cost: OptionalCost | None = None
    discard_self: bool = False
    once_per_round: bool = False


class PendingCheck(BaseModel):
    """Состояние проверки, приостановленной ради выбора перебросов.

    Хранится в `PendingChoice.check` (`kind="check_reroll"`): кубики,
    порог успеха, доступные варианты перебросов и лог. `used` —
    использованные опции карт (в рамках одной проверки), `combat` —
    проверка идёт в бою (для сбора опций).
    """

    model_config = ConfigDict(extra="allow", use_enum_values=True)

    player_id: int
    skill: str = ""
    dice: list[int] = Field(default_factory=list)
    dice_count: int = 0
    success_min: int = 5
    dice_per_clue: int = 1
    rerolls_used: int = 0
    clues_spent: int = 0
    reroll_log: list[tuple[int, int, int]] = Field(default_factory=list)
    offers: list[CheckOffer] = Field(default_factory=list)
    used: list[str] = Field(default_factory=list)
    combat: bool = False
    use_options: list[str] = Field(default_factory=list)


class CheckActionResume(BaseModel):
    """Продолжение действия после проверки (`PendingChoice.resume`).

    `action` — "rest"/"acquire"; `payload` — аргументы действия;
    `use_options` — выбранные pre-flight опции. После завершения
    проверки сервис повторно вызывает действие с готовым результатом.
    """

    model_config = ConfigDict(extra="allow")

    kind: Literal["check_action"] = "check_action"
    action: str
    payload: dict[str, Any] = Field(default_factory=dict)
    use_options: list[str] = Field(default_factory=list)


class CheckCombatResume(BaseModel):
    """Продолжение боя после проверки (`PendingChoice.resume`).

    `stage` — где остановились (ужас/ущерб); `token_id` — монстр;
    `amount` — порог потери проверки (ужас/ущерб монстра);
    `from_damage_phase` — проверка ущерба идёт из продолжения после
    реакции на ужас (`_continue_damage_phase`).
    """

    model_config = ConfigDict(extra="allow")

    kind: Literal["check_combat"] = "check_combat"
    stage: Literal["horror", "damage"]
    token_id: int
    amount: int = 0
    use_options: list[str] = Field(default_factory=list)
    from_damage_phase: bool = False


# Данные продолжения — union по полю kind.
PendingResume = Annotated[
    Union[
        CombatResume, EffectLossResume, CheckActionResume, CheckCombatResume,
    ],
    Field(discriminator="kind"),
]


class PendingOption(BaseModel):
    """Опция «можете», предлагаемая игроку (pre-flight `pending kind="confirm"`).

    `id` — стабильный ключ (например, `passive:<owner_id>:bonus_dice`);
    `owner_id` — чей это выбор; `kind` — тип опции (`check_bonus`,
    `clue_to_sanity`, …); `label`/`description` — для UI; `data` — данные
    для применения (например, сколько кубиков и на какой навык).
    """

    model_config = ConfigDict(extra="allow")

    id: str
    owner_id: int
    kind: str = ""
    label: str = ""
    description: str = ""
    data: dict[str, Any] = Field(default_factory=dict)


class PendingIntent(BaseModel):
    """Намерение игрока, отложенное до ответов на pre-flight «можете».

    Действие/бой/контакт сначала спрашивает игроков о необязательных
    опциях (`PendingOption`), сохраняя намерение здесь. Когда все
    confirm-pending разрешены (`pending_ids` пуст), сервис выполняет
    намерение с выбранными `selected` (id опций).
    """

    model_config = ConfigDict(extra="allow")

    kind: Literal["action", "fight", "encounter"]
    actor_id: int
    # kind="action"
    action: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)
    # kind="fight"
    token_id: int | None = None
    # Сохранённый боевой pending (засада): переносится в намерение, чтобы
    # confirm-pending стал головой очереди.
    combat_pending: dict[str, Any] | None = None
    # kind="encounter"
    encounter_kind: str | None = None
    zone: str | None = None
    choice: dict[str, Any] = Field(default_factory=dict)
    # Собранные ответы
    selected: list[str] = Field(default_factory=list)
    pending_ids: list[str] = Field(default_factory=list)


class PendingVariant(BaseModel):
    """Вариант выбора ветки эффектов (`pending kind="choose_effect"`).

    `id` — стабильный ключ варианта (`"0"`, `"1"`, …); `label` — что
    увидит игрок; `steps` — сырой DSL-payload шагов варианта (валидируется
    движком эффектов при применении). Ответ — `/reaction` с
    `choice={"variant": N}`.
    """

    model_config = ConfigDict(extra="allow")

    id: str
    label: str = ""
    steps: list[dict[str, Any]] = Field(default_factory=list)


class PendingChoice(BaseModel):
    """Ожидающий выбор игрока (`state["pending_choices"][0]`).

    В `Game.state` хранится ОЧЕРЕДЬ таких выборов (`pending_choices`):
    голова (индекс 0) — текущий ожидаемый выбор. Если эффектов с выбором
    несколько (несколько засад/реакций/«можете…»), они становятся в
    очередь и разрешаются по одному.

    Один объект описывает все случаи «сервер ждёт ответа игрока»:
    - `kind="reaction"` — реакция `on_event` (защита от потери):
      `card_id`, `side`, `event`, `amount`, `target_player_id`,
      `monster_token_id`;
    - `kind="optional"` — необязательный шаг «можете …»:
      `steps` (что применить при согласии), `cost` (цена), `prompt`;
    - `kind="grant"` — передача действия (Этап 3, заглушка);
    - `kind="combat"` — немедленный бой из эффекта: `monster_token_id`,
      `player_id`; разрешается через `/fight`, а не `resolve`;
    - `kind="location"` — выбор локации игроком: `options` (допустимые
      id), `steps` (что применить с `$choice.location`), `prompt`.
    - `kind="skill"` — выбор навыка (улучшение или сброс жетона
      улучшения): `options` (имена навыков), `amount` (на сколько
      улучшить), `skill_action` (`"improve"`/`"lose"`), `prompt`;
    - `kind="player"` — выбор сыщика (например, кому передать действие):
      `options` (player_id строками), `steps` (что применить с
      `$choice.player_id`), `prompt`.
    - `kind="monster"` — выбор монстра на поле: `options` (token_id
      строками), `steps` (что применить с `$choice.monster_token_id`),
      `prompt`;
    - `kind="confirm"` — pre-flight выбор опций «можете»: `choices`
      (`PendingOption`), ответ `/reaction` с `choice={"selected": [...]}`;
    - `kind="gate_token"` — выбор верхнего жетона врат
      (`op=choose_gate_token`, Акачи): `choices` (`PendingOption`,
      id — индекс среди верхних жетонов), ответ `/reaction` с
      `choice={"gate_token": N}`.
    - `kind="gate_tokens"` — перекладка просмотренных верхних жетонов
      врат (`op=look_gate_tokens`): `choices` (`PendingOption`, id —
      индекс среди верхних жетонов), ответ `/reaction` с
      `choice={"gate_tokens_top": [...], "gate_tokens_bottom": [...]}`.
    - `kind="item"` — выбор карты из резерва («возьмите актив из
      резерва», `gain_item` с `from_reserve`): `options` (id карт
      строками), `choices` (`PendingOption` с названием/ценой), `steps`
      (что применить с `$choice.card_id`), `prompt`. Ответ — `/reaction`
      с `choice={"card_id": N}`.
    - `kind="items"` — множественный выбор предметов инвентаря
      («сбросьте сколько угодно своих вещей», `op=discard_items` с
      `select=true`): `options` (id карт строками), `choices`
      (`PendingOption` с названием/признаком), `steps` (что применить с
      `$choice.card_ids` — списком выбранных id карт), `prompt`. Пустой
      список допустим («может сбросить сколько угодно»). Ответ —
      `/reaction` с `choice={"card_ids": [...]}`.
    - `kind="choose_effect"` — выбор ветки эффектов («Разыграйте 1 эффект
      на свой выбор», `op=choose_effect`): `options` (индексы вариантов
      строками), `choices` (`PendingOption` с подписью), `variants`
      (`PendingVariant` — шаги каждого варианта). Ответ — `/reaction` с
      `choice={"variant": N}`.
    - `kind="gate"` — выбор одних открытых врат на поле (`op=choose_gate`):
      `options` (id локаций врат), `choices` (`PendingOption` с названием
      локации и знаком), `steps` (что применить с `$choice.location`).
      Ответ — `/reaction` с `choice={"location": "<id локации>"}`.
    - `kind="condition"` — выбор состояния сыщика (`op=discard_condition`
      `select=true`, 3013 «У всего есть цена»): `options` (имена
      состояний), `steps` (что применить с `$choice.condition`). Ответ —
      `/reaction` с `choice={"condition": "<имя состояния>"}`.
    - `kind="omen"` — выбор деления круга знамений (`op=set_omen`
      `choose=true`, 3011 «Доброе предзнаменование»): `options` (индексы
      делений 0..3 строками), `choices` (`PendingOption` с номером и
      знаком), `steps` (что применить с `$choice.omen`). Ответ —
      `/reaction` с `choice={"omen": N}`.
    - `kind="ongoing"` — выбор активной карты Мифа (`op=discard_ongoing`
      `select=true`, 3022 «Предложение»): `options` (id карт строками),
      `choices` (`PendingOption` с названием), `steps`. Ответ — `/reaction`
      с `choice={"ongoing_card_id": N}`; выбранная карта прекращается.
    - `kind="loss_split"` — распределение потери здоровья/рассудка
      (`op=lose_split`, 3084/3089): `amount` — суммарная потеря, ответ
      `choice={"health": X, "sanity": Y}` (X + Y = amount).
    - `kind="amount"` — выбор числа из диапазона (`op=discard_clues`
      `any=true`, 3089): `options` — числа строками (`"0".."N"`), `steps`
      применяются с `$choice.amount`.
    - `kind="items"` с `required_count` — выбрать нужно РОВНО столько карт
      («сбросьте половину … имущества», 3086).

    `source_card_id`/`ongoing_card_id`/`adventure_card_id` — карта-источник
    отложенных шагов (нужна `flip_self`/`discard_self` и `$ctx.*`-ссылкам):
    восстанавливаются в `EffectContext` при ответе игрока.

    `resume` — данные продолжения после ответа:
    - бой: `{"stage": "horror"|"damage", "token_id": ..., "loss": ...}`;
    - потеря вне боя: `{"kind": "effect_loss", "target_player_id": ...,
      "event": ...}`.

    `extra="allow"` — будущие поля не теряются при сериализации.
    """

    model_config = ConfigDict(extra="allow")

    id: str
    kind: Literal[
        "reaction", "optional", "grant", "combat", "location", "skill",
        "player", "monster", "confirm", "gate_token", "gate_tokens", "item",
        "items", "choose_effect", "gate", "condition", "check_reroll",
        "omen", "ongoing", "loss_split", "amount",
    ] = "reaction"
    # kind="optional": «сыщики совместно» — цена в уликах платится из
    # общего числа улик всех сыщиков (сначала ведущий, затем остальные;
    # 3007 «Всё напрасно», 3026 «Извне»).
    joint: bool = False
    # kind="optional": при `joint` отвечающий сыщик в оплате НЕ участвует
    # (платят только «остальные»: 3154 «Вместе мы выстоим»).
    joint_exclude_self: bool = False
    player_id: int
    card_id: int | None = None
    side: int = 0
    event: str | None = None
    amount: int = 0
    # kind="items": сколько карт нужно выбрать РОВНО (0 — любое число):
    # «сбросьте половину … имущества» (3086).
    required_count: int = 0
    # kind="skill": что сделать с выбранным навыком — "improve" (улучшить)
    # или "lose" (сбросить жетон улучшения, `op=lose_improvement`).
    skill_action: Literal["improve", "lose"] = "improve"
    target_player_id: int | None = None
    monster_token_id: int | None = None
    # kind="optional": шаги — сырой DSL-payload (валидируется движком
    # эффектов при применении; state_models не зависит от DSL-модуля).
    steps: list[dict[str, Any]] = Field(default_factory=list)
    cost: OptionalCost | None = None
    prompt: str = ""
    # kind="location": допустимые локации (стабильные id из world)
    options: list[str] = Field(default_factory=list)
    # Локация события (для отложенных шагов: take_clue, move и т.п.)
    location: str | None = None
    # kind="optional": что применить при ОТКАЗЕ («в противном случае»)
    else_steps: list[dict[str, Any]] = Field(default_factory=list)
    # kind="optional": пассивка «раз в раунд» (<op>), которую нужно
    # отметить использованной ТОЛЬКО при согласии игрока (Жаклин/Дженни:
    # «раз в раунд … можете …»).
    passive_op: str | None = None
    # kind="optional": карта, оборот которой игрок может посмотреть,
    # принимая решение (Жаклин: «посмотреть оборот взятой карты»).
    reveal_card_id: int | None = None
    # kind="confirm": предложенные опции «можете» (id в `options` тоже).
    choices: list[PendingOption] = Field(default_factory=list)
    # kind="choose_effect": варианты ветки эффектов (`PendingVariant`).
    variants: list[PendingVariant] = Field(default_factory=list)
    # kind="check_reroll": состояние приостановленной проверки (кубики,
    # доступные варианты перебросов).
    check: PendingCheck | None = None
    # Карта-источник отложенных шагов (для flip_self/discard_self и
    # `$ctx.*`-ссылок) — восстанавливается в EffectContext при ответе.
    source_card_id: int | None = None
    ongoing_card_id: int | None = None
    adventure_card_id: int | None = None
    # Выбранные pre-flight опции (для kind="optional": что разрешено в
    # отложенных шагах/оплате — например, замена улики рассудком).
    use_options: list[str] = Field(default_factory=list)
    # Послебоевые шаги засады: применяются по итогу боевого контакта
    # («если победили» / «в противном случае»). Ссылки `$ctx.*` в них
    # разрешаются при применении (контекст боя: player_id, location,
    # monster_token_id), а не заранее.
    victory_steps: list[dict[str, Any]] = Field(default_factory=list)
    otherwise_steps: list[dict[str, Any]] = Field(default_factory=list)
    # Данные продолжения (см. docstring класса)
    resume: PendingResume | None = None


class WorldLocation(BaseModel):
    """Локация карты мира (значение `GameState.world`).

    Ключ карты — стабильный id локации (lookup по хэшу).
    """

    model_config = ConfigDict(extra="allow", use_enum_values=True)

    id: str = ""
    name: str = ""
    kind: str = ""          # city | wild | space | mark
    type: LocationType | Literal[""] = ""   # city | wild | sea | ""
    decks: list[str] = Field(default_factory=list)
    linked_cards: list[int] = Field(default_factory=list)
    field: str = ""
    expansion: str = ""


class Expedition(BaseModel):
    """Жетон текущей экспедиции (`GameState.expedition`): где лежит."""

    model_config = ConfigDict(extra="allow")

    location_id: str = ""


class Ruins(BaseModel):
    """Жетон таинственных руин (`GameState.ruins`): где лежит."""

    model_config = ConfigDict(extra="allow")

    location_id: str = ""


class OngoingCard(BaseModel):
    """Активная карта Мифа — слух или процесс.

    Хранится в `GameState.rumors` / `GameState.processes`.
    `location_id` — локация слуха (для «В качестве контакта сыщик в …»;
    пусто, если локация не определяется/динамическая). `tokens` —
    жетоны на карте (улики/Древние/здоровье/рассудок).
    """

    model_config = ConfigDict(extra="allow")

    card_id: int
    name: str = ""
    kind: str = ""
    location_id: str = ""
    tokens: CardTokens = Field(default_factory=CardTokens)


class MythosCardRef(BaseModel):
    """Ссылка на карту в колоде мифов (`GameState.mythos_deck`)."""

    model_config = ConfigDict(extra="allow")

    card_id: int
    name: str = ""
    color: str | None = None
    difficulty: str | None = None
    stage: str | None = None


class ActiveMystery(BaseModel):
    """Текущая (активная) тайна партии (`MysteriesState.current`).

    `progress` — сколько жетонов/пунктов прогресса накоплено на тайне
    («приоткрыть тайну»). `target` — порог из разметки карты (None —
    порог не задан, тайна разгадывается явным `solve=True`).
    `is_final` — «последняя тайна» (открыта после пробуждения Древнего).
    """

    model_config = ConfigDict(extra="allow")

    card_id: int
    name: str = ""
    progress: int = 0
    target: int | None = None
    is_final: bool = False
    location_id: str = ""
    epic_monster_token_id: int | None = None


class SolvedMysteryRef(BaseModel):
    """Разгаданная тайна (элемент `MysteriesState.solved`)."""

    model_config = ConfigDict(extra="allow")

    card_id: int
    name: str = ""


class MysteriesState(BaseModel):
    """Состояние тайн партии (`Game.state["mysteries"]`).

    `required` — сколько тайн нужно разгадать для победы: берётся из
    листа Древнего («Если разгаданы N тайн, сыщики побеждают») и НЕ
    является константой (2 / 3 / 4 в зависимости от Древнего).
    `solved` — разгаданные тайны; `current` — активная тайна;
    `final_active` — Древний пробудился, идёт последняя тайна.
    """

    model_config = ConfigDict(extra="allow")

    required: int = 3
    solved: list[SolvedMysteryRef] = Field(default_factory=list)
    current: ActiveMystery | None = None
    final_active: bool = False


class CardRef(BaseModel):
    """Ссылка на карту в состоянии партии (id + имя)."""

    model_config = ConfigDict(extra="allow")

    card_id: int
    name: str = ""


class AdventureState(BaseModel):
    """Активное приключение партии (`Game.state["adventures"]`).

    `card_id`/`name` — текущая карта приключения; `series` — серия
    («Сны об Ином мире»), `stage` — этап («I»/«II»…); `location_id` —
    локация жетона приключения; `tokens` — жетоны на карте. Приключений
    может быть несколько одновременно (разные серии/дополнения).
    """

    model_config = ConfigDict(extra="allow")

    card_id: int
    name: str = ""
    series: str = ""
    stage: str = ""
    location_id: str = ""
    tokens: CardTokens = Field(default_factory=CardTokens)


class ElderTokensState(BaseModel):
    """Жетоны Древних и жетоны рассудка на листе (`Game.state["elder_tokens"]`).

    Жетоны Древних кладутся: на деления круга знамений (`omen`: индекс
    деления OMEN_SYMBOLS → количество), на деления шкалы безысходности
    (`doom`: значение шкалы → количество), в локации на поле
    (`locations`: id локации → количество) и «ваши жетоны Древних» у
    сыщиков (`investigators`: player_id → количество). Жетоны рассудка
    лежат на листе Древнего (`sheet_sanity`, Незапамятный).
    """

    model_config = ConfigDict(extra="allow")

    omen: dict[int, int] = Field(default_factory=dict)
    doom: dict[int, int] = Field(default_factory=dict)
    locations: dict[str, int] = Field(default_factory=dict)
    investigators: dict[int, int] = Field(default_factory=dict)
    sheet_sanity: int = 0


class GameState(BaseModel):
    """Корневая модель состояния партии.

    Единая точка чтения/записи Game.state. Покрывает все реально
    используемые поля; `extra="allow"` сохраняет прочие без потери.
    """

    model_config = ConfigDict(extra="allow")

    # Сыщики и поле (ключ — player_id; JSON пишет ключи строками)
    investigators: dict[int, InvestigatorState] = Field(default_factory=dict)
    monsters: list[Monster] = Field(default_factory=list)
    gates: list[Gate] = Field(default_factory=list)
    # Порталы в Мир грёз (дополнение dl): локация поля ↔ локация Мира грёз
    portals: list[DreamPortal] = Field(default_factory=list)
    clues_on_board: list[ClueOnBoard] = Field(default_factory=list)
    rumors: list[OngoingCard] = Field(default_factory=list)
    processes: list[OngoingCard] = Field(default_factory=list)

    # Трек безысходности и знак
    doom: int = 0
    omen: int = 0
    ancient_awakened: bool = False
    # Жетоны Древних (знамения/безысходность/локации/сыщики) и жетоны
    # рассудка на листе Древнего (см. engine/ancients.py).
    elder_tokens: ElderTokensState = Field(default_factory=ElderTokensState)
    # Прелюдия партии (выбранная при старте) и текущие приключения
    # (может быть несколько одновременно — из разных серий/дополнений)
    prelude: CardRef | None = None
    adventures: list[AdventureState] = Field(default_factory=list)
    # Бедствия («Разрушенные города»): колода бедствий и разрушенные города
    disaster_deck: Deck[int] = Field(default_factory=Deck)
    destroyed_cities: list[str] = Field(default_factory=list)

    # Жетоны (через обобщённый Deck): стопка врат (лицом вниз) + сброс
    # (лицом вверх) и банк улик (лицом вниз) + сброс. None — партия без
    # модели жетонов (legacy/тестовые state): тогда open_gate/place_clues
    # работают по упрощённым правилам.
    gate_deck: Deck[GateToken] | None = None
    clue_deck: Deck[ClueToken] | None = None

    # Ход
    turn: TurnState | None = None
    special_actions_used: list[int] = Field(default_factory=list)
    # Активированные в этом раунде активные способности имущества
    # (`trigger="on_activate"`, «Раз в раунд в фазу Действий …»):
    # card_id карт. Сбрасывается в phases._reset_round_flags.
    activated_cards: list[int] = Field(default_factory=list)
    # Использованные «раз в раунд» пассивки: ключи "player_id:op"
    # (сбрасываются в phases._reset_round_flags).
    passive_uses: list[str] = Field(default_factory=list)
    # Отложенное намерение игрока (действие/бой/контакт), ожидающее
    # ответов на pre-flight «можете» (см. engine/options.py).
    pending_intent: PendingIntent | None = None

    # Колоды
    # mythos_deck — ссылки на карты в порядке колоды (этапы I → II → III)
    mythos_deck: list[MythosCardRef] = Field(default_factory=list)
    mythos_index: int = 0
    # Тайны (Mysteries): колода тайн (Card.id) и состояние тайн партии;
    # порядок колоды скрыт от клиентов (см. services._public_state).
    mystery_deck: Deck[int] | None = None
    mysteries: MysteriesState | None = None
    # Итог партии по правилам ("victory"/"defeat"); партию завершает сервис.
    outcome: GameOutcome | None = None
    monster_deck: Deck[int] = Field(default_factory=Deck)
    condition_deck: Deck[int] = Field(default_factory=Deck)
    # Предметные колоды (фаза 2 колод): активы/артефакты/заклинания/
    # уникальные активы; резерв — 4 открытые карты активов.
    asset_deck: Deck[int] = Field(default_factory=Deck)
    artifact_deck: Deck[int] = Field(default_factory=Deck)
    spell_deck: Deck[int] = Field(default_factory=Deck)
    unique_deck: Deck[int] = Field(default_factory=Deck)
    asset_reserve: list[int] = Field(default_factory=list)
    encounter_decks: dict[EncounterDeck, Deck[int]] = Field(
        default_factory=dict)

    # Мир и экспедиция
    world: dict[str, WorldLocation] = Field(default_factory=dict)
    expedition: Expedition | None = None
    ruins: Ruins | None = None

    # Отложенные выборы/реакции (очередь; голова — текущий выбор)
    pending_choices: list[PendingChoice] = Field(default_factory=list)
