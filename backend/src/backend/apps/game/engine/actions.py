"""Действия фазы действий.

Каждый сыщик за ход выполняет до двух РАЗНЫХ действий. Здесь — логика
самих действий: валидация условий и изменение Game.state.

Действия:
- Отдых: +1 здоровье И +1 рассудок (до максимума); опц. вход в Мир грёз.
- Приобретение активов: только в городе без монстров; проверка Общения
  → успехи = «деньги»; можно взять «Долг» (+2 успеха); покупка из резерва.
- Обмен: одно действие, любое число предметов; по умолчанию активы,
  билеты, улики (остальное — если свойство разрешает).
- Путешествие: перемещение в соседнюю локацию (упрощённо; граф путей —
  позже). Тратит билеты.
- Особое/Местное действие: хук (эффекты — Этап B).

Модуль НЕ регистрирует действие в фазе и НЕ сохраняет игру — это делает
сервис (services.py), оборачивая вызов в транзакцию и вызывая
phases.register_action. Здесь только применение эффекта действия.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from apps.game.engine import phases, skill_tokens
from apps.game.models import Card, Game
from apps.game.engine.log_models import EffectLogEntry
from apps.game.engine.results import (
    CardEffectRun,
    CheckSummary,
    InventoryTriggerResult,
)
from apps.game.engine.state import (
    condition_code,
    has_condition_code,
    load_game_state,
    resolve_location_id,
    save_game_state,
)
from apps.game.engine.state_models import (
    INVENTORY_BUCKETS,
    ITEM_BUCKETS,
    make_card_item,
    Choice,
    InvestigatorState,
    LocationType,
    Monster,
    WorldLocation,
)
from apps.game.engine.triggers import EffectTrigger

# Идентификаторы действий (совпадают с тем, что пишется в actions_done)
ACTION_REST = "rest"
ACTION_ACQUIRE = "acquire"
ACTION_TRADE = "trade"
ACTION_TRAVEL = "travel"
ACTION_SPECIAL = "special"
ACTION_LOCAL = "local"

ALL_ACTIONS = (
    ACTION_REST,
    ACTION_ACQUIRE,
    ACTION_TRADE,
    ACTION_TRAVEL,
    ACTION_SPECIAL,
    ACTION_LOCAL,
)

# Типы предметов, которые можно передавать при обмене по умолчанию
TRADEABLE_DEFAULT = ("assets", "uniques", "tickets", "clues")


class ActionError(Exception):
    """Ошибка выполнения действия (преобразуется в HTTP 400)."""


# ---------------------------------------------------------------------------
# Payload действий (pydantic-модели вместо dict[str, Any])
# ---------------------------------------------------------------------------


class ActionPayload(BaseModel):
    """Базовый payload действия.

    `extra="forbid"` — лишние/опечатанные ключи считаются ошибкой
    (раньше они молча игнорировались). Неверный payload → ActionError
    (HTTP 400), а не KeyError/500.

    Перебросы кубиков (уликами и способностями имущества) выбираются
    ПОСЛЕ броска через `pending kind="check_reroll"` — в payload их нет.
    """

    model_config = ConfigDict(extra="forbid")


class RestPayload(ActionPayload):
    """payload «Отдых».

    - `enter_dreamlands` — попытаться войти в Мир грёз;
    - `spend_clue` — потратить улику вместо проверки Воли (при входе).
    """

    enter_dreamlands: bool = False
    spend_clue: bool = False


class AcquirePayload(ActionPayload):
    """payload «Приобретение активов».

    - `buy_card_ids` — какие активы купить (id карт ИЗ РЕЗЕРВА);
    - `discard_reserve_id` — вместо покупки сбросить эту карту резерва;
    - `take_loan` — взять банковскую ссуду (+2 успеха, состояние «Долг»).
    """

    buy_card_ids: list[int] = Field(default_factory=list)
    discard_reserve_id: int | None = None
    take_loan: bool = False
    # Кому передать купленные карты (card_id -> player_id). Только при
    # пассивке `acquire_gift` (Чарли Кейн).
    recipients: dict[int, int] = Field(default_factory=dict)


class TradeItem(ActionPayload):
    """Один предмет обмена (см. `do_trade`).

    `type` — вид предмета, `value` — его значение:
    - asset/unique/spell/artifact/condition — card_id (int);
    - ticket — "train" | "ship";
    - clue/focus — количество (int > 0).
    """

    type: Literal[
        "asset", "unique", "spell", "artifact", "condition",
        "ticket", "clue", "focus",
    ]
    value: int | str

    @model_validator(mode="after")
    def _check_value(self) -> "TradeItem":
        """Проверяет, что value соответствует типу предмета."""
        if self.type == "ticket":
            if self.value not in ("train", "ship", "airship", "caravan"):
                raise ValueError(
                    "Билет: value должен быть train/ship/airship/caravan")
        elif self.type in ("clue", "focus"):
            if not isinstance(self.value, int) or self.value <= 0:
                raise ValueError(
                    f"{self.type}: value должен быть положительным числом"
                )
        elif not isinstance(self.value, int):
            raise ValueError(f"{self.type}: value должен быть card_id (int)")
        return self


class TradePayload(ActionPayload):
    """payload «Обмен»: кому и что передать.

    - `to_player_id` — получатель (обязателен: раньше отсутствие давало
      KeyError → 500);
    - `items` — список `TradeItem`;
    - `allow_restricted` — разрешить передачу заклинаний/артефактов/
      состояний (свойство сыщика; Этап B).
    """

    to_player_id: int
    items: list[TradeItem] = Field(default_factory=list)
    allow_restricted: bool = False


class TravelPayload(ActionPayload):
    """payload «Путешествие».

    - `to_location` — целевая локация (соседняя по графу путей);
    - `ticket` — "train"/"ship" (или None — по тропе/местному пути).
    """

    to_location: str = ""
    ticket: Literal["train", "ship"] | None = None


class SpecialPayload(ActionPayload):
    """payload «Особое действие».

    - `card_id` — компонент из инвентаря (None — свойство с листа);
    - `monster_token_id` — цель-монстр (для эффектов боя);
    - `choice` — произвольный выбор игрока (ключи задаёт разметка карты,
      передаётся в эффект как `$choice.*`).
    """

    card_id: int | None = None
    monster_token_id: int | None = None
    choice: Choice | None = None


class LocalPayload(ActionPayload):
    """payload «Местное действие»: локация (по умолчанию — текущая)."""

    location: str | None = None


# Реестр: тип действия → модель payload (единая точка валидации)
ACTION_PAYLOADS: dict[str, type[ActionPayload]] = {
    ACTION_REST: RestPayload,
    ACTION_ACQUIRE: AcquirePayload,
    ACTION_TRADE: TradePayload,
    ACTION_TRAVEL: TravelPayload,
    ACTION_SPECIAL: SpecialPayload,
    ACTION_LOCAL: LocalPayload,
}


# ---------------------------------------------------------------------------
# Результаты действий (модели вместо result-словарей)
# ---------------------------------------------------------------------------


class PurchasedItem(BaseModel):
    """Купленный актив (для результата приобретения)."""

    model_config = ConfigDict(extra="allow")

    card_id: int
    name: str = ""
    cost: int = 0
    # Цена до скидки (пассивка modify_cost, Боб Дженкинс)
    base_cost: int = 0
    # Кому ушла карта (acquire_gift; None — сам покупатель)
    recipient_id: int | None = None


class RestResult(BaseModel):
    """Результат действия «Отдых»."""

    model_config = ConfigDict(extra="allow")

    action: Literal["rest"] = "rest"
    health_restored: int = 0
    sanity_restored: int = 0
    dreamlands: str | None = None
    dreamlands_check: CheckSummary | None = None
    effects: InventoryTriggerResult | None = None
    # Проверка приостановлена на выбор перебросов (pending check_reroll).
    pending: Any | None = None


class AcquireResult(BaseModel):
    """Результат действия «Приобретение активов»."""

    model_config = ConfigDict(extra="allow")

    action: Literal["acquire"] = "acquire"
    check: CheckSummary | None = None
    money: int = 0
    loan_taken: bool = False
    purchased: list[PurchasedItem] = Field(default_factory=list)
    spent: int = 0
    discarded_reserve_id: int | None = None
    reserve: list[int] = Field(default_factory=list)
    effects: list[CardEffectRun] = Field(default_factory=list)
    # Проверка приостановлена на выбор перебросов (pending check_reroll).
    pending: Any | None = None


class TradeResult(BaseModel):
    """Результат действия «Обмен»."""

    model_config = ConfigDict(extra="allow")

    action: Literal["trade"] = "trade"
    to_player_id: int
    items: list[TradeItem] = Field(default_factory=list)


class TravelResult(BaseModel):
    """Результат действия «Путешествие» (локации — id)."""

    model_config = ConfigDict(extra="allow", populate_by_name=True)

    action: Literal["travel"] = "travel"
    from_location: str = Field(alias="from")
    to_location: str = Field(alias="to")
    path_type: str = ""
    ticket_used: str | None = None


class LocalMoveResult(BaseModel):
    """Результат перемещения по местному пути (без действия)."""

    model_config = ConfigDict(extra="allow", populate_by_name=True)

    action: Literal["local_move"] = "local_move"
    from_location: str = Field(alias="from")
    to_location: str = Field(alias="to")
    path_type: str = ""


class SpecialResult(BaseModel):
    """Результат «Особого действия»."""

    model_config = ConfigDict(extra="allow")

    action: Literal["special"] = "special"
    card_id: int | None = None
    side: int | None = None
    applied: bool = False
    log: list[EffectLogEntry] = Field(default_factory=list)
    payload: dict[str, Any] = Field(default_factory=dict)


class ActivateResult(BaseModel):
    """Результат активации активной способности имущества.

    «Раз в раунд в фазу Действий вы можете …» (`trigger="on_activate"`):
    не тратит действие, ограничение — раз в раунд на компонент
    (`GameState.activated_cards`).
    """

    model_config = ConfigDict(extra="allow")

    action: Literal["activate"] = "activate"
    card_id: int
    side: int = 0
    applied: bool = False
    log: list[EffectLogEntry] = Field(default_factory=list)


class LocalActionResult(BaseModel):
    """Результат «Местного действия» локации."""

    model_config = ConfigDict(extra="allow", populate_by_name=True)

    action: Literal["local"] = "local"
    location_id: str = Field(alias="location")
    payload: dict[str, Any] = Field(default_factory=dict)
    applied: bool = False


# ---------------------------------------------------------------------------
# Хелперы
# ---------------------------------------------------------------------------


def _inv(game: Game, player_id: int) -> InvestigatorState:
    """Состояние сыщика (модель) или ошибка, если его нет."""
    from apps.game.engine.state import get_investigator

    inv = get_investigator(game, player_id)
    if inv is None:
        raise ActionError("Сыщик не найден в партии")
    if inv.defeated:
        raise ActionError("Сыщик выбыл из игры")
    return inv


def _save_inv(game: Game, player_id: int, inv: InvestigatorState) -> None:
    """Записывает модель состояния сыщика обратно в game.state."""
    from apps.game.engine.state import save_investigator

    save_investigator(game, player_id, inv)


def _clamp(value: int, low: int, high: int) -> int:
    return max(low, min(high, value))


def _effect_discards_self(res: CardEffectRun) -> bool:
    """Проверяет, содержит ли лог применения эффекта шаг discard_self."""
    return any(entry.op == "discard_self" for entry in res.log)


def _remove_from_inventory(game: Game, player_id: int, card_id: int) -> None:
    """Убирает карту из инвентаря сыщика (по card_id) во всех корзинах.

    Сброшенная карта уходит по правилам сброса: двусторонние
    (заклинания/состояния) замешиваются в колоду, остальные — в сброс.
    """
    from apps.game.engine.state import get_investigator, return_card_to_deck

    inv = get_investigator(game, player_id)
    if inv is None:
        return
    removed = None
    for bucket in INVENTORY_BUCKETS:
        lst = getattr(inv.inventory, bucket)
        for i, item in enumerate(lst):
            if item.card_id == card_id:
                removed = lst.pop(i)
                break
    _save_inv(game, player_id, inv)
    if removed is not None:
        card = Card.objects.filter(id=removed.card_id).first()
        if card is not None:
            return_card_to_deck(game, card)


# ---------------------------------------------------------------------------
# Отдых
# ---------------------------------------------------------------------------


def do_rest(
    game: Game,
    player_id: int,
    *,
    enter_dreamlands: bool = False,
    spend_clue: bool = False,
    use_options: list[str] | None = None,
    rng=None,
    preset_check=None,
) -> dict[str, Any]:
    """Отдых: +1 здоровье И +1 рассудок (до максимума).

    Опционально — вход в Мир грёз: потратить 1 улику ИЛИ пройти проверку
    Воли − 1. При успехе сыщик перемещается в «Зачарованный лес».
    `preset_check` — готовый результат проверки (продолжение после паузы
    на выбор перебросов, `CheckActionResume`).

    Возвращает результат (для лога/UI).
    """
    from apps.game.engine import effect_hooks

    if effect_hooks.ongoing_has_passive_op(game, "forbid_rest"):
        # «Сыщики не могут отдыхать» (3024 «Под наблюдением»).
        raise ActionError("Сыщики не могут отдыхать")
    inv = _inv(game, player_id)
    result = RestResult()

    # Вход в Мир грёз (локация «Зачарованный лес» по id): проверка Воли − 1
    # или улика. Проверка идёт ДО восстановления — она работает с актуальной
    # копией сыщика из state (engine/checks.py) и может списать улики.
    dreamlands_id = resolve_location_id(
        load_game_state(game).world, "Зачарованный лес"
    )
    enter_by_check = False
    if enter_dreamlands and not spend_clue:
        from apps.game.engine import checks, effect_models
        from apps.game.engine.state_models import CheckActionResume

        resume = CheckActionResume(
            action="rest",
            payload={
                "enter_dreamlands": enter_dreamlands,
                "spend_clue": spend_clue,
            },
            use_options=list(use_options or []),
        )
        outcome = checks.perform_check(
            game, player_id, "Воля",
            modifier=-1,
            use_options=use_options or [],
            rng=rng,
            resume=resume,
            preset=preset_check,
        )
        if outcome.pending is not None:
            return RestResult(pending=outcome.pending)
        check = outcome.check
        inv = outcome.inv
        result.dreamlands_check = CheckSummary.from_check(check)
        if check.passed:
            enter_by_check = True
        else:
            result.dreamlands = "check_failed"

    # Восстановление: +1 здоровье и +1 рассудок, не выше максимума
    before_h, before_s = inv.health, inv.sanity
    inv.health = _clamp(inv.health + 1, 0, inv.max_health)
    inv.sanity = _clamp(inv.sanity + 1, 0, inv.max_sanity)
    result.health_restored = inv.health - before_h
    result.sanity_restored = inv.sanity - before_s

    if enter_by_check:
        inv.location_id = dreamlands_id
        result.dreamlands = "check_passed"
    elif enter_dreamlands and spend_clue:
        from apps.game.engine import effects as effects_mod
        try:
            effects_mod.pay_clues(
                game, inv, player_id, 1,
                use_options=use_options or [])
        except effects_mod.EffectError:
            # Оплата не прошла — состояние партии не меняем.
            raise ActionError("Нет улики для входа в Мир грёз")
        inv.location_id = dreamlands_id
        result.dreamlands = "clue"

    _save_inv(game, player_id, inv)

    # Пассивные эффекты инвентаря, срабатывающие при отдыхе (on_rest).
    # Применяются ПОСЛЕ базового восстановления, чтобы не перебивать его.
    from apps.game.engine import effect_hooks, reactions
    from apps.game.engine.effects import EffectContext

    rest_effects = effect_hooks.apply_inventory_trigger(
        game, player_id, EffectTrigger.ON_REST,
        ctx=EffectContext(location=inv.location_id),
        loss_guard=reactions.make_loss_guard(game),
    )
    if rest_effects.applied or rest_effects.errors:
        result.effects = rest_effects

    # Триггеры активных карт Мифа при отдыхе («Когда сыщик отдыхает …»)
    effect_hooks.apply_ongoing_trigger(
        game, EffectTrigger.ON_REST,
        ctx=EffectContext(player_id=player_id, location=inv.location_id),
    )

    return result


# ---------------------------------------------------------------------------
# Приобретение активов
# ---------------------------------------------------------------------------


def do_acquire(
    game: Game,
    player_id: int,
    *,
    buy_card_ids: list[int] | None = None,
    discard_reserve_id: int | None = None,
    take_loan: bool = False,
    recipients: dict[int, int] | None = None,
    use_options: list[str] | None = None,
    rng=None,
    preset_check=None,
) -> dict[str, Any]:
    """Приобретение активов.

    Условия: сыщик в городе без монстров. Проверка Общения → успехи =
    «деньги». Можно взять «Долг» (состояние) ради +2 успехов, если его
    ещё нет. Покупка — только карты ИЗ РЕЗЕРВА (4 открытые карты активов);
    сумма цен ≤ денег. Вместо покупки можно сбросить 1 карту резерва.
    После действия резерв добирается до 4 из колоды.

    Пассивки листа сыщика (`passive`) читаются здесь:
    - `modify_cost` — меняет цену карт резерва (Боб: −1, минимум 1);
      в результате `PurchasedItem.base_cost` — цена до скидки, `cost` —
      фактическая;
    - `acquire_gift` — можно позволить другим сыщикам взять купленные
      карты: `recipients` (card_id → player_id), `on_acquire` подаренной
      карты срабатывает у получателя.

    buy_card_ids — какие активы купить (id карт из резерва);
    discard_reserve_id — какую карту резерва сбросить (вместо покупки).
    """
    inv = _inv(game, player_id)
    buy_card_ids = buy_card_ids or []
    state = load_game_state(game)
    reserve = list(state.asset_reserve)

    # Проверка: город без монстров
    location = inv.location_id
    if not _is_city(game, location):
        raise ActionError("Приобретать активы можно только в городе")
    if _monsters_in_location(game, location):
        raise ActionError("В городе есть монстры — покупка невозможна")

    # Пассивки листа сыщика: скидка в резерве (modify_cost) и право
    # дарить купленные карты (acquire_gift).
    from apps.game.engine import effect_hooks
    from apps.game.engine.effects import EffectContext
    from apps.game.engine.state import get_investigator

    passive_run = effect_hooks.apply_investigator_passive(
        game, player_id, ctx=EffectContext(location=location))
    cost_mods: list[tuple[int, int]] = []
    gift_allowed = False

    def _read_passive_log(entries) -> None:
        nonlocal gift_allowed
        for entry in entries:
            if entry.op == "modify_cost":
                cost_mods.append((int(entry.amount), int(entry.min_cost)))
            elif entry.op == "acquire_gift":
                gift_allowed = True
            for attr in ("branch", "back_log", "log"):
                sub = getattr(entry, attr, None)
                if isinstance(sub, list):
                    _read_passive_log(sub)

    _read_passive_log(list(passive_run.log))

    def _price(card_cost: int) -> int:
        value = int(card_cost or 0)
        for amount_step, minimum in cost_mods:
            value = max(int(minimum), value + int(amount_step))
        return max(0, value)

    receivers = {int(k): int(v) for k, v in (recipients or {}).items()}
    if receivers:
        if not gift_allowed:
            raise ActionError(
                "Нет свойства позволять другим сыщикам брать карты")
        if not set(receivers).issubset(set(buy_card_ids)):
            raise ActionError("Получатель указан для некупленной карты")
        for rid in receivers.values():
            if rid not in state.investigators:
                raise ActionError("Получатель не найден в партии")

    # Проверка Общения: бонусы пассивок/имущества, строгий optional
    # перебросов (engine/checks.py).
    from apps.game.engine import checks
    from apps.game.engine.state_models import CheckActionResume

    resume = CheckActionResume(
        action="acquire",
        payload={
            "buy_card_ids": list(buy_card_ids or []),
            "discard_reserve_id": discard_reserve_id,
            "take_loan": bool(take_loan),
            "recipients": dict(recipients or {}),
        },
        use_options=list(use_options or []),
    )
    outcome = checks.perform_check(
        game, player_id, "Общение",
        use_options=use_options or [],
        rng=rng,
        resume=resume,
        preset=preset_check,
    )
    if outcome.pending is not None:
        return AcquireResult(pending=outcome.pending)
    check = outcome.check
    inv = outcome.inv
    money = check.successes

    # Пассивки активных карт Мифа: «Когда сыщик приобретает активы, он
    # может взять состояние «Договор», чтобы немедленно добавить 4 успеха
    # к результату своей проверки» (3095 «Коррумпированный бизнес»).
    # Решение принято в pre-flight опциях (`use_options`).
    acquired_condition_cards: list[Card] = []
    from apps.game.engine import effect_hooks as hooks_mod

    for passive_card_id, passive_step in hooks_mod.ongoing_passive_steps(
            game, "acquire_successes"):
        option_key = (
            f"passive:ongoing:{int(passive_card_id)}:acquire_successes")
        if option_key not in set(use_options or []):
            continue
        cond_code = str(getattr(passive_step, "code", None) or "pact")
        if has_condition_code(game, player_id, cond_code):
            continue
        from apps.game.engine.state import draw_condition

        cond = draw_condition(game, code=cond_code, rng=rng)
        if cond is None:
            continue
        money += int(getattr(passive_step, "successes", 0) or 0)
        inv.inventory.add_condition(
            cond.name or "Договор",
            card_id=cond.id,
            subtype=cond.subtype or "",
            code=condition_code(cond) or cond_code,
        )
        acquired_condition_cards.append(cond)

    # Банковская ссуда: +2 успеха, но состояние «Долг» (проверка по коду
    # типа состояния meta.code == "debt", а не по имени карты).
    loan_taken = False
    if take_loan:
        if has_condition_code(game, player_id, "debt"):
            raise ActionError("Уже есть «Долг» — ссуду взять нельзя")
        money += 2
        loan_taken = True

    # Покупка активов из резерва
    purchased: list[PurchasedItem] = []
    spent = 0
    invs: dict[int, InvestigatorState] = {player_id: inv}

    def _recipient_inv(recipient_id: int) -> InvestigatorState:
        if recipient_id in invs:
            return invs[recipient_id]
        target_inv = get_investigator(game, recipient_id)
        if target_inv is None:
            raise ActionError("Получатель не найден в партии")
        invs[recipient_id] = target_inv
        return target_inv

    for card_id in buy_card_ids:
        if card_id not in reserve:
            raise ActionError("Актив не в резерве")
        card = Card.objects.filter(
            id=card_id, card_type=Card.CardType.ASSET.value).first()
        if not card:
            raise ActionError(f"Актив {card_id} не найден")
        base_price = int(card.cost or 0)
        price = _price(base_price)
        if spent + price > money:
            raise ActionError("Недостаточно средств для покупки")
        spent += price
        recipient_id = receivers.get(card_id, player_id)
        target_inv = _recipient_inv(recipient_id)
        purchased.append(PurchasedItem(
            card_id=card.id, name=card.name, cost=price,
            base_cost=base_price, recipient_id=recipient_id))
        target_inv.inventory.assets.append(
            make_card_item(
                "asset", card_id=card.id, name=card.name,
                subtype=card.subtype or "")
        )
        reserve.remove(card_id)

    # Вместо покупки можно сбросить одну карту резерва
    discarded_reserve_id = None
    if discard_reserve_id is not None:
        if buy_card_ids:
            raise ActionError(
                "Нельзя одновременно покупать и сбрасывать карту резерва")
        if discard_reserve_id not in reserve:
            raise ActionError("Карты нет в резерве")
        reserve.remove(discard_reserve_id)
        discarded_reserve_id = discard_reserve_id

    debt_card = None
    if loan_taken:
        # «Долг» — карта состояния; тянем из колоды состояний по коду.
        from apps.game.engine.state import draw_condition
        debt = draw_condition(game, code="debt", rng=rng)
        if debt is not None:
            debt_card = debt
            inv.inventory.add_condition(
                debt.name or "Долг",
                card_id=debt.id,
                subtype=debt.subtype or "",
                code=condition_code(debt) or "debt",
            )

    for pid, inv_model in invs.items():
        _save_inv(game, pid, inv_model)

    if debt_card is not None or acquired_condition_cards:
        # Пассивки-наблюдатели за состоянием: Дженни может сбросить «Долг»,
        # Жаклин — посмотреть оборот взятого состояния.
        from apps.game.engine import effects as effects_mod

        notified = (
            ([debt_card] if debt_card is not None else [])
            + acquired_condition_cards
        )
        for taken_card in notified:
            effects_mod.notify_condition_gained(
                game, int(player_id), taken_card, rng=rng)

    # Резерв: сохранить изменения и добрать до 4 (один раз в конце действия)
    from apps.game.engine.state import refill_asset_reserve, return_card_to_deck

    state = load_game_state(game)
    state.asset_reserve = reserve
    save_game_state(game, state)
    if discarded_reserve_id is not None:
        card = Card.objects.filter(id=discarded_reserve_id).first()
        if card is not None:
            return_card_to_deck(game, card, rng=rng)
    reserve_after = refill_asset_reserve(game, rng=rng)

    # Эффекты «Взяв эту карту, …» (on_acquire) для каждого купленного актива.
    # Применяются ПОСЛЕ добавления в инвентарь, чтобы discard_self/flip_self
    # могли найти карту-источник. Карта-услуга (discard_self) при этом
    # убирается из инвентаря. Подаренная карта (acquire_gift) срабатывает
    # у получателя (он её «берёт»).
    from apps.game.engine import reactions

    loss_guard = reactions.make_loss_guard(game)
    acquire_effects: list[CardEffectRun] = []
    for item in purchased:
        recipient_id = int(item.recipient_id or player_id)
        card = Card.objects.filter(id=item.card_id).first()
        if not card:
            continue
        recipient_inv = get_investigator(game, recipient_id)
        recipient_location = (
            recipient_inv.location_id if recipient_inv else location)
        res = effect_hooks.apply_card_effect(
            game, card, player_id=recipient_id, trigger=EffectTrigger.ON_ACQUIRE,
            side=0, ctx=EffectContext(location=recipient_location),
            loss_guard=loss_guard,
        )
        if res.applied or res.error:
            acquire_effects.append(CardEffectRun(
                card_id=card.id, applied=res.applied,
                log=res.log, error=res.error))
        # discard_self: убираем карту-услугу из инвентаря получателя
        if _effect_discards_self(res):
            _remove_from_inventory(game, recipient_id, card.id)

    # Триггеры активных карт Мифа после приобретения активов
    # («После того как сыщик совершил действие «Приобретение активов» …»)
    effect_hooks.apply_ongoing_trigger(
        game, EffectTrigger.ON_ACQUIRE,
        ctx=EffectContext(player_id=player_id, location=location),
    )

    return AcquireResult(
        check=CheckSummary.from_check(check),
        money=money,
        loan_taken=loan_taken,
        purchased=purchased,
        spent=spent,
        discarded_reserve_id=discarded_reserve_id,
        reserve=reserve_after,
        effects=acquire_effects,
    )


def _location_id(
    world: dict[str, WorldLocation], name: str
) -> str | None:
    """id локации по имени/id (None, если локации нет в карте мира)."""
    location_id = resolve_location_id(world, name)
    place = world.get(location_id)
    return place.id if place else None


def _is_city(game: Game, location: str) -> bool:
    """Проверка «это город?» по карте мира (поле `type`).

    Локации нет в карте мира — это не город (данные партии некорректны).
    Разрушенный город («Разрушенные города») городом не считается.
    """
    state = load_game_state(game)
    place = state.world.get(location)
    if place is None or place.type != LocationType.CITY:
        return False
    return location not in state.destroyed_cities


def _monsters_in_location(game: Game, location: str) -> list[Monster]:
    monsters = load_game_state(game).monsters
    return [m for m in monsters if m.location_id == location]


# ---------------------------------------------------------------------------
# Обмен
# ---------------------------------------------------------------------------


def _trade_anywhere_scope(entries) -> tuple[bool, set[str] | None]:
    """Разрешение обмена в любой локации из лога passive-эффектов.

    Возвращает `(найдено_ли_свойство, допустимые_виды | None)`: None —
    разрешены любые виды предметов (Боб Дженкинс), множество — только
    перечисленные (`trade_anywhere.items`; напр. Жаклин Файн: `{"clue"}`).
    """
    found = False
    allowed: set[str] = set()
    for entry in entries:
        if entry.op == "trade_anywhere":
            found = True
            items = getattr(entry, "items", None)
            if not items:
                return True, None
            allowed.update(items)
            continue
        for attr in ("branch", "back_log", "log"):
            sub = getattr(entry, attr, None)
            if isinstance(sub, list):
                sub_found, sub_allowed = _trade_anywhere_scope(sub)
                if sub_found:
                    found = True
                    if sub_allowed is None:
                        return True, None
                    allowed.update(sub_allowed)
    return found, (allowed if found else None)


def do_trade(
    game: Game,
    player_id: int,
    *,
    to_player_id: int,
    items: list[TradeItem],
    allow_restricted: bool = False,
) -> dict[str, Any]:
    """Обмен: одно действие, любое число предметов.

    items — список `TradeItem` (типизированный):
      - type="asset"/"spell"/"artifact"/"condition": value = card_id
      - type="ticket": value = "train" | "ship"
      - type="clue"/"focus": value = количество

    По умолчанию разрешены активы, билеты, улики. Остальное — только
    если allow_restricted (свойство сыщика разрешает; Этап B).
    """
    if player_id == to_player_id:
        raise ActionError("Нельзя обмениваться с самим собой")

    from apps.game.engine.state import get_investigator

    from_inv = _inv(game, player_id)
    to_inv = get_investigator(game, to_player_id)
    if to_inv is None:
        raise ActionError("Получатель не найден в партии")

    # Пассивка/свойство trade_anywhere (Боб Дженкинс): обмен возможен с
    # сыщиком в любой локации (упрощение его «Действия:» через обычный обмен).
    from apps.game.engine import effect_hooks
    from apps.game.engine.effects import EffectContext

    passive_run = effect_hooks.apply_investigator_passive(
        game, player_id, ctx=EffectContext(location=from_inv.location_id))

    if from_inv.location_id != to_inv.location_id:
        found, allowed = _trade_anywhere_scope(list(passive_run.log))
        if not found:
            raise ActionError("Обмен возможен только в одной локации")
        if allowed is not None:
            blocked = sorted({it.type for it in items} - allowed)
            if blocked:
                raise ActionError(
                    "В другой локации нельзя передавать: "
                    + ", ".join(blocked))

    if not items:
        raise ActionError("Нечего передавать")

    for item in items:
        _transfer_item(from_inv, to_inv, item, allow_restricted)

    _save_inv(game, player_id, from_inv)
    _save_inv(game, to_player_id, to_inv)
    return TradeResult(to_player_id=to_player_id, items=items)


def _transfer_item(
    from_inv: InvestigatorState,
    to_inv: InvestigatorState,
    item: TradeItem,
    allow_restricted: bool,
) -> None:
    """Переносит один предмет (TradeItem) из инвентаря в инвентарь."""
    itype = item.type
    value = item.value
    src = from_inv.inventory
    dst = to_inv.inventory

    if itype in ITEM_BUCKETS:
        bucket = ITEM_BUCKETS[itype]
        if bucket not in TRADEABLE_DEFAULT and not allow_restricted:
            raise ActionError(f"Передача «{itype}» требует особого свойства")
        lst = getattr(src, bucket)
        found = next((x for x in lst if x.card_id == value), None)
        if not found:
            raise ActionError(f"Предмет {value} не найден у сыщика")
        lst.remove(found)
        getattr(dst, bucket).append(found)

    elif itype == "ticket":
        if "tickets" not in TRADEABLE_DEFAULT and not allow_restricted:
            raise ActionError("Передача билетов запрещена")
        found = next((t for t in src.tickets if t.transport == value), None)
        if found is None:
            raise ActionError("Такого билета нет")
        src.tickets.remove(found)
        dst.tickets.append(found)

    elif itype == "clue":
        amount = int(value or 0)
        if amount <= 0 or src.clue_count() < amount:
            raise ActionError("Недостаточно улик")
        moved = src.clues[:amount]
        del src.clues[:amount]
        dst.clues.extend(moved)

    elif itype == "focus":
        amount = int(value or 0)
        if amount <= 0 or src.focus_count() < amount:
            raise ActionError("Недостаточно собранности")
        moved = src.focus[:amount]
        del src.focus[:amount]
        dst.focus.extend(moved)

    else:
        raise ActionError(f"Неизвестный тип предмета: {itype}")


# ---------------------------------------------------------------------------
# Путешествие
# ---------------------------------------------------------------------------


def do_travel(
    game: Game,
    player_id: int,
    *,
    to_location: str,
    ticket: str | None = None,
) -> dict[str, Any]:
    """Путешествие в соседнюю локацию.

    По правилам (глоссарий «Путешествие»): сыщик перемещается из своей
    локации в любую СОСЕДНЮЮ (связанную одним путём). После этого он
    может потратить билеты, чтобы переместиться ещё на одну локацию по
    пути поезда/корабля за каждый билет.

    Здесь реализовано перемещение на ОДИН шаг:
    - если `ticket` не указан — перемещение по тропе (path) или местному
      пути (local), без билета;
    - если `ticket` = "train"/"ship" — перемещение по пути этого типа,
      билет тратится.

    Проверяется, что локации соседние и тип пути соответствует способу
    перемещения.
    """
    from apps.game.engine import paths, portals

    inv = _inv(game, player_id)
    if not to_location:
        raise ActionError("Не указана целевая локация")

    old = inv.location_id
    state = load_game_state(game)
    world = state.world
    to_id = _location_id(world, to_location)
    if not to_id:
        raise ActionError("Неизвестная локация")
    if old == to_id:
        raise ActionError("Вы уже в этой локации")
    old_id = _location_id(world, old)
    if not old_id:
        raise ActionError("Неизвестная локация")

    ptype = paths.path_type(old_id, to_id) or portals.path_type(
        state, old_id, to_id)
    if ptype is None:
        raise ActionError("Локация не является соседней")

    if ticket is not None:
        if ticket not in ("train", "ship"):
            raise ActionError("Неизвестный тип билета")
        # Билет позволяет идти только по пути соответствующего типа
        if ptype != ticket:
            raise ActionError(
                f"Путь типа «{ptype}» нельзя пройти по билету «{ticket}»"
            )
        found = next((t for t in inv.inventory.tickets if t.transport == ticket), None)
        if found is None:
            raise ActionError("Нет такого билета")
        inv.inventory.tickets.remove(found)
    else:
        # Без билета — только тропа или местный путь
        if ptype not in (paths.PATH_PATH, paths.PATH_LOCAL):
            raise ActionError(
                "Для этого пути нужен билет (поезд/корабль)"
            )

    inv.location_id = to_id
    _save_inv(game, player_id, inv)
    return TravelResult(
        from_location=old,
        to_location=to_id,
        path_type=ptype,
        ticket_used=ticket,
    )


def do_local_move(
    game: Game,
    player_id: int,
    *,
    to_location: str,
) -> dict[str, Any]:
    """Перемещение по местному пути (без действия, раз в раунд).

    По правилам (глоссарий «Пути»): по местному пути (local) сыщик
    перемещается в соседнюю локацию БЕЗ траты действия, но не чаще раза
    в раунд. Задержанный сыщик перемещаться не может.

    Это НЕ действие фазы действий: не регистрируется в phases и не
    расходует лимит действий. Учёт — в inv["local_paths_used"]
    (сбрасывается в начале раунда, phases._reset_round_flags).
    """
    from apps.game.engine import paths, portals

    inv = _inv(game, player_id)
    if inv.delayed:
        raise ActionError("Задержанный сыщик не может перемещаться")
    if not to_location:
        raise ActionError("Не указана целевая локация")

    old = inv.location_id
    state = load_game_state(game)
    world = state.world
    to_id = _location_id(world, to_location)
    if not to_id:
        raise ActionError("Неизвестная локация")
    if old == to_id:
        raise ActionError("Вы уже в этой локации")
    old_id = _location_id(world, old)
    if not old_id:
        raise ActionError("Неизвестная локация")

    ptype = paths.path_type(old_id, to_id) or portals.path_type(
        state, old_id, to_id)
    if ptype != paths.PATH_LOCAL:
        raise ActionError("Локации не связаны местным путём")

    if inv.local_paths_used:
        raise ActionError("Перемещение по местному пути уже использовано "
                          "в этом раунде")

    inv.location_id = to_id
    inv.local_paths_used = True
    _save_inv(game, player_id, inv)
    return LocalMoveResult(
        from_location=old,
        to_location=to_id,
        path_type=ptype,
    )


# ---------------------------------------------------------------------------
# Особое / Местное действие (хуки)
# ---------------------------------------------------------------------------


def do_special(
    game: Game,
    player_id: int,
    *,
    card_id: int | None = None,
    monster_token_id: int | None = None,
    choice: Choice | None = None,
    use_options: list[str] | None = None,
    rng=None,
    **payload,
) -> dict[str, Any]:
    """Особое действие сыщика.

    По правилам (arkham.town, глоссарий «Особое действие») особое
    действие дают ЛЮБЫЕ компоненты: лист сыщика, состояния, имущество
    (активы, артефакты, заклинания). Кто может выполнить:
    - действие с листа сыщика — только сам этот сыщик;
    - действие с имущества/состояния — только владелец карты;
    - местные действия — любой сыщик в той же локации (см. do_local).

    Ограничение «раз в раунд» — на КОМПОНЕНТ, а не на сыщика: если
    кто-то выполнил особое действие компонента, до конца раунда никто
    (даже другой сыщик после передачи карты) не может повторить действие
    того же компонента. Учёт — в state["special_actions_used"] (список
    card_id), сбрасывается в начале раунда (phases._reset_round_flags).

    Если передан `card_id` — берём карту из инвентаря сыщика и применяем
    её эффект с триггером `on_play` (с учётом текущей стороны карты и
    source_card_id). Цель передаётся через `monster_token_id`/`choice`.

    Если `card_id` не указан — это «особое свойство с листа сыщика»
    (разметка листов — позже); пока возвращаем applied=False.
    """
    inv = _inv(game, player_id)

    if card_id is None:
        # Особое действие с ЛИСТА сыщика: эффект стороны 0 с триггером
        # on_play («Действие:» на листе — например, Чарли Кейн).
        if inv.card_id is None:
            return SpecialResult(payload=payload)
        sheet = Card.objects.filter(id=inv.card_id).first()
        if sheet is None or not sheet.effect:
            return SpecialResult(payload=payload)
        from pydantic import ValidationError

        from apps.game.engine import effect_models

        try:
            model = effect_models.parse_effect(sheet.effect)
            side_eff = effect_models.side_of(model, 0)
            steps = effect_models.side_trigger_steps(
                side_eff, EffectTrigger.ON_PLAY)
        except ValidationError:
            steps = None
        if not steps:
            return SpecialResult(card_id=sheet.id, payload=payload)

        state = load_game_state(game)
        used = list(state.special_actions_used)
        if sheet.id in used:
            raise ActionError(
                "Особое действие этого компонента уже выполнено в этом раунде")

        from apps.game.engine import effect_hooks, reactions
        from apps.game.engine.effects import EffectContext

        ctx = EffectContext(
            location=inv.location_id,
            monster_token_id=monster_token_id,
            choice=choice,
            use_options=list(use_options or []),
            rng=rng,
        )
        loss_guard = reactions.make_loss_guard(game)
        res = effect_hooks.apply_card_effect(
            game, sheet, player_id=player_id, trigger=EffectTrigger.ON_PLAY,
            side=0, ctx=ctx, loss_guard=loss_guard,
        )
        if res.error:
            raise ActionError(res.error)
        state = load_game_state(game)
        used = list(state.special_actions_used)
        if sheet.id not in used:
            used.append(sheet.id)
        state.special_actions_used = used
        save_game_state(game, state)
        return SpecialResult(
            card_id=sheet.id, side=0, applied=res.applied,
            log=res.log, payload=payload)

    # Карта должна быть в инвентаре сыщика
    item = _find_inventory_item(inv, card_id)
    if item is None:
        raise ActionError("Этой карты нет у сыщика")

    card = Card.objects.filter(id=card_id).first()
    if not card:
        raise ActionError("Карта не найдена")

    # Ограничение «раз в раунд на компонент» (а не на сыщика): если
    # действие этого компонента уже выполняли в раунде — нельзя, даже
    # другому сыщику после передачи карты.
    state = load_game_state(game)
    used = list(state.special_actions_used)
    if card_id in used:
        raise ActionError(
            "Особое действие этого компонента уже выполнено в этом раунде"
        )

    side = int(item.side)

    from apps.game.engine import effect_hooks, reactions
    from apps.game.engine.effects import EffectContext

    ctx = EffectContext(
        location=inv.location_id,
        monster_token_id=monster_token_id,
        choice=choice,
        use_options=list(use_options or []),
        rng=rng,
    )

    # Страж потерь: если эффект теряет здоровье/рассудок, а у кого-то есть
    # реакция — потеря откладывается (pending_reaction), шаг пропускается.
    loss_guard = reactions.make_loss_guard(game)

    res = effect_hooks.apply_card_effect(
        game, card, player_id=player_id, trigger=EffectTrigger.ON_PLAY,
        side=side, ctx=ctx, loss_guard=loss_guard,
    )
    if res.error:
        raise ActionError(res.error)

    # discard_self: убираем карту из инвентаря (например, услуга/сброс)
    if _effect_discards_self(res):
        _remove_from_inventory(game, player_id, card_id)

    # Отмечаем компонент как использованный в этом раунде
    state = load_game_state(game)
    used = list(state.special_actions_used)
    if card_id not in used:
        used.append(card_id)
    state.special_actions_used = used
    save_game_state(game, state)

    return SpecialResult(
        card_id=card_id,
        side=side,
        applied=res.applied,
        log=res.log,
        payload=payload,
    )


def do_activate(
    game: Game,
    player_id: int,
    *,
    card_id: int,
    choice: Choice | None = None,
    rng=None,
) -> ActivateResult:
    """Активирует активную способность имущества (trigger `on_activate`).

    «Раз в раунд в фазу Действий вы можете …» (4535 «Рэндольф Картер»):
    НЕ тратит действие и не пишется в `actions_done`. Применяет сторону
    карты инвентаря с триггером `on_activate` (текущая сторона
    `item.side`). Ограничение «раз в раунд» — на компонент
    (`GameState.activated_cards`, сброс в `phases._reset_round_flags`).
    Проверка фазы/хода — в сервисе (`services.activate_card`).

    Raises:
        ActionError: карты нет у сыщика / нет активной способности /
            способность уже использована в этом раунде.
    """
    from pydantic import ValidationError

    from apps.game.engine import effect_hooks, effect_models, reactions
    from apps.game.engine.effects import EffectContext

    inv = _inv(game, player_id)
    item = _find_inventory_item(inv, card_id)
    if item is None:
        raise ActionError("Этой карты нет у сыщика")
    card = Card.objects.filter(id=card_id).first()
    if card is None:
        raise ActionError("Карта не найдена")
    state = load_game_state(game)
    if int(card_id) in [int(c) for c in state.activated_cards]:
        raise ActionError(
            "Способность этой карты уже использована в этом раунде")
    side = int(item.side)
    try:
        model = effect_models.parse_effect(card.effect or {})
        side_eff = effect_models.side_of(model, side)
        steps = effect_models.side_trigger_steps(
            side_eff, EffectTrigger.ON_ACTIVATE)
    except ValidationError:
        steps = None
    if not steps:
        raise ActionError("У карты нет активной способности")
    ctx = EffectContext(
        location=inv.location_id, choice=choice, rng=rng)
    loss_guard = reactions.make_loss_guard(game)
    res = effect_hooks.apply_card_effect(
        game, card, player_id=player_id,
        trigger=EffectTrigger.ON_ACTIVATE, side=side, ctx=ctx,
        loss_guard=loss_guard,
    )
    if res.error:
        raise ActionError(res.error)
    if _effect_discards_self(res):
        _remove_from_inventory(game, player_id, card_id)
    state = load_game_state(game)
    used = [int(c) for c in state.activated_cards]
    if int(card_id) not in used:
        used.append(int(card_id))
    state.activated_cards = used
    save_game_state(game, state)
    return ActivateResult(
        card_id=int(card_id), side=side, applied=res.applied, log=res.log)


def _find_inventory_item(inv: InvestigatorState, card_id: int):
    """Ищет предмет (CardItem) в инвентаре сыщика по card_id."""
    for bucket in INVENTORY_BUCKETS:
        for item in getattr(inv.inventory, bucket):
            if item.card_id == card_id:
                return item
    return None


def do_local(
    game: Game,
    player_id: int,
    *,
    location: str | None = None,
    **payload,
) -> dict[str, Any]:
    """Местное действие локации.

    Местное действие — свойство ЛОКАЦИИ, а не сыщика: любой сыщик,
    находящийся в локации, может выполнить её местное действие (даже
    если карта с этим действием лежит у другого игрока). Главное —
    быть в той же локации.

    Ограничение: каждый сыщик может использовать местное действие
    локации не чаще раза в раунд (учёт в inv["local_actions_used"],
    сбрасывается в начале раунда).

    location — локация, чьё местное действие выполняется (по умолчанию —
    текущая локация сыщика). Эффект применяется на Этапе B (DSL); здесь
    — валидация и отметка использования.
    """
    inv = _inv(game, player_id)
    current = inv.location_id
    if location:
        target = _location_id(load_game_state(game).world, location)
        if not target:
            raise ActionError("Неизвестная локация")
    else:
        target = current

    if target != current:
        raise ActionError("Местное действие доступно только в своей локации")

    if target in inv.local_actions_used:
        raise ActionError("Местное действие этой локации уже использовано в этом раунде")

    inv.local_actions_used.append(target)
    _save_inv(game, player_id, inv)

    return LocalActionResult(
        location_id=target,
        payload=payload,
    )


# ---------------------------------------------------------------------------
# Диспетчер
# ---------------------------------------------------------------------------


def perform_action(
    game: Game,
    player_id: int,
    action: str,
    payload: ActionPayload,
    *,
    use_options: list[str] | None = None,
    rng=None,
    preset_check=None,
    skip_register: bool = False,
) -> dict[str, Any]:
    """Выполняет действие по типу и регистрирует его в фазе.

    payload — уже провалидированная модель действия (`ACTION_PAYLOADS`):
    rest → RestPayload, acquire → AcquirePayload, trade → TradePayload,
    travel → TravelPayload, special → SpecialPayload, local → LocalPayload.
    Валидация JSON → модель происходит на границе API (Django Ninja).

    Валидация «чей ход / 2 разных действия» — в phases.register_action.
    Здесь — применение эффекта действия и запись в actions_done.

    `preset_check`/`skip_register` — продолжение действия после паузы
    проверки (`CheckActionResume`): действие уже зарегистрировано в первом
    вызове, проверка финализирована — не бросаем заново и не регистрируем.
    """
    if action not in ALL_ACTIONS:
        raise ActionError(f"Неизвестное действие: {action}")

    expected = ACTION_PAYLOADS[action]
    if not isinstance(payload, expected):
        raise ActionError(
            f"Payload для действия «{action}» должен быть {expected.__name__}"
        )

    if skip_register:
        return _dispatch_action(
            game, player_id, action, payload, rng,
            use_options=use_options, preset_check=preset_check)

    # Кредит доп. действия (Чарли/Дженни): смотрим до расхода, чтобы
    # применить временный модификатор навыка на это действие.
    grant = phases.peek_granted_action(game, player_id, action)

    # Сначала регистрируем (проверка хода/повторов/лимита/кредита)
    phases.register_action(game, player_id, action)

    temp_skill = grant.skill if grant and grant.modifier and grant.skill else None
    temp_mod = int(grant.modifier) if temp_skill else 0
    if temp_skill:
        from apps.game.engine.state import get_investigator, save_investigator

        inv = get_investigator(game, player_id)
        if inv is not None:
            # Временный модификатор (не жетон) — отдельно от skill_tokens;
            # зеркало skill_modifiers пересчитывается.
            inv.temp_skill_modifiers[temp_skill] = (
                int(inv.temp_skill_modifiers.get(temp_skill, 0)) + temp_mod)
            skill_tokens.sync_modifiers(inv)
            save_investigator(game, player_id, inv)
    try:
        return _dispatch_action(
            game, player_id, action, payload, rng,
            use_options=use_options, preset_check=preset_check)
    finally:
        if temp_skill:
            from apps.game.engine.state import get_investigator, save_investigator

            inv = get_investigator(game, player_id)
            if inv is not None:
                left = (
                    int(inv.temp_skill_modifiers.get(temp_skill, 0))
                    - temp_mod)
                if left:
                    inv.temp_skill_modifiers[temp_skill] = left
                else:
                    inv.temp_skill_modifiers.pop(temp_skill, None)
                skill_tokens.sync_modifiers(inv)
                save_investigator(game, player_id, inv)


def _dispatch_action(
    game: Game,
    player_id: int,
    action: str,
    payload: ActionPayload,
    rng=None,
    *,
    use_options: list[str] | None = None,
    preset_check=None,
) -> dict[str, Any]:
    """Диспетчер payload действия → соответствующая do_*-функция.

    `preset_check` — готовый результат проверки (продолжение действия после
    паузы на выбор перебросов, см. `CheckActionResume`).
    """
    if isinstance(payload, RestPayload):
        return do_rest(
            game, player_id,
            enter_dreamlands=payload.enter_dreamlands,
            spend_clue=payload.spend_clue,
            use_options=use_options,
            rng=rng,
            preset_check=preset_check,
        )
    if isinstance(payload, AcquirePayload):
        return do_acquire(
            game, player_id,
            buy_card_ids=payload.buy_card_ids,
            discard_reserve_id=payload.discard_reserve_id,
            take_loan=payload.take_loan,
            recipients=payload.recipients,
            use_options=use_options,
            rng=rng,
            preset_check=preset_check,
        )
    if isinstance(payload, TradePayload):
        return do_trade(
            game, player_id,
            to_player_id=payload.to_player_id,
            items=payload.items,
            allow_restricted=payload.allow_restricted,
        )
    if isinstance(payload, TravelPayload):
        return do_travel(
            game, player_id,
            to_location=payload.to_location,
            ticket=payload.ticket,
        )
    if isinstance(payload, SpecialPayload):
        return do_special(
            game, player_id,
            card_id=payload.card_id,
            monster_token_id=payload.monster_token_id,
            choice=payload.choice,
            use_options=use_options,
            rng=rng,
        )
    if isinstance(payload, LocalPayload):
        return do_local(game, player_id, location=payload.location)

    raise ActionError(f"Неизвестное действие: {action}")
