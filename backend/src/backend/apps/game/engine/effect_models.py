"""Pydantic-модели DSL эффектов карт (op-операции и условия).

Эффект карты — JSON:
    {"trigger": "on_rest", "steps": [{"op": "restore", "health": 1}]}
или двусторонний: {"front": {...}, "back": {...}}.

Здесь структура описана моделями:
- `CardEffect` / `EffectSide` — эффект карты (front/back или плоский);
- `Step` — рекурсивный дискриминированный union шагов по полю `op`;
- `Condition` — union условий по полю `type` (для `op=if`);
- `Branch` — ветка по числу успехов/кубику;
- `OptionalCost` — цена необязательного шага.

Зачем: ловить опечатки в `op`/полях и расхождения форматов на входе
(админка, импорт, `mark_effects`), затем перевести движок на эти модели.

Ссылки вида `$ctx.x` / `$choice.x` в разметке — строки; поэтому поля,
куда можно передать ссылку, типизированы как `int | str`.

На переходный период `extra="allow"` остался только у `SideMeta`
(ленивый взгляд на метаданные стороны). `StepBase`/`EffectSide`/
`CardEffect`/`ConditionBase`/`Branch` — `extra="forbid"`: неизвестные
поля в разметке теперь ошибка валидации.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal, Union

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    TypeAdapter,
    ValidationError,
    model_validator,
)

from apps.game.engine.state_models import (
    CardTokenKind,
    ConditionCode,
    ItemType,
    LocationType,
    MonsterCheck,
    OptionalCost,
    Skill,
    Transport,
)
from apps.game.engine.traits import (
    ConditionCategory,
    SpellKind,
    TraitTag,
)
from apps.game.engine.triggers import EffectTrigger

# Кто цель шага: сам сыщик, другой, активный (или явный player_id).
# Допускается ссылка `$ctx.x` / `$choice.x` (например, ближайший сыщик,
# найденный шагом `nearest_location` с `store_player_as`).
Target = Literal["self", "other", "active"] | int | str
# Число/идентификатор или ссылка "$ctx.x" / "$choice.x" из разметки.
# Строка-ссылка обязана начинаться с `$`: произвольный текст («много»)
# — ошибка валидации, а не тихий ноль в движке.
Ref = int | Annotated[str, Field(pattern=r"^\$")]



class ConditionBase(BaseModel):
    """База условия (`op=if`): общее поле цели."""

    model_config = ConfigDict(extra="forbid", use_enum_values=True)

    target: Target = "self"


class AllCondition(ConditionBase):
    """Истинно, если истинны ВСЕ вложенные условия (type=all)."""

    type: Literal["all"] = "all"
    of: list["Condition"] = Field(default_factory=list)


class AnyCondition(ConditionBase):
    """Истинно, если истинно ХОТЯ БЫ ОДНО условие (type=any)."""

    type: Literal["any"] = "any"
    of: list["Condition"] = Field(default_factory=list)


class NotCondition(ConditionBase):
    """Отрицание вложенного условия (type=not)."""

    type: Literal["not"] = "not"
    of: "Condition"


class HasConditionCondition(ConditionBase):
    """У сыщика есть состояние с данным именем (type=has_condition)."""

    type: Literal["has_condition"] = "has_condition"
    name: str


class NoConditionCondition(ConditionBase):
    """У сыщика НЕТ состояния с данным именем (type=no_condition)."""

    type: Literal["no_condition"] = "no_condition"
    name: str


class HasAnyConditionCondition(ConditionBase):
    """У сыщика есть любое из перечисленных состояний (type=has_any_condition)."""

    type: Literal["has_any_condition"] = "has_any_condition"
    names: list[str] = Field(default_factory=list)


class HasItemCondition(ConditionBase):
    """У сыщика есть предмет (card_id, подтип или хотя бы один такого типа).

    `subtype` — фильтр по признаку (категория/подтип, напр. «Оружие»,
    «Союзник»): «имеющий оружие» (3020), «есть хотя бы 1 актив-союзник»
    (3031). Проверяется по всем предметам корзины `item_type`.
    """

    type: Literal["has_item"] = "has_item"
    item_type: ItemType
    card_id: int | None = None
    subtype: TraitTag | None = None


class CluesAtLeastCondition(ConditionBase):
    """У сыщика не меньше N улик (type=clues_at_least)."""

    type: Literal["clues_at_least"] = "clues_at_least"
    amount: int


class ConditionsAtLeastCondition(ConditionBase):
    """У сыщика не меньше N состояний (type=conditions_at_least).

    `subtype` — фильтр по категории состояния (необязательно): «есть хотя
    бы одно безумие» и т.п. Пусто — считаются все состояния.
    Нужно для «можете взять «Долг», чтобы сбросить 1 состояние» (3013).
    """

    type: Literal["conditions_at_least"] = "conditions_at_least"
    amount: int
    subtype: ConditionCategory | None = None


class LocationTypeCondition(ConditionBase):
    """Локация сыщика указанного типа: city/wild/sea (type=location_type)."""

    type: Literal["location_type"] = "location_type"
    value: LocationType


class InLocationCondition(ConditionBase):
    """Сыщик в указанной локации (type=in_location)."""

    type: Literal["in_location"] = "in_location"
    location: str


class InNeighborLocationCondition(ConditionBase):
    """Сыщик в соседней с указанной локации (type=in_neighbor_location)."""

    type: Literal["in_neighbor_location"] = "in_neighbor_location"
    location: str


class HealthBelowCondition(ConditionBase):
    """Здоровье сыщика ниже N (type=health_below)."""

    type: Literal["health_below"] = "health_below"
    amount: int


class SanityBelowCondition(ConditionBase):
    """Рассудок сыщика ниже N (type=sanity_below)."""

    type: Literal["sanity_below"] = "sanity_below"
    amount: int


class SkillAtLeastCondition(ConditionBase):
    """Навык сыщика не ниже N (type=skill_at_least)."""

    type: Literal["skill_at_least"] = "skill_at_least"
    skill: Skill
    amount: int


class LocationHasGateCondition(ConditionBase):
    """В локации есть врата (type=location_has_gate)."""

    type: Literal["location_has_gate"] = "location_has_gate"
    location: str | None = None


class LocationHasClueCondition(ConditionBase):
    """В локации есть улика (type=location_has_clue)."""

    type: Literal["location_has_clue"] = "location_has_clue"
    location: str | None = None


class MonstersInLocationCondition(ConditionBase):
    """В локации есть монстры (type=monsters_in_location).

    `name` — фильтр по имени монстра (напр. «Культист»); `gate_location` —
    искать в ЛЮБОЙ локации с вратами (игнорируя `location`), нужно для
    действий вроде «сбросьте монстра из локации с вратами».
    """

    type: Literal["monsters_in_location"] = "monsters_in_location"
    location: str | None = None
    name: str = ""
    gate_location: bool = False


class DoomAtMostCondition(ConditionBase):
    """Безысходность не выше N (type=doom_at_most)."""

    type: Literal["doom_at_most"] = "doom_at_most"
    amount: int


class RoundAtLeastCondition(ConditionBase):
    """Номер раунда не меньше N (type=round_at_least)."""

    type: Literal["round_at_least"] = "round_at_least"
    amount: int


class CtxSetCondition(ConditionBase):
    """В контексте шага есть непустое значение поля (type=ctx_set).

    Нужно для «мягких» шагов: например, `nearest_location` может ничего
    не найти (`store_player_as` пуст) — тогда зависимые шаги пропускаем.
    """

    type: Literal["ctx_set"] = "ctx_set"
    field: str


class CtxEqualsCondition(ConditionBase):
    """Поле контекста равно значению (type=ctx_equals).

    Например, ветвление контакта по зоне:
    `{"type": "ctx_equals", "field": "zone", "value": "Море"}`.
    `value` может быть ссылкой (`$choice.symbol` и т.п.).
    """

    type: Literal["ctx_equals"] = "ctx_equals"
    field: str
    value: str


class CtxAtLeastCondition(ConditionBase):
    """Числовое поле контекста не меньше N (type=ctx_at_least).

    Например, «каждый сыщик, потерявший рассудок из-за этого эффекта»
    (3018 «Предательская магия»): шаг `lose` кладёт ФАКТИЧЕСКИ
    потерянные здоровье и рассудок в `ctx.lost_health` / `ctx.lost_sanity`
    (с учётом реакций и ограничения текущим запасом), поэтому условие
    `{"type": "ctx_at_least", "field": "lost_sanity", "amount": 1}`
    отбирает именно тех, кто рассудок потерял.
    """

    type: Literal["ctx_at_least"] = "ctx_at_least"
    field: str
    # `amount` может быть ссылкой `$ctx.*` — сравнение двух полей контекста
    # («улики на карте ≥ половины [число сыщиков]»: 3171 «Кошмарные сны»).
    amount: int | Ref


class OmenSymbolMatchesCondition(ConditionBase):
    """Знак равен текущему знамению (type=omen_symbol_matches).

    `symbol` — знак (`"красный"` / `"red"`) или ссылка на контекст
    (`"$choice.symbol"` — знак выбранных врат: 3033 «То, что гложет»).
    Текущее знамение берётся из состояния партии (`omen`), поэтому условие
    работает и после паузы на выбор игрока (в контексте ответа
    `omen_symbol` не хранится). «Знак отличается» — через `not`.
    """

    type: Literal["omen_symbol_matches"] = "omen_symbol_matches"
    symbol: str


class MysteryAtLeastCondition(ConditionBase):
    """Разгадано не меньше N тайн (type=mystery_at_least)."""

    type: Literal["mystery_at_least"] = "mystery_at_least"
    amount: int


class MysteryProgressAtLeastCondition(ConditionBase):
    """На активной тайне не меньше N пунктов прогресса.

    (type=mystery_progress_at_least).
    """

    type: Literal["mystery_progress_at_least"] = "mystery_progress_at_least"
    amount: int


class AncientAwakenedCondition(ConditionBase):
    """Древний пробудился (type=ancient_awakened)."""

    type: Literal["ancient_awakened"] = "ancient_awakened"


class ElderTokensAtLeastCondition(ConditionBase):
    """Жетонов Древних не меньше N (type=elder_tokens_at_least).

    `place` — где считаем: "omen" (деление `division` или все деления с
    символом `symbol`), "doom" (деление шкалы `doom_value`),
    "location" (`location`, по умолчанию ctx.location), "investigator"
    (`player_id` или `target` — «ваши жетоны Древних»). Без уточнения
    места — сумма по всем местам вида.
    """

    type: Literal["elder_tokens_at_least"] = "elder_tokens_at_least"
    place: Literal[
        "omen", "doom", "location", "investigator", "ongoing",
    ] = "omen"
    amount: int
    division: Ref | None = None
    symbol: str | None = None
    doom_value: Ref | None = None
    location: str | None = None
    player_id: Ref | None = None
    # place="ongoing": конкретная активная карта Мифа; без card_id — сумма
    # жетонов Древних по ВСЕМ активным картам (напр. «на всех слухах»).
    card_id: Ref | None = None


class SheetTokensAtLeastCondition(ConditionBase):
    """Жетонов на листе Древнего не меньше N (type=sheet_tokens_at_least)."""

    type: Literal["sheet_tokens_at_least"] = "sheet_tokens_at_least"
    kind: Literal["sanity"] = "sanity"
    amount: int


class OngoingAtLeastCondition(ConditionBase):
    """Активных карт Мифа (слухов/процессов) не меньше N.

    type=ongoing_at_least; `kind`: "rumor" (слухи), "process" (процессы)
    или "any" (все активные карты).
    """

    type: Literal["ongoing_at_least"] = "ongoing_at_least"
    kind: Literal["rumor", "process", "any"] = "any"
    amount: int


class CardTokensAtLeastCondition(ConditionBase):
    """Жетонов на активной карте Мифа не меньше N (type=card_tokens_at_least).

    `kind` — вид жетона (`CardTokenKind`: clue/elder/health/sanity/
    monster/focus); `card_id` — активная
    карта (например, `"$ctx.ongoing_card_id"`); без `card_id` — сумма по
    ВСЕМ активным картам (напр. «на всех картах слухов нет жетонов
    Древних»).
    """

    type: Literal["card_tokens_at_least"] = "card_tokens_at_least"
    kind: CardTokenKind = CardTokenKind.CLUE
    # `amount` может быть ссылкой `$ctx.*` (порог из шага `count`: 3171).
    amount: int | Ref
    card_id: Ref | None = None
    # "ongoing" — активная карта Мифа (card_id/сумма), "personal" — карта
    # личной истории сыщика (player_id / target)
    scope: Literal["ongoing", "personal"] = "ongoing"
    player_id: Ref | None = None


class CityDestroyedCondition(ConditionBase):
    """Город разрушен (type=city_destroyed; «Разрушенные города»).

    `location` по умолчанию — локация сыщика/контекста.
    """

    type: Literal["city_destroyed"] = "city_destroyed"
    location: str | None = None


class AdventureActiveCondition(ConditionBase):
    """В партии есть активное приключение (type=adventure_active).

    `series` — проверять конкретную серию (необязательно).
    """

    type: Literal["adventure_active"] = "adventure_active"
    series: str | None = None


class EncounterDeckEmptyCondition(ConditionBase):
    """Колода контактов пуста (type=encounter_deck_empty).

    `deck` — код колоды контактов (по умолчанию `"expedition"`).
    «Тайны прошлого» (3043): [Расплата] изымает карты экспедиционных
    контактов текущей экспедиции, и если колода пуста — поражение.
    """

    type: Literal["encounter_deck_empty"] = "encounter_deck_empty"
    deck: str = "expedition"


class PersonalStoryResolvedCondition(ConditionBase):
    """Личная история сыщика разрешена (type=personal_story_resolved).

    `outcome` — конкретный исход ("reward"/"consequence") или любой.
    """

    type: Literal["personal_story_resolved"] = "personal_story_resolved"
    player_id: Ref | None = None
    outcome: Literal["reward", "consequence"] | None = None


class AloneCondition(ConditionBase):
    """Сыщик ОДИН в своей локации (type=alone).

    Истинно, если в локации сыщика нет других (не выбывших) сыщиков.
    Нужно для «каждый сыщик теряет 2 рассудка, если он не находится в
    локации с другим сыщиком» (3164 «Не доверяй никому»).
    """

    type: Literal["alone"] = "alone"


class LocationHasItemCondition(ConditionBase):
    """У любого сыщика в локации есть предмет (type=location_has_item).

    В отличие от `has_item` (предмет у цели-сыщика) проверяет ВСЕХ
    сыщиков, находящихся в указанной локации: «затем откройте 1 врата,
    если у сыщика в этой локации нет артефакта Пентакль планов»
    (3172 «Рвущий завесу» — через `not`).

    `location` — локация (id/имя/спец-жетон, может быть ссылкой
    `$ctx.gate_loc`); пусто — локация контекста. `item_type` — вид
    предмета; `card_id`/`name`/`subtype` — уточнение предмета (хотя бы
    одно из них; пусто — любой предмет этого вида).
    """

    type: Literal["location_has_item"] = "location_has_item"
    location: str | None = None
    item_type: ItemType = "asset"
    card_id: int | None = None
    name: str = ""
    subtype: TraitTag | None = None


# Условие — union по полю type (см. effects.evaluate_condition).
CONDITION_MODELS = (
    AllCondition,
    AnyCondition,
    NotCondition,
    HasConditionCondition,
    NoConditionCondition,
    HasAnyConditionCondition,
    HasItemCondition,
    CluesAtLeastCondition,
    LocationTypeCondition,
    InLocationCondition,
    InNeighborLocationCondition,
    HealthBelowCondition,
    SanityBelowCondition,
    SkillAtLeastCondition,
    LocationHasGateCondition,
    LocationHasClueCondition,
    MonstersInLocationCondition,
    DoomAtMostCondition,
    RoundAtLeastCondition,
    CtxSetCondition,
    CtxEqualsCondition,
    CtxAtLeastCondition,
    OmenSymbolMatchesCondition,
    ConditionsAtLeastCondition,
    MysteryAtLeastCondition,
    MysteryProgressAtLeastCondition,
    AncientAwakenedCondition,
    ElderTokensAtLeastCondition,
    SheetTokensAtLeastCondition,
    OngoingAtLeastCondition,
    CardTokensAtLeastCondition,
    CityDestroyedCondition,
    AdventureActiveCondition,
    EncounterDeckEmptyCondition,
    PersonalStoryResolvedCondition,
    AloneCondition,
    LocationHasItemCondition,
)
Condition = Annotated[
    Union[CONDITION_MODELS],
    Field(discriminator="type"),
]


# ---------------------------------------------------------------------------
# Шаги эффекта
# ---------------------------------------------------------------------------


class StepBase(BaseModel):
    """База шага эффекта.

    `op` объявляется в каждом наследнике как `Literal` — по нему
    работает дискриминированный union `Step`.
    """

    model_config = ConfigDict(extra="forbid", populate_by_name=True, use_enum_values=True)


class TargetedStep(StepBase):
    """Шаг, у которого есть цель (`target`)."""

    target: Target = "self"


class RestoreStep(TargetedStep):
    """Восстановить здоровье/рассудок (op=restore).

    `health`/`sanity` могут быть ссылками (`$ctx.count` — динамическое
    количество, посчитанное шагом `count`).
    """

    op: Literal["restore"] = "restore"
    health: int | Ref | None = None
    sanity: int | Ref | None = None


class LoseStep(TargetedStep):
    """Потерять здоровье/рассудок (op=lose).

    `health`/`sanity` могут быть ссылками (`$ctx.count` — динамическое
    количество, посчитанное шагом `count`). `unpreventable: true` — «эту
    потерю нельзя предотвратить»: реакции/страж потерь не предлагаются
    (3085 «Взор Гатаноа», 3103 «Вне времени»).
    """

    op: Literal["lose"] = "lose"
    health: int | Ref | None = None
    sanity: int | Ref | None = None
    unpreventable: bool = False


class ExchangeHealthSanityStep(TargetedStep):
    """Потратить здоровье/рассудок, восстановив столько же другого
    (op=exchange_health_sanity).

    Лили Чен: «Потратьте сколько угодно здоровья или рассудка, чтобы
    восстановить столько же рассудка или здоровья». Направление и
    количество игрок передаёт в `choice`: `{"source": "health"|"sanity",
    "amount": N}`; поля шага `source`/`amount` (можно ссылками) имеют
    приоритет. Если выбор не передан/некорректен — шаг пропускается
    (`skipped` в логе).
    """

    op: Literal["exchange_health_sanity"] = "exchange_health_sanity"
    source: Literal["health", "sanity"] | None = None
    amount: int | Ref | None = None


class LoseSplitStep(TargetedStep):
    """Потеря здоровья и/или рассудка в сумме (op=lose_split).

    «Теряет столько здоровья и/или рассудка в сумме, сколько выпало»:
    `amount` (число или ссылка `$ctx.*`) — суммарная потеря; игрок сам
    распределяет её между здоровьем и рассудком (`pending kind="loss_split"`,
    ответ `choice={"health": X, "sanity": Y}`, X + Y = amount; 3084 «Мы все
    умрём!», 3089 «Ужасная правда»).
    """

    op: Literal["lose_split"] = "lose_split"
    amount: Ref
    prompt: str = ""


class GainStep(TargetedStep):
    """Получить улики/собранность/ресурсы (op=gain).

    Количества могут быть ссылками (`$ctx.count`) — динамические
    количества из шага `count`.
    """

    op: Literal["gain"] = "gain"
    clues: int | Ref | None = None
    focus: int | Ref | None = None
    resources: int | Ref | None = None


class SpendStep(TargetedStep):
    """Потратить улики/собранность/ресурсы (op=spend).

    Количества могут быть ссылками (`$ctx.count`). `clamp: true` —
    «сбросить сколько есть, но не больше N»: при нехватке списывается
    остаток (в т.ч. ноль), ошибки нет (3003 «Становится только хуже»,
    3006 «Буря»).
    """

    op: Literal["spend"] = "spend"
    clues: int | Ref | None = None
    focus: int | Ref | None = None
    resources: int | Ref | None = None
    clamp: bool = False


class DiscardCluesStep(TargetedStep):
    """Сбросить улики из инвентаря сыщика (op=discard_clues).

    `any: true` — «может сбросить сколько угодно своих улик» (3089): игрок
    выбирает число 0..сколько есть (`pending kind="amount"`, ответ
    `choice={"amount": N}`), выбранное списывается. Без `any` сбрасывается
    `count` улик (по умолчанию 1); нехватка — пропуск (`skipped`).
    """

    op: Literal["discard_clues"] = "discard_clues"
    any: bool = False
    count: Ref = 1
    prompt: str = ""


class GainTicketStep(TargetedStep):
    """Получить билет (op=gain_ticket).

    `transport` — train | ship | airship | caravan (жетон транспорта);
    `count` может быть ссылкой (`$ctx.count`).
    """

    op: Literal["gain_ticket"] = "gain_ticket"
    transport: Transport
    count: int | Ref = 1


class ModifySkillStep(TargetedStep):
    """Изменить навык (op=modify_skill); `amount` может быть ссылкой.

    `+N` — улучшения (жетон навыка шаг за шагом, потолок +2); `−N` —
    ухудшения (жетон −1 за шаг; нельзя ниже значения 1 и сильнее −2).
    Жетоны улучшения/ухудшения нейтрализуются (см. `engine/skill_tokens.py`).
    """

    op: Literal["modify_skill"] = "modify_skill"
    skill: Skill
    amount: int | Ref


class LoseImprovementStep(TargetedStep):
    """Сбросить жетон улучшения навыка (op=lose_improvement).

    «Сбросьте 1 жетон улучшения» (1218): без `skill` — игрок выбирает
    навык среди тех, у кого есть жетон улучшения
    (`pending kind="skill"`, `skill_action="lose"`, ответ
    `choice={"skill": "..."}`). Смягчённо: «+2» → «+1» (переворот), «+1» →
    жетон сбрасывается. Если жетона улучшения нет — шаг ничего не делает.
    """

    op: Literal["lose_improvement"] = "lose_improvement"
    skill: Skill | None = None


class ImproveSkillStep(TargetedStep):
    """Улучшить навык (op=improve_skill) — жетон улучшения.

    `skill` задан — улучшаем его; `skill=None` — игрок выбирает навык
    (`pending_choice(kind="skill")`, ответ через `/reaction` с
    `choice={"skill": "..."}`). Навык нельзя улучшить выше +2
    (относительно напечатанного значения).
    """

    op: Literal["improve_skill"] = "improve_skill"
    skill: Skill | None = None
    amount: int | Ref = 1


class GainItemStep(TargetedStep):
    """Получить предмет (op=gain_item).

    `card_id` — id карты в БД (или ссылка `$choice.x`), `card_external_id`
    — стабильный номер карты для версионируемой разметки. Без id — добор
    из колоды: по `name` или по фильтрам `subtype`/`spell_kind`/`max_cost`
    (поиск в колоде, затем в сбросе). `from_reserve` — взять из резерва
    активов (лицом вверх).
    """

    op: Literal["gain_item"] = "gain_item"
    item_type: ItemType
    card_id: Ref | None = None
    card_external_id: int | None = None
    name: str = ""
    subtype: TraitTag | None = None
    spell_kind: SpellKind | None = None
    max_cost: int | None = None
    from_reserve: bool = False
    from_discard: bool = False
    # `store_as` — положить id полученной карты в `ctx.<store_as>` (нужно,
    # когда после добора выбирают одну из взятых: 3096 «Всё против вас»).
    store_as: str = ""
    # `skip_passive` — не предлагать замену пассивкой «артефакт →
    # артефакт-оружие» (3103; ставится ветвям самого выбора, чтобы не
    # зациклиться).
    skip_passive: bool = False

    @model_validator(mode="after")
    def _check_from_reserve(self) -> "GainItemStep":
        """Резерв содержит только обычные активы (`item_type='asset'`)."""
        if self.from_reserve and self.item_type != "asset":
            raise ValueError(
                "from_reserve допустим только для item_type='asset'"
            )
        return self


class DiscardItemStep(TargetedStep):
    """Сбросить предмет (op=discard_item).

    `subtype` — сбросить предмет с признаком (например, «Союзник»), если
    не указан конкретный `card_id`.
    """

    op: Literal["discard_item"] = "discard_item"
    item_type: ItemType
    card_id: Ref | None = None
    card_external_id: int | None = None
    subtype: TraitTag | None = None


class DiscardItemsStep(TargetedStep):
    """Сбросить несколько предметов (op=discard_items).

    «Сбросьте сколько угодно своих вещей»: `select: true` — игрок сам
    выбирает ЛЮБОЕ число подходящих предметов (можно ни одного) через
    `pending kind="items"` (ответ `/reaction` с
    `choice={"card_ids": [...]}`); остаток цепочки шагов выполняется
    после ответа.

    `item_type` — вид предмета (`asset`/`spell`/…); без него ищем по всем
    картам-предметам инвентаря (активы, уникальные активы, заклинания,
    артефакты) — так «вещи» (`subtype="Вещь"`) находятся и среди активов,
    и среди артефактов. `subtype` — фильтр по признаку (категория/подтип).

    Без `select` сбрасываются карты из `card_ids` (список id или ссылка
    на список выбора, например `"$choice.card_ids"`). `all: true` — без
    выбора сбрасываются ВСЕ подходящие предметы инвентаря («сбрасывает
    все свои вещи»: 3159 «Переменчивая фортуна»).
    """

    op: Literal["discard_items"] = "discard_items"
    item_type: ItemType | None = None
    subtype: TraitTag | None = None
    card_ids: list[Ref] | Ref | None = None
    select: bool = False
    all: bool = False
    prompt: str = ""
    # `magical: true` — только волшебное имущество (заклинания + предметы с
    # признаком «волшебный»): «сбрасывает половину своего волшебного
    # имущества» (3086).
    magical: bool = False
    # `count` — сколько предметов сбросить (при `select` — выбрать РОВНО
    # столько): «половину своего волшебного имущества» (3086).
    count: Ref | None = None
    # `store_as` — положить в `ctx.<store_as>` число сброшенных карт вида
    # `store_item_type` (без него — всех сброшенных): «повысьте безысходность
    # на 1 за каждый сброшенный артефакт» (3086).
    store_as: str = ""
    store_item_type: ItemType | None = None

    @model_validator(mode="after")
    def _check_mode(self) -> "DiscardItemsStep":
        """Нужен `select=true`, `all=true` или список карт `card_ids`."""
        if not self.select and not self.all and self.card_ids is None:
            raise ValueError(
                "discard_items: нужен select=true, all=true или card_ids")
        return self


class GainConditionStep(TargetedStep):
    """Получить состояние (op=gain_condition).

    `code` — код типа состояния (`ConditionCode`), по нему тянется карта
    из колоды; `subtype` — категория состояния (`ConditionCategory`:
    «Безумие», «Дар», «Соглашение»); без них — случайное состояние (снизу
    колоды). Дубликат (такое имя уже есть у сыщика) сбрасывается, и карта
    тянется снова.
    """

    op: Literal["gain_condition"] = "gain_condition"
    code: ConditionCode | None = None
    card_id: int | None = None
    name: str = ""
    subtype: ConditionCategory | None = None


class DiscardConditionStep(TargetedStep):
    """Сбросить состояние (op=discard_condition).

    Указывается `name` или категория `subtype` (`ConditionCategory`).
    `select: true` — без `name`/`subtype`: игрок сам выбирает, какое своё
    состояние сбросить (`pending kind="condition"`, ответ
    `choice={"condition": "<имя состояния>"}`) — «сбросьте 1 состояние»
    (3013 «У всего есть цена»).
    """

    op: Literal["discard_condition"] = "discard_condition"
    name: str = ""
    subtype: ConditionCategory | None = None
    select: bool = False

    @model_validator(mode="after")
    def _require_name_or_subtype(self) -> "DiscardConditionStep":
        """Нельзя сбросить «что-то» — нужен name, subtype или select."""
        if not self.name and not self.subtype and not self.select:
            raise ValueError(
                "discard_condition: нужен name, subtype или select=true")
        return self


class MoveStep(TargetedStep):
    """Переместить сыщика (op=move).

    `to_location` — целевая локация (id/имя или ссылка `$choice.x`).
    `random_location: true` — вместо `to_location` случайная локация по
    правилу «Случайные локации» (`mythos.random_location`: верхний жетон
    банка улик; 1219 «Общий контакт #19»).
    """

    op: Literal["move"] = "move"
    to_location: str = ""
    random_location: bool = False

    @model_validator(mode="after")
    def _check_target(self) -> "MoveStep":
        """Нужна цель перемещения: `to_location` или `random_location`."""
        if not self.to_location and not self.random_location:
            raise ValueError("move: нужна to_location или random_location")
        return self


class DelayStep(TargetedStep):
    """Задержать сыщика (op=delay)."""

    op: Literal["delay"] = "delay"


class DefeatStep(TargetedStep):
    """Сыщик выбывает (op=defeat)."""

    op: Literal["defeat"] = "defeat"


class Branch(BaseModel):
    """Ветка по числу успехов/значению кубика.

    `min`/`max` — границы (число или вычисляемое `"half_investigators"`/
    `"investigators"` для roll_die), `steps` — что применить.
    """

    model_config = ConfigDict(extra="forbid", populate_by_name=True, use_enum_values=True)

    min: int | str | None = None
    max: int | str | None = None
    steps: list["Step"] = Field(default_factory=list)


class CheckStep(TargetedStep):
    """Проверка навыка с ветвлением (op=check)."""

    op: Literal["check"] = "check"
    skill: Skill
    modifier: int = 0
    rerolls: int = 0
    then: list["Step"] = Field(default_factory=list)
    else_steps: list["Step"] = Field(default_factory=list, alias="else")


class CheckBySuccessesStep(TargetedStep):
    """Ветвление по числу успехов (op=check_by_successes)."""

    op: Literal["check_by_successes"] = "check_by_successes"
    skill: Skill
    modifier: int = 0
    use_ctx_successes: bool = False
    branches: list[Branch] = Field(default_factory=list)


class IfStep(StepBase):
    """Условное ветвление без броска (op=if)."""

    op: Literal["if"] = "if"
    condition: Condition
    then: list["Step"] = Field(default_factory=list)
    else_steps: list["Step"] = Field(default_factory=list, alias="else")


class DamageMonsterStep(StepBase):
    """Урон монстру (op=damage_monster); `amount` может быть ссылкой."""

    op: Literal["damage_monster"] = "damage_monster"
    token_id: Ref | None = None
    amount: int | Ref = 0


class DamageMonstersInLocationStep(StepBase):
    """Урон всем монстрам в локации (op=damage_monsters_in_location).

    `location` понимает «специальные» жетоны (`expedition`/`ruins`/`gate`);
    `amount` может быть ссылкой (`$ctx.count`).
    """

    op: Literal["damage_monsters_in_location"] = "damage_monsters_in_location"
    location: str | None = None
    amount: int | Ref = 0


class RemoveMonsterStep(StepBase):
    """Убрать монстра эффектом (op=remove_monster)."""

    op: Literal["remove_monster"] = "remove_monster"
    token_id: Ref | None = None


class RemoveMonstersInLocationStep(StepBase):
    """Сбросить всех монстров из локации (op=remove_monsters_in_location).

    Эпических монстров эффектом убрать нельзя — они пропускаются
    (`skipped` в логе). По умолчанию локация берётся из `ctx.location`.
    """

    op: Literal["remove_monsters_in_location"] = "remove_monsters_in_location"
    location: str | None = None


# Фильтры локаций для `spawn_monster.each_location` («в каждую такую
# локацию поля»): именные города, тип локации, локации с вратами.
SpawnLocationFilter = Literal[
    "named_city",  # именные города (kind=city): Аркхэм, Лондон, …
    "city",        # все локации типа «город» (включая «Клетка N»)
    "wild",        # все локации типа «глушь»
    "sea",         # все локации типа «море»
    "gate",        # локации с открытыми вратами
]


class EachLocationMonster(BaseModel):
    """Фильтр `each_location` «локации с монстром» (3028 «Призыв Старцев»).

    `monster` — имя монстра (без учёта регистра): подходят локации, где
    лежит хотя бы один такой монстр. «Выложите по 1 монстру в каждую
    локацию, где есть культист» → `{"monster": "Культист"}`.
    """

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    monster: str


# Фильтр локаций для `spawn_monster.each_location`: строка-предустановка
# (тип локации/врата) или модель «локации с указанным монстром».
EachLocationFilter = Union[SpawnLocationFilter, EachLocationMonster]


class SpawnMonsterStep(StepBase):
    """Выложить монстра(ов) на поле (op=spawn_monster).

    `location` — одна локация (id/имя, спец-значения `expedition`/`ruins`/
    `gate`). `player_id` — локация указанного сыщика (если `location` не
    задана и `each_location` нет): «выложите эпического монстра
    Доппельгангер в локацию с ведущим сыщиком» (3167 «Подменён другим»
    — `player_id: "$ctx.player_id"`). `each_location` — фильтр локаций:
    выложить по `count`
    монстров в КАЖДУЮ подходящую локацию поля (`named_city` — именные
    города: 1231 «Знамения Каркозы»; `city`/`wild`/`sea` — по типу
    локации; `gate` — локации с открытыми вратами; `{"monster": "…"}` —
    локации, где лежит такой монстр: 3028). Монстр берётся: по
    карте (`card_id`/`card_external_id`), по имени `name` (параметры
    `toughness`/`epic`) или вслепую из колоды обычных монстров.
    """

    op: Literal["spawn_monster"] = "spawn_monster"
    location: str | None = None
    each_location: EachLocationFilter | None = None
    player_id: Ref | None = None
    count: int | Ref = 1
    card_id: int | None = None
    # Версионируемая разметка ссылается на карту по `external_id`
    # (id БД зависит от окружения); `card_id` оставлен для тестов.
    card_external_id: int | None = None
    name: str = ""
    toughness: int = 1
    epic: bool = False
    horror: MonsterCheck | None = None
    damage: MonsterCheck | None = None


class HealMonsterStep(StepBase):
    """Восстановить здоровье монстра (op=heal_monster).

    `token_id` — монстр (по умолчанию `ctx.monster_token_id`); `amount` —
    сколько ран снять; `full` — восстановить полностью; `all` — все
    монстры на поле («Каждый монстр восстанавливает всё своё здоровье»,
    3004 «Тёмная сила»): `token_id` игнорируется.
    """

    op: Literal["heal_monster"] = "heal_monster"
    token_id: Ref | None = None
    amount: int | Ref = 0
    full: bool = False
    all: bool = False


class SurgeStep(StepBase):
    """Наплыв монстров (op=surge; 3057 «Призванные в наш мир»).

    `location` — локация наплыва (по умолчанию `ctx.location`, т.е.
    локация сыщика/слуха); число монстров — по памятке фазы Мифа
    (`mythos.mythos_scaling`). Без локации — обычный наплыв по вратам
    текущего знака (`mythos.monster_surge`).
    """

    op: Literal["surge"] = "surge"
    location: str | None = None


class DrawMythosStep(StepBase):
    """Разыграть следующую карту Мифа (op=draw_mythos; 3054).

    Тянет верхнюю карту колоды мифов и разыгрывает её целиком (символы и
    текст) через `mythos.resolve_mythos`. Пустая колода — шаг пропускается
    (в логе `error`).
    """

    op: Literal["draw_mythos"] = "draw_mythos"


class MoveMonsterStep(StepBase):
    """Переместить монстра (op=move_monster)."""

    op: Literal["move_monster"] = "move_monster"
    token_id: Ref | None = None
    to_location: str


class NearestLocationStep(StepBase):
    """Ближайшая локация с объектом или нужного типа (op=nearest_location).

    `target_kind` — что ищем: `investigator`/`monster`/`clue`/`gate`/
    `expedition` (объект на поле) или тип локации (`city`/`wild`/`sea`).
    `store_player_as` — для `investigator`: положить в контекст id сыщика
    из найденной локации (при нескольких — наименьший player_id).
    `store_ties_as` — положить список ВСЕХ равноудалённых ближайших
    локаций (по правилу «Ближайший»: при равенстве выбирает игрок).
    """

    op: Literal["nearest_location"] = "nearest_location"
    target_kind: Literal[
        "investigator", "monster", "clue", "gate", "expedition",
        "ruins", "city", "wild", "sea",
    ]
    from_location: str | None = Field(default=None, alias="from")
    exclude: str | None = None
    store_as: str = "nearest_location"
    store_player_as: str | None = None
    store_ties_as: str | None = None


class MoveTowardStep(StepBase):
    """Приблизить сыщика/монстра к цели на N локаций (op=move_toward).

    Идёт по кратчайшему пути (BFS) к целевой локации/существу не более
    чем на `distance` шагов (может дойти до цели).

    Параметры:
        target_kind      — что двигаем: investigator | monster;
        player_id?       — сыщик (по умолчанию ctx.player_id);
        token_id?        — монстр (по умолчанию ctx.monster_token_id);
        toward_player_id? / toward_token_id? / toward_location? — цель;
        distance?        — сколько локаций пройти (по умолчанию 1).
    """

    op: Literal["move_toward"] = "move_toward"
    target_kind: Literal["investigator", "monster"] = "monster"
    player_id: Ref | None = None
    token_id: Ref | None = None
    toward_player_id: Ref | None = None
    toward_token_id: Ref | None = None
    toward_location: str | None = None
    distance: int = 1


class ChooseLocationStep(StepBase):
    """Игрок выбирает локацию; шаги применяются после выбора (op=choose_location).

    Ставит `pending_choice(kind="location")`; ответ игрока —
    `POST /games/{code}/reaction` с `location`. В отложенных шагах
    доступна ссылка `$choice.location`; ссылки `$ctx.*` в них
    заменяются значениями В МОМЕНТ постановки выбора (см.
    `effects.bind_ctx`).

    Параметры:
        from?      — базовая локация (по умолчанию ctx.location);
        adjacent?  — варианты = соседние локации базовой (по умолчанию);
        locations? — явный список вариантов (имена/id) или ссылка
                     `$ctx.x` на список (например, из `nearest_location`
                     `store_ties_as`); приоритетнее `adjacent`;
        player_id? — кто выбирает (по умолчанию ctx.player_id, иначе
                     первый сыщик партии — напр. Расплата монстра);
        prompt?    — текст вопроса игроку;
        steps      — что применить с `$choice.location`.

    Если вариант ровно один — вопрос не задаётся: шаги применяются сразу
    (по правилу «Ближайший» игрок выбирает только при равенстве).
    """

    op: Literal["choose_location"] = "choose_location"
    from_location: str | None = Field(default=None, alias="from")
    adjacent: bool = True
    path_type: Literal["train", "ship", "path", "local"] | None = None
    any_location: bool = False
    # Варианты — локации на расстоянии НЕ БОЛЬШЕ N шагов от `from`
    # (BFS по графу путей; напр. Бьякхи: «перейти на расстояние 3 локаций»)
    max_distance: int | None = None
    locations: list[str] | str = Field(default_factory=list)
    player_id: Ref | None = None
    prompt: str = ""
    steps: list["Step"] = Field(default_factory=list)


class EffectVariant(BaseModel):
    """Вариант выбора ветки эффектов (`op=choose_effect`).

    `label` — подпись варианта для игрока; `steps` — шаги, которые
    применятся, если игрок выберет этот вариант.
    """

    model_config = ConfigDict(
        extra="forbid", populate_by_name=True, use_enum_values=True)

    label: str = ""
    steps: list["Step"] = Field(default_factory=list)


class ChooseEffectStep(StepBase):
    """Игрок выбирает один эффект из вариантов (op=choose_effect).

    «Разыграйте 1 эффект на свой выбор» (4528 «Кодекс мифов»): варианты —
    списки шагов `variants` (с подписью `label`). Ставит
    `pending kind="choose_effect"`; ответ — `/reaction` с
    `choice={"variant": N}` (индекс варианта). Если вариант один — шаги
    применяются сразу (без вопроса); если вариантов нет — шаг
    пропускается (`skipped`).

    Шаги вариантов НЕ привязываются к контексту при постановке выбора:
    при ответе строится контекст из полей pending (`player_id`,
    `location`, `source_card_id`), поэтому ссылки `$ctx.*`, заполняемые
    предыдущими шагами варианта (например, `$ctx.revealed_gate_symbol`
    после `reveal_gate_tokens`), работают.
    """

    op: Literal["choose_effect"] = "choose_effect"
    variants: list[EffectVariant] = Field(default_factory=list)
    prompt: str = ""


class ChooseGateStep(StepBase):
    """Игрок выбирает одни открытые врата на поле (op=choose_gate).

    `symbol` — фильтр по знаку врат (`"omen"` — текущий знак жетона
    знамений, конкретный знак или ссылка `$ctx.revealed_gate_symbol`/не
    задан — любые врата). Ставит `pending kind="gate"`; ответ —
    `/reaction` с `choice={"location": "<id локации врат>"}` (в контексте
    доступны `$choice.location` и `$choice.symbol`). Если врата одни —
    шаги применяются сразу; если врат нет — шаг пропускается (`skipped`).
    """

    op: Literal["choose_gate"] = "choose_gate"
    symbol: str | None = None
    player_id: Ref | None = None
    prompt: str = ""
    steps: list["Step"] = Field(default_factory=list)


class ChooseMonsterStep(StepBase):
    """Игрок выбирает монстра на поле (op=choose_monster).

    Ставит `pending_choice(kind="monster")`; ответ — `/reaction` с
    `choice={"monster_token_id": N}`. Отложенные `steps` применяются с
    `$choice.monster_token_id` (он же кладётся в `ctx.monster_token_id`).

    Параметры:
        location?      — где искать монстров (по умолчанию ctx.location);
        name?          — фильтр по имени монстра (напр. «Культист»);
        gate_location? — искать в любой локации с вратами (игнорирует
                         location); нужно для «монстра из локации с вратами»;
        epic?          — только эпические (True) / только обычные (False);
        player_id?     — кто выбирает (по умолчанию ctx.player_id);
        prompt?        — текст вопроса игроку;
        steps          — что применить с `$choice.monster_token_id`.

    Если монстров нет — шаг пропускается (`skipped`). Если монстр ровно
    один — вопрос не задаётся, шаги применяются сразу.
    """

    op: Literal["choose_monster"] = "choose_monster"
    location: str | None = None
    name: str = ""
    gate_location: bool = False
    # Искать монстров в ЛЮБОЙ локации поля (напр. «сбросьте 1 монстра из
    # любой локации» — Козлиное отродье 3610); игнорирует `location`.
    any_location: bool = False
    epic: bool | None = None
    player_id: Ref | None = None
    prompt: str = ""
    steps: list["Step"] = Field(default_factory=list)


class ForbidEncounterStep(StepBase):
    """Запретить сыщику вступать в контакт в этой фазе контактов.

    `op=forbid_encounter`; `player_id` — сыщик (по умолчанию ctx.player_id
    — победитель боя). Ставит `InvestigatorState.encounters_locked = True`
    (Гуг 3621: «вы не можете вступить в другой контакт»; Бьякхи 3602:
    «вместо того, чтобы вступать в другой контакт»). Сбрасывается при
    входе в новую фазу контактов/новый раунд.
    """

    op: Literal["forbid_encounter"] = "forbid_encounter"
    player_id: Ref | None = None


class ForbidRestStep(StepBase):
    """Запретить сыщикам отдыхать (op=forbid_rest).

    Пассивное правило активной карты Мифа (`trigger=passive`, 3024
    «Под наблюдением»: «Сыщики не могут отдыхать»). Шаг-объявление:
    его `op` читают действия движка через
    `effect_hooks.ongoing_has_passive_op` (`actions.do_rest`).
    """

    op: Literal["forbid_rest"] = "forbid_rest"


class ForbidCloseGateStep(StepBase):
    """Запретить закрывать врата (op=forbid_close_gate).

    Пассивное правило активной карты Мифа (`trigger=passive`, 3040
    «Таинственное сияние»: «Врата не могут быть закрыты»). Читается
    `effects._op_close_gate` через `effect_hooks.ongoing_has_passive_op`.
    """

    op: Literal["forbid_close_gate"] = "forbid_close_gate"


class ForbidExpeditionStep(StepBase):
    """Запретить экспедиционные контакты (op=forbid_expedition).

    Пассивное правило активной карты Мифа (`trigger=passive`, 3043
    «Тайны прошлого»: «Сыщики не могут разыгрывать экспедиционные
    контакты»). Читается `encounters.available_encounters`.
    """

    op: Literal["forbid_expedition"] = "forbid_expedition"


class ReplaceDoomIncreaseStep(StepBase):
    """Повышение безысходности заменяется шагами `steps` (op=replace_doom_increase).

    Пассивное правило активной карты Мифа (`trigger=passive`, 3192 «Земля
    содрогнётся»: «Когда должна повыситься безысходность, вместо этого
    разыграйте карту бедствия. Затем сбросьте эту карту»). Читается
    `effects._op_modify_doom` через `effect_hooks.ongoing_passive_steps`:
    при `amount > 0` вместо сдвига безысходности выполняются `steps` в
    контексте этой карты (`ongoing_card_id` = карта-источник правила).
    """

    op: Literal["replace_doom_increase"] = "replace_doom_increase"
    steps: list["Step"] = Field(default_factory=list)


class SearchAmbushStep(StepBase):
    """Поисковый контакт заменяется засадой (op=search_ambush).

    Пассивное правило активной карты Мифа (`trigger=passive`, 3100
    «Тщательно оберегаемые секреты»: «Если сыщик должен разыграть
    поисковый контакт, вместо этого Монстр нападает из засады! Если
    сыщик победил его, он разыгрывает поисковый контакт как обычно»).
    Читается `encounters.resolve_encounter` через
    `effect_hooks.ongoing_has_passive_op`.
    """

    op: Literal["search_ambush"] = "search_ambush"


class AwakenAncientStep(StepBase):
    """Пробудить Древнего (op=awaken_ancient).

    Переворачивает лист Древнего: флаг `ancient_awakened`, последняя
    тайна (`mysteries.on_awakening`) и триггеры `on_awakening` листа и
    прелюдии (`mythos.awaken`). Сизигия: «переверните этот лист и
    выполните то, что описано в разделе «Портал открывается!».
    """

    op: Literal["awaken_ancient"] = "awaken_ancient"


class ResolveEncounterStep(StepBase):
    """Разыграть контакт (op=resolve_encounter).

    Возобновление контакта после засады («если сыщик победил его, он
    разыгрывает поисковый контакт как обычно», 3100). `kind` — код
    колоды контактов, `zone` — выбранная зона; `ignore_ambush: true`
    отключает повторную засаду (иначе зацикливание).
    """

    op: Literal["resolve_encounter"] = "resolve_encounter"
    kind: str = ""
    zone: str | None = None
    ignore_ambush: bool = True
    # `force: true` — разыграть контакт без проверки доступности (3044:
    # «он разыгрывает контакт в Ином мире» — врат в локации может не быть)
    force: bool = False


class AmbushStep(StepBase):
    """Монстр нападает из засады на сыщика (op=ambush).

    Монстр НЕ выкладывается на поле по обычным правилам: он создаётся
    «для боя» и сбрасывается по окончании боевого контакта, даже если не
    побеждён (Monster.ambush).

    Параметры:
        card_external_id? — named-монстр по `external_id` карты;
        card_id?          — id карты в БД (тесты);
        name?             — имя монстра без карты;
        player_id?        — сыщик-цель (по умолчанию ctx.player_id);
        victory_steps?    — шаги после боя, если монстр побеждён
                            («Если победили его, …»);
        otherwise_steps?  — шаги, если НЕ побеждён («В противном случае…»).
    """

    op: Literal["ambush"] = "ambush"
    card_external_id: int | None = None
    card_id: int | None = None
    name: str = ""
    player_id: Ref | None = None
    victory_steps: list["Step"] = Field(default_factory=list)
    otherwise_steps: list["Step"] = Field(default_factory=list)


class OpenGateStep(StepBase):
    """Открыть врата (op=open_gate).

    `location` не указана — врата открываются в локации контекста; если
    `random_location` — в случайной локации без врат (по правилу жетон
    врат определяет локацию).

    `from_discard: true` — открыть врата из СБРОСА жетонов врат (жетоны
    берутся по одному с верха сброса; локация и знак — с жетона):
    «откройте из стопки сброса столько врат, сколько указано на памятке»
    (3165 «Прорыв врат»). `count` — сколько врат открыть (для
    `from_discard` по умолчанию — по памятке фазы Мифа, иначе 1). После
    открытия локация последних врат кладётся в `ctx.gate_location`
    («выложите монстра в эту локацию»: 3172 «Рвущий завесу»).
    """

    op: Literal["open_gate"] = "open_gate"
    location: str | None = None
    symbol: int | str | None = None
    random_location: bool = False
    from_discard: bool = False
    count: int | Ref | None = None


class DiscardPortalsStep(StepBase):
    """Сбросить все порталы снов с поля (op=discard_portals; 3162).

    Убирает все жетоны порталов (`GameState.portals` = []); число
    сброшенных кладётся в контекст `ctx.<store_as>` (по умолчанию
    `ctx.portals`) — чтобы затем открыть столько же порталов
    (`spawn_portal` с `count: "$ctx.portals"`).
    """

    op: Literal["discard_portals"] = "discard_portals"
    store_as: str = "portals"


class SpawnPortalStep(StepBase):
    """Открыть портал(ы) в Мир грёз (op=spawn_portal; 3162).

    Открывает `count` порталов (`portals.spawn_portal`): каждый — к
    локации Мира грёз из жетонов порталов (`portals.PORTAL_TARGETS`),
    в порядке списка, свободной от уже открытого портала. Портал ложится
    в первую подходящую локацию по стопке врат (перевёрнутые жетоны
    остаются наверху лицом вверх — правило Мира грёз).
    """

    op: Literal["spawn_portal"] = "spawn_portal"
    count: int | Ref = 1


class ShuffleEncounterDeckStep(StepBase):
    """Перетасовать колоду контактов (op=shuffle_encounter_deck).

    `deck` — код колоды контактов (`EncounterDeck`: `expedition`, `ruins`,
    …). Перемешивает неоткрытые карты колоды (сброс не трогает); нет такой
    колоды или в ней меньше 2 карт — пропуск (`skipped`; 3087 «Чудеса
    света», 3094 «Таинственная энергия», 3101 «Старинные реликвии»).
    """

    op: Literal["shuffle_encounter_deck"] = "shuffle_encounter_deck"
    deck: str


class ShuffleGatesStep(StepBase):
    """Перемешать стопку жетонов врат (op=shuffle_gates; 3170).

    `tokens.shuffle_gate_stack`: все перевёрнутые лицом вверх жетоны
    снова ложатся лицом вниз; пустая стопка перемешивается из сброса.
    """

    op: Literal["shuffle_gates"] = "shuffle_gates"


class GateTokenLocationStep(StepBase):
    """Локация верхнего жетона стопки врат (op=gate_token_location).

    Смотрит верхний жетон (`gate_deck.cards[0]`, стопка не меняется) и
    кладёт его локацию в `ctx.<store_as>` (по умолчанию
    `ctx.gate_location`); стопка пуста — пустая строка. Нужно для
    «переместите монстра в локацию, указанную на верхнем жетоне врат в
    стопке» (3172 «Рвущий завесу»).
    """

    op: Literal["gate_token_location"] = "gate_token_location"
    store_as: str = "gate_location"


class CloseGateStep(StepBase):
    """Убрать (сбросить) врата с поля (op=close_gate).

    `location` — локация врат (можно ссылку `$choice.x`; по умолчанию
    ctx.location). Если врат в локации нет — `removed=False`.
    """

    op: Literal["close_gate"] = "close_gate"
    location: str | None = None


class SkipDamageStep(StepBase):
    """Способность монстра: не проходить проверку ущерба (op=skip_damage).

    Combat читает эту запись из лога способности и пропускает проверку
    ущерба в текущем контакте (`FightResult.skipped_damage`).
    """

    op: Literal["skip_damage"] = "skip_damage"


class StartCombatStep(StepBase):
    """Начать бой с монстром (op=start_combat).

    `all_in_location: true` — бой с КАЖДЫМ монстром в локации сыщика
    (`player_id`): на каждого ставится свой `pending kind="combat"` в
    очередь (3088 «Несметная орда»).
    """

    op: Literal["start_combat"] = "start_combat"
    token_id: Ref | None = None
    player_id: Ref | None = None
    all_in_location: bool = False


class ArtifactToWeaponStep(StepBase):
    """Пассивка «артефакт → артефакт-оружие» (op=artifact_to_weapon).

    Маркер активной карты Мифа (3103 «Вне времени»): когда сыщик должен
    взять артефакт, вместо этого он может взять артефакт-оружие
    (`_op_gain_item` предлагает выбор).
    """

    op: Literal["artifact_to_weapon"] = "artifact_to_weapon"


class AcquireSuccessesStep(StepBase):
    """Пассивка «взять состояние ради успехов при приобретении активов».

    «Когда сыщик приобретает активы, он может взять состояние «Договор»,
    чтобы немедленно добавить 4 успеха к результату своей проверки»
    (3095 «Коррумпированный бизнес»): читается `actions.do_acquire` через
    `effect_hooks.ongoing_passive_steps(game, "acquire_successes")`;
    `code` — код состояния (`ConditionCode`), `successes` — сколько успехов
    добавить, `prompt` — текст вопроса игроку.
    """

    op: Literal["acquire_successes"] = "acquire_successes"
    code: ConditionCode = ConditionCode.PACT
    successes: int = 4
    prompt: str = ""


class FlipAllSpellsStep(TargetedStep):
    """Перевернуть все заклинания сыщика и разыграть их эффекты
    (op=flip_all_spells).

    «Каждый сыщик переворачивает все свои заклинания и разыгрывает по
    очереди их эффекты, считая, что при всех бросках выпадают 1» (3092
    «Необузданная магия»): каждое заклинание инвентаря переворачивается
    (лицо↔оборот), затем применяется эффект НОВОЙ стороны (триггер
    `on_play`) с rng «все единицы» (`dice.OnesRng`); `flip_self` внутри
    эффекта стороны пропускается (карта уже перевёрнута). Цель — сыщик.
    """

    op: Literal["flip_all_spells"] = "flip_all_spells"


class ModifyDoomStep(StepBase):
    """Сдвинуть безысходность (op=modify_doom).

    `amount` может быть ссылкой (`$ctx.omen_elder_tokens` и т.п.) —
    динамические количества размечаются через контекст триггеров
    листа Древнего (`on_omen`/`on_doom`).
    """

    op: Literal["modify_doom"] = "modify_doom"
    amount: Ref = 0


class PlaceElderTokenStep(StepBase):
    """Положить жетон(ы) Древних (op=place_elder_token).

    `place`: "omen" — деления круга знамений (`division` — индекс или
    `symbol` — «зелёный»/«синий»/«красный»: жетоны кладутся на КАЖДОЕ
    деление с этим символом); "doom" — деление шкалы безысходности
    (`doom_value`); "location" — локация поля (`location`, по умолчанию
    ctx.location); "investigator" — сыщик (`player_id`, по умолчанию
    ctx.player_id — «ваши жетоны Древних»). `count` — сколько жетонов.
    """

    op: Literal["place_elder_token"] = "place_elder_token"
    place: Literal[
        "omen", "doom", "location", "investigator", "ongoing",
    ] = "omen"
    count: Ref = 1
    division: Ref | None = None
    symbol: str | None = None
    doom_value: Ref | None = None
    location: str | None = None
    player_id: Ref | None = None
    # place="ongoing": активная карта Мифа (по умолчанию карта-источник)
    card_id: Ref | None = None


class DiscardElderTokenStep(StepBase):
    """Сбросить жетон(ы) Древних (op=discard_elder_token).

    Параметры те же, что у `place_elder_token`; `count` — сколько снять
    с каждого подходящего места; `all: true` — снять все.
    """

    op: Literal["discard_elder_token"] = "discard_elder_token"
    place: Literal[
        "omen", "doom", "location", "investigator", "ongoing",
    ] = "omen"
    count: Ref = 1
    all: bool = False
    division: Ref | None = None
    symbol: str | None = None
    doom_value: Ref | None = None
    location: str | None = None
    player_id: Ref | None = None
    card_id: Ref | None = None
    # `place="ongoing"`: какую активную карту брать, если `card_id` не задан
    # (в т.ч. не подставлять карту-источник): «Сбросьте с карты слухов 1
    # жетон Древних» (3093 «Начало конца») — `kind="rumor"`.
    kind: Literal["rumor", "process", "any"] | None = None


class DiscardOngoingStep(StepBase):
    """Прекратить слух / сбросить процесс (op=discard_ongoing).

    `card_id` — активная карта (по умолчанию `$ctx.ongoing_card_id` —
    карта-источник эффекта); `name` — поиск по имени, если id не задан;
    `kind`: "rumor" (только слухи), "process" (процессы) или "any".

    `select: true` — «прекратите 1 слух (на выбор игрока)»: игрок выбирает
    активную карту среди подходящих по `kind` (`pending kind="ongoing"`);
    одна подходящая карта прекращается сразу, ни одной — шаг пропускается.
    """

    op: Literal["discard_ongoing"] = "discard_ongoing"
    card_id: Ref | None = None
    name: str = ""
    kind: Literal["rumor", "process", "any"] = "any"
    select: bool = False
    prompt: str = ""


class PlaceCardTokenStep(StepBase):
    """Положить жетоны на активную карту Мифа (op=place_card_token).

    `kind` (`CardTokenKind`): "clue" (улика), "elder" (жетон Древних),
    "health" (здоровье), "sanity" (рассудок), "monster" (побеждённый
    монстр, 3046 «Возвращение Древних»), "focus" (жетон собранности,
    4450 «Исследовать руины»); `count` — сколько; `card_id` — карта (по
    умолчанию `$ctx.ongoing_card_id` — карта-источник).
    """

    op: Literal["place_card_token"] = "place_card_token"
    kind: CardTokenKind = CardTokenKind.CLUE
    count: Ref = 1
    card_id: Ref | None = None
    # "ongoing" — активная карта Мифа, "personal" — личная история сыщика
    scope: Literal["ongoing", "personal"] = "ongoing"
    player_id: Ref | None = None


class DiscardCardTokenStep(StepBase):
    """Снять жетоны с активной карты Мифа / личной истории.

    Параметры как у `place_card_token`; `all: true` — снять все.
    """

    op: Literal["discard_card_token"] = "discard_card_token"
    kind: CardTokenKind = CardTokenKind.CLUE
    count: Ref = 1
    all: bool = False
    card_id: Ref | None = None
    scope: Literal["ongoing", "personal"] = "ongoing"
    player_id: Ref | None = None


class PlayDisasterStep(StepBase):
    """Разыграть карту бедствия из колоды (op=play_disaster)."""

    op: Literal["play_disaster"] = "play_disaster"


class DestroyCityStep(StepBase):
    """Разрушить город (op=destroy_city).

    `location` — город (по умолчанию ctx.location); «Разрушенные города».
    """

    op: Literal["destroy_city"] = "destroy_city"
    location: str | None = None


class StartAdventureStep(StepBase):
    """Открыть случайную карту приключений серии/этапа (op=start_adventure)."""

    op: Literal["start_adventure"] = "start_adventure"
    series: str = ""
    stage: str = "I"


class CompleteAdventureStep(StepBase):
    """Завершить текущее приключение (op=complete_adventure).

    По умолчанию открывается следующий этап той же серии (I→II→…);
    `next_series`/`next_stage` — задать явно; если следующего этапа нет —
    приключение убирается из `state.adventures`.
    """

    op: Literal["complete_adventure"] = "complete_adventure"
    next_series: str | None = None
    next_stage: str | None = None


class SetAdventureLocationStep(StepBase):
    """Положить жетон приключения в локацию (op=set_adventure_location).

    `location` — локация (по умолчанию ctx.location).
    """

    op: Literal["set_adventure_location"] = "set_adventure_location"
    location: str | None = None


class SetExpeditionStep(StepBase):
    """Поставить/переместить/убрать жетон экспедиции (op=set_expedition).

    `location` — локация жетона: id/имя/номер (`space-8`) или ссылка
    `$choice.location`; пусто — `ctx.location`. `remove: true` — убрать
    жетон экспедиции с поля (локация не нужна). Постановка в неизвестную
    локацию — ошибка (`EffectError`).
    """

    op: Literal["set_expedition"] = "set_expedition"
    location: str | None = None
    remove: bool = False


class ResolvePersonalStoryStep(StepBase):
    """Разрешить личную историю сыщика (op=resolve_personal_story).

    `outcome`: "reward" (награда) или "consequence" (последствие);
    `player_id` — сыщик (по умолчанию ctx.player_id / target).
    """

    op: Literal["resolve_personal_story"] = "resolve_personal_story"
    outcome: Literal["reward", "consequence"] = "reward"
    player_id: Ref | None = None


class ModifySheetTokensStep(StepBase):
    """Изменить жетоны на листе Древнего (op=modify_sheet_tokens).

    `kind`: "sanity" — жетоны рассудка (Незапамятный); `amount` — на
    сколько изменить (отрицательное — снять; не ниже 0).
    """

    op: Literal["modify_sheet_tokens"] = "modify_sheet_tokens"
    kind: Literal["sanity"] = "sanity"
    amount: Ref = 1


class PlaceClueStep(StepBase):
    """Выложить улику(и) на поле (op=place_clue).

    `location` — конкретная локация (лицо жетона игнорируется); если не
    указана — локация берётся с лица жетона из банка улик (или выбирает
    ведущий, если жетонов нет). `from_bank: false` — не тянуть жетон из
    банка (нужно для шагов после выбора ведущего, когда банк пуст).
    """

    op: Literal["place_clue"] = "place_clue"
    location: str | None = None
    count: int | Ref = 1
    from_bank: bool = True


class DiscardClueStep(StepBase):
    """Убрать улику с поля (op=discard_clue)."""

    op: Literal["discard_clue"] = "discard_clue"
    location: str | None = None


class TakeClueStep(TargetedStep):
    """Взять улику с поля в локации (op=take_clue).

    Поисковый контакт разыгрывается в локации с уликой, и «получите эту
    улику» означает забрать жетон С ПОЛЯ (не тянуть новый из банка).
    """

    op: Literal["take_clue"] = "take_clue"
    location: str | None = None


class MoveClueStep(StepBase):
    """Переместить улику с поля в другую локацию (op=move_clue).

    Источник — `from` (по умолчанию ctx.location), цель — `to`.
    По справочнику перемещение улики в занятую локацию не запрещено,
    поэтому в целевой локации может оказаться больше одной улики.
    Если в источнике улики нет — шаг ничего не делает (`moved=False`).
    """

    op: Literal["move_clue"] = "move_clue"
    from_location: str | None = Field(default=None, alias="from")
    to_location: str | None = Field(default=None, alias="to")


class ForEachInvestigatorStep(StepBase):
    """Применить шаги к каждому сыщику (op=for_each_investigator).

    Фильтры: `same_location` — только в локации `ctx.location` (или
    локации сыщика `ctx.player_id`); `location_type` — только те, чья
    локация указанного типа (city/wild/sea).
    """

    op: Literal["for_each_investigator"] = "for_each_investigator"
    same_location: bool = False
    location_type: LocationType | None = None
    steps: list["Step"] = Field(default_factory=list)


class DiscardSelfStep(StepBase):
    """Сбросить карту-источник (op=discard_self)."""

    op: Literal["discard_self"] = "discard_self"


class FlipSelfStep(StepBase):
    """Перевернуть карту-источник (op=flip_self)."""

    op: Literal["flip_self"] = "flip_self"
    apply_back: bool = False


class PreventLossStep(StepBase):
    """Защитить от потери (op=prevent_loss, реакция)."""

    op: Literal["prevent_loss"] = "prevent_loss"
    amount: int = 0


class BonusDiceStep(StepBase):
    """Пассивка: дополнительные кубики на проверку (op=bonus_dice).

    `skill` — только для этого навыка (None — любой); `scope` — any или
    combat (проверки в боевом контакте); `once_per_round` — бонус
    срабатывает один раз за раунд (Лола: «раз в раунд сыщик в вашей
    локации может бросить 1 дополнительный кубик»). Читается хуком
    `effect_hooks.investigator_check_bonus`.
    """

    op: Literal["bonus_dice"] = "bonus_dice"
    amount: int = 1
    skill: Skill | None = None
    scope: Literal["any", "combat"] = "any"
    once_per_round: bool = False


class ReallocateImprovementsStep(TargetedStep):
    """Перераспределить жетоны улучшений навыков (op=reallocate_improvements).

    Лола Хейз: «Потратьте сколько угодно жетонов улучшений, чтобы за
    каждый потраченный жетон улучшить 1 навык на свой выбор (жетон «+2»
    считается за 2 жетона)». `spend`/`improve` — словари {навык: сколько}
    (можно передать в `choice` игрока). Суммы должны совпадать; потратить
    можно только положительный модификатор навыка, улучшить — не выше +2;
    один и тот же навык нельзя одновременно тратить и улучшать.
    """

    op: Literal["reallocate_improvements"] = "reallocate_improvements"
    spend: dict[str, int] | None = None
    improve: dict[str, int] | None = None


class ClueOnOtherConditionStep(StepBase):
    """Пассивка: раз в раунд +1 улика, когда ДРУГОЙ сыщик берёт
    состояние, кроме обычных (op=clue_on_other_condition; Жаклин Файн).

    Читается `_op_gain_condition`; учёт «раз в раунд» — в
    `GameState.passive_uses` (`<player_id>:clue_on_other_condition`).
    Упрощение: «можете посмотреть оборот» — сторона карты не показывается,
    улика выдаётся автоматически при первом подходящем состоянии.
    """

    op: Literal["clue_on_other_condition"] = "clue_on_other_condition"


class ClueToSanityStep(StepBase):
    """Пассивка: раз в раунд 1 рассудок вместо 1 улики
    (op=clue_to_sanity; Норман Уизерс).

    Читается `effects.plan_clue_payment`/`pay_clues`: если улик не хватает
    ровно на 1 и пассивка ещё не использована в этом раунде, недостающая
    улика заменяется 1 рассудком.
    """

    op: Literal["clue_to_sanity"] = "clue_to_sanity"


class RemoveDebtOnceStep(StepBase):
    """Пассивка: раз в раунд сбросить только что взятое состояние «Долг»
    (op=remove_debt_once; Дженни Барнс).

    Читается `effects._notify_condition_gained` при получении «Долга»
    любым сыщиком (в т.ч. самой Дженни); карта возвращается в колоду
    состояний.
    """

    op: Literal["remove_debt_once"] = "remove_debt_once"


class MoveAfterCloseGateStep(StepBase):
    """Пассивка: закрыв врата в ходе контакта в Ином мире, можно
    переместиться в любую локацию с вратами или уликой
    (op=move_after_close_gate; Акачи Оньеле).

    Читается `effects._op_close_gate`: при `ctx.encounter_kind == "otherworld"`
    ставит `optional` с выбором локации (локации с вратами или уликами).
    """

    op: Literal["move_after_close_gate"] = "move_after_close_gate"


class MonsterCheckCapStep(StepBase):
    """Пассивка: ограничить ужас/ущерб монстра (op=monster_check_cap).

    Например, Диана Стэнли: ужас монстров, с которыми она вступает в
    контакт, снижается до 1.
    """

    op: Literal["monster_check_cap"] = "monster_check_cap"
    horror: int | None = None
    damage: int | None = None


class PreventDelayStep(StepBase):
    """Пассивка: сыщика нельзя задержать (op=prevent_delay, Марк)."""

    op: Literal["prevent_delay"] = "prevent_delay"


class DoubleImproveStep(StepBase):
    """Пассивка: улучшение навыка срабатывает дважды (op=double_improve)."""

    op: Literal["double_improve"] = "double_improve"


class RerollDiceStep(StepBase):
    """Пассивка: бесплатный переброс кубиков в проверке (op=reroll_dice).

    «Проходя проверку [Знания], вы можете перебросить 1 кубик» (955
    «Видения»), «можете перебросить любое количество кубиков»,
    «перебросить 2 кубика, если на них выпало одинаковое значение»
    (268 «Счастливые кубики»).

    `amount`:
    - `N` (число) — перебросить N кубиков (по одному худшему промаху);
    - `"any"` — перебросить все промахи (любое количество, один раз);
    - `"match"` — перебросить кубики с одинаковым результатом (пара
      промахов с одинаковым значением; 268).
    `skill` — только для этого навыка (None — любая проверка);
    `scope` — `any` (любая проверка) или `combat` (только в боевом
    контакте); `once_per_round` — способность срабатывает раз за раунд
    (отметка `GameState.passive_uses`, ключ `<player_id>:reroll_dice`).
    Читает `effect_hooks.inventory_reroll_profile` (проверки
    `checks.perform_check`).
    """

    op: Literal["reroll_dice"] = "reroll_dice"
    amount: int | Literal["any", "match"] = 1
    skill: Skill | None = None
    scope: Literal["any", "combat"] = "any"
    once_per_round: bool = False
    # Цена переброса (показывается в вопросе игроку и списывается при
    # согласии): улики/собранность/предмет; `discard_self` — сбросить
    # карту-источник («можете сбросить эту карту, чтобы перебросить…»).
    cost: OptionalCost | None = None
    discard_self: bool = False


class RevealOtherConditionStep(StepBase):
    """Пассивка: раз в раунд, когда ДРУГОЙ сыщик берёт состояние (кроме
    обычных), можно посмотреть оборот взятой карты
    (op=reveal_other_condition; 955 «Видения»).

    Аналог `clue_on_other_condition` (Жаклин), но без улики: при согласии
    игрока применяются отложенные шаги карты-источника (обычно
    `flip_self` с `apply_back`). Учёт «раз в раунд» — в
    `GameState.passive_uses` (`<player_id>:reveal_other_condition`).
    """

    op: Literal["reveal_other_condition"] = "reveal_other_condition"


class ClueRerollStep(StepBase):
    """Пассивка: улика перебрасывает больше кубиков (op=clue_reroll).

    Триш Скарборо: «Если сыщик в вашей локации тратит улику, чтобы
    перебросить кубик, вместо этого он может перебросить 2 кубика».
    `dice_per_clue` — сколько кубиков перебрасывает одна улика. Читается
    хуком `effect_hooks.investigator_clue_reroll_dice` (проверки
    `effects._op_check`, бой, действия, контакты).
    """

    op: Literal["clue_reroll"] = "clue_reroll"
    dice_per_clue: int = 2


class RollDieStep(StepBase):
    """Бросок кубика с ветвлением (op=roll_die)."""

    op: Literal["roll_die"] = "roll_die"
    branches: list[Branch] = Field(default_factory=list)


class OptionalStep(TargetedStep):
    """Необязательный шаг «можете …» (op=optional).

    `cost` — цена согласия (улики/собранность/предмет); `steps` — что
    произойдёт при согласии; `else_steps` (в разметке `else`) — что
    произойдёт при **отказе** («В противном случае …»).

    `joint: true` — «сыщики совместно тратят улики»: цена в уликах
    платится из ОБЩЕГО числа улик всех сыщиков (сначала ведущий, затем
    остальные; ответ даёт ведущий сыщик). Цена считается доступной, если
    улик хватает всей группе (3007 «Всё напрасно», 3026 «Извне»).

    `joint_exclude_self: true` (вместе с `joint`) — отвечающий сыщик в
    оплате НЕ участвует, платят только «остальные» (3154 «Вместе мы
    выстоим»: ведущий не скидывается). Цена может быть и здоровьем/
    рассудком (`cost.health`/`cost.sanity`): `joint` — общий запас группы
    (с учётом `joint_exclude_self`), без `joint` — платит сам сыщик.
    """

    op: Literal["optional"] = "optional"
    cost: OptionalCost | None = None
    prompt: str = ""
    steps: list["Step"] = Field(default_factory=list)
    else_steps: list["Step"] = Field(default_factory=list, alias="else")
    joint: bool = False
    joint_exclude_self: bool = False


class ChooseGateTokenStep(StepBase):
    """Посмотреть верхние жетоны врат и выбрать один наверх
    (op=choose_gate_token).

    Верхние `count` жетонов стопки врат показываются игроку (лог
    `ChooseGateTokenLog.tokens`); он выбирает один — он возвращается на
    верх стопки, остальные просмотренные кладутся под низ стопки
    (Акачи Оньеле). Если в стопке не хватает жетонов, сброс перемешивается
    и кладётся под низ стопки. Ответ — `/reaction` с
    `choice={"gate_token": N}` (индекс среди верхних жетонов); в
    отложенных `steps` доступны `$choice.gate_token_index`,
    `$choice.gate_token_location`, `$choice.gate_token_symbol`.
    """

    op: Literal["choose_gate_token"] = "choose_gate_token"
    count: int = 2
    prompt: str = ""
    steps: list["Step"] = Field(default_factory=list)


class LookGateTokensStep(StepBase):
    """Посмотреть верхние жетоны врат и разложить их заново
    (op=look_gate_tokens).

    Верхние `count` жетонов стопки врат показываются игроку (лог
    `LookGateTokensLog.tokens`); он раскладывает их заново: любые —
    под низ стопки (`gate_tokens_bottom`, первый — ближе к остальной
    стопке), остальные — наверх в любом порядке (`gate_tokens_top`,
    сверху вниз). Ответ — `/reaction` с `choice={"gate_tokens_top":
    [...], "gate_tokens_bottom": [...]}` (индексы среди верхних жетонов);
    если передан только один список — остальные жетоны возвращаются
    наверх в исходном порядке. Если в стопке не хватает жетонов, сброс
    перемешивается и кладётся под низ стопки. В отложенных `steps`
    доступны `$choice.gate_tokens_top` и `$choice.gate_tokens_bottom`
    (списки id локаций жетонов в новом порядке).
    """

    op: Literal["look_gate_tokens"] = "look_gate_tokens"
    count: int = 3
    prompt: str = ""
    steps: list["Step"] = Field(default_factory=list)
    # Разрешить перекладку одного жетона (обычно <2 жетонов — пропуск):
    # «можете переложить его под низ стопки» (4535).
    allow_single: bool = False


class RevealGateTokensStep(StepBase):
    """Перевернуть верхние жетоны врат лицом вверх (op=reveal_gate_tokens).

    Правило Мира грёз: перевёрнутый в стопке жетон лежит лицом вверх,
    пока его не возьмут из стопки или не перемешают стопку
    (`tokens.reveal_gate_tokens`). `count` — сколько верхних жетонов
    перевернуть (по умолчанию 1). `shuffle=True` — сначала перемешать
    стопку врат (все жетоны снова лицом вниз), как «перемешайте стопку
    врат и переверните верхний жетон врат» (3158). При нехватке жетонов
    в стопке сброс перемешивается и кладётся под низ стопки.
    """

    op: Literal["reveal_gate_tokens"] = "reveal_gate_tokens"
    count: int = 1
    shuffle: bool = False


class ChoosePlayerStep(StepBase):
    """Выбор сыщика игроком (op=choose_player).

    Варианты — сыщики партии (кроме выбирающего, если `exclude_self`;
    можно фильтровать по типу локации `location_type`: city/wild/sea).
    Отложенные `steps` применяются с `$choice.player_id`. Если вариант
    один — шаги применяются сразу без вопроса.

    `condition` — фильтр вариантов условием (условие проверяется для
    каждого кандидата как для цели: «выбирает сыщика, у которого есть
    хотя бы 1 актив-союзник»: 3153 «Ложные обвинения»). `most_items` —
    только сыщик(и) с наибольшим числом карт-предметов инвентаря
    («сыщик с наибольшим количеством вещей»: 3159 «Переменчивая
    фортуна»); при равенстве выбирает игрок.
    """

    op: Literal["choose_player"] = "choose_player"
    player_id: Ref | None = None
    exclude_self: bool = True
    location_type: LocationType | None = None
    condition: "Condition | None" = None
    most_items: bool = False
    steps: list["Step"] = Field(default_factory=list)
    prompt: str = ""


class ModifyCostStep(StepBase):
    """Пассивка: изменить цену карт резерва (op=modify_cost).

    Читается действием «Приобретение активов» (например, Боб Дженкинс:
    `amount=-1`, `min=1`).
    """

    op: Literal["modify_cost"] = "modify_cost"
    amount: int = -1
    min_cost: int = Field(0, alias="min")


class AcquireGiftStep(StepBase):
    """Пассивка: разрешить дарить купленные активы другим (op=acquire_gift)."""

    op: Literal["acquire_gift"] = "acquire_gift"


class TradeAnywhereStep(StepBase):
    """Пассивка/свойство: обмен с сыщиком в любой локации (op=trade_anywhere).

    Читается действием «Обмен» (Боб Дженкинс; упрощение его «Действия:»).
    `items` — какие виды предметов разрешено передавать в другой локации
    (`None` — любые; например, Жаклин Файн: `["clue"]`).
    """

    op: Literal["trade_anywhere"] = "trade_anywhere"
    items: list[Literal[
        "asset", "unique", "spell", "artifact", "condition",
        "ticket", "clue", "focus",
    ]] | None = None


class GrantActionStep(StepBase):
    """Передать дополнительное действие сыщику (op=grant_action).

    `target` — сыщик (id или `$choice.player_id`); он может немедленно
    совершить 1 дополнительное действие (вне очереди, через
    `phases.register_action`). `action` — ограничение вида действия
    (например, «acquire»); `skill` + `modifier` — временный модификатор
    навыка на время этого действия (Дженни: +2 Общение при приобретении).
    """

    op: Literal["grant_action"] = "grant_action"
    target: str | int = "other"
    action: Literal[
        "rest", "acquire", "trade", "travel", "special", "local",
    ] | None = None
    skill: Skill | None = None
    modifier: int | None = None


class LogStep(StepBase):
    """Записать сообщение в лог (op=log)."""

    op: Literal["log"] = "log"
    message: str = ""


class AdvanceMysteryStep(StepBase):
    """Приоткрыть текущую тайну (op=advance_mystery).

    `amount` — на сколько продвинуть прогресс тайны (может быть ссылкой
    `$ctx.x` или отрицательным); `solve: true` — разгадать тайну сразу
    (независимо от порога прогресса).
    """

    op: Literal["advance_mystery"] = "advance_mystery"
    amount: Ref = 1
    solve: bool = False


class EndGameStep(StepBase):
    """Завершить партию по правилу карты (op=end_game).

    `result` — "victory" (сыщики победили) или "defeat" (проиграли);
    `reason` — текст для лога. Партию в `finished` переводит сервис
    (`services._apply_outcome`), когда увидит `state.outcome`.
    """

    op: Literal["end_game"] = "end_game"
    result: Literal["victory", "defeat"] = "defeat"
    reason: str = ""


class CountStep(StepBase):
    """Посчитать объекты и сохранить число в контекст (op=count).

    Результат кладётся в `ctx.<store_as>` (по умолчанию `"count"`) и
    используется последующими шагами как динамическое количество:
    `{"op": "lose", "sanity": "$ctx.count"}`.

    `what` — что считаем:
        * `gates` — открытые врата (фильтры `location`, `symbol`);
        * `monsters` — монстры на поле (`location`);
        * `clues` — улики на поле (`location`);
        * `rumors` / `processes` / `ongoing` — активные карты Мифа;
        * `investigators` / `defeated` / `delayed` — сыщики;
        * `elder_tokens` — жетоны Древних (`place` + `division`/
          `doom_value`/`location`/`card_id` — как в условии
          `elder_tokens_at_least`; без `place` — по всем местам);
        * `card_tokens` — жетоны на карте (`kind`, `card_id`/`name`;
          без `card_id` — сумма по всем активным картам Мифа);
        * `conditions` — состояния сыщика (`subtype` — фильтр категории,
          напр. «Травма»; цель — `target`);
        * `items` — карты-предметы инвентаря сыщика (`item_type` — вид
          предмета; без него — все карты-предметы: активы, уникальные
          активы, заклинания, артефакты; `subtype` — фильтр признака,
          напр. «Вещь»/«Оружие»; цель — `target`). Нужно для «потеряйте
          1 здоровье за каждую оставшуюся вещь» (3016);
        * `tickets` — билеты сыщика (`transport`, цель — `target`);
        * `clues_inventory` — улики в инвентаре сыщика (`target`);
        * `destroyed_cities` — разрушенные города;
        * `adventures` — активные приключения;
        * `health` / `sanity` — текущие здоровье / рассудок сыщика
          (`target`); «теряет всё здоровье, кроме 1» (3156 «Работа на
          грани») — `count what="health" subtract=1` → `lose`;
        * `focus` — жетоны собранности сыщика (`target`), напр. проверка
          «есть ли собранность» перед тратой (3151).

    `location` понимает «специальные» жетоны: `expedition`, `ruins`,
    `gate` (первая локация с вратами), `gate:<знак>`.
    `symbol` для врат: `"omen"` — текущий знак жетона знамений, иначе
    конкретный знак («красный» / «red»).

    `half: true` — взять половину насчитанного, округляя ВВЕРХ
    («половина [число сыщиков]», «половина числа врат»).
    `subtract` — вычесть значение (число или ссылку `$ctx.*`), не меньше
    нуля («каждый жетон здоровья сокращает нужное число улик на 1», 3045).
    """

    op: Literal["count"] = "count"
    what: Literal[
        "gates", "monsters", "clues", "rumors", "processes", "ongoing",
        "investigators", "defeated", "delayed", "elder_tokens",
        "card_tokens", "conditions", "items", "tickets", "clues_inventory",
        "destroyed_cities", "adventures", "health", "sanity", "focus",
    ]
    location: str | None = None
    symbol: str | None = None
    kind: CardTokenKind = CardTokenKind.ELDER
    card_id: Ref | None = None
    name: str = ""
    subtype: str | None = None
    # what="items": вид предмета инвентаря (`None` — все карты-предметы).
    item_type: ItemType | None = None
    # what="items": только волшебное имущество (заклинания + предметы с
    # признаком «волшебный»): «половина волшебного имущества» (3086).
    magical: bool = False
    place: Literal[
        "omen", "doom", "location", "investigator", "ongoing",
    ] | None = None
    division: Ref | None = None
    doom_value: Ref | None = None
    target: Target = "self"
    store_as: str = "count"
    # Взять половину насчитанного (округление вверх).
    half: bool = False
    # Умножить результат (число или ссылка `$ctx.*`; «по 2 рассудка за
    # каждое соглашение» — 3095 «Коррумпированный бизнес»).
    multiply: Ref | None = None
    # Вычесть из результата (не меньше нуля); число или ссылка `$ctx.*`.
    subtract: Ref | None = None


class AdvanceOmenStep(StepBase):
    """Сдвинуть жетон знамений (op=advance_omen).

    `steps` — на сколько делений (может быть ссылкой или отрицательным:
    «на 1 деление против часовой стрелки»). Пересчёт безысходности за
    совпавшие с новым знаком врата — по правилам (`mythos.advance_omen`).
    """

    op: Literal["advance_omen"] = "advance_omen"
    steps: Ref = 1


class ReckoningStep(StepBase):
    """Разыграть Расплату (op=reckoning).

    `times` — сколько раз подряд (может быть ссылкой; по умолчанию 1).

    `scope` — какие источники разыгрывают Расплату:
        * `all` — все (по умолчанию): монстры, Древний, прелюдия и
          приключения, слухи/процессы, инвентари сыщиков;
        * `monsters` — только монстры на поле (3025 «Нарастающий ужас»);
        * `mythos` — только активные карты Мифа (слухи и процессы;
          3026 «Извне»);
        * `conditions` — только состояния в инвентарях сыщиков
          (3027 «Связанный тёмной волей»).

    `ones: true` — «считая, что на всех бросках выпадают единицы»:
    кубики во время Расплаты всегда дают 1 (3027).
    """

    op: Literal["reckoning"] = "reckoning"
    times: Ref = 1
    scope: Literal["all", "monsters", "mythos", "conditions"] = "all"
    ones: bool = False


class DiscardGatesStep(StepBase):
    """Убрать врата с поля в сброс врат (op=discard_gates).

    `symbol` — фильтр по знаку: `"omen"` (текущий знак жетона знамений),
    конкретный знак («красный»/«red») или не задан (все врата). `location`
    — фильтр по локации врат (id/имя, можно ссылку `"$choice.location"` —
    «сбросьте 1 врата на свой выбор»). Жетоны врат возвращаются лицом
    вверх в сброс врат, монстры в локациях не трогаются.
    """

    op: Literal["discard_gates"] = "discard_gates"
    symbol: str | None = None
    location: str | None = None


class DiscardDefeatedStep(StepBase):
    """Сбросить имущество побеждённых сыщиков (op=discard_defeated).

    Всё имущество (активы, уникальные активы, заклинания, артефакты,
    состояния, билеты, улики, собранность, ресурсы) с листов побеждённых
    сыщиков уходит в сброс/колоды по правилам карт. `remove: true` —
    дополнительно убрать и самих побеждённых сыщиков (фишки и листы в
    коробку): они удаляются из `state.investigators`.
    """

    op: Literal["discard_defeated"] = "discard_defeated"
    remove: bool = False


class DiscardTicketsStep(StepBase):
    """Убрать билеты (op=discard_tickets).

    `transport` — только билеты этого транспорта (train/ship/airship/
    caravan); не задан — все билеты. `target`: `"all"` (по умолчанию) —
    у всех сыщиков, иначе цель шага (`self`/`other`/`active`/player_id).
    """

    op: Literal["discard_tickets"] = "discard_tickets"
    transport: Transport | None = None
    target: Target = "all"


class RemoveEncounterCardsStep(StepBase):
    """Убрать из колоды контактов карты локации (op=remove_encounter_cards).

    «Найдите в колоде экспедиционных контактов все карты, соответствующие
    локации текущей экспедиции, и уберите их в коробку, затем перемешайте
    эту колоду»: карты изымаются и из неоткрытой части колоды, и из
    сброса (в коробку), затем колода перемешивается.

    `deck` — код колоды контактов (по умолчанию `"expedition"`);
    `location` — локация (по умолчанию — локация текущей экспедиции;
    понимает и обычные id/имена, и специальные жетоны);
    `shuffle` — перемешать ли колоду после изъятия (по умолчанию да).
    """

    op: Literal["remove_encounter_cards"] = "remove_encounter_cards"
    deck: str | None = None
    location: str | None = None
    shuffle: bool = True


class SetOmenStep(StepBase):
    """Поставить жетон знамений на деление круга (op=set_omen).

    «Ведущий сыщик может переместить жетон знамений на любое деление
    круга по своему выбору, не повышая безысходность» (3011 «Доброе
    предзнаменование»): `choose: true` — игрок выбирает КОНКРЕТНОЕ
    положение (индекс деления 0..3; «синий» встречается дважды, поэтому
    выбирается позиция, а не знак) — `pending kind="omen"`, ответ
    `/reaction` с `choice={"omen": N}`.

    `index` — поставить на деление сразу (без вопроса). `advance_doom` —
    повышать ли безысходность за врата с новым знаком (по умолчанию НЕТ:
    «не повышая безысходность»).
    """

    op: Literal["set_omen"] = "set_omen"
    index: Ref | None = None
    choose: bool = False
    advance_doom: bool = False
    prompt: str = ""


class CloseGateEndsRumorStep(StepBase):
    """Пассивное правило «закрыть врата → прекратить слух» (3044).

    `trigger=passive` активной карты Мифа (слуха): если в ходе контакта,
    разыгранного этой картой (`resolve_encounter` с её контекстом), сыщик
    получает возможность закрыть врата — вместо этого он прекращает этот
    слух (`effects._op_close_gate`).
    """

    op: Literal["close_gate_ends_rumor"] = "close_gate_ends_rumor"


class DiscardReserveStep(StepBase):
    """Сбросить все карты резерва активов (op=discard_reserve; 3030).

    «Когда эта карта входит в игру, сбросьте все карты из резерва»: карты
    резерва уходят в сброс колоды активов, резерв НЕ добирается.
    """

    op: Literal["discard_reserve"] = "discard_reserve"
    # `max_cost` — сбросить только активы с ценой не выше указанной
    # («сбросьте из резерва все активы стоимостью 2 или меньше», 3095).
    max_cost: int | None = None


class FillReserveStep(StepBase):
    """Выложить карты колоды активов в резерв (op=fill_reserve; 3030).

    «Выложите в резерв 4 верхние карты из колоды активов»: резерв
    добирается до `count` карт верхом колоды активов (при исчерпании —
    перемешанным сбросом).
    """

    op: Literal["fill_reserve"] = "fill_reserve"
    count: Ref = 4


class ReturnSolvedMysteryStep(StepBase):
    """Вернуть разгаданную тайну в колоду тайн (op=return_solved_mystery).

    «Замешайте разгаданную тайну обратно в колоду» (3007 «Всё напрасно»):
    последние разгаданные тайны (`count`, по умолчанию 1) возвращаются в
    колоду тайн и колода перемешивается; число разгаданных тайн
    уменьшается.
    """

    op: Literal["return_solved_mystery"] = "return_solved_mystery"
    count: Ref = 1


class SetDoomStep(StepBase):
    """Установить безысходность в значение (op=set_doom).

    «Повысьте безысходность до 0» (3046 «Возвращение Древних»): значение
    `value` (по умолчанию 0 — Древний пробуждается). Пересчёт идёт через
    `mythos.modify_doom` — с правилами пробуждения, запретом снижения
    после пробуждения и триггерами `on_doom`.
    """

    op: Literal["set_doom"] = "set_doom"
    value: int = 0


class RemoveAssetsByCostStep(StepBase):
    """Убрать в коробку активы по цене (op=remove_assets_by_cost; 3048).

    «Найдите в колоде активов, сбросе и резерве все активы, цена которых
    равна числу жетонов Древних на этой карте или больше, и уберите их в
    коробку»: `min_cost` — нижняя граница цены (может быть ссылкой
    `$ctx.elders`). Резерв после изъятия не добирается.
    """

    op: Literal["remove_assets_by_cost"] = "remove_assets_by_cost"
    min_cost: Ref = 0


# Шаг эффекта — union по полю `op` (полный список = effects.OPS).
STEP_MODELS = (
    RestoreStep,
    LoseStep,
    LoseSplitStep,
    ExchangeHealthSanityStep,
    GainStep,
    SpendStep,
    DiscardCluesStep,
    GainTicketStep,
    ModifySkillStep,
    ImproveSkillStep,
    LoseImprovementStep,
    GainItemStep,
    DiscardItemStep,
    DiscardItemsStep,
    GainConditionStep,
    DiscardConditionStep,
    MoveStep,
    DelayStep,
    DefeatStep,
    CheckStep,
    CheckBySuccessesStep,
    IfStep,
    DamageMonsterStep,
    DamageMonstersInLocationStep,
    RemoveMonsterStep,
    RemoveMonstersInLocationStep,
    SpawnMonsterStep,
    HealMonsterStep,
    SurgeStep,
    DrawMythosStep,
    MoveMonsterStep,
    MoveTowardStep,
    NearestLocationStep,
    OpenGateStep,
    CloseGateStep,
    SkipDamageStep,
    StartCombatStep,
    AmbushStep,
    ChooseLocationStep,
    ChooseMonsterStep,
    ForbidEncounterStep,
    ForbidRestStep,
    ForbidCloseGateStep,
    ForbidExpeditionStep,
    ReplaceDoomIncreaseStep,
    SearchAmbushStep,
    AwakenAncientStep,
    ResolveEncounterStep,
    ChooseGateTokenStep,
    LookGateTokensStep,
    RevealGateTokensStep,
    ChoosePlayerStep,
    ModifyCostStep,
    AcquireGiftStep,
    TradeAnywhereStep,
    ModifyDoomStep,
    PlaceElderTokenStep,
    DiscardElderTokenStep,
    ModifySheetTokensStep,
    DiscardOngoingStep,
    PlaceCardTokenStep,
    DiscardCardTokenStep,
    PlayDisasterStep,
    DestroyCityStep,
    StartAdventureStep,
    CompleteAdventureStep,
    SetAdventureLocationStep,
    SetExpeditionStep,
    ResolvePersonalStoryStep,
    PlaceClueStep,
    DiscardClueStep,
    TakeClueStep,
    MoveClueStep,
    ForEachInvestigatorStep,
    DiscardSelfStep,
    FlipSelfStep,
    PreventLossStep,
    BonusDiceStep,
    ReallocateImprovementsStep,
    ClueOnOtherConditionStep,
    ClueToSanityStep,
    RemoveDebtOnceStep,
    MoveAfterCloseGateStep,
    MonsterCheckCapStep,
    PreventDelayStep,
    DoubleImproveStep,
    ClueRerollStep,
    RollDieStep,
    OptionalStep,
    GrantActionStep,
    AdvanceMysteryStep,
    EndGameStep,
    CountStep,
    AdvanceOmenStep,
    ReckoningStep,
    DiscardGatesStep,
    DiscardDefeatedStep,
    DiscardTicketsStep,
    RemoveEncounterCardsStep,
    LogStep,
    ChooseEffectStep,
    ChooseGateStep,
    RerollDiceStep,
    RevealOtherConditionStep,
    SetOmenStep,
    CloseGateEndsRumorStep,
    DiscardReserveStep,
    FillReserveStep,
    ReturnSolvedMysteryStep,
    SetDoomStep,
    RemoveAssetsByCostStep,
    DiscardPortalsStep,
    SpawnPortalStep,
    ShuffleGatesStep,
    GateTokenLocationStep,
    ShuffleEncounterDeckStep,
    ArtifactToWeaponStep,
    AcquireSuccessesStep,
    FlipAllSpellsStep,
)
Step = Annotated[
    Union[STEP_MODELS],
    Field(discriminator="op"),
]


class ExtraEffect(BaseModel):
    """Дополнительный триггер стороны карты.

    Одна сторона может срабатывать на несколько событий (у монстра на
    обороте — и «Когда этот монстр выкладывается» (`on_spawn`), и
    `[Расплата]`). Основной триггер — поля стороны, остальные — здесь.
    """

    model_config = ConfigDict(
        extra="forbid", populate_by_name=True, use_enum_values=True)

    trigger: EffectTrigger
    event: str | None = None
    optional: bool | None = None
    targets: str | None = None
    steps: list["Step"] = Field(default_factory=list)


class AdventureInsteadRule(BaseModel):
    """Правило листа Древнего «приключение вместо новой тайны» (Ми-го).

    Читается `mysteries.adventure_instead_rule` из разметки листа
    (`Card.effect`, поле стороны `adventure_instead_of_mystery`).
    `series`/`stage` — приключение, которое открывается вместо новой
    тайны; `after_solved` — после скольки разгаданных тайн это правило
    включается («Когда две тайны разгаданы, ... вместо того чтобы открыть
    новую тайну, откройте ... Любые эффекты «приоткрыть текущую тайну»
    вместо этого так же продвигают текущее приключение»).
    """

    model_config = ConfigDict(extra="allow")

    series: str
    stage: str = "I"
    after_solved: int = 2


class EffectSide(BaseModel):
    """Одна сторона эффекта карты (или плоский эффект).

    `trigger` — единый энум `EffectTrigger`; `event`/`optional`/`targets`
    используются реакциями (`on_event`); `steps` — список шагов;
    `extra` — дополнительные триггеры этой же стороны.
    `mystery_target` — порог прогресса тайны (карты «Тайна»): сколько
    раз нужно «приоткрыть тайну», чтобы она была разгадана (см.
    `mysteries.mystery_target`).
    """

    model_config = ConfigDict(
        extra="forbid", populate_by_name=True, use_enum_values=True)

    trigger: EffectTrigger | None = None
    event: str | None = None
    optional: bool | None = None
    targets: str | None = None
    steps: list[Step] = Field(default_factory=list)
    extra: list[ExtraEffect] = Field(default_factory=list)
    mystery_target: int | None = None
    # Правило листа Древнего «вместо новой тайны — приключение» (Ми-го)
    adventure_instead_of_mystery: AdventureInsteadRule | None = None
    # Слух без фиксированной локации: области, где доступен его контакт
    # (`expedition`/`ruins` — 3101 «Старинные реликвии»; см.
    # `encounters._rumor_available_at`).
    encounter_areas: list[str] = Field(default_factory=list)


class CardEffect(BaseModel):
    """Эффект карты: двусторонний (`front`/`back`) или плоский.

    Плоский формат (без front/back) парсится в `front` через
    `parse_effect`; сторону выбирает `side_of`.
    """

    model_config = ConfigDict(extra="forbid", populate_by_name=True, use_enum_values=True)

    front: EffectSide | None = None
    back: EffectSide | None = None


# Разрешаем рекурсивные ссылки list["Step"] / list["Condition"].
for _model in (
    AllCondition,
    AnyCondition,
    NotCondition,
    Branch,
    CheckStep,
    CheckBySuccessesStep,
    IfStep,
    ForEachInvestigatorStep,
    OptionalStep,
    RollDieStep,
    ChooseLocationStep,
    ChooseMonsterStep,
    ChooseGateTokenStep,
    LookGateTokensStep,
    AmbushStep,
    ExtraEffect,
    EffectVariant,
    ChooseEffectStep,
    ChooseGateStep,
):
    _model.model_rebuild()


ConditionAdapter = TypeAdapter(Condition)


def parse_condition(
    data: Condition | dict[str, Any] | None,
) -> Condition:
    """Валидирует условие (dict → модель по полю `type`)."""
    return ConditionAdapter.validate_python(data)


StepAdapter = TypeAdapter(Step)


def parse_step(data: Step | dict[str, Any]) -> Step:
    """Валидирует один шаг (dict → модель шага по `op`)."""
    return StepAdapter.validate_python(data)


def parse_steps(data: list[Step | dict[str, Any]] | None) -> list[Step]:
    """Валидирует список шагов (dict → модели)."""
    return [parse_step(step) for step in (data or [])]


def parse_effect(data: dict[str, Any] | None) -> CardEffect:
    """Валидирует эффект карты (двусторонний или плоский формат)."""
    if not data:
        return CardEffect()
    if "front" in data or "back" in data:
        return CardEffect.model_validate(data)
    return CardEffect(front=EffectSide.model_validate(data))


def side_of(effect: CardEffect, side: int) -> EffectSide | None:
    """Возвращает сторону эффекта: back для side=1, иначе front."""
    return effect.back if side == 1 else effect.front


def side_trigger_steps(
    side: EffectSide | None,
    trigger: EffectTrigger | str,
) -> list[Step] | None:
    """Шаги стороны для указанного триггера (основной или дополнительный).

    Возвращает None, если триггер на этой стороне не размечен; список
    (возможно пустой) — если размечен (в т.ч. `extra`).
    """
    if side is None:
        return None
    if side.trigger is not None and side.trigger == trigger:
        return side.steps
    for extra in side.extra:
        if extra.trigger == trigger:
            return extra.steps
    return None


class SideMeta(BaseModel):
    """Метаданные стороны эффекта (без шагов).

    Нужны хукам/реакциям, которые смотрят только trigger/event/targets/
    optional: шаги могут быть ещё не размечены/битыми — это не должно
    мешать определить триггер (а ошибку шагов сообщит `apply_effect`).
    """

    model_config = ConfigDict(extra="allow")

    trigger: EffectTrigger | None = None
    event: str | None = None
    optional: bool | None = None
    targets: str | None = None


def read_side_meta(
    data: dict[str, Any] | None, side: int
) -> SideMeta | None:
    """Читает метаданные стороны без валидации шагов.

    Поддерживает двусторонний (front/back) и плоский формат; для
    плоского эффекта обратная сторона (side=1) — пустая.
    """
    if not data:
        return None
    if "front" in data or "back" in data:
        raw = data.get("back" if side == 1 else "front") or {}
    else:
        if side != 0:
            return None
        raw = data
    if not isinstance(raw, dict):
        return None
    try:
        return SideMeta.model_validate(raw)
    except ValidationError:
        return None
