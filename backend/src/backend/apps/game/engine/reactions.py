"""Реактивные триггеры (on_event) — «когда X, вы можете Y».

Отличие от обычных триггеров (on_play/on_rest/...): реакция срабатывает
НЕ по действию игрока, а в ответ на событие (например, «когда вы или
другой сыщик теряет здоровье, можете пройти проверку Знания и защитить
его»). Слово «можете» → игрок решает, применять ли реакцию.

Этап 1: реакции поддерживаются только в БОЮ (потеря здоровья/рассудка
от ужаса/ущерба монстра). Механика — «отложенное событие» (pending reaction): сервер НЕ применяет
потерю сразу, а кладёт в очередь `state["pending_choices"]` описание и
ждёт ответа игрока отдельным запросом. Это не блокирует процесс (всё
синхронно), но требует, чтобы бой умел «приостановиться» и «продолжиться»
после ответа. Если выборов несколько (несколько засад/реакций/«можете…»),
они встают в очередь и разрешаются по одному; голова очереди — текущий
выбор.

Структура — модель `state_models.PendingChoice` (пишется в
`state["pending_choices"]`; читается через `get_pending` (голова) /
`get_pending_queue`, которые валидируют dict в модель):
    PendingChoice(id, kind="reaction", player_id, card_id, side, event,
                  amount, target_player_id, monster_token_id, resume)
Для kind="optional" — steps/cost/prompt; поле resume — данные
продолжения (бой: stage/token_id; потеря вне боя: kind=effect_loss).

Разметка реакции (Card.effect):
    {
        "trigger": "on_event",
        "event": "health_lost",   # или "sanity_lost"
        "optional": true,         # «можете» — спрашиваем игрока
        "steps": [
            {"op": "check", "skill": "Знания",
             "then": [{"op": "prevent_loss", "amount": 99}]}
        ]
    }

Операция `prevent_loss` уменьшает остаток потери (пишет в
ctx.prevented); итоговая потеря = amount - prevented.
"""

from __future__ import annotations

import uuid
from collections import deque
from typing import Any

from pydantic import BaseModel, ConfigDict

from apps.game.engine import effect_models, effects, log_models
from apps.game.models import Card, Game
from apps.game.engine.results import ReactionResolveResult
from apps.game.engine.state_models import (
    INVENTORY_BUCKETS,
    Choice,
    CombatResume,
    OptionalCost,
    PendingCheck,
    PendingChoice,
    PendingOption,
    PendingResume,
)
from apps.game.engine.triggers import EffectTrigger

# Типы событий
EVENT_HEALTH_LOST = "health_lost"
EVENT_SANITY_LOST = "sanity_lost"


class ReactionOption(BaseModel):
    """Найденная карта-реакция (кандидат на применение).

    Возвращается `find_reactions` и используется для построения
    `PendingChoice` (kind="reaction"). Живёт только в памяти — в
    `Game.state` не пишется.

    Поля:
    - `card_id` — карта-реакция;
    - `side` — активная сторона карты;
    - `optional` — «можете» (спрашиваем игрока), по умолчанию True;
    - `owner_id` — player_id владельца карты (кто будет отвечать).
    """

    model_config = ConfigDict(extra="allow")

    card_id: int
    side: int = 0
    optional: bool = True
    owner_id: int


def _trigger_of(effect: dict[str, Any] | None, side: int) -> str | None:
    """Trigger эффекта для стороны (из метаданных) или None."""
    meta = effect_models.read_side_meta(effect, side)
    return meta.trigger if meta else None


def _event_of(effect: dict[str, Any] | None, side: int) -> str | None:
    """Событие реакции (on_event) для стороны или None."""
    meta = effect_models.read_side_meta(effect, side)
    return meta.event if meta else None


def _targets_of(effect: dict[str, Any] | None, side: int) -> str:
    """Кого может защищать реакция: "self" | "other" | "any" (по умолч. any)."""
    meta = effect_models.read_side_meta(effect, side)
    if meta is None or not meta.targets:
        return "any"
    return meta.targets


def _applies_to(targets: str, owner_id: int, target_id: int) -> bool:
    """Применима ли реакция владельца owner_id к цели target_id."""
    if targets == "self":
        return owner_id == target_id
    if targets == "other":
        return owner_id != target_id
    return True  # "any"


def find_reactions(
    game: Game,
    player_id: int,
    event: str,
    *,
    target_player_id: int | None = None,
) -> list[ReactionOption]:
    """Находит карты-реакции в инвентаре сыщика на данное событие.

    `target_player_id` — кто теряет (цель). Если задан, учитывается поле
    `targets` реакции: "self" (только владелец), "other" (только другой),
    "any" (любой, по умолчанию). Если не задан — цель считается равной
    владельцу карты (обратная совместимость с боем).

    Возвращает список {"card_id", "side", "optional", "owner_id"}.
    """
    if target_player_id is None:
        target_player_id = player_id
    from apps.game.engine.state import get_investigator

    inv = get_investigator(game, player_id)
    if inv is None:
        return []
    found: list[ReactionOption] = []
    for bucket in INVENTORY_BUCKETS:
        for item in getattr(inv.inventory, bucket):
            card_id = item.card_id
            if card_id is None:
                continue
            card = Card.objects.filter(id=card_id).first()
            if not card or not card.effect:
                continue
            side = int(item.side)
            if _trigger_of(card.effect, side) != EffectTrigger.ON_EVENT:
                continue
            if _event_of(card.effect, side) != event:
                continue
            if not _applies_to(_targets_of(card.effect, side),
                                player_id, target_player_id):
                continue
            meta = effect_models.read_side_meta(card.effect, side)
            optional = (
                bool(meta.optional)
                if meta is not None and meta.optional is not None
                else True
            )
            found.append(ReactionOption(
                card_id=card_id,
                side=side,
                optional=optional,
                owner_id=player_id,
            ))
    return found


def find_reactions_for_target(
    game: Game, target_player_id: int, event: str
) -> list[ReactionOption]:
    """Ищет реакции на событие у ВСЕХ сыщиков, применимые к цели.

    Реакция «когда вы или другой сыщик теряет здоровье, можете защитить
    его» может лежать у ДРУГОГО игрока. Поэтому просматриваем инвентари
    всех сыщиков партии и фильтруем по `targets` относительно цели.

    Порядок детерминированный: по возрастанию player_id, затем по
    инвентарю. Возвращает список {"card_id", "side", "optional",
    "owner_id"}.
    """
    state = game.state or {}
    investigators = state.get("investigators", {})
    result: list[ReactionOption] = []
    for pid_str in sorted(investigators.keys(), key=lambda x: int(x)):
        owner_id = int(pid_str)
        result.extend(
            find_reactions(
                game, owner_id, event, target_player_id=target_player_id
            )
        )
    return result


def build_pending(
    game: Game,
    *,
    player_id: int,
    reaction: ReactionOption,
    event: str,
    amount: int,
    target_player_id: int,
    monster_token_id: int | None = None,
    resume: PendingResume | dict[str, Any] | None = None,
    victory_steps: list[dict[str, Any]] | None = None,
    otherwise_steps: list[dict[str, Any]] | None = None,
    replace_id: str | None = None,
) -> PendingChoice:
    """Создаёт и ставит в очередь PendingChoice (kind="reaction").

    Параметры: reaction — найденная карта (ReactionOption); event — тип
    события (health_lost/sanity_lost); amount — сколько потери под
    угрозой; target_player_id — кто теряет (может быть другой сыщик);
    monster_token_id — контекст боя; resume — данные продолжения;
    `victory_steps`/`otherwise_steps` — послебоевые шаги засады: пауза
    не должна их терять, они переезжают в pending реакции.

    Возвращает созданный PendingChoice (сохранён в Game.state).
    """
    pending = PendingChoice(
        id=uuid.uuid4().hex,
        kind="reaction",
        player_id=player_id,
        card_id=reaction.card_id,
        side=reaction.side,
        event=event,
        amount=int(amount),
        target_player_id=target_player_id,
        monster_token_id=monster_token_id,
        resume=resume or None,
        victory_steps=list(victory_steps or []),
        otherwise_steps=list(otherwise_steps or []),
    )
    _store_pending(game, pending, replace_id=replace_id)
    return pending


def build_optional_pending(
    game: Game,
    *,
    player_id: int,
    steps: list[dict[str, Any]],
    else_steps: list[dict[str, Any]] | None = None,
    cost: OptionalCost | dict[str, Any] | None = None,
    prompt: str = "",
    resume: PendingResume | dict[str, Any] | None = None,
    location: str | None = None,
    monster_token_id: int | None = None,
    passive_op: str | None = None,
    reveal_card_id: int | None = None,
    use_options: list[str] | None = None,
    replace_id: str | None = None,
    joint: bool = False,
    joint_exclude_self: bool = False,
    source_card_id: int | None = None,
    ongoing_card_id: int | None = None,
    adventure_card_id: int | None = None,
) -> PendingChoice:
    """Создаёт PendingChoice (kind="optional") для шага «можете …».

    Игрок отвечает apply=True/False. При согласии применяются `steps`
    (с предварительной оплатой `cost`), при отказе — `else_steps`
    («В противном случае …»). `location` — локация события: отложенные
    шаги могут её использовать (`take_clue` и т.п.). `monster_token_id` —
    монстр события (для продолжения боя после ответа).
    `passive_op` — пассивка «раз в раунд», отмечаемая использованной
    только при согласии; `reveal_card_id` — карта, оборот которой можно
    посмотреть (Жаклин/955). `source_card_id`/`ongoing_card_id`/
    `adventure_card_id` — карта-источник отложенных шагов (для
    `flip_self`/`discard_self` и `$ctx.*`-ссылок). `joint` — «сыщики
    совместно тратят улики»: цена в уликах платится из общего числа улик
    группы (3007/3026); `joint_exclude_self` — отвечающий в оплате не
    участвует (3154: платят «остальные»; цена может быть и здоровьем/
    рассудком).
    """
    pending = PendingChoice(
        id=uuid.uuid4().hex,
        kind="optional",
        joint=joint,
        joint_exclude_self=bool(joint_exclude_self),
        player_id=player_id,
        steps=list(steps or []),
        else_steps=list(else_steps or []),
        cost=cost,
        prompt=prompt,
        resume=resume or None,
        location=location,
        monster_token_id=monster_token_id,
        passive_op=passive_op,
        reveal_card_id=reveal_card_id,
        use_options=list(use_options or []),
        source_card_id=source_card_id,
        ongoing_card_id=ongoing_card_id,
        adventure_card_id=adventure_card_id,
    )
    _store_pending(game, pending, replace_id=replace_id)
    return pending


