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

Контекст (ctx) — типизированная модель `EffectContext` (см. ниже); для
обратной совместимости функции принимают и обычный dict — он валидируется
в модель через `EffectContext.from_any()`. Строковые параметры вида
"$ctx.x" или "$choice.x" резолвятся из контекста перед применением шага.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, field_validator

from apps.game import combat
from apps.game.dice import roll_check
from apps.game.models import Card, Game
from apps.game.state import effective_skill, load_game_state, save_game_state
from apps.game.state_models import CardItem, ClueOnBoard, GameState, InvestigatorState, Monster
from apps.game.triggers import EffectTrigger

# Известные триггеры (строковые значения — для валидации DSL и совместимости
# с данными карт; единый источник — enum EffectTrigger, см. triggers.py).
TRIGGERS = tuple(t.value for t in EffectTrigger)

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
    "heal_monster",
    "move_monster",
    "nearest_location",
    "open_gate",
    "start_combat",
    "modify_doom",
    "place_clue",
    "discard_clue",
    "for_each_investigator",
    "discard_self",
    "flip_self",
    "prevent_loss",
    "roll_die",
    "optional",
    "grant_action",
    "log",
)


class EffectError(Exception):
    """Ошибка применения эффекта (преобразуется в HTTP 400)."""


class EffectContext(BaseModel):
    """Типизированный контекст применения эффекта (вместо dict[str, Any]).

    Раньше «плавающий» словарь контекста гулял между `effects`,
    `effect_hooks`, `actions`, `combat`, `reactions` без контракта:
    опечатка в ключе (`"monster_token"` vs `"monster_token_id"`) ловилась
    только в рантайме. Теперь известные ключи объявлены полями модели.

    Контекст живёт ТОЛЬКО в памяти (в `Game.state` не пишется), поэтому
    может содержать несериализуемые объекты (`rng`, `loss_guard`).

    `extra="allow"` — для динамических ключей разметки: `nearest_location`
    кладёт результат в поле с именем из `store_as` (по умолчанию
    `nearest_location`, но разметка/тесты могут задать любое).

    Обратная совместимость: движок принимает и обычный dict —
    `EffectContext.from_any()` валидирует его в модель.
    """

    model_config = ConfigDict(extra="allow")

    player_id: int | None = None
    target_player_id: int | None = None
    source_card_id: int | None = None
    monster_token_id: int | None = None
    location: str = ""
    zone: str | None = None
    choice: dict[str, Any] | None = None
    rng: Any = None
    successes: int | None = None
    prevented: int = 0
    loss_guard: Any = None
    resume: dict[str, Any] | None = None
    die: int | None = None
    mythos_kind: str | None = None
    # Ключ разметки "$self.x" (не путать с первым аргументом методов).
    self: dict[str, Any] | None = None

    @field_validator("location", mode="before")
    @classmethod
    def _coerce_location(cls, v: Any) -> str:
        """None → "" (контекст может прийти без локации)."""
        return "" if v is None else str(v)

    @classmethod
    def from_any(
        cls, ctx: EffectContext | dict[str, Any] | None
    ) -> EffectContext:
        """Приводит ctx к модели: dict → валидация, модель → копия.

        Копия нужна по той же причине, что раньше `dict(ctx)`: мутации
        вложенных шагов (`successes`, `prevented`) не должны протекать
        в родительский контекст.
        """
        if isinstance(ctx, cls):
            return ctx.model_copy()
        return cls.model_validate(dict(ctx or {}))


# ---------------------------------------------------------------------------
# Доступ к состоянию
# ---------------------------------------------------------------------------


def _state(game: Game) -> GameState:
    """Состояние партии как модель GameState (единая точка чтения)."""
    return load_game_state(game)


def _save_state(game: Game, state: GameState) -> None:
    """Сохраняет GameState обратно в Game.state (единая точка записи)."""
    save_game_state(game, state)


def _inv(game: Game, player_id: int) -> InvestigatorState:
    """Состояние сыщика как модель InvestigatorState."""
    from apps.game.state import get_investigator

    inv = get_investigator(game, player_id)
    if inv is None:
        raise EffectError("Сыщик не найден в партии")
    return inv


