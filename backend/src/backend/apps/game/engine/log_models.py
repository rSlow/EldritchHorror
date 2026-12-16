"""Модели записей лога применения эффектов.

Лог — это результат работы обработчиков `effects.py` (``{"op": ...}``),
а не входной DSL. Каждая запись описана моделью; union по полю ``op``
повторяет приём `effect_models.Step`.

Поле ``extra="allow"`` — переходный период: разметка/тесты могут нести
дополнительные поля, они не теряются при сериализации.
"""

from __future__ import annotations

from typing import Annotated, Literal, Union

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from apps.game.engine.state_models import CardItem, DreamPortal, GateToken


class LogEntryBase(BaseModel):
    """Базовая запись лога: общий конфиг и поле операции."""

    model_config = ConfigDict(extra="allow", populate_by_name=True)

    op: str


class GainAmounts(BaseModel):
    """Сколько чего получено (для op=gain)."""

    model_config = ConfigDict(extra="allow")

    clues: int = 0
    focus: int = 0
    resources: int = 0


class MonsterDamageLog(BaseModel):
    """Урон конкретному монстру (вложенный результат)."""

    model_config = ConfigDict(extra="allow")

    token_id: int
    damage: int
    defeated: bool = False


class InvestigatorLog(BaseModel):
    """Лог шагов для одного сыщика (for_each_investigator)."""

    model_config = ConfigDict(extra="allow")

    player_id: int
    log: list["EffectLogEntry"] = Field(default_factory=list)


class RestoreLog(LogEntryBase):
    """op=restore: восстановление здоровья/рассудка."""

    op: Literal["restore"] = "restore"
    player_id: int
    health: int = 0
    sanity: int = 0


class LoseLog(LogEntryBase):
    """op=lose: потеря здоровья/рассудка (deferred — отложено реакцией)."""

    op: Literal["lose"] = "lose"
    player_id: int
    health: int = 0
    sanity: int = 0
    defeated: bool = False
    deferred: list[str] = Field(default_factory=list)


class BonusDiceLog(LogEntryBase):
    """op=bonus_dice: пассивка доп. кубиков (читает хук проверок)."""

    op: Literal["bonus_dice"] = "bonus_dice"
    player_id: int
    amount: int = 1
    skill: str | None = None
    scope: str = "any"
    once_per_round: bool = False


class ReallocateImprovementsLog(LogEntryBase):
    """op=reallocate_improvements: обмен жетонов улучшений (Лола)."""

    op: Literal["reallocate_improvements"] = "reallocate_improvements"
    player_id: int | None = None
    spent: dict[str, int] = Field(default_factory=dict)
    improved: dict[str, int] = Field(default_factory=dict)
    skipped: str | None = None


class ClueOnOtherConditionLog(LogEntryBase):
    """op=clue_on_other_condition: пассивка Жаклин (читает gain_condition)."""

    op: Literal["clue_on_other_condition"] = "clue_on_other_condition"
    player_id: int = 0


class ClueToSanityLog(LogEntryBase):
    """op=clue_to_sanity: пассивка Нормана (читает оплата улик)."""

    op: Literal["clue_to_sanity"] = "clue_to_sanity"
    player_id: int = 0


class RemoveDebtOnceLog(LogEntryBase):
    """op=remove_debt_once: пассивка Дженни (читает gain_condition)."""

    op: Literal["remove_debt_once"] = "remove_debt_once"
    player_id: int = 0


class MoveAfterCloseGateLog(LogEntryBase):
    """op=move_after_close_gate: пассивка Акачи (читает close_gate)."""

    op: Literal["move_after_close_gate"] = "move_after_close_gate"
    player_id: int = 0


class MonsterCheckCapLog(LogEntryBase):
    """op=monster_check_cap: пассивка ограничения ужаса/ущерба монстра."""

    op: Literal["monster_check_cap"] = "monster_check_cap"
    player_id: int
    horror: int | None = None
    damage: int | None = None


class PreventDelayLog(LogEntryBase):
    """op=prevent_delay: пассивка «нельзя задержать»."""

    op: Literal["prevent_delay"] = "prevent_delay"
    player_id: int


class DoubleImproveLog(LogEntryBase):
    """op=double_improve: пассивка «улучшить навык дважды»."""

    op: Literal["double_improve"] = "double_improve"
    player_id: int


class ClueRerollLog(LogEntryBase):
    """op=clue_reroll: пассивка «улика — 2 кубика» (читают проверки)."""

    op: Literal["clue_reroll"] = "clue_reroll"
    player_id: int = 0
    dice_per_clue: int = 2


class RerollDiceLog(LogEntryBase):
    """op=reroll_dice: пассивка бесплатного переброса кубиков.

    `amount` — число кубиков (или `"any"`/`"match"`); `skill`/`scope` —
    фильтры проверки; `once_per_round` — раз в раунд. Читает
    `effect_hooks.inventory_reroll_profile`.
    """

    op: Literal["reroll_dice"] = "reroll_dice"
    player_id: int = 0
    amount: int | str = 1
    skill: str | None = None
    scope: str = "any"
    once_per_round: bool = False


class RevealOtherConditionLog(LogEntryBase):
    """op=reveal_other_condition: пассивка «посмотреть оборот взятой
    карты» (читает notify_condition_gained; 955 «Видения»)."""

    op: Literal["reveal_other_condition"] = "reveal_other_condition"
    player_id: int = 0


class PreventLossLog(LogEntryBase):
    """op=prevent_loss: защита от потери."""

    op: Literal["prevent_loss"] = "prevent_loss"
    amount: int
    prevented_total: int = 0


class GainLog(LogEntryBase):
    """op=gain: получение улик/собранности."""

    op: Literal["gain"] = "gain"
    player_id: int
    gained: GainAmounts = Field(default_factory=GainAmounts)


