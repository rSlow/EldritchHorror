"""Реактивные триггеры (on_event) — «когда X, вы можете Y».

Отличие от обычных триггеров (on_play/on_rest/...): реакция срабатывает
НЕ по действию игрока, а в ответ на событие (например, «когда вы или
другой сыщик теряет здоровье, можете пройти проверку Знания и защитить
его»). Слово «можете» → игрок решает, применять ли реакцию.

Этап 1: реакции поддерживаются только в БОЮ (потеря здоровья/рассудка
от ужаса/ущерба монстра). Механика — «отложенное событие» (pending
reaction): сервер НЕ применяет потерю сразу, а кладёт в
state["pending_reaction"] описание и ждёт ответа игрока отдельным
запросом. Это не блокирует процесс (всё синхронно), но требует, чтобы
бой умел «приостановиться» и «продолжиться» после ответа.

Структура pending_reaction (state["pending_reaction"]):
    {
        "id": "<uuid>",
        "player_id": 1,          # владелец карты-реакции (кто отвечает)
        "card_id": 604,          # карта-реакция
        "side": 0,
        "event": "health_lost",  # тип события
        "amount": 2,             # сколько под угрозой
        "target_player_id": 1,   # кто теряет (может быть другой)
        "monster_token_id": 7,   # контекст боя
        "resume": {...}          # данные для продолжения боя
    }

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
ctx["prevented"]); итоговая потеря = amount - prevented.
"""

from __future__ import annotations

import uuid
from typing import Any

from apps.game import effects
from apps.game.models import Card, Game
from apps.game.state import get_investigator_state

# Типы событий
EVENT_HEALTH_LOST = "health_lost"
EVENT_SANITY_LOST = "sanity_lost"

INVENTORY_BUCKETS = ("assets", "spells", "artifacts", "conditions")


def _trigger_of(effect: dict[str, Any] | None, side: int) -> str | None:
    if not effect:
        return None
    return effects._side_effect(effect, side).get("trigger")


def _event_of(effect: dict[str, Any] | None, side: int) -> str | None:
    if not effect:
        return None
    return effects._side_effect(effect, side).get("event")


def _targets_of(effect: dict[str, Any] | None, side: int) -> str:
    """Кого может защищать реакция: "self" | "other" | "any" (по умолч. any)."""
    if not effect:
        return "any"
    return effects._side_effect(effect, side).get("targets", "any")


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
) -> list[dict[str, Any]]:
    """Находит карты-реакции в инвентаре сыщика на данное событие.

    `target_player_id` — кто теряет (цель). Если задан, учитывается поле
    `targets` реакции: "self" (только владелец), "other" (только другой),
    "any" (любой, по умолчанию). Если не задан — цель считается равной
    владельцу карты (обратная совместимость с боем).

    Возвращает список {"card_id", "side", "optional", "owner_id"}.
    """
    if target_player_id is None:
        target_player_id = player_id
    inv = get_investigator_state(game, player_id)
    if inv is None:
        return []
    found: list[dict[str, Any]] = []
    inventory = inv.get("inventory", {})
    for bucket in INVENTORY_BUCKETS:
        for item in inventory.get(bucket, []):
            card_id = item.get("card_id")
            if card_id is None:
                continue
            card = Card.objects.filter(id=card_id).first()
            if not card or not card.effect:
                continue
            side = int(item.get("side", 0) or 0)
            if _trigger_of(card.effect, side) != "on_event":
                continue
            if _event_of(card.effect, side) != event:
                continue
            if not _applies_to(_targets_of(card.effect, side),
                                player_id, target_player_id):
                continue
            side_eff = effects._side_effect(card.effect, side)
            found.append({
                "card_id": card_id,
                "side": side,
                "optional": bool(side_eff.get("optional", True)),
                "owner_id": player_id,
            })
    return found


