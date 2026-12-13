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
from typing import Annotated, Any, Literal, Union

from pydantic import (
    AliasChoices,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

# Навыки (совпадает с state.SKILL_NAMES)
SKILL_NAMES = ("Знания", "Общение", "Внимание", "Сила", "Воля")

# Поле локации: новый ключ `location_id`, старый `location` — совместимость.
LOCATION_ALIAS = AliasChoices("location_id", "location")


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
    """Предмет инвентаря, представленный КАРТОЙ.

    Актив, заклинание, артефакт, состояние — всё это карты, у них всегда
    есть `card_id`. `side` — активная сторона (0 лицо, 1 оборот).
    """

    model_config = ConfigDict(extra="allow")

    card_id: int
    name: str = ""
    side: int = 0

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


class TokenItem(BaseModel):
    """Базовый жетон инвентаря (НЕ карта — нет card_id).

    Общие поля для всех жетонов. Конкретные виды — наследники:
    `TicketItem` (билет), `ClueItem` (улика), `FocusItem` (собранность).
    """

    model_config = ConfigDict(extra="allow")


class TicketItem(TokenItem):
    """Билет: жетон транспорта. `transport` — "train" | "ship"."""

    transport: Literal["train", "ship"]


class ClueItem(TokenItem):
    """Улика: жетон с id локации, куда она выкладывается."""

    location_id: str = Field(
        validation_alias=LOCATION_ALIAS
    )


class FocusItem(TokenItem):
    """Собранность: жетон без дополнительных свойств."""


class Inventory(BaseModel):
    """Инвентарь сыщика: корзины карт + жетоны.

    Ресурсы (деньги) здесь НЕ хранятся: они получаются при приобретении
    активов и сразу тратятся на покупку (временная валюта в рамках
    действия).
    """

    model_config = ConfigDict(extra="allow")

    assets: list[CardItem] = Field(default_factory=list)
    spells: list[CardItem] = Field(default_factory=list)
    artifacts: list[CardItem] = Field(default_factory=list)
    conditions: list[CardItem] = Field(default_factory=list)
    tickets: list[TicketItem] = Field(default_factory=list)
    clues: list[ClueItem] = Field(default_factory=list)
    focus: list[FocusItem] = Field(default_factory=list)

    @field_validator("clues", mode="before")
    @classmethod
    def _coerce_clues(cls, v: Any) -> Any:
        """Legacy: улики хранились счётчиком (int) → список ClueItem.

        Номер локации у старых улик неизвестен — ставим пустую строку.
        """
        if isinstance(v, int):
            return [{"location": ""} for _ in range(max(0, v))]
        return v

    @field_validator("focus", mode="before")
    @classmethod
    def _coerce_focus(cls, v: Any) -> Any:
        """Legacy: собранность хранилась счётчиком (int) → список FocusItem."""
        if isinstance(v, int):
            return [{} for _ in range(max(0, v))]
        return v

    @field_validator("tickets", mode="before")
    @classmethod
    def _coerce_tickets(cls, v: Any) -> Any:
        """Legacy: билеты хранились списком строк ("train"/"ship")."""
        if isinstance(v, list):
            return [
                {"transport": x} if isinstance(x, str) else x
                for x in v
            ]
        return v

    @field_validator("assets", "spells", "artifacts", "conditions", mode="before")
    @classmethod
    def _coerce_card_items(cls, v: Any) -> Any:
        """Приводит элементы корзины карт к формату CardItem.

        Поддерживает legacy-формат, где состояние хранилось СТРОКОЙ
        (`"Долг"`, `"Проклятие"`): строка → {"name": строка}. Но у карты
        обязателен card_id, поэтому строку без card_id отбрасываем
        (такие данные некорректны — состояние всегда карта).
        """
        if v is None:
            return []
        result = []
        for item in v:
            if isinstance(item, str):
                # Legacy-строка без card_id — некорректна, пропускаем
                continue
            result.append(item)
        return result


    # --- Работа с состояниями (единый формат CardItem) ---

    def has_condition(self, name: str) -> bool:
        """Есть ли состояние с данным именем."""
        return any(c.name == name for c in self.conditions)

    def add_condition(
        self, name: str, *, card_id: int, side: int = 0
    ) -> CardItem:
        """Добавляет состояние (карту). Возвращает добавленный элемент."""
        item = CardItem(card_id=card_id, name=name, side=side)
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
        """Добавляет жетоны собранности."""
        for _ in range(max(0, count)):
            self.focus.append(FocusItem())

    def spend_focus(self, count: int) -> None:
        """Убирает жетоны собранности. Ошибка, если не хватает."""
        if len(self.focus) < count:
            raise ValueError("Недостаточно собранности")
        del self.focus[:count]


class InvestigatorState(BaseModel):
    """Состояние сыщика в партии."""

    model_config = ConfigDict(extra="allow")

    card_id: int | None = None
    name: str = ""
    location_id: str = Field(default="", validation_alias=LOCATION_ALIAS)
    health: int = 0
    max_health: int = 0
    sanity: int = 0
    max_sanity: int = 0
    skills: dict[str, int] = Field(default_factory=dict)
    skill_modifiers: dict[str, int] = Field(default_factory=dict)
    inventory: Inventory = Field(default_factory=Inventory)
    defeated: bool = False
    delayed: bool = False
    local_actions_used: list[str] = Field(default_factory=list)
    local_paths_used: bool = False


class MonsterCheck(BaseModel):
    """Проверка ужаса/ущерба монстра: навык, модификатор, величина.

    `skill` — любой навык (Воля, Сила, …); `amount` — потеря при провале
    (недостача успехов). Используется в `Monster` и в DSL
    (`spawn_monster`).
    """

    model_config = ConfigDict(extra="allow")

    skill: str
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
    location_id: str = Field(default="", validation_alias=LOCATION_ALIAS)
    toughness: int = 1
    current_health: int = 0
    horror: MonsterCheck | None = None
    damage: MonsterCheck | None = None
    epic: bool = False
    abilities: list[Any] = Field(default_factory=list)


class Gate(BaseModel):
    """Открытые врата на поле (Game.state["gates"]).

    `symbol` — символ древнего знака (совпадает с omen_symbol).
    """

    model_config = ConfigDict(extra="allow")

    location_id: str = Field(validation_alias=LOCATION_ALIAS)
    symbol: str = ""


class ClueOnBoard(BaseModel):
    """Улика на поле (Game.state["clues_on_board"])."""

    model_config = ConfigDict(extra="allow")

    location_id: str = Field(validation_alias=LOCATION_ALIAS)


class TurnState(BaseModel):
    """Прогресс фаз/ходов (Game.state["turn"])."""

    model_config = ConfigDict(extra="allow")

    phase: str = ""
    active_player_id: int | None = None
    actions_done: list[str] = Field(default_factory=list)
    passed: list[int] = Field(default_factory=list)


class Deck(BaseModel):
    """Перемешанная колода: список id карт и указатель текущей.

    Используется для monster_deck, condition_deck и каждой колоды
    контактов (encounter_decks[<code>]). mythos_deck — отдельно (список
    карт-словарей, см. GameState).
    """

    model_config = ConfigDict(extra="allow")

    cards: list[int] = Field(default_factory=list)
    index: int = 0


class OptionalCost(BaseModel):
    """Цена необязательного шага (`op=optional`, `PendingChoice.cost`).

    `None` означает «цены нет»; 0 — явно указанный ноль (`paid=True`).
    """

    model_config = ConfigDict(extra="allow")

    clues: int | None = None
    focus: int | None = None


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


class EffectLossResume(BaseModel):
    """Данные продолжения потери вне боя (`PendingChoice.resume`).

    `target_player_id` — кто теряет; `event` — health_lost/sanity_lost.
    """

    model_config = ConfigDict(extra="allow")

    kind: Literal["effect_loss"] = "effect_loss"
    target_player_id: int
    event: str


# Данные продолжения — union по полю kind.
PendingResume = Annotated[
    Union[CombatResume, EffectLossResume],
    Field(discriminator="kind"),
]


class PendingChoice(BaseModel):
    """Ожидающий выбор игрока (`state["pending_choice"]`).

    Один объект описывает все случаи «сервер ждёт ответа игрока»:
    - `kind="reaction"` — реакция `on_event` (защита от потери):
      `card_id`, `side`, `event`, `amount`, `target_player_id`,
      `monster_token_id`;
    - `kind="optional"` — необязательный шаг «можете …»:
      `steps` (что применить при согласии), `cost` (цена), `prompt`;
    - `kind="grant"` — передача действия (Этап 3, заглушка).

    `resume` — данные продолжения после ответа:
    - бой: `{"stage": "horror"|"damage", "token_id": ..., "loss": ...}`;
    - потеря вне боя: `{"kind": "effect_loss", "target_player_id": ...,
      "event": ...}`.

    `extra="allow"` — будущие поля не теряются при сериализации.
    Старый ключ `state["pending_reaction"]` хранит тот же объект
    (обратная совместимость, см. `reactions.get_pending`).
    """

    model_config = ConfigDict(extra="allow")

    id: str
    kind: Literal["reaction", "optional", "grant"] = "reaction"
    player_id: int
    card_id: int | None = None
    side: int = 0
    event: str | None = None
    amount: int = 0
    target_player_id: int | None = None
    monster_token_id: int | None = None
    # kind="optional": шаги — сырой DSL-payload (валидируется движком
    # эффектов при применении; state_models не зависит от DSL-модуля).
    steps: list[dict[str, Any]] = Field(default_factory=list)
    cost: OptionalCost | None = None
    prompt: str = ""
    # Данные продолжения (см. docstring класса)
    resume: PendingResume | None = None


class WorldLocation(BaseModel):
    """Локация карты мира (значение `GameState.world` по имени).

    Ключ карты — имя локации (lookup по хэшу), значение — эта модель.
    """

    model_config = ConfigDict(extra="allow")

    id: str = ""
    name: str = ""
    kind: str = ""          # city | wild | space | mark
    type: str = ""          # city | wild | sea | ""
    decks: list[str] = Field(default_factory=list)
    linked_cards: list[int] = Field(default_factory=list)
    field: str = ""
    expansion: str = ""


class Expedition(BaseModel):
    """Жетон текущей экспедиции (`GameState.expedition`): где лежит."""

    model_config = ConfigDict(extra="allow")

    location_id: str = Field(default="", validation_alias=LOCATION_ALIAS)


class Ruins(BaseModel):
    """Жетон таинственных руин (`GameState.ruins`): где лежит."""

    model_config = ConfigDict(extra="allow")

    location_id: str = Field(default="", validation_alias=LOCATION_ALIAS)


class OngoingCard(BaseModel):
    """Активная карта Мифа — слух или процесс.

    Хранится в `GameState.rumors` / `GameState.processes`.
    """

    model_config = ConfigDict(extra="allow")

    card_id: int
    name: str = ""
    kind: str = ""
    location_id: str = Field(default="", validation_alias=LOCATION_ALIAS)


class MythosCardRef(BaseModel):
    """Ссылка на карту в колоде мифов (`GameState.mythos_deck`)."""

    model_config = ConfigDict(extra="allow")

    card_id: int
    name: str = ""
    color: str | None = None
    difficulty: str | None = None
    stage: str | None = None


class GameState(BaseModel):
    """Корневая модель состояния партии.

    Единая точка чтения/записи Game.state. Покрывает все реально
    используемые поля; `extra="allow"` сохраняет прочие без потери.
    """

    model_config = ConfigDict(extra="allow")

    @field_validator("world", mode="before")
    @classmethod
    def _normalize_world(cls, value: Any) -> Any:
        """Карта мира: ключ — id локации (legacy — имя).

        id берём из значения (`id`), иначе — из ключа. В значение всегда
        прописываем `id` (нужно, чтобы хелперы не зависели от ключа).
        """
        if not value:
            return {}
        result: dict[str, Any] = {}
        for key, place in value.items():
            if isinstance(place, dict):
                raw = dict(place)
            elif hasattr(place, "model_dump"):
                raw = place.model_dump()
            else:
                continue
            location_id = str(raw.get("id") or key)
            raw["id"] = location_id
            raw.setdefault("name", "")
            result[location_id] = raw
        return result

    @model_validator(mode="after")
    def _normalize_location_ids(self) -> "GameState":
        """Legacy-состояния: значения-имена локаций → стабильные id."""
        if not self.world:
            return self
        by_name = {
            loc.name: location_id
            for location_id, loc in self.world.items()
            if loc.name
        }

        def to_id(value: str) -> str:
            return by_name.get(value, value) if value else value

        for inv in self.investigators.values():
            inv.location_id = to_id(inv.location_id)
        for monster in self.monsters:
            monster.location_id = to_id(monster.location_id)
        for gate in self.gates:
            gate.location_id = to_id(gate.location_id)
        for clue in self.clues_on_board:
            clue.location_id = to_id(clue.location_id)
        if self.expedition is not None:
            self.expedition.location_id = to_id(self.expedition.location_id)
        if self.ruins is not None:
            self.ruins.location_id = to_id(self.ruins.location_id)
        for card in (*self.rumors, *self.processes):
            card.location_id = to_id(card.location_id)
        return self

    # Сыщики и поле (ключ — player_id; JSON пишет ключи строками)
    investigators: dict[int, InvestigatorState] = Field(default_factory=dict)
    monsters: list[Monster] = Field(default_factory=list)
    gates: list[Gate] = Field(default_factory=list)
    clues_on_board: list[ClueOnBoard] = Field(default_factory=list)
    rumors: list[OngoingCard] = Field(default_factory=list)
    processes: list[OngoingCard] = Field(default_factory=list)

    # Трек безысходности и знак
    doom: int = 0
    omen: int = 0
    ancient_awakened: bool = False
    gates_exhausted: bool = False

    # Ход
    turn: TurnState | None = None
    special_actions_used: list[int] = Field(default_factory=list)

    # Колоды
    # mythos_deck — ссылки на карты в порядке колоды (этапы I → II → III)
    mythos_deck: list[MythosCardRef] = Field(default_factory=list)
    mythos_index: int = 0
    monster_deck: Deck = Field(default_factory=Deck)
    condition_deck: Deck = Field(default_factory=Deck)
    encounter_decks: dict[EncounterDeck, Deck] = Field(default_factory=dict)

    # Мир и экспедиция
    world: dict[str, WorldLocation] = Field(default_factory=dict)
    expedition: Expedition | None = None
    ruins: Ruins | None = None

    # Отложенные выборы/реакции
    pending_choice: PendingChoice | None = None
    # Старый ключ-зеркало (обратная совместимость; тот же объект)
    pending_reaction: PendingChoice | None = None