class SpendLog(LogEntryBase):
    """op=spend: трата улик/собранности/ресурсов (фактические суммы)."""

    op: Literal["spend"] = "spend"
    player_id: int
    clues: int = 0
    focus: int = 0
    resources: int = 0


class ModifySkillLog(LogEntryBase):
    """op=modify_skill: изменение значения навыка."""

    op: Literal["modify_skill"] = "modify_skill"
    player_id: int
    skill: str
    amount: int


class ImproveSkillLog(LogEntryBase):
    """op=improve_skill: улучшение навыка (или выбор навыка — pending)."""

    op: Literal["improve_skill"] = "improve_skill"
    player_id: int
    skill: str = ""
    amount: int = 0
    pending: bool = False
    pending_id: str | None = None


class LoseImprovementLog(LogEntryBase):
    """op=lose_improvement: сброс жетона улучшения навыка (или выбор — pending)."""

    op: Literal["lose_improvement"] = "lose_improvement"
    player_id: int
    skill: str = ""
    updated: bool = False
    pending: bool = False
    pending_id: str | None = None


class GainTicketLog(LogEntryBase):
    """op=gain_ticket: получение билета (transport — вид транспорта)."""

    op: Literal["gain_ticket"] = "gain_ticket"
    player_id: int
    transport: str = ""
    count: int = 1


class GainItemLog(LogEntryBase):
    """op=gain_item: получение карты-предмета (или пропуск — `skipped`).

    `owner_player_id` заполняется, если явную карту взять нельзя: она уже
    у сыщика (в т.ч. у другого/победившего) — индикация для UI.
    `pending`/`pending_id`/`options` — из резерва несколько подходящих
    карт: задан выбор игрока (`pending kind="item"`, `options` — id карт).
    """

    op: Literal["gain_item"] = "gain_item"
    player_id: int
    item: CardItem | None = None
    skipped: str = ""
    card_id: int | None = None
    card_name: str = ""
    owner_player_id: int | None = None
    pending: bool = False
    pending_id: str | None = None
    options: list[int] = Field(default_factory=list)


class DiscardItemLog(LogEntryBase):
    """op=discard_item: сброс карты-предмета."""

    op: Literal["discard_item"] = "discard_item"
    player_id: int


class DiscardItemsLog(LogEntryBase):
    """op=discard_items: сброс нескольких карт-предметов.

    `card_ids` — какие карты реально сброшены (после ответа игрока —
    выбранные им). `pending=true` — игроку задан множественный выбор
    (`pending kind="items"`), `options` — id карт-кандидатов.
    """

    op: Literal["discard_items"] = "discard_items"
    player_id: int
    card_ids: list[int] = Field(default_factory=list)
    pending: bool = False
    pending_id: str | None = None
    options: list[int] = Field(default_factory=list)


class GainConditionLog(LogEntryBase):
    """op=gain_condition: получение состояния (replaced — заменённое).

    `clue_offers` — сыщики с пассивкой «улика за чужое состояние»
    (Жаклин), которым задан вопрос (`pending kind="optional"`);
    `debt_offers` — кому предложено сбросить взятый «Долг» (Дженни).
    Решение принимает игрок при разрешении pending.
    """

    op: Literal["gain_condition"] = "gain_condition"
    player_id: int
    name: str = ""
    replaced: str | None = None
    clue_offers: list[int] = Field(default_factory=list)
    debt_offers: list[int] = Field(default_factory=list)
    # `reveal_offers` — кому предложено посмотреть оборот взятой карты
    # (пассивка `reveal_other_condition`, 955 «Видения»).
    reveal_offers: list[int] = Field(default_factory=list)


class DiscardConditionLog(LogEntryBase):
    """op=discard_condition: сброс состояния.

    `pending=true` — `select=true` без `name`/`subtype`: игроку задан
    вопрос (`pending kind="condition"`), какое состояние сбросить.
    """

    op: Literal["discard_condition"] = "discard_condition"
    player_id: int
    name: str = ""
    pending: bool = False
    pending_id: str | None = None


class MoveLog(LogEntryBase):
    """op=move: перемещение сыщика."""

    op: Literal["move"] = "move"
    player_id: int
    from_location: str = Field(alias="from")
    to_location: str = Field(alias="to")


class DelayLog(LogEntryBase):
    """op=delay: задержка сыщика (`prevented` — пассивка prevent_delay)."""

    op: Literal["delay"] = "delay"
    player_id: int
    prevented: bool = False


class DefeatLog(LogEntryBase):
    """op=defeat: выбывание сыщика."""

    op: Literal["defeat"] = "defeat"
    player_id: int


class CheckLog(LogEntryBase):
    """op=check: проверка навыка с ветвлением (`dice_count` — с бонусами).

    `clues_spent` — сколько улик потрачено на перебросы кубиков.
    """

    op: Literal["check"] = "check"
    skill: str
    dice_count: int = 0
    successes: int
    passed: bool
    clues_spent: int = 0
    branch: list["EffectLogEntry"] = Field(default_factory=list)
    # Проверка приостановлена на выбор перебросов (pending check_reroll).
    pending: bool = False
    pending_id: str | None = None


class CheckBySuccessesLog(LogEntryBase):
    """op=check_by_successes: ветвление по числу успехов."""

    op: Literal["check_by_successes"] = "check_by_successes"
    skill: str
    successes: int
    clues_spent: int = 0
    branch: list["EffectLogEntry"] = Field(default_factory=list)
    # Проверка приостановлена на выбор перебросов (pending check_reroll).
    pending: bool = False
    pending_id: str | None = None


class IfLog(LogEntryBase):
    """op=if: условное ветвление."""

    op: Literal["if"] = "if"
    condition_met: bool
    branch: list["EffectLogEntry"] = Field(default_factory=list)