def _save_inv(game: Game, player_id: int, inv: InvestigatorState) -> None:
    """Сохраняет модель InvestigatorState в Game.state."""
    from apps.game.state import save_investigator

    save_investigator(game, player_id, inv)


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
    if hasattr(inv, "inventory"):
        names = inv.inventory.condition_names()
    else:
        raw = inv.get("inventory", {}).get("conditions", [])
        names = [c.get("name") if isinstance(c, dict) else c for c in raw]
    if CONDITION_CURSED in names:
        return 6
    if CONDITION_BLESSED in names:
        return 4
    return 5


# ---------------------------------------------------------------------------
# Резолв ссылок на контекст ($ctx.x, $choice.x, $self.x)
# ---------------------------------------------------------------------------


def _resolve(value: Any, ctx: EffectContext) -> Any:
    """Резолвит строковые ссылки вида "$ctx.key" / "$choice.key".

    Поддерживает вложенность через точку: "$choice.location".
    `$ctx.x` читает поле модели (известное или динамическое extra-поле),
    `$choice.x` / `$self.x` — вложенные dict из контекста.
    Если ссылка не резолвится — возвращает None.
    """
    if not isinstance(value, str) or not value.startswith("$"):
        return value
    path = value[1:].split(".")
    root = path[0]
    if root == "ctx":
        cur: Any = ctx
    elif root == "choice":
        cur = ctx.choice or {}
    elif root == "self":
        cur = ctx.self or {}
    else:
        return None
    for key in path[1:]:
        if isinstance(cur, EffectContext):
            cur = getattr(cur, key, None)
        elif isinstance(cur, dict):
            cur = cur.get(key)
        else:
            return None
    return cur


def _resolve_params(
    params: dict[str, Any], ctx: EffectContext
) -> dict[str, Any]:
    return {k: _resolve(v, ctx) for k, v in params.items()}


# ---------------------------------------------------------------------------
# Цели (target)
# ---------------------------------------------------------------------------