def find_reactions_for_target(
    game: Game, target_player_id: int, event: str
) -> list[dict[str, Any]]:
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
    result: list[dict[str, Any]] = []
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
    reaction: dict[str, Any],
    event: str,
    amount: int,
    target_player_id: int,
    monster_token_id: int | None = None,
    resume: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Создаёт и сохраняет pending_choice (kind="reaction"). Возвращает его."""
    pending = {
        "id": uuid.uuid4().hex,
        "kind": "reaction",
        "player_id": player_id,
        "card_id": reaction["card_id"],
        "side": reaction["side"],
        "event": event,
        "amount": int(amount),
        "target_player_id": target_player_id,
        "monster_token_id": monster_token_id,
        "resume": resume or {},
    }
    _store_pending(game, pending)
    return pending


def build_optional_pending(
    game: Game,
    *,
    player_id: int,
    steps: list[dict[str, Any]],
    cost: dict[str, Any] | None = None,
    prompt: str = "",
    resume: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Создаёт pending_choice (kind="optional") для шага «можете …».

    Игрок отвечает apply=True/False. При согласии применяются `steps`
    (с предварительной оплатой `cost`), при отказе — ничего.
    """
    pending = {
        "id": uuid.uuid4().hex,
        "kind": "optional",
        "player_id": player_id,
        "steps": list(steps or []),
        "cost": dict(cost or {}),
        "prompt": prompt,
        "resume": resume or {},
    }
    _store_pending(game, pending)
    return pending


def _store_pending(game: Game, pending: dict[str, Any]) -> None:
    state = dict(game.state or {})
    state["pending_choice"] = pending
    # Обратная совместимость: старый ключ тоже указывает на тот же объект
    state["pending_reaction"] = pending
    game.state = state


def get_pending(game: Game) -> dict[str, Any] | None:
    """Текущий ожидающий выбор (reaction/optional/grant)."""
    state = game.state or {}
    return state.get("pending_choice") or state.get("pending_reaction")


def clear_pending(game: Game) -> None:
    state = dict(game.state or {})
    state.pop("pending_choice", None)
    state.pop("pending_reaction", None)
    game.state = state


def resolve(
    game: Game,
    player_id: int,
    reaction_id: str,
    apply: bool,
    *,
    rng=None,
) -> dict[str, Any]:
    """Разрешает ожидающий выбор (reaction/optional/grant).

    Диспетчеризует по pending["kind"]:
    - "reaction" — применить/отказаться от реакции (защита от потери);
    - "optional" — согласиться/отказаться от необязательного шага;
    - "grant"    — (Этап 3) передача действия.

    Возвращает {"pending": <был>, "applied": bool, "prevented": int,
    "remaining": int, "log": [...]}. remaining — сколько потери осталось
    применить после реакции (для kind="reaction").
    """
    pending = get_pending(game)
    if not pending:
        raise ReactionError("Нет ожидающего выбора")
    if pending["id"] != reaction_id:
        raise ReactionError("Неверный идентификатор выбора")
    if pending["player_id"] != player_id:
        raise ReactionError("Выбор может разрешить только его владелец")

    kind = pending.get("kind", "reaction")
    if kind == "optional":
        return _resolve_optional(game, pending, apply, rng=rng)
    if kind == "grant":
        return _resolve_grant(game, pending, apply, rng=rng)
    return _resolve_reaction(game, pending, apply, rng=rng)