class DamageMonsterLog(LogEntryBase):
    """op=damage_monster: урон монстру."""

    op: Literal["damage_monster"] = "damage_monster"
    token_id: int
    damage: int
    defeated: bool = False


class DamageMonstersInLocationLog(LogEntryBase):
    """op=damage_monsters_in_location: урон всем монстрам локации."""

    op: Literal["damage_monsters_in_location"] = "damage_monsters_in_location"
    location: str = ""
    results: list[MonsterDamageLog] = Field(default_factory=list)


class RemoveMonsterLog(LogEntryBase):
    """op=remove_monster: удаление монстра эффектом."""

    op: Literal["remove_monster"] = "remove_monster"
    token_id: int
    removed: bool = True


class SpawnMonsterLog(LogEntryBase):
    """op=spawn_monster: выставление монстров (+ их on_spawn).

    `location` — одна локация; `locations` — список локаций при выкладке
    по фильтру `each_location` (пишется, только если локаций несколько).
    """

    op: Literal["spawn_monster"] = "spawn_monster"
    location: str = ""
    locations: list[str] = Field(
        default_factory=list, exclude_if=lambda v: not v)
    spawned: list[int] = Field(default_factory=list)
    log: list["EffectLogEntry"] = Field(default_factory=list)


class HealMonsterLog(LogEntryBase):
    """op=heal_monster: восстановление монстра (или всех монстров поля).

    `all=true` (3004 «Тёмная сила»): лечатся ВСЕ монстры — тогда
    `token_ids`/`healed_total` содержат список и сумму, `token_id=None`.
    """

    op: Literal["heal_monster"] = "heal_monster"
    token_id: int | None = None
    healed: int = 0
    current_health: int = 0
    token_ids: list[int] = Field(default_factory=list)
    healed_total: int = 0


class SurgeLog(LogEntryBase):
    """op=surge: наплыв монстров (3057 «Призванные в наш мир»).

    `location` — локация наплыва (пусто — обычный наплыв по вратам
    знамения); `spawned` — id выложенных монстров.
    """

    op: Literal["surge"] = "surge"
    location: str = ""
    symbol: str = ""
    spawned: list[int] = Field(default_factory=list)


class DrawMythosLog(LogEntryBase):
    """op=draw_mythos: розыгрыш следующей карты Мифа (3054).

    `card_id`/`name`/`kind` — вытянутая карта; `log` — вложенный лог её
    розыгрыша; `error` — сообщение, если колода мифов исчерпана.
    """

    op: Literal["draw_mythos"] = "draw_mythos"
    card_id: int | None = None
    name: str = ""
    kind: str = ""
    log: list["EffectLogEntry"] = Field(default_factory=list)
    error: str = ""


class DiscardPortalsLog(LogEntryBase):
    """op=discard_portals: сброшены все порталы снов (3162).

    `count` — сколько порталов сброшено; `portals` — сброшенные порталы.
    """

    op: Literal["discard_portals"] = "discard_portals"
    count: int = 0
    portals: list[DreamPortal] = Field(default_factory=list)


class SpawnPortalLog(LogEntryBase):
    """op=spawn_portal: открыты порталы снов (3162).

    `portals` — открытые порталы (`DreamPortal`: локация на поле и
    локация Мира грёз); `requested` — сколько просили открыть.
    """

    op: Literal["spawn_portal"] = "spawn_portal"
    requested: int = 0
    portals: list[DreamPortal] = Field(default_factory=list)


class ShuffleGatesLog(LogEntryBase):
    """op=shuffle_gates: стопка жетонов врат перемешана (3170).

    `shuffled` — стопка перемешана (False — модель жетонов не
    используется / стопка и сброс пусты).
    """

    op: Literal["shuffle_gates"] = "shuffle_gates"
    shuffled: bool = False


class GateTokenLocationLog(LogEntryBase):
    """op=gate_token_location: локация верхнего жетона стопки врат (3172).

    `location` — локация верхнего жетона (пусто — стопка пуста);
    `store_as` — поле контекста, куда положено значение.
    """

    op: Literal["gate_token_location"] = "gate_token_location"
    location: str = ""
    store_as: str = "gate_location"


class MoveMonsterLog(LogEntryBase):
    """op=move_monster: перемещение монстра."""

    op: Literal["move_monster"] = "move_monster"
    token_id: int
    from_location: str = Field(alias="from")
    to_location: str = Field(alias="to")


class MoveTowardLog(LogEntryBase):
    """op=move_toward: приближение сыщика/монстра к цели."""

    op: Literal["move_toward"] = "move_toward"
    target_kind: str = "monster"
    player_id: int | None = None
    token_id: int | None = None
    from_location: str = Field(default="", alias="from")
    to_location: str = Field(default="", alias="to")
    distance: int = 0
    moved: bool = False


class NearestLocationLog(LogEntryBase):
    """op=nearest_location: поиск ближайшей локации."""

    op: Literal["nearest_location"] = "nearest_location"
    target_kind: str
    location: str | None = None
    found: bool = False
    player_id: int | None = None


class OpenGateLog(LogEntryBase):
    """op=open_gate: открытие врат.

    `locations`/`symbols`/`monster_token_ids` — ВСЕ открытые врата шага
    (несколько при `from_discard` с `count` > 1: 3165 «Прорыв врат»);
    одиночные `location_id`/`symbol`/`monster_token_id` — последние из
    них (обратная совместимость). `from_discard` — врата открывались из
    сброса жетонов врат.
    """

    op: Literal["open_gate"] = "open_gate"
    location_id: str
    symbol: str | None = None
    monster_token_id: int | None = None
    doom: int = 0
    from_discard: bool = False
    locations: list[str] = Field(default_factory=list)
    symbols: list[str] = Field(default_factory=list)
    monster_token_ids: list[int] = Field(default_factory=list)


