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

import random
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from apps.game.engine import combat, effect_models, log_models, traits
from apps.game.engine import dice as dice_mod
from apps.game.engine import skill_tokens
from apps.game.models import Card, Game
from apps.game.engine.state import (
    effective_skill,
    load_game_state,
    resolve_location_id,
    save_game_state,
)
from apps.game.engine.state_models import (
    SKILL_NAMES,
    INVENTORY_ALL_BUCKETS,
    INVENTORY_BUCKETS,
    ITEM_BUCKETS,
    ITEM_CARD_BUCKETS,
    Choice,
    ClueOnBoard,
    GameState,
    InvestigatorState,
    Monster,
    OptionalCost,
    PendingOption,
    TicketItem,
    make_card_item,
)
from apps.game.engine.triggers import EffectTrigger

# Известные триггеры (строковые значения — для валидации DSL и совместимости
# с данными карт; единый источник — enum EffectTrigger, см. triggers.py).
TRIGGERS = tuple(t.value for t in EffectTrigger)

# Сколько раз пробуем добрать карту, если выпал дубликат заклинания/
# состояния («не более одного экземпляра каждого»; дубликат в сброс).
MAX_DUPLICATE_DRAWS = 10

# Известные операции
OPS = (
    "restore",
    "lose",
    "lose_split",
    "exchange_health_sanity",
    "gain",
    "spend",
    "discard_clues",
    "gain_ticket",
    "modify_skill",
    "improve_skill",
    "lose_improvement",
    "gain_item",
    "discard_item",
    "discard_items",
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
    "remove_monsters_in_location",
    "spawn_monster",
    "heal_monster",
    "surge",
    "draw_mythos",
    "discard_portals",
    "spawn_portal",
    "shuffle_gates",
    "shuffle_encounter_deck",
    "gate_token_location",
    "move_monster",
    "move_toward",
    "nearest_location",
    "open_gate",
    "close_gate",
    "skip_damage",
    "start_combat",
    "artifact_to_weapon",
    "acquire_successes",
    "flip_all_spells",
    "ambush",
    "choose_location",
    "choose_effect",
    "choose_gate",
    "choose_monster",
    "choose_gate_token",
    "look_gate_tokens",
    "reveal_gate_tokens",
    "choose_player",
    "forbid_encounter",
    "forbid_rest",
    "forbid_close_gate",
    "forbid_expedition",
    "search_ambush",
    "replace_doom_increase",
    "awaken_ancient",
    "resolve_encounter",
    "modify_cost",
    "acquire_gift",
    "trade_anywhere",
    "modify_doom",
    "advance_mystery",
    "end_game",
    "place_elder_token",
    "discard_elder_token",
    "modify_sheet_tokens",
    "discard_ongoing",
    "place_card_token",
    "discard_card_token",
    "play_disaster",
    "destroy_city",
    "start_adventure",
    "complete_adventure",
    "set_adventure_location",
    "set_expedition",
    "resolve_personal_story",
    "place_clue",
    "discard_clue",
    "take_clue",
    "move_clue",
    "for_each_investigator",
    "discard_self",
    "flip_self",
    "prevent_loss",
    "bonus_dice",
    "reallocate_improvements",
    "clue_on_other_condition",
    "clue_to_sanity",
    "remove_debt_once",
    "move_after_close_gate",
    "monster_check_cap",
    "prevent_delay",
    "double_improve",
    "clue_reroll",
    "reroll_dice",
    "reveal_other_condition",
    "roll_die",
    "optional",
    "grant_action",
    "count",
    "advance_omen",
    "reckoning",
    "discard_gates",
    "discard_defeated",
    "discard_tickets",
    "remove_encounter_cards",
    "set_omen",
    "close_gate_ends_rumor",
    "discard_reserve",
    "fill_reserve",
    "return_solved_mystery",
    "set_doom",
    "remove_assets_by_cost",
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
    # Паспорт монстра (заполняется выбором монстра/победой в бою): нужен
    # разметке «потеряйте здоровье, равное стойкости» (3032) и слухам
    # «если побеждён этот монстр» (3041/3049/3051).
    monster_name: str = ""
    monster_epic: bool = False
    monster_toughness: int | None = None
    monster_card_external_id: int | None = None
    location: str = ""
    zone: str | None = None
    # Код колоды контакта (EncounterDeck.code), напр. "otherworld" —
    # нужен пассивкам, зависящим от вида контакта (Акачи: закрытие врат
    # в Ином мире).
    encounter_kind: str | None = None
    # Выбранные игроком pre-flight опции «можете» (id из engine/options.py):
    # например, `passive:<id>:bonus_dice`, `passive:<id>:clue_to_sanity`.
    use_options: list[str] = Field(default_factory=list)
    choice: Choice | None = None
    rng: Any = None
    successes: int | None = None
    prevented: int = 0
    loss_guard: Any = None
    resume: dict[str, Any] | None = None
    die: int | None = None
    mythos_kind: str | None = None
    # Триггеры листа Древнего (on_omen / on_doom / on_awakening)
    omen_index: int | None = None
    omen_symbol: str | None = None
    omen_elder_tokens: int = 0
    doom: int | None = None
    doom_delta: int = 0
    doom_elder_tokens: int = 0
    awakened: bool = False
    # Активная карта Мифа (слух/процесс) — источник триггера/эффекта
    ongoing_card_id: int | None = None
    # Активное приключение — источник триггера/эффекта
    adventure_card_id: int | None = None
    # Символ верхнего перевёрнутого жетона врат (`reveal_gate_tokens`) —
    # для разметки «сбросьте врата с таким же символом» (4528).
    revealed_gate_symbol: str | None = None
    # Локация последних открытых врат (`open_gate` / `gate_token_location`) —
    # для разметки «выложите монстра в эту локацию» (3172 «Рвущий завесу»).
    gate_location: str = ""
    # Ключ разметки "$self.x" (не путать с первым аргументом методов).
    self: dict[str, Any] | None = None
    # Служебные флаги разметки (в Game.state не пишутся):
    # `ongoing_check_active` — идёт проверка правил активной карты Мифа
    # (`apply_ongoing_checks`): операции внутри неё не запускают проверку
    # заново (защита от рекурсии, 3093 и др.).
    ongoing_check_active: bool = False
    # `spell_self_choice` — «Необузданная магия» (3092): эффект заклинания
    # разыгрывается с принудительным выбором себя и пропуском `flip_self`.
    spell_self_choice: bool = False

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
    from apps.game.engine.state import get_investigator

    inv = get_investigator(game, player_id)
    if inv is None:
        raise EffectError("Сыщик не найден в партии")
    return inv


def _save_inv(game: Game, player_id: int, inv: InvestigatorState) -> None:
    """Сохраняет модель InvestigatorState в Game.state."""
    from apps.game.engine.state import save_investigator

    save_investigator(game, player_id, inv)


def _clamp(value: int, low: int, high: int) -> int:
    return max(low, min(high, value))


def _deferred_ids(ctx: EffectContext) -> dict[str, int | None]:
    """id-контекст отложенных шагов (карта-источник/слух/приключение)."""
    return {
        "source_card_id": ctx.source_card_id,
        "ongoing_card_id": ctx.ongoing_card_id,
        "adventure_card_id": ctx.adventure_card_id,
    }


# ---------------------------------------------------------------------------
# Пассивки «раз в раунд» и оплата улик (Норман)
# ---------------------------------------------------------------------------


def passive_use_key(player_id: int, op: str) -> str:
    """Ключ использования пассивки «раз в раунд» (`<player_id>:<op>`)."""
    return f"{int(player_id)}:{op}"


def passive_was_used(game: Game, player_id: int, op: str) -> bool:
    """Использована ли пассивка `op` этим сыщиком в текущем раунде."""
    return passive_use_key(player_id, op) in _state(game).passive_uses


def mark_passive_use(game: Game, player_id: int, op: str) -> bool:
    """Отмечает использование пассивки «раз в раунд».

    Возвращает False, если она уже была использована в этом раунде
    (повторно не отмечает). Хранится в `GameState.passive_uses`.
    """
    state = _state(game)
    key = passive_use_key(player_id, op)
    if key in state.passive_uses:
        return False
    state.passive_uses = list(state.passive_uses) + [key]
    _save_state(game, state)
    return True


def plan_clue_payment(
    game: Game, inv: InvestigatorState, player_id: int, count: int,
    *, use_options=(),
) -> tuple[int, int] | None:
    """Сколько улик/рассудка потратить за `count` улик (None — не хватает).

    Учитывает пассивку `clue_to_sanity` (Норман: раз в раунд 1 рассудок
    вместо 1 улики) ТОЛЬКО если игрок выбрал её опцию в pre-flight
    (`use_options` содержит `passive:<player_id>:clue_to_sanity`): если
    улик не хватает ровно на одну и пассивка ещё не использована в этом
    раунде — недостающая улика заменяется рассудком.
    """
    from apps.game.engine.options import option_id

    count = int(count or 0)
    if count <= 0:
        return (0, 0)
    clues = inv.inventory.clue_count()
    if clues >= count:
        return (count, 0)
    selected = set(use_options or ())
    if (option_id(player_id, "clue_to_sanity") in selected
            and clues == count - 1 and inv.sanity >= 1):
        from apps.game.engine import effect_hooks

        if (effect_hooks.investigator_has_passive_op(
                game, int(player_id), "clue_to_sanity")
                and not passive_was_used(game, player_id, "clue_to_sanity")):
            return (clues, 1)
    return None


def pay_clues(
    game: Game, inv: InvestigatorState, player_id: int, count: int,
    *, use_options=(),
) -> tuple[int, int]:
    """Списывает `count` улик с учётом пассивки `clue_to_sanity`.

    Замена улики рассудком — только если выбрана опция в `use_options`.
    Возвращает (потрачено улик, потрачено рассудка). Меняет `inv` (копию
    модели — вызывающий сохраняет её сам); отметку пассивки пишет в state.
    При нехватке — `EffectError`.
    """
    plan = plan_clue_payment(
        game, inv, player_id, count, use_options=use_options)
    if plan is None:
        raise EffectError("Недостаточно улик")
    clues, sanity = plan
    spent_items = list(inv.inventory.clues[:clues]) if clues else []
    if clues:
        inv.inventory.spend_clues(clues)
    if sanity:
        inv.sanity -= sanity
        if inv.sanity <= 0:
            inv.defeated = True
        mark_passive_use(game, player_id, "clue_to_sanity")
    if spent_items:
        # Потраченные улики-жетоны уходят лицом вверх в сброс банка улик.
        from apps.game.engine import checks

        checks.return_spent_clue_tokens(game, spent_items)
    return (clues, sanity)


def _joint_stat_pool(
    game: Game, kind: str, *, exclude_player_id: int | None = None
) -> int:
    """Суммарный запас здоровья/рассудка группы для совместной оплаты.

    kind — "health" | "sanity"; выбывшие (`defeated`) не считаются.
    `exclude_player_id` — кого исключить из плательщиков (3154: ведущий,
    который отвечает на выбор, не платит).
    """
    state = _state(game)
    total = 0
    for pid_str, inv in state.investigators.items():
        if (exclude_player_id is not None
                and int(pid_str) == int(exclude_player_id)):
            continue
        if inv.defeated:
            continue
        total += inv.health if kind == "health" else inv.sanity
    return total


def pay_group_stat(
    game: Game,
    kind: str,
    amount: int,
    *,
    first_player_id: int | None = None,
    exclude_player_id: int | None = None,
) -> list[log_models.LoseLog]:
    """Совместная трата здоровья/рассудка («остальные сыщики совместно…»).

    Списывает суммарно `amount` здоровья (`kind="health"`) или рассудка
    (`kind="sanity"`): первым платит `first_player_id` (если он не
    исключён), затем остальные сыщики в порядке партии; каждый отдаёт
    сколько может, но не больше остатка долга. Достигшие нуля помечаются
    выбывшими (`defeated`). Возвращает список логов потерь (`LoseLog`).
    Нехватка у группы — `EffectError` (3154 «Вместе мы выстоим»).
    """
    state = _state(game)
    need = max(0, int(amount or 0))
    if need <= 0:
        return []
    order: list[int] = []
    if (first_player_id is not None
            and int(first_player_id) != exclude_player_id):
        order.append(int(first_player_id))
    for pid_str in state.investigators:
        pid = int(pid_str)
        if pid == exclude_player_id or pid in order:
            continue
        order.append(pid)
    logs: list[log_models.LoseLog] = []
    left = need
    for pid in order:
        if left <= 0:
            break
        inv = state.investigators.get(pid)
        if inv is None or inv.defeated:
            continue
        have = inv.health if kind == "health" else inv.sanity
        take = min(have, left)
        if take <= 0:
            continue
        if kind == "health":
            inv.health -= take
        else:
            inv.sanity -= take
        if inv.health <= 0 or inv.sanity <= 0:
            inv.defeated = True
        _save_inv(game, pid, inv)
        left -= take
        logs.append(log_models.LoseLog(
            player_id=pid, health=inv.health, sanity=inv.sanity,
            defeated=inv.defeated))
    if left > 0:
        raise EffectError(
            "Недостаточно здоровья или рассудка для совместной оплаты")
    return logs


def group_clue_count(game: Game) -> int:
    """Сколько улик у всех сыщиков вместе (совместная трата, 3007/3026).

    Учитываются только не выбывшие сыщики (`InvestigatorState.defeated`).
    """
    state = _state(game)
    return sum(
        inv.inventory.clue_count()
        for inv in state.investigators.values() if not inv.defeated
    )


def pay_group_clues(
    game: Game,
    amount: int,
    *,
    first_player_id: int | None = None,
    use_options=(),
) -> int:
    """Совместная оплата улик: «сыщики совместно тратят N улик».

    Первым платит ведущий сыщик (`first_player_id` — обычно тот, кто
    отвечает на выбор), затем остальные сыщики в порядке партии; каждый
    отдаёт столько улик, сколько может (не больше остатка долга). Выбывшие
    сыщики не платят. Возвращает, сколько улик потрачено всего.
    При нехватке улик у группы — `EffectError`.
    """
    state = _state(game)
    need = max(0, int(amount or 0))
    if need <= 0:
        return 0
    order: list[int] = []
    if first_player_id is not None:
        order.append(int(first_player_id))
    for pid_str in state.investigators:
        pid = int(pid_str)
        if pid not in order:
            order.append(pid)
    spent = 0
    for pid in order:
        if spent >= need:
            break
        inv = state.investigators.get(pid)
        if inv is None or inv.defeated:
            continue
        have = inv.inventory.clue_count()
        if have <= 0:
            continue
        take = min(have, need - spent)
        pay_clues(game, inv, pid, take, use_options=use_options)
        _save_inv(game, pid, inv)
        spent += take
    if spent < need:
        raise EffectError("Недостаточно улик для совместной оплаты")
    return spent


# Состояния, меняющие порог успеха проверки
CONDITION_BLESSED = "Благословение"   # успех на 4, 5, 6
CONDITION_CURSED = "Проклятие"        # успех только на 6
# Коды типов состояний (`Card.data.meta.code`) — стабильнее имён карт
# (имя может отличаться в другом дополнении/переводе, код один).
CONDITION_BLESSED_CODE = "blessing"
CONDITION_CURSED_CODE = "curse"

# Взаимно заменяющие состояния (взяв одно — сбрасываешь другое)
MUTUALLY_EXCLUSIVE = {
    CONDITION_BLESSED: CONDITION_CURSED,
    CONDITION_CURSED: CONDITION_BLESSED,
}
# То же по кодам типов: код → (код противоположного, имя для совместимости)
MUTUALLY_EXCLUSIVE_CODES = {
    CONDITION_BLESSED_CODE: (CONDITION_CURSED_CODE, CONDITION_CURSED),
    CONDITION_CURSED_CODE: (CONDITION_BLESSED_CODE, CONDITION_BLESSED),
}


def _condition_keys(inv: dict[str, Any]) -> tuple[set[str], set[str]]:
    """(коды, имена) состояний сыщика — для проверок «есть ли состояние».

    Коды (`meta.code`: "blessing", "curse", …) — основной ключ; имена
    оставлены для совместимости со старыми состояниями без `code`.
    """
    codes: set[str] = set()
    names: set[str] = set()
    if hasattr(inv, "inventory"):
        for item in inv.inventory.conditions:
            code = str(getattr(item, "code", "") or "").strip().lower()
            if code:
                codes.add(code)
            name = getattr(item, "name", "")
            if name:
                names.add(name)
    else:
        raw = inv.get("inventory", {}).get("conditions", [])
        for c in raw:
            if isinstance(c, dict):
                code = str(c.get("code") or "").strip().lower()
                if code:
                    codes.add(code)
                name = c.get("name")
                if name:
                    names.add(name)
            elif c:
                names.add(c)
    return codes, names


def _find_condition(inv, *, code: str = "", name: str = ""):
    """Находит состояние сыщика по коду типа (`meta.code`) или имени.

    Возвращает `ConditionItem` или None. Код — приоритетный ключ.
    """
    items = getattr(inv.inventory, "conditions", [])
    wanted = str(code or "").strip().lower()
    if wanted:
        for item in items:
            if str(getattr(item, "code", "") or "").strip().lower() == wanted:
                return item
    if name:
        for item in items:
            if item.name == name:
                return item
    return None


def success_threshold(inv: dict[str, Any]) -> int:
    """Порог успеха проверки с учётом состояний сыщика.

    По умолчанию 5 (успех на 5-6). «Благословение» (`meta.code ==
    "blessing"`) → 4 (успех на 4-6), «Проклятие» (`meta.code == "curse"`)
    → 6 (успех только на 6). Если есть оба (не должно случаться из-за
    взаимной замены) — берём худший (6).
    """
    codes, names = _condition_keys(inv)
    if CONDITION_CURSED_CODE in codes or CONDITION_CURSED in names:
        return 6
    if CONDITION_BLESSED_CODE in codes or CONDITION_BLESSED in names:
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
        cur = ctx.choice or Choice()
    elif root == "self":
        cur = ctx.self or {}
    else:
        return None
    for key in path[1:]:
        if isinstance(cur, (EffectContext, Choice)):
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


def _amount(value: Any, ctx: EffectContext, default: int = 0) -> int:
    """Числовое поле разметки → int (`int` или ссылка `$ctx.x`/`$choice.x`).

    None или нечисловое значение → `default`. Нужно для динамических
    количеств: шаг `count` кладёт число в контекст, следующие шаги
    читают его как `$ctx.count`.
    """
    resolved = _resolve(value, ctx)
    if resolved is None:
        return default
    try:
        return int(resolved)
    except (TypeError, ValueError):
        return default


def _resolve_cost(cost: Any, ctx: EffectContext) -> OptionalCost | None:
    """Разрешить ссылки `$ctx.*` в цене необязательного шага (`optional`).

    Нужно для динамической цены «можете потратить улики в количестве,
    равном половине [число сыщиков]» (контакт слуха 3042/3047/3048/3050):
    `cost.clues = "$ctx.need"`. Ссылки разрешаются ДО проверки цены и ДО
    записи pending, поэтому в `Game.state` попадают только числа.
    Неразрешившаяся ссылка → поле считается незаданным (None).
    """
    if cost is None:
        return None
    if not isinstance(cost, OptionalCost):
        cost = OptionalCost.model_validate(cost)
    data = cost.model_dump()
    for key in ("clues", "focus", "resources", "health", "sanity"):
        value = data.get(key)
        if isinstance(value, str) and value.startswith("$"):
            resolved = _resolve(value, ctx)
            data[key] = (
                int(resolved) if isinstance(resolved, (int, float))
                else None
            )
    return OptionalCost.model_validate(data)


def _omen_symbol_of(state: GameState) -> str:
    """Текущий знак жетона знамений по состоянию партии (без game)."""
    from apps.game.engine import mythos

    return mythos.OMEN_SYMBOLS[state.omen % len(mythos.OMEN_SYMBOLS)]


def _special_location(state: GameState, key: str) -> str | None:
    """Локация «специального» жетона: `expedition`/`ruins`/`gate[:знак]`.

    Возвращает id локации; '' — если спец-значение известно, но жетона
    (врат) на поле нет; None — если ключ не специальный (обычный id/имя).
    """
    key = key.strip().lower()
    if key == "expedition":
        exp = state.expedition
        return exp.location_id if exp is not None else ""
    if key == "ruins":
        ruins = state.ruins
        return ruins.location_id if ruins is not None else ""
    if key == "gate" or key.startswith("gate:"):
        from apps.game.engine import mythos

        raw_symbol = key.split(":", 1)[1] if ":" in key else ""
        symbol = mythos.normalize_symbol(
            raw_symbol, omen=_omen_symbol_of(state))
        gates = sorted(
            state.gates, key=lambda g: (g.location_id, g.token_id or 0))
        for gate in gates:
            if symbol is None or gate.symbol == symbol:
                return gate.location_id
        return ""
    return None


def _board_location(
    state: GameState, raw: Any, fallback: str | None = None
) -> str:
    """Локация из разметки с поддержкой «специальных» жетонов.

    Спец-значения: `expedition` (жетон текущей экспедиции), `ruins`
    (жетон таинственных руин), `gate` (первая локация с вратами),
    `gate:<знак>` (врата с указанным знаком). Если спец-жетона на поле
    нет — возвращается '' (шаг отработает без локации). Обычные значения
    — id/имя локации (`resolve_location_id`); пустое → `fallback`.
    """
    if isinstance(raw, str) and raw.strip():
        special = _special_location(state, raw)
        if special is not None:
            return special
        return resolve_location_id(state.world, raw)
    return resolve_location_id(state.world, fallback)


def bind_ctx(value: Any, ctx: EffectContext) -> Any:
    """Заменяет ссылки ``$ctx.x`` значениями контекста (рекурсивно).

    Нужно для отложенных шагов (`optional`/`choose_location`): они
    применяются позже, когда исходного контекста уже нет. Ссылки
    `$choice.*` НЕ трогаем — их разрешит ответ игрока.
    """
    if isinstance(value, str):
        if value.startswith("$ctx."):
            return _resolve(value, ctx)
        return value
    if isinstance(value, list):
        return [bind_ctx(item, ctx) for item in value]
    if isinstance(value, dict):
        return {key: bind_ctx(item, ctx) for key, item in value.items()}
    return value


def bind_continuation(value: Any, ctx: EffectContext) -> Any:
    """Привязка ссылок `$ctx.*` для остатка цепочки отложенных шагов.

    Как `bind_ctx`, но НЕразрешившиеся ссылки `$ctx.*` остаются строками:
    их заполнят шаги цепочки, которые выполнятся уже после ответа игрока
    (например, `count` кладёт `ctx.remaining`, а отложенный шаг теряет
    здоровье `"$ctx.remaining"` — 3016 «Бремя алчности»).
    """
    if isinstance(value, str):
        if value.startswith("$ctx."):
            resolved = _resolve(value, ctx)
            return value if resolved is None else resolved
        return value
    if isinstance(value, list):
        return [bind_continuation(item, ctx) for item in value]
    if isinstance(value, dict):
        return {
            key: bind_continuation(item, ctx)
            for key, item in value.items()
        }
    return value


def bind_deferred(
    value: Any, ctx: EffectContext, *, keep: tuple[str, ...] = ()
) -> Any:
    """Привязка ссылок для отложенных шагов ВЛОЖЕННОГО выбора.

    Как `bind_ctx`, но дополнительно подставляет уже выбранные значения
    `$choice.<key>` (кроме ключей нового выбора `keep`). Нужно, когда
    шаги одного pending ставят следующий pending: например, выбор монстра
    (`keep=("monster_token_id",)`) → выбор локации, а шаги локации
    ссылаются на `$choice.monster_token_id` и `$choice.location`.
    Нерезолвящиеся ссылки остаются строками.

    `keep` перечисляет ключи нового выбора, ссылки на которые НЕ
    подставляются: `$choice.<ключ>` и `$ctx.<ключ>` (последние — поля
    контекста, которые заполнит сам выбор: например, «паспорт» монстра
    `monster_toughness` после `choose_monster`, 3032).
    """
    if isinstance(value, str):
        if value.startswith("$ctx."):
            key = value[len("$ctx."):].split(".")[0]
            if key in keep:
                return value
            return _resolve(value, ctx)
        if value.startswith("$choice."):
            key = value[len("$choice."):].split(".")[0]
            if key not in keep:
                resolved = _resolve(value, ctx)
                if resolved is not None:
                    return resolved
        return value
    if isinstance(value, list):
        return [bind_deferred(item, ctx, keep=keep) for item in value]
    if isinstance(value, dict):
        return {
            key: bind_deferred(item, ctx, keep=keep)
            for key, item in value.items()
        }
    return value


# ---------------------------------------------------------------------------
# Цели (target)
# ---------------------------------------------------------------------------


def _target_player_id(step: Any, ctx: EffectContext) -> int:
    """Определяет player_id цели шага/условия по полю target.

    Принимает модель (StepBase/ConditionBase) или dict (совместимость).
    `target` может быть ссылкой `$ctx.x` / `$choice.x` (например,
    ближайший сыщик, найденный `nearest_location`).
    """
    target = (
        step.get("target", "self")
        if isinstance(step, dict)
        else getattr(step, "target", "self")
    )
    if isinstance(target, str) and target.startswith("$"):
        target = _resolve(target, ctx)
        if target is None:
            raise EffectError("Ссылка цели не разрешилась")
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


def apply_effect(
    game: Game,
    effect: dict[str, Any] | None,
    ctx: EffectContext | dict[str, Any] | None = None,
    side: int = 0,
    trigger: EffectTrigger | str | None = None,
) -> dict[str, Any]:
    """Применяет эффект карты целиком (для указанной стороны).

    side=0 — лицевая сторона, side=1 — обратная. Для двусторонних карт
    разметка хранится как {"front": {...}, "back": {...}}; для
    односторонних — плоский {"trigger","steps"} (трактуется как front).

    `trigger` — если задан, выполняются шаги стороны для ЭТОГО триггера
    (основной или из `extra`); нет такого — ничего не делаем.

    `ctx` — EffectContext или обычный dict (совместимость); внутри
    приводится к модели.

    Возвращает {"applied": bool, "log": [...]}. Если эффект пуст/None —
    ничего не делает (applied=False).
    """
    ctx = EffectContext.from_any(ctx)
    if not effect:
        return {"applied": False, "log": []}
    model = _parse_effect(effect)
    side_eff = effect_models.side_of(model, side)
    if trigger is not None:
        steps = effect_models.side_trigger_steps(side_eff, trigger)
    else:
        steps = side_eff.steps if side_eff else []
    if not steps:
        return {"applied": False, "log": []}
    log = apply_steps(game, steps, ctx)
    return {"applied": True, "log": log}


def _parse_effect(effect: dict[str, Any]) -> effect_models.CardEffect:
    """Валидирует dict-эффект в модель (EffectError при ошибке)."""
    try:
        return effect_models.parse_effect(effect)
    except ValidationError as e:
        raise EffectError(
            "Некорректная разметка эффекта: "
            + "; ".join(_model_error_messages(e))
        ) from e


def _parse_step(step: dict[str, Any]) -> effect_models.StepBase:
    """Валидирует dict-шаг в модель (EffectError при ошибке)."""
    try:
        return effect_models.parse_step(step)
    except ValidationError as e:
        raise EffectError(
            "Некорректный шаг эффекта: "
            + "; ".join(_model_error_messages(e))
        ) from e


def apply_steps(
    game: Game,
    steps: list[effect_models.StepBase | dict[str, Any]],
    ctx: EffectContext | dict[str, Any] | None = None,
) -> list[log_models.EffectLogEntry]:
    """Применяет список шагов по порядку. Возвращает лог применения.

    Каждый шаг валидируется в модель (`effect_models.parse_step`);
    кривая разметка → EffectError с понятным сообщением (HTTP 400).

    Если шаг ставит выбор-значение (`kind="item"` — например, `gain_item`
    из резерва с несколькими подходящими картами) или ПРИОСТАНАВЛИВАЕТ
    цепочку (`kind="check_reroll"` — пауза проверки ради выбора
    переброса), оставшиеся шаги цепочки откладываются до ответа игрока
    (`_stop_for_pending`).
    """
    ctx = EffectContext.from_any(ctx)
    log: list[log_models.EffectLogEntry] = []
    raw_steps = list(steps or [])
    for index, raw_step in enumerate(raw_steps):
        step = (
            raw_step
            if isinstance(raw_step, effect_models.StepBase)
            else _parse_step(raw_step)
        )
        before_ids = _pending_ids(game)
        entry = _apply_step(game, step, ctx)
        if entry is not None:
            log.append(entry)
        rest = raw_steps[index + 1:]
        if _stop_for_pending(game, ctx, before_ids, rest):
            # Остаток цепочки отложен до ответа игрока — не выполняем его
            # сейчас (иначе он отработает раньше выбранного значения).
            break
    return log


# Виды выборов-значений, после ответа на которые выполняются отложенные
# шаги: к ним можно дописать остаток цепочки (`_stop_for_pending`).
CONTINUATION_KINDS = ("item", "items")
# Виды выборов, ПРИОСТАНАВЛИВАЮЩИХ цепочку шагов: ответ игрока определит
# итог (например, проверка с выбором переброса кубиков). Остаток цепочки
# откладывается всегда (даже если он пуст — цепочка всё равно встаёт).
PAUSING_KINDS = (
    "check_reroll",
    # Выбор числа/распределения потери: остаток цепочки («а затем …»)
    # выполняется после ответа (3084/3089).
    "loss_split",
    "amount",
    # «Можете …» в середине цепочки (исправление техдолга): остаток
    # цепочки откладывается до ответа и дописывается и в `steps`, и в
    # `else_steps` («в противном случае»).
    "optional",
)


def _pending_ids(game: Game) -> set[str]:
    """id выборов в очереди (для отслеживания новых pending)."""
    from apps.game.engine import reactions

    return {item.id for item in reactions.get_pending_queue(game)}


def _stop_for_pending(
    game: Game, ctx: EffectContext, before_ids: set[str], rest: list[Any]
) -> bool:
    """Останавливает цепочку и откладывает оставшиеся шаги до ответа.

    - `kind="item"` / `kind="items"` (`CONTINUATION_KINDS`): `gain_item` из
      резерва / `discard_items` с `select=true` ставят выбор карты(карт) —
      шаги цепочки ПОСЛЕ него выполняются с выбранным значением
      (дописываем `rest` в `pending.steps`; ссылки `$ctx.*` привязываются
      через `bind_continuation`, `$choice.*` разрешит ответ).
    - `kind="check_reroll"` (`PAUSING_KINDS`): проверка приостановлена
      ради выбора переброса — цепочка встаёт всегда; `rest` тоже
      дописывается в `pending.steps` и выполнится после завершения
      проверки.

    Возвращает True, если цепочку нужно прервать (шаги отложены/ждут).
    """
    from apps.game.engine import reactions

    queue = reactions.get_pending_queue(game)
    new_pausing = [
        item for item in queue
        if item.id not in before_ids and item.kind in PAUSING_KINDS
    ]
    new_values = [
        item for item in queue
        if item.id not in before_ids and item.kind in CONTINUATION_KINDS
    ]
    targets = new_pausing or (new_values if rest else [])
    if not targets:
        return False
    bound = [
        bind_continuation(
            step.model_dump() if hasattr(step, "model_dump") else step, ctx)
        for step in rest
    ]
    attached = False
    for pending in targets:
        if pending.kind == "optional" and bound:
            # При отказе («в противном случае») остаток цепочки тоже
            # должен выполниться — дописываем и в `else_steps`.
            pending.else_steps = list(pending.else_steps) + list(bound)
            reactions.store_pending(game, pending)
        if bound and reactions.append_pending_steps(
                game, pending.id, bound):
            attached = True
    return bool(new_pausing) or attached


def _apply_step(
    game: Game, step: effect_models.StepBase, ctx: EffectContext
) -> log_models.EffectLogEntry | None:
    op = step.op
    if op not in OPS:
        raise EffectError(f"Неизвестная операция эффекта: {op}")

    handler = _HANDLERS.get(op)
    if handler is None:
        raise EffectError(f"Операция не реализована: {op}")
    return handler(game, step, ctx)


# ---------------------------------------------------------------------------
# Обработчики операций
# ---------------------------------------------------------------------------


def _op_restore(game, step: effect_models.RestoreStep, ctx: EffectContext):
    pid = _target_player_id(step, ctx)
    inv = _inv(game, pid)
    before_h, before_s = inv.health, inv.sanity
    health = _amount(step.health, ctx) if step.health is not None else None
    sanity = _amount(step.sanity, ctx) if step.sanity is not None else None
    if health is not None:
        inv.health = _clamp(inv.health + health, 0, inv.max_health)
    if sanity is not None:
        inv.sanity = _clamp(inv.sanity + sanity, 0, inv.max_sanity)
    _save_inv(game, pid, inv)
    return log_models.RestoreLog(
        player_id=pid,
        health=inv.health - before_h,
        sanity=inv.sanity - before_s,
    )


def _op_lose(game, step: effect_models.LoseStep, ctx: EffectContext):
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

    ФАКТИЧЕСКИ потерянные здоровье и рассудок накапливаются в контексте
    (`ctx.lost_health` / `ctx.lost_sanity`): отложенная реакцией потеря
    сюда не входит, потеря сверх текущего запаса считается по факту.
    Нужно для условий вида «сыщик потерял рассудок из-за этого эффекта»
    (`ctx_at_least`, 3018 «Предательская магия»).
    """
    pid = _target_player_id(step, ctx)
    inv = _inv(game, pid)
    # `unpreventable: true` — «эту потерю здоровья нельзя предотвратить»:
    # реакции/страж потерь не предлагаются (3085, 3103).
    guard = None if step.unpreventable else ctx.loss_guard
    deferred: list[str] = []
    lost_health = 0
    lost_sanity = 0

    if step.health is not None:
        amount = _amount(step.health, ctx)
        if amount > 0 and guard is not None and guard("health_lost", amount, pid):
            deferred.append("health")
        else:
            before = inv.health
            inv.health = max(0, inv.health - amount)
            lost_health = before - inv.health
    if step.sanity is not None:
        amount = _amount(step.sanity, ctx)
        if amount > 0 and guard is not None and guard("sanity_lost", amount, pid):
            deferred.append("sanity")
        else:
            before = inv.sanity
            inv.sanity = max(0, inv.sanity - amount)
            lost_sanity = before - inv.sanity
    ctx.lost_health = int(getattr(ctx, "lost_health", 0) or 0) + lost_health
    ctx.lost_sanity = int(getattr(ctx, "lost_sanity", 0) or 0) + lost_sanity

    defeated = inv.health <= 0 or inv.sanity <= 0
    if defeated:
        inv.defeated = True
    _save_inv(game, pid, inv)
    return log_models.LoseLog(
        player_id=pid,
        health=inv.health,
        sanity=inv.sanity,
        defeated=defeated,
        deferred=deferred,
    )


def _op_lose_split(
    game, step: effect_models.LoseSplitStep, ctx: EffectContext
):
    """Потеря здоровья и/или рассудка на выбор игрока (op=lose_split).

    «Теряет столько здоровья и/или рассудка в сумме, сколько выпало»
    (3084 «Мы все умрём!»), «теряет 1 здоровье или 1 рассудок за каждую
    оставшуюся улику» (3089 «Ужасная правда»): ставит `pending
    kind="loss_split"` с `amount` = `step.amount` (может быть ссылкой
    `$ctx.die`/`$ctx.left`); ответ `choice={"health": X, "sanity": Y}`
    (X + Y = amount) применяет отложенный шаг `lose`. Остаток цепочки
    откладывается (`PAUSING_KINDS`) и выполняется после ответа.
    """
    from apps.game.engine import reactions

    pid = _target_player_id(step, ctx)
    amount = max(0, _amount(step.amount, ctx, 0))
    if amount <= 0:
        return log_models.LoseSplitLog(
            player_id=pid, skipped="суммарная потеря 0")
    pending = reactions.build_loss_split_pending(
        game,
        player_id=pid,
        amount=amount,
        steps=[{
            "op": "lose",
            "target": "self",
            "health": "$choice.health",
            "sanity": "$choice.sanity",
        }],
        prompt=step.prompt or (
            "Распределите потерю между здоровьем и/или рассудком"),
        location=ctx.location or None,
        **_deferred_ids(ctx),
    )
    return log_models.LoseSplitLog(
        player_id=pid, amount=amount, pending=True, pending_id=pending.id)


def _op_exchange_health_sanity(
    game, step: effect_models.ExchangeHealthSanityStep, ctx: EffectContext
):
    """Потратить здоровье/рассудок, восстановив столько же другого (Лили).

    Направление (`source`: health/sanity) и количество (`amount`) можно
    задать полями шага или передать в `choice` игрока. Некорректный/
    отсутствующий выбор или нехватка — шаг пропускается (`skipped`).
    Снижение здоровья/рассудка до нуля — выбывает (как `lose`).
    """
    pid = _target_player_id(step, ctx)
    inv = _inv(game, pid)
    source = step.source or _resolve("$choice.source", ctx)
    raw_amount = (
        _resolve(step.amount, ctx) if step.amount is not None
        else _resolve("$choice.amount", ctx)
    )
    if source not in ("health", "sanity"):
        return log_models.ExchangeHealthSanityLog(
            player_id=pid, skipped="не указан источник (health/sanity)")
    try:
        amount = int(raw_amount)
    except (TypeError, ValueError):
        return log_models.ExchangeHealthSanityLog(
            player_id=pid, source=source, skipped="не указано количество")
    if amount <= 0:
        return log_models.ExchangeHealthSanityLog(
            player_id=pid, source=source, amount=amount,
            skipped="количество должно быть положительным")
    available = inv.health if source == "health" else inv.sanity
    if available < amount:
        return log_models.ExchangeHealthSanityLog(
            player_id=pid, source=source, amount=amount,
            skipped="недостаточно здоровья/рассудка")

    restored = 0
    if source == "health":
        inv.health -= amount
        before = inv.sanity
        inv.sanity = _clamp(inv.sanity + amount, 0, inv.max_sanity)
        restored = inv.sanity - before
    else:
        inv.sanity -= amount
        before = inv.health
        inv.health = _clamp(inv.health + amount, 0, inv.max_health)
        restored = inv.health - before
    defeated = inv.health <= 0 or inv.sanity <= 0
    if defeated:
        inv.defeated = True
    _save_inv(game, pid, inv)
    return log_models.ExchangeHealthSanityLog(
        player_id=pid, source=source, amount=amount,
        restored=restored, defeated=defeated)


def _op_prevent_loss(game, step: effect_models.PreventLossStep, ctx: EffectContext):
    """Защита от потери (реакция): уменьшает остаток потери.

    Используется в реакциях on_event («защитить от потери здоровья/
    рассудка»). Пишет в ctx.prevented накопленную защиту; итоговая
    потеря = amount - prevented (см. reactions.resolve).
    """
    amount = step.amount
    ctx.prevented = int(ctx.prevented or 0) + amount
    return log_models.PreventLossLog(
        amount=amount, prevented_total=ctx.prevented)


def _op_bonus_dice(game, step: effect_models.BonusDiceStep, ctx: EffectContext):
    """Пассивка: доп. кубики на проверку (читает хук проверок)."""
    return log_models.BonusDiceLog(
        player_id=int(ctx.player_id or 0), amount=int(step.amount),
        skill=step.skill, scope=step.scope,
        once_per_round=step.once_per_round)


def _op_reallocate_improvements(
    game, step: effect_models.ReallocateImprovementsStep, ctx: EffectContext
):
    """Перераспределить жетоны улучшений навыков (Лола Хейз).

    `spend`/`improve` — {навык: сколько}; можно передать в `choice`
    игрока (`choice.spend`/`choice.improve`). Суммы должны совпадать;
    потратить можно только положительный модификатор навыка, улучшить —
    не выше +2; один и тот же навык нельзя тратить и улучшать сразу.
    Некорректный выбор — шаг пропускается (`skipped`), навыки не меняются.
    """
    pid = _target_player_id(step, ctx)
    inv = _inv(game, pid)
    choice = ctx.choice
    raw_spend = (
        step.spend if step.spend is not None
        else getattr(choice, "spend", None)
    )
    raw_improve = (
        step.improve if step.improve is not None
        else getattr(choice, "improve", None)
    )

    def _clean(raw) -> dict[str, int] | None:
        if not isinstance(raw, dict):
            return None
        out: dict[str, int] = {}
        for key, value in raw.items():
            name = str(key)
            if name not in SKILL_NAMES:
                return None
            try:
                amount = int(value)
            except (TypeError, ValueError):
                return None
            if amount < 0:
                return None
            if amount:
                out[name] = amount
        return out

    def _skip(reason: str):
        return log_models.ReallocateImprovementsLog(
            player_id=pid, skipped=reason)

    spend = _clean(raw_spend)
    improve = _clean(raw_improve)
    if not spend or not improve:
        return _skip("не указано, что тратить и что улучшать")
    if sum(spend.values()) != sum(improve.values()):
        return _skip("суммы потраченных и улучшенных жетонов не совпадают")
    if set(spend) & set(improve):
        return _skip("нельзя одновременно тратить и улучшать один навык")

    # Жетон навыка один и знаковый (±1/±2): «+2»-жетон нельзя разменять на
    # один пункт — он тратится целиком (даёт 2 улучшения). Значит, тратить
    # с навыка можно ровно величину его жетона улучшения.
    for skill, amount in spend.items():
        token = skill_tokens.token_of(inv, skill)
        if token <= 0 or token != amount:
            return _skip(
                f"недостаточно жетонов улучшений или «+2» нельзя "
                f"разменять: {skill}")

    for skill, amount in improve.items():
        if skill_tokens.token_of(inv, skill) + amount > 2:
            return _skip(f"навык нельзя улучшить выше +2: {skill}")

    for skill in spend:
        inv.skill_tokens.pop(skill, None)
    for skill, amount in improve.items():
        _apply_improve_skill(inv, skill, amount)
    skill_tokens.sync_modifiers(inv)
    _save_inv(game, pid, inv)
    return log_models.ReallocateImprovementsLog(
        player_id=pid, spent=spend, improved=improve)


def _op_clue_on_other_condition(game, step, ctx: EffectContext):
    """Пассивка Жаклин: +1 улика за чужое состояние (читает gain_condition)."""
    return log_models.ClueOnOtherConditionLog(player_id=int(ctx.player_id or 0))


def _op_clue_to_sanity(game, step, ctx: EffectContext):
    """Пассивка Нормана: 1 рассудок вместо 1 улики (читает оплата улик)."""
    return log_models.ClueToSanityLog(player_id=int(ctx.player_id or 0))


def _op_remove_debt_once(game, step, ctx: EffectContext):
    """Пассивка Дженни: сброс взятого «Долга» (читает gain_condition)."""
    return log_models.RemoveDebtOnceLog(player_id=int(ctx.player_id or 0))


def _op_move_after_close_gate(game, step, ctx: EffectContext):
    """Пассивка Акачи: перемещение после закрытия врат (читает close_gate)."""
    return log_models.MoveAfterCloseGateLog(player_id=int(ctx.player_id or 0))


def _op_monster_check_cap(
    game, step: effect_models.MonsterCheckCapStep, ctx: EffectContext
):
    """Пассивка: ограничить ужас/ущерб монстра (читает combat)."""
    return log_models.MonsterCheckCapLog(
        player_id=int(ctx.player_id or 0), horror=step.horror,
        damage=step.damage)


def _op_prevent_delay(game, step: effect_models.PreventDelayStep, ctx: EffectContext):
    """Пассивка: сыщика нельзя задержать (читает _op_delay)."""
    return log_models.PreventDelayLog(player_id=int(ctx.player_id or 0))


def _op_double_improve(
    game, step: effect_models.DoubleImproveStep, ctx: EffectContext
):
    """Пассивка: улучшение навыка срабатывает дважды (читает improve_skill)."""
    return log_models.DoubleImproveLog(player_id=int(ctx.player_id or 0))


def _op_clue_reroll(
    game, step: effect_models.ClueRerollStep, ctx: EffectContext
):
    """Пассивка: улика перебрасывает `dice_per_clue` кубиков (Триш).

    Читает хук проверок `effect_hooks.investigator_clue_reroll_dice`.
    """
    return log_models.ClueRerollLog(
        player_id=int(ctx.player_id or 0),
        dice_per_clue=max(1, int(step.dice_per_clue)))


def _op_reroll_dice(
    game, step: effect_models.RerollDiceStep, ctx: EffectContext
):
    """Пассивка: бесплатный переброс кубиков (op=reroll_dice).

    Сам шаг лишь пишет запись лога (`RerollDiceLog`) — её читает
    `effect_hooks.inventory_reroll_entries` при проверке. Переброс
    выполняется ПО ВЫБОРУ игрока после броска (`pending check_reroll`,
    см. `checks.perform_check`/`checks.apply_offer`).
    """
    raw = getattr(step, "amount", 1)
    if raw == "any":
        mode, amount = "any", 0
    elif raw == "match":
        mode, amount = "match", 2
    else:
        mode, amount = "one", max(1, int(raw or 1))
    return log_models.RerollDiceLog(
        player_id=int(ctx.player_id or 0),
        amount=amount if mode == "one" else mode,
        skill=step.skill,
        scope=step.scope,
        once_per_round=step.once_per_round,
    )


def _op_reveal_other_condition(game, step, ctx: EffectContext):
    """Пассивка: «когда другой сыщик берёт состояние, посмотреть оборот
    взятой карты» (op=reveal_other_condition; 955 «Видения»).

    Читает `notify_condition_gained` (как `clue_on_other_condition`).
    """
    return log_models.RevealOtherConditionLog(
        player_id=int(ctx.player_id or 0))


def _op_gain(game, step: effect_models.GainStep, ctx: EffectContext):
    pid = _target_player_id(step, ctx)
    inv = _inv(game, pid)
    gained = {}
    clues = _amount(step.clues, ctx) if step.clues is not None else None
    focus = _amount(step.focus, ctx) if step.focus is not None else None
    resources = _amount(step.resources, ctx) if step.resources is not None else None
    if clues is not None:
        state = _state(game)
        if state.clue_deck is not None:
            from apps.game.engine import tokens

            faces: list[str] = []
            for _ in range(max(0, clues)):
                token = tokens.draw_clue_token(state, rng=ctx.rng)
                faces.append(token.location_id if token is not None else "")
            _save_state(game, state)
            for face in faces:
                inv.inventory.add_clues(1, location=face)
        else:
            inv.inventory.add_clues(clues)
        gained["clues"] = clues
    if focus is not None:
        inv.inventory.add_focus(focus)
        gained["focus"] = focus
    if resources is not None:
        inv.inventory.add_resources(resources)
        gained["resources"] = resources
    _save_inv(game, pid, inv)
    return log_models.GainLog(
        player_id=pid, gained=log_models.GainAmounts(**gained))


def _op_spend(game, step: effect_models.SpendStep, ctx: EffectContext):
    """Потратить улики/собранность/ресурсы (op=spend).

    `clamp: true` — «сбросить сколько есть, но не больше N»: при нехватке
    списывается остаток (может быть 0), ошибки нет (3003/3006). В лог
    пишутся фактические суммы.
    """
    pid = _target_player_id(step, ctx)
    inv = _inv(game, pid)
    clues = _amount(step.clues, ctx) if step.clues is not None else None
    focus = _amount(step.focus, ctx) if step.focus is not None else None
    resources = _amount(step.resources, ctx) if step.resources is not None else None
    spent_clues = 0
    spent_focus = 0
    spent_resources = 0
    if clues is not None:
        if step.clamp:
            clues = min(max(0, clues), inv.inventory.clue_count())
        if clues > 0:
            if plan_clue_payment(
                    game, inv, pid, clues,
                    use_options=ctx.use_options) is None:
                raise EffectError("Недостаточно улик для эффекта")
            spent_clues, _spent_sanity = pay_clues(
                game, inv, pid, clues, use_options=ctx.use_options)
    if focus is not None:
        if step.clamp:
            focus = min(max(0, focus), inv.inventory.focus_count())
        if focus > 0:
            if inv.inventory.focus_count() < focus:
                raise EffectError("Недостаточно собранности для эффекта")
            inv.inventory.spend_focus(focus)
            spent_focus = focus
    if resources is not None:
        if step.clamp:
            resources = min(
                max(0, resources), inv.inventory.resource_count())
        if resources > 0:
            if inv.inventory.resource_count() < resources:
                raise EffectError("Недостаточно ресурсов для эффекта")
            inv.inventory.spend_resources(resources)
            spent_resources = resources
    _save_inv(game, pid, inv)
    return log_models.SpendLog(
        player_id=pid,
        clues=spent_clues,
        focus=spent_focus,
        resources=spent_resources,
    )


def _op_discard_clues(
    game, step: effect_models.DiscardCluesStep, ctx: EffectContext
):
    """Сбросить улики из инвентаря сыщика (op=discard_clues).

    `any: true` — «может сбросить сколько угодно своих улик» (3089):
    ставит `pending kind="amount"` с вариантами 0..сколько улик есть;
    ответ `choice={"amount": N}` выполняет отложенный `spend`. Без `any`
    сбрасывается `count` улик сразу; нехватка — пропуск.
    """
    from apps.game.engine import reactions

    pid = _target_player_id(step, ctx)
    inv = _inv(game, pid)
    have = inv.inventory.clue_count()
    if step.any:
        if have <= 0:
            return log_models.DiscardCluesLog(
                player_id=pid, skipped="нет улик")
        pending = reactions.build_amount_pending(
            game,
            player_id=pid,
            max_amount=have,
            steps=[{
                "op": "spend",
                "target": "self",
                "clues": "$choice.amount",
            }],
            prompt=step.prompt or "Сколько улик сбросить?",
            location=ctx.location or None,
            **_deferred_ids(ctx),
        )
        return log_models.DiscardCluesLog(
            player_id=pid, pending=True, pending_id=pending.id)
    count = max(0, _amount(step.count, ctx, 1))
    if count <= 0:
        return log_models.DiscardCluesLog(player_id=pid, skipped="0 улик")
    if have < count:
        return log_models.DiscardCluesLog(
            player_id=pid, skipped="недостаточно улик")
    if plan_clue_payment(
            game, inv, pid, count, use_options=ctx.use_options) is None:
        return log_models.DiscardCluesLog(
            player_id=pid, skipped="недостаточно улик")
    spent, _spent_sanity = pay_clues(
        game, inv, pid, count, use_options=ctx.use_options)
    _save_inv(game, pid, inv)
    return log_models.DiscardCluesLog(player_id=pid, clues=spent)


def _op_gain_ticket(game, step: effect_models.GainTicketStep, ctx: EffectContext):
    """Получить билет (жетон транспорта) — стартовые предметы и эффекты."""
    pid = _target_player_id(step, ctx)
    inv = _inv(game, pid)
    count = max(1, _amount(step.count, ctx, 1) or 1)
    for _ in range(count):
        inv.inventory.tickets.append(TicketItem(transport=step.transport))
    _save_inv(game, pid, inv)
    return log_models.GainTicketLog(
        player_id=pid, transport=step.transport, count=count)


def _apply_improve_skill(inv: InvestigatorState, skill: str, amount: int = 1) -> int:
    """Улучшает навык: жетон навыка +1 за шаг (потолок +2).

    Жетон один и знаковый (`skill_tokens.improve`): «+1» → «+2», ухудшение
    сначала нейтрализуется. Возвращает нетто-модификатор зеркала
    `skill_modifiers[skill]`.
    """
    skill_tokens.improve(inv, skill, amount)
    return int(inv.skill_modifiers.get(skill, 0) or 0)


def _op_improve_skill(game, step: effect_models.ImproveSkillStep, ctx: EffectContext):
    """Улучшить навык; без `skill` — спросить игрока (pending kind=skill)."""
    from apps.game.engine import effect_hooks, reactions

    pid = _target_player_id(step, ctx)
    amount = _amount(step.amount, ctx, 1) or 1
    # Пассивка double_improve (Лили Чен): улучшение срабатывает дважды.
    if effect_hooks.investigator_has_passive_op(game, pid, "double_improve"):
        amount *= 2
    if step.skill is None:
        pending = reactions.build_skill_pending(
            game, player_id=pid, options=list(SKILL_NAMES), amount=amount,
            prompt="Выберите навык для улучшения",
        )
        return log_models.ImproveSkillLog(
            player_id=pid, amount=amount, pending=True, pending_id=pending.id)
    inv = _inv(game, pid)
    _apply_improve_skill(inv, step.skill, amount)
    _save_inv(game, pid, inv)
    return log_models.ImproveSkillLog(
        player_id=pid, skill=step.skill, amount=amount)


def _op_modify_skill(game, step: effect_models.ModifySkillStep, ctx: EffectContext):
    """Изменение навыка: `+N` — улучшения, `−N` — ухудшения (жетоны ±1/±2).

    Улучшение: жетон +1 за шаг, потолок +2. Ухудшение: жетон −1 за шаг;
    нельзя ухудшить ниже значения 1 и сильнее −2. Жетоны улучшения и
    ухудшения одного навыка нейтрализуют друг друга (`skill_tokens`).
    """
    pid = _target_player_id(step, ctx)
    inv = _inv(game, pid)
    skill = step.skill
    amount = int(_amount(step.amount, ctx) or 0)
    if amount > 0:
        skill_tokens.improve(inv, skill, amount)
    elif amount < 0:
        skill_tokens.worsen(inv, skill, -amount)
    _save_inv(game, pid, inv)
    return log_models.ModifySkillLog(
        player_id=pid, skill=skill, amount=amount)


def _op_lose_improvement(
    game, step: effect_models.LoseImprovementStep, ctx: EffectContext
):
    """Сбросить 1 жетон улучшения навыка (op=lose_improvement; 1218).

    Без `skill` — игрок выбирает навык среди тех, у кого есть жетон
    улучшения (`pending kind="skill"`, `skill_action="lose"`).
    Смягчённо: «+2» → «+1», «+1» → жетон сбрасывается.
    """
    from apps.game.engine import reactions

    pid = _target_player_id(step, ctx)
    inv = _inv(game, pid)
    if step.skill is None:
        options = skill_tokens.improvement_skills(inv)
        if not options:
            return log_models.LoseImprovementLog(player_id=pid)
        pending = reactions.build_skill_pending(
            game, player_id=pid, options=options, amount=1,
            prompt="Выберите навык, жетон улучшения которого сбросить",
            action="lose",
        )
        return log_models.LoseImprovementLog(
            player_id=pid, pending=True, pending_id=pending.id)
    changed = skill_tokens.lose_improvement(inv, step.skill)
    _save_inv(game, pid, inv)
    return log_models.LoseImprovementLog(
        player_id=pid, skill=step.skill, updated=changed)


def _resolve_item_card(step, ctx: EffectContext) -> tuple[int | None, Any]:
    """Определяет карту предмета: `card_id` (в т.ч. ссылка) или `external_id`.

    Возвращает (id карты в БД | None, Card | None). Нужно для
    версионируемой разметки: в файлах эффектов ссылка идёт по
    `card_external_id` (стабильный номер карты), а `card_id` остаётся
    для тестов/точечных случаев.
    """
    card_id = _resolve(getattr(step, "card_id", None), ctx)
    card = None
    if card_id is None:
        external_id = getattr(step, "card_external_id", None)
        if external_id is not None:
            card = Card.objects.filter(external_id=external_id).first()
            card_id = card.id if card is not None else None
    else:
        card = Card.objects.filter(id=int(card_id)).first()
    return (int(card_id) if card_id is not None else None, card)


RESERVE_ITEM_PROMPT = "Выберите карту из резерва"


def _reserve_item_pending(
    game, step: effect_models.GainItemStep, ctx: EffectContext,
    player_id: int, candidates: list,
) -> log_models.GainItemLog:
    """Выбор карты из резерва: `pending kind="item"` (выбор игрока).

    Правило «Получение карты из резерва»: сыщик берёт одну подходящую
    карту НА СВОЙ ВЫБОР. Отложенные шаги — тот же `gain_item`, но с
    `card_id` выбранной карты (`$choice.card_id`); остаток цепочки
    эффекта дописывает `_attach_continuation`. Ответ — `/reaction` с
    `choice={"card_id": N}`.
    """
    from apps.game.engine import reactions

    choices = [
        PendingOption(
            id=str(card.id),
            owner_id=player_id,
            kind="item",
            label=card.name,
            description=card.subtype or "",
            data={
                "card_id": card.id,
                "name": card.name,
                "cost": card.cost,
                "subtype": card.subtype or "",
            },
        )
        for card in candidates
    ]
    template = step.model_dump()
    template["card_id"] = "$choice.card_id"
    steps = [bind_ctx(template, ctx)]
    pending = reactions.build_item_pending(
        game, player_id=player_id, choices=choices, steps=steps,
        prompt=RESERVE_ITEM_PROMPT, location=ctx.location or None,
        **_deferred_ids(ctx),
    )
    return log_models.GainItemLog(
        player_id=player_id,
        pending=True,
        pending_id=pending.id,
        options=[card.id for card in candidates],
    )


def _op_gain_item(game, step: effect_models.GainItemStep, ctx: EffectContext):
    """Получить предмет.

    С конкретной картой (`card_id`/`card_external_id`) карта забирается из
    колоды/сброса/резерва (чтобы не остаться там дублем). Без карты —
    добор из колоды по `name` или фильтрам (`subtype`/`spell_kind`/
    `max_cost`/`from_reserve`). Для заклинаний и состояний дубликат
    (такое имя уже есть) сбрасывается, и карта тянется снова.

    `from_reserve`: подходящих карт в резерве несколько — ставится
    `pending kind="item"` (выбор игрока, см. `_reserve_item_pending`);
    одна — берётся сразу; ни одной — добор из сброса (`from_discard`).
    """
    pid = _target_player_id(step, ctx)
    inv = _inv(game, pid)
    bucket = _item_bucket(step.item_type)
    if step.from_reserve and step.item_type != "asset":
        # Страховка для программных вызовов мимо валидации DSL.
        raise EffectError("Резерв содержит только обычные активы")

    if (step.item_type == "artifact" and not step.skip_passive
            and not _is_explicit_gain(step, ctx)):
        # Пассивка «Когда сыщик должен взять артефакт, вместо этого он
        # может взять артефакт-оружие» (3103 «Вне времени»): предлагаем
        # выбор; ветви помечаются `skip_passive`, чтобы не зациклиться.
        from apps.game.engine import effect_hooks

        if (effect_hooks.ongoing_has_passive_op(game, "artifact_to_weapon")
                and _has_artifact_weapon(game)):
            offer = effect_models.OptionalStep(
                target="self",
                prompt="Взять артефакт-оружие вместо артефакта?",
                steps=[effect_models.GainItemStep(
                    item_type="artifact", subtype="оружие",
                    skip_passive=True)],
                else_steps=[step.model_copy(
                    update={"skip_passive": True})],
            )
            return _op_optional(game, offer, ctx)

    from apps.game.engine.state import (
        draw_item,
        find_card_owner,
        return_card_to_deck,
        take_card_copy_by_name,
        take_card_from_decks,
    )

    card = None
    ref = step.card_id
    is_ref = isinstance(ref, str) and ref.startswith("$")
    card_id, explicit_card = _resolve_item_card(step, ctx)
    # Ссылка `$choice.x` без переданного выбора — это «запасной вариант»:
    # ищем карту по фильтрам, как без явного id (как в discard_item).
    explicit = (
        (ref is not None and not is_ref)
        or step.card_external_id is not None
        or (is_ref and explicit_card is not None)
    )
    # Флаги `from_reserve`/`from_discard` ОГРАНИЧИВАЮТ источники:
    # только резерв и/или только сброс (колоду не трогаем).
    restricted_sources = bool(step.from_reserve or step.from_discard)
    if explicit:
        card = explicit_card
        if card is None:
            return log_models.GainItemLog(
                player_id=pid, skipped="карта не найдена",
                card_name=step.name or "")
        if restricted_sources:
            from apps.game.engine.state import (
                CARD_TYPE_ITEMS, take_card_from_sources,
            )

            if CARD_TYPE_ITEMS.get(card.card_type or "") != step.item_type:
                return log_models.GainItemLog(
                    player_id=pid, skipped="карта другого вида",
                    card_id=card.id, card_name=card.name)
            if step.subtype and not traits.parse_traits(
                    card.subtype).matches(step.subtype):
                return log_models.GainItemLog(
                    player_id=pid, skipped="карта не подходит по признаку",
                    card_id=card.id, card_name=card.name)
            taken = take_card_from_sources(
                game, card,
                reserve=bool(step.from_reserve and step.item_type == "asset"),
                discard=step.from_discard,
                rng=ctx.rng,
            )
            if not taken:
                return log_models.GainItemLog(
                    player_id=pid, skipped="карта не в резерве или сбросе",
                    card_id=card.id, card_name=card.name)
        else:
            # Правило «Получение определённой карты»: забираем из резерва,
            # затем колоды, затем сброса. Если конкретный экземпляр
            # недоступен (у другого сыщика), ищем другую копию по имени.
            taken = take_card_from_decks(game, card, rng=ctx.rng)
            if not taken:
                twin = take_card_copy_by_name(game, card, rng=ctx.rng)
                if twin is not None:
                    card = twin
                    card_id = twin.id
                    taken = True
            if not taken:
                owner = find_card_owner(game, card.id)
                if owner == pid:
                    reason = "карта уже у сыщика"
                elif owner is not None:
                    reason = "карта у другого сыщика"
                else:
                    reason = "карта не найдена в колодах"
                return log_models.GainItemLog(
                    player_id=pid, skipped=reason,
                    card_id=card.id, card_name=card.name,
                    owner_player_id=owner)
    else:
        from apps.game.engine.state import (
            ITEM_DECK_ATTRS, draw_from_discard, load_game_state,
        )
        if restricted_sources:
            drawn = None
            if step.from_reserve and step.item_type == "asset":
                from apps.game.engine.state import (
                    reserve_candidates, take_card_from_sources,
                )

                candidates = reserve_candidates(
                    game,
                    name=step.name or None,
                    subtype=step.subtype or None,
                    max_cost=step.max_cost,
                )
                if len(candidates) > 1:
                    # Правило «Получение карты из резерва»: сыщик берёт
                    # одну подходящую карту НА СВОЙ ВЫБОР.
                    return _reserve_item_pending(
                        game, step, ctx, pid, candidates)
                if candidates:
                    drawn = candidates[0]
                    take_card_from_sources(
                        game, drawn, reserve=True, rng=ctx.rng)
            if drawn is None and step.from_discard:
                drawn = draw_from_discard(
                    game, step.item_type,
                    name=step.name or None,
                    subtype=step.subtype or None,
                    spell_kind=step.spell_kind,
                    max_cost=step.max_cost,
                    rng=ctx.rng,
                )
            if drawn is None:
                return log_models.GainItemLog(
                    player_id=pid,
                    skipped="нет подходящей карты в резерве или сбросе")
            card = drawn
            card_id = drawn.id
        else:
            # Сколько попыток: карт в колоде/сбросе + запас (дубликаты
            # заклинаний/состояний сбрасываются и тянутся снова; если у
            # сыщика уже все копии — карту он не получает).
            attempts = MAX_DUPLICATE_DRAWS
            deck_attr = ITEM_DECK_ATTRS.get(step.item_type)
            if deck_attr:
                deck = getattr(load_game_state(game), deck_attr)
                attempts = (
                    len(deck.cards) + len(deck.discard) + MAX_DUPLICATE_DRAWS)
            for _ in range(max(1, attempts)):
                drawn = draw_item(
                    game,
                    step.item_type,
                    name=step.name or None,
                    subtype=step.subtype or None,
                    spell_kind=step.spell_kind,
                    max_cost=step.max_cost,
                    from_reserve=step.from_reserve,
                    rng=ctx.rng,
                )
                if drawn is None:
                    break
                if (step.item_type in ("spell", "condition")
                        and _is_duplicate_item(
                            game, pid, inv, bucket, drawn)):
                    # «Не более одного экземпляра каждого»: дубликат в сброс,
                    # тянем следующую карту.
                    return_card_to_deck(game, drawn, rng=ctx.rng)
                    continue
                card = drawn
                card_id = drawn.id
                break
            if card is None:
                return log_models.GainItemLog(
                    player_id=pid,
                    skipped="колода пуста или все карты уже есть у сыщика")

    name = step.name or (card.name if card is not None else "")
    subtype = getattr(card, "subtype", "") if card is not None else ""
    item = make_card_item(
        step.item_type, card_id=card_id, name=name, subtype=subtype or "")
    getattr(inv.inventory, bucket).append(item)
    _save_inv(game, pid, inv)
    if step.store_as and card_id is not None:
        # id полученной карты в контекст (3096: «взять 2 задачи … и
        # сбросить 1 из них»).
        setattr(ctx, step.store_as, int(card_id))
    return log_models.GainItemLog(
        player_id=pid, item=item, card_id=card_id, card_name=name)


def _is_explicit_gain(step, ctx: EffectContext) -> bool:
    """Запрошена ли в `gain_item` конкретная карта (id/внешний id/выбор).

    Нужно, чтобы пассивка «артефакт → артефакт-оружие» (3103) не трогала
    выдачу конкретной карты по id и не зацикливалась.
    """
    ref = step.card_id
    if ref is not None and not (isinstance(ref, str) and ref.startswith("$")):
        return True
    if step.card_external_id is not None:
        return True
    if isinstance(ref, str) and ref.startswith("$"):
        return _resolve_item_card(step, ctx)[0] is not None
    return False


def _has_artifact_weapon(game) -> bool:
    """Есть ли в колоде/сбросе артефактов артефакт с признаком «оружие»."""
    state = _state(game)
    deck = state.artifact_deck
    if deck is None:
        return False
    for card_id in list(deck.cards) + list(deck.discard):
        card = Card.objects.filter(id=card_id).first()
        if card is not None and traits.parse_traits(
                card.subtype or "").matches("Оружие"):
            return True
    return False


def _item_subtype(item) -> str:
    """Признак предмета инвентаря; если пуст — берём из карты в БД.

    Нужно для фильтров по категории (`discard_condition subtype`,
    `discard_item subtype`, цена `optional`): старые/тестовые предметы
    могли быть добавлены без `subtype`, но карта в БД его знает.
    """
    raw = (
        getattr(item, "subtype", "")
        if not isinstance(item, dict)
        else item.get("subtype", "")
    )
    if raw:
        return raw
    card_id = (
        getattr(item, "card_id", None)
        if not isinstance(item, dict)
        else item.get("card_id")
    )
    if card_id:
        card = Card.objects.filter(id=card_id).first()
        if card is not None:
            return card.subtype or ""
    return ""


def _item_matches(item, query: str | None) -> bool:
    """Совпадает ли предмет с фильтром по признаку (с fallback из карты)."""
    return traits.parse_traits(_item_subtype(item)).matches(query)


def _item_magical(item, bucket: str) -> bool:
    """Волшебное ли имущество: заклинание или предмет с признаком «волшебный».

    «Волшебное имущество» (3086 «Разрушительная магия») — все заклинания
    (корзина `spells`) и карты-предметы с признаком «волшебный»
    (`traits.parse_traits(...).magical`).
    """
    if bucket == "spells":
        return True
    return bool(traits.parse_traits(_item_subtype(item)).magical)


def _has_item_named(inv: InvestigatorState, bucket: str, name: str) -> bool:
    """Есть ли у сыщика карта с таким именем в корзине (дубликат)."""
    return any(
        item.name.strip() == name.strip()
        for item in getattr(inv.inventory, bucket)
    )


def _is_duplicate_item(
    game: Game, pid: int, inv: InvestigatorState, bucket: str, card: Card
) -> bool:
    """Дубликат заклинания/состояния у сыщика («не более 1 экземпляра»).

    Состояния сравниваются по коду типа (`meta.code` — стабильнее имени:
    одно состояние из разных дополнений может называться по-разному),
    заклинания — по имени (копии одной карты имеют одно имя).
    """
    if bucket == "conditions":
        from apps.game.engine.state import condition_code, has_condition_code

        code = condition_code(card)
        if code and has_condition_code(game, pid, code):
            return True
    return _has_item_named(inv, bucket, card.name)


def _op_discard_item(game, step: effect_models.DiscardItemStep, ctx: EffectContext):
    pid = _target_player_id(step, ctx)
    inv = _inv(game, pid)
    bucket = _item_bucket(step.item_type)
    lst = getattr(inv.inventory, bucket)
    card_ref = step.card_id
    is_ref = isinstance(card_ref, str) and card_ref.startswith("$")
    # Фиксированный id/external_id — строго; ссылка $choice.* может не
    # разрешиться (выбор не передан) → детерминированный запасной вариант.
    explicit = ((card_ref is not None and not is_ref)
                or step.card_external_id is not None)
    card_id, card = _resolve_item_card(step, ctx)
    removed = None
    if explicit and card_id is not None:
        found = next((x for x in lst if x.card_id == card_id), None)
        if found:
            lst.remove(found)
            removed = found
        # Явная карта не найдена/не у сыщика — ничего не сбрасываем.
    elif not explicit:
        if card_id is not None:
            found = next((x for x in lst if x.card_id == card_id), None)
            if found:
                lst.remove(found)
                removed = found
        elif step.subtype:
            # «Сбросьте 1 актива-союзника / заклинание-Ореол»: последний
            # подходящий по признаку.
            for item in reversed(lst):
                if _item_matches(item, step.subtype):
                    lst.remove(item)
                    removed = item
                    break
        elif lst:
            # Без id/подтипа (или выбор не передан) — последний предмет.
            removed = lst.pop()
    _save_inv(game, pid, inv)
    if removed is not None:
        # Карта уходит в сброс/замешивается в колоду по правилам
        from apps.game.engine.state import return_card_to_deck

        card = card or Card.objects.filter(id=removed.card_id).first()
        if card is not None:
            return_card_to_deck(game, card, rng=ctx.rng)
    return log_models.DiscardItemLog(player_id=pid)


def _item_bucket(item_type: str) -> str:
    """Корзина инвентаря для вида предмета (`state_models.ITEM_BUCKETS`)."""
    bucket = ITEM_BUCKETS.get(item_type)
    if bucket is None:
        raise EffectError(f"Неизвестный тип предмета: {item_type}")
    return bucket


def _item_buckets_for(item_type: str | None) -> tuple[str, ...]:
    """Корзины для поиска предметов: вид задан — одна, иначе все карты-предметы.

    Без `item_type` ищем по активам, уникальным активам, заклинаниям и
    артефактам (`state_models.ITEM_CARD_BUCKETS`) — так «вещи» находятся и
    среди активов, и среди артефактов.
    """
    if item_type:
        return (_item_bucket(item_type),)
    return ITEM_CARD_BUCKETS


ITEMS_PROMPT = "Выберите предметы (можно ни одного)"


def _op_discard_items(game, step: effect_models.DiscardItemsStep, ctx: EffectContext):
    """Сбросить несколько предметов (op=discard_items).

    `select=true` — множественный выбор игрока (`pending kind="items"`,
    ответ `choice={"card_ids": [...]}`, пустой список допустим): в очередь
    встаёт выбор подходящих предметов инвентаря, а отложенным шагом —
    сам сброс выбранных карт (`card_ids="$choice.card_ids"`). Остаток
    цепочки эффекта выполняется после ответа (`CONTINUATION_KINDS`).

    `magical: true` — только волшебное имущество (3086); `count` — сколько
    карт сбросить (при `select` — выбрать РОВНО столько; 3086); `card_ids`
    при `select` сужает круг кандидатов; `all: true` — без выбора
    сбрасываются все подходящие (3159). `store_as` (+ `store_item_type`) —
    положить в контекст число сброшенных карт вида `store_item_type` (3086:
    «повысьте безысходность на 1 за каждый сброшенный артефакт»).

    Без `select` сбрасываются карты из `card_ids` (список id или ссылка
    на список выбора). Сброшенные карты возвращаются в колоду по правилам
    сброса (`return_card_to_deck`).
    """
    pid = _target_player_id(step, ctx)
    inv = _inv(game, pid)
    buckets = _item_buckets_for(step.item_type)

    def _candidate_ok(item, bucket: str) -> bool:
        """Подходит ли предмет под фильтры шага (признак/волшебство)."""
        return (
            _item_matches(item, step.subtype)
            and (not step.magical or _item_magical(item, bucket))
        )

    candidates: list = []
    if step.select:
        from apps.game.engine import reactions

        allowed_ids: set[int] | None = None
        if step.card_ids is not None:
            allowed_ids = set(_card_id_list(step.card_ids, ctx))
        candidates = [
            item
            for bucket in buckets
            for item in getattr(inv.inventory, bucket)
            if _candidate_ok(item, bucket)
            and (allowed_ids is None or int(item.card_id) in allowed_ids)
        ]
        required = 0
        if step.count is not None:
            required = max(0, _amount(step.count, ctx, 0))
        if not candidates:
            if step.store_as:
                setattr(ctx, step.store_as, 0)
            return log_models.DiscardItemsLog(player_id=pid)
        if not (required and len(candidates) <= required):
            choices = [
                PendingOption(
                    id=str(item.card_id),
                    owner_id=pid,
                    kind="item",
                    label=item.name,
                    description=item.subtype or "",
                    data={
                        "card_id": item.card_id,
                        "name": item.name,
                        "subtype": item.subtype or "",
                    },
                )
                for item in candidates
            ]
            continuation: dict[str, Any] = {
                "op": "discard_items",
                "target": "self",
                "card_ids": "$choice.card_ids",
            }
            if step.item_type:
                continuation["item_type"] = step.item_type
            if step.subtype:
                continuation["subtype"] = step.subtype
            if step.magical:
                continuation["magical"] = True
            if step.store_as:
                continuation["store_as"] = step.store_as
            if step.store_item_type:
                continuation["store_item_type"] = step.store_item_type
            pending = reactions.build_items_pending(
                game,
                player_id=pid,
                choices=choices,
                steps=[continuation],
                prompt=step.prompt or ITEMS_PROMPT,
                location=ctx.location or None,
                required_count=required,
                **_deferred_ids(ctx),
            )
            return log_models.DiscardItemsLog(
                player_id=pid,
                pending=True,
                pending_id=pending.id,
                options=[item.card_id for item in candidates],
            )

    if step.select:
        # Выбирать не из чего (кандидатов не больше нужного числа) —
        # сбрасываем их сразу (3086: половина от одного имущества).
        card_ids = [int(item.card_id) for item in candidates[:required]]
    elif step.all and step.card_ids is None:
        # «Сбрасывает все свои вещи» (3159 «Переменчивая фортуна»):
        # сбрасываются ВСЕ подходящие предметы инвентаря без выбора.
        card_ids = [
            int(item.card_id)
            for bucket in buckets
            for item in getattr(inv.inventory, bucket)
            if _candidate_ok(item, bucket)
        ]
    else:
        card_ids = _card_id_list(step.card_ids, ctx)
    bucket_to_type = {bucket: key for key, bucket in ITEM_BUCKETS.items()}
    removed: list[int] = []
    removed_types: list[str] = []
    for card_id in card_ids:
        for bucket in buckets:
            lst = getattr(inv.inventory, bucket)
            found = next(
                (x for x in lst
                 if int(x.card_id) == card_id
                 and _candidate_ok(x, bucket)),
                None,
            )
            if found is not None:
                lst.remove(found)
                removed.append(int(found.card_id))
                removed_types.append(bucket_to_type.get(bucket, ""))
                break
    _save_inv(game, pid, inv)
    if step.store_as:
        if step.store_item_type:
            stored = sum(
                1 for item_type in removed_types
                if item_type == step.store_item_type)
        else:
            stored = len(removed)
        setattr(ctx, step.store_as, stored)
    if removed:
        from apps.game.engine.state import return_card_to_deck

        for card_id in removed:
            card = Card.objects.filter(id=card_id).first()
            if card is not None:
                return_card_to_deck(game, card, rng=ctx.rng)
    return log_models.DiscardItemsLog(player_id=pid, card_ids=removed)


def _card_id_list(value: Any, ctx: EffectContext) -> list[int]:
    """Список id карт из значения разметки (ссылка на список/одиночный id).

    `"$choice.card_ids"` (список выбора игрока), список id или один id.
    Нечисловые элементы и нерезолвящиеся ссылки отбрасываются.
    """
    resolved = _resolve(value, ctx)
    if resolved is None:
        return []
    items = list(resolved) if isinstance(resolved, (list, tuple)) else [resolved]
    out: list[int] = []
    for item in items:
        # Список может состоять из ссылок `$ctx.*` (3096: id взятых задач).
        if isinstance(item, str) and item.startswith("$"):
            item = _resolve(item, ctx)
        try:
            out.append(int(item))
        except (TypeError, ValueError):
            continue
    return out


def _op_gain_condition(game, step: effect_models.GainConditionStep, ctx: EffectContext):
    """Получить состояние из колоды (по коду/категории или случайное).

    Дубликат (состояние с тем же кодом типа `meta.code` — а для старых
    состояний без кода по имени — уже есть у сыщика) сбрасывается и карта
    тянется снова: «не более одного экземпляра каждого». Взаимная замена
    «Благословение» ↔ «Проклятие» — тоже по коду типа.
    """
    pid = _target_player_id(step, ctx)
    inv = _inv(game, pid)
    from apps.game.engine.state import (
        condition_code,
        draw_condition,
        load_game_state,
        return_card_to_deck,
        take_card_from_decks,
    )

    card = None
    if step.card_id is not None:
        card = Card.objects.filter(id=step.card_id).first()
        if card is None:
            raise EffectError("Карта состояния не найдена")
        take_card_from_decks(game, card, rng=ctx.rng)
        if _find_condition(
                inv, code=condition_code(card), name=card.name) is not None:
            return_card_to_deck(game, card, rng=ctx.rng)
            card = None
    else:
        deck = load_game_state(game).condition_deck
        attempts = (
            len(deck.cards) + len(deck.discard) + MAX_DUPLICATE_DRAWS)
        for _ in range(max(1, attempts)):
            drawn = draw_condition(
                game, code=step.code,
                subtype=step.subtype or None, rng=ctx.rng)
            if drawn is None:
                break
            if _find_condition(
                    inv, code=condition_code(drawn),
                    name=drawn.name) is not None:
                return_card_to_deck(game, drawn, rng=ctx.rng)
                continue
            card = drawn
            break

    if card is None:
        # Колода пуста или все подходящие карты уже у сыщика — без изменений.
        return log_models.GainConditionLog(player_id=pid, name=step.name)

    name = card.name
    code = condition_code(card)
    # Взаимная замена: Благословение и Проклятие гасят друг друга
    replaced = None
    opposite = MUTUALLY_EXCLUSIVE_CODES.get(code)
    if opposite:
        opposite_code, opposite_name = opposite
        found = _find_condition(
            inv, code=opposite_code, name=opposite_name)
        if found is not None:
            inv.inventory.conditions.remove(found)
            replaced = found.name
    if _find_condition(inv, code=code, name=name) is None:
        inv.inventory.add_condition(
            name, card_id=card.id, subtype=card.subtype or "", code=code)
    _save_inv(game, pid, inv)
    clue_offers, debt_offers, reveal_offers = notify_condition_gained(
        game, pid, card, rng=ctx.rng)
    return log_models.GainConditionLog(
        player_id=pid, name=name, replaced=replaced,
        clue_offers=clue_offers, debt_offers=debt_offers,
        reveal_offers=reveal_offers)


def _is_debt_card(card: Card) -> bool:
    """Карта — состояние «Долг» (по коду `meta.code` или имени)."""
    from apps.game.engine.state import condition_code

    if condition_code(card) == "debt":
        return True
    return (card.name or "").strip().lower() == "долг"


def notify_condition_gained(
    game: Game, target_pid: int, card: Card, *, rng=None
) -> tuple[list[int], list[int], list[int]]:
    """Пассивки-наблюдатели за получением состояния — задают вопрос игроку.

    - Жаклин (`clue_on_other_condition`): раз в раунд, когда ДРУГОЙ сыщик
      берёт состояние (кроме обычных, признак не «обычный»), ей ставится
      `pending kind="optional"` с предложением посмотреть оборот карты
      (`reveal_card_id`) и получить 1 улику; пассивка отмечается
      использованной только при согласии;
    - Дженни (`remove_debt_once`): раз в раунд, когда кто-либо (она или
      другой) берёт «Долг», ей ставится `pending kind="optional"` с
      предложением сбросить это состояние;
    - 955 «Видения» (`reveal_other_condition`, пассивка КАРТЫ инвентаря):
      раз в раунд, когда ДРУГОЙ сыщик берёт состояние (кроме обычных),
      ставится `pending kind="optional"` — посмотреть оборот взятой карты
      (`reveal_card_id`), затем перевернуть карту-источник
      (`flip_self` с `apply_back`).

    Возвращает (кому задан вопрос по улике, кому — по «Долгу», кому —
    посмотреть оборот взятой карты).
    """
    from apps.game.engine import effect_hooks, reactions

    clue_offers: list[int] = []
    debt_offers: list[int] = []
    reveal_offers: list[int] = []
    subtype = card.subtype or ""
    is_common = (
        traits.ItemSubtype.COMMON.value
        in traits.parse_traits(subtype).subtypes
    )
    is_debt = _is_debt_card(card)
    state = _state(game)
    for owner_id in list(state.investigators.keys()):
        owner = state.investigators.get(owner_id)
        if owner is None or owner.defeated:
            continue
        oid = int(owner_id)
        ops = effect_hooks.investigator_passive_ops(game, oid)
        inv_ops = effect_hooks.inventory_passive_ops(game, oid)
        if (not is_common and oid != int(target_pid)
                and "clue_on_other_condition" in ops
                and not passive_was_used(game, oid, "clue_on_other_condition")
                and not reactions.has_pending_passive(
                    game, oid, "clue_on_other_condition")):
            reactions.build_optional_pending(
                game, player_id=oid,
                steps=[{"op": "gain", "target": "self", "clues": 1}],
                prompt=(
                    f"Другой сыщик взял состояние «{card.name}». "
                    "Посмотреть оборот карты и получить 1 улику?"
                ),
                location=owner.location_id,
                passive_op="clue_on_other_condition",
                reveal_card_id=card.id,
            )
            clue_offers.append(oid)
        if (is_debt and "remove_debt_once" in ops
                and not passive_was_used(game, oid, "remove_debt_once")
                and not reactions.has_pending_passive(
                    game, oid, "remove_debt_once")):
            reactions.build_optional_pending(
                game, player_id=oid,
                steps=[{"op": "discard_condition", "target": int(target_pid),
                        "name": card.name}],
                prompt="Сбросить только что взятое состояние «Долг»?",
                location=owner.location_id,
                passive_op="remove_debt_once",
            )
            debt_offers.append(oid)
        if (not is_common and oid != int(target_pid)
                and "reveal_other_condition" in inv_ops
                and not passive_was_used(
                    game, oid, "reveal_other_condition")
                and not reactions.has_pending_passive(
                    game, oid, "reveal_other_condition")):
            sources = effect_hooks.inventory_passive_steps(
                game, oid, "reveal_other_condition")
            if sources:
                source_card_id = int(sources[0][0])
                reactions.build_optional_pending(
                    game, player_id=oid,
                    steps=[{"op": "flip_self", "apply_back": True}],
                    prompt=(
                        f"Другой сыщик взял состояние «{card.name}». "
                        "Посмотреть оборот карты и перевернуть эту карту?"
                    ),
                    location=owner.location_id,
                    passive_op="reveal_other_condition",
                    reveal_card_id=card.id,
                    source_card_id=source_card_id,
                )
                reveal_offers.append(oid)
    return clue_offers, debt_offers, reveal_offers


def _op_discard_condition(game, step: effect_models.DiscardConditionStep, ctx: EffectContext):
    """Сбросить состояние по имени или категории (`subtype`).

    Карта состояния возвращается в колоду по правилам сброса (двусторонние
    замешиваются, остальные — в сброс). По умолчанию цель — `self`.
    """
    pid = _target_player_id(step, ctx)
    inv = _inv(game, pid)
    name = _resolve(step.name, ctx) or ""
    if not name and not step.subtype and step.select:
        # «Сбросьте 1 состояние» — игрок сам выбирает, какое (3013)
        from apps.game.engine import reactions

        options = inv.inventory.condition_names()
        if not options:
            return log_models.DiscardConditionLog(player_id=pid)
        continuation = {
            "op": "discard_condition", "name": "$choice.condition",
            "target": "self",
        }
        pending = reactions.build_condition_pending(
            game, player_id=pid, options=options, steps=[continuation],
            prompt="Какое состояние сбросить?",
            location=ctx.location or None,
            **_deferred_ids(ctx),
        )
        return log_models.DiscardConditionLog(
            player_id=pid, pending=True, pending_id=pending.id)
    removed_item = None
    if not name and step.subtype:
        for item in reversed(inv.inventory.conditions):
            if _item_matches(item, step.subtype):
                name = item.name
                removed_item = item
                break
    elif name:
        removed_item = next(
            (c for c in inv.inventory.conditions if c.name == name), None)
    if name:
        inv.inventory.remove_condition(name)
    _save_inv(game, pid, inv)
    if removed_item is not None and removed_item.card_id:
        card = Card.objects.filter(id=removed_item.card_id).first()
        if card is not None:
            from apps.game.engine.state import return_card_to_deck

            return_card_to_deck(game, card, rng=ctx.rng)
    return log_models.DiscardConditionLog(player_id=pid, name=name)


def _op_move(game, step: effect_models.MoveStep, ctx: EffectContext):
    """Перемещает сыщика (op=move): в `to_location` или случайную локацию.

    `random_location` — локация по правилу «Случайные локации»
    (`mythos.random_location`: верхний жетон банка улик). Если банк и
    сброс улик пусты — локацию выбирает ведущий (pending `kind="location"`
    с шагом перемещения).
    """
    pid = _target_player_id(step, ctx)
    inv = _inv(game, pid)
    if step.random_location:
        from apps.game.engine import mythos

        to_location = mythos.random_location(game, rng=ctx.rng) or ""
        if not to_location:
            mythos.lead_location_pending(
                game,
                prompt="Выберите локацию для перемещения",
                steps=[bind_ctx(
                    {"op": "move", "target": "$ctx.player_id",
                     "to_location": "$choice.location"}, ctx)],
            )
            return log_models.MoveLog(
                player_id=pid, from_location=inv.location_id,
                to_location=inv.location_id)
    else:
        to_location = resolve_location_id(
            _state(game).world, _resolve(step.to_location, ctx)
        )
    if not to_location:
        raise EffectError("Не указана целевая локация для перемещения")
    old = inv.location_id
    inv.location_id = to_location
    _save_inv(game, pid, inv)
    return log_models.MoveLog(
        player_id=pid, from_location=old, to_location=to_location)


def _op_delay(game, step, ctx):
    pid = _target_player_id(step, ctx)
    from apps.game.engine import effect_hooks
    if effect_hooks.investigator_has_passive_op(
            game, pid, "prevent_delay"):
        return log_models.DelayLog(player_id=pid, prevented=True)
    inv = _inv(game, pid)
    inv.delayed = True
    _save_inv(game, pid, inv)
    return log_models.DelayLog(player_id=pid)


def _op_defeat(game, step, ctx):
    pid = _target_player_id(step, ctx)
    inv = _inv(game, pid)
    inv.defeated = True
    _save_inv(game, pid, inv)
    return log_models.DefeatLog(player_id=pid)


def _check_branch_continuation(step: effect_models.CheckStep) -> dict[str, Any]:
    """Шаг-продолжение паузной проверки `op=check` (ветвление по успехам).

    После ответа игрока проверка завершается и в контексте будет
    `ctx.successes`; `check_by_successes` с `use_ctx_successes` выбирает
    ветку `then`/`else` как обычный `check`.
    """
    branches: list[dict[str, Any]] = []
    if step.else_steps:
        branches.append({
            "min": 0, "max": 0,
            "steps": [s.model_dump() for s in step.else_steps],
        })
    branches.append({
        "min": 1,
        "steps": [s.model_dump() for s in step.then],
    })
    return {
        "op": "check_by_successes",
        "skill": step.skill,
        "use_ctx_successes": True,
        "branches": branches,
    }


def _op_check(game, step: effect_models.CheckStep, ctx: EffectContext):
    """Проверка навыка с ветвлением (op=check).

    При паузе на выбор перебросов (`checks.perform_check` вернул
    `pending`) ветвление откладывается до ответа игрока: в
    `pending.steps` кладётся `check_by_successes` с `use_ctx_successes`.
    """
    pid = _target_player_id(step, ctx)
    from apps.game.engine import checks, reactions

    # Единая точка проверок: бонусы пассивок/имущества, строгий optional
    # перебросов (см. engine/checks.py).
    outcome = checks.perform_check(
        game, pid, step.skill,
        modifier=step.modifier,
        rerolls=step.rerolls,
        use_options=ctx.use_options,
        rng=ctx.rng,
        location=ctx.location or None,
        source_card_id=ctx.source_card_id,
        ongoing_card_id=ctx.ongoing_card_id,
        adventure_card_id=ctx.adventure_card_id,
    )
    if outcome.pending is not None:
        reactions.append_pending_steps(
            game, outcome.pending.id, [_check_branch_continuation(step)])
        state = outcome.pending.check
        successes = (
            dice_mod.count_successes(state.dice, state.success_min)
            if state is not None else 0
        )
        return log_models.CheckLog(
            skill=step.skill,
            dice_count=int(state.dice_count) if state is not None else 0,
            successes=successes,
            passed=successes > 0,
            clues_spent=0,
            pending=True,
            pending_id=outcome.pending.id,
        )
    check = outcome.check
    # Сохраняем успехи в контексте: оборот карты (flip_self + apply_back)
    # может использовать их через check_by_successes(use_ctx_successes).
    ctx.successes = check.successes
    branch = step.then if check.passed else step.else_steps
    sub_log = apply_steps(game, branch, ctx)
    return log_models.CheckLog(
        skill=step.skill,
        dice_count=check.dice_count,
        successes=check.successes,
        passed=check.passed,
        clues_spent=check.clues_spent,
        branch=sub_log,
    )


def _op_check_by_successes(
    game, step: effect_models.CheckBySuccessesStep, ctx: EffectContext
):
    """Ветвление по числу успехов (op=check_by_successes).

    `use_ctx_successes` берёт успехи уже сделанной проверки (например,
    проверки лица карты). При паузе на выбор перебросов ветвление
    откладывается: в `pending.steps` кладётся тот же шаг с
    `use_ctx_successes=True` (после ответа в контексте будут итоговые
    успехи).
    """
    pid = _target_player_id(step, ctx)
    skill = step.skill
    modifier = step.modifier
    clues_spent = 0
    if step.use_ctx_successes and ctx.successes is not None:
        successes = int(ctx.successes)
    else:
        from apps.game.engine import checks, reactions

        outcome = checks.perform_check(
            game, pid, skill,
            modifier=modifier,
            use_options=ctx.use_options,
            rng=ctx.rng,
            location=ctx.location or None,
            source_card_id=ctx.source_card_id,
            ongoing_card_id=ctx.ongoing_card_id,
            adventure_card_id=ctx.adventure_card_id,
        )
        if outcome.pending is not None:
            continuation = step.model_dump()
            continuation["use_ctx_successes"] = True
            reactions.append_pending_steps(
                game, outcome.pending.id, [continuation])
            state = outcome.pending.check
            successes = (
                dice_mod.count_successes(state.dice, state.success_min)
                if state is not None else 0
            )
            return log_models.CheckBySuccessesLog(
                skill=skill,
                successes=successes,
                clues_spent=0,
                pending=True,
                pending_id=outcome.pending.id,
            )
        successes = outcome.check.successes
        clues_spent = outcome.check.clues_spent
    chosen_steps: list[effect_models.StepBase | dict[str, Any]] = []
    for branch in step.branches:
        lo = int(branch.min or 0)
        hi = branch.max
        if successes >= lo and (hi is None or successes <= int(hi)):
            chosen_steps = branch.steps
            break
    sub_log = apply_steps(game, chosen_steps, ctx)
    return log_models.CheckBySuccessesLog(
        skill=skill,
        successes=successes,
        clues_spent=clues_spent,
        branch=sub_log,
    )


def _op_if(game, step: effect_models.IfStep, ctx: EffectContext):
    ok = evaluate_condition(game, step.condition, ctx)
    branch = step.then if ok else step.else_steps
    sub_log = apply_steps(game, branch, ctx)
    return log_models.IfLog(
        condition_met=ok, branch=sub_log)


def _op_damage_monster(
    game, step: effect_models.DamageMonsterStep, ctx: EffectContext
):
    token_id = _resolve(step.token_id, ctx)
    if token_id is None:
        token_id = ctx.monster_token_id
    if token_id is None:
        raise EffectError("Не указан монстр для урона")
    amount = _amount(step.amount, ctx)
    result = combat.damage_monster(game, int(token_id), amount)
    return log_models.DamageMonsterLog(
        token_id=result.token_id,
        damage=result.damage,
        defeated=result.defeated,
    )


def _op_damage_monsters_in_location(
    game, step: effect_models.DamageMonstersInLocationStep, ctx: EffectContext
):
    location = _board_location(
        _state(game), _resolve(step.location, ctx), ctx.location)
    amount = _amount(step.amount, ctx)
    monsters = _state(game).monsters
    hit = [m.token_id for m in monsters if m.location_id == location]
    results = []
    for token_id in hit:
        # Монстр мог быть побеждён предыдущим уроном — проверяем наличие
        if any(x.token_id == token_id for x in _state(game).monsters):
            r = combat.damage_monster(game, token_id, amount)
            results.append(log_models.MonsterDamageLog(
                token_id=r.token_id, damage=r.damage, defeated=r.defeated))
    return log_models.DamageMonstersInLocationLog(
        location=location, results=results)


def _op_remove_monster(
    game, step: effect_models.RemoveMonsterStep, ctx: EffectContext
):
    token_id = _resolve(step.token_id, ctx)
    if token_id is None:
        token_id = ctx.monster_token_id
    if token_id is None:
        raise EffectError("Не указан монстр для удаления")
    result = combat.remove_monster_by_effect(game, int(token_id))
    return log_models.RemoveMonsterLog(
        token_id=result.token_id, removed=result.removed)


def _op_remove_monsters_in_location(
    game, step: effect_models.RemoveMonstersInLocationStep, ctx: EffectContext
):
    """Сбросить всех монстров из локации.

    Эпических монстров эффектом убрать нельзя (правило) — они попадают
    в `skipped`. Локация по умолчанию — `ctx.location`.
    """
    location = _board_location(
        _state(game), _resolve(step.location, ctx), ctx.location)
    targets = [
        m.token_id for m in list(_state(game).monsters)
        if m.location_id == location
    ]
    removed: list[int] = []
    skipped: list[int] = []
    for token_id in targets:
        monster = next(
            (m for m in _state(game).monsters if m.token_id == token_id), None)
        if monster is None:
            continue
        if monster.epic:
            skipped.append(token_id)
            continue
        combat.remove_monster_by_effect(game, token_id)
        removed.append(token_id)
    return log_models.RemoveMonstersInLocationLog(
        location=location, removed=removed, skipped=skipped)


def _spawn_locations(state, filt: str) -> list[str]:
    """Локации поля по фильтру `spawn_monster.each_location`.

    `named_city` — именные города (`world.named_cities`: Аркхэм, Лондон, …;
    «Клетка N» — нет); `city`/`wild`/`sea` — по типу локации
    (`WorldLocation.type`); `gate` — локации с открытыми вратами;
    `EachLocationMonster` (`{"monster": "Культист"}`) — локации, где лежит
    хотя бы один монстр с таким именем (3028 «Призыв Старцев»).
    Возвращает отсортированный список id локаций (пусто — подходящих нет).
    """
    from apps.game.engine import world as world_mod

    if isinstance(filt, effect_models.EachLocationMonster):
        wanted = (filt.monster or "").strip().lower()
        if not wanted:
            return []
        return sorted({
            m.location_id for m in state.monsters
            if m.location_id and (m.name or "").strip().lower() == wanted
        })
    if filt == "named_city":
        return world_mod.named_cities(state.world)
    if filt == "gate":
        return sorted({gate.location_id for gate in state.gates})
    return sorted(
        loc_id for loc_id, place in state.world.items()
        if place.type == filt)


def _op_spawn_monster(
    game, step: effect_models.SpawnMonsterStep, ctx: EffectContext
):
    """Выкладывает монстров на поле (op=spawn_monster).

    Одна локация (`location`, по умолчанию ctx.location; спец-значения
    `expedition`/`ruins`/`gate`/`gate:<знак>`) или КАЖДАЯ подходящая
    локация (`each_location`: `named_city` — именные города, `city`/
    `wild`/`sea` — по типу локации, `gate` — локации с открытыми
    вратами: 1231 «Знамения Каркозы»). В каждую локацию выкладывается
    `count` монстров: по карте (`card_id`/`card_external_id`, так
    появляются эпические монстры по указанию слуха/тайны/расплаты), по
    имени `name` (параметры `toughness`/`epic`) или вслепую из колоды
    обычных монстров. Для каждого выложенного разыгрывается `on_spawn`.
    """
    from apps.game.engine import effect_hooks

    state = _state(game)
    count = max(0, _amount(step.count, ctx, 1) or 1)
    if step.each_location:
        locations = _spawn_locations(state, step.each_location)
    else:
        explicit = _resolve(step.location, ctx)
        fallback = ctx.location
        if not explicit and step.player_id is not None:
            # «В локацию с этим сыщиком» (3167 «Подменён другим»):
            # локация сыщика по `player_id` (напр. `"$ctx.player_id"`).
            target_inv = state.investigators.get(
                _to_int(_resolve(step.player_id, ctx)))
            if target_inv is not None:
                fallback = target_inv.location_id
        locations = [_board_location(state, explicit, fallback)]
    card = None
    card_id = _resolve(step.card_id, ctx)
    if card_id is not None:
        card = Card.objects.filter(id=card_id).first()
    elif step.card_external_id is not None:
        card = Card.objects.filter(external_id=step.card_external_id).first()

    spawned: list[int] = []
    spawn_log: list = []
    for location in locations:
        if not location:
            continue
        for _ in range(count):
            monster = _spawn_single_monster(
                game, location, ctx=ctx, card=card, name=step.name,
                toughness=step.toughness or 1, epic=step.epic,
                horror=step.horror, damage=step.damage)
            spawned.append(monster.token_id)
            res = effect_hooks.apply_monster_spawn(
                game, monster, rng=ctx.rng)
            spawn_log.extend(res.log)
    return log_models.SpawnMonsterLog(
        location=locations[0] if len(locations) == 1 else "",
        locations=locations if len(locations) > 1 else [],
        spawned=spawned, log=spawn_log)


def _spawn_single_monster(
    game, location, *, ctx, card=None, name="", toughness=1, epic=False,
    horror=None, damage=None,
):
    """Создаёт и кладёт на поле одного монстра (без `on_spawn`).

    `card` — карта монстра из БД (имя/стойкость/проверки/эпичность — с
    неё; `horror`/`damage` шага перекрывают проверки карты); иначе при
    `name` — монстр с этим именем и параметрами шага (`toughness`/`epic`);
    иначе — вслепую из колоды обычных монстров (`mythos._make_monster`; при
    пустой колоде — заглушка «Монстр» с параметрами шага).
    Возвращает модель `Monster`.
    """
    from apps.game.engine import ancients, mythos
    from apps.game.engine.state import (
        apply_monster_resistances,
        monster_checks,
        parse_toughness,
    )

    state = _state(game)
    token_id = max([m.token_id for m in state.monsters], default=0) + 1
    if card is not None:
        meta = (card.data or {}).get("meta", {}) or {}
        card_horror, card_damage = monster_checks(card)
        monster = Monster(
            token_id=token_id,
            card_id=card.id,
            name=card.name,
            location_id=location,
            toughness=parse_toughness(meta.get("Стойкость", "1"), game),
            current_health=0,
            horror=horror if horror is not None else card_horror,
            damage=damage if damage is not None else card_damage,
            epic=card.card_type == Card.CardType.EPIC_MONSTER,
        )
        apply_monster_resistances(monster, card)
    elif name:
        monster = Monster(
            token_id=token_id, name=name, location_id=location,
            toughness=toughness, current_health=0,
            horror=horror, damage=damage, epic=epic)
    else:
        monster = mythos._make_monster(
            game, token_id, location, rng=ctx.rng)
        if monster.card_id is None:
            # Пустая колода монстров — заглушка с параметрами шага
            monster.toughness = toughness or 1
            monster.horror = horror
            monster.damage = damage
            monster.epic = epic
    monster = ancients.apply_cultist_panel(monster, game)
    # Перечитываем state: `_make_monster` мог сдвинуть колоду монстров
    state = _state(game)
    monsters = list(state.monsters)
    monsters.append(monster)
    state.monsters = monsters
    _save_state(game, state)
    return monster


def _op_heal_monster(
    game, step: effect_models.HealMonsterStep, ctx: EffectContext
):
    """Восстанавливает здоровье монстра (уменьшает накопленные раны).

    current_health — это НАКОПЛЕННЫЙ урон (раны), а не текущее здоровье.
    Восстановление уменьшает раны.

    Параметры:
        token_id?  — монстр (по умолчанию из ctx.monster_token_id);
        amount?    — сколько ран снять;
        full?      — если true, восстановить полностью (обнулить раны).

    Если задан full=true — amount игнорируется.
    """
    token_id = _resolve(step.token_id, ctx)
    if token_id is None:
        token_id = ctx.monster_token_id
    state = _state(game)
    monsters = list(state.monsters)
    if step.all:
        # «Каждый монстр восстанавливает всё своё здоровье» (3004)
        amount = _amount(step.amount, ctx)
        token_ids: list[int] = []
        healed_total = 0
        for monster in monsters:
            before = monster.current_health
            if step.full:
                monster.current_health = 0
            else:
                monster.current_health = max(0, before - amount)
            token_ids.append(monster.token_id)
            healed_total += before - monster.current_health
        state.monsters = monsters
        _save_state(game, state)
        return log_models.HealMonsterLog(
            token_ids=token_ids, healed_total=healed_total)
    if token_id is None:
        raise EffectError("Не указан монстр для восстановления")
    target = None
    for m in monsters:
        if m.token_id == int(token_id):
            target = m
            break
    if target is None:
        raise EffectError("Монстр не найден на поле")
    before = target.current_health
    if step.full:
        target.current_health = 0
    else:
        amount = _amount(step.amount, ctx)
        target.current_health = max(0, before - amount)
    state.monsters = monsters
    _save_state(game, state)
    return log_models.HealMonsterLog(
        token_id=int(token_id),
        healed=before - target.current_health,
        current_health=target.current_health,
    )


def _op_surge(game, step: effect_models.SurgeStep, ctx: EffectContext):
    """Наплыв монстров (op=surge; слух 3057 «Призванные в наш мир»).

    Выкладывает монстров по памятке фазы Мифа в локацию `location`
    (по умолчанию `ctx.location` — локация сыщика/слуха). Без локации —
    обычный наплыв по вратам текущего знамения (`mythos.monster_surge`).
    """
    from apps.game.engine import mythos

    location = _resolve(step.location, ctx) or ctx.location
    if not location:
        res = mythos.monster_surge(game, rng=ctx.rng)
        return log_models.SurgeLog(
            symbol=res.symbol, spawned=list(res.spawned))
    loc = _board_location(_state(game), location, ctx.location)
    if not loc:
        raise EffectError("Не указана локация для наплыва")
    res = mythos.surge_in_location(game, loc, rng=ctx.rng)
    return log_models.SurgeLog(
        location=loc, symbol=res.symbol, spawned=list(res.spawned))


def _op_draw_mythos(
    game, step: effect_models.DrawMythosStep, ctx: EffectContext
):
    """Разыгрывает следующую карту Мифа (op=draw_mythos; 3054).

    Тянет верхнюю карту колоды мифов и разыгрывает её целиком
    (`mythos.resolve_mythos`): символы карты (знамение/расплата/врата/
    наплыв/улики) и текст. Пустая колода — шаг пропускается (в логе
    `error`).
    """
    from apps.game.engine import mythos

    try:
        res = mythos.resolve_mythos(game, rng=ctx.rng)
    except mythos.MythosError as exc:
        return log_models.DrawMythosLog(error=str(exc))
    return log_models.DrawMythosLog(
        card_id=res.card.id,
        name=res.card.name,
        kind=res.card.kind,
        log=list(res.log or []),
        error="; ".join(res.effect_errors),
    )


def _op_discard_portals(
    game, step: effect_models.DiscardPortalsStep, ctx: EffectContext
):
    """Сбрасывает все порталы снов с поля (op=discard_portals; 3162).

    Очищает `GameState.portals`; число сброшенных порталов кладётся в
    контекст `ctx.<store_as>` (по умолчанию `ctx.portals`) — чтобы затем
    открыть столько же (`spawn_portal` со ссылкой `"$ctx.portals"`).
    """
    state = _state(game)
    removed = list(state.portals)
    state.portals = []
    _save_state(game, state)
    if step.store_as:
        setattr(ctx, step.store_as, len(removed))
    return log_models.DiscardPortalsLog(count=len(removed), portals=removed)


def _op_spawn_portal(
    game, step: effect_models.SpawnPortalStep, ctx: EffectContext
):
    """Открывает порталы снов (op=spawn_portal; 3162 «Сдвиг измерений»).

    Открывает `count` порталов: цель каждого — локация Мира грёз из
    жетонов порталов (`portals.PORTAL_TARGETS`), ещё не занятая порталом;
    портал ложится в первую подходящую локацию по стопке врат
    (`portals.spawn_portal`). Если подходящих локаций Мира грёз нет /
    стопка и сброс врат пусты — портал не открывается (меньше `count`).
    """
    from apps.game.engine import portals

    state = _state(game)
    count = max(0, _amount(step.count, ctx, 1))
    opened = []
    for _ in range(count):
        targets = [
            target for target in portals.PORTAL_TARGETS
            if target in state.world
            and not any(
                p.dreamlands_location_id == target for p in state.portals)
        ]
        if not targets:
            targets = [
                target for target in portals.PORTAL_TARGETS
                if target in state.world
            ]
        for target in targets:
            portal = portals.spawn_portal(state, target, rng=ctx.rng)
            if portal is not None:
                opened.append(portal)
                break
    _save_state(game, state)
    return log_models.SpawnPortalLog(requested=count, portals=opened)


def _op_shuffle_gates(
    game, step: effect_models.ShuffleGatesStep, ctx: EffectContext
):
    """Перемешивает стопку жетонов врат (op=shuffle_gates; 3170).

    `tokens.shuffle_gate_stack`: перевёрнутые лицом вверх жетоны снова
    ложатся лицом вниз; пустая стопка перемешивается из сброса. Модель
    жетонов не используется / стопка и сброс пусты — `shuffled=False`.
    """
    from apps.game.engine import tokens

    state = _state(game)
    deck = state.gate_deck
    if deck is None or (not deck.cards and not deck.discard):
        return log_models.ShuffleGatesLog(shuffled=False)
    tokens.shuffle_gate_stack(state, rng=ctx.rng)
    _save_state(game, state)
    return log_models.ShuffleGatesLog(shuffled=True)


def _op_gate_token_location(
    game, step: effect_models.GateTokenLocationStep, ctx: EffectContext
):
    """Локация верхнего жетона стопки врат (op=gate_token_location).

    Кладёт локацию верхнего жетона (`gate_deck.cards[0]`, стопка не
    меняется) в `ctx.<store_as>` (по умолчанию `ctx.gate_location`);
    стопка пуста / модель жетонов не используется — пустая строка.
    Нужно для «переместите монстра в локацию, указанную на верхнем
    жетоне врат в стопке» (3172 «Рвущий завесу»).
    """
    state = _state(game)
    deck = state.gate_deck
    location = ""
    if deck is not None and deck.cards:
        location = deck.cards[0].location_id
    if step.store_as:
        setattr(ctx, step.store_as, location)
    return log_models.GateTokenLocationLog(
        location=location, store_as=step.store_as)


def _op_move_monster(
    game, step: effect_models.MoveMonsterStep, ctx: EffectContext
):
    """Перемещает монстра в другую локацию.

    Параметры:
        token_id?     — монстр (по умолчанию из ctx.monster_token_id);
        to_location   — целевая локация (можно "$ctx.x" / "$choice.x").
    """
    token_id = _resolve(step.token_id, ctx)
    if token_id is None:
        token_id = ctx.monster_token_id
    if token_id is None:
        raise EffectError("Не указан монстр для перемещения")
    to_location = resolve_location_id(
        _state(game).world, _resolve(step.to_location, ctx)
    )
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
    old = target.location_id
    target.location_id = to_location
    state.monsters = monsters
    _save_state(game, state)
    return log_models.MoveMonsterLog(
        token_id=int(token_id),
        from_location=old,
        to_location=to_location,
    )


def _op_nearest_location(
    game, step: effect_models.NearestLocationStep, ctx: EffectContext
):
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
    from apps.game.engine import paths, portals

    state = _state(game)
    kind = step.target_kind
    if kind not in (
        "investigator", "monster", "clue", "gate", "expedition", "ruins",
        "city", "wild", "sea",
    ):
        raise EffectError(f"Неизвестный target_kind: {kind}")
    start = _board_location(
        state, _resolve(step.from_location, ctx), ctx.location)
    exclude = _board_location(state, _resolve(step.exclude, ctx))
    world = state.world
    on_board = set(world)

    def _matches(loc: str) -> bool:
        if kind == "investigator":
            return any(
                inv.location_id == loc for inv in state.investigators.values())
        if kind == "monster":
            return any(m.location_id == loc for m in state.monsters)
        if kind == "clue":
            return any(c.location_id == loc for c in state.clues_on_board)
        if kind == "gate":
            return any(g.location_id == loc for g in state.gates)
        if kind == "expedition":
            exp = state.expedition
            return exp is not None and exp.location_id == loc
        if kind == "ruins":
            ruins = state.ruins
            return ruins is not None and ruins.location_id == loc
        # Тип локации: city / wild / sea (по карте мира)
        place = world.get(loc)
        return place is not None and place.type == kind

    # Расстояние — число путей по кратчайшему маршруту (правило
    # «Ближайший»). Промежуточные локации — только на текущем поле:
    # через выключенные дополнения не ходим. Все равноудалённые
    # ближайшие сохраняются в `store_ties_as` (при равенстве выбирает
    # игрок); самой близкой может быть и стартовая локация.
    found = None
    ties: list[str] = []
    if start:
        distances = {start: 0}
        queue = [start]
        while queue:
            loc = queue.pop(0)
            for edge in portals.neighbors(state, loc):
                nxt = edge["to"]
                if nxt in distances:
                    continue
                if on_board and nxt not in on_board:
                    continue
                distances[nxt] = distances[loc] + 1
                queue.append(nxt)
        candidates = [
            loc for loc in distances if loc != exclude and _matches(loc)
        ]
        if candidates:
            best = min(distances[loc] for loc in candidates)
            ties = sorted(
                loc for loc in candidates if distances[loc] == best)
            found = ties[0]

    setattr(ctx, step.store_as, found)
    if step.store_ties_as:
        setattr(ctx, step.store_ties_as, list(ties))
    victim: int | None = None
    if step.store_player_as:
        if found and kind == "investigator":
            here = [
                int(pid)
                for pid, inv in state.investigators.items()
                if inv.location_id == found and not inv.defeated
            ]
            victim = min(here) if here else None
        setattr(ctx, step.store_player_as, victim)
    return log_models.NearestLocationLog(
        target_kind=kind, location=found, found=found is not None,
        player_id=victim,
    )


def _op_open_gate(
    game, step: effect_models.OpenGateStep, ctx: EffectContext
):
    """Открывает врата в локации (с монстром, по правилам).

    Параметры:
        location?        — локация (по умолчанию ctx.location);
        symbol?          — знак врат (по умолчанию текущее знамение);
        random_location? — открыть в случайной локации без врат
                           (когда локация не указана на карте);
        from_discard?    — открыть врата из сброса жетонов врат (3165);
        count?           — сколько врат открыть (для `from_discard` по
                           умолчанию — по памятке фазы Мифа).

    После открытия локация последних врат кладётся в `ctx.gate_location`
    («выложите монстра в эту локацию»: 3172 «Рвущий завесу»).
    """
    from apps.game.engine import mythos

    if step.from_discard:
        return _open_gates_from_discard(game, step, ctx)
    explicit = _resolve(step.location, ctx)
    if step.random_location and not explicit:
        # Врата открываются по стопке жетонов врат (локация/знак с жетона).
        res = mythos.open_gate(
            game, None, symbol=step.symbol, rng=ctx.rng)
        if res.location_id:
            ctx.gate_location = res.location_id
        return log_models.OpenGateLog(**res.model_dump())
    location = _board_location(_state(game), explicit, ctx.location)
    if not location:
        raise EffectError("Не указана локация для врат")
    res = mythos.open_gate(
        game, location,
        symbol=step.symbol,
        rng=ctx.rng,
    )
    if res.location_id:
        ctx.gate_location = res.location_id
    return log_models.OpenGateLog(**res.model_dump())


def _open_gates_from_discard(
    game, step: effect_models.OpenGateStep, ctx: EffectContext
) -> log_models.OpenGateLog:
    """Открывает врата из СБРОСА жетонов врат (open_gate from_discard).

    «Откройте из стопки сброса столько врат, сколько указано на памятке»
    (3165 «Прорыв врат»): жетоны берутся по одному с верха сброса
    (`tokens.draw_gate_token_from_discard`), локация и знак — с жетона;
    в локацию приходит монстр (как при обычном `mythos.open_gate`).
    `count` по умолчанию — число врат по памятке фазы Мифа
    (`mythos.mythos_scaling(game).gates`). Сброс пуст / жетоны кончились
    — открывается меньше врат (в логе — фактически открытые).
    """
    from apps.game.engine import mythos, tokens

    if step.count is not None:
        count = max(0, _amount(step.count, ctx, 1))
    else:
        count = mythos.mythos_scaling(game).gates
    locations: list[str] = []
    symbols: list[str] = []
    token_ids: list[int] = []
    doom = int(_state(game).doom)
    for _ in range(count):
        state = _state(game)
        token = tokens.draw_gate_token_from_discard(state)
        if token is None:
            break
        _save_state(game, state)
        location = _board_location(state, token.location_id)
        if not location:
            continue
        res = mythos.open_gate(
            game, location, symbol=token.symbol, rng=ctx.rng)
        doom = res.doom
        if res.location_id:
            locations.append(res.location_id)
            symbols.append(res.symbol or "")
            if res.monster_token_id is not None:
                token_ids.append(res.monster_token_id)
            ctx.gate_location = res.location_id
    return log_models.OpenGateLog(
        location_id=locations[-1] if locations else "",
        symbol=symbols[-1] if symbols else None,
        monster_token_id=token_ids[-1] if token_ids else None,
        doom=doom,
        from_discard=True,
        locations=locations,
        symbols=symbols,
        monster_token_ids=token_ids,
    )


def _op_close_gate(game, step: effect_models.CloseGateStep, ctx: EffectContext):
    """Убирает (сбрасывает) врата с поля в локации.

    Параметры: `location` — локация врат (по умолчанию ctx.location;
    можно ссылку `$choice.x`). Нет врат — `removed=False`.

    Пассивное правило `close_gate_ends_rumor` активной карты, в рамках
    контакта которой закрываются врата (3044 «Расколотая реальность»:
    «Если в ходе контакта он получает возможность закрыть врата, вместо
    этого он прекращает этот слух»): врата остаются на месте, а слух
    прекращается (`ended_rumor=True`, `ended_card_id`).
    """
    state = _state(game)
    location = _board_location(
        state, _resolve(step.location, ctx), ctx.location)
    from apps.game.engine import effect_hooks

    if effect_hooks.ongoing_has_passive_op(game, "forbid_close_gate"):
        # Правило «Врата не могут быть закрыты» (3040 «Таинственное сияние»).
        return log_models.CloseGateLog(location=location, forbidden=True)
    ongoing_id = _to_int(ctx.ongoing_card_id)
    if ongoing_id is not None and any(
            g.location_id == location for g in state.gates):
        rules = effect_hooks.ongoing_passive_steps(
            game, "close_gate_ends_rumor")
        if any(int(card_id) == ongoing_id for card_id, _marker in rules):
            from apps.game.engine import ongoing as ongoing_mod

            ended = ongoing_mod.discard_ongoing(game, card_id=ongoing_id)
            return log_models.CloseGateLog(
                location=location, removed=False,
                ended_rumor=ended is not None, ended_card_id=ongoing_id)
    gates = list(state.gates)
    removed = False
    closed_gate = None
    for i, gate in enumerate(gates):
        if gate.location_id == location:
            closed_gate = gates.pop(i)
            removed = True
            break
    if removed:
        state.gates = gates
        if closed_gate is not None and closed_gate.token_location_id:
            from apps.game.engine import tokens

            tokens.return_gate_token(
                state,
                location_id=closed_gate.token_location_id,
                symbol=closed_gate.symbol,
            )
        _save_state(game, state)
        # «После того, как сыщик закрыл врата, он может …» (3102 «Око бури»)
        effect_hooks.apply_ongoing_trigger(
            game, EffectTrigger.ON_GATE_CLOSE,
            ctx=EffectContext(
                rng=ctx.rng, location=location, player_id=ctx.player_id,
                encounter_kind=ctx.encounter_kind),
        )
    bonus_log: list = []
    # Пассивка Акачи: закрыв врата в ходе контакта в Ином мире, можно
    # переместиться в любую локацию с вратами или уликой.
    if removed and (ctx.encounter_kind or "") == "otherworld":
        from apps.game.engine import effect_hooks

        actor_id = int(ctx.player_id or 0)
        if actor_id and effect_hooks.investigator_has_passive_op(
                game, actor_id, "move_after_close_gate"):
            current = _state(game)
            options = sorted(
                {g.location_id for g in current.gates}
                | {c.location_id for c in current.clues_on_board}
            )
            if options:
                optional_step = effect_models.OptionalStep(
                    prompt="Переместиться в локацию с вратами или уликой?",
                    steps=[effect_models.ChooseLocationStep(
                        locations=options,
                        player_id=actor_id,
                        prompt="Выберите локацию с вратами или уликой",
                        steps=[effect_models.MoveStep(
                            target="self", to_location="$choice.location")],
                    )],
                )
                bonus_log.append(_op_optional(game, optional_step, ctx))
    return log_models.CloseGateLog(
        location=location, removed=removed, log=bonus_log)


def _op_choose_gate_token(
    game, step: effect_models.ChooseGateTokenStep, ctx: EffectContext
):
    """Посмотреть верхние жетоны врат и выбрать один наверх (Акачи).

    Показывает `count` верхних жетонов стопки; если в стопке не хватает —
    сброс перемешивается и кладётся под низ стопки. Игрок выбирает один
    (`pending kind="gate_token"`): выбранный возвращается на верх стопки,
    остальные просмотренные — под низ. Если жетонов меньше двух — выбора
    нет (`skipped`), стопка не меняется.
    """
    from apps.game.engine import reactions, tokens

    state = _state(game)
    if state.gate_deck is None:
        return log_models.ChooseGateTokenLog(
            skipped="стопка жетонов врат не смоделирована")
    count = max(1, int(step.count or 1))
    tokens.ensure_gate_tokens(state, count, ctx.rng or random.Random())
    top = state.gate_deck.peek_top(count)
    _save_state(game, state)
    if len(top) < 2:
        return log_models.ChooseGateTokenLog(
            tokens=list(top),
            skipped="в стопке меньше 2 жетонов врат")
    pid = _target_player_id(step, ctx)
    choices: list[PendingOption] = []
    for index, token in enumerate(top):
        place = state.world.get(token.location_id)
        place_name = place.name if place is not None else token.location_id
        choices.append(PendingOption(
            id=str(index),
            owner_id=pid,
            kind="gate_token",
            label=f"{place_name} ({token.symbol})",
            data={
                "location_id": token.location_id,
                "symbol": token.symbol,
                "index": index,
            },
        ))
    bound_steps = [bind_ctx(s.model_dump(), ctx) for s in step.steps]
    pending = reactions.build_gate_token_pending(
        game, player_id=pid, choices=choices, steps=bound_steps,
        prompt=step.prompt, location=ctx.location or None,
        **_deferred_ids(ctx),
    )
    return log_models.ChooseGateTokenLog(
        tokens=list(top), pending=True, pending_id=pending.id)


def _op_look_gate_tokens(
    game, step: effect_models.LookGateTokensStep, ctx: EffectContext
):
    """Посмотреть N верхних жетонов врат и разложить их заново.

    Показывает `count` верхних жетонов стопки врат; если в стопке не
    хватает — сброс перемешивается и кладётся под низ стопки
    (`tokens.ensure_gate_tokens`). Игрок раскладывает их
    (`pending kind="gate_tokens"`): любые — под низ стопки, остальные —
    наверх в любом порядке (`tokens.rearrange_gate_tokens`). Если жетонов
    меньше двух — выбора нет (`skipped`), стопка не меняется (исключение:
    `allow_single=True` — спрашиваем и про один жетон, «переложить его
    под низ стопки»).
    """
    from apps.game.engine import reactions, tokens

    state = _state(game)
    if state.gate_deck is None:
        return log_models.LookGateTokensLog(
            skipped="стопка жетонов врат не смоделирована")
    count = max(1, int(step.count or 1))
    tokens.ensure_gate_tokens(state, count, ctx.rng or random.Random())
    top = state.gate_deck.peek_top(count)
    _save_state(game, state)
    if len(top) < 2 and not (step.allow_single and len(top) == 1):
        return log_models.LookGateTokensLog(
            tokens=list(top),
            skipped="в стопке меньше 2 жетонов врат")
    pid = _target_player_id(step, ctx)
    choices: list[PendingOption] = []
    for index, token in enumerate(top):
        place = state.world.get(token.location_id)
        place_name = place.name if place is not None else token.location_id
        choices.append(PendingOption(
            id=str(index),
            owner_id=pid,
            kind="gate_token",
            label=f"{place_name} ({token.symbol})",
            data={
                "location_id": token.location_id,
                "symbol": token.symbol,
                "index": index,
            },
        ))
    bound_steps = [bind_ctx(s.model_dump(), ctx) for s in step.steps]
    pending = reactions.build_gate_tokens_pending(
        game, player_id=pid, choices=choices, steps=bound_steps,
        prompt=step.prompt, location=ctx.location or None,
        **_deferred_ids(ctx),
    )
    return log_models.LookGateTokensLog(
        tokens=list(top), pending=True, pending_id=pending.id)


def _op_reveal_gate_tokens(
    game, step: effect_models.RevealGateTokensStep, ctx: EffectContext
):
    """Перевернуть верхние `count` жетонов врат лицом вверх.

    Правило Мира грёз: перевёрнутый в стопке жетон лежит лицом вверх, пока
    его не возьмут из стопки или не перемешают стопку. `shuffle=True` —
    сначала перемешать стопку врат (`tokens.shuffle_gate_stack`, все
    жетоны снова лицом вниз), как «перемешайте стопку врат и переверните
    верхний жетон врат» (3158). При нехватке жетонов в стопке сброс
    перемешивается и кладётся под низ (`tokens.reveal_gate_tokens`).
    """
    from apps.game.engine import tokens

    state = _state(game)
    if state.gate_deck is None:
        return log_models.RevealGateTokensLog(
            skipped="стопка жетонов врат не смоделирована")
    rng = ctx.rng or random.Random()
    if step.shuffle:
        tokens.shuffle_gate_stack(state, rng)
    revealed = tokens.reveal_gate_tokens(
        state, max(1, int(step.count or 1)), rng)
    _save_state(game, state)
    # Символ верхнего перевёрнутого жетона — для разметки «сбросьте врата
    # с таким же символом» (4528: `$ctx.revealed_gate_symbol`).
    ctx.revealed_gate_symbol = revealed[0].symbol if revealed else None
    return log_models.RevealGateTokensLog(
        tokens=list(revealed),
        shuffled=bool(step.shuffle),
        skipped=None if revealed else "стопка и сброс жетонов врат пусты")


def _op_skip_damage(game, step: effect_models.SkipDamageStep, ctx: EffectContext):
    """Способность монстра: не проходить проверку ущерба (флаг для combat)."""
    return log_models.SkipDamageLog()


def _op_start_combat(
    game, step: effect_models.StartCombatStep, ctx: EffectContext
):
    """Начинает боевой контакт сыщика с монстром (немедленно).

    Ставит pending_choice (kind="combat"); игрок проводит бой через
    `/fight`, сервис снимает pending после завершения.

    Параметры:
        token_id?        — монстр (по умолчанию ctx.monster_token_id);
        player_id?       — сыщик (по умолчанию ctx.player_id);
        all_in_location? — бой с КАЖДЫМ монстром в локации сыщика (3088
                           «Несметная орда»): каждому монстру — свой
                           pending в очередь (порядок — порядок выкладки).
    """
    from apps.game.engine import reactions

    pid = _resolve(step.player_id, ctx)
    if pid is None:
        pid = ctx.player_id
    if step.all_in_location:
        if pid is None:
            raise EffectError("Не указан сыщик для боя")
        state = _state(game)
        target_inv = state.investigators.get(int(pid))
        location = target_inv.location_id if target_inv is not None else ""
        monsters = [
            m for m in state.monsters if m.location_id == location]
        if not monsters:
            return log_models.StartCombatLog(
                player_id=int(pid), skipped="нет монстров в локации")
        pending_ids = [
            reactions.build_combat_pending(
                game, player_id=int(pid),
                monster_token_id=int(monster.token_id)).id
            for monster in monsters
        ]
        return log_models.StartCombatLog(
            token_id=int(monsters[0].token_id),
            player_id=int(pid),
            pending_id=pending_ids[0],
            pending_ids=pending_ids,
        )
    token_id = _resolve(step.token_id, ctx)
    if token_id is None:
        token_id = ctx.monster_token_id
    if token_id is None:
        raise EffectError("Не указан монстр для боя")
    if pid is None:
        raise EffectError("Не указан сыщик для боя")

    # Несколько засад/боёв подряд — встают в очередь и разрешаются по одной.
    pending = reactions.build_combat_pending(
        game, player_id=int(pid), monster_token_id=int(token_id))
    return log_models.StartCombatLog(
        token_id=int(token_id),
        player_id=int(pid),
        pending_id=pending.id,
    )


def _op_move_toward(
    game, step: effect_models.MoveTowardStep, ctx: EffectContext
):
    """Приближает сыщика или монстра к цели на N локаций.

    Цель задаётся одной из ссылок: `toward_player_id` (локация сыщика),
    `toward_token_id` (локация монстра) или `toward_location`. Идём по
    кратчайшему пути (BFS, `paths.shortest_path`) не более `distance`
    шагов; если цель недостижима/не найдена — шаг ничего не делает
    (в логе `moved=False`), чтобы «ближайший сыщик» мог отсутствовать.

    Параметры:
        target_kind      — investigator | monster (кого двигаем);
        player_id?       — сыщик (по умолчанию ctx.player_id);
        token_id?        — монстр (по умолчанию ctx.monster_token_id);
        toward_*         — цель (сыщик / монстр / локация);
        distance?        — сколько локаций пройти (по умолчанию 1).
    """
    from apps.game.engine import paths

    state = _state(game)
    kind = step.target_kind
    distance = max(0, int(step.distance))

    # 1. Что двигаем: сыщика или монстра — и откуда
    pid: int | None = None
    token_id: int | None = None
    from_location = ""
    if kind == "investigator":
        raw_pid = _resolve(step.player_id, ctx)
        if raw_pid is None:
            raw_pid = ctx.player_id
        if raw_pid is None:
            raise EffectError("Не указан сыщик для перемещения")
        pid = int(raw_pid)
        from_location = _inv(game, pid).location_id
    else:
        raw_token = _resolve(step.token_id, ctx)
        if raw_token is None:
            raw_token = ctx.monster_token_id
        if raw_token is None:
            raise EffectError("Не указан монстр для перемещения")
        token_id = int(raw_token)
        for m in state.monsters:
            if m.token_id == token_id:
                from_location = m.location_id
                break
        if not from_location:
            raise EffectError("Монстр не найден на поле")

    # 2. Куда: локация цели
    toward = _resolve(step.toward_location, ctx)
    toward_location = (
        resolve_location_id(state.world, toward) if toward else ""
    )
    if not toward_location:
        raw_toward_pid = _resolve(step.toward_player_id, ctx)
        if raw_toward_pid is not None:
            from apps.game.engine.state import get_investigator

            other = get_investigator(game, int(raw_toward_pid))
            toward_location = other.location_id if other else ""
    if not toward_location:
        raw_toward_token = _resolve(step.toward_token_id, ctx)
        if raw_toward_token is not None:
            for m in state.monsters:
                if m.token_id == int(raw_toward_token):
                    toward_location = m.location_id
                    break

    # 3. Идём по кратчайшему пути
    to_location = from_location
    if toward_location and distance > 0:
        path = paths.shortest_path(from_location, toward_location)
        if path:
            to_location = path[min(distance, len(path) - 1)]
    moved = to_location != from_location

    if moved:
        if kind == "investigator":
            inv = _inv(game, int(pid))
            inv.location_id = to_location
            _save_inv(game, int(pid), inv)
        else:
            monsters = list(state.monsters)
            for m in monsters:
                if m.token_id == token_id:
                    m.location_id = to_location
                    break
            state.monsters = monsters
            _save_state(game, state)

    return log_models.MoveTowardLog(
        target_kind=kind,
        player_id=pid,
        token_id=token_id,
        from_location=from_location,
        to_location=to_location,
        distance=distance,
        moved=moved,
    )


def _op_ambush(
    game, step: effect_models.AmbushStep, ctx: EffectContext
):
    """Монстр нападает из засады на сыщика (немедленный бой).

    По правилу «Засада» монстр НЕ выкладывается на поле обычным образом:
    он создаётся для боя, его `on_spawn` не разыгрывается, а по окончании
    боевого контакта он сбрасывается, даже если не побеждён (`ambush=True`,
    см. `combat._finalize_ambush`).

    Монстр берётся по `card_external_id`/`card_id` карты; без карты —
    вслепую из колоды обычных монстров (`mythos._make_monster`).

    Ставит `pending_choice` (kind="combat") для сыщика-цели.
    """
    from apps.game.engine import mythos, reactions
    from apps.game.engine.state import (
        get_investigator,
        monster_checks,
        parse_toughness,
    )

    raw_pid = _resolve(step.player_id, ctx)
    if raw_pid is None:
        raw_pid = ctx.player_id
    if raw_pid is None:
        raise EffectError("Не указан сыщик для засады")
    victim_id = int(raw_pid)
    inv = get_investigator(game, victim_id)
    if inv is None:
        raise EffectError("Сыщик не найден в партии")
    location = inv.location_id

    state = _state(game)
    monsters = list(state.monsters)
    token_id = max([m.token_id for m in monsters], default=0) + 1

    card = None
    if step.card_id is not None:
        card = Card.objects.filter(id=step.card_id).first()
    elif step.card_external_id is not None:
        card = Card.objects.filter(external_id=step.card_external_id).first()

    if card is not None:
        meta = (card.data or {}).get("meta", {}) or {}
        horror, damage = monster_checks(card)
        monster = Monster(
            token_id=token_id,
            card_id=card.id,
            name=card.name,
            location_id=location,
            toughness=parse_toughness(meta.get("Стойкость", "1"), game),
            horror=horror,
            damage=damage,
            epic=card.card_type == Card.CardType.EPIC_MONSTER,
            ambush=True,
        )
    elif step.name:
        monster = Monster(
            token_id=token_id, name=step.name, location_id=location,
            ambush=True,
        )
    else:
        monster = mythos._make_monster(
            game, token_id, location, rng=ctx.rng)
        monster.ambush = True

    # Устойчивость монстра (текст оборота карты)
    if card is not None:
        from apps.game.engine.state import apply_monster_resistances

        apply_monster_resistances(monster, card)
    # Культист использует статы из панели «Культисты» листа Древнего.
    from apps.game.engine import ancients

    monster = ancients.apply_cultist_panel(monster, game)

    # Перечитываем state: `_make_monster` мог сдвинуть колоду монстров
    # и сохранить её (нельзя затирать устаревшим снимком).
    state = _state(game)
    monsters = list(state.monsters)
    monsters.append(monster)
    state.monsters = monsters
    _save_state(game, state)

    # Засады встают в очередь (несколько засад в одной Расплате —
    # последовательные бои). Исходы боя НЕ привязываем к текущему ctx:
    # они выполняются после боя (внутри могут быть свои
    # nearest_location и т.п., создающие значения контекста уже в
    # момент aftermath).
    pending = reactions.build_combat_pending(
        game,
        player_id=victim_id,
        monster_token_id=token_id,
        prompt=f"{monster.name} нападает из засады",
        location=location or None,
        victory_steps=[s.model_dump() for s in step.victory_steps],
        otherwise_steps=[s.model_dump() for s in step.otherwise_steps],
    )
    pending_id = pending.id

    return log_models.AmbushLog(
        player_id=victim_id,
        token_id=token_id,
        card_id=monster.card_id,
        name=monster.name,
        location=location,
        pending_id=pending_id,
    )


def _locations_within(state, base: str, max_distance: int) -> list[str]:
    """Локации на расстоянии не больше `max_distance` шагов от `base`.

    BFS по графу путей (`paths.build_graph()`), без самой `base`.
    Используется `choose_location.max_distance` (напр. Бьякхи: «перейти на
    расстояние 3 локаций»).
    """
    from apps.game.engine import paths

    if max_distance <= 0 or not base:
        return []
    graph = paths.build_graph()
    dist: dict[str, int] = {base: 0}
    queue = [base]
    result: list[str] = []
    while queue:
        cur = queue.pop(0)
        depth = dist[cur]
        if depth >= max_distance:
            continue
        for edge in graph.get(cur, []):
            nxt = edge.get("to")
            if not nxt or nxt in dist:
                continue
            dist[nxt] = depth + 1
            result.append(nxt)
            queue.append(nxt)
    return result


def _op_choose_location(
    game, step: effect_models.ChooseLocationStep, ctx: EffectContext
):
    """Игрок выбирает локацию; шаги применяются после ответа.

    Варианты: явный список `locations` (можно ссылку `$ctx.x` на список),
    иначе соседние локации от `from` (по умолчанию ctx.location);
    отфильтрованы по карте мира. Если вариант ОДИН — вопрос не задаётся,
    шаги применяются сразу (по правилу «Ближайший» выбор нужен только
    при равенстве расстояний). Иначе ставится
    `pending_choice(kind="location")`; ответ — `/reaction` с `location`.

    Ссылки `$ctx.*` в отложенных шагах заменяются значениями СЕЙЧАС
    (`bind_ctx`) — при ответе контекста эффекта уже нет; `$choice.location`
    подставится при применении.

    Кто выбирает: `player_id` (обычно ближайший сыщик), иначе
    ctx.player_id; если это не сыщик партии (напр. Расплата с
    player_id=0) — первый сыщик (наименьший id).
    """
    from apps.game.engine import paths, portals, reactions

    state = _state(game)
    base = resolve_location_id(
        state.world, _resolve(step.from_location, ctx) or ctx.location)
    raw_locations = step.locations
    if isinstance(raw_locations, str):
        raw_locations = _resolve(raw_locations, ctx) or []
    if raw_locations:
        options = [
            resolve_location_id(state.world, loc) for loc in raw_locations
        ]
    elif step.max_distance is not None and base:
        options = _locations_within(state, base, int(step.max_distance))
    elif step.path_type and base:
        options = [
            edge["to"] for edge in portals.neighbors(state, base)
            if edge.get("type") == step.path_type
        ]
    elif step.any_location:
        options = [loc for loc in state.world if loc != base]
    elif step.adjacent and base:
        options = [edge["to"] for edge in portals.neighbors(state, base)]
    else:
        options = []
    options = [loc for loc in options if loc]
    if state.world:
        options = [loc for loc in options if loc in state.world]
    options = list(dict.fromkeys(options))  # без повторов, порядок сохранён

    raw_pid = _resolve(step.player_id, ctx)
    if raw_pid is None:
        raw_pid = ctx.player_id
    pid = int(raw_pid) if raw_pid else None
    if pid is None or pid not in state.investigators:
        pid = min(state.investigators) if state.investigators else None
    if pid is None:
        raise EffectError("Не указан сыщик для выбора локации")

    if not options:
        return log_models.ChooseLocationLog(skipped="нет вариантов")

    steps = [
        bind_deferred(s.model_dump(), ctx, keep=("location",))
        for s in step.steps
    ]
    if len(options) == 1:
        # Единственный вариант — не спрашиваем игрока
        local = EffectContext.from_any(ctx)
        local.choice = Choice(location=options[0])
        substeps = apply_steps(game, steps, local)
        return log_models.ChooseLocationLog(
            options=options, pending=False, chosen=options[0],
            log=substeps)

    pending = reactions.build_location_pending(
        game, player_id=pid, options=options, steps=steps,
        prompt=step.prompt, location=base or None,
        **_deferred_ids(ctx),
    )
    return log_models.ChooseLocationLog(
        options=options, pending=True, pending_id=pending.id)


def _op_choose_effect(
    game, step: effect_models.ChooseEffectStep, ctx: EffectContext
):
    """Игрок выбирает один эффект из вариантов (op=choose_effect).

    «Разыграйте 1 эффект на свой выбор»: показывает варианты
    (`pending kind="choose_effect"`, ответ — `choice={"variant": N}`).
    Если вариант один — применяет его шаги сразу; если вариантов нет —
    пропускает (`skipped`). Шаги вариантов не привязываются к контексту
    при постановке: при ответе контекст восстанавливается из pending
    (`player_id`, `location`, карта-источник), поэтому `$ctx.*`,
    заполняемые шагами варианта (например, `$ctx.revealed_gate_symbol`),
    работают. Возвращает `ChooseEffectLog`.
    """
    from apps.game.engine import reactions

    pid = _target_player_id(step, ctx)
    variants = list(step.variants)
    labels = [variant.label for variant in variants]
    if not variants:
        return log_models.ChooseEffectLog(skipped="нет вариантов")
    if len(variants) == 1:
        local = EffectContext.from_any(ctx)
        local.choice = Choice(variant=0)
        substeps = apply_steps(
            game, [s.model_dump() for s in variants[0].steps], local)
        return log_models.ChooseEffectLog(
            choices=labels, pending=False, chosen="0", log=substeps)
    choices = [
        PendingOption(
            id=str(index), owner_id=pid, kind="choose_effect",
            label=variant.label or f"Вариант {index + 1}",
        )
        for index, variant in enumerate(variants)
    ]
    payload = [
        {
            "id": str(index),
            "label": variant.label,
            "steps": [s.model_dump() for s in variant.steps],
        }
        for index, variant in enumerate(variants)
    ]
    pending = reactions.build_choose_effect_pending(
        game, player_id=pid, choices=choices, variants=payload,
        prompt=step.prompt, location=ctx.location or None,
        **_deferred_ids(ctx),
    )
    return log_models.ChooseEffectLog(
        choices=labels, pending=True, pending_id=pending.id)


def _op_choose_gate(
    game, step: effect_models.ChooseGateStep, ctx: EffectContext
):
    """Игрок выбирает одни открытые врата на поле (op=choose_gate).

    Варианты — открытые врата на поле (`state.gates`), можно отфильтровать
    по знаку (`symbol`: `"omen"` — текущий знак знамений, конкретный знак
    или ссылка `$ctx.revealed_gate_symbol`). Несколько врат — ставится
    `pending kind="gate"` (ответ `choice={"location": "<id>"}`); одни —
    шаги применяются сразу; врат нет — `skipped`.
    """
    from apps.game.engine import mythos, reactions

    state = _state(game)
    raw_symbol = _resolve(step.symbol, ctx)
    has_filter = bool(raw_symbol is not None and str(raw_symbol).strip())
    symbol = (
        mythos.normalize_symbol(
            raw_symbol, omen=_omen_symbol_of(state))
        if has_filter else None
    )
    if has_filter and symbol is None:
        gates = []
    else:
        gates = [
            gate for gate in sorted(
                state.gates,
                key=lambda g: (g.location_id, g.token_location_id or ""))
            if symbol is None or gate.symbol == symbol
        ]
    if not gates:
        return log_models.ChooseGateLog(skipped="нет врат")
    options = [gate.location_id for gate in gates]
    raw_pid = _resolve(step.player_id, ctx)
    if raw_pid is None:
        raw_pid = ctx.player_id
    pid = int(raw_pid) if raw_pid else None
    if pid is None or pid not in state.investigators:
        pid = min(state.investigators) if state.investigators else None
    if pid is None:
        raise EffectError("Не указан сыщик для выбора врат")
    steps = [
        bind_deferred(s.model_dump(), ctx, keep=("location",))
        for s in step.steps
    ]
    if len(gates) == 1:
        gate = gates[0]
        local = EffectContext.from_any(ctx)
        local.choice = Choice(location=gate.location_id, symbol=gate.symbol)
        substeps = apply_steps(game, steps, local)
        return log_models.ChooseGateLog(
            options=options, pending=False, chosen=gate.location_id,
            log=substeps)
    choices: list[PendingOption] = []
    for gate in gates:
        place = state.world.get(gate.location_id)
        place_name = place.name if place is not None else gate.location_id
        choices.append(PendingOption(
            id=gate.location_id, owner_id=pid, kind="gate",
            label=f"{place_name} ({gate.symbol})",
            data={"location_id": gate.location_id, "symbol": gate.symbol},
        ))
    pending = reactions.build_gate_pending(
        game, player_id=pid, choices=choices, steps=steps,
        prompt=step.prompt, location=ctx.location or None,
        **_deferred_ids(ctx),
    )
    return log_models.ChooseGateLog(
        options=options, pending=True, pending_id=pending.id)


def _op_choose_monster(
    game, step: effect_models.ChooseMonsterStep, ctx: EffectContext
):
    """Игрок выбирает монстра на поле; шаги применяются после ответа.

    Кандидаты — монстры в локации `location` (по умолчанию ctx.location)
    либо в любой локации с вратами (`gate_location`); фильтры `name` и
    `epic`. Нет монстров — шаг пропускается; один — шаги применяются
    сразу (`chosen` в логе); несколько — `pending_choice(kind="monster")`,
    ответ `/reaction` с `choice={"monster_token_id": N}`. В отложенных
    шагах доступны `$choice.monster_token_id` и `ctx.monster_token_id`.
    """
    from apps.game.engine import reactions

    state = _state(game)
    loc = resolve_location_id(
        state.world, _resolve(step.location, ctx) or ctx.location)
    gate_locs = (
        {g.location_id for g in state.gates} if step.gate_location else set())
    wanted_name = (step.name or "").strip().lower()

    candidates = []
    for m in state.monsters:
        if step.any_location:
            pass  # любая локация поля — не фильтруем по месту
        elif step.gate_location:
            if m.location_id not in gate_locs:
                continue
        elif loc:
            if m.location_id != loc:
                continue
        if wanted_name and (m.name or "").strip().lower() != wanted_name:
            continue
        if step.epic is not None and bool(m.epic) != bool(step.epic):
            continue
        candidates.append(m)
    options = [str(m.token_id) for m in candidates]
    if not options:
        return log_models.ChooseMonsterLog(skipped="нет подходящих монстров")

    raw_pid = _resolve(step.player_id, ctx)
    if raw_pid is None:
        raw_pid = ctx.player_id
    pid = int(raw_pid) if raw_pid else None
    if pid is None or pid not in state.investigators:
        pid = min(state.investigators) if state.investigators else None
    if pid is None:
        raise EffectError("Не указан сыщик для выбора монстра")

    steps = [
        bind_deferred(
            s.model_dump(), ctx,
            keep=("monster_token_id", "monster_toughness", "monster_name",
                  "monster_epic"),
        )
        for s in step.steps
    ]
    if len(options) == 1:
        token_id = int(options[0])
        local = EffectContext.from_any(ctx)
        local.choice = Choice(monster_token_id=token_id)
        local.monster_token_id = token_id
        chosen = candidates[0]
        local.monster_name = chosen.name or ""
        local.monster_epic = bool(chosen.epic)
        local.monster_toughness = int(chosen.toughness or 0)
        if not local.location:
            local.location = (
                candidates[0].location_id if step.any_location else loc)
        substeps = apply_steps(game, steps, local)
        return log_models.ChooseMonsterLog(
            options=options, pending=False, chosen=token_id, log=substeps)

    pending = reactions.build_monster_pending(
        game, player_id=pid, options=options, steps=steps,
        prompt=step.prompt, location=loc or None,
        **_deferred_ids(ctx),
    )
    return log_models.ChooseMonsterLog(
        options=options, pending=True, pending_id=pending.id)


def _op_choose_player(
    game, step: effect_models.ChoosePlayerStep, ctx: EffectContext
):
    """Игрок выбирает сыщика; шаги применяются после ответа.

    Варианты — сыщики партии (кроме выбирающего, если `exclude_self`).
    Фильтры: `location_type` (тип локации), `condition` (условие для
    кандидата как цели: 3153 «Ложные обвинения» — «у которого есть хотя
    бы 1 актив-союзник»), `most_items` (только сыщик(и) с наибольшим
    числом карт-предметов: 3159 «Переменчивая фортуна»).
    Один вариант — шаги сразу (без вопроса). Иначе
    `pending_choice(kind="player")`; ответ — `/reaction` с
    `choice={"player_id": ...}` (или `player_id` в choice).
    """
    from apps.game.engine import reactions

    state = _state(game)
    raw_pid = _resolve(step.player_id, ctx)
    if raw_pid is None:
        raw_pid = ctx.player_id
    chooser = int(raw_pid) if raw_pid else None
    if chooser is None or chooser not in state.investigators:
        chooser = min(state.investigators) if state.investigators else None
    if chooser is None:
        raise EffectError("Не указан сыщик для выбора")
    if ctx.spell_self_choice:
        # 3092 «Необузданная магия»: «если эффект заклинания касается
        # выбранного сыщика, сыщик должен выбрать себя».
        steps = [bind_ctx(s.model_dump(), ctx) for s in step.steps]
        local = EffectContext.from_any(ctx)
        local.choice = Choice(player_id=chooser)
        substeps = apply_steps(game, steps, local)
        return log_models.ChoosePlayerLog(
            options=[str(chooser)], chosen=chooser, log=substeps)
    options = sorted(int(pid) for pid in state.investigators)
    if step.exclude_self:
        options = [pid for pid in options if pid != chooser]
    if step.location_type:
        world = state.world
        filtered = []
        for pid in options:
            inv = state.investigators.get(pid)
            loc = inv.location_id if inv is not None else ""
            place = world.get(loc)
            if place is not None and place.type == step.location_type:
                filtered.append(pid)
        options = filtered
    if step.condition is not None:
        filtered = []
        for pid in options:
            cand = ctx.model_copy(
                update={"player_id": pid, "target_player_id": pid})
            if evaluate_condition(game, step.condition, cand):
                filtered.append(pid)
        options = filtered
    if step.most_items:
        counts: dict[int, int] = {}
        for pid in options:
            inv = state.investigators.get(pid)
            counts[pid] = (
                sum(
                    1
                    for bucket in _item_buckets_for(None)
                    for _item in getattr(inv.inventory, bucket)
                )
                if inv is not None else 0
            )
        if counts:
            best = max(counts.values())
            options = [pid for pid in options if counts.get(pid) == best]
    if not options:
        return log_models.ChoosePlayerLog(skipped="нет вариантов")

    steps = [bind_ctx(s.model_dump(), ctx) for s in step.steps]
    if len(options) == 1:
        local = EffectContext.from_any(ctx)
        local.choice = Choice(player_id=options[0])
        substeps = apply_steps(game, steps, local)
        return log_models.ChoosePlayerLog(
            options=[str(o) for o in options], chosen=options[0],
            log=substeps)
    pending = reactions.build_player_pending(
        game, player_id=chooser, options=[str(o) for o in options],
        steps=steps, prompt=step.prompt, location=ctx.location or None,
        **_deferred_ids(ctx),
    )
    return log_models.ChoosePlayerLog(
        options=[str(o) for o in options], pending=True,
        pending_id=pending.id)


def _op_modify_cost(game, step: effect_models.ModifyCostStep, ctx: EffectContext):
    """Пассивка: сообщить действию «Приобретение активов» скидку/цену.

    Сама по себе state не меняет — действие читает `ModifyCostLog` из лога
    пассивок сыщика (`do_acquire`).
    """
    return log_models.ModifyCostLog(
        player_id=int(ctx.player_id or 0),
        amount=int(step.amount), min_cost=int(step.min_cost))


def _op_acquire_gift(game, step: effect_models.AcquireGiftStep, ctx: EffectContext):
    """Пассивка: разрешить дарить купленные активы другим (флаг для do_acquire)."""
    return log_models.AcquireGiftLog(player_id=int(ctx.player_id or 0))


def _op_trade_anywhere(game, step: effect_models.TradeAnywhereStep, ctx: EffectContext):
    """Свойство: обмен в любой локации (флаг для do_trade)."""
    return log_models.TradeAnywhereLog(
        player_id=int(ctx.player_id or 0), items=step.items)


def _op_forbid_rest(game, step: effect_models.ForbidRestStep, ctx: EffectContext):
    """Пассивный запрет отдыха (op=forbid_rest; 3024 «Под наблюдением»).

    Шаг-маркер пассивной стороны карты Мифа (`trigger=passive`): действия
    движка читают его через `effect_hooks.ongoing_passive_steps`
    (`actions.do_rest`). Состояние не меняет.
    """
    return log_models.ForbidRestLog()


def _op_forbid_close_gate(
    game, step: effect_models.ForbidCloseGateStep, ctx: EffectContext
):
    """Пассивный запрет закрывать врата (op=forbid_close_gate; 3040).

    Шаг-маркер (`trigger=passive`, «Таинственное сияние»): читается
    `effects._op_close_gate` через `effect_hooks.ongoing_passive_steps`.
    Состояние не меняет.
    """
    return log_models.ForbidCloseGateLog()


def _op_forbid_expedition(
    game, step: effect_models.ForbidExpeditionStep, ctx: EffectContext
):
    """Пассивный запрет экспедиционных контактов (op=forbid_expedition).

    Шаг-маркер (`trigger=passive`, 3043 «Тайны прошлого»): читается
    `encounters.available_encounters` через
    `effect_hooks.ongoing_passive_steps`. Состояние не меняет.
    """
    return log_models.ForbidExpeditionLog()


def _op_search_ambush(
    game, step: effect_models.SearchAmbushStep, ctx: EffectContext
):
    """Засада вместо поискового контакта (op=search_ambush; 3100).

    Шаг-маркер (`trigger=passive`, «Тщательно оберегаемые секреты»):
    читается `encounters.resolve_encounter` через
    `effect_hooks.ongoing_passive_steps`. Состояние не меняет.
    """
    return log_models.SearchAmbushLog()


def _op_replace_doom_increase(
    game, step: effect_models.ReplaceDoomIncreaseStep, ctx: EffectContext
):
    """Пассивная замена повышения безысходности (op=replace_doom_increase).

    Шаг-маркер (`trigger=passive`, 3192 «Земля содрогнётся»): при
    `amount > 0` `_op_modify_doom` находит его через
    `effect_hooks.ongoing_passive_steps` и выполняет вложенные `steps`
    вместо сдвига безысходности. Состояние не меняет.
    """
    return log_models.ReplaceDoomIncreaseLog(active=True)


def _op_awaken_ancient(
    game, step: effect_models.AwakenAncientStep, ctx: EffectContext
):
    """Перевернуть лист Древнего (op=awaken_ancient; Сизигия).

    Вызывает `mythos.awaken`: флаг `ancient_awakened`, последняя тайна
    (`mysteries.on_awakening`) и триггеры `on_awakening` листа и прелюдии.
    """
    from apps.game.engine import mythos

    awakened = mythos.awaken(game)
    return log_models.AwakenAncientLog(awakened=awakened)


def _op_resolve_encounter(
    game, step: effect_models.ResolveEncounterStep, ctx: EffectContext
):
    """Разыграть контакт (op=resolve_encounter; возобновление после засады).

    Вызывает `encounters.resolve_encounter` для сыщика контекста
    (`ctx.player_id`) и колоды `kind` (пусто — `ctx.encounter_kind`).
    `ignore_ambush` отключает повторную засаду (3100: «Если сыщик победил
    его, он разыгрывает поисковый контакт как обычно»). `force: true` —
    без проверки доступности контакта (3044: «он разыгрывает контакт в
    Ином мире»). Активная карта Мифа из контекста пробрасывается в контакт
    (`ongoing_card_id`) — её пассивные правила продолжают действовать
    (3044: «закрыть врата → прекратить этот слух»). Ошибка контакта не
    роняет эффект — фиксируется в `ResolveEncounterLog.skipped`.
    """
    from apps.game.engine import encounters

    kind = step.kind or (ctx.encounter_kind or "")
    if ctx.player_id is None:
        return log_models.ResolveEncounterLog(
            kind=kind, skipped="нет сыщика в контексте")
    ongoing_id = (
        ctx.ongoing_card_id if ctx.ongoing_card_id is not None
        else ctx.source_card_id)
    try:
        res = encounters.resolve_encounter(
            game, int(ctx.player_id), kind,
            zone=step.zone or ctx.zone, choice=ctx.choice,
            use_options=list(ctx.use_options or []),
            rng=ctx.rng,
            ignore_ambush=bool(step.ignore_ambush),
            force=bool(step.force),
            ongoing_card_id=ongoing_id)
    except encounters.EncounterError as exc:
        return log_models.ResolveEncounterLog(kind=kind, skipped=str(exc))
    card = res.card
    return log_models.ResolveEncounterLog(
        kind=kind,
        card_id=card.id if card is not None else None,
        name=card.name if card is not None else "",
        skipped=None if card is not None else "засада",
    )


def _op_modify_doom(game, step: effect_models.ModifyDoomStep, ctx: EffectContext):
    """Сдвинуть безысходность (op=modify_doom).

    `amount` может быть ссылкой (`$ctx.omen_elder_tokens` и т.п.) —
    значение резолвится из контекста. Это НЕ `mythos.modify_doom`:
    пробуждение/запрет снижения обрабатывает сам шаг (как раньше).

    Повышение (`amount > 0`) может быть заменено пассивным правилом
    активной карты Мифа (`replace_doom_increase`; 3192 «Земля содрогнётся»:
    «Когда должна повыситься безысходность, вместо этого разыграйте карту
    бедствия. Затем сбросьте эту карту») — тогда вместо сдвига выполняются
    вложенные шаги правила, `ModifyDoomLog.replaced = True`.
    """
    state = _state(game)
    raw = _resolve(step.amount, ctx)
    try:
        amount = int(raw)
    except (TypeError, ValueError):
        amount = 0
    if amount > 0:
        from apps.game.engine import effect_hooks

        replacements = effect_hooks.ongoing_passive_steps(
            game, "replace_doom_increase")
        if replacements:
            card_id, marker = replacements[0]
            rule_ctx = EffectContext.from_any(ctx)
            rule_ctx.ongoing_card_id = card_id
            rule_ctx.source_card_id = card_id
            sub_log = apply_steps(
                game, list(getattr(marker, "steps", None) or []), rule_ctx)
            return log_models.ModifyDoomLog(
                amount=0, doom=_state(game).doom,
                replaced=True, log=sub_log)
    state = _state(game)
    state.doom = state.doom + amount
    _save_state(game, state)
    return log_models.ModifyDoomLog(
        amount=amount, doom=state.doom)


def _elder_token_kwargs(step, ctx: EffectContext, state) -> dict[str, Any]:
    """Общие параметры места жетона Древних из шага/условия (с `$ctx.*`)."""
    place = step.place
    division = step.division
    if isinstance(division, str):
        division = _resolve(division, ctx)
    doom_value = step.doom_value
    if isinstance(doom_value, str):
        doom_value = _resolve(doom_value, ctx)
    location = ""
    if place == "location":
        raw_loc = (
            _resolve(step.location, ctx) if step.location else None
        ) or ctx.location
        location = resolve_location_id(state.world, raw_loc)
    player_id = None
    if place == "investigator":
        raw_pid = (
            _resolve(step.player_id, ctx)
            if step.player_id is not None else None
        )
        if raw_pid is None:
            raw_pid = ctx.player_id
        if raw_pid is not None:
            try:
                player_id = int(raw_pid)
            except (TypeError, ValueError):
                player_id = None
    card_id = None
    if place == "ongoing":
        raw_card = (
            _resolve(step.card_id, ctx) if step.card_id is not None else None
        )
        if raw_card is None:
            raw_card = (
                ctx.ongoing_card_id
                if ctx.ongoing_card_id is not None else ctx.source_card_id
            )
        card_id = _to_int(raw_card)
    return {
        "place": place,
        "division": _to_int(division),
        "symbol": step.symbol,
        "doom_value": _to_int(doom_value),
        "location": location,
        "player_id": player_id,
        "card_id": card_id,
    }


def _to_int(value) -> int | None:
    """Значение → int или None (для опциональных параметров)."""
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _run_ongoing_checks(game, ctx: EffectContext | None = None) -> None:
    """Перепроверить правила активных карт «если …» (`on_state_check`).

    Вызывается после операций, меняющих жетоны на активных картах Мифа или
    состав слухов/процессов (3093/3099/3101/3102/3103). Не запускается
    повторно изнутри самой проверки (`ctx.ongoing_check_active`).
    """
    if ctx is not None and getattr(ctx, "ongoing_check_active", False):
        return
    from apps.game.engine import effect_hooks

    effect_hooks.apply_ongoing_checks(
        game, rng=(ctx.rng if ctx is not None else None))


def _op_place_elder_token(
    game, step: effect_models.PlaceElderTokenStep, ctx: EffectContext
):
    """Положить жетон(ы) Древних (op=place_elder_token)."""
    from apps.game.engine import ancients as ancients_mod

    state = _state(game)
    kwargs = _elder_token_kwargs(step, ctx, state)
    count = _to_int(_resolve(step.count, ctx))
    placed = ancients_mod.add_elder_tokens(
        state, count=count if count is not None else 1, **kwargs)
    _save_state(game, state)
    _run_ongoing_checks(game, ctx)
    return log_models.PlaceElderTokenLog(placed=placed, **kwargs)


def _op_discard_elder_token(
    game, step: effect_models.DiscardElderTokenStep, ctx: EffectContext
):
    """Сбросить жетон(ы) Древних (op=discard_elder_token)."""
    from apps.game.engine import ancients as ancients_mod

    state = _state(game)
    kwargs = _elder_token_kwargs(step, ctx, state)
    kind_filter = getattr(step, "kind", None)
    if kind_filter and kwargs.get("place") == "ongoing":
        # «Сбросьте с карты слухов 1 жетон Древних» (3093 «Начало конца»):
        # берём активную карту нужного вида с жетонами Древних (первую).
        from apps.game.engine import ongoing as ongoing_mod

        entries = [
            entry
            for entry in ongoing_mod.ongoing_entries(state)
            if entry.tokens.elder > 0
            and (kind_filter == "any"
                 or (kind_filter == "rumor")
                 == (entry.kind == ongoing_mod.RUMOR_KIND))
        ]
        kwargs["card_id"] = (
            int(entries[0].card_id) if entries else None)
    count = _to_int(_resolve(step.count, ctx))
    removed = ancients_mod.remove_elder_tokens(
        state, count=count if count is not None else 1,
        all=bool(step.all), **kwargs)
    _save_state(game, state)
    _run_ongoing_checks(game, ctx)
    return log_models.DiscardElderTokenLog(removed=removed, **kwargs)


def _op_modify_sheet_tokens(
    game, step: effect_models.ModifySheetTokensStep, ctx: EffectContext
):
    """Изменить жетоны на листе Древнего (op=modify_sheet_tokens)."""
    from apps.game.engine import ancients as ancients_mod

    state = _state(game)
    amount = _to_int(_resolve(step.amount, ctx))
    total = ancients_mod.modify_sheet_tokens(
        state, kind=step.kind, amount=amount if amount is not None else 0)
    _save_state(game, state)
    return log_models.ModifySheetTokensLog(
        kind=step.kind, amount=amount or 0, total=total)


def _ongoing_card_id(step, ctx: EffectContext) -> int | None:
    """id активной карты для шага: явный `card_id` или карта-источник."""
    raw = (
        _resolve(step.card_id, ctx) if step.card_id is not None else None
    )
    if raw is None:
        raw = (
            ctx.ongoing_card_id
            if ctx.ongoing_card_id is not None else ctx.source_card_id
        )
    return _to_int(raw)


def _op_discard_ongoing(
    game, step: effect_models.DiscardOngoingStep, ctx: EffectContext
):
    """Прекратить слух / сбросить процесс (op=discard_ongoing).

    `select: true` — «прекратите 1 слух/процесс на выбор игрока» (3022
    «Предложение»): среди активных карт (фильтр `kind`) одна прекращается
    сразу, несколько — `pending kind="ongoing"`, ни одной — шаг
    пропускается.
    """
    from apps.game.engine import ongoing as ongoing_mod

    if step.select:
        from apps.game.engine import reactions

        state = _state(game)
        entries = ongoing_mod.ongoing_entries(state)
        if step.kind == "rumor":
            entries = [e for e in entries if e.kind == ongoing_mod.RUMOR_KIND]
        elif step.kind == "process":
            entries = [e for e in entries if e.kind != ongoing_mod.RUMOR_KIND]
        if not entries:
            return log_models.DiscardOngoingLog(
                kind=step.kind, removed=False, skipped="нет активных карт")
        if len(entries) == 1:
            only = entries[0]
            removed = ongoing_mod.discard_ongoing(
                game, card_id=int(only.card_id))
            _run_ongoing_checks(game, ctx)
            return log_models.DiscardOngoingLog(
                card_id=(removed.card_id if removed is not None
                         else int(only.card_id)),
                name=(removed.name if removed is not None else only.name),
                kind=step.kind,
                removed=removed is not None,
                options=[str(only.card_id)],
                chosen=int(only.card_id),
            )
        pid = _to_int(ctx.player_id)
        if pid is None or pid not in state.investigators:
            pid = min(state.investigators) if state.investigators else None
        if pid is None:
            raise EffectError("Не указан сыщик для выбора слуха")
        choices = [
            PendingOption(
                id=str(e.card_id), owner_id=pid, kind=step.kind,
                label=e.name)
            for e in entries
        ]
        pending = reactions.build_ongoing_pending(
            game, player_id=pid, choices=choices,
            prompt=step.prompt or "Выберите, какую активную карту прекратить",
            location=ctx.location or None,
            **_deferred_ids(ctx),
        )
        return log_models.DiscardOngoingLog(
            kind=step.kind, options=[str(e.card_id) for e in entries],
            pending=True, pending_id=pending.id)

    card_id = None
    if step.card_id is not None:
        card_id = _to_int(_resolve(step.card_id, ctx))
    elif not step.name:
        card_id = _to_int(
            ctx.ongoing_card_id
            if ctx.ongoing_card_id is not None else ctx.source_card_id)
    removed = ongoing_mod.discard_ongoing(
        game, card_id=card_id, name=step.name, kind=step.kind)
    _run_ongoing_checks(game, ctx)
    return log_models.DiscardOngoingLog(
        card_id=(removed.card_id if removed is not None else card_id),
        name=(removed.name if removed is not None else step.name),
        kind=step.kind,
        removed=removed is not None,
    )


def _op_place_card_token(
    game, step: effect_models.PlaceCardTokenStep, ctx: EffectContext
):
    """Положить жетоны на активную карту Мифа / личной истории."""
    from apps.game.engine import ongoing as ongoing_mod

    state = _state(game)
    count = _to_int(_resolve(step.count, ctx))
    n = count if count is not None else 1
    if getattr(step, "scope", "ongoing") == "personal":
        from apps.game.engine import personal as personal_mod

        raw_pid = (
            _resolve(step.player_id, ctx)
            if step.player_id is not None else None
        )
        pid = _to_int(raw_pid) if raw_pid is not None else _to_int(ctx.player_id)
        placed = (
            personal_mod.add_personal_tokens(
                state, pid, kind=step.kind, count=n)
            if pid is not None else 0
        )
        _save_state(game, state)
        return log_models.PlaceCardTokenLog(
            card_id=None, kind=step.kind, placed=placed)
    card_id = _ongoing_card_id(step, ctx)
    placed = ongoing_mod.add_card_tokens(
        state, kind=step.kind, count=n, card_id=card_id)
    _save_state(game, state)
    _run_ongoing_checks(game, ctx)
    return log_models.PlaceCardTokenLog(
        card_id=card_id, kind=step.kind, placed=placed)


def _op_discard_card_token(
    game, step: effect_models.DiscardCardTokenStep, ctx: EffectContext
):
    """Снять жетоны с активной карты Мифа / личной истории."""
    from apps.game.engine import ongoing as ongoing_mod

    state = _state(game)
    count = _to_int(_resolve(step.count, ctx))
    n = count if count is not None else 1
    if getattr(step, "scope", "ongoing") == "personal":
        from apps.game.engine import personal as personal_mod

        raw_pid = (
            _resolve(step.player_id, ctx)
            if step.player_id is not None else None
        )
        pid = _to_int(raw_pid) if raw_pid is not None else _to_int(ctx.player_id)
        removed = (
            personal_mod.remove_personal_tokens(
                state, pid, kind=step.kind, count=n, all=bool(step.all))
            if pid is not None else 0
        )
        _save_state(game, state)
        return log_models.DiscardCardTokenLog(
            card_id=None, kind=step.kind, removed=removed)
    card_id = _ongoing_card_id(step, ctx)
    removed = ongoing_mod.remove_card_tokens(
        state, kind=step.kind, count=n, card_id=card_id, all=bool(step.all))
    _save_state(game, state)
    _run_ongoing_checks(game, ctx)
    return log_models.DiscardCardTokenLog(
        card_id=card_id, kind=step.kind, removed=removed)


def _op_play_disaster(game, step: effect_models.PlayDisasterStep, ctx: EffectContext):
    """Разыграть карту бедствия (op=play_disaster)."""
    from apps.game.engine import disasters

    res = disasters.play_disaster(game, rng=ctx.rng)
    return log_models.PlayDisasterLog(
        card_id=res.card_id, name=res.name,
        played=res.skipped is None, skipped=res.skipped,
        log=res.log, errors=res.errors)


def _op_destroy_city(game, step: effect_models.DestroyCityStep, ctx: EffectContext):
    """Разрушить город (op=destroy_city)."""
    from apps.game.engine import disasters

    raw = (
        _resolve(step.location, ctx) if step.location else None
    ) or ctx.location
    if not raw:
        return log_models.DestroyCityLog(
            location="", destroyed=False, skipped="no_location")
    state = _state(game)
    loc = resolve_location_id(state.world, str(raw)) or str(raw)
    destroyed = disasters.destroy_city(game, str(raw))
    return log_models.DestroyCityLog(
        location=loc, destroyed=destroyed,
        skipped=None if destroyed else "not_destroyed")


def _op_start_adventure(game, step: effect_models.StartAdventureStep, ctx: EffectContext):
    """Открыть приключение серии/этапа (op=start_adventure)."""
    from apps.game.engine import adventures

    card = adventures.start_adventure(
        game, step.series, step.stage, rng=ctx.rng)
    return log_models.StartAdventureLog(
        card_id=card.id if card is not None else None,
        name=card.name if card is not None else "",
        series=step.series, stage=step.stage,
        started=card is not None,
        skipped=None if card is not None else "no_adventure_cards")


def _op_complete_adventure(game, step: effect_models.CompleteAdventureStep, ctx: EffectContext):
    """Завершить приключение и открыть следующий этап (op=complete_adventure)."""
    from apps.game.engine import adventures

    prev, next_card = adventures.complete_adventure(
        game, card_id=ctx.adventure_card_id,
        next_series=step.next_series, next_stage=step.next_stage,
        rng=ctx.rng)
    return log_models.CompleteAdventureLog(
        card_id=prev.card_id if prev is not None else None,
        name=prev.name if prev is not None else "",
        next_card_id=next_card.id if next_card is not None else None,
        next_name=next_card.name if next_card is not None else "",
        stage=prev.stage if prev is not None else "",
        finished=prev is not None and next_card is None)


def _op_set_adventure_location(game, step: effect_models.SetAdventureLocationStep, ctx: EffectContext):
    """Положить жетон приключения в локацию (op=set_adventure_location)."""
    from apps.game.engine import adventures

    raw = (
        _resolve(step.location, ctx) if step.location else None
    ) or ctx.location
    card_id = (
        ctx.adventure_card_id
        if ctx.adventure_card_id is not None else ctx.source_card_id
    )
    state = _state(game)
    loc = resolve_location_id(state.world, str(raw or "")) or str(raw or "")
    applied = adventures.set_adventure_location(
        game, str(raw or ""), card_id=card_id) if raw else False
    return log_models.SetAdventureLocationLog(location=loc, applied=applied)


def _op_set_expedition(
    game, step: effect_models.SetExpeditionStep, ctx: EffectContext
):
    """Поставить/переместить/убрать жетон экспедиции (op=set_expedition).

    `location` — id/имя/номер локации (`space-8`) или ссылка
    `$choice.location`; пусто — `ctx.location`. `remove: true` — убрать
    жетон с поля. Неизвестная/отсутствующая локация — `EffectError`.
    Меняет `GameState.expedition` (`Expedition.location_id`).
    """
    from apps.game.engine.state_models import Expedition

    state = _state(game)
    if step.remove:
        state.expedition = None
        _save_state(game, state)
        return log_models.SetExpeditionLog(removed=True)
    raw = _resolve(step.location, ctx) if step.location else None
    if not raw:
        raw = ctx.location
    loc = resolve_location_id(state.world, str(raw or ""))
    if not loc:
        raise EffectError(f"Локация экспедиции не задана: {raw}")
    if state.world and loc not in state.world:
        raise EffectError(f"Локация экспедиции не найдена на поле: {loc}")
    state.expedition = Expedition(location_id=loc)
    _save_state(game, state)
    return log_models.SetExpeditionLog(location_id=loc)


def _op_resolve_personal_story(game, step: effect_models.ResolvePersonalStoryStep, ctx: EffectContext):
    """Разрешить личную историю сыщика (op=resolve_personal_story)."""
    from apps.game.engine import personal as personal_mod

    raw_pid = (
        _resolve(step.player_id, ctx) if step.player_id is not None else None
    )
    pid = _to_int(raw_pid) if raw_pid is not None else _to_int(ctx.player_id)
    story = (
        personal_mod.resolve_personal_story(game, pid, step.outcome)
        if pid is not None else None
    )
    return log_models.ResolvePersonalStoryLog(
        player_id=pid,
        card_id=story.card_id if story is not None else None,
        outcome=step.outcome,
        outcome_card_id=(
            story.outcome_card_id if story is not None else None),
        applied=story is not None)


def _op_forbid_encounter(
    game, step: effect_models.ForbidEncounterStep, ctx: EffectContext
):
    """Запретить сыщику контакты в этой фазе (op=forbid_encounter)."""
    raw_pid = (
        _resolve(step.player_id, ctx) if step.player_id is not None else None
    )
    if raw_pid is None:
        raw_pid = ctx.player_id
    pid = _to_int(raw_pid)
    state = _state(game)
    inv = state.investigators.get(pid) if pid is not None else None
    if inv is None:
        return log_models.ForbidEncounterLog(player_id=pid, applied=False)
    inv.encounters_locked = True
    _save_state(game, state)
    return log_models.ForbidEncounterLog(player_id=pid, applied=True)


def _op_advance_mystery(
    game, step: effect_models.AdvanceMysteryStep, ctx: EffectContext
):
    """Приоткрыть текущую тайну (op=advance_mystery).

    Прогресс тайны растёт на `amount` (может быть ссылкой `$ctx.x` или
    отрицательным); при достижении `target` или `solve: true` тайна
    разгадывается. Победа при `solved >= required` (число — из листа
    Древнего) ставит `state.outcome = "victory"`.
    """
    from apps.game.engine import mysteries

    raw_amount = _resolve(step.amount, ctx)
    try:
        amount = int(raw_amount)
    except (TypeError, ValueError):
        amount = 0
    res = mysteries.advance_mystery(
        game, amount, solve=bool(step.solve), rng=ctx.rng)
    return log_models.AdvanceMysteryLog(
        card_id=res.card_id, name=res.name, progress=res.progress,
        target=res.target, solved=res.solved,
        solved_count=res.solved_count, required=res.required,
        adventure_card_id=res.adventure_card_id,
        adventure_name=res.adventure_name,
        adventure_stage=res.adventure_stage,
        adventure_elder_tokens=res.adventure_elder_tokens,
        victory=res.victory, is_final=res.is_final, skipped=res.skipped)


def _op_end_game(
    game, step: effect_models.EndGameStep, ctx: EffectContext
):
    """Завершить партию по правилу карты (op=end_game).

    Ставит `state.outcome` ("victory"/"defeat"); в `finished` партию
    переводит сервис (`services._apply_outcome`) после сохранения state.
    """
    state = _state(game)
    state.outcome = step.result
    _save_state(game, state)
    return log_models.EndGameLog(result=step.result, reason=step.reason)


def _count_elder_tokens_for_step(
    state: GameState,
    step: effect_models.CountStep,
    ctx: EffectContext,
    symbol: str | None,
) -> int:
    """Жетоны Древних по параметрам шага `count` (как условие elder_tokens).

    `place` не задан — сумма по всем местам (знамения/безысходность/
    локации/сыщики/карты Мифа). `symbol` — знак для делений знамений
    (уже нормализованный, см. `mythos.normalize_symbol`).
    """
    from apps.game.engine import ancients

    if step.place is None:
        return sum(
            ancients.count_elder_tokens(state, place=place)
            for place in (
                "omen", "doom", "location", "investigator", "ongoing")
        )
    location = ""
    if step.place == "location":
        location = _board_location(
            state, _resolve(step.location, ctx), ctx.location)
    player_id = None
    if step.place == "investigator":
        try:
            player_id = _target_player_id(step, ctx)
        except EffectError:
            player_id = None
    return ancients.count_elder_tokens(
        state,
        place=step.place,
        division=(
            _to_int(_resolve(step.division, ctx))
            if step.division is not None else None
        ),
        symbol=symbol if step.place == "omen" else None,
        doom_value=(
            _to_int(_resolve(step.doom_value, ctx))
            if step.doom_value is not None else None
        ),
        location=location,
        player_id=player_id,
        card_id=(
            _to_int(_resolve(step.card_id, ctx))
            if step.place == "ongoing" else None
        ),
    )


def _count_card_tokens_for_step(
    state: GameState,
    step: effect_models.CountStep,
    ctx: EffectContext,
) -> int:
    """Жетоны на карте Мифа по параметрам шага `count`.

    `card_id` (в т.ч. ссылка) — конкретная карта; иначе по `name` ищем
    активную карту с таким именем; без обоих — сумма по всем активным
    картам Мифа.
    """
    from apps.game.engine import ongoing as ongoing_mod

    card_id = (
        _to_int(_resolve(step.card_id, ctx))
        if step.card_id is not None else None
    )
    if card_id is None and step.name:
        for entry in ongoing_mod.ongoing_entries(state):
            if entry.name == step.name:
                card_id = int(entry.card_id)
                break
    return ongoing_mod.count_card_tokens(
        state, kind=step.kind, card_id=card_id)


def _op_count(
    game, step: effect_models.CountStep, ctx: EffectContext
):
    """Посчитать объекты и сохранить число в контекст (op=count).

    Число кладётся в `ctx.<store_as>` (по умолчанию `ctx.count`) и
    доступно следующим шагам как ссылка `$ctx.count` — так задаются
    динамические количества («потеряйте столько же рассудка, сколько…»).
    """
    from apps.game.engine import mythos, ongoing as ongoing_mod

    state = _state(game)
    what = step.what
    symbol = mythos.normalize_symbol(
        _resolve(step.symbol, ctx), omen=_omen_symbol_of(state))

    if what in ("gates", "monsters", "clues"):
        location = _board_location(
            state, _resolve(step.location, ctx), ctx.location)
    else:
        location = ""

    if what == "gates":
        gates = [g for g in state.gates if not location
                 or g.location_id == location]
        if symbol:
            gates = [g for g in gates if g.symbol == symbol]
        count = len(gates)
    elif what == "monsters":
        count = sum(
            1 for m in state.monsters
            if not location or m.location_id == location)
    elif what == "clues":
        count = sum(
            1 for c in state.clues_on_board
            if not location or c.location_id == location)
    elif what in ("rumors", "processes", "ongoing"):
        kind = {"rumors": "rumor", "processes": "process"}.get(what, "any")
        count = ongoing_mod.count_ongoing(state, kind=kind)
    elif what == "investigators":
        count = len(state.investigators)
    elif what == "defeated":
        count = sum(1 for inv in state.investigators.values() if inv.defeated)
    elif what == "delayed":
        count = sum(1 for inv in state.investigators.values() if inv.delayed)
    elif what == "elder_tokens":
        count = _count_elder_tokens_for_step(state, step, ctx, symbol)
    elif what == "card_tokens":
        count = _count_card_tokens_for_step(state, step, ctx)
    elif what == "conditions":
        pid = _target_player_id(step, ctx)
        inv = _inv(game, pid)
        count = sum(
            1 for c in inv.inventory.conditions
            if _item_matches(c, step.subtype))
    elif what == "items":
        # Карты-предметы инвентаря (вещи/заклинания и т.п.): «потеряйте 1
        # здоровье за каждую оставшуюся у него вещь» (3016); `magical` —
        # только волшебное имущество (3086).
        pid = _target_player_id(step, ctx)
        inv = _inv(game, pid)
        count = sum(
            1
            for bucket in _item_buckets_for(step.item_type)
            for item in getattr(inv.inventory, bucket)
            if _item_matches(item, step.subtype)
            and (not step.magical or _item_magical(item, bucket))
        )
    elif what == "tickets":
        pid = _target_player_id(step, ctx)
        inv = _inv(game, pid)
        count = sum(
            1 for t in inv.inventory.tickets
            if not step.subtype or t.transport == step.subtype)
    elif what == "clues_inventory":
        pid = _target_player_id(step, ctx)
        count = _inv(game, pid).inventory.clue_count()
    elif what == "health":
        # Текущее здоровье сыщика: «теряет всё здоровье, кроме 1»
        # (3156 «Работа на грани») — count + subtract → lose.
        pid = _target_player_id(step, ctx)
        count = _inv(game, pid).health
    elif what == "sanity":
        # Текущий рассудок сыщика (3163 «Всё могло быть и хуже»).
        pid = _target_player_id(step, ctx)
        count = _inv(game, pid).sanity
    elif what == "focus":
        # Жетоны собранности сыщика (проверка «есть ли собранность»: 3151).
        pid = _target_player_id(step, ctx)
        count = _inv(game, pid).inventory.focus_count()
    elif what == "destroyed_cities":
        count = len(state.destroyed_cities)
    elif what == "adventures":
        count = len(state.adventures)
    else:
        raise EffectError(f"Неизвестный what для count: {what}")

    count = int(count)
    if step.half:
        # «Половина [число сыщиков]» / «половина числа врат» — вверх.
        count = (count + 1) // 2
    if step.multiply is not None:
        # «По 2 рассудка за каждое соглашение» (3095).
        count = count * int(_amount(step.multiply, ctx, 1))
    if step.subtract is not None:
        # «Каждый жетон … сокращает нужное число на 1» (3045).
        count = max(0, count - _amount(step.subtract, ctx, 0))
    setattr(ctx, step.store_as, count)
    return log_models.CountLog(
        what=what, count=count, store_as=step.store_as)


def _op_advance_omen(
    game, step: effect_models.AdvanceOmenStep, ctx: EffectContext
):
    """Сдвинуть жетон знамений (op=advance_omen).

    `steps` — на сколько делений (может быть ссылкой и отрицательным:
    «против часовой стрелки»). Безысходность за врата, совпавшие с новым
    знаком, считается в `mythos.advance_omen` по правилам.
    """
    from apps.game.engine import mythos

    steps = _amount(step.steps, ctx, 1)
    res = mythos.advance_omen(game, steps)
    return log_models.AdvanceOmenLog(
        omen=res.omen, symbol=res.symbol, doom=res.doom, gates=res.gates)


def _op_set_omen(
    game, step: effect_models.SetOmenStep, ctx: EffectContext
):
    """Поставить жетон знамений на деление круга (op=set_omen; 3011).

    «Ведущий сыщик может переместить жетон знамений на любое деление
    круга по своему выбору, не повышая безысходность»: `choose: true` —
    вопрос игроку (`pending kind="omen"`), в опциях — номер деления и
    знак (у круга 4 деления, «синий» встречается дважды, поэтому
    выбирается КОНКРЕТНОЕ положение). Ответ — `choice={"omen": N}`.
    Безысходность за врата нового знака повышается только при
    `advance_doom: true` (по умолчанию НЕТ).
    """
    from apps.game.engine import mythos, reactions

    advance_doom = bool(step.advance_doom)
    if step.choose:
        pid = _target_player_id(step, ctx)
        symbols = mythos.OMEN_SYMBOLS
        choices = [
            PendingOption(
                id=str(index), owner_id=pid, kind="omen",
                label=f"деление {index + 1}: {symbol}",
                data={"index": index, "symbol": symbol},
            )
            for index, symbol in enumerate(symbols)
        ]
        pending = reactions.build_omen_pending(
            game, player_id=pid, choices=choices,
            steps=[{
                "op": "set_omen",
                "index": "$choice.omen",
                "advance_doom": advance_doom,
            }],
            prompt=step.prompt or "Выберите деление круга знамений",
            location=ctx.location or None,
            **_deferred_ids(ctx),
        )
        return log_models.SetOmenLog(
            omen=mythos.omen_index(game),
            symbol=mythos.omen_symbol(game),
            doom=_state(game).doom,
            pending=True, pending_id=pending.id)
    raw = _resolve(step.index, ctx)
    index = _to_int(raw) if raw is not None else mythos.omen_index(game)
    if index is None:
        raise EffectError("Не указано деление круга знамений")
    res = mythos.set_omen(game, index, advance_doom=advance_doom)
    return log_models.SetOmenLog(
        omen=res.omen, symbol=res.symbol, doom=res.doom, gates=res.gates,
        chosen=int(index))


def _op_close_gate_ends_rumor(
    game, step: effect_models.CloseGateEndsRumorStep, ctx: EffectContext
):
    """Маркер пассивного правила «закрыть врата → прекратить слух» (3044).

    Само правило применяет `_op_close_gate`: если контакт разыгран этой
    активной картой (`ctx.ongoing_card_id`), закрытие врат заменяется
    прекращением слуха.
    """
    return log_models.CloseGateEndsRumorLog()


def _op_discard_reserve(
    game, step: effect_models.DiscardReserveStep, ctx: EffectContext
):
    """Сбросить все карты резерва активов (op=discard_reserve; 3030).

    Карты резерва уходят в сброс колоды активов; резерв НЕ добирается
    (добор — отдельным шагом `fill_reserve`).
    """
    from apps.game.engine import state as state_mod

    if step.max_cost is None:
        discarded = state_mod.discard_asset_reserve(game)
    else:
        # «Сбросьте из резерва все активы стоимостью 2 или меньше» (3095
        # «Коррумпированный бизнес»): сбрасываем только дешёвые активы,
        # дорогие остаются в резерве (резерв не добирается).
        state = _state(game)
        max_cost = int(step.max_cost)
        kept: list[int] = []
        discarded = []
        for card_id in list(state.asset_reserve):
            card = Card.objects.filter(id=card_id).first()
            cost = (
                int(card.cost)
                if card is not None and card.cost is not None else 0)
            if cost <= max_cost:
                discarded.append(card_id)
            else:
                kept.append(card_id)
        if discarded:
            state.asset_reserve = kept
            if state.asset_deck is not None:
                state.asset_deck.discard.extend(discarded)
            _save_state(game, state)
    return log_models.DiscardReserveLog(
        card_ids=list(discarded), count=len(discarded))


def _op_fill_reserve(
    game, step: effect_models.FillReserveStep, ctx: EffectContext
):
    """Выложить карты колоды активов в резерв (op=fill_reserve; 3030).

    Резерв добирается до `count` карт верхом колоды активов (при
    исчерпании — перемешанным сбросом). Возвращает лог с итогом резерва.
    """
    from apps.game.engine import state as state_mod

    count = max(0, _amount(step.count, ctx, state_mod.RESERVE_SIZE))
    reserve = state_mod.refill_asset_reserve(
        game, size=count, rng=ctx.rng)
    return log_models.FillReserveLog(
        card_ids=list(reserve), count=len(reserve))


def _op_return_solved_mystery(
    game, step: effect_models.ReturnSolvedMysteryStep, ctx: EffectContext
):
    """Вернуть разгаданную тайну в колоду тайн (op=return_solved_mystery).

    «Замешайте разгаданную тайну обратно в колоду» (3007 «Всё напрасно»):
    последние разгаданные тайны (`count`, по умолчанию 1) возвращаются в
    колоду тайн, колода перемешивается, число разгаданных тайн
    уменьшается.
    """
    from apps.game.engine import mysteries

    count = max(1, _amount(step.count, ctx, 1))
    returned = mysteries.return_solved_mystery(
        game, count=count, rng=ctx.rng)
    return log_models.ReturnSolvedMysteryLog(
        card_ids=[int(ref.card_id) for ref in returned],
        names=[ref.name for ref in returned],
        count=len(returned))


def _op_set_doom(game, step: effect_models.SetDoomStep, ctx: EffectContext):
    """Установить безысходность в значение (op=set_doom; 3046).

    «Повысьте безысходность до 0»: считается дельта до `value` и
    применяется `mythos.modify_doom` — с правилами пробуждения, запретом
    снижения после пробуждения и триггерами `on_doom`.
    """
    from apps.game.engine import mythos

    value = max(0, _amount(step.value, ctx, 0))
    current = int(_state(game).doom)
    delta = value - current
    res = mythos.modify_doom(game, delta) if delta else None
    doom_now = int(_state(game).doom)
    return log_models.SetDoomLog(
        value=value, doom=doom_now,
        delta=int(res.delta) if res is not None else 0,
        awakened=mythos.is_awakened(game))


def _op_remove_assets_by_cost(
    game, step: effect_models.RemoveAssetsByCostStep, ctx: EffectContext
):
    """Убрать в коробку активы по цене (op=remove_assets_by_cost; 3048).

    «Найдите в колоде активов, сбросе и резерве все активы, цена которых
    равна числу жетонов Древних на этой карте или больше, и уберите их в
    коробку»: `min_cost` — нижняя граница цены (может быть ссылкой
    `$ctx.elders`). Резерв после изъятия не добирается.
    """
    from apps.game.engine import state as state_mod

    min_cost = max(0, _amount(step.min_cost, ctx, 0))
    removed = state_mod.remove_assets_by_cost(game, min_cost)
    return log_models.RemoveAssetsByCostLog(
        min_cost=min_cost, card_ids=list(removed), count=len(removed))


def _op_reckoning(
    game, step: effect_models.ReckoningStep, ctx: EffectContext
):
    """Разыграть Расплату `times` раз (op=reckoning).

    Каждый розыгрыш проходит `on_reckoning` источников по `scope`:
    `all` — всех (монстры, Древний, слухи/процессы, инвентари сыщиков),
    `monsters` — только монстров (3025), `mythos` — только активных карт
    Мифа (3026), `conditions` — только состояний (3027).
    `ones: true` — на всех бросках кубиков выпадает 1 (`dice.OnesRng`).
    Записи лога собираются в один список; `times` может быть ссылкой.
    """
    from apps.game.engine import effect_hooks

    times = max(0, _amount(step.times, ctx, 1))
    rng = ctx.rng
    if step.ones:
        rng = dice_mod.OnesRng(rng)
    entries: list = []
    for _ in range(times):
        res = effect_hooks.apply_reckoning(
            game, rng=rng, scope=step.scope)
        entries.extend(res.log)
    return log_models.ReckoningLog(times=times, log=entries)


def _op_discard_gates(
    game, step: effect_models.DiscardGatesStep, ctx: EffectContext
):
    """Снять врата с поля в сброс врат (op=discard_gates).

    `symbol` — фильтр по знаку (`"omen"` — текущий знак жетона
    знамений, конкретный знак или не задан — все врата). `location` —
    фильтр по локации врат (id/имя или ссылка `$choice.location`:
    «сбросьте 1 врата на свой выбор»). Жетоны врат возвращаются лицом
    вверх в сброс врат; монстры и улики в локациях не трогаются.
    """
    from apps.game.engine import mythos, tokens

    state = _state(game)
    symbol = mythos.normalize_symbol(
        _resolve(step.symbol, ctx), omen=_omen_symbol_of(state))
    raw_location = _resolve(step.location, ctx)
    location = (
        resolve_location_id(state.world, str(raw_location))
        if raw_location else ""
    )
    kept = []
    locations: list[str] = []
    for gate in state.gates:
        if location and gate.location_id != location:
            kept.append(gate)
            continue
        if symbol and gate.symbol != symbol:
            kept.append(gate)
            continue
        locations.append(gate.location_id)
        if gate.token_location_id:
            tokens.return_gate_token(
                state,
                location_id=gate.token_location_id,
                symbol=gate.symbol,
            )
    if locations:
        state.gates = kept
        _save_state(game, state)
    return log_models.DiscardGatesLog(
        symbol=symbol, locations=locations, count=len(locations))


# Корзины инвентаря, которые обнуляются при сбросе имущества сыщика
# (`state_models.INVENTORY_ALL_BUCKETS` — карты + жетоны).


def _op_discard_defeated(
    game, step: effect_models.DiscardDefeatedStep, ctx: EffectContext
):
    """Сбросить имущество побеждённых сыщиков (op=discard_defeated).

    Всё имущество побеждённых сыщиков уходит из инвентарей: карты
    (активы/уникальные/заклинания/артефакты/состояния) возвращаются в
    свои колоды/сброс по правилам (`state.return_card_to_deck`), жетоны
    (билеты/улики/собранность/ресурсы) убираются в коробку/банк.
    `remove: true` — дополнительно убрать самих побеждённых сыщиков из
    `state.investigators` («фишки и листы в коробку»).
    """
    from apps.game.engine.state import return_card_to_deck

    state = _state(game)
    defeated_keys = [
        pid for pid, inv in state.investigators.items() if inv.defeated
    ]
    if not defeated_keys:
        return log_models.DiscardDefeatedLog()
    player_ids = [int(pid) for pid in defeated_keys]
    card_ids: list[int] = []
    for pid in defeated_keys:
        inv = state.investigators[pid]
        for bucket in INVENTORY_ALL_BUCKETS:
            items = list(getattr(inv.inventory, bucket))
            if not items:
                continue
            setattr(inv.inventory, bucket, [])
            for item in items:
                cid = getattr(item, "card_id", None)
                if cid:
                    card_ids.append(int(cid))
    removed: list[int] = []
    if step.remove:
        removed = list(player_ids)
        for pid in defeated_keys:
            state.investigators.pop(pid, None)
    _save_state(game, state)

    # Карты возвращаем в колоды/сброс по одной: каждая операция
    # перечитывает state из game, поэтому вызывается ПОСЛЕ сохранения
    # обнулённых инвентарей.
    for card_id in card_ids:
        card = Card.objects.filter(id=card_id).first()
        if card is not None:
            return_card_to_deck(game, card, rng=ctx.rng)
    return log_models.DiscardDefeatedLog(
        player_ids=player_ids, cards=len(card_ids), removed=removed)


def _op_discard_tickets(
    game, step: effect_models.DiscardTicketsStep, ctx: EffectContext
):
    """Убрать билеты (op=discard_tickets).

    `transport` — только билеты указанного транспорта; не задан — все
    билеты. `target`: `"all"` (по умолчанию) — у всех сыщиков, иначе
    цель шага (`self`/`other`/`active`/player_id).
    """
    state = _state(game)
    target = _resolve(step.target, ctx)
    if target in ("all", None):
        player_ids = [int(pid) for pid in state.investigators]
    else:
        player_ids = [_target_player_id(step, ctx)]
    changed: list[int] = []
    count = 0
    for pid in player_ids:
        inv = state.investigators.get(pid)
        if inv is None:
            continue
        keep = []
        removed = 0
        for ticket in inv.inventory.tickets:
            if step.transport and ticket.transport != step.transport:
                keep.append(ticket)
            else:
                removed += 1
        if removed:
            inv.inventory.tickets = keep
            changed.append(pid)
            count += removed
    if count:
        _save_state(game, state)
    return log_models.DiscardTicketsLog(
        transport=step.transport, player_ids=changed, count=count)


def _card_matches_location(card: Card, location: str, loc_name: str) -> bool:
    """Относится ли карта контакта к локации (имя карты / заголовок стороны).

    У контактов экспедиций/руин имя вида «Лондон #1», а заголовок
    стороны — «Лондон»; сравниваем оба с именем и id локации.
    """
    names: set[str] = set()
    name = (card.name or "").strip()
    if name:
        names.add(name.split(" #", 1)[0].strip().lower())
    for side in (card.data or {}).get("sides") or []:
        title = str(side.get("title") or "").strip()
        if title:
            names.add(title.lower())
    targets = {
        t for t in (loc_name.strip().lower(), location.strip().lower()) if t
    }
    return bool(names & targets)


def _op_remove_encounter_cards(
    game, step: effect_models.RemoveEncounterCardsStep, ctx: EffectContext
):
    """Изъять из колоды контактов карты локации (op=remove_encounter_cards).

    «Найдите в колоде контактов все карты, соответствующие локации, и
    уберите их в коробку, затем перемешайте колоду»: карты изымаются и
    из неоткрытой части колоды, и из её сброса, после чего колода
    перемешивается (`shuffle: false` — не перемешивать).
    """
    from apps.game.engine.state import EncounterDeck, location_name

    state = _state(game)
    raw_location = _resolve(step.location, ctx)
    location = (
        _board_location(state, raw_location)
        if raw_location else _board_location(state, "expedition")
    )
    deck_code = step.deck or "expedition"
    try:
        deck_kind = EncounterDeck(deck_code)
    except ValueError as exc:
        raise EffectError(f"Неизвестная колода контактов: {deck_code}") from exc
    deck = state.encounter_decks.get(deck_kind)
    if deck is None or not location:
        return log_models.RemoveEncounterCardsLog(
            deck=str(deck_kind), location=location)
    loc_name = location_name(state.world, location)
    candidates = list(dict.fromkeys(list(deck.cards) + list(deck.discard)))
    cards = {
        card.id: card
        for card in Card.objects.filter(id__in=candidates)
    } if candidates else {}
    removed = [
        card_id for card_id in candidates
        if card_id in cards
        and _card_matches_location(cards[card_id], location, loc_name)
    ]
    if not removed:
        return log_models.RemoveEncounterCardsLog(
            deck=str(deck_kind), location=location)
    dropped = set(removed)
    deck.cards = [cid for cid in deck.cards if cid not in dropped]
    deck.discard = [cid for cid in deck.discard if cid not in dropped]
    if step.shuffle:
        (ctx.rng or random.Random()).shuffle(deck.cards)
    _save_state(game, state)
    return log_models.RemoveEncounterCardsLog(
        deck=str(deck_kind),
        location=location,
        card_ids=removed,
        count=len(removed),
    )


def _op_place_clue(game, step: effect_models.PlaceClueStep, ctx: EffectContext):
    """Выкладывает улику(и) на поле из банка жетонов улик.

    При выкладывании в конкретную локацию лицо жетона игнорируется (но
    запоминается в `ClueOnBoard.token_location_id` для возврата в сброс),
    поэтому в локации может оказаться несколько улик. Без локации —
    локация берётся с лица жетона из банка; если жетонов нет ни в банке,
    ни в сбросе — локацию выбирает ведущий (`pending kind="location"`).
    `from_bank: false` — не тянуть жетон (шаги после выбора ведущего).
    """
    state = _state(game)
    explicit = _board_location(state, _resolve(step.location, ctx))
    count = max(0, _amount(step.count, ctx, 1) or 1)
    placed = 0
    pending_ids: list[str] = []
    for _ in range(max(0, int(count))):
        from apps.game.engine import mythos, tokens

        current = _state(game)
        token = None
        if step.from_bank and current.clue_deck is not None:
            token = tokens.draw_clue_token(current, rng=ctx.rng)
        location = explicit or (
            token.location_id if token is not None else None)
        if location is None:
            if current.clue_deck is not None:
                pending = mythos.lead_location_pending(
                    game,
                    prompt=(
                        "Жетонов улик не осталось: "
                        "выберите локацию для улики"),
                    steps=[{
                        "op": "place_clue",
                        "location": "$choice.location",
                        "from_bank": False,
                    }],
                )
                if pending is not None:
                    pending_ids.append(pending.id)
            continue
        clues = list(current.clues_on_board)
        clues.append(ClueOnBoard(
            location_id=location,
            token_location_id=(
                token.location_id if token is not None else ""),
        ))
        current.clues_on_board = clues
        _save_state(game, current)
        placed += 1
    return log_models.PlaceClueLog(
        location=explicit, count=placed, pending_ids=pending_ids)


def _op_take_clue(game, step: effect_models.TakeClueStep, ctx: EffectContext):
    """Берёт улику С ПОЛЯ в локации (поисковый контакт: «получите эту улику»).

    Улика в локации всегда одна; жетон убирается с поля и попадает в
    инвентарь сыщика. Если улики в локации нет — шаг ничего не делает
    (`taken=False`), чтобы не падать на нестандартных партиях.
    """
    pid = _target_player_id(step, ctx)
    state = _state(game)
    location = _board_location(
        state, _resolve(step.location, ctx), ctx.location)
    clues = list(state.clues_on_board)
    taken = False
    taken_face = location
    for i, c in enumerate(clues):
        if c.location_id == location:
            removed = clues.pop(i)
            taken = True
            taken_face = (
                getattr(removed, "token_location_id", "") or location)
            break
    if taken:
        state.clues_on_board = clues
        _save_state(game, state)
        inv = _inv(game, pid)
        inv.inventory.add_clues(1, location=taken_face)
        _save_inv(game, pid, inv)
    return log_models.TakeClueLog(
        player_id=pid, location=location, taken=taken)


def _op_move_clue(game, step: effect_models.MoveClueStep, ctx: EffectContext):
    """Перемещает улику с поля из `from` в `to`.

    По справочнику перемещение улики в занятую локацию не запрещено:
    в целевой локации может оказаться больше одной улики. Если в
    источнике улики нет — `moved=False` (не падаем).
    """
    state = _state(game)
    src = _board_location(
        state, _resolve(step.from_location, ctx), ctx.location)
    dst = _board_location(state, _resolve(step.to_location, ctx))
    if not src or not dst:
        raise EffectError("Не указаны локации для перемещения улики")
    clues = list(state.clues_on_board)
    moved = False
    for i, clue in enumerate(clues):
        if clue.location_id == src:
            clues.pop(i)
            clues.append(ClueOnBoard(
                location_id=dst,
                token_location_id=getattr(clue, "token_location_id", ""),
            ))
            moved = True
            break
    if moved:
        state.clues_on_board = clues
        _save_state(game, state)
    return log_models.MoveClueLog(
        from_location=src, to_location=dst, moved=moved)


def _op_discard_clue(game, step: effect_models.DiscardClueStep, ctx: EffectContext):
    location = _board_location(
        _state(game), _resolve(step.location, ctx), ctx.location)
    from apps.game.engine import tokens

    state = _state(game)
    clues = list(state.clues_on_board)
    removed = None
    for i, c in enumerate(clues):
        if c.location_id == location:
            removed = clues.pop(i)
            break
    state.clues_on_board = clues
    if removed is not None:
        face = getattr(removed, "token_location_id", "") or ""
        if face:
            tokens.return_clue_token(state, face)
    _save_state(game, state)
    return log_models.DiscardClueLog(location=location)


def _op_shuffle_encounter_deck(
    game, step: effect_models.ShuffleEncounterDeckStep, ctx: EffectContext
):
    """Перетасовать колоду контактов (op=shuffle_encounter_deck).

    «Перетасуйте колоду экспедиционных контактов и/или контактов
    таинственных руин» (3087/3094/3101): перемешиваются неоткрытые карты
    колоды `step.deck` (код `EncounterDeck`), сброс не трогаем. Колоды нет
    или в ней меньше 2 карт — пропуск (`skipped`).
    """
    state = _state(game)
    deck = state.encounter_decks.get(step.deck)
    if deck is None or not deck.cards:
        return log_models.ShuffleEncounterDeckLog(
            deck=step.deck, skipped="колода не собрана или пуста")
    if len(deck.cards) < 2:
        return log_models.ShuffleEncounterDeckLog(
            deck=step.deck, skipped="меньше 2 карт")
    rng = ctx.rng or random.Random()
    rng.shuffle(deck.cards)
    _save_state(game, state)
    return log_models.ShuffleEncounterDeckLog(deck=step.deck, shuffled=True)


def _op_artifact_to_weapon(game, step, ctx: EffectContext):
    """Маркер пассивки «артефакт → артефакт-оружие» (op=artifact_to_weapon).

    Само правило применяет `_op_gain_item`: при получении артефакта, пока
    в игре есть эта пассивка (3103 «Вне времени»), игрок может взять
    артефакт-оружие.
    """
    return log_models.ArtifactToWeaponLog()


def _op_acquire_successes(game, step, ctx: EffectContext):
    """Маркер пассивки «взять состояние ради успехов при приобретении».

    Само правило применяет `actions.do_acquire`: пассивка читается через
    `effect_hooks.ongoing_passive_steps(game, "acquire_successes")`, опция
    предлагается в pre-flight (`options._collect_acquire_successes`);
    согласившись, сыщик получает состояние и +`successes` успехов к
    проверке Общения (3095 «Коррумпированный бизнес»).
    """
    return log_models.AcquireSuccessesLog(
        code=step.code, successes=int(step.successes or 0))


def _op_flip_all_spells(
    game, step: effect_models.FlipAllSpellsStep, ctx: EffectContext
):
    """Перевернуть все заклинания сыщика и разыграть их эффекты.

    «Каждый сыщик переворачивает все свои заклинания и разыгрывает по
    очереди их эффекты, считая, что при всех бросках выпадают 1 (нет ни
    единого успеха)» (3092 «Необузданная магия»): каждое заклинание
    инвентаря переворачивается (лицо↔оборот), затем применяется эффект
    НОВОЙ стороны (триггер `on_play`) с `dice.OnesRng`; `flip_self` внутри
    стороны пропускается (карта уже перевёрнута), `choose_player`
    принудительно выбирает себя (`spell_self_choice`). Эффекты сторон
    разыгрываются по очереди (порядок инвентаря).
    """
    from apps.game.engine import effect_hooks

    pid = _target_player_id(step, ctx)
    inv = _inv(game, pid)
    location = inv.location_id
    card_ids = [int(item.card_id) for item in inv.inventory.spells]
    rng = ctx.rng or random.Random()
    ones_rng = dice_mod.OnesRng(rng)
    flipped: list[int] = []
    sub_log: list = []
    for card_id in card_ids:
        inv = _inv(game, pid)
        item = next(
            (x for x in inv.inventory.spells if int(x.card_id) == card_id),
            None,
        )
        if item is None:
            continue
        item.side = 1 - int(item.side)
        flipped.append(card_id)
        _save_inv(game, pid, inv)
        card = Card.objects.filter(id=card_id).first()
        if card is None or not card.effect:
            continue
        spell_ctx = EffectContext(
            player_id=pid,
            location=location,
            rng=ones_rng,
            source_card_id=int(card.id),
            ongoing_card_id=ctx.ongoing_card_id,
            spell_self_choice=True,
            use_options=list(ctx.use_options),
        )
        run = effect_hooks.apply_card_effect(
            game, card, player_id=pid,
            trigger=EffectTrigger.ON_PLAY, side=item.side, ctx=spell_ctx)
        if run.log:
            sub_log.extend(run.log)
    return log_models.FlipAllSpellsLog(
        player_id=pid, card_ids=flipped, log=sub_log)


def _op_for_each_investigator(
    game, step: effect_models.ForEachInvestigatorStep, ctx: EffectContext
):
    """Применить шаги к каждому сыщику (op=for_each_investigator).

    В контекст каждого сыщика кладутся его `player_id` и `location`
    (локация этого сыщика) — чтобы «сбросьте 1 монстра из своей локации»
    (3021) через `choose_monster`/`remove_monsters_in_location` работало
    по локации конкретного сыщика, а не ведущего.
    """
    state = _state(game)
    target_loc = ctx.location
    if not target_loc and ctx.player_id is not None:
        actor = state.investigators.get(int(ctx.player_id))
        if actor is not None:
            target_loc = actor.location_id
    results = []
    for pid_str in list(state.investigators.keys()):
        pid = int(pid_str)
        inv = state.investigators[pid_str]
        if step.same_location and inv.location_id != target_loc:
            continue
        if step.location_type:
            place = state.world.get(inv.location_id)
            if place is None or place.type != step.location_type:
                continue
        sub_ctx = ctx.model_copy(update={
            "player_id": pid, "location": inv.location_id})
        sub_log = apply_steps(game, step.steps, sub_ctx)
        results.append(log_models.InvestigatorLog(
            player_id=pid, log=sub_log))
    return log_models.ForEachInvestigatorLog(results=results)


def _op_discard_self(game, step: effect_models.DiscardSelfStep, ctx: EffectContext):
    # Сброс карты-источника: помечаем в контексте (реальная чистка колоды —
    # в сервисе/фазе, где известна карта). Здесь — только отметка.
    return log_models.DiscardSelfLog()


def _op_flip_self(game, step: effect_models.FlipSelfStep, ctx: EffectContext):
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
    if ctx.spell_self_choice:
        # 3092: карта уже перевёрнута `flip_all_spells` — не переворачиваем
        # её повторно (эффект новой стороны разыгрывается как есть).
        return log_models.FlipSelfLog(flipped=False)
    pid = ctx.player_id
    card_id = ctx.source_card_id
    if pid is None or card_id is None:
        return log_models.FlipSelfLog(flipped=False)
    inv = _inv(game, int(pid))
    for bucket in INVENTORY_BUCKETS:
        for item in getattr(inv.inventory, bucket):
            if item.card_id == card_id:
                item.side = 1 - int(item.side)
                _save_inv(game, int(pid), inv)
                back_log = (
                    _apply_back_side(game, card_id, item.side, ctx)
                    if step.apply_back else []
                )
                return log_models.FlipSelfLog(
                    flipped=True, side=item.side, back_log=back_log)
    return log_models.FlipSelfLog(flipped=False)


def _apply_back_side(
    game: Game, card_id: int, side: int, ctx: EffectContext
) -> list[log_models.EffectLogEntry]:
    """Применяет эффект текущей стороны карты-источника (для «отката»).

    Берёт Card.effect по card_id, выбирает сторону `side` и применяет её
    шаги в том же контексте (с уже сохранёнными успехами проверки лица).
    """
    card = Card.objects.filter(id=card_id).first()
    if not card or not card.effect:
        return []
    model = _parse_effect(card.effect)
    side_eff = effect_models.side_of(model, side)
    steps = side_eff.steps if side_eff else []
    if not steps:
        return []
    return apply_steps(game, steps, ctx)


def _op_roll_die(game, step: effect_models.RollDieStep, ctx: EffectContext):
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
    from apps.game.engine.state import half_investigators, investigator_count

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

    chosen_steps: list[effect_models.StepBase | dict[str, Any]] = []
    for branch in step.branches:
        lo = _bound(branch.min, 1)
        hi = _bound(branch.max, None)
        if die >= lo and (hi is None or die <= hi):
            chosen_steps = branch.steps
            break
    sub_log = apply_steps(game, chosen_steps, ctx)
    return log_models.RollDieLog(die=die, branch=sub_log)


def _op_optional(game, step: effect_models.OptionalStep, ctx: EffectContext):
    """Необязательный шаг «можете …» с опциональной ценой.

    «Можете потратить 1 улику / сбросить заклинание, чтобы …»; «В противном
    случае …» — это `else_steps` (в разметке `else`). Сервер НЕ применяет
    шаг молча: ставит `pending_choice(kind="optional")` и ждёт ответа.

    Если цены не хватает:
    - есть `else_steps` → применяем их сразу (по тексту «если не …»);
    - иначе шаг пропускается.
    Выбор встаёт в очередь `pending_choices` (голова — текущий). Если это
    способность монстра во время активного боя (`ctx.resume` = combat и
    монстр совпадает с головой-боем), она ЗАМЕНЯЕТ боевой pending на его
    месте, сохраняя шаги «если победили / в противном случае».

    Возвращает `OptionalLog` (pending/skipped + вложенный лог else).
    """
    from apps.game.engine import reactions

    pid = _target_player_id(step, ctx)
    inv = _inv(game, pid)
    # Ссылки `$ctx.*` в цене («половина [число сыщиков]») разрешаем сразу:
    # в pending (Game.state) должны попасть только числа.
    cost = _resolve_cost(step.cost, ctx)
    # `bind_continuation`, а не `bind_ctx`: ссылки `$ctx.*`, которые
    # заполнят шаги ВНУТРИ ветки (`count` → `$ctx.health_now` в 3085,
    # `gain_item store_as` → `$ctx.task1` в 3096), должны остаться
    # ссылками, а не превратиться в None.
    else_steps = [
        bind_continuation(s.model_dump(), ctx) for s in step.else_steps]

    def _skip_with_else(reason: str):
        log: list = []
        if else_steps:
            log = apply_steps(game, else_steps, ctx)
        return log_models.OptionalLog(
            skipped=reason, pending=False, log=log)

    # Проверка цены: если не хватает — не предлагаем
    if cost is not None:
        if cost.clues is not None:
            if step.joint:
                # «Сыщики совместно тратят улики» (3007/3026): цена
                # считается по общему числу улик всех сыщиков.
                if group_clue_count(game) < cost.clues:
                    return _skip_with_else("недостаточно clues (совместно)")
            elif plan_clue_payment(
                    game, inv, pid, cost.clues,
                    use_options=ctx.use_options) is None:
                return _skip_with_else("недостаточно clues")
        if cost.focus is not None and inv.inventory.focus_count() < cost.focus:
            return _skip_with_else("недостаточно focus")
        if (cost.resources is not None
                and inv.inventory.resource_count() < cost.resources):
            return _skip_with_else("недостаточно resources")
        if cost.health is not None:
            if step.joint:
                # Совместная оплата здоровьем: общий запас группы (при
                # `joint_exclude_self` — без отвечающего сыщика; 3154).
                pool = _joint_stat_pool(
                    game, "health",
                    exclude_player_id=(pid if step.joint_exclude_self else None))
            else:
                pool = inv.health
            if pool < cost.health:
                return _skip_with_else("недостаточно здоровья")
        if cost.sanity is not None:
            if step.joint:
                pool = _joint_stat_pool(
                    game, "sanity",
                    exclude_player_id=(pid if step.joint_exclude_self else None))
            else:
                pool = inv.sanity
            if pool < cost.sanity:
                return _skip_with_else("недостаточно рассудка")
        if cost.item_type is not None:
            bucket = _item_bucket(cost.item_type)
            items = getattr(inv.inventory, bucket)
            if not any(_item_matches(x, cost.subtype) for x in items):
                return _skip_with_else("нет предмета для цены")

    existing = reactions.get_pending(game)
    # Если выбор ставит способность монстра во время активного боя
    # (ctx.resume = combat и монстр совпадает) — заменяем боевой pending
    # на его месте в очереди, сохраняя «если победили / иначе».
    resume = ctx.resume or None
    active_combat = None
    if (existing is not None and existing.kind == "combat"
            and isinstance(resume, dict) and resume.get("kind") == "combat"
            and existing.monster_token_id == ctx.monster_token_id):
        active_combat = existing

    pending = reactions.build_optional_pending(
        game,
        player_id=pid,
        steps=[bind_continuation(s.model_dump(), ctx) for s in step.steps],
        else_steps=else_steps,
        cost=cost.model_dump(exclude_none=True) if cost else {},
        prompt=step.prompt,
        resume=resume,
        location=ctx.location or None,
        monster_token_id=ctx.monster_token_id,
        use_options=list(ctx.use_options),
        joint=bool(step.joint),
        joint_exclude_self=bool(step.joint_exclude_self),
        replace_id=active_combat.id if active_combat else None,
        **_deferred_ids(ctx),
    )
    if active_combat is not None:
        # Боевой контакт приостановлен: послебоевые шаги и монстр должны
        # пережить паузу (иначе «если победили / иначе» потеряются).
        pending.victory_steps = list(active_combat.victory_steps)
        pending.otherwise_steps = list(active_combat.otherwise_steps)
        if pending.location is None:
            pending.location = active_combat.location
        reactions.store_pending(game, pending)
    return log_models.OptionalLog(
        pending=True, pending_id=pending.id)


def _op_grant_action(game, step: effect_models.GrantActionStep, ctx: EffectContext):
    """Выдать сыщику дополнительное действие (немедленно, вне очереди).

    `target` — сыщик (id или `$choice.player_id`). Кредит хранится в
    `turn.granted_actions[player_id]`; `phases.register_action` разрешает
    такому сыщику выполнить действие, даже когда он не активный.
    Если цель не определена — пишем `deferred=True` (не падаем).
    """
    from apps.game.engine import phases

    raw = _resolve(step.target, ctx)
    target_id: int | None
    if raw == "self":
        target_id = ctx.player_id
    elif raw in ("other", "active"):
        target_id = ctx.target_player_id
    else:
        try:
            target_id = int(raw) if raw is not None else None
        except (TypeError, ValueError):
            target_id = ctx.target_player_id
    if target_id is None:
        return log_models.GrantActionLog(
            player_id=ctx.player_id, target=step.target,
            action=step.action, skill=step.skill,
            modifier=step.modifier, deferred=True)
    phases.grant_action(
        game, int(target_id), count=1, action=step.action,
        skill=step.skill, modifier=step.modifier)
    return log_models.GrantActionLog(
        player_id=ctx.player_id, target=step.target,
        target_player_id=int(target_id), action=step.action,
        skill=step.skill, modifier=step.modifier, deferred=False)


def _op_log(game, step: effect_models.LogStep, ctx: EffectContext):
    return log_models.LogLog(message=step.message)


_HANDLERS = {
    "restore": _op_restore,
    "lose": _op_lose,
    "lose_split": _op_lose_split,
    "exchange_health_sanity": _op_exchange_health_sanity,
    "gain": _op_gain,
    "spend": _op_spend,
    "discard_clues": _op_discard_clues,
    "gain_ticket": _op_gain_ticket,
    "modify_skill": _op_modify_skill,
    "improve_skill": _op_improve_skill,
    "lose_improvement": _op_lose_improvement,
    "gain_item": _op_gain_item,
    "discard_item": _op_discard_item,
    "discard_items": _op_discard_items,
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
    "remove_monsters_in_location": _op_remove_monsters_in_location,
    "spawn_monster": _op_spawn_monster,
    "heal_monster": _op_heal_monster,
    "surge": _op_surge,
    "draw_mythos": _op_draw_mythos,
    "discard_portals": _op_discard_portals,
    "spawn_portal": _op_spawn_portal,
    "shuffle_gates": _op_shuffle_gates,
    "shuffle_encounter_deck": _op_shuffle_encounter_deck,
    "gate_token_location": _op_gate_token_location,
    "move_monster": _op_move_monster,
    "move_toward": _op_move_toward,
    "nearest_location": _op_nearest_location,
    "open_gate": _op_open_gate,
    "close_gate": _op_close_gate,
    "skip_damage": _op_skip_damage,
    "start_combat": _op_start_combat,
    "artifact_to_weapon": _op_artifact_to_weapon,
    "acquire_successes": _op_acquire_successes,
    "flip_all_spells": _op_flip_all_spells,
    "ambush": _op_ambush,
    "choose_location": _op_choose_location,
    "choose_effect": _op_choose_effect,
    "choose_gate": _op_choose_gate,
    "choose_monster": _op_choose_monster,
    "choose_gate_token": _op_choose_gate_token,
    "look_gate_tokens": _op_look_gate_tokens,
    "reveal_gate_tokens": _op_reveal_gate_tokens,
    "choose_player": _op_choose_player,
    "modify_cost": _op_modify_cost,
    "acquire_gift": _op_acquire_gift,
    "trade_anywhere": _op_trade_anywhere,
    "modify_doom": _op_modify_doom,
    "advance_mystery": _op_advance_mystery,
    "end_game": _op_end_game,
    "count": _op_count,
    "advance_omen": _op_advance_omen,
    "set_omen": _op_set_omen,
    "close_gate_ends_rumor": _op_close_gate_ends_rumor,
    "discard_reserve": _op_discard_reserve,
    "fill_reserve": _op_fill_reserve,
    "return_solved_mystery": _op_return_solved_mystery,
    "set_doom": _op_set_doom,
    "remove_assets_by_cost": _op_remove_assets_by_cost,
    "reckoning": _op_reckoning,
    "discard_gates": _op_discard_gates,
    "discard_defeated": _op_discard_defeated,
    "discard_tickets": _op_discard_tickets,
    "remove_encounter_cards": _op_remove_encounter_cards,
    "place_elder_token": _op_place_elder_token,
    "discard_elder_token": _op_discard_elder_token,
    "modify_sheet_tokens": _op_modify_sheet_tokens,
    "discard_ongoing": _op_discard_ongoing,
    "place_card_token": _op_place_card_token,
    "discard_card_token": _op_discard_card_token,
    "play_disaster": _op_play_disaster,
    "forbid_rest": _op_forbid_rest,
    "forbid_close_gate": _op_forbid_close_gate,
    "forbid_expedition": _op_forbid_expedition,
    "search_ambush": _op_search_ambush,
    "replace_doom_increase": _op_replace_doom_increase,
    "awaken_ancient": _op_awaken_ancient,
    "resolve_encounter": _op_resolve_encounter,
    "destroy_city": _op_destroy_city,
    "start_adventure": _op_start_adventure,
    "complete_adventure": _op_complete_adventure,
    "set_adventure_location": _op_set_adventure_location,
    "set_expedition": _op_set_expedition,
    "resolve_personal_story": _op_resolve_personal_story,
    "forbid_encounter": _op_forbid_encounter,
    "place_clue": _op_place_clue,
    "discard_clue": _op_discard_clue,
    "take_clue": _op_take_clue,
    "move_clue": _op_move_clue,
    "for_each_investigator": _op_for_each_investigator,
    "discard_self": _op_discard_self,
    "flip_self": _op_flip_self,
    "prevent_loss": _op_prevent_loss,
    "bonus_dice": _op_bonus_dice,
    "reallocate_improvements": _op_reallocate_improvements,
    "clue_on_other_condition": _op_clue_on_other_condition,
    "clue_to_sanity": _op_clue_to_sanity,
    "remove_debt_once": _op_remove_debt_once,
    "move_after_close_gate": _op_move_after_close_gate,
    "monster_check_cap": _op_monster_check_cap,
    "prevent_delay": _op_prevent_delay,
    "double_improve": _op_double_improve,
    "clue_reroll": _op_clue_reroll,
    "reroll_dice": _op_reroll_dice,
    "reveal_other_condition": _op_reveal_other_condition,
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
    condition: effect_models.ConditionBase | dict[str, Any] | None,
    ctx: EffectContext | dict[str, Any],
) -> bool:
    """Проверяет условие (для op=if и фильтров).

    Принимает модель условия или обычный dict (совместимость: dict
    валидируется в модель по полю `type`; ошибка → EffectError).
    """
    ctx = EffectContext.from_any(ctx)
    if condition is None:
        return True
    if isinstance(condition, dict):
        if not condition:
            return True
        try:
            condition = effect_models.parse_condition(condition)
        except ValidationError as e:
            raise EffectError(
                "Некорректное условие: "
                + "; ".join(_model_error_messages(e))
            ) from e

    ctype = condition.type
    if ctype == "all":
        return all(evaluate_condition(game, c, ctx) for c in condition.of)
    if ctype == "any":
        return any(evaluate_condition(game, c, ctx) for c in condition.of)
    if ctype == "not":
        return not evaluate_condition(game, condition.of, ctx)
    if ctype == "ctx_set":
        # Не требует сыщика: проверяем значение поля контекста.
        return bool(_resolve(f"$ctx.{condition.field}", ctx))
    if ctype == "ctx_equals":
        # Не требует сыщика: сравнение поля контекста (напр. зона контакта
        # или значение безысходности). Числа сравниваем и со строками.
        # `value` может быть ссылкой (`$choice.symbol` против `omen_symbol`:
        # 3033 «То, что гложет»).
        value = _resolve(f"$ctx.{condition.field}", ctx)
        expected = condition.value
        if isinstance(expected, str) and expected.startswith("$"):
            expected = _resolve(expected, ctx)
        return value == expected or str(value) == str(expected)
    if ctype == "ctx_at_least":
        # Не требует сыщика: числовое поле контекста не меньше N. Так
        # проверяется «потерял рассудок из-за этого эффекта» (3018):
        # шаг `lose` кладёт фактическую потерю в `ctx.lost_sanity`.
        value = _resolve(f"$ctx.{condition.field}", ctx)
        try:
            number = int(value)
        except (TypeError, ValueError):
            number = 0
        # `amount` может быть ссылкой `$ctx.*` (сравнение двух полей).
        return number >= _amount(condition.amount, ctx, 0)
    if ctype == "ancient_awakened":
        # Не требует сыщика: пробуждение Древнего (doom дошёл до нуля).
        return bool(_state(game).ancient_awakened)
    if ctype == "omen_symbol_matches":
        # Не требует сыщика: знак совпадает с текущим знамением (3033).
        # Знамение берём из состояния — переживает паузу на выбор врат.
        from apps.game.engine import mythos as mythos_mod

        state = _state(game)
        omen_now = _omen_symbol_of(state)
        matched = mythos_mod.normalize_symbol(
            _resolve(condition.symbol, ctx), omen=omen_now)
        return bool(matched) and matched == omen_now
    if ctype == "encounter_deck_empty":
        # Не требует сыщика: колода контактов пуста — нет ни неоткрытых
        # карт, ни сброса (3043 «Тайны прошлого»: поражение).
        from apps.game.engine import state as state_mod

        state = _state(game)
        raw_deck = (condition.deck or "").strip()
        try:
            deck_kind = state_mod.EncounterDeck(raw_deck)
        except ValueError as exc:
            raise EffectError(
                f"Неизвестная колода контактов: {raw_deck}") from exc
        deck = state.encounter_decks.get(deck_kind)
        return deck is None or deck.is_empty()
    if ctype == "mystery_at_least":
        # Не требует сыщика: сколько тайн разгадано.
        ms = _state(game).mysteries
        solved = len(ms.solved) if ms is not None else 0
        return solved >= condition.amount
    if ctype == "mystery_progress_at_least":
        # Не требует сыщика: прогресс активной тайны.
        ms = _state(game).mysteries
        current = ms.current if ms is not None else None
        progress = current.progress if current is not None else 0
        return progress >= condition.amount
    if ctype == "elder_tokens_at_least":
        # Не требует сыщика: жетоны Древних на треках/локациях/у сыщиков.
        from apps.game.engine import ancients as ancients_mod

        state = _state(game)
        place = condition.place
        division = condition.division
        if isinstance(division, str):
            division = _resolve(division, ctx)
        doom_value = condition.doom_value
        if isinstance(doom_value, str):
            doom_value = _resolve(doom_value, ctx)
        location = ""
        if place == "location":
            raw_loc = (
                _resolve(condition.location, ctx)
                if condition.location else None
            ) or ctx.location
            location = resolve_location_id(state.world, raw_loc)
        player_id = None
        if place == "investigator":
            raw_pid = (
                _resolve(condition.player_id, ctx)
                if condition.player_id is not None else None
            )
            if raw_pid is None:
                try:
                    raw_pid = _target_player_id(condition, ctx)
                except EffectError:
                    raw_pid = None
            player_id = _to_int(raw_pid)
        count = ancients_mod.count_elder_tokens(
            state, place=place, division=_to_int(division),
            symbol=condition.symbol, doom_value=_to_int(doom_value),
            location=location, player_id=player_id,
            card_id=(
                _to_int(_resolve(condition.card_id, ctx))
                if place == "ongoing" and condition.card_id is not None
                else None
            ))
        return count >= condition.amount
    if ctype == "sheet_tokens_at_least":
        # Не требует сыщика: жетоны на листе Древнего (рассудок и т.п.).
        return _state(game).elder_tokens.sheet_sanity >= condition.amount
    if ctype == "ongoing_at_least":
        # Не требует сыщика: сколько активных карт Мифа в игре.
        from apps.game.engine import ongoing as ongoing_mod

        return ongoing_mod.count_ongoing(
            _state(game), kind=condition.kind) >= condition.amount
    if ctype == "card_tokens_at_least":
        # Не требует сыщика: жетоны на активной карте Мифа / личной истории.
        state = _state(game)
        raw_pid = (
            _resolve(condition.player_id, ctx)
            if condition.player_id is not None else None
        )
        if raw_pid is None:
            try:
                raw_pid = _target_player_id(condition, ctx)
            except EffectError:
                raw_pid = None
        pid = (
            _to_int(raw_pid) if raw_pid is not None
            else _to_int(ctx.player_id)
        )
        if getattr(condition, "scope", "ongoing") == "personal":
            from apps.game.engine import personal as personal_mod

            count = (
                personal_mod.count_personal_tokens(
                    state, pid, kind=condition.kind)
                if pid is not None else 0
            )
            return count >= _amount(condition.amount, ctx, 0)
        from apps.game.engine import ongoing as ongoing_mod

        card_id = (
            _to_int(_resolve(condition.card_id, ctx))
            if condition.card_id is not None else None
        )
        return ongoing_mod.count_card_tokens(
            state, kind=condition.kind, card_id=card_id) >= _amount(
                condition.amount, ctx, 0)
    if ctype == "city_destroyed":
        # Не требует сыщика: разрушен ли город («Разрушенные города»).
        state = _state(game)
        raw_loc = (
            _resolve(condition.location, ctx) if condition.location else None
        ) or ctx.location
        loc = resolve_location_id(state.world, raw_loc) if raw_loc else ""
        if not loc:
            try:
                inv = _inv(game, _target_player_id(condition, ctx))
                loc = inv.location_id
            except EffectError:
                loc = ""
        return bool(loc) and loc in state.destroyed_cities
    if ctype == "adventure_active":
        adventures = _state(game).adventures
        if condition.series:
            return any(a.series == condition.series for a in adventures)
        return bool(adventures)
    if ctype == "personal_story_resolved":
        raw_pid = (
            _resolve(condition.player_id, ctx)
            if condition.player_id is not None else None
        )
        if raw_pid is None:
            try:
                raw_pid = _target_player_id(condition, ctx)
            except EffectError:
                raw_pid = None
        pid = (
            _to_int(raw_pid) if raw_pid is not None
            else _to_int(ctx.player_id)
        )
        if pid is None:
            return False
        try:
            inv = _inv(game, pid)
        except EffectError:
            return False
        story = inv.personal_story
        if story is None or story.outcome_kind is None:
            return False
        if condition.outcome and story.outcome_kind != condition.outcome:
            return False
        return True

    pid = _target_player_id(condition, ctx)
    inv = _inv(game, pid)

    if ctype == "has_condition":
        return inv.inventory.has_condition(condition.name)
    if ctype == "conditions_at_least":
        count = sum(
            1 for c in inv.inventory.conditions
            if _item_matches(c, condition.subtype))
        return count >= condition.amount
    if ctype == "has_item":
        bucket = _item_bucket(condition.item_type)
        items = getattr(inv.inventory, bucket)
        if condition.card_id is not None:
            return any(x.card_id == condition.card_id for x in items)
        if condition.subtype:
            # «Имеющий оружие» (3020), «есть хотя бы 1 актив-союзник» (3031)
            return any(_item_matches(x, condition.subtype) for x in items)
        return bool(items)
    if ctype == "alone":
        # Сыщик один в своей локации (3164 «Не доверяй никому»).
        state_cond = _state(game)
        my_loc = inv.location_id
        if not my_loc:
            return True
        return not any(
            int(other_key) != pid
            and not other.defeated
            and other.location_id == my_loc
            for other_key, other in state_cond.investigators.items()
        )
    if ctype == "location_has_item":
        # У любого сыщика в локации есть предмет (3172 «Рвущий завесу»:
        # «если у сыщика в этой локации нет артефакта Пентакль планов»).
        state_cond = _state(game)
        loc = _board_location(
            state_cond, _resolve(condition.location, ctx) or ctx.location)
        if not loc:
            return False
        bucket = _item_bucket(condition.item_type)
        wanted = (condition.name or "").strip().lower()
        for other in state_cond.investigators.values():
            if other.defeated or other.location_id != loc:
                continue
            for item in getattr(other.inventory, bucket):
                if (condition.card_id is not None
                        and item.card_id != condition.card_id):
                    continue
                if wanted and (item.name or "").strip().lower() != wanted:
                    continue
                if (condition.subtype
                        and not _item_matches(item, condition.subtype)):
                    continue
                return True
        return False
    if ctype == "clues_at_least":
        return inv.inventory.clue_count() >= condition.amount
    if ctype == "in_location":
        # Локация понимает и «специальные» жетоны (`expedition`/`ruins`/
        # `gate`): «сыщик в локации текущей экспедиции» (3017). Нет жетона
        # на поле — локация пустая, условие ложно.
        state_cond = _state(game)
        loc = _board_location(state_cond, _resolve(condition.location, ctx))
        return bool(loc) and inv.location_id == loc
    if ctype == "in_neighbor_location":
        from apps.game.engine import paths, portals
        state_cond = _state(game)
        loc = _board_location(state_cond, _resolve(condition.location, ctx))
        return bool(loc) and (
            paths.are_neighbors(inv.location_id, loc)
            or portals.path_type(
                state_cond, inv.location_id, loc) is not None
        )
    if ctype == "health_below":
        return inv.health < condition.amount
    if ctype == "sanity_below":
        return inv.sanity < condition.amount
    if ctype == "skill_at_least":
        return effective_skill(inv, condition.skill) >= condition.amount
    if ctype == "location_type":
        place = _state(game).world.get(inv.location_id)
        return place is not None and place.type == condition.value
    if ctype == "no_condition":
        return not inv.inventory.has_condition(condition.name)
    if ctype == "has_any_condition":
        conds = inv.inventory.condition_names()
        return any(n in conds for n in condition.names)
    if ctype == "location_has_gate":
        loc = resolve_location_id(
            _state(game).world,
            _resolve(condition.location, ctx) or inv.location_id,
        )
        return any(g.location_id == loc for g in _state(game).gates)
    if ctype == "location_has_clue":
        loc = resolve_location_id(
            _state(game).world,
            _resolve(condition.location, ctx) or inv.location_id,
        )
        return any(c.location_id == loc for c in _state(game).clues_on_board)
    if ctype == "monsters_in_location":
        loc = resolve_location_id(
            _state(game).world,
            _resolve(condition.location, ctx) or inv.location_id,
        )
        gate_locs = (
            {g.location_id for g in _state(game).gates}
            if condition.gate_location else set()
        )
        wanted = (condition.name or "").strip().lower()
        for m in _state(game).monsters:
            if condition.gate_location:
                if m.location_id not in gate_locs:
                    continue
            elif m.location_id != loc:
                continue
            if wanted and (m.name or "").strip().lower() != wanted:
                continue
            return True
        return False
    if ctype == "doom_at_most":
        return _state(game).doom <= condition.amount
    if ctype == "round_at_least":
        return int(game.current_round or 0) >= condition.amount

    raise EffectError(f"Неизвестное условие: {ctype}")


# ---------------------------------------------------------------------------
# Валидация
# ---------------------------------------------------------------------------


def validate_effect(effect: dict[str, Any] | None) -> list[str]:
    """Проверяет структуру и типы эффекта (список ошибок, пусто — ок).

    Два слоя:
    1) структурный (`_validate_structure`) — op/trigger/вложенность,
       русские сообщения для админки/`mark_effects`;
    2) модельный (`effect_models.parse_effect`) — типы полей, условия,
       неизвестные значения (`extra="allow"` пока разрешает лишние ключи).
    """
    errors = _validate_structure(effect)
    if errors:
        return errors
    try:
        effect_models.parse_effect(effect)
    except ValidationError as e:
        errors.extend(_model_error_messages(e))
    return errors


def _model_error_messages(error: ValidationError) -> list[str]:
    """Форматирует ошибки pydantic в строки с путём поля."""
    messages: list[str] = []
    for err in error.errors():
        loc = ".".join(str(x) for x in err.get("loc", ()))
        messages.append(f"{loc}: {err['msg']}" if loc else err["msg"])
    return messages


def _validate_structure(effect: dict[str, Any] | None) -> list[str]:
    """Структурная проверка эффекта (op/trigger/вложенность шагов)."""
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
        if op in ("for_each_investigator", "optional", "choose_gate",
                  "look_gate_tokens", "choose_gate_token",
                  "choose_location", "choose_monster", "choose_player") \
                and isinstance(step.get("steps"), list):
            _validate_steps(step["steps"], errors)
        if op == "choose_effect":
            for variant in step.get("variants", []):
                if (isinstance(variant, dict)
                        and isinstance(variant.get("steps"), list)):
                    _validate_steps(variant["steps"], errors)
        if op == "check_by_successes":
            for branch in step.get("branches", []):
                if isinstance(branch.get("steps"), list):
                    _validate_steps(branch["steps"], errors)