def build_confirm_pending(
    game: Game,
    *,
    player_id: int,
    choices: list[PendingOption],
    prompt: str = "",
) -> PendingChoice:
    """Создаёт PendingChoice (kind="confirm") — pre-flight выбор опций «можете».

    `choices` — доступные опции владельца (`PendingOption`); ответ —
    `/reaction` с `choice={"selected": [id, ...]}`. Используется
    `engine/options.py` для отложенного намерения игрока.
    """
    pending = PendingChoice(
        id=uuid.uuid4().hex,
        kind="confirm",
        player_id=player_id,
        options=[choice.id for choice in choices],
        choices=list(choices),
        prompt=prompt,
    )
    _store_pending(game, pending)
    return pending


def build_gate_token_pending(
    game: Game,
    *,
    player_id: int,
    choices: list[PendingOption],
    steps: list[dict[str, Any]] | None = None,
    prompt: str = "",
    location: str | None = None,
    source_card_id: int | None = None,
    ongoing_card_id: int | None = None,
    adventure_card_id: int | None = None,
) -> PendingChoice:
    """Создаёт PendingChoice (kind="gate_token") — выбор верхнего жетона врат.

    `choices` — верхние жетоны стопки (`PendingOption`, id — индекс среди
    них); `steps` — отложенные шаги с `$choice.gate_token_index`/
    `$choice.gate_token_location`/`$choice.gate_token_symbol`. Ответ —
    `/reaction` с `choice={"gate_token": N}`.
    """
    pending = PendingChoice(
        id=uuid.uuid4().hex,
        kind="gate_token",
        player_id=player_id,
        target_player_id=player_id,
        options=[choice.id for choice in choices],
        choices=list(choices),
        steps=list(steps or []),
        prompt=prompt,
        location=location,
        source_card_id=source_card_id,
        ongoing_card_id=ongoing_card_id,
        adventure_card_id=adventure_card_id,
    )
    _store_pending(game, pending)
    return pending


def build_gate_tokens_pending(
    game: Game,
    *,
    player_id: int,
    choices: list[PendingOption],
    steps: list[dict[str, Any]] | None = None,
    prompt: str = "",
    location: str | None = None,
    source_card_id: int | None = None,
    ongoing_card_id: int | None = None,
    adventure_card_id: int | None = None,
) -> PendingChoice:
    """Создаёт PendingChoice (kind="gate_tokens") — перекладка верхних
    жетонов врат (`op=look_gate_tokens`).

    `choices` — просмотренные верхние жетоны стопки (`PendingOption`,
    id — индекс среди них); `steps` — отложенные шаги с
    `$choice.gate_tokens_top`/`$choice.gate_tokens_bottom` (id локаций
    жетонов в новом порядке). Ответ — `/reaction` с
    `choice={"gate_tokens_top": [...], "gate_tokens_bottom": [...]}`
    (индексы среди просмотренных).
    """
    pending = PendingChoice(
        id=uuid.uuid4().hex,
        kind="gate_tokens",
        player_id=player_id,
        target_player_id=player_id,
        options=[choice.id for choice in choices],
        choices=list(choices),
        steps=list(steps or []),
        prompt=prompt,
        location=location,
        source_card_id=source_card_id,
        ongoing_card_id=ongoing_card_id,
        adventure_card_id=adventure_card_id,
    )
    _store_pending(game, pending)
    return pending


def build_item_pending(
    game: Game,
    *,
    player_id: int,
    choices: list[PendingOption],
    steps: list[dict[str, Any]] | None = None,
    prompt: str = "",
    location: str | None = None,
    source_card_id: int | None = None,
    ongoing_card_id: int | None = None,
    adventure_card_id: int | None = None,
) -> PendingChoice:
    """Создаёт PendingChoice (kind="item") — выбор карты из резерва.

    `choices` — подходящие карты резерва (`PendingOption`, id — id карты,
    label — название, data — `card_id`/`name`/`cost`); `steps` — отложенные
    шаги с `$choice.card_id`. Ответ — `/reaction` с
    `choice={"card_id": N}`.
    """
    pending = PendingChoice(
        id=uuid.uuid4().hex,
        kind="item",
        player_id=player_id,
        target_player_id=player_id,
        options=[choice.id for choice in choices],
        choices=list(choices),
        steps=list(steps or []),
        prompt=prompt,
        location=location,
        source_card_id=source_card_id,
        ongoing_card_id=ongoing_card_id,
        adventure_card_id=adventure_card_id,
    )
    _store_pending(game, pending)
    return pending


def build_items_pending(
    game: Game,
    *,
    player_id: int,
    choices: list[PendingOption],
    steps: list[dict[str, Any]] | None = None,
    prompt: str = "",
    location: str | None = None,
    source_card_id: int | None = None,
    ongoing_card_id: int | None = None,
    adventure_card_id: int | None = None,
    required_count: int = 0,
) -> PendingChoice:
    """Создаёт PendingChoice (kind="items") — множественный выбор предметов.

    «Сбросьте сколько угодно своих вещей»: `choices` — подходящие карты
    инвентаря (`PendingOption`, id — id карты, label — название, data —
    `card_id`/`name`/`subtype`); `steps` — отложенные шаги с
    `$choice.card_ids` (список выбранных id карт). Пустой выбор допустим.
    `required_count` > 0 — выбрать нужно РОВНО столько карт («сбросьте
    половину своего волшебного имущества», 3086). Ответ — `/reaction` с
    `choice={"card_ids": [...]}`.
    """
    pending = PendingChoice(
        id=uuid.uuid4().hex,
        kind="items",
        player_id=player_id,
        target_player_id=player_id,
        options=[choice.id for choice in choices],
        choices=list(choices),
        steps=list(steps or []),
        prompt=prompt,
        location=location,
        source_card_id=source_card_id,
        ongoing_card_id=ongoing_card_id,
        adventure_card_id=adventure_card_id,
        required_count=int(required_count or 0),
    )
    _store_pending(game, pending)
    return pending


def build_loss_split_pending(
    game: Game,
    *,
    player_id: int,
    amount: int,
    steps: list[dict[str, Any]] | None = None,
    prompt: str = "",
    location: str | None = None,
    source_card_id: int | None = None,
    ongoing_card_id: int | None = None,
    adventure_card_id: int | None = None,
) -> PendingChoice:
    """Создаёт PendingChoice (kind="loss_split") — распределение потери.

    `amount` — суммарная потеря здоровья и/или рассудка; игрок отвечает
    `choice={"health": X, "sanity": Y}` (X + Y = amount). В `steps` —
    отложенные шаги с `$choice.health`/`$choice.sanity` (обычно `lose`).
    """
    pending = PendingChoice(
        id=uuid.uuid4().hex,
        kind="loss_split",
        player_id=player_id,
        target_player_id=player_id,
        amount=int(amount),
        options=[str(i) for i in range(0, int(amount) + 1)],
        steps=list(steps or []),
        prompt=prompt,
        location=location,
        source_card_id=source_card_id,
        ongoing_card_id=ongoing_card_id,
        adventure_card_id=adventure_card_id,
    )
    _store_pending(game, pending)
    return pending


def build_amount_pending(
    game: Game,
    *,
    player_id: int,
    max_amount: int,
    steps: list[dict[str, Any]] | None = None,
    prompt: str = "",
    location: str | None = None,
    source_card_id: int | None = None,
    ongoing_card_id: int | None = None,
    adventure_card_id: int | None = None,
) -> PendingChoice:
    """Создаёт PendingChoice (kind="amount") — выбор числа 0..max_amount.

    «Сколько угодно» (3089 «Ужасная правда»): `options` — числа строками
    (`"0".."N"`), `choices` — подписи для UI. Ответ — `/reaction` с
    `choice={"amount": N}`; отложенные `steps` применяются с
    `$choice.amount`.
    """
    n = max(0, int(max_amount))
    choices = [
        PendingOption(
            id=str(i), owner_id=player_id, kind="amount", label=str(i))
        for i in range(n + 1)
    ]
    pending = PendingChoice(
        id=uuid.uuid4().hex,
        kind="amount",
        player_id=player_id,
        target_player_id=player_id,
        options=[str(i) for i in range(n + 1)],
        choices=choices,
        steps=list(steps or []),
        prompt=prompt,
        location=location,
        source_card_id=source_card_id,
        ongoing_card_id=ongoing_card_id,
        adventure_card_id=adventure_card_id,
    )
    _store_pending(game, pending)
    return pending


def build_choose_effect_pending(
    game: Game,
    *,
    player_id: int,
    choices: list[PendingOption],
    variants: list[dict[str, Any]],
    prompt: str = "",
    location: str | None = None,
    source_card_id: int | None = None,
    ongoing_card_id: int | None = None,
    adventure_card_id: int | None = None,
) -> PendingChoice:
    """Создаёт PendingChoice (kind="choose_effect") — выбор ветки эффектов.

    `choices` — варианты (`PendingOption`, id — индекс варианта);
    `variants` — `PendingVariant`-payload (id/label/steps) каждого
    варианта. Ответ — `/reaction` с `choice={"variant": N}`.
    """
    pending = PendingChoice(
        id=uuid.uuid4().hex,
        kind="choose_effect",
        player_id=player_id,
        target_player_id=player_id,
        options=[choice.id for choice in choices],
        choices=list(choices),
        variants=list(variants or []),
        prompt=prompt,
        location=location,
        source_card_id=source_card_id,
        ongoing_card_id=ongoing_card_id,
        adventure_card_id=adventure_card_id,
    )
    _store_pending(game, pending)
    return pending