class CloseGateLog(LogEntryBase):
    """op=close_gate: сброс врат с поля.

    `log` — вложенный лог пассивки «переместиться после закрытия врат в
    Ином мире» (Акачи: optional/выбор локации).
    """

    op: Literal["close_gate"] = "close_gate"
    location: str = ""
    removed: bool = False
    forbidden: bool = False
    # Пассивка `close_gate_ends_rumor` (3044 «Расколотая реальность»):
    # вместо закрытия врат прекращён слух — его id в `ended_card_id`.
    ended_rumor: bool = False
    ended_card_id: int | None = None
    log: list["EffectLogEntry"] = Field(default_factory=list)


class SkipDamageLog(LogEntryBase):
    """op=skip_damage: способность монстра пропускает проверку ущерба."""

    op: Literal["skip_damage"] = "skip_damage"


class StartCombatLog(LogEntryBase):
    """op=start_combat: отложенный бой из эффекта.

    `pending_ids` — очередь боёв при `all_in_location=true` (3088 «Несметная
    орда»: по pending на каждого монстра в локации); `skipped` — причина,
    по которой бой не начат (монстров нет).
    """

    op: Literal["start_combat"] = "start_combat"
    token_id: int | None = None
    player_id: int | None = None
    deferred: bool = True
    pending_id: str | None = None
    pending_ids: list[str] = Field(default_factory=list)
    skipped: str = ""


class AmbushLog(LogEntryBase):
    """op=ambush: монстр напал из засады на сыщика."""

    op: Literal["ambush"] = "ambush"
    player_id: int
    token_id: int | None = None
    card_id: int | None = None
    name: str = ""
    location: str = ""
    pending_id: str | None = None


class ChooseLocationLog(LogEntryBase):
    """op=choose_location: выбор локации игроком.

    `pending=True` — вопрос задан; `chosen` — локация, если вариант был
    единственным и шаги применились сразу; `log` — лог этих шагов.
    """

    op: Literal["choose_location"] = "choose_location"
    options: list[str] = Field(default_factory=list)
    pending: bool = False
    pending_id: str | None = None
    chosen: str | None = None
    skipped: str | None = None
    log: list["EffectLogEntry"] = Field(default_factory=list)


class ChooseEffectLog(LogEntryBase):
    """op=choose_effect: выбор ветки эффектов игроком.

    `choices` — подписи вариантов; `pending=True` — вопрос задан
    (`choice={"variant": N}`); `chosen` — выбранный вариант, если он был
    единственным и шаги применились сразу; `log` — лог этих шагов.
    """

    op: Literal["choose_effect"] = "choose_effect"
    choices: list[str] = Field(default_factory=list)
    pending: bool = False
    pending_id: str | None = None
    chosen: str | None = None
    skipped: str | None = None
    log: list["EffectLogEntry"] = Field(default_factory=list)


class ChooseGateLog(LogEntryBase):
    """op=choose_gate: выбор одних открытых врат на поле игроком.

    `options` — id локаций врат (варианты); `pending=True` — вопрос задан
    (`choice={"location": ...}`); `chosen` — локация, если врата были
    одни и шаги применились сразу; `skipped` — почему пропущено.
    """

    op: Literal["choose_gate"] = "choose_gate"
    options: list[str] = Field(default_factory=list)
    pending: bool = False
    pending_id: str | None = None
    chosen: str | None = None
    skipped: str | None = None
    log: list["EffectLogEntry"] = Field(default_factory=list)


class ChooseMonsterLog(LogEntryBase):
    """op=choose_monster: выбор монстра игроком.

    `pending=True` — вопрос задан; `chosen` — token_id, если монстр был
    единственным и шаги применились сразу; `skipped` — почему пропущено.
    """

    op: Literal["choose_monster"] = "choose_monster"
    options: list[str] = Field(default_factory=list)
    pending: bool = False
    pending_id: str | None = None
    chosen: int | None = None
    skipped: str | None = None
    log: list["EffectLogEntry"] = Field(default_factory=list)


class RemoveMonstersInLocationLog(LogEntryBase):
    """op=remove_monsters_in_location: сброс всех монстров локации.

    `skipped` — token_id эпических монстров (их нельзя убрать эффектом).
    """

    op: Literal["remove_monsters_in_location"] = "remove_monsters_in_location"
    location: str = ""
    removed: list[int] = Field(default_factory=list)
    skipped: list[int] = Field(default_factory=list)


class ExchangeHealthSanityLog(LogEntryBase):
    """op=exchange_health_sanity: обмен здоровья и рассудка (Лили Чен)."""

    op: Literal["exchange_health_sanity"] = "exchange_health_sanity"
    player_id: int | None = None
    source: str | None = None
    amount: int = 0
    restored: int = 0
    skipped: str | None = None
    defeated: bool = False


class ChooseGateTokenLog(LogEntryBase):
    """op=choose_gate_token: просмотр/выбор верхнего жетона врат (Акачи).

    `tokens` — верхние жетоны (что игрок увидел); `pending=True` — задан
    вопрос (`choice={"gate_token": N}`); `skipped` — почему пропущено.
    """

    op: Literal["choose_gate_token"] = "choose_gate_token"
    tokens: list[GateToken] = Field(default_factory=list)
    pending: bool = False
    pending_id: str | None = None
    skipped: str | None = None
    log: list["EffectLogEntry"] = Field(default_factory=list)


class LookGateTokensLog(LogEntryBase):
    """op=look_gate_tokens: просмотр N верхних жетонов врат и перекладка.

    `tokens` — верхние жетоны (что игрок увидел); `pending=True` — задан
    вопрос (`choice={"gate_tokens_top": [...], "gate_tokens_bottom":
    [...]}`); `skipped` — почему пропущено.
    """

    op: Literal["look_gate_tokens"] = "look_gate_tokens"
    tokens: list[GateToken] = Field(default_factory=list)
    pending: bool = False
    pending_id: str | None = None
    skipped: str | None = None
    log: list["EffectLogEntry"] = Field(default_factory=list)