def _resolve_reaction(
    game: Game, pending: dict[str, Any], apply: bool, *, rng=None
) -> dict[str, Any]:
    """Разрешает реакцию (защита от потери)."""
    player_id = pending["player_id"]
    amount = int(pending["amount"])
    prevented = 0
    log: list[dict[str, Any]] = []

    if apply:
        card = Card.objects.filter(id=pending["card_id"]).first()
        if card and card.effect:
            ctx: dict[str, Any] = {
                "player_id": player_id,
                "source_card_id": card.id,
                "target_player_id": pending["target_player_id"],
                "prevented": 0,
            }
            if pending.get("monster_token_id") is not None:
                ctx["monster_token_id"] = pending["monster_token_id"]
            if rng is not None:
                ctx["rng"] = rng
            try:
                result = effects.apply_effect(
                    game, card.effect, ctx, side=pending["side"])
                log = result["log"]
            except effects.EffectError as e:
                raise ReactionError(str(e))
            # apply_effect копирует ctx, поэтому prevented берём из лога
            # (сумма шагов prevent_loss), а не из ctx.
            prevented = _sum_prevented(log)

    clear_pending(game)
    remaining = max(0, amount - prevented)
    return {
        "pending": pending,
        "applied": apply,
        "prevented": prevented,
        "remaining": remaining,
        "log": log,
    }


def _resolve_optional(
    game: Game, pending: dict[str, Any], apply: bool, *, rng=None
) -> dict[str, Any]:
    """Разрешает необязательный шаг: при согласии оплатить цену и применить."""
    player_id = pending["player_id"]
    log: list[dict[str, Any]] = []
    paid = False

    if apply:
        cost = pending.get("cost") or {}
        inv = get_investigator_state(game, player_id)
        if inv is None:
            raise ReactionError("Сыщик не найден")
        inv_inv = inv.get("inventory", {})
        # Проверяем и списываем цену
        for key in ("clues", "focus", "resources"):
            if key in cost and inv_inv.get(key, 0) < int(cost[key]):
                raise ReactionError(f"Недостаточно «{key}» для оплаты")
        for key in ("clues", "focus", "resources"):
            if key in cost:
                inv_inv[key] -= int(cost[key])
        paid = bool(cost)
        # Сохраняем инвентарь
        state = dict(game.state or {})
        investigators = dict(state.get("investigators", {}))
        investigators[str(player_id)] = inv
        state["investigators"] = investigators
        game.state = state

        ctx: dict[str, Any] = {"player_id": player_id}
        if rng is not None:
            ctx["rng"] = rng
        try:
            log = effects.apply_steps(game, pending.get("steps", []), ctx)
        except effects.EffectError as e:
            raise ReactionError(str(e))

    clear_pending(game)
    return {
        "pending": pending,
        "applied": apply,
        "paid": paid,
        "log": log,
    }


def _resolve_grant(
    game: Game, pending: dict[str, Any], apply: bool, *, rng=None
) -> dict[str, Any]:
    """Заглушка для передачи действия (Этап 3)."""
    clear_pending(game)
    return {"pending": pending, "applied": apply, "log": [],
            "deferred": True}


def _sum_prevented(log: list[dict[str, Any]]) -> int:
    """Суммирует защиту (prevent_loss) по логу, включая вложенные ветки."""
    total = 0
    for entry in log:
        if not isinstance(entry, dict):
            continue
        if entry.get("op") == "prevent_loss":
            total += int(entry.get("amount", 0) or 0)
        # Вложенные ветки (check/if/check_by_successes)
        for key in ("branch", "back_log"):
            sub = entry.get(key)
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
    найдена — ставит pending_reaction (владелец карты отвечает, цель —
    target_player_id) и возвращает True («потеря отложена»). Иначе False.

    Цель передаётся динамически (из _op_lose), т.к. один эффект может
    бить по разным целям (for_each_investigator).

    `resume` — данные продолжения (kind="effect_loss"). Их использует
    сервис, чтобы применить остаток потери после ответа игрока.

    Одна реакция за раз: если pending уже стоит — новые потери не
    откладываются (возвращаем False), чтобы не перезаписать ожидание.
    """
    def guard(event: str, amount: int, target_player_id: int) -> bool:
        if get_pending(game) is not None:
            # Уже ждём ответа на другую реакцию — не перезаписываем.
            return False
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
            player_id=reaction["owner_id"],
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
