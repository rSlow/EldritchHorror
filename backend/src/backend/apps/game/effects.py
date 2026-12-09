"""Движок применения DSL-эффектов карт.

Эффект карты — это структурированный JSON (см. docs/effects.md):
    {"trigger": "on_acquire", "steps": [ {...op...}, ... ]}

Движок применяет шаги по порядку, меняя Game.state В ПАМЯТИ (без
сохранения в БД и без broadcast — это делают сервисы). Модуль чистый:
не знает про HTTP, транзакции и WebSocket.

Ключевые функции:
- apply_effect(game, effect, ctx) — применить эффект целиком;
- apply_steps(game, steps, ctx) — применить список шагов;
- validate_effect(effect) — проверить структуру (список ошибок).

Контекст (ctx) — dict с ключами: player_id, target_player_id, location,
monster_token_id, choice, rng. Строковые параметры вида "$ctx.x" или
"$choice.x" резолвятся из контекста перед применением шага.
"""

from __future__ import annotations

from typing import Any

from apps.game import combat
from apps.game.dice import roll_check
from apps.game.models import Game
from apps.game.state import effective_skill, get_investigator_state

# Известные триггеры
TRIGGERS = (
    "on_acquire",
    "on_play",
    "on_rest",
    "on_check",
    "on_combat",
    "on_encounter",
    "on_mythos",
    "passive",
    "manual",
)

# Известные операции
OPS = (
    "restore",
    "lose",
    "gain",
    "spend",
    "modify_skill",
    "gain_item",
    "discard_item",
    "gain_condition",
    "discard_condition",
    "move",
    "delay",
    "defeat",
    "check",
    "check_by_successes",
    "if",
    "damage_monster",
    "damage_monsters_in_location",
    "remove_monster",
    "spawn_monster",
    "modify_doom",
    "place_clue",
    "discard_clue",
    "for_each_investigator",
    "discard_self",
    "flip_self",
    "log",
)


class EffectError(Exception):
    """Ошибка применения эффекта (преобразуется в HTTP 400)."""


# ---------------------------------------------------------------------------
# Доступ к состоянию
# ---------------------------------------------------------------------------


def _state(game: Game) -> dict[str, Any]:
    return dict(game.state or {})


def _save_state(game: Game, state: dict[str, Any]) -> None:
    game.state = state


def _inv(game: Game, player_id: int) -> dict[str, Any]:
    inv = get_investigator_state(game, player_id)
    if inv is None:
        raise EffectError("Сыщик не найден в партии")
    return inv


def _save_inv(game: Game, player_id: int, inv: dict[str, Any]) -> None:
    state = _state(game)
    investigators = dict(state.get("investigators", {}))
    investigators[str(player_id)] = inv
    state["investigators"] = investigators
    _save_state(game, state)


def _clamp(value: int, low: int, high: int) -> int:
    return max(low, min(high, value))


# Состояния, меняющие порог успеха проверки
CONDITION_BLESSED = "Благословение"   # успех на 4, 5, 6
CONDITION_CURSED = "Проклятие"        # успех только на 6

# Взаимно заменяющие состояния (взяв одно — сбрасываешь другое)
MUTUALLY_EXCLUSIVE = {
    CONDITION_BLESSED: CONDITION_CURSED,
    CONDITION_CURSED: CONDITION_BLESSED,
}


def success_threshold(inv: dict[str, Any]) -> int:
    """Порог успеха проверки с учётом состояний сыщика.

    По умолчанию 5 (успех на 5-6). «Благословение» → 4 (успех на 4-6),
    «Проклятие» → 6 (успех только на 6). Если есть оба (не должно
    случаться из-за взаимной замены) — берём худший (6).
    """
    conditions = inv.get("inventory", {}).get("conditions", [])
    if CONDITION_CURSED in conditions:
        return 6
    if CONDITION_BLESSED in conditions:
        return 4
    return 5


# ---------------------------------------------------------------------------
# Резолв ссылок на контекст ($ctx.x, $choice.x, $self.x)
# ---------------------------------------------------------------------------