class RevealGateTokensLog(LogEntryBase):
    """op=reveal_gate_tokens: верхние жетоны врат перевёрнуты лицом вверх.

    `tokens` — перевёрнутые жетоны (сверху вниз); `shuffled` — перед этим
    стопка врат перемешана; `skipped` — почему пропущено.
    """

    op: Literal["reveal_gate_tokens"] = "reveal_gate_tokens"
    tokens: list[GateToken] = Field(default_factory=list)
    shuffled: bool = False
    skipped: str | None = None


class ModifyDoomLog(LogEntryBase):
    """op=modify_doom: изменение безысходности.

    `replaced` — повышение заменено правилом «вместо этого …» (3192
    «Земля содрогнётся»: разыграна карта бедствия); `log` — вложенный
    лог шагов замены.
    """

    op: Literal["modify_doom"] = "modify_doom"
    amount: int
    doom: int
    replaced: bool = False
    log: list["EffectLogEntry"] = Field(default_factory=list)


class PlaceElderTokenLog(LogEntryBase):
    """op=place_elder_token: жетоны Древних положены."""

    op: Literal["place_elder_token"] = "place_elder_token"
    place: str = ""
    placed: int = 0
    division: int | None = None
    symbol: str | None = None
    doom_value: int | None = None
    location: str = ""
    player_id: int | None = None
    card_id: int | None = None


class DiscardElderTokenLog(LogEntryBase):
    """op=discard_elder_token: жетоны Древних сняты."""

    op: Literal["discard_elder_token"] = "discard_elder_token"
    place: str = ""
    removed: int = 0
    division: int | None = None
    symbol: str | None = None
    doom_value: int | None = None
    location: str = ""
    player_id: int | None = None
    card_id: int | None = None


class DiscardOngoingLog(LogEntryBase):
    """op=discard_ongoing: активная карта Мифа прекращена/сброшена.

    `select: true` (3022): `options` — подходящие активные карты,
    `chosen` — единственная подходящая (снята сразу) либо `pending` /
    `pending_id` — вопрос игроку (`pending kind="ongoing"`); `skipped` —
    почему шаг ничего не сделал.
    """

    op: Literal["discard_ongoing"] = "discard_ongoing"
    card_id: int | None = None
    name: str = ""
    kind: str = ""
    removed: bool = False
    skipped: str | None = None
    options: list[str] = Field(default_factory=list)
    chosen: int | None = None
    pending: bool = False
    pending_id: str = ""


class PlaceCardTokenLog(LogEntryBase):
    """op=place_card_token: жетоны положены на активную карту Мифа."""

    op: Literal["place_card_token"] = "place_card_token"
    card_id: int | None = None
    kind: str = ""
    placed: int = 0


class DiscardCardTokenLog(LogEntryBase):
    """op=discard_card_token: жетоны сняты с активной карты Мифа."""

    op: Literal["discard_card_token"] = "discard_card_token"
    card_id: int | None = None
    kind: str = ""
    removed: int = 0


class PlayDisasterLog(LogEntryBase):
    """op=play_disaster: разыграна карта бедствия."""

    op: Literal["play_disaster"] = "play_disaster"
    card_id: int | None = None
    name: str = ""
    played: bool = False
    skipped: str | None = None
    log: list["EffectLogEntry"] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)


class DestroyCityLog(LogEntryBase):
    """op=destroy_city: город разрушен (Разрушенные города)."""

    op: Literal["destroy_city"] = "destroy_city"
    location: str = ""
    destroyed: bool = False
    skipped: str | None = None


class StartAdventureLog(LogEntryBase):
    """op=start_adventure: открыто приключение серии/этапа."""

    op: Literal["start_adventure"] = "start_adventure"
    card_id: int | None = None
    name: str = ""
    series: str = ""
    stage: str = ""
    started: bool = False
    skipped: str | None = None


class CompleteAdventureLog(LogEntryBase):
    """op=complete_adventure: приключение завершено (открыт следующий этап)."""

    op: Literal["complete_adventure"] = "complete_adventure"
    card_id: int | None = None
    name: str = ""
    next_card_id: int | None = None
    next_name: str = ""
    stage: str = ""
    finished: bool = False


class SetAdventureLocationLog(LogEntryBase):
    """op=set_adventure_location: жетон приключения положен в локацию."""

    op: Literal["set_adventure_location"] = "set_adventure_location"
    location: str = ""
    applied: bool = False


class ResolvePersonalStoryLog(LogEntryBase):
    """op=resolve_personal_story: личная история разрешена."""

    op: Literal["resolve_personal_story"] = "resolve_personal_story"
    player_id: int | None = None
    card_id: int | None = None
    outcome: str = ""
    outcome_card_id: int | None = None
    applied: bool = False


class ForbidEncounterLog(LogEntryBase):
    """op=forbid_encounter: сыщику запрещены контакты в этой фазе."""

    op: Literal["forbid_encounter"] = "forbid_encounter"
    player_id: int | None = None
    applied: bool = False


class ForbidRestLog(LogEntryBase):
    """op=forbid_rest: пассивный запрет отдыха (3024 «Под наблюдением»)."""

    op: Literal["forbid_rest"] = "forbid_rest"
    active: bool = True


class ForbidCloseGateLog(LogEntryBase):
    """op=forbid_close_gate: запрет закрывать врата (3040)."""

    op: Literal["forbid_close_gate"] = "forbid_close_gate"
    active: bool = True