def build_check_reroll_pending(
    game: Game,
    *,
    player_id: int,
    check: PendingCheck | dict[str, Any],
    choices: list[PendingOption],
    prompt: str = "",
    resume: PendingResume | dict[str, Any] | None = None,
    location: str | None = None,
    monster_token_id: int | None = None,
    source_card_id: int | None = None,
    ongoing_card_id: int | None = None,
    adventure_card_id: int | None = None,
    replace_id: str | None = None,
) -> PendingChoice:
    """Создаёт PendingChoice (kind="check_reroll") — выбор переброса.

    `check` — состояние приостановленной проверки (`PendingCheck`:
    кубики, порог, варианты перебросов). `choices` — `PendingOption`
    вариантов (id — id опции: `clue` или `card:<card_id>:<n>`). Ответ —
    `/reaction` с `apply` (отказ — оставить результат) и
    `choice={"option": "<id>"}`. `replace_id` — заменить выбор с этим
    id на его месте (пауза проверки внутри активного боя заменяет
    боевой pending).
    """
    pending = PendingChoice(
        id=uuid.uuid4().hex,
        kind="check_reroll",
        player_id=player_id,
        target_player_id=player_id,
        check=check,
        choices=list(choices),
        options=[choice.id for choice in choices],
        prompt=prompt,
        resume=resume or None,
        location=location,
        monster_token_id=monster_token_id,
        source_card_id=source_card_id,
        ongoing_card_id=ongoing_card_id,
        adventure_card_id=adventure_card_id,
    )
    _store_pending(game, pending, replace_id=replace_id)
    return pending


def build_gate_pending(
    game: Game,
    *,
    player_id: int,
    choices: list[PendingOption],
    steps: list[dict[str, Any]] | None = None,
    prompt: str = "",
    location: str | None = None,
    source_card_id: int | None = None,
    ongoing_card_id: int | None = None,
    adventure_card_id: int | None = None,
) -> PendingChoice:
    """Создаёт PendingChoice (kind="gate") — выбор одних открытых врат.

    `choices` — врата на поле (`PendingOption`, id — id локации врат,
    label — название локации и знак); `steps` — отложенные шаги с
    `$choice.location`/`$choice.symbol`. Ответ — `/reaction` с
    `choice={"location": "<id локации>"}`.
    """
    pending = PendingChoice(
        id=uuid.uuid4().hex,
        kind="gate",
        player_id=player_id,
        target_player_id=player_id,
        options=[choice.id for choice in choices],
        choices=list(choices),
        steps=list(steps or []),
        prompt=prompt,
        location=location,
        source_card_id=source_card_id,
        ongoing_card_id=ongoing_card_id,
        adventure_card_id=adventure_card_id,
    )
    _store_pending(game, pending)
    return pending


def build_condition_pending(
    game: Game,
    *,
    player_id: int,
    options: list[str],
    steps: list[dict[str, Any]],
    prompt: str = "",
    location: str | None = None,
    source_card_id: int | None = None,
    ongoing_card_id: int | None = None,
    adventure_card_id: int | None = None,
) -> PendingChoice:
    """Создаёт PendingChoice (kind="condition") — выбор состояния игроком.

    `options` — имена состояний сыщика; `steps` — отложенные шаги с
    `$choice.condition` (обычно `discard_condition` с
    `name="$choice.condition"`). Ответ — `/reaction` с
    `choice={"condition": "<имя состояния>"}` (3013 «У всего есть цена»).
    """
    pending = PendingChoice(
        id=uuid.uuid4().hex,
        kind="condition",
        player_id=player_id,
        target_player_id=player_id,
        options=list(options),
        steps=list(steps),
        prompt=prompt,
        location=location,
        source_card_id=source_card_id,
        ongoing_card_id=ongoing_card_id,
        adventure_card_id=adventure_card_id,
    )
    _store_pending(game, pending)
    return pending


def build_omen_pending(
    game: Game,
    *,
    player_id: int,
    choices: list[PendingOption],
    steps: list[dict[str, Any]] | None = None,
    prompt: str = "",
    location: str | None = None,
    source_card_id: int | None = None,
    ongoing_card_id: int | None = None,
    adventure_card_id: int | None = None,
) -> PendingChoice:
    """Создаёт PendingChoice (kind="omen") — выбор деления круга знамений.

    `choices` — деления круга (`PendingOption`, id — индекс деления 0..3,
    label — номер и знак); `steps` — отложенные шаги с `$choice.omen`
    (обычно `set_omen` с выбранным индексом). Ответ — `/reaction` с
    `choice={"omen": N}` (3011 «Доброе предзнаменование»).
    """
    pending = PendingChoice(
        id=uuid.uuid4().hex,
        kind="omen",
        player_id=player_id,
        target_player_id=player_id,
        options=[choice.id for choice in choices],
        choices=list(choices),
        steps=list(steps or []),
        prompt=prompt,
        location=location,
        source_card_id=source_card_id,
        ongoing_card_id=ongoing_card_id,
        adventure_card_id=adventure_card_id,
    )
    _store_pending(game, pending)
    return pending


def build_ongoing_pending(
    game: Game,
    *,
    player_id: int,
    choices: list[PendingOption],
    steps: list[dict[str, Any]] | None = None,
    prompt: str = "",
    location: str | None = None,
    source_card_id: int | None = None,
    ongoing_card_id: int | None = None,
    adventure_card_id: int | None = None,
) -> PendingChoice:
    """Создаёт PendingChoice (kind="ongoing") — выбор активной карты Мифа.

    `choices` — активные карты (`PendingOption`, id — card_id, label —
    название, kind — вид карты); `steps` — необязательные отложенные шаги
    с `$choice.ongoing_card_id`. Ответ — `/reaction` с
    `choice={"ongoing_card_id": N}`: выбранная карта прекращается
    (`ongoing.discard_ongoing`). Нужно для «прекратите 1 слух (на выбор
    игрока)» (3022 «Предложение»).
    """
    pending = PendingChoice(
        id=uuid.uuid4().hex,
        kind="ongoing",
        player_id=player_id,
        target_player_id=player_id,
        options=[choice.id for choice in choices],
        choices=list(choices),
        steps=list(steps or []),
        prompt=prompt,
        location=location,
        source_card_id=source_card_id,
        ongoing_card_id=ongoing_card_id,
        adventure_card_id=adventure_card_id,
    )
    _store_pending(game, pending)
    return pending


def has_pending_passive(game: Game, player_id: int, op: str) -> bool:
    """Есть ли в очереди выбор-пассивка этого сыщика с данным `op`."""
    for item in get_pending_queue(game):
        if (item.passive_op == op
                and int(item.player_id) == int(player_id)):
            return True
    return False


def build_combat_pending(
    game: Game,
    *,
    player_id: int,
    monster_token_id: int,
    prompt: str = "Вступите в бой с монстром",
    location: str | None = None,
    victory_steps: list[dict[str, Any]] | None = None,
    otherwise_steps: list[dict[str, Any]] | None = None,
    replace_id: str | None = None,
) -> PendingChoice:
    """Создаёт PendingChoice (kind="combat") для немедленного боя.

    `victory_steps`/`otherwise_steps` — что применить после контакта
    («если победили» / «в противном случае»); `location` — локация боя.
    """
    pending = PendingChoice(
        id=uuid.uuid4().hex,
        kind="combat",
        player_id=player_id,
        monster_token_id=monster_token_id,
        prompt=prompt,
        location=location,
        victory_steps=list(victory_steps or []),
        otherwise_steps=list(otherwise_steps or []),
    )
    _store_pending(game, pending, replace_id=replace_id)
    return pending


def build_location_pending(
    game: Game,
    *,
    player_id: int,
    options: list[str],
    steps: list[dict[str, Any]],
    prompt: str = "",
    location: str | None = None,
    replace_id: str | None = None,
    source_card_id: int | None = None,
    ongoing_card_id: int | None = None,
    adventure_card_id: int | None = None,
) -> PendingChoice:
    """Создаёт PendingChoice (kind="location") — выбор локации игроком.

    `options` — допустимые локации (стабильные id из карты мира),
    `steps` — шаги, которые применятся после ответа с
    `$choice.location` (ссылки `$ctx.*` уже привязаны к значениям).
    """
    pending = PendingChoice(
        id=uuid.uuid4().hex,
        kind="location",
        player_id=player_id,
        options=list(options),
        steps=list(steps or []),
        prompt=prompt,
        location=location,
        source_card_id=source_card_id,
        ongoing_card_id=ongoing_card_id,
        adventure_card_id=adventure_card_id,
    )
    _store_pending(game, pending, replace_id=replace_id)
    return pending


def build_skill_pending(
    game: Game,
    *,
    player_id: int,
    options: list[str],
    amount: int = 1,
    prompt: str = "",
    action: str = "improve",
) -> PendingChoice:
    """Создаёт PendingChoice (kind="skill") — выбор навыка.

    `options` — допустимые навыки (`SKILL_NAMES`), `amount` — на сколько
    улучшить, `action` — что сделать с выбранным навыком: `"improve"`
    (улучшение) или `"lose"` (сбросить жетон улучшения,
    `op=lose_improvement`). Ответ — `/reaction` с
    `choice={"skill": "..."}`.
    """
    pending = PendingChoice(
        id=uuid.uuid4().hex,
        kind="skill",
        player_id=player_id,
        target_player_id=player_id,
        options=list(options),
        amount=int(amount),
        skill_action="lose" if action == "lose" else "improve",
        prompt=prompt,
    )
    _store_pending(game, pending)
    return pending