def _resolve(value: Any, ctx: dict[str, Any]) -> Any:
    """Резолвит строковые ссылки вида "$ctx.key" / "$choice.key".

    Поддерживает вложенность через точку: "$choice.location".
    Если ссылка не резолвится — возвращает None.
    """
    if not isinstance(value, str) or not value.startswith("$"):
        return value
    path = value[1:].split(".")
    root = path[0]
    if root == "ctx":
        cur: Any = ctx
    elif root == "choice":
        cur = ctx.get("choice", {})
    elif root == "self":
        cur = ctx.get("self", {})
    else:
        return None
    for key in path[1:]:
        if isinstance(cur, dict):
            cur = cur.get(key)
        else:
            return None
    return cur


def _resolve_params(params: dict[str, Any], ctx: dict[str, Any]) -> dict[str, Any]:
    return {k: _resolve(v, ctx) for k, v in params.items()}


# ---------------------------------------------------------------------------
# Цели (target)
# ---------------------------------------------------------------------------


def _target_player_id(step: dict[str, Any], ctx: dict[str, Any]) -> int:
    """Определяет player_id цели шага по полю target."""
    target = step.get("target", "self")
    if target == "self":
        pid = ctx.get("player_id")
    elif target == "other":
        pid = ctx.get("target_player_id")
    elif target == "active":
        pid = ctx.get("player_id")
    else:
        pid = target  # явный id
    if pid is None:
        raise EffectError("Не удалось определить цель эффекта")
    return int(pid)


# ---------------------------------------------------------------------------
# Применение эффекта
# ---------------------------------------------------------------------------


def _side_effect(effect: dict[str, Any], side: int) -> dict[str, Any]:
    """Возвращает эффект нужной стороны карты.

    Поддерживает два формата разметки:
    - двусторонний: {"front": {...}, "back": {...}};
    - односторонний (плоский): {"trigger": ..., "steps": [...]} — как front.
    """
    if "front" in effect or "back" in effect:
        key = "back" if side == 1 else "front"
        return effect.get(key) or {}
    # Плоский формат — только лицевая сторона
    return effect if side == 0 else {}


def apply_effect(
    game: Game,
    effect: dict[str, Any] | None,
    ctx: dict[str, Any] | None = None,
    side: int = 0,
) -> dict[str, Any]:
    """Применяет эффект карты целиком (для указанной стороны).

    side=0 — лицевая сторона, side=1 — обратная. Для двусторонних карт
    разметка хранится как {"front": {...}, "back": {...}}; для
    односторонних — плоский {"trigger","steps"} (трактуется как front).

    Возвращает {"applied": bool, "log": [...]}. Если эффект пуст/None —
    ничего не делает (applied=False).
    """
    ctx = dict(ctx or {})
    if not effect:
        return {"applied": False, "log": []}
    side_eff = _side_effect(effect, side)
    steps = side_eff.get("steps", [])
    if not steps:
        return {"applied": False, "log": []}
    log = apply_steps(game, steps, ctx)
    return {"applied": True, "log": log}