class ForbidExpeditionLog(LogEntryBase):
    """op=forbid_expedition: запрет экспедиционных контактов (3043)."""

    op: Literal["forbid_expedition"] = "forbid_expedition"
    active: bool = True


class SearchAmbushLog(LogEntryBase):
    """op=search_ambush: поисковый контакт заменён засадой (3100)."""

    op: Literal["search_ambush"] = "search_ambush"
    active: bool = True


class ReplaceDoomIncreaseLog(LogEntryBase):
    """op=replace_doom_increase: пассивная замена повышения doom (3192)."""

    op: Literal["replace_doom_increase"] = "replace_doom_increase"
    active: bool = True


class AwakenAncientLog(LogEntryBase):
    """op=awaken_ancient: лист Древнего перевёрнут (Сизигия).

    `awakened` — лист перевёрнут этим шагом (False — Древний уже пробуждён).
    """

    op: Literal["awaken_ancient"] = "awaken_ancient"
    awakened: bool = False


class ResolveEncounterLog(LogEntryBase):
    """op=resolve_encounter: контакт разыгран (возобновление после засады).

    `card_id`/`name` — вытянутая карта контакта; `kind` — код колоды;
    `skipped` — причина, по которой контакт не разыгран.
    """

    op: Literal["resolve_encounter"] = "resolve_encounter"
    kind: str = ""
    card_id: int | None = None
    name: str = ""
    skipped: str | None = None


class ModifySheetTokensLog(LogEntryBase):
    """op=modify_sheet_tokens: жетоны на листе Древнего изменены."""

    op: Literal["modify_sheet_tokens"] = "modify_sheet_tokens"
    kind: str = "sanity"
    amount: int = 0
    total: int = 0


class PlaceClueLog(LogEntryBase):
    """op=place_clue: выставление улик.

    `pending_ids` — id `pending kind="location"` ведущему, если жетонов
    улик не осталось и локацию выбирает ведущий.
    """

    op: Literal["place_clue"] = "place_clue"
    location: str = ""
    count: int = 1
    pending_ids: list[str] = Field(default_factory=list)


class DiscardClueLog(LogEntryBase):
    """op=discard_clue: сброс улики."""

    op: Literal["discard_clue"] = "discard_clue"
    location: str = ""


class TakeClueLog(LogEntryBase):
    """op=take_clue: улика взята с поля в локацию сыщика."""

    op: Literal["take_clue"] = "take_clue"
    player_id: int
    location: str = ""
    taken: bool = False


class MoveClueLog(LogEntryBase):
    """op=move_clue: перемещение улики с поля."""

    op: Literal["move_clue"] = "move_clue"
    from_location: str = Field(default="", alias="from")
    to_location: str = Field(default="", alias="to")
    moved: bool = False


class ForEachInvestigatorLog(LogEntryBase):
    """op=for_each_investigator: шаги для каждого сыщика."""

    op: Literal["for_each_investigator"] = "for_each_investigator"
    results: list[InvestigatorLog] = Field(default_factory=list)


class DiscardSelfLog(LogEntryBase):
    """op=discard_self: отметка сброса карты-источника."""

    op: Literal["discard_self"] = "discard_self"


class FlipSelfLog(LogEntryBase):
    """op=flip_self: переворот карты-источника."""

    op: Literal["flip_self"] = "flip_self"
    flipped: bool = False
    side: int | None = None
    back_log: list["EffectLogEntry"] = Field(default_factory=list)


class RollDieLog(LogEntryBase):
    """op=roll_die: простой бросок d6 с ветвлением."""

    op: Literal["roll_die"] = "roll_die"
    die: int
    branch: list["EffectLogEntry"] = Field(default_factory=list)


class OptionalLog(LogEntryBase):
    """op=optional: необязательный шаг."""

    op: Literal["optional"] = "optional"
    pending: bool = False
    skipped: str | None = None
    pending_id: str | None = None
    log: list["EffectLogEntry"] = Field(default_factory=list)


class ModifyCostLog(LogEntryBase):
    """op=modify_cost: пассивка изменения цены карт резерва (читает do_acquire)."""

    op: Literal["modify_cost"] = "modify_cost"
    player_id: int
    amount: int = -1
    min_cost: int = 0


class AcquireGiftLog(LogEntryBase):
    """op=acquire_gift: пассивка «можно позволить другим взять карты»."""

    op: Literal["acquire_gift"] = "acquire_gift"
    player_id: int


class TradeAnywhereLog(LogEntryBase):
    """op=trade_anywhere: обмен в любой локации (флаг для do_trade).

    `items` — какие виды предметов разрешены в другой локации (None — все).
    """

    op: Literal["trade_anywhere"] = "trade_anywhere"
    player_id: int = 0
    items: list[str] | None = None


class ChoosePlayerLog(LogEntryBase):
    """op=choose_player: выбор сыщика игроком."""

    op: Literal["choose_player"] = "choose_player"
    options: list[str] = Field(default_factory=list)
    pending: bool = False
    pending_id: str | None = None
    chosen: int | None = None
    skipped: str | None = None
    log: list["EffectLogEntry"] = Field(default_factory=list)


class GrantActionLog(LogEntryBase):
    """op=grant_action: выдано дополнительное действие (target_player_id)."""

    op: Literal["grant_action"] = "grant_action"
    player_id: int | None = None
    target: str | int = "other"
    target_player_id: int | None = None
    action: str | None = None
    skill: str | None = None
    modifier: int | None = None
    deferred: bool = False


class LogLog(LogEntryBase):
    """op=log: сообщение в лог."""

    op: Literal["log"] = "log"
    message: str = ""