def _target_player_id(step: dict[str, Any], ctx: EffectContext) -> int:
    """Определяет player_id цели шага по полю target."""
    target = step.get("target", "self")
    if target == "self":
        pid = ctx.player_id
    elif target == "other":
        pid = ctx.target_player_id
    elif target == "active":
        pid = ctx.player_id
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
    ctx: EffectContext | dict[str, Any] | None = None,
    side: int = 0,
) -> dict[str, Any]:
    """Применяет эффект карты целиком (для указанной стороны).

    side=0 — лицевая сторона, side=1 — обратная. Для двусторонних карт
    разметка хранится как {"front": {...}, "back": {...}}; для
    односторонних — плоский {"trigger","steps"} (трактуется как front).

    `ctx` — EffectContext или обычный dict (совместимость); внутри
    приводится к модели.

    Возвращает {"applied": bool, "log": [...]}. Если эффект пуст/None —
    ничего не делает (applied=False).
    """
    ctx = EffectContext.from_any(ctx)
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
    ctx: EffectContext | dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Применяет список шагов по порядку. Возвращает лог применения."""
    ctx = EffectContext.from_any(ctx)
    log: list[dict[str, Any]] = []
    for step in steps or []:
        entry = _apply_step(game, step, ctx)
        if entry is not None:
            log.append(entry)
    return log


def _apply_step(
    game: Game, step: dict[str, Any], ctx: EffectContext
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
    before_h, before_s = inv.health, inv.sanity
    if "health" in step:
        inv.health = _clamp(inv.health + int(step["health"]), 0, inv.max_health)
    if "sanity" in step:
        inv.sanity = _clamp(inv.sanity + int(step["sanity"]), 0, inv.max_sanity)
    _save_inv(game, pid, inv)
    return {
        "op": "restore",
        "player_id": pid,
        "health": inv.health - before_h,
        "sanity": inv.sanity - before_s,
    }


def _op_lose(game, step, ctx):
    """Потеря здоровья/рассудка.

    Гибрид с реакциями: перед применением потери вызывается «страж»
    ctx.loss_guard (если задан). Страж — колбэк guard(event, amount),
    который проверяет, есть ли у КОГО-ЛИБО из сыщиков реакция on_event,
    защищающая цель от этой потери. Если реакция есть — страж ставит
    pending_reaction и возвращает True («отложено»): потеря НЕ
    применяется здесь (её применит сервис после ответа игрока), шаг
    пропускается. Так сохраняется порядок шагов, а движок эффектов не
    знает про реакции (только про абстрактный колбэк).

    Страж вызывается отдельно для здоровья (health_lost) и рассудка
    (sanity_lost): это разные события.
    """
    pid = _target_player_id(step, ctx)
    inv = _inv(game, pid)
    guard = ctx.loss_guard
    deferred: list[str] = []

    if "health" in step:
        amount = int(step["health"])
        if amount > 0 and guard is not None and guard("health_lost", amount, pid):
            deferred.append("health")
        else:
            inv.health = max(0, inv.health - amount)
    if "sanity" in step:
        amount = int(step["sanity"])
        if amount > 0 and guard is not None and guard("sanity_lost", amount, pid):
            deferred.append("sanity")
        else:
            inv.sanity = max(0, inv.sanity - amount)

    defeated = inv.health <= 0 or inv.sanity <= 0
    if defeated:
        inv.defeated = True
    _save_inv(game, pid, inv)
    return {
        "op": "lose",
        "player_id": pid,
        "health": inv.health,
        "sanity": inv.sanity,
        "defeated": defeated,
        "deferred": deferred,
    }


def _op_prevent_loss(game, step, ctx):
    """Защита от потери (реакция): уменьшает остаток потери.

    Используется в реакциях on_event («защитить от потери здоровья/
    рассудка»). Пишет в ctx.prevented накопленную защиту; итоговая
    потеря = amount - prevented (см. reactions.resolve).
    """
    amount = int(step.get("amount", 0) or 0)
    ctx.prevented = int(ctx.prevented or 0) + amount
    return {"op": "prevent_loss", "amount": amount,
            "prevented_total": ctx.prevented}


def _op_gain(game, step, ctx):
    pid = _target_player_id(step, ctx)
    inv = _inv(game, pid)
    gained = {}
    if "clues" in step:
        amount = int(step["clues"])
        inv.inventory.add_clues(amount)
        gained["clues"] = amount
    if "focus" in step:
        amount = int(step["focus"])
        inv.inventory.add_focus(amount)
        gained["focus"] = amount
    _save_inv(game, pid, inv)
    return {"op": "gain", "player_id": pid, "gained": gained}


def _op_spend(game, step, ctx):
    pid = _target_player_id(step, ctx)
    inv = _inv(game, pid)
    if "clues" in step:
        amount = int(step["clues"])
        if inv.inventory.clue_count() < amount:
            raise EffectError("Недостаточно улик для эффекта")
        inv.inventory.spend_clues(amount)
    if "focus" in step:
        amount = int(step["focus"])
        if inv.inventory.focus_count() < amount:
            raise EffectError("Недостаточно собранности для эффекта")
        inv.inventory.spend_focus(amount)
    _save_inv(game, pid, inv)
    return {"op": "spend", "player_id": pid}


def _op_modify_skill(game, step, ctx):
    pid = _target_player_id(step, ctx)
    inv = _inv(game, pid)
    skill = step["skill"]
    amount = int(step["amount"])
    inv.skill_modifiers[skill] = inv.skill_modifiers.get(skill, 0) + amount
    _save_inv(game, pid, inv)
    return {"op": "modify_skill", "player_id": pid, "skill": skill, "amount": amount}


def _op_gain_item(game, step, ctx):
    pid = _target_player_id(step, ctx)
    inv = _inv(game, pid)

    bucket = _item_bucket(step["item_type"])
    item = CardItem(card_id=step["card_id"], name=step.get("name", ""))
    getattr(inv.inventory, bucket).append(item)
    _save_inv(game, pid, inv)
    return {"op": "gain_item", "player_id": pid, "item": item.model_dump()}


def _op_discard_item(game, step, ctx):
    pid = _target_player_id(step, ctx)
    inv = _inv(game, pid)
    bucket = _item_bucket(step["item_type"])
    lst = getattr(inv.inventory, bucket)
    card_id = step.get("card_id")
    if card_id is not None:
        found = next((x for x in lst if x.card_id == card_id), None)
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
    code = step.get("code")
    card_id = step.get("card_id")
    # Если card_id не задан — тянем карту состояния из колоды по коду.
    card = None
    if card_id is None:
        from apps.game.state import draw_condition
        card = draw_condition(game, code=code, rng=ctx.rng)
        if card is not None:
            card_id = card.id
    # Имя состояния — из карты (для отображения/проверок), иначе из шага.
    name = card.name if card is not None else step.get("name", "")
    # Взаимная замена: Благословение и Проклятие гасят друг друга
    opposite = MUTUALLY_EXCLUSIVE.get(name)
    replaced = None
    if opposite and inv.inventory.has_condition(opposite):
        inv.inventory.remove_condition(opposite)
        replaced = opposite
    if not inv.inventory.has_condition(name):
        inv.inventory.add_condition(name, card_id=card_id)
    _save_inv(game, pid, inv)
    return {"op": "gain_condition", "player_id": pid, "name": name, "replaced": replaced}


def _op_discard_condition(game, step, ctx):
    pid = _target_player_id(step, ctx)
    inv = _inv(game, pid)
    name = step["name"]
    inv.inventory.remove_condition(name)
    _save_inv(game, pid, inv)
    return {"op": "discard_condition", "player_id": pid, "name": name}


def _op_move(game, step, ctx):
    pid = _target_player_id(step, ctx)
    inv = _inv(game, pid)
    to_location = _resolve(step.get("to_location"), ctx)
    if not to_location:
        raise EffectError("Не указана целевая локация для перемещения")
    old = inv.location
    inv.location = to_location
    _save_inv(game, pid, inv)
    return {"op": "move", "player_id": pid, "from": old, "to": to_location}


def _op_delay(game, step, ctx):
    pid = _target_player_id(step, ctx)
    inv = _inv(game, pid)
    inv.delayed = True
    _save_inv(game, pid, inv)
    return {"op": "delay", "player_id": pid}


def _op_defeat(game, step, ctx):
    pid = _target_player_id(step, ctx)
    inv = _inv(game, pid)
    inv.defeated = True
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
        rng=ctx.rng,
    )
    # Сохраняем успехи в контексте: оборот карты (flip_self + apply_back)
    # может использовать их через check_by_successes(use_ctx_successes).
    ctx.successes = check.successes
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
    # use_ctx_successes: взять успехи уже сделанной проверки (например,
    # проверки лица карты) вместо нового броска. Так работает «откат»
    # заклинаний: оборот разыгрывается по успехам проверки лица.
    if step.get("use_ctx_successes") and ctx.successes is not None:
        successes = int(ctx.successes)
    else:
        check = roll_check(
            effective_skill(inv, skill),
            modifier=modifier,
            skill=skill,
            success_min=success_threshold(inv),
            rng=ctx.rng,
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
        token_id = ctx.monster_token_id
    if token_id is None:
        raise EffectError("Не указан монстр для урона")
    amount = int(step.get("amount", 0) or 0)
    result = combat.damage_monster(game, int(token_id), amount)
    return {"op": "damage_monster", **result}


def _op_damage_monsters_in_location(game, step, ctx):
    location = _resolve(step.get("location"), ctx) or ctx.location
    amount = int(step.get("amount", 0) or 0)
    monsters = _state(game).monsters
    hit = [m.token_id for m in monsters if m.location == location]
    results = []
    for token_id in hit:
        # Монстр мог быть побеждён предыдущим уроном — проверяем наличие
        if any(x.token_id == token_id for x in _state(game).monsters):
            results.append(combat.damage_monster(game, token_id, amount))
    return {"op": "damage_monsters_in_location", "location": location, "results": results}


def _op_remove_monster(game, step, ctx):
    token_id = _resolve(step.get("token_id"), ctx)
    if token_id is None:
        token_id = ctx.monster_token_id
    if token_id is None:
        raise EffectError("Не указан монстр для удаления")
    result = combat.remove_monster_by_effect(game, int(token_id))
    return {"op": "remove_monster", **result}


def _op_spawn_monster(game, step, ctx):
    """Выкладывает монстра(ов) на поле.

    Если задан `card_id` — берёт имя/стойкость/тип из карты монстра
    (так появляются эпические монстры по указанию слуха/тайны/расплаты).
    Иначе — использует явные параметры шага (name/toughness/epic).
    """
    location = _resolve(step.get("location"), ctx) or ctx.location
    count = int(step.get("count", 1) or 1)
    card_id = step.get("card_id")
    card = None
    if card_id is not None:
        card = Card.objects.filter(id=card_id).first()

    if card is not None:
        meta = (card.data or {}).get("meta", {}) or {}
        from apps.game.state import parse_toughness
        card_toughness = parse_toughness(meta.get("Стойкость", "1"), game)
        base_name = card.name
        base_toughness = card_toughness
        base_epic = card.card_type == "Эпический монстр"
    else:
        base_name = step.get("name", "Монстр")
        base_toughness = int(step.get("toughness", 1) or 1)
        base_epic = bool(step.get("epic", False))

    state = _state(game)
    monsters = list(state.monsters)
    next_id = max([m.token_id for m in monsters], default=0) + 1
    spawned = []
    for _ in range(count):
        monster = Monster(
            token_id=next_id,
            card_id=card.id if card is not None else None,
            name=base_name,
            location=location,
            toughness=base_toughness,
            current_health=0,
            horror=step.get("horror"),
            damage=step.get("damage"),
            epic=base_epic,
            abilities=[],
        )
        monsters.append(monster)
        spawned.append(next_id)
        next_id += 1
    state.monsters = monsters
    _save_state(game, state)
    return {"op": "spawn_monster", "location": location, "spawned": spawned}


def _op_heal_monster(game, step, ctx):
    """Восстанавливает здоровье монстра (уменьшает накопленные раны).

    current_health — это НАКОПЛЕННЫЙ урон (раны), а не текущее здоровье.
    Восстановление уменьшает раны.

    Параметры:
        token_id?  — монстр (по умолчанию из ctx.monster_token_id);
        amount?    — сколько ран снять;
        full?      — если true, восстановить полностью (обнулить раны).

    Если задан full=true — amount игнорируется.
    """
    token_id = _resolve(step.get("token_id"), ctx)
    if token_id is None:
        token_id = ctx.monster_token_id
    if token_id is None:
        raise EffectError("Не указан монстр для восстановления")
    state = _state(game)
    monsters = list(state.monsters)
    target = None
    for m in monsters:
        if m.token_id == int(token_id):
            target = m
            break
    if target is None:
        raise EffectError("Монстр не найден на поле")
    before = target.current_health
    if step.get("full"):
        target.current_health = 0
    else:
        amount = int(step.get("amount", 0) or 0)
        target.current_health = max(0, before - amount)
    state.monsters = monsters
    _save_state(game, state)
    return {"op": "heal_monster", "token_id": int(token_id),
            "healed": before - target.current_health,
            "current_health": target.current_health}


def _op_move_monster(game, step, ctx):
    """Перемещает монстра в другую локацию.

    Параметры:
        token_id?     — монстр (по умолчанию из ctx.monster_token_id);
        to_location   — целевая локация (можно "$ctx.x" / "$choice.x").
    """
    token_id = _resolve(step.get("token_id"), ctx)
    if token_id is None:
        token_id = ctx.monster_token_id
    if token_id is None:
        raise EffectError("Не указан монстр для перемещения")
    to_location = _resolve(step.get("to_location"), ctx)
    if not to_location:
        raise EffectError("Не указана целевая локация для монстра")
    state = _state(game)
    monsters = list(state.monsters)
    target = None
    for m in monsters:
        if m.token_id == int(token_id):
            target = m
            break
    if target is None:
        raise EffectError("Монстр не найден на поле")
    old = target.location
    target.location = to_location
    state.monsters = monsters
    _save_state(game, state)
    return {"op": "move_monster", "token_id": int(token_id),
            "from": old, "to": to_location}


def _op_nearest_location(game, step, ctx):
    """Находит ближайшую локацию с объектом нужного типа (BFS по графу).

    Универсальная операция: ищет ближайшую локацию, где есть объект
    заданного вида, начиная от `from` (по умолчанию — локация из ctx).

    Параметры:
        target_kind — что искать: "investigator" | "monster" | "clue"
                      | "gate" | "expedition";
        from?       — стартовая локация (по умолчанию ctx.location);
        exclude?    — локация, которую не считать (напр. текущая);
        store_as?   — ключ ctx, куда положить результат
                      (по умолчанию "nearest_location").

    Результат кладётся в поле модели с именем store_as (строка/None).
    Возвращает {"op": "nearest_location", "location": ..., "found": bool}.
    """
    from apps.game import paths

    kind = step.get("target_kind")
    if kind not in ("investigator", "monster", "clue", "gate", "expedition"):
        raise EffectError(f"Неизвестный target_kind: {kind}")
    start = _resolve(step.get("from"), ctx) or ctx.location
    exclude = _resolve(step.get("exclude"), ctx)
    store_as = step.get("store_as", "nearest_location")

    state = _state(game)

    def _has_object(loc: str) -> bool:
        if kind == "investigator":
            return any(inv.location == loc for inv in state.investigators.values())
        if kind == "monster":
            return any(m.location == loc for m in state.monsters)
        if kind == "clue":
            return any(c.location == loc for c in state.clues_on_board)
        if kind == "gate":
            return any(g.location == loc for g in state.gates)
        if kind == "expedition":
            exp = state.expedition
            return bool(exp) and exp.get("location") == loc
        return False

    # BFS от стартовой локации
    found = None
    if start:
        visited = {start}
        queue = [start]
        while queue:
            loc = queue.pop(0)
            if loc != exclude and _has_object(loc):
                found = loc
                break
            for edge in paths.neighbors(loc):
                nxt = edge["to"]
                if nxt not in visited:
                    visited.add(nxt)
                    queue.append(nxt)

    setattr(ctx, store_as, found)
    return {"op": "nearest_location", "target_kind": kind,
            "location": found, "found": found is not None}


def _op_open_gate(game, step, ctx):
    """Открывает врата в локации (с монстром, по правилам).

    Параметры:
        location? — локация (по умолчанию ctx.location);
        symbol?   — знак врат (по умолчанию текущее знамение).
    """
    from apps.game import mythos

    location = _resolve(step.get("location"), ctx) or ctx.location
    if not location:
        raise EffectError("Не указана локация для врат")
    res = mythos.open_gate(
        game, location,
        symbol=step.get("symbol"),
        rng=ctx.rng,
    )
    return {"op": "open_gate", **res}


def _op_start_combat(game, step, ctx):
    """Начинает боевой контакт сыщика с монстром (немедленно).

    Ставит pending_choice (kind="combat"): игрок должен провести бой.
    Пока реализовано как отложенная отметка — фактический бой запускает
    сервис по pending (см. docs/backlog.md, «немедленный бой из эффекта»).

    Параметры:
        token_id?    — монстр (по умолчанию ctx.monster_token_id);
        player_id?   — сыщик (по умолчанию ctx.player_id).
    """
    token_id = _resolve(step.get("token_id"), ctx)
    if token_id is None:
        token_id = ctx.monster_token_id
    pid = _resolve(step.get("player_id"), ctx)
    if pid is None:
        pid = ctx.player_id
    return {"op": "start_combat", "token_id": token_id,
            "player_id": pid, "deferred": True}


def _op_modify_doom(game, step, ctx):
    state = _state(game)
    amount = int(step.get("amount", 0) or 0)
    state.doom = state.doom + amount
    _save_state(game, state)
    return {"op": "modify_doom", "amount": amount, "doom": state.doom}


def _op_place_clue(game, step, ctx):
    location = _resolve(step.get("location"), ctx) or ctx.location
    count = int(step.get("count", 1) or 1)
    state = _state(game)
    clues = list(state.clues_on_board)
    for _ in range(count):
        clues.append(ClueOnBoard(location=location))
    state.clues_on_board = clues
    _save_state(game, state)
    return {"op": "place_clue", "location": location, "count": count}


def _op_discard_clue(game, step, ctx):
    location = _resolve(step.get("location"), ctx) or ctx.location
    state = _state(game)
    clues = list(state.clues_on_board)
    for i, c in enumerate(clues):
        if c.location == location:
            clues.pop(i)
            break
    state.clues_on_board = clues
    _save_state(game, state)
    return {"op": "discard_clue", "location": location}


def _op_for_each_investigator(game, step, ctx):
    state = _state(game)
    results = []
    for pid_str in list(state.investigators.keys()):
        sub_ctx = ctx.model_copy(update={"player_id": int(pid_str)})
        sub_log = apply_steps(game, step.get("steps", []), sub_ctx)
        results.append({"player_id": int(pid_str), "log": sub_log})
    return {"op": "for_each_investigator", "results": results}


def _op_discard_self(game, step, ctx):
    # Сброс карты-источника: помечаем в контексте (реальная чистка колоды —
    # в сервисе/фазе, где известна карта). Здесь — только отметка.
    return {"op": "discard_self"}


def _op_flip_self(game, step, ctx):
    """Переворачивает карту-источник (лицо <-> оборот) в инвентаре сыщика.

    Карта-источник определяется по ctx.source_card_id и ctx.player_id.
    Если карта не найдена в инвентаре — просто фиксируем в логе (карта
    могла быть разыграна «из руки» без хранения).

    `apply_back: true` — «откат»: сразу после переворота применить эффект
    новой (оборотной) стороны в том же контексте. Так работают заклинания
    вида «Затем переверните эту карту» (побочный эффект оборота по числу
    успехов проверки лица). Без apply_back карта просто переворачивается
    (например, «Благословение» → «Благословение Ноденса»).
    """
    pid = ctx.player_id
    card_id = ctx.source_card_id
    if pid is None or card_id is None:
        return {"op": "flip_self", "flipped": False}
    inv = _inv(game, int(pid))
    for bucket in ("assets", "spells", "artifacts", "conditions"):
        for item in getattr(inv.inventory, bucket):
            if item.card_id == card_id:
                item.side = 1 - int(item.side)
                _save_inv(game, int(pid), inv)
                result = {"op": "flip_self", "flipped": True, "side": item.side}
                if step.get("apply_back"):
                    result["back_log"] = _apply_back_side(game, card_id, item.side, ctx)
                return result
    return {"op": "flip_self", "flipped": False}


def _apply_back_side(
    game: Game, card_id: int, side: int, ctx: EffectContext
) -> list[dict[str, Any]]:
    """Применяет эффект текущей стороны карты-источника (для «отката»).

    Берёт Card.effect по card_id, выбирает сторону `side` и применяет её
    шаги в том же контексте (с уже сохранёнными успехами проверки лица).
    """
    card = Card.objects.filter(id=card_id).first()
    if not card or not card.effect:
        return []
    side_eff = _side_effect(card.effect, side)
    steps = side_eff.get("steps", [])
    if not steps:
        return []
    return apply_steps(game, steps, ctx)


def _op_roll_die(game, step, ctx):
    """Простой бросок кубика (НЕ проверка навыка).

    «Бросьте кубик. Если выпало 4-6, получите улику.» — это не проверка
    (улики/собранность не помогают, навык не важен), а чистый бросок d6.

    Разметка:
        {"op": "roll_die", "branches": [
            {"min": 4, "max": 6, "steps": [...]},
            {"min": 1, "max": 3, "steps": [...]}
        ]}

    Если branches не заданы — только бросаем и пишем результат в лог.
    Результат также кладётся в ctx.die (для вложенных шагов).

    Границы ветки (min/max) могут быть вычисляемыми:
        "half_investigators" — половина числа сыщиков (ceil),
                               «половина [число сыщиков]»;
        "investigators"      — число сыщиков.
    Пример (Данвичский ужас): результат ≤ половине числа сыщиков.
        {"op": "roll_die", "branches": [
            {"min": 1, "max": "half_investigators", "steps": [{"op": "open_gate"}]}
        ]}
    """
    from apps.game.state import half_investigators, investigator_count

    rng = ctx.rng
    if rng is not None:
        die = int(rng.randint(1, 6))
    else:
        import random
        die = random.randint(1, 6)
    ctx.die = die

    def _bound(value, default):
        if value is None:
            return default
        if value == "half_investigators":
            return half_investigators(game)
        if value == "investigators":
            return investigator_count(game)
        return int(value)

    chosen_steps: list[dict[str, Any]] = []
    for branch in step.get("branches", []):
        lo = _bound(branch.get("min"), 1)
        hi = _bound(branch.get("max"), None)
        if die >= lo and (hi is None or die <= hi):
            chosen_steps = branch.get("steps", [])
            break
    sub_log = apply_steps(game, chosen_steps, ctx)
    return {"op": "roll_die", "die": die, "branch": sub_log}


def _op_optional(game, step, ctx):
    """Необязательный шаг «можете …» с опциональной ценой.

    «Можете потратить 1 улику, чтобы …» / «Можете взять состояние
    Тёмная сделка, чтобы …». Сервер НЕ применяет шаг молча: он ставит
    pending_choice (kind="optional") и ждёт ответа игрока (как реакция).

    Разметка:
        {"op": "optional",
         "cost": {"clues": 1},          # опционально: цена (проверяется)
         "steps": [ ... ]}              # что произойдёт при согласии

    Если цена не по карману — шаг пропускается (не предлагаем).
    Если pending уже стоит — не перезаписываем (пропускаем).

    Возвращает {"op": "optional", "pending": bool, "skipped": reason?}.
    """
    from apps.game import reactions

    pid = _target_player_id(step, ctx)
    inv = _inv(game, pid)

    # Проверка цены: если не хватает — не предлагаем
    cost = step.get("cost") or {}
    if cost:
        if "clues" in cost and inv.inventory.clue_count() < int(cost["clues"]):
            return {"op": "optional", "pending": False,
                    "skipped": "недостаточно clues"}
        if "focus" in cost and inv.inventory.focus_count() < int(cost["focus"]):
            return {"op": "optional", "pending": False,
                    "skipped": "недостаточно focus"}

    if reactions.get_pending(game) is not None:
        return {"op": "optional", "pending": False,
                "skipped": "уже ждём ответа"}

    pending = reactions.build_optional_pending(
        game,
        player_id=pid,
        steps=step.get("steps", []),
        cost=cost,
        prompt=step.get("prompt", ""),
        resume=ctx.resume,
    )
    return {"op": "optional", "pending": True, "pending_id": pending["id"]}


def _op_grant_action(game, step, ctx):
    """Передать действие другому сыщику (Этап 3 — механика хода).

    Пока регистрируется как операция, но фактическая передача действия
    (временная, с модификатором навыков) реализуется в phases.py на
    Этапе 3. Здесь — только отметка в логе, чтобы разметка карт не
    падала. См. docs/backlog.md.
    """
    target = step.get("target", "other")
    modifier = step.get("modifier")
    return {"op": "grant_action", "target": target, "modifier": modifier,
            "deferred": True}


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
    "heal_monster": _op_heal_monster,
    "move_monster": _op_move_monster,
    "nearest_location": _op_nearest_location,
    "open_gate": _op_open_gate,
    "start_combat": _op_start_combat,
    "modify_doom": _op_modify_doom,
    "place_clue": _op_place_clue,
    "discard_clue": _op_discard_clue,
    "for_each_investigator": _op_for_each_investigator,
    "discard_self": _op_discard_self,
    "flip_self": _op_flip_self,
    "prevent_loss": _op_prevent_loss,
    "roll_die": _op_roll_die,
    "optional": _op_optional,
    "grant_action": _op_grant_action,
    "log": _op_log,
}


# ---------------------------------------------------------------------------
# Условия
# ---------------------------------------------------------------------------


def evaluate_condition(
    game: Game,
    condition: dict[str, Any],
    ctx: EffectContext | dict[str, Any],
) -> bool:
    """Проверяет условие (для op=if и фильтров).

    Принимает и модель, и обычный dict (совместимость).
    """
    ctx = EffectContext.from_any(ctx)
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
        return inv.inventory.has_condition(condition["name"])
    if ctype == "has_item":
        bucket = _item_bucket(condition["item_type"])
        card_id = condition.get("card_id")
        items = getattr(inv.inventory, bucket)
        if card_id is None:
            return bool(items)
        return any(x.card_id == card_id for x in items)
    if ctype == "clues_at_least":
        return inv.inventory.clue_count() >= int(condition["amount"])
    if ctype == "in_location":
        loc = _resolve(condition.get("location"), ctx)
        return inv.location == loc
    if ctype == "in_neighbor_location":
        from apps.game import paths
        loc = _resolve(condition.get("location"), ctx)
        here = inv.location
        return bool(loc) and paths.are_neighbors(here, loc)
    if ctype == "health_below":
        return inv.health < int(condition["amount"])
    if ctype == "sanity_below":
        return inv.sanity < int(condition["amount"])
    if ctype == "skill_at_least":
        return effective_skill(inv, condition["skill"]) >= int(condition["amount"])
    if ctype == "no_condition":
        return not inv.inventory.has_condition(condition["name"])
    if ctype == "has_any_condition":
        names = condition.get("names", [])
        conds = inv.inventory.condition_names()
        return any(n in conds for n in names)
    if ctype == "location_has_gate":
        loc = _resolve(condition.get("location"), ctx) or inv.location
        return any(g.location == loc for g in _state(game).gates)
    if ctype == "location_has_clue":
        loc = _resolve(condition.get("location"), ctx) or inv.location
        return any(c.location == loc for c in _state(game).clues_on_board)
    if ctype == "monsters_in_location":
        loc = _resolve(condition.get("location"), ctx) or inv.location
        return any(m.location == loc for m in _state(game).monsters)
    if ctype == "doom_at_most":
        return _state(game).doom <= int(condition["amount"])
    if ctype == "round_at_least":
        return int(game.current_round or 0) >= int(condition["amount"])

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