def build_monster_pending(
    game: Game,
    *,
    player_id: int,
    options: list[str],
    steps: list[dict[str, Any]],
    prompt: str = "",
    location: str | None = None,
    source_card_id: int | None = None,
    ongoing_card_id: int | None = None,
    adventure_card_id: int | None = None,
) -> PendingChoice:
    """Создаёт PendingChoice (kind="monster") — выбор монстра игроком.

    `options` — token_id монстров (строками), `steps` — шаги с
    `$choice.monster_token_id` (ссылки `$ctx.*` и уже выбранные значения
    родительского выбора привязаны заранее). Ответ — `/reaction` с
    `choice={"monster_token_id": N}`.
    """
    pending = PendingChoice(
        id=uuid.uuid4().hex,
        kind="monster",
        player_id=player_id,
        target_player_id=player_id,
        options=list(options),
        steps=list(steps or []),
        prompt=prompt,
        location=location,
        source_card_id=source_card_id,
        ongoing_card_id=ongoing_card_id,
        adventure_card_id=adventure_card_id,
    )
    _store_pending(game, pending)
    return pending


def build_player_pending(
    game: Game,
    *,
    player_id: int,
    options: list[str],
    steps: list[dict[str, Any]],
    prompt: str = "",
    location: str | None = None,
    source_card_id: int | None = None,
    ongoing_card_id: int | None = None,
    adventure_card_id: int | None = None,
) -> PendingChoice:
    """Создаёт PendingChoice (kind="player") — выбор сыщика игроком.

    `options` — player_id строками, `steps` — шаги с `$choice.player_id`.
    Ответ — `/reaction` с `choice={"player_id": ...}`.
    """
    pending = PendingChoice(
        id=uuid.uuid4().hex,
        kind="player",
        player_id=player_id,
        target_player_id=player_id,
        options=list(options),
        steps=list(steps or []),
        prompt=prompt,
        location=location,
        source_card_id=source_card_id,
        ongoing_card_id=ongoing_card_id,
        adventure_card_id=adventure_card_id,
    )
    _store_pending(game, pending)
    return pending


def _store_pending(
    game: Game, pending: PendingChoice, *, replace_id: str | None = None
) -> None:
    """Добавляет PendingChoice в очередь `state["pending_choices"]`.

    `replace_id` — заменить выбор с этим id на его же месте (пауза внутри
    активного боя: реакция/выбор способности заменяют боевой pending,
    сохраняя позицию в очереди). Без `replace_id` — в конец очереди.
    """
    queue = _load_queue(game)
    if replace_id is not None:
        for i, item in enumerate(queue):
            if item.id == replace_id:
                queue[i] = pending
                break
        else:
            queue.append(pending)
    else:
        queue.append(pending)
    _save_queue(game, queue)


def store_pending(game: Game, pending: PendingChoice) -> None:
    """Обновляет уже стоящий в очереди выбор (или добавляет новый).

    Нужна, когда выбор создан, но его поля уточняются (например, выбор
    способности копирует послебоевые шаги заменённого боевого pending).
    """
    queue = _load_queue(game)
    for i, item in enumerate(queue):
        if item.id == pending.id:
            queue[i] = pending
            break
    else:
        queue.append(pending)
    _save_queue(game, queue)


def _load_queue(game: Game) -> deque[PendingChoice]:
    """Очередь pending из state как `deque` (для O(1) операций с концами)."""
    state = game.state or {}
    raw = state.get("pending_choices") or []
    return deque(PendingChoice.model_validate(item) for item in raw)


def get_pending_queue(game: Game) -> list[PendingChoice]:
    """Вся очередь ожидающих выборов (голова — первая) как список."""
    return list(_load_queue(game))


def _save_queue(game: Game, queue: deque[PendingChoice]) -> None:
    """Пишет очередь в state (модели → JSON-dict)."""
    state = dict(game.state or {})
    state["pending_choices"] = [item.model_dump() for item in queue]
    game.state = state


def get_pending(game: Game) -> PendingChoice | None:
    """Текущий (первый в очереди) ожидающий выбор или None."""
    queue = _load_queue(game)
    return queue[0] if queue else None


def remove_pending(game: Game, pending_id: str) -> bool:
    """Убирает выбор с данным id из очереди. True — был и удалён."""
    queue = _load_queue(game)
    remaining = deque(item for item in queue if item.id != pending_id)
    if len(remaining) == len(queue):
        return False
    _save_queue(game, remaining)
    return True


def append_pending_steps(
    game: Game, pending_id: str, steps: list[dict[str, Any]]
) -> bool:
    """Дописывает шаги в конец отложенных шагов выбора (`pending.steps`).

    Нужно для цепочек эффектов: шаги, идущие в цепочке ПОСЛЕ выбора-значения
    (например, `gain_item` из резерва ставит `kind="item"`), выполняются
    после ответа игрока (см. `effects._attach_continuation`). True — выбор
    найден и шаги дописаны.
    """
    queue = _load_queue(game)
    for item in queue:
        if item.id == pending_id:
            item.steps = list(item.steps) + list(steps)
            _save_queue(game, queue)
            return True
    return False


def clear_pending(game: Game, pending_id: str | None = None) -> None:
    """Снимает выбор: конкретный по id или голову очереди (без id)."""
    if pending_id is not None:
        remove_pending(game, pending_id)
        return
    queue = _load_queue(game)
    if queue:
        queue.popleft()
        _save_queue(game, queue)


def move_pending_to_front(game: Game, pending_id: str) -> PendingChoice | None:
    """Переносит выбор в начало очереди (продолжение боя важнее прочих)."""
    queue = _load_queue(game)
    found = None
    rest: deque[PendingChoice] = deque()
    for item in queue:
        if item.id == pending_id and found is None:
            found = item
        else:
            rest.append(item)
    if found is None:
        return None
    rest.appendleft(found)
    _save_queue(game, rest)
    return found


def adopt_combat_pending(
    game: Game, resolved: PendingChoice, new_id: str
) -> PendingChoice | None:
    """Новый выбор после продолжения боя: в голову очереди + исходы боя.

    Если бой возобновился после реакции/выбора и снова приостановился
    (например, способность монстра), новый pending должен стать текущим
    и унаследовать `victory_steps`/`otherwise_steps`/локацию/монстра от
    разрешённого выбора, иначе «если победили / иначе» потеряются.
    """
    queue = _load_queue(game)
    target = next((item for item in queue if item.id == new_id), None)
    if target is None:
        return None
    if not target.victory_steps and resolved.victory_steps:
        target.victory_steps = list(resolved.victory_steps)
    if not target.otherwise_steps and resolved.otherwise_steps:
        target.otherwise_steps = list(resolved.otherwise_steps)
    if target.location is None:
        target.location = resolved.location
    if target.monster_token_id is None:
        target.monster_token_id = resolved.monster_token_id
    rest = deque(item for item in queue if item.id != new_id)
    rest.appendleft(target)
    _save_queue(game, rest)
    return target