class AdvanceMysteryLog(LogEntryBase):
    """op=advance_mystery: продвижение текущей тайны («приоткрыть тайну»).

    `progress` — накопленный прогресс; `solved` — тайна разгадана этим
    шагом; `solved_count`/`required` — разгадано всего и нужно для
    победы; `victory` — победа сыщиков; `is_final` — последняя тайна;
    `skipped` — причина, по которой шаг ничего не сделал.
    """

    op: Literal["advance_mystery"] = "advance_mystery"
    card_id: int | None = None
    name: str = ""
    progress: int = 0
    target: int | None = None
    solved: bool = False
    solved_count: int = 0
    required: int = 3
    # Ми-го: вместо тайны продвинуто приключение (см. MysteryResult)
    adventure_card_id: int | None = None
    adventure_name: str = ""
    adventure_stage: str = ""
    adventure_elder_tokens: int = 0
    victory: bool = False
    is_final: bool = False
    skipped: str | None = None


class EndGameLog(LogEntryBase):
    """op=end_game: партия завершена по правилу карты (победа/поражение)."""

    op: Literal["end_game"] = "end_game"
    result: str = "defeat"
    reason: str = ""


class CountLog(LogEntryBase):
    """op=count: посчитано объектов и сохранено в контекст."""

    op: Literal["count"] = "count"
    what: str = ""
    count: int = 0
    store_as: str = "count"


class AdvanceOmenLog(LogEntryBase):
    """op=advance_omen: сдвиг жетона знамений."""

    op: Literal["advance_omen"] = "advance_omen"
    omen: int = 0
    symbol: str = ""
    doom: int = 0
    gates: int = 0


class ReckoningLog(LogEntryBase):
    """op=reckoning: Расплата (сколько раз и её записи лога)."""

    op: Literal["reckoning"] = "reckoning"
    times: int = 1
    log: list["EffectLogEntry"] = Field(default_factory=list)


class DiscardGatesLog(LogEntryBase):
    """op=discard_gates: врата сняты с поля в сброс врат."""

    op: Literal["discard_gates"] = "discard_gates"
    symbol: str | None = None
    locations: list[str] = Field(default_factory=list)
    count: int = 0


class DiscardDefeatedLog(LogEntryBase):
    """op=discard_defeated: имущество побеждённых сыщиков сброшено."""

    op: Literal["discard_defeated"] = "discard_defeated"
    player_ids: list[int] = Field(default_factory=list)
    cards: int = 0
    removed: list[int] = Field(default_factory=list)


class DiscardTicketsLog(LogEntryBase):
    """op=discard_tickets: билеты убраны."""

    op: Literal["discard_tickets"] = "discard_tickets"
    transport: str | None = None
    player_ids: list[int] = Field(default_factory=list)
    count: int = 0


class RemoveEncounterCardsLog(LogEntryBase):
    """op=remove_encounter_cards: карты локации изъяты из колоды контактов."""

    op: Literal["remove_encounter_cards"] = "remove_encounter_cards"
    deck: str = ""
    location: str = ""
    card_ids: list[int] = Field(default_factory=list)
    count: int = 0


class SetExpeditionLog(LogEntryBase):
    """op=set_expedition: жетон экспедиции поставлен/убран."""

    op: Literal["set_expedition"] = "set_expedition"
    location_id: str = ""
    removed: bool = False


class SetOmenLog(LogEntryBase):
    """op=set_omen: жетон знамений поставлен на деление круга."""

    op: Literal["set_omen"] = "set_omen"
    omen: int = 0
    symbol: str = ""
    doom: int = 0
    gates: int = 0
    chosen: int | None = None
    pending: bool = False
    pending_id: str = ""


class CloseGateEndsRumorLog(LogEntryBase):
    """op=close_gate_ends_rumor: пассивное правило «закрыть врата →
    прекратить слух» (3044) — только маркер в разметке."""

    op: Literal["close_gate_ends_rumor"] = "close_gate_ends_rumor"


class DiscardReserveLog(LogEntryBase):
    """op=discard_reserve: карты резерва активов сброшены."""

    op: Literal["discard_reserve"] = "discard_reserve"
    card_ids: list[int] = Field(default_factory=list)
    count: int = 0


class FillReserveLog(LogEntryBase):
    """op=fill_reserve: резерв активов добран из колоды активов."""

    op: Literal["fill_reserve"] = "fill_reserve"
    card_ids: list[int] = Field(default_factory=list)
    count: int = 0


class ReturnSolvedMysteryLog(LogEntryBase):
    """op=return_solved_mystery: разгаданная тайна возвращена в колоду."""

    op: Literal["return_solved_mystery"] = "return_solved_mystery"
    card_ids: list[int] = Field(default_factory=list)
    names: list[str] = Field(default_factory=list)
    count: int = 0


class SetDoomLog(LogEntryBase):
    """op=set_doom: безысходность установлена в значение."""

    op: Literal["set_doom"] = "set_doom"
    value: int = 0
    doom: int = 0
    delta: int = 0
    awakened: bool = False


class RemoveAssetsByCostLog(LogEntryBase):
    """op=remove_assets_by_cost: активы по цене убраны в коробку."""

    op: Literal["remove_assets_by_cost"] = "remove_assets_by_cost"
    min_cost: int = 0
    card_ids: list[int] = Field(default_factory=list)
    count: int = 0


class LoseSplitLog(LogEntryBase):
    """op=lose_split: потеря здоровья и/или рассудка на выбор игрока."""

    op: Literal["lose_split"] = "lose_split"
    player_id: int
    amount: int = 0
    pending: bool = False
    pending_id: str | None = None
    skipped: str = ""


class DiscardCluesLog(LogEntryBase):
    """op=discard_clues: сброс улик из инвентаря сыщика."""

    op: Literal["discard_clues"] = "discard_clues"
    player_id: int
    clues: int = 0
    pending: bool = False
    pending_id: str | None = None
    skipped: str = ""