def apply_steps(
    game: Game,
    steps: list[dict[str, Any]],
    ctx: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Применяет список шагов по порядку. Возвращает лог применения."""
    ctx = dict(ctx or {})
    log: list[dict[str, Any]] = []
    for step in steps or []:
        entry = _apply_step(game, step, ctx)
        if entry is not None:
            log.append(entry)
    return log


def _apply_step(
    game: Game, step: dict[str, Any], ctx: dict[str, Any]
) -> dict[str, Any] | None:
    op = step.get("op")
    if op not in OPS:
        raise EffectError(f"Неизвестная операция эффекта: {op}")

    handler = _HANDLERS.get(op)
    if handler is None:
        raise EffectError(f"Операция не реализована: {op}")
    return handler(game, step, ctx)


# ---------------------------------------------------------------------------
# Обработчики операций
# ---------------------------------------------------------------------------


def _op_restore(game, step, ctx):
    pid = _target_player_id(step, ctx)
    inv = _inv(game, pid)
    before_h, before_s = inv["health"], inv["sanity"]
    if "health" in step:
        inv["health"] = _clamp(inv["health"] + int(step["health"]), 0, inv["max_health"])
    if "sanity" in step:
        inv["sanity"] = _clamp(inv["sanity"] + int(step["sanity"]), 0, inv["max_sanity"])
    _save_inv(game, pid, inv)
    return {
        "op": "restore",
        "player_id": pid,
        "health": inv["health"] - before_h,
        "sanity": inv["sanity"] - before_s,
    }


def _op_lose(game, step, ctx):
    pid = _target_player_id(step, ctx)
    inv = _inv(game, pid)
    if "health" in step:
        inv["health"] = max(0, inv["health"] - int(step["health"]))
    if "sanity" in step:
        inv["sanity"] = max(0, inv["sanity"] - int(step["sanity"]))
    defeated = inv["health"] <= 0 or inv["sanity"] <= 0
    if defeated:
        inv["defeated"] = True
    _save_inv(game, pid, inv)
    return {
        "op": "lose",
        "player_id": pid,
        "health": inv["health"],
        "sanity": inv["sanity"],
        "defeated": defeated,
    }


def _op_gain(game, step, ctx):
    pid = _target_player_id(step, ctx)
    inv = _inv(game, pid)
    inv_inv = inv["inventory"]
    gained = {}
    for key in ("clues", "focus", "resources"):
        if key in step:
            amount = int(step[key])
            inv_inv[key] = inv_inv.get(key, 0) + amount
            gained[key] = amount
    _save_inv(game, pid, inv)
    return {"op": "gain", "player_id": pid, "gained": gained}


def _op_spend(game, step, ctx):
    pid = _target_player_id(step, ctx)
    inv = _inv(game, pid)
    inv_inv = inv["inventory"]
    for key in ("clues", "focus", "resources"):
        if key in step:
            amount = int(step[key])
            if inv_inv.get(key, 0) < amount:
                raise EffectError(f"Недостаточно «{key}» для эффекта")
    for key in ("clues", "focus", "resources"):
        if key in step:
            inv_inv[key] -= int(step[key])
    _save_inv(game, pid, inv)
    return {"op": "spend", "player_id": pid}


def _op_modify_skill(game, step, ctx):
    pid = _target_player_id(step, ctx)
    inv = _inv(game, pid)
    skill = step["skill"]
    amount = int(step["amount"])
    mods = dict(inv.get("skill_modifiers", {}))
    mods[skill] = mods.get(skill, 0) + amount
    inv["skill_modifiers"] = mods
    _save_inv(game, pid, inv)
    return {"op": "modify_skill", "player_id": pid, "skill": skill, "amount": amount}


def _op_gain_item(game, step, ctx):
    pid = _target_player_id(step, ctx)
    inv = _inv(game, pid)
    bucket = _item_bucket(step["item_type"])
    item = {"card_id": step.get("card_id"), "name": step.get("name", "")}
    inv["inventory"].setdefault(bucket, []).append(item)
    _save_inv(game, pid, inv)
    return {"op": "gain_item", "player_id": pid, "item": item}


def _op_discard_item(game, step, ctx):
    pid = _target_player_id(step, ctx)
    inv = _inv(game, pid)
    bucket = _item_bucket(step["item_type"])
    lst = inv["inventory"].get(bucket, [])
    card_id = step.get("card_id")
    if card_id is not None:
        found = next((x for x in lst if x.get("card_id") == card_id), None)
        if found:
            lst.remove(found)
    elif lst:
        lst.pop()
    _save_inv(game, pid, inv)
    return {"op": "discard_item", "player_id": pid}


def _item_bucket(item_type: str) -> str:
    mapping = {
        "asset": "assets",
        "spell": "spells",
        "artifact": "artifacts",
        "condition": "conditions",
    }
    if item_type not in mapping:
        raise EffectError(f"Неизвестный тип предмета: {item_type}")
    return mapping[item_type]


def _op_gain_condition(game, step, ctx):
    pid = _target_player_id(step, ctx)
    inv = _inv(game, pid)
    name = step["name"]
    conds = inv["inventory"].setdefault("conditions", [])
    # Взаимная замена: Благословение и Проклятие гасят друг друга
    opposite = MUTUALLY_EXCLUSIVE.get(name)
    replaced = None
    if opposite and opposite in conds:
        conds.remove(opposite)
        replaced = opposite
    if name not in conds:
        conds.append(name)
    _save_inv(game, pid, inv)
    return {"op": "gain_condition", "player_id": pid, "name": name, "replaced": replaced}


def _op_discard_condition(game, step, ctx):
    pid = _target_player_id(step, ctx)
    inv = _inv(game, pid)
    name = step["name"]
    conds = inv["inventory"].get("conditions", [])
    if name in conds:
        conds.remove(name)
    _save_inv(game, pid, inv)
    return {"op": "discard_condition", "player_id": pid, "name": name}


def _op_move(game, step, ctx):
    pid = _target_player_id(step, ctx)
    inv = _inv(game, pid)
    to_location = _resolve(step.get("to_location"), ctx)
    if not to_location:
        raise EffectError("Не указана целевая локация для перемещения")
    old = inv.get("location", "")
    inv["location"] = to_location
    _save_inv(game, pid, inv)
    return {"op": "move", "player_id": pid, "from": old, "to": to_location}


def _op_delay(game, step, ctx):
    pid = _target_player_id(step, ctx)
    inv = _inv(game, pid)
    inv["delayed"] = True
    _save_inv(game, pid, inv)
    return {"op": "delay", "player_id": pid}


def _op_defeat(game, step, ctx):
    pid = _target_player_id(step, ctx)
    inv = _inv(game, pid)
    inv["defeated"] = True
    _save_inv(game, pid, inv)
    return {"op": "defeat", "player_id": pid}


def _op_check(game, step, ctx):
    pid = _target_player_id(step, ctx)
    inv = _inv(game, pid)
    skill = step["skill"]
    modifier = int(step.get("modifier", 0) or 0)
    rerolls = int(step.get("rerolls", 0) or 0)
    check = roll_check(
        effective_skill(inv, skill),
        modifier=modifier,
        rerolls=rerolls,
        skill=skill,
        success_min=success_threshold(inv),
        rng=ctx.get("rng"),
    )
    branch = step.get("then", []) if check.passed else step.get("else", [])
    sub_log = apply_steps(game, branch, ctx)
    return {
        "op": "check",
        "skill": skill,
        "successes": check.successes,
        "passed": check.passed,
        "branch": sub_log,
    }


def _op_check_by_successes(game, step, ctx):
    pid = _target_player_id(step, ctx)
    inv = _inv(game, pid)
    skill = step["skill"]
    modifier = int(step.get("modifier", 0) or 0)
    check = roll_check(
        effective_skill(inv, skill),
        modifier=modifier,
        skill=skill,
        success_min=success_threshold(inv),
        rng=ctx.get("rng"),
    )
    successes = check.successes
    chosen_steps: list[dict[str, Any]] = []
    for branch in step.get("branches", []):
        lo = int(branch.get("min", 0))
        hi = branch.get("max")
        if successes >= lo and (hi is None or successes <= int(hi)):
            chosen_steps = branch.get("steps", [])
            break
    sub_log = apply_steps(game, chosen_steps, ctx)
    return {
        "op": "check_by_successes",
        "skill": skill,
        "successes": successes,
        "branch": sub_log,
    }


def _op_if(game, step, ctx):
    cond = step.get("condition", {})
    ok = evaluate_condition(game, cond, ctx)
    branch = step.get("then", []) if ok else step.get("else", [])
    sub_log = apply_steps(game, branch, ctx)
    return {"op": "if", "condition_met": ok, "branch": sub_log}


def _op_damage_monster(game, step, ctx):
    token_id = _resolve(step.get("token_id"), ctx)
    if token_id is None:
        token_id = ctx.get("monster_token_id")
    if token_id is None:
        raise EffectError("Не указан монстр для урона")
    amount = int(step.get("amount", 0) or 0)
    result = combat.damage_monster(game, int(token_id), amount)
    return {"op": "damage_monster", **result}


def _op_damage_monsters_in_location(game, step, ctx):
    location = _resolve(step.get("location"), ctx) or ctx.get("location")
    amount = int(step.get("amount", 0) or 0)
    monsters = list((game.state or {}).get("monsters", []))
    hit = []
    for m in monsters:
        if m.get("location") == location:
            hit.append(m.get("token_id"))
    results = []
    for token_id in hit:
        # Монстр мог быть побеждён предыдущим уроном — проверяем наличие
        if any(x.get("token_id") == token_id for x in (game.state or {}).get("monsters", [])):
            results.append(combat.damage_monster(game, token_id, amount))
    return {"op": "damage_monsters_in_location", "location": location, "results": results}


def _op_remove_monster(game, step, ctx):
    token_id = _resolve(step.get("token_id"), ctx)
    if token_id is None:
        token_id = ctx.get("monster_token_id")
    if token_id is None:
        raise EffectError("Не указан монстр для удаления")
    result = combat.remove_monster_by_effect(game, int(token_id))
    return {"op": "remove_monster", **result}


def _op_spawn_monster(game, step, ctx):
    location = _resolve(step.get("location"), ctx) or ctx.get("location")
    count = int(step.get("count", 1) or 1)
    state = _state(game)
    monsters = list(state.get("monsters", []))
    next_id = max([m.get("token_id", 0) for m in monsters], default=0) + 1
    spawned = []
    for _ in range(count):
        monster = {
            "token_id": next_id,
            "name": step.get("name", "Монстр"),
            "location": location,
            "toughness": int(step.get("toughness", 1) or 1),
            "current_health": 0,
            "horror": step.get("horror"),
            "damage": step.get("damage"),
            "epic": bool(step.get("epic", False)),
            "is_cultist": bool(step.get("is_cultist", False)),
            "abilities": [],
        }
        monsters.append(monster)
        spawned.append(next_id)
        next_id += 1
    state["monsters"] = monsters
    _save_state(game, state)
    return {"op": "spawn_monster", "location": location, "spawned": spawned}


def _op_modify_doom(game, step, ctx):
    state = _state(game)
    amount = int(step.get("amount", 0) or 0)
    state["doom"] = int(state.get("doom", 0) or 0) + amount
    _save_state(game, state)
    return {"op": "modify_doom", "amount": amount, "doom": state["doom"]}


def _op_place_clue(game, step, ctx):
    location = _resolve(step.get("location"), ctx) or ctx.get("location")
    count = int(step.get("count", 1) or 1)
    state = _state(game)
    clues = list(state.get("clues_on_board", []))
    for _ in range(count):
        clues.append({"location": location})
    state["clues_on_board"] = clues
    _save_state(game, state)
    return {"op": "place_clue", "location": location, "count": count}


def _op_discard_clue(game, step, ctx):
    location = _resolve(step.get("location"), ctx) or ctx.get("location")
    state = _state(game)
    clues = list(state.get("clues_on_board", []))
    for i, c in enumerate(clues):
        if c.get("location") == location:
            clues.pop(i)
            break
    state["clues_on_board"] = clues
    _save_state(game, state)
    return {"op": "discard_clue", "location": location}


def _op_for_each_investigator(game, step, ctx):
    state = _state(game)
    results = []
    for pid_str in list(state.get("investigators", {}).keys()):
        sub_ctx = dict(ctx)
        sub_ctx["player_id"] = int(pid_str)
        sub_log = apply_steps(game, step.get("steps", []), sub_ctx)
        results.append({"player_id": int(pid_str), "log": sub_log})
    return {"op": "for_each_investigator", "results": results}


def _op_discard_self(game, step, ctx):
    # Сброс карты-источника: помечаем в контексте (реальная чистка колоды —
    # в сервисе/фазе, где известна карта). Здесь — только отметка.
    return {"op": "discard_self"}


def _op_flip_self(game, step, ctx):
    """Переворачивает карту-источник (лицо <-> оборот) в инвентаре сыщика.

    Карта-источник определяется по ctx["source_card_id"] и ctx["player_id"].
    Если карта не найдена в инвентаре — просто фиксируем в логе (карта
    могла быть разыграна «из руки» без хранения).
    """
    pid = ctx.get("player_id")
    card_id = ctx.get("source_card_id")
    if pid is None or card_id is None:
        return {"op": "flip_self", "flipped": False}
    inv = _inv(game, int(pid))
    for bucket in ("assets", "spells", "artifacts", "conditions"):
        for item in inv["inventory"].get(bucket, []):
            if item.get("card_id") == card_id:
                item["side"] = 1 - int(item.get("side", 0))
                _save_inv(game, int(pid), inv)
                return {"op": "flip_self", "flipped": True, "side": item["side"]}
    return {"op": "flip_self", "flipped": False}


def _op_log(game, step, ctx):
    return {"op": "log", "message": step.get("message", "")}


_HANDLERS = {
    "restore": _op_restore,
    "lose": _op_lose,
    "gain": _op_gain,
    "spend": _op_spend,
    "modify_skill": _op_modify_skill,
    "gain_item": _op_gain_item,
    "discard_item": _op_discard_item,
    "gain_condition": _op_gain_condition,
    "discard_condition": _op_discard_condition,
    "move": _op_move,
    "delay": _op_delay,
    "defeat": _op_defeat,
    "check": _op_check,
    "check_by_successes": _op_check_by_successes,
    "if": _op_if,
    "damage_monster": _op_damage_monster,
    "damage_monsters_in_location": _op_damage_monsters_in_location,
    "remove_monster": _op_remove_monster,
    "spawn_monster": _op_spawn_monster,
    "modify_doom": _op_modify_doom,
    "place_clue": _op_place_clue,
    "discard_clue": _op_discard_clue,
    "for_each_investigator": _op_for_each_investigator,
    "discard_self": _op_discard_self,
    "flip_self": _op_flip_self,
    "log": _op_log,
}


# ---------------------------------------------------------------------------
# Условия
# ---------------------------------------------------------------------------


def evaluate_condition(
    game: Game, condition: dict[str, Any], ctx: dict[str, Any]
) -> bool:
    """Проверяет условие (для op=if и фильтров)."""
    if not condition:
        return True
    ctype = condition.get("type")

    if ctype == "all":
        return all(evaluate_condition(game, c, ctx) for c in condition.get("of", []))
    if ctype == "any":
        return any(evaluate_condition(game, c, ctx) for c in condition.get("of", []))
    if ctype == "not":
        return not evaluate_condition(game, condition.get("of", {}), ctx)

    pid = _target_player_id(condition, ctx)
    inv = _inv(game, pid)

    if ctype == "has_condition":
        return condition["name"] in inv["inventory"].get("conditions", [])
    if ctype == "has_item":
        bucket = _item_bucket(condition["item_type"])
        card_id = condition.get("card_id")
        items = inv["inventory"].get(bucket, [])
        if card_id is None:
            return bool(items)
        return any(x.get("card_id") == card_id for x in items)
    if ctype == "clues_at_least":
        return inv["inventory"].get("clues", 0) >= int(condition["amount"])
    if ctype == "in_location":
        return inv.get("location") == condition["location"]
    if ctype == "health_below":
        return inv["health"] < int(condition["amount"])
    if ctype == "sanity_below":
        return inv["sanity"] < int(condition["amount"])

    raise EffectError(f"Неизвестное условие: {ctype}")


# ---------------------------------------------------------------------------
# Валидация
# ---------------------------------------------------------------------------


def validate_effect(effect: dict[str, Any] | None) -> list[str]:
    """Проверяет структуру эффекта. Возвращает список ошибок (пусто — ок)."""
    errors: list[str] = []
    if effect is None:
        return errors
    if not isinstance(effect, dict):
        return ["Эффект должен быть объектом"]

    # Двусторонний формат: {"front": {...}, "back": {...}}
    if "front" in effect or "back" in effect:
        for side_key in ("front", "back"):
            side_eff = effect.get(side_key)
            if side_eff is None:
                continue
            if not isinstance(side_eff, dict):
                errors.append(f"{side_key}: должен быть объектом")
                continue
            _validate_single_effect(side_eff, errors, prefix=f"{side_key}.")
        return errors

    # Плоский формат (односторонняя карта)
    _validate_single_effect(effect, errors)
    return errors


def _validate_single_effect(
    effect: dict[str, Any], errors: list[str], prefix: str = ""
) -> None:
    trigger = effect.get("trigger")
    if trigger is not None and trigger not in TRIGGERS:
        errors.append(f"{prefix}Неизвестный триггер: {trigger}")

    steps = effect.get("steps")
    if steps is None:
        errors.append(f"{prefix}У эффекта нет поля steps")
        return
    if not isinstance(steps, list):
        errors.append(f"{prefix}steps должен быть списком")
        return

    _validate_steps(steps, errors)


def _validate_steps(steps: list[Any], errors: list[str]) -> None:
    for i, step in enumerate(steps):
        if not isinstance(step, dict):
            errors.append(f"Шаг {i}: должен быть объектом")
            continue
        op = step.get("op")
        if op not in OPS:
            errors.append(f"Шаг {i}: неизвестная операция {op}")
            continue
        # Рекурсивно проверяем вложенные ветки
        for key in ("then", "else"):
            if key in step and isinstance(step[key], list):
                _validate_steps(step[key], errors)
        if op == "for_each_investigator" and isinstance(step.get("steps"), list):
            _validate_steps(step["steps"], errors)
        if op == "check_by_successes":
            for branch in step.get("branches", []):
                if isinstance(branch.get("steps"), list):
                    _validate_steps(branch["steps"], errors)
