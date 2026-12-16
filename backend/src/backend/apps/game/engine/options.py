"""Опции игрока «можете» и pre-flight подтверждения (вариант C).

Проблема: способностей «можете …» много, и решать должен игрок, а не
сервер. Для событий, которые уже случились (Жаклин/Дженни), используется
`pending_choice(kind="optional")`. Для решений ПЕРЕД проверкой/оплатой
(Лола: «можете бросить доп. кубик»; Норман: «можете потратить рассудок
вместо улики») здесь реализован общий слой опций:

1. Перед выполнением действия/боя/контакта собираются доступные опции
   (`collect_options`) от провайдеров (пассивки сыщиков в локации и т.п.).
2. Если опции есть, создаются `pending_choice(kind="confirm")` владельцам
   опций (чей это выбор), а намерение игрока сохраняется в
   `GameState.pending_intent`.
3. Игроки отвечают `/reaction` с `choice={"selected": [id, ...]}`.
4. Когда все confirm-pending разрешены, сервис выполняет намерение с
   выбранными `use_options` (id опций). Хуки проверок/оплаты учитывают
   только выбранные опции и отмечают «раз в раунд» при применении.

Новые «можете»-способности добавляются провайдерами/опциями, а не
отдельными булевыми полями в API.

Позже этот же реестр можно дополнить полноценными continuations (пауза
перед каждым отдельным броском) без переделки разметки.
"""

from __future__ import annotations

from typing import Any

from apps.game.engine.state_models import (
    GameState,
    PendingChoice,
    PendingIntent,
    PendingOption,
)
from apps.game.models import Game


def option_id(owner_id: int, op: str) -> str:
    """Стабильный id опции пассивки: `passive:<owner_id>:<op>`."""
    return f"passive:{int(owner_id)}:{op}"


def _state(game: Game) -> GameState:
    from apps.game.engine.state import load_game_state

    return load_game_state(game)


def _save_state(game: Game, state: GameState) -> None:
    from apps.game.engine.state import save_game_state

    save_game_state(game, state)


# ---------------------------------------------------------------------------
# Провайдеры опций
# ---------------------------------------------------------------------------


def _actor_name(game: Game, player_id: int) -> str:
    inv = _state(game).investigators.get(int(player_id))
    if inv is not None and inv.name:
        return inv.name
    return f"Сыщик {int(player_id)}"


def _collect_check_bonus(
    game: Game, actor_id: int, *, combat: bool = False
) -> list[PendingOption]:
    """Опции «доп. кубик раз в раунд» от пассивок сыщиков в локации актора.

    Например, Лола: `bonus_dice` с `once_per_round` — предлагается
    владельцу пассивки; сработает только если он выберет опцию.
    """
    from apps.game.engine import effects, effect_hooks

    state = _state(game)
    actor = state.investigators.get(int(actor_id))
    if actor is None:
        return []
    out: list[PendingOption] = []
    for owner_id, owner in state.investigators.items():
        if owner.location_id != actor.location_id or owner.defeated:
            continue
        oid = int(owner_id)
        if effects.passive_was_used(game, oid, "bonus_dice"):
            continue
        for entry in effect_hooks.investigator_passive_entries(game, oid):
            if entry.op != "bonus_dice":
                continue
            if not getattr(entry, "once_per_round", False):
                continue
            if entry.scope == "combat" and not combat:
                continue
            amount = int(entry.amount or 0)
            name = owner.name or f"Сыщик {oid}"
            if entry.skill:
                label = (
                    f"{name}: +{amount} кубик(а) на проверку «{entry.skill}»"
                )
            else:
                label = f"{name}: +{amount} кубик(а) на любую проверку"
            out.append(PendingOption(
                id=option_id(oid, "bonus_dice"),
                owner_id=oid,
                kind="check_bonus",
                label=label,
                description="Раз в раунд",
                data={
                    "amount": amount,
                    "skill": entry.skill,
                    "scope": entry.scope,
                },
            ))
    return out


def _collect_clue_to_sanity(
    game: Game, actor_id: int
) -> list[PendingOption]:
    """Опция «1 рассудок вместо 1 улики» (Норман, раз в раунд).

    Пассивка действует только на траты самого владельца, поэтому опция
    предлагается только актору.
    """
    from apps.game.engine import effects, effect_hooks

    oid = int(actor_id)
    if effects.passive_was_used(game, oid, "clue_to_sanity"):
        return []
    entries = effect_hooks.investigator_passive_entries(game, oid)
    if not any(entry.op == "clue_to_sanity" for entry in entries):
        return []
    name = _actor_name(game, oid)
    return [PendingOption(
        id=option_id(oid, "clue_to_sanity"),
        owner_id=oid,
        kind="clue_to_sanity",
        label=f"{name}: 1 рассудок вместо 1 улики",
        description="Раз в раунд, если не хватает улики",
    )]


def _condition_in_deck(state: GameState, code: str) -> bool:
    """Есть ли в колоде состояний карта с кодом типа `code`."""
    from apps.game.models import Card

    deck = state.condition_deck
    if deck is None:
        return False
    for card_id in list(deck.cards) + list(deck.discard):
        card = Card.objects.filter(id=card_id).first()
        if card is None:
            continue
        meta = (card.data or {}).get("meta", {}) or {}
        if str(meta.get("code") or "") == code:
            return True
    return False