class ShuffleEncounterDeckLog(LogEntryBase):
    """op=shuffle_encounter_deck: перетасована колода контактов."""

    op: Literal["shuffle_encounter_deck"] = "shuffle_encounter_deck"
    deck: str = ""
    shuffled: bool = False
    skipped: str = ""


class FlipAllSpellsLog(LogEntryBase):
    """op=flip_all_spells: перевёрнуты заклинания и разыграны их эффекты.

    `card_ids` — перевёрнутые заклинания; `log` — вложенные логи эффектов
    новых сторон заклинаний.
    """

    op: Literal["flip_all_spells"] = "flip_all_spells"
    player_id: int
    card_ids: list[int] = Field(default_factory=list)
    log: list["EffectLogEntry"] = Field(default_factory=list)


class ArtifactToWeaponLog(LogEntryBase):
    """op=artifact_to_weapon: маркер пассивки «артефакт → артефакт-оружие»."""

    op: Literal["artifact_to_weapon"] = "artifact_to_weapon"


class AcquireSuccessesLog(LogEntryBase):
    """op=acquire_successes: маркер пассивки «состояние ради успехов»."""

    op: Literal["acquire_successes"] = "acquire_successes"
    code: str = ""
    successes: int = 0


LOG_MODELS = (
    RestoreLog,
    LoseLog,
    LoseSplitLog,
    DiscardCluesLog,
    ShuffleEncounterDeckLog,
    FlipAllSpellsLog,
    ArtifactToWeaponLog,
    AcquireSuccessesLog,
    PreventLossLog,
    ExchangeHealthSanityLog,
    GainLog,
    SpendLog,
    GainTicketLog,
    ModifySkillLog,
    ImproveSkillLog,
    LoseImprovementLog,
    GainItemLog,
    DiscardItemLog,
    DiscardItemsLog,
    GainConditionLog,
    DiscardConditionLog,
    MoveLog,
    DelayLog,
    DefeatLog,
    CheckLog,
    CheckBySuccessesLog,
    IfLog,
    DamageMonsterLog,
    DamageMonstersInLocationLog,
    RemoveMonsterLog,
    RemoveMonstersInLocationLog,
    SpawnMonsterLog,
    HealMonsterLog,
    SurgeLog,
    DrawMythosLog,
    DiscardPortalsLog,
    SpawnPortalLog,
    ShuffleGatesLog,
    GateTokenLocationLog,
    MoveMonsterLog,
    MoveTowardLog,
    NearestLocationLog,
    OpenGateLog,
    CloseGateLog,
    SkipDamageLog,
    StartCombatLog,
    AmbushLog,
    ChooseLocationLog,
    ChooseMonsterLog,
    ChooseGateTokenLog,
    LookGateTokensLog,
    RevealGateTokensLog,
    ChoosePlayerLog,
    ModifyCostLog,
    AcquireGiftLog,
    TradeAnywhereLog,
    ModifyDoomLog,
    PlaceElderTokenLog,
    DiscardElderTokenLog,
    ModifySheetTokensLog,
    DiscardOngoingLog,
    PlaceCardTokenLog,
    DiscardCardTokenLog,
    PlayDisasterLog,
    DestroyCityLog,
    StartAdventureLog,
    CompleteAdventureLog,
    SetAdventureLocationLog,
    SetExpeditionLog,
    ResolvePersonalStoryLog,
    ForbidEncounterLog,
    PlaceClueLog,
    DiscardClueLog,
    TakeClueLog,
    MoveClueLog,
    ForEachInvestigatorLog,
    DiscardSelfLog,
    FlipSelfLog,
    BonusDiceLog,
    ReallocateImprovementsLog,
    ClueOnOtherConditionLog,
    ClueToSanityLog,
    RemoveDebtOnceLog,
    MoveAfterCloseGateLog,
    MonsterCheckCapLog,
    PreventDelayLog,
    DoubleImproveLog,
    ClueRerollLog,
    RollDieLog,
    OptionalLog,
    GrantActionLog,
    AdvanceMysteryLog,
    EndGameLog,
    CountLog,
    AdvanceOmenLog,
    ReckoningLog,
    DiscardGatesLog,
    ChooseEffectLog,
    ChooseGateLog,
    RerollDiceLog,
    RevealOtherConditionLog,
    DiscardDefeatedLog,
    DiscardTicketsLog,
    RemoveEncounterCardsLog,
    LogLog,
    ForbidRestLog,
    ForbidCloseGateLog,
    ForbidExpeditionLog,
    SearchAmbushLog,
    ReplaceDoomIncreaseLog,
    AwakenAncientLog,
    ResolveEncounterLog,
    SetOmenLog,
    CloseGateEndsRumorLog,
    DiscardReserveLog,
    FillReserveLog,
    ReturnSolvedMysteryLog,
    SetDoomLog,
    RemoveAssetsByCostLog,
)

EffectLogEntry = Annotated[Union[LOG_MODELS], Field(discriminator="op")]

# Разрешаем рекурсивные ссылки list["EffectLogEntry"].
for _model in (
    InvestigatorLog,
    CheckLog,
    CheckBySuccessesLog,
    IfLog,
    FlipSelfLog,
    FlipAllSpellsLog,
    RollDieLog,
    ChooseLocationLog,
    ChooseEffectLog,
    ChooseGateLog,
    ChooseMonsterLog,
    ChooseGateTokenLog,
    LookGateTokensLog,
    RevealGateTokensLog,
    ChoosePlayerLog,
    OptionalLog,
    CloseGateLog,
    ModifyDoomLog,
    SpawnMonsterLog,
    DrawMythosLog,
    PlayDisasterLog,
    ReckoningLog,
):
    _model.model_rebuild()

# Адаптер для разбора/валидации записей лога (dict → модель по `op`).
EffectLogEntryAdapter = TypeAdapter(EffectLogEntry)