def resolve(
    game: Game,
    player_id: int,
    reaction_id: str,
    apply: bool,
    *,
    rng=None,
    location: str | None = None,
    choice: Choice | dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Разрешает ожидающий выбор (reaction/optional/grant/location).

    Диспетчеризует по `pending.kind`:
    - "reaction" — применить/отказаться от реакции (защита от потери);
    - "optional" — согласиться/отказаться от необязательного шага;
    - "location" — выбранная локация (`location`);
    - "grant"    — (Этап 3) передача действия.

    Возвращает `ReactionResolveResult` (модель). `remaining` — сколько
    потери осталось применить после реакции (для kind="reaction").
    """
    pending = get_pending(game)
    if not pending:
        raise ReactionError("Нет ожидающего выбора")
    if pending.id != reaction_id:
        queue_ids = {item.id for item in get_pending_queue(game)}
        if reaction_id in queue_ids:
            raise ReactionError(
                "Сначала разрешите предыдущий выбор в очереди")
        raise ReactionError("Неверный идентификатор выбора")
    if pending.player_id != player_id:
        raise ReactionError("Выбор может разрешить только его владелец")

    kind = pending.kind
    if kind == "location":
        return _resolve_location(game, pending, location, rng=rng)
    if kind == "gate":
        return _resolve_gate(game, pending, location=location, choice=choice,
                             rng=rng)
    if kind == "check_reroll":
        return _resolve_check_reroll(game, pending, apply, rng=rng,
                                     choice=choice)
    if kind == "choose_effect":
        return _resolve_choose_effect(game, pending, choice=choice, rng=rng)
    if kind == "player":
        return _resolve_player(game, pending, choice=choice, rng=rng)
    if kind == "skill":
        return _resolve_skill(game, pending, choice=choice, rng=rng)
    if kind == "condition":
        return _resolve_condition(game, pending, choice=choice, rng=rng)
    if kind == "omen":
        return _resolve_omen(game, pending, choice=choice, rng=rng)
    if kind == "ongoing":
        return _resolve_ongoing(game, pending, choice=choice, rng=rng)
    if kind == "monster":
        return _resolve_monster(game, pending, choice=choice, rng=rng)
    if kind == "optional":
        return _resolve_optional(
            game, pending, apply, rng=rng, choice=choice)
    if kind == "confirm":
        return _resolve_confirm(game, pending, apply, choice=choice)
    if kind == "gate_token":
        return _resolve_gate_token(game, pending, choice=choice, rng=rng)
    if kind == "gate_tokens":
        return _resolve_gate_tokens(game, pending, choice=choice, rng=rng)
    if kind == "item":
        return _resolve_item(game, pending, choice=choice, rng=rng)
    if kind == "items":
        return _resolve_items(game, pending, choice=choice, rng=rng)
    if kind == "loss_split":
        return _resolve_loss_split(game, pending, choice=choice, rng=rng)
    if kind == "amount":
        return _resolve_amount(game, pending, choice=choice, rng=rng)
    if kind == "grant":
        return _resolve_grant(game, pending, apply, rng=rng)
    if kind == "combat":
        raise ReactionError("Бой разрешается через /fight")
    return _resolve_reaction(game, pending, apply, rng=rng)


def _resolve_reaction(
    game: Game, pending: PendingChoice, apply: bool, *, rng=None
) -> ReactionResolveResult:
    """Разрешает реакцию (защита от потери)."""
    player_id = pending.player_id
    amount = int(pending.amount)
    prevented = 0
    log: list[log_models.EffectLogEntry] = []

    # Ожидание отвечено — снимаем ДО применения шагов: эффект карты может
    # поставить новый pending (например, optional), его терять нельзя.
    clear_pending(game, pending.id)

    if apply:
        card = Card.objects.filter(id=pending.card_id).first()
        if card and card.effect:
            ctx = effects.EffectContext(
                player_id=player_id,
                source_card_id=card.id,
                target_player_id=pending.target_player_id,
                monster_token_id=pending.monster_token_id,
                rng=rng,
            )
            try:
                result = effects.apply_effect(
                    game, card.effect, ctx, side=pending.side)
                log = result["log"]
            except effects.EffectError as e:
                raise ReactionError(str(e))
            # apply_effect копирует ctx, поэтому prevented берём из лога
            # (сумма шагов prevent_loss), а не из ctx.
            prevented = _sum_prevented(log)

    remaining = max(0, amount - prevented)
    return ReactionResolveResult(
        pending=pending,
        applied=apply,
        prevented=prevented,
        remaining=remaining,
        log=log,
    )


def _resolve_optional(
    game: Game, pending: PendingChoice, apply: bool, *, rng=None, choice=None
) -> ReactionResolveResult:
    """Разрешает необязательный шаг.

    При согласии оплачивается цена (улики/собранность/предмет) и
    применяются `steps`; при отказе — `else_steps` («В противном случае»).
    `choice` — выбор игрока (например, `card_id` предмета для оплаты).
    """
    player_id = pending.player_id
    log: list[log_models.EffectLogEntry] = []
    paid = False
    chosen = Choice.model_validate(choice or {})
    ctx = effects.EffectContext(
        player_id=player_id, location=pending.location,
        choice=chosen, use_options=list(pending.use_options), rng=rng,
        source_card_id=pending.source_card_id,
        ongoing_card_id=pending.ongoing_card_id,
        adventure_card_id=pending.adventure_card_id)

    # Ответ получен — снимаем ДО шагов (шаги могут поставить новый pending:
    # например, ambush в ветке «иначе»).
    clear_pending(game, pending.id)

    if apply:
        from apps.game.engine.state import get_investigator, save_investigator

        cost = pending.cost
        inv = get_investigator(game, player_id)
        if inv is None:
            raise ReactionError("Сыщик не найден")
        # Пассивка «раз в раунд» отмечается использованной только при
        # согласии игрока (Жаклин/Дженни).
        if pending.passive_op:
            if not effects.mark_passive_use(game, player_id, pending.passive_op):
                raise ReactionError("Пассивка уже использована в этом раунде")
        # Проверяем и списываем цену
        if cost is not None and cost.clues is not None:
            amount = cost.clues
            try:
                if pending.joint:
                    # «Сыщики совместно тратят улики»: платит группа
                    # (сначала ведущий сыщик, затем остальные).
                    effects.pay_group_clues(
                        game, amount, first_player_id=player_id,
                        use_options=pending.use_options)
                else:
                    effects.pay_clues(
                        game, inv, player_id, amount,
                        use_options=pending.use_options)
            except effects.EffectError:
                raise ReactionError(
                    "Недостаточно улик для оплаты (замену улики "
                    "рассудком нужно выбрать в pre-flight опциях)")
        if cost is not None and cost.focus is not None:
            amount = cost.focus
            if inv.inventory.focus_count() < amount:
                raise ReactionError("Недостаточно собранности для оплаты")
            inv.inventory.spend_focus(amount)
        if cost is not None and cost.resources is not None:
            amount = cost.resources
            if inv.inventory.resource_count() < amount:
                raise ReactionError("Недостаточно ресурсов для оплаты")
            inv.inventory.spend_resources(amount)
        if cost is not None and cost.health is not None:
            amount = int(cost.health)
            if pending.joint:
                try:
                    log.extend(effects.pay_group_stat(
                        game, "health", amount,
                        first_player_id=player_id,
                        exclude_player_id=(
                            player_id if pending.joint_exclude_self else None),
                    ))
                except effects.EffectError:
                    raise ReactionError(
                        "Недостаточно здоровья для совместной оплаты")
                inv = get_investigator(game, player_id) or inv
            else:
                if inv.health < amount:
                    raise ReactionError("Недостаточно здоровья для оплаты")
                inv.health -= amount
                if inv.health <= 0:
                    inv.defeated = True
                log.append(log_models.LoseLog(
                    player_id=player_id, health=inv.health,
                    sanity=inv.sanity, defeated=inv.defeated))
        if cost is not None and cost.sanity is not None:
            amount = int(cost.sanity)
            if pending.joint:
                try:
                    log.extend(effects.pay_group_stat(
                        game, "sanity", amount,
                        first_player_id=player_id,
                        exclude_player_id=(
                            player_id if pending.joint_exclude_self else None),
                    ))
                except effects.EffectError:
                    raise ReactionError(
                        "Недостаточно рассудка для совместной оплаты")
                inv = get_investigator(game, player_id) or inv
            else:
                if inv.sanity < amount:
                    raise ReactionError("Недостаточно рассудка для оплаты")
                inv.sanity -= amount
                if inv.sanity <= 0:
                    inv.defeated = True
                log.append(log_models.LoseLog(
                    player_id=player_id, health=inv.health,
                    sanity=inv.sanity, defeated=inv.defeated))
        if cost is not None and cost.item_type is not None:
            bucket = effects._item_bucket(cost.item_type)
            items = getattr(inv.inventory, bucket)
            candidates = [
                x for x in items if effects._item_matches(x, cost.subtype)
            ]
            card_id = getattr(chosen, "card_id", None)
            item = None
            if card_id is not None:
                card_id = int(card_id)
                item = next(
                    (x for x in candidates if x.card_id == card_id), None)
            if item is None and candidates:
                item = candidates[-1]
            if item is None:
                raise ReactionError("Нечем оплатить цену шага")
            items.remove(item)
        paid = bool(
            cost is not None
            and (cost.clues is not None or cost.focus is not None
                 or cost.resources is not None
                 or cost.health is not None or cost.sanity is not None
                 or cost.item_type is not None)
        )
        if pending.joint and cost is not None and cost.clues is not None:
            # Совместную оплату уже записал `pay_group_clues` — перечитываем
            # состояние сыщика, чтобы не перезаписать потраченные улики.
            inv = get_investigator(game, player_id) or inv
        save_investigator(game, player_id, inv)

        try:
            log = list(log) + list(effects.apply_steps(
                game, pending.steps, ctx))
        except effects.EffectError as e:
            raise ReactionError(str(e))
    elif pending.else_steps:
        # Отказ: «В противном случае …»
        try:
            log = list(log) + list(effects.apply_steps(
                game, pending.else_steps, ctx))
        except effects.EffectError as e:
            raise ReactionError(str(e))

    prevented = _sum_prevented(log)
    remaining = 0
    if isinstance(pending.resume, CombatResume):
        # Продолжение боя: сколько потери применить после ответа.
        # `prevent_loss` в шагах согласия снимает потерю целиком.
        remaining = max(0, int(pending.resume.loss) - prevented)
    return ReactionResolveResult(
        pending=pending,
        applied=apply,
        paid=paid,
        prevented=prevented,
        remaining=remaining,
        log=log,
    )


def _resolve_confirm(
    game: Game, pending: PendingChoice, apply: bool, *, choice=None
) -> ReactionResolveResult:
    """Разрешает pre-flight выбор опций (kind="confirm").

    Ответ — `choice={"selected": [id, ...]}` (подмножество `pending.options`);
    при `apply=False` выбор пустой. Отмечает выбор в `GameState.pending_intent`
    (`engine/options.record_selected`); выполнение самого намерения — в
    сервисе (`services.resolve_reaction`), когда все confirm разрешены.
    """
    from apps.game.engine import options

    chosen = Choice.model_validate(choice or {})
    raw = getattr(chosen, "selected", None)
    if raw is None:
        raw = getattr(chosen, "options", None)
    if raw is None or not apply:
        selected: list[str] = []
    elif isinstance(raw, (list, tuple)):
        selected = [str(item) for item in raw]
    else:
        raise ReactionError("selected должен быть списком id опций")
    allowed = set(pending.options)
    for oid in selected:
        if oid not in allowed:
            raise ReactionError(f"Недопустимая опция: {oid}")
    # Снимаем ожидание ДО записи выбора (оно уже не нужно).
    clear_pending(game, pending.id)
    options.record_selected(game, pending.id, selected)
    return ReactionResolveResult(pending=pending, applied=True, log=[])


def _resolve_gate_token(
    game: Game, pending: PendingChoice, *, rng=None, choice=None
) -> ReactionResolveResult:
    """Разрешает выбор верхнего жетона врат (kind="gate_token").

    Ответ — `choice={"gate_token": N}` (индекс среди верхних жетонов
    `pending.options`). Выбранный жетон перекладывается на верх стопки,
    остальные просмотренные — под низ (см. `tokens.pick_gate_token`);
    затем применяются отложенные шаги с выбором в контексте.
    """
    from apps.game.engine import tokens
    from apps.game.engine.state import load_game_state, save_game_state

    chosen = Choice.model_validate(choice or {})
    raw = getattr(chosen, "gate_token", None)
    if raw is None:
        raw = getattr(chosen, "gate_token_index", None)
    try:
        index = int(raw)
    except (TypeError, ValueError):
        raise ReactionError("Недопустимый жетон врат")
    if str(index) not in pending.options:
        raise ReactionError("Недопустимый жетон врат")
    state = load_game_state(game)
    count = len(pending.options)
    token = tokens.pick_gate_token(state, index, count)
    if token is None:
        raise ReactionError("В стопке врат изменилось число жетонов")
    save_game_state(game, state)
    clear_pending(game, pending.id)
    ctx = effects.EffectContext(
        player_id=pending.player_id,
        location=pending.location,
        choice=Choice(
            gate_token_index=index,
            gate_token_location=token.location_id,
            gate_token_symbol=token.symbol,
        ),
        rng=rng,
        source_card_id=pending.source_card_id,
        ongoing_card_id=pending.ongoing_card_id,
        adventure_card_id=pending.adventure_card_id,
    )
    log: list[log_models.EffectLogEntry] = []
    if pending.steps:
        try:
            log = effects.apply_steps(game, pending.steps, ctx)
        except effects.EffectError as e:
            raise ReactionError(str(e))
    return ReactionResolveResult(pending=pending, applied=True, log=log)


def _resolve_gate_tokens(
    game: Game, pending: PendingChoice, *, rng=None, choice=None
) -> ReactionResolveResult:
    """Разрешает перекладку верхних жетонов врат (kind="gate_tokens").

    Ответ — `choice={"gate_tokens_top": [...], "gate_tokens_bottom": [...]}`
    (индексы среди просмотренных жетонов `pending.options`). Жетоны из
    `gate_tokens_top` возвращаются наверх стопки в указанном порядке
    (сверху вниз), из `gate_tokens_bottom` — под низ стопки (первый —
    ближе к остальной стопке). Если передан только один список —
    неуказанные жетоны возвращаются наверх в исходном порядке. Затем
    применяются отложенные шаги с выбором в контексте
    (`$choice.gate_tokens_top`/`$choice.gate_tokens_bottom` — id локаций).
    """
    from apps.game.engine import tokens
    from apps.game.engine.state import load_game_state, save_game_state

    chosen = Choice.model_validate(choice or {})
    raw_top = getattr(chosen, "gate_tokens_top", None) or []
    raw_bottom = getattr(chosen, "gate_tokens_bottom", None) or []
    if not raw_top and not raw_bottom:
        raise ReactionError("Не указан порядок жетонов врат")
    count = len(pending.options)
    try:
        top_indices = [int(i) for i in raw_top]
        bottom_indices = [int(i) for i in raw_bottom]
    except (TypeError, ValueError):
        raise ReactionError("Недопустимый порядок жетонов врат")
    given = top_indices + bottom_indices
    if any(i < 0 or i >= count for i in given) or len(set(given)) != len(given):
        raise ReactionError("Недопустимый порядок жетонов врат")
    if len(given) < count:
        # Частичный ответ допустим только для ОДНОГО списка: остальные
        # жетоны возвращаются наверх в исходном порядке.
        if raw_top and raw_bottom:
            raise ReactionError("Недопустимый порядок жетонов врат")
        rest = [i for i in range(count) if i not in given]
        if raw_top:
            top_indices = top_indices + rest
        else:
            bottom_indices = bottom_indices + rest
    state = load_game_state(game)
    if tokens.rearrange_gate_tokens(
            state, top_indices, bottom_indices, count) is None:
        raise ReactionError("В стопке врат изменилось число жетонов")
    cards = state.gate_deck.cards
    top_locs = [t.location_id for t in cards[:len(top_indices)]]
    bottom_locs = (
        [t.location_id for t in cards[-len(bottom_indices):]]
        if bottom_indices else []
    )
    save_game_state(game, state)
    clear_pending(game, pending.id)
    ctx = effects.EffectContext(
        player_id=pending.player_id,
        location=pending.location,
        choice=Choice(
            gate_tokens_top=top_locs,
            gate_tokens_bottom=bottom_locs,
        ),
        rng=rng,
        source_card_id=pending.source_card_id,
        ongoing_card_id=pending.ongoing_card_id,
        adventure_card_id=pending.adventure_card_id,
    )
    log: list[log_models.EffectLogEntry] = []
    if pending.steps:
        try:
            log = effects.apply_steps(game, pending.steps, ctx)
        except effects.EffectError as e:
            raise ReactionError(str(e))
    return ReactionResolveResult(pending=pending, applied=True, log=log)


def _resolve_item(
    game: Game, pending: PendingChoice, *, rng=None, choice=None
) -> ReactionResolveResult:
    """Разрешает выбор карты из резерва (kind="item").

    Ответ — `choice={"card_id": N}` (id карты из `pending.options`).
    Применяет отложенные шаги с `$choice.card_id` (обычно `gain_item`
    с выбранной картой и остаток цепочки эффекта).
    """
    chosen = Choice.model_validate(choice or {})
    raw = getattr(chosen, "card_id", None)
    if raw is None:
        raw = getattr(chosen, "item", None)
    try:
        card_id = int(raw)
    except (TypeError, ValueError):
        raise ReactionError("Недопустимая карта")
    if str(card_id) not in pending.options:
        raise ReactionError("Недопустимая карта")
    clear_pending(game, pending.id)
    ctx = effects.EffectContext(
        player_id=pending.player_id,
        location=pending.location,
        choice=Choice(card_id=card_id),
        rng=rng,
        source_card_id=pending.source_card_id,
        ongoing_card_id=pending.ongoing_card_id,
        adventure_card_id=pending.adventure_card_id,
    )
    log: list[log_models.EffectLogEntry] = []
    if pending.steps:
        try:
            log = effects.apply_steps(game, pending.steps, ctx)
        except effects.EffectError as e:
            raise ReactionError(str(e))
    return ReactionResolveResult(pending=pending, applied=True, log=log)


def _resolve_items(
    game: Game, pending: PendingChoice, *, rng=None, choice=None
) -> ReactionResolveResult:
    """Разрешает множественный выбор предметов (kind="items").

    Ответ — `choice={"card_ids": [...]}` (id карт из `pending.options`;
    пустой список допустим — «может сбросить сколько угодно»). Применяет
    отложенные шаги с `$choice.card_ids` (список выбранных id карт):
    обычно `discard_items` + остаток цепочки эффекта.
    """
    chosen = Choice.model_validate(choice or {})
    raw = getattr(chosen, "card_ids", None)
    if raw is None:
        raw = getattr(chosen, "items", None)
    if not isinstance(raw, (list, tuple)):
        raise ReactionError("Не указан выбор предметов")
    try:
        card_ids = [int(x) for x in raw]
    except (TypeError, ValueError):
        raise ReactionError("Недопустимый выбор предметов")
    allowed = {str(option) for option in pending.options}
    if any(str(card_id) not in allowed for card_id in card_ids):
        raise ReactionError("Недопустимый выбор предметов")
    if len(set(card_ids)) != len(card_ids):
        raise ReactionError("Недопустимый выбор предметов")
    required = int(getattr(pending, "required_count", 0) or 0)
    if required and len(card_ids) != required:
        raise ReactionError(
            f"Нужно выбрать ровно {required} предмет(ов)")
    ctx = effects.EffectContext(
        player_id=pending.player_id,
        location=pending.location,
        choice=Choice(card_ids=card_ids),
        rng=rng,
        source_card_id=pending.source_card_id,
        ongoing_card_id=pending.ongoing_card_id,
        adventure_card_id=pending.adventure_card_id,
    )
    clear_pending(game, pending.id)
    try:
        log = effects.apply_steps(game, pending.steps, ctx)
    except effects.EffectError as e:
        raise ReactionError(str(e))
    return ReactionResolveResult(pending=pending, applied=True, log=log)


def _resolve_loss_split(
    game: Game, pending: PendingChoice, *, rng=None, choice=None
) -> ReactionResolveResult:
    """Распределение потери здоровья/рассудка (kind="loss_split").

    Ответ — `choice={"health": X, "sanity": Y}`: неотрицательные целые,
    сумма равна `pending.amount`. Применяет отложенные шаги с выбором.
    """
    chosen = Choice.model_validate(choice or {})
    try:
        health = int(getattr(chosen, "health", 0) or 0)
        sanity = int(getattr(chosen, "sanity", 0) or 0)
    except (TypeError, ValueError):
        raise ReactionError("Недопустимое распределение потери")
    if health < 0 or sanity < 0:
        raise ReactionError("Недопустимое распределение потери")
    total = int(pending.amount)
    if health + sanity != total:
        raise ReactionError(
            "Сумма здоровья и рассудка должна равняться потере")
    ctx = effects.EffectContext(
        player_id=pending.player_id,
        location=pending.location,
        choice=Choice(health=health, sanity=sanity),
        rng=rng,
        source_card_id=pending.source_card_id,
        ongoing_card_id=pending.ongoing_card_id,
        adventure_card_id=pending.adventure_card_id,
    )
    clear_pending(game, pending.id)
    try:
        log = effects.apply_steps(game, pending.steps, ctx)
    except effects.EffectError as e:
        raise ReactionError(str(e))
    return ReactionResolveResult(pending=pending, applied=True, log=log)


def _resolve_amount(
    game: Game, pending: PendingChoice, *, rng=None, choice=None
) -> ReactionResolveResult:
    """Выбор числа из диапазона (kind="amount").

    Ответ — `choice={"amount": N}` (одно из значений `pending.options`,
    например 0..сколько улик у сыщика: 3089 «Ужасная правда»).
    """
    chosen = Choice.model_validate(choice or {})
    raw = getattr(chosen, "amount", None)
    try:
        amount = int(raw)
    except (TypeError, ValueError):
        raise ReactionError("Не указано выбранное число")
    allowed = {str(option) for option in pending.options}
    if amount < 0 or str(amount) not in allowed:
        raise ReactionError("Недопустимое число")
    ctx = effects.EffectContext(
        player_id=pending.player_id,
        location=pending.location,
        choice=Choice(amount=amount),
        rng=rng,
        source_card_id=pending.source_card_id,
        ongoing_card_id=pending.ongoing_card_id,
        adventure_card_id=pending.adventure_card_id,
    )
    clear_pending(game, pending.id)
    try:
        log = effects.apply_steps(game, pending.steps, ctx)
    except effects.EffectError as e:
        raise ReactionError(str(e))
    return ReactionResolveResult(pending=pending, applied=True, log=log)


def _resolve_location(
    game: Game, pending: PendingChoice, location: str | None, *, rng=None
) -> ReactionResolveResult:
    """Применяет выбранную игроком локацию (kind="location").

    Проверяет, что локация из `pending.options` (принимает и имя, и id),
    затем применяет отложенные шаги с `$choice.location`.
    """
    if not location:
        raise ReactionError("Не выбрана локация")
    from apps.game.engine.state import load_game_state, resolve_location_id

    chosen = resolve_location_id(load_game_state(game).world, location)
    if chosen not in pending.options:
        raise ReactionError("Недопустимая локация")

    ctx = effects.EffectContext(
        player_id=pending.player_id,
        location=pending.location,
        choice={"location": chosen},
        rng=rng,
        source_card_id=pending.source_card_id,
        ongoing_card_id=pending.ongoing_card_id,
        adventure_card_id=pending.adventure_card_id,
    )
    # Ответ получен — снимаем ДО шагов (они могут поставить новый pending)
    clear_pending(game, pending.id)
    try:
        log = effects.apply_steps(game, pending.steps, ctx)
    except effects.EffectError as e:
        raise ReactionError(str(e))

    return ReactionResolveResult(
        pending=pending, applied=True, log=log)


def _resolve_check_reroll(
    game: Game, pending: PendingChoice, apply: bool, *, rng=None, choice=None
) -> ReactionResolveResult:
    """Разрешает выбор переброса кубиков (kind="check_reroll").

    `apply=True` и `choice={"option": id}` — использовать выбранную
    опцию (`checks.apply_offer`: цена + переброс). Если после переброса
    остался промах и есть ещё доступные варианты — ставится НОВЫЙ
    `pending kind="check_reroll"` (варианты спрашиваются по очереди).
    Иначе проверка финализируется (итог — в `ReactionResolveResult.check`):
    применяются отложенные шаги эффекта `pending.steps` с
    `ctx.successes`; для действий/боя продолжение выполняет сервис по
    `pending.resume` (`CheckActionResume`/`CheckCombatResume`).

    `apply=False` — отказ от дальнейших перебросов (результат остаётся
    как есть — в т.ч. намеренный провал).
    """
    from apps.game.engine import checks, effects
    from apps.game.engine.results import CheckSummary

    state = pending.check
    if not isinstance(state, PendingCheck):
        raise ReactionError("Некорректное состояние проверки")
    log: list[log_models.EffectLogEntry] = []
    if apply:
        chosen = Choice.model_validate(choice or {})
        raw = getattr(chosen, "option", None)
        if raw is None:
            raw = getattr(chosen, "offer", None)
        if raw is None:
            raw = getattr(chosen, "reroll", None)
        offer = None
        if raw is not None:
            offer = next(
                (o for o in state.offers if o.id == str(raw)), None)
            if offer is None:
                raise ReactionError("Недопустимая опция переброса")
        elif len(state.offers) == 1:
            offer = state.offers[0]
        else:
            raise ReactionError("Укажите опцию переброса")
        try:
            checks.apply_offer(game, state, offer, rng=rng)
        except effects.EffectError as e:
            raise ReactionError(str(e))
    clear_pending(game, pending.id)
    if apply:
        state.offers = checks.build_offers(game, state)
        if state.offers:
            # Ещё есть что перебрасывать и чем — спрашиваем дальше.
            checks.build_check_pending(
                game, state,
                resume=pending.resume,
                prompt=pending.prompt,
                location=pending.location,
                monster_token_id=pending.monster_token_id,
                source_card_id=pending.source_card_id,
                ongoing_card_id=pending.ongoing_card_id,
                adventure_card_id=pending.adventure_card_id,
            )
            return ReactionResolveResult(pending=pending, applied=True)
    check = checks.finalize_check(state)
    if pending.steps:
        ctx = effects.EffectContext(
            player_id=pending.player_id,
            location=pending.location,
            monster_token_id=pending.monster_token_id,
            use_options=list(state.use_options),
            successes=int(check.successes),
            rng=rng,
            source_card_id=pending.source_card_id,
            ongoing_card_id=pending.ongoing_card_id,
            adventure_card_id=pending.adventure_card_id,
        )
        try:
            log = effects.apply_steps(game, pending.steps, ctx)
        except effects.EffectError as e:
            raise ReactionError(str(e))
    return ReactionResolveResult(
        pending=pending, applied=apply, log=log,
        check=CheckSummary.from_check(check))


def _resolve_gate(
    game: Game, pending: PendingChoice, location: str | None = None, *,
    rng=None, choice=None,
) -> ReactionResolveResult:
    """Разрешает выбор одних открытых врат (kind="gate").

    Ответ — `choice={"location": "<id локации>"}` (допускается и `gate`);
    локация должна быть из `pending.options` (варианты врат). Затем
    применяются отложенные шаги с `$choice.location` и `$choice.symbol`.
    """
    from apps.game.engine.state import load_game_state, resolve_location_id

    raw = location
    if raw is None:
        chosen = Choice.model_validate(choice or {})
        raw = getattr(chosen, "location", None)
        if raw is None:
            raw = getattr(chosen, "gate", None)
    if not raw:
        raise ReactionError("Не выбраны врата")
    state = load_game_state(game)
    loc = resolve_location_id(state.world, str(raw))
    if loc not in pending.options:
        raise ReactionError("Недопустимые врата")
    gate = next((g for g in state.gates if g.location_id == loc), None)
    ctx = effects.EffectContext(
        player_id=pending.player_id,
        location=pending.location,
        choice=Choice(location=loc, symbol=(gate.symbol if gate else "")),
        rng=rng,
        source_card_id=pending.source_card_id,
        ongoing_card_id=pending.ongoing_card_id,
        adventure_card_id=pending.adventure_card_id,
    )
    clear_pending(game, pending.id)
    try:
        log = effects.apply_steps(game, pending.steps, ctx)
    except effects.EffectError as e:
        raise ReactionError(str(e))
    return ReactionResolveResult(pending=pending, applied=True, log=log)


def _resolve_choose_effect(
    game: Game, pending: PendingChoice, *, rng=None, choice=None
) -> ReactionResolveResult:
    """Разрешает выбор ветки эффектов (kind="choose_effect").

    Ответ — `choice={"variant": N}` (индекс среди `pending.options`).
    Применяются шаги выбранного варианта (`pending.variants[i].steps`).
    """
    from apps.game.engine.state_models import PendingVariant

    chosen = Choice.model_validate(choice or {})
    raw = getattr(chosen, "variant", None)
    if raw is None:
        raw = getattr(chosen, "index", None)
    if raw is None:
        raw = getattr(chosen, "option", None)
    try:
        index = int(raw)
    except (TypeError, ValueError):
        raise ReactionError("Недопустимый вариант")
    if str(index) not in pending.options:
        raise ReactionError("Недопустимый вариант")
    variant = None
    for item in pending.variants:
        model = (
            item if isinstance(item, PendingVariant)
            else PendingVariant.model_validate(item)
        )
        if model.id == str(index):
            variant = model
            break
    if variant is None:
        raise ReactionError("Недопустимый вариант")
    clear_pending(game, pending.id)
    ctx = effects.EffectContext(
        player_id=pending.player_id,
        location=pending.location,
        rng=rng,
        source_card_id=pending.source_card_id,
        ongoing_card_id=pending.ongoing_card_id,
        adventure_card_id=pending.adventure_card_id,
        choice=Choice(variant=index),
    )
    log: list[log_models.EffectLogEntry] = []
    if variant.steps:
        try:
            log = effects.apply_steps(game, variant.steps, ctx)
        except effects.EffectError as e:
            raise ReactionError(str(e))
    return ReactionResolveResult(pending=pending, applied=True, log=log)


def _resolve_player(
    game: Game, pending: PendingChoice, *, rng=None, choice=None
) -> ReactionResolveResult:
    """Применяет выбранного сыщика (kind="player"): шаги с `$choice.player_id`."""
    chosen = Choice.model_validate(choice or {})
    raw = getattr(chosen, "player_id", None)
    try:
        player_id = int(raw)
    except (TypeError, ValueError):
        raise ReactionError("Недопустимый сыщик")
    if str(player_id) not in pending.options:
        raise ReactionError("Недопустимый сыщик")
    ctx = effects.EffectContext(
        player_id=pending.player_id,
        location=pending.location,
        choice=Choice(player_id=player_id),
        rng=rng,
        source_card_id=pending.source_card_id,
        ongoing_card_id=pending.ongoing_card_id,
        adventure_card_id=pending.adventure_card_id,
    )
    clear_pending(game, pending.id)
    try:
        log = effects.apply_steps(game, pending.steps, ctx)
    except effects.EffectError as e:
        raise ReactionError(str(e))
    return ReactionResolveResult(pending=pending, applied=True, log=log)


def _resolve_monster(
    game: Game, pending: PendingChoice, *, rng=None, choice=None
) -> ReactionResolveResult:
    """Применяет выбранного монстра (kind="monster").

    Ожидает `choice={"monster_token_id": N}` (допускается и `token_id`),
    проверяет, что монстр из `pending.options`, и применяет отложенные
    шаги с `$choice.monster_token_id` и `ctx.monster_token_id = N`.
    В контекст кладётся «паспорт» монстра (`monster_name`,
    `monster_toughness`, `monster_epic`, `monster_card_external_id`) —
    для разметки «потеряйте здоровье, равное стойкости» (3032).
    """
    chosen = Choice.model_validate(choice or {})
    raw = getattr(chosen, "monster_token_id", None)
    if raw is None:
        raw = getattr(chosen, "token_id", None)
    try:
        token_id = int(raw)
    except (TypeError, ValueError):
        raise ReactionError("Недопустимый монстр")
    if str(token_id) not in pending.options:
        raise ReactionError("Недопустимый монстр")
    from apps.game.engine.state import load_game_state

    state = load_game_state(game)
    monster = next(
        (m for m in state.monsters if m.token_id == token_id), None)
    external_id = None
    if monster is not None and monster.card_id:
        card = Card.objects.filter(id=monster.card_id).first()
        if card is not None:
            external_id = card.external_id
    ctx = effects.EffectContext(
        player_id=pending.player_id,
        location=pending.location,
        monster_token_id=token_id,
        monster_name=(monster.name if monster is not None else ""),
        monster_epic=(bool(monster.epic) if monster is not None else False),
        monster_toughness=(
            int(monster.toughness) if monster is not None else None),
        monster_card_external_id=external_id,
        choice=Choice(monster_token_id=token_id),
        rng=rng,
        source_card_id=pending.source_card_id,
        ongoing_card_id=pending.ongoing_card_id,
        adventure_card_id=pending.adventure_card_id,
    )
    clear_pending(game, pending.id)
    try:
        log = effects.apply_steps(game, pending.steps, ctx)
    except effects.EffectError as e:
        raise ReactionError(str(e))
    return ReactionResolveResult(pending=pending, applied=True, log=log)


def _resolve_skill(
    game: Game, pending: PendingChoice, *, rng=None, choice=None
) -> ReactionResolveResult:
    """Применяет выбранный игроком навык (kind="skill").

    `skill_action="improve"` — улучшение на `amount`; `"lose"` — сброс
    жетона улучшения (`op=lose_improvement`).
    """
    chosen = Choice.model_validate(choice or {})
    skill = getattr(chosen, "skill", None)
    if skill not in pending.options:
        raise ReactionError("Недопустимый навык")
    from apps.game.engine.state import get_investigator, save_investigator

    clear_pending(game, pending.id)
    inv = get_investigator(game, pending.player_id)
    if inv is None:
        raise ReactionError("Сыщик не найден")
    from apps.game.engine import skill_tokens

    if pending.skill_action == "lose":
        updated = skill_tokens.lose_improvement(inv, skill)
        save_investigator(game, pending.player_id, inv)
        log = [log_models.LoseImprovementLog(
            player_id=pending.player_id, skill=skill, updated=updated)]
        return ReactionResolveResult(
            pending=pending, applied=True, log=log)
    amount = int(pending.amount or 1)
    effects._apply_improve_skill(inv, skill, amount)
    save_investigator(game, pending.player_id, inv)
    log = [log_models.ImproveSkillLog(
        player_id=pending.player_id, skill=skill, amount=amount)]
    return ReactionResolveResult(
        pending=pending, applied=True, log=log)


def _resolve_condition(
    game: Game, pending: PendingChoice, *, rng=None, choice=None
) -> ReactionResolveResult:
    """Применяет выбранное игроком состояние (kind=\"condition\").

    Ожидает `choice={"condition": "<имя состояния>"}` из
    `pending.options` (допускается и `name`). Затем применяет отложенные
    шаги с `$choice.condition` — обычно `discard_condition` с
    `name="$choice.condition"` (3013 «У всего есть цена»).
    """
    chosen = Choice.model_validate(choice or {})
    raw = getattr(chosen, "condition", None)
    if raw is None:
        raw = getattr(chosen, "name", None)
    name = str(raw or "").strip()
    if not name or name not in pending.options:
        raise ReactionError("Недопустимое состояние")
    ctx = effects.EffectContext(
        player_id=pending.player_id,
        location=pending.location,
        choice=Choice(condition=name),
        rng=rng,
        source_card_id=pending.source_card_id,
        ongoing_card_id=pending.ongoing_card_id,
        adventure_card_id=pending.adventure_card_id,
    )
    clear_pending(game, pending.id)
    try:
        log = effects.apply_steps(game, pending.steps, ctx)
    except effects.EffectError as e:
        raise ReactionError(str(e))
    return ReactionResolveResult(pending=pending, applied=True, log=log)


def _resolve_omen(
    game: Game, pending: PendingChoice, *, rng=None, choice=None
) -> ReactionResolveResult:
    """Ставит жетон знамений на выбранное деление (kind="omen").

    Ожидает `choice={"omen": N}` (допускается и `index`), проверяет, что
    деление из `pending.options`, и применяет отложенные шаги с
    `$choice.omen` (обычно `set_omen` с выбранным индексом). Не повышает
    безысходность, если шаг собран с `advance_doom=False` (3011).
    """
    chosen = Choice.model_validate(choice or {})
    raw = getattr(chosen, "omen", None)
    if raw is None:
        raw = getattr(chosen, "index", None)
    try:
        index = int(raw)
    except (TypeError, ValueError):
        raise ReactionError("Недопустимое деление круга знамений")
    if str(index) not in pending.options:
        raise ReactionError("Недопустимое деление круга знамений")
    ctx = effects.EffectContext(
        player_id=pending.player_id,
        location=pending.location,
        choice=Choice(omen=index),
        rng=rng,
        source_card_id=pending.source_card_id,
        ongoing_card_id=pending.ongoing_card_id,
        adventure_card_id=pending.adventure_card_id,
    )
    clear_pending(game, pending.id)
    log: list[log_models.EffectLogEntry] = []
    if pending.steps:
        try:
            log = effects.apply_steps(game, pending.steps, ctx)
        except effects.EffectError as e:
            raise ReactionError(str(e))
    return ReactionResolveResult(pending=pending, applied=True, log=log)


def _resolve_ongoing(
    game: Game, pending: PendingChoice, *, rng=None, choice=None
) -> ReactionResolveResult:
    """Прекращает выбранную активную карту Мифа (kind="ongoing").

    Ожидает `choice={"ongoing_card_id": N}` (допускается и `card_id`),
    проверяет, что карта из `pending.options`, прекращает её
    (`ongoing.discard_ongoing`) и применяет отложенные шаги (если заданы)
    с `$choice.ongoing_card_id`.
    """
    chosen = Choice.model_validate(choice or {})
    raw = getattr(chosen, "ongoing_card_id", None)
    if raw is None:
        raw = getattr(chosen, "card_id", None)
    try:
        card_id = int(raw)
    except (TypeError, ValueError):
        raise ReactionError("Недопустимая активная карта")
    if str(card_id) not in pending.options:
        raise ReactionError("Недопустимая активная карта")
    from apps.game.engine import ongoing as ongoing_mod

    clear_pending(game, pending.id)
    removed = ongoing_mod.discard_ongoing(game, card_id=card_id)
    from apps.game.engine import effect_hooks

    effect_hooks.apply_ongoing_checks(game, rng=rng)
    log: list[log_models.EffectLogEntry] = [
        log_models.DiscardOngoingLog(
            card_id=(removed.card_id if removed is not None else card_id),
            name=(removed.name if removed is not None else ""),
            kind=(removed.kind if removed is not None else ""),
            removed=removed is not None,
        )
    ]
    if pending.steps:
        ctx = effects.EffectContext(
            player_id=pending.player_id,
            location=pending.location,
            choice=Choice(ongoing_card_id=card_id),
            rng=rng,
            source_card_id=pending.source_card_id,
            ongoing_card_id=pending.ongoing_card_id,
            adventure_card_id=pending.adventure_card_id,
        )
        try:
            log.extend(effects.apply_steps(game, pending.steps, ctx))
        except effects.EffectError as e:
            raise ReactionError(str(e))
    return ReactionResolveResult(pending=pending, applied=True, log=log)


def _resolve_grant(
    game: Game, pending: PendingChoice, apply: bool, *, rng=None
) -> ReactionResolveResult:
    """Заглушка для передачи действия (Этап 3)."""
    clear_pending(game, pending.id)
    return ReactionResolveResult(
        pending=pending, applied=apply, deferred=True)


def _sum_prevented(log: list[log_models.EffectLogEntry]) -> int:
    """Суммирует защиту (prevent_loss) по логу, включая вложенные ветки."""
    total = 0
    for entry in log:
        if entry.op == "prevent_loss":
            total += int(entry.amount or 0)
        # Вложенные ветки (check/if/check_by_successes/flip_self)
        for key in ("branch", "back_log"):
            sub = getattr(entry, key, None)
            if isinstance(sub, list):
                total += _sum_prevented(sub)
    return total


def make_loss_guard(
    game: Game,
    *,
    resume: dict[str, Any] | None = None,
) -> Any:
    """Фабрика «стража потерь» для effects._op_lose (гибрид с реакциями).

    Возвращает колбэк guard(event, amount, target_player_id) -> bool.
    Колбэк ищет реакции на событие у ВСЕХ сыщиков (реакция может быть у
    другого игрока), применимые к цели target_player_id. Если реакция
    найдена — ставит pending_choice (владелец карты отвечает, цель —
    target_player_id) и возвращает True («потеря отложена»). Иначе False.

    Цель передаётся динамически (из _op_lose), т.к. один эффект может
    бить по разным целям (for_each_investigator).

    `resume` — данные продолжения (kind="effect_loss"). Их использует
    сервис, чтобы применить остаток потери после ответа игрока.

    Одна реакция за раз: если pending уже стоит — новые потери не
    откладываются (возвращаем False), чтобы не перезаписать ожидание.
    """
    def guard(event: str, amount: int, target_player_id: int) -> bool:
        # Реакции встают в очередь (не теряем вторую при нескольких потерях).
        found = find_reactions_for_target(game, target_player_id, event)
        if not found:
            return False
        reaction = found[0]
        resume_data = dict(resume or {})
        resume_data.setdefault("kind", "effect_loss")
        resume_data["target_player_id"] = target_player_id
        resume_data["event"] = event
        build_pending(
            game,
            player_id=reaction.owner_id,
            reaction=reaction,
            event=event,
            amount=amount,
            target_player_id=target_player_id,
            resume=resume_data,
        )
        return True

    return guard


class ReactionError(Exception):
    """Ошибка разрешения реакции (преобразуется в HTTP 400)."""