def _collect_acquire_successes(
    game: Game, actor_id: int
) -> list[PendingOption]:
    """Опции «взять состояние ради успехов при приобретении активов».

    Пассивка активной карты Мифа `acquire_successes` (3095 «Коррумпированный
    бизнес»: «Когда сыщик приобретает активы, он может взять состояние
    «Договор», чтобы немедленно добавить 4 успеха к результату своей
    проверки»). Предлагается, если у сыщика ещё нет такого состояния и оно
    есть в колоде состояний; ответ — `/reaction` с `choice={"selected":
    [id]}` (как остальные pre-flight опции), id —
    `passive:ongoing:<card_id>:acquire_successes`.
    """
    from apps.game.engine import effect_hooks
    from apps.game.engine.state import has_condition_code

    state = _state(game)
    actor = state.investigators.get(int(actor_id))
    if actor is None:
        return []
    out: list[PendingOption] = []
    for card_id, step in effect_hooks.ongoing_passive_steps(
            game, "acquire_successes"):
        code = str(getattr(step, "code", None) or "pact")
        if has_condition_code(game, int(actor_id), code):
            continue
        if not _condition_in_deck(state, code):
            continue
        successes = int(getattr(step, "successes", 0) or 0)
        label = str(getattr(step, "prompt", "") or (
            f"Взять состояние ради +{successes} успехов при приобретении"))
        out.append(PendingOption(
            id=f"passive:ongoing:{int(card_id)}:acquire_successes",
            owner_id=int(actor_id),
            kind="acquire_successes",
            label=label,
            description=f"+{successes} успехов к проверке Общения",
            data={
                "code": code,
                "successes": successes,
                "card_id": int(card_id),
            },
        ))
    return out


def _action_needs(intent: PendingIntent) -> tuple[str, ...]:
    """Какие опции могут понадобиться действию (из его payload)."""
    action = intent.action or ""
    payload = intent.payload or {}
    if action == "acquire":
        return ("check_bonus", "acquire_successes")
    if action == "rest":
        if payload.get("enter_dreamlands"):
            if payload.get("spend_clue"):
                return ("clue_to_sanity",)
            return ("check_bonus",)
        return ()
    if action == "special":
        return ("check_bonus", "clue_to_sanity")
    return ()


def collect_options(
    game: Game, actor_id: int, intent: PendingIntent
) -> list[PendingOption]:
    """Собирает доступные опции «можете» для отложенного намерения."""
    if intent.kind == "action":
        needs = _action_needs(intent)
        combat = False
    elif intent.kind == "fight":
        needs = ("check_bonus",)
        combat = True
    elif intent.kind == "encounter":
        needs = ("check_bonus", "clue_to_sanity")
        combat = False
    else:
        return []
    options: list[PendingOption] = []
    if "check_bonus" in needs:
        options.extend(
            _collect_check_bonus(game, actor_id, combat=combat))
    if "clue_to_sanity" in needs:
        options.extend(_collect_clue_to_sanity(game, actor_id))
    if "acquire_successes" in needs:
        options.extend(_collect_acquire_successes(game, actor_id))
    return options


# ---------------------------------------------------------------------------
# Pre-flight подтверждения
# ---------------------------------------------------------------------------


def begin_intent(
    game: Game, intent: PendingIntent
) -> list[PendingChoice]:
    """Начинает pre-flight: создаёт confirm-pending владельцам опций.

    Возвращает созданные pending (пусто — опций нет, можно выполнять
    намерение сразу). Намерение сохраняется в `GameState.pending_intent`
    с id созданных pending; когда игроки ответят на все, сервис выполнит
    намерение с выбранными опциями.
    """
    from apps.game.engine import reactions

    state = _state(game)
    if state.pending_intent is not None:
        # Предыдущее намерение ещё ждёт ответов — не смешиваем.
        return []
    options = collect_options(game, intent.actor_id, intent)
    if not options:
        return []
    by_owner: dict[int, list[PendingOption]] = {}
    for option in options:
        if option.owner_id not in state.investigators:
            continue
        by_owner.setdefault(int(option.owner_id), []).append(option)
    if not by_owner:
        return []
    pendings: list[PendingChoice] = []
    for owner_id, choices in by_owner.items():
        pending = reactions.build_confirm_pending(
            game, player_id=owner_id, choices=choices,
            prompt="Использовать способности «можете»?",
        )
        pendings.append(pending)
    intent.pending_ids = [p.id for p in pendings]
    state = _state(game)
    state.pending_intent = intent
    _save_state(game, state)
    return pendings


def record_selected(
    game: Game, pending_id: str, selected: list[str]
) -> None:
    """Запоминает выбранные опции confirm-pending и убирает его из ожидания."""
    state = _state(game)
    intent = state.pending_intent
    if intent is None:
        return
    for oid in selected:
        if oid not in intent.selected:
            intent.selected.append(oid)
    intent.pending_ids = [
        pid for pid in intent.pending_ids if pid != pending_id
    ]
    state.pending_intent = intent
    _save_state(game, state)


def take_ready_intent(game: Game) -> PendingIntent | None:
    """Возвращает намерение, если все confirm-pending уже разрешены.

    Намерение извлекается из state (сбрасывается) — его выполнит сервис.
    """
    state = _state(game)
    intent = state.pending_intent
    if intent is None or intent.pending_ids:
        return None
    state.pending_intent = None
    _save_state(game, state)
    return intent


def pending_response(game: Game) -> dict[str, Any]:
    """Ответ сервиса, когда выполнение отложено до pre-flight выбора."""
    from apps.game.engine import reactions

    queue = reactions.get_pending_queue(game)
    head = queue[0] if queue else None
    return {
        "awaiting_choices": True,
        "pending": head.model_dump(by_alias=True) if head else None,
        "pending_choices": [
            pending.model_dump(by_alias=True) for pending in queue
        ],
    }
