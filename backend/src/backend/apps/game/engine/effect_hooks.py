"""Мост между сервисами/действиями и движком эффектов (effects.py).

Движок `effects.apply_effect` умеет применять DSL-эффект, но не знает,
КОГДА его вызывать и ОТКУДА брать карту. Этот модуль связывает триггеры
(см. docs/effects.md) с реальными событиями партии:

- `apply_card_effect` — применить эффект конкретной карты (по id) с
  учётом её текущей стороны (side) и передать source_card_id в ctx;
- `apply_inventory_trigger` — применить эффекты всех карт в инвентаре
  сыщика, у которых задан нужный триггер (например, on_rest, on_combat).

Модуль меняет Game.state в памяти (как и effects.py); сохранение и
broadcast — на стороне сервисов. Ошибки применения эффекта НЕ роняют
основное действие: они логируются в результат (поле "effect_errors"),
чтобы партия не «застревала» из-за кривой разметки.
"""

from __future__ import annotations

from typing import Any

from apps.game.engine import effect_models, effects
from apps.game.engine.log_models import EffectLogEntry
from apps.game.engine.results import (
    CardEffectRun,
    EffectRunError,
    InventoryTriggerResult,
    ReckoningEntry,
    ReckoningResult,
)
from apps.game.models import Card, Game
from apps.game.engine.state import load_game_state
from apps.game.engine.state_models import INVENTORY_BUCKETS
from apps.game.engine.triggers import EffectTrigger


def _trigger_of(effect: dict[str, Any] | None, side: int) -> str | None:
    """Возвращает trigger эффекта для указанной стороны (или None).

    Читает метаданные стороны (`effect_models.read_side_meta`) — без
    валидации шагов: ошибку шагов сообщит `apply_effect`.
    """
    meta = effect_models.read_side_meta(effect, side)
    return meta.trigger if meta else None


def apply_card_effect(
    game: Game,
    card: Card,
    *,
    player_id: int,
    trigger: str | EffectTrigger | None = None,
    side: int = 0,
    ctx: effects.EffectContext | dict[str, Any] | None = None,
    loss_guard: Any = None,
) -> CardEffectRun:
    """Применяет эффект конкретной карты.

    - `trigger` — если задан, эффект применяется только когда trigger
      стороны совпадает (защита от случайного вызова не в тот момент).
    - `side` — активная сторона карты (0 лицо, 1 оборот).
    - `ctx` — контекст применения (EffectContext или dict); дополняется
      player_id и source_card_id (нужно для flip_self/discard_self).

    Возвращает `CardEffectRun` (модель).
    """
    effect = card.effect or {}
    if not effect:
        return CardEffectRun()

    full_ctx = effects.EffectContext.from_any(ctx)
    if full_ctx.player_id is None:
        full_ctx.player_id = player_id
    full_ctx.source_card_id = card.id
    if loss_guard is not None:
        full_ctx.loss_guard = loss_guard

    try:
        result = effects.apply_effect(
            game, effect, full_ctx, side=side, trigger=trigger)
    except effects.EffectError as e:
        return CardEffectRun(error=str(e))
    return CardEffectRun(applied=result["applied"], log=result["log"])


def apply_monster_trigger(
    game: Game,
    monster: Any,
    trigger: str | EffectTrigger,
    *,
    player_id: int,
    rng: Any = None,
    resume: Any = None,
) -> CardEffectRun:
    """Применяет триггер карты монстра (текст на обороте, side=1).

    Универсально для `on_spawn`/`on_defeat`/`on_horror_*`/`on_damage_*`/
    `on_health_lost`/`on_sanity_lost`. `player_id` — сыщик в контексте
    (для `on_spawn` — ведущий, для боя — сражающийся).

    `resume` — данные продолжения боя (dict `CombatResume`): передаются в
    контекст, чтобы шаг `optional` («сбросьте актива-союзника вместо
    потери здоровья») мог приостановить бой и затем его продолжить.
    """
    from apps.game.engine import ancients as ancients_mod

    card = None
    side = 1
    ancient = getattr(game, "ancient", None)
    if (ancients_mod.is_cultist_name(getattr(monster, "name", ""))
            and ancient is not None and (ancient.effect or {})):
        # Способности культистов — панель «Культисты» листа Древнего:
        # разметка лежит на карте Древнего (сторона 0), а не на карте
        # «Культист» (она одна для всех Древних).
        card = ancient
        side = 0
    else:
        card_id = getattr(monster, "card_id", None)
        if card_id is None:
            return CardEffectRun()
        card = Card.objects.filter(id=card_id).first()
    if card is None or not card.effect:
        return CardEffectRun()
    ctx = effects.EffectContext(
        player_id=player_id,
        monster_token_id=int(monster.token_id),
        location=monster.location_id,
        rng=rng,
        resume=resume,
    )
    return apply_card_effect(
        game, card, player_id=player_id, trigger=trigger,
        side=side, ctx=ctx)


def apply_monster_spawn(
    game: Game,
    monster: Any,
    *,
    rng: Any = None,
) -> CardEffectRun:
    """Применяет `on_spawn` монстра («Когда этот монстр выкладывается…»).

    Вызывается при РЕАЛЬНОЙ выкладке на поле (spawn эффектом, врата,
    наплыв), но НЕ при засаде. Для «ведущего сыщика» в контексте
    передаётся player_id ведущего.
    """
    lead_id = getattr(game, "lead_investigator_id", None) or 0
    return apply_monster_trigger(
        game, monster, EffectTrigger.ON_SPAWN,
        player_id=lead_id, rng=rng)


def apply_monster_defeat(
    game: Game,
    monster: Any,
    *,
    player_id: int,
    rng: Any = None,
) -> CardEffectRun:
    """Применяет `on_defeat` монстра («Победив этого монстра…»).

    Вызывается при победе в боевом контакте (урон >= стойкость);
    `player_id` — победивший сыщик.
    """
    return apply_monster_trigger(
        game, monster, EffectTrigger.ON_DEFEAT,
        player_id=player_id, rng=rng)


def apply_start_effects(game, *, rng: Any = None) -> list:
    """Применяет `on_start` листов сыщиков (стартовые предметы/эффекты).

    Вызывается при старте партии после сборки state/колод: для каждого
    сыщика берётся его лист (`InvestigatorState.card_id`), эффект стороны 0
    с триггером `on_start`; контекст — `player_id` и стартовая локация.
    Возвращает список `(player_id, CardEffectRun)`.
    """
    from apps.game.engine.state import load_game_state

    state = load_game_state(game)
    results: list = []
    for pid, inv in state.investigators.items():
        if inv.card_id is None:
            continue
        card = Card.objects.filter(id=inv.card_id).first()
        if card is None or not card.effect:
            continue
        ctx = effects.EffectContext(
            player_id=int(pid), location=inv.location_id, rng=rng)
        res = apply_card_effect(
            game, card, player_id=int(pid),
            trigger=EffectTrigger.ON_START, side=0, ctx=ctx)
        results.append((int(pid), res))
    return results


def apply_ancient_trigger(
    game, trigger: EffectTrigger | str, *, ctx: Any = None
) -> CardEffectRun | None:
    """Применяет эффект листа Древнего для триггера (`side=0`).

    Триггеры листа: `on_start` (сетап партии), `on_omen` (сдвиг жетона
    знамений), `on_doom` (ход безысходности), `on_awakening`
    (пробуждение), `on_reckoning` (Расплата — через `apply_reckoning`).
    Возвращает `CardEffectRun` или None, если Древнего/эффекта нет.
    """
    ancient = getattr(game, "ancient", None)
    if ancient is None or not ancient.effect:
        return None
    if ctx is None:
        ctx = effects.EffectContext()
    return apply_card_effect(
        game, ancient, player_id=0, trigger=trigger, side=0, ctx=ctx)


def apply_ancient_start(game, *, rng: Any = None) -> CardEffectRun | None:
    """Сетап листа Древнего (`on_start`): жетоны Древних, заклинание и т.п.

    Вызывается при старте партии (после `apply_start_effects` сыщиков).
    В контексте `player_id` — ведущий сыщик: «Ведущий сыщик берёт …» в
    тексте сетапа размечается `target: "self"`.
    """
    from apps.game.engine.state import load_game_state

    state = load_game_state(game)
    lead_id = getattr(game, "lead_investigator_id", None)
    if lead_id is None and state.investigators:
        lead_id = min(state.investigators)
    ctx = effects.EffectContext(
        player_id=int(lead_id) if lead_id is not None else None, rng=rng)
    return apply_ancient_trigger(game, EffectTrigger.ON_START, ctx=ctx)


def apply_adventure_trigger(
    game,
    trigger: EffectTrigger | str,
    *,
    ctx: Any = None,
    card_id: int | None = None,
) -> list[tuple[int, CardEffectRun]]:
    """Применяет эффект активных приключений (`state.adventures`) по триггеру.

    Приключений может быть несколько одновременно; можно ограничить
    `card_id`. В контекст каждой карты подставляются `adventure_card_id` и
    `source_card_id` (своё приключение). Триггер `on_enter` — «Когда эта
    карта входит в игру, …» (жетон приключения, монстры и т.п.).
    Возвращает список `(card_id, CardEffectRun)`.
    """
    state = load_game_state(game)
    entries = list(state.adventures)
    if card_id is not None:
        entries = [a for a in entries if int(a.card_id) == int(card_id)]
    results: list[tuple[int, CardEffectRun]] = []
    for entry in entries:
        card = Card.objects.filter(id=entry.card_id).first()
        if card is None or not card.effect:
            continue
        entry_ctx = (
            effects.EffectContext.from_any(ctx)
            if ctx is not None else effects.EffectContext()
        )
        entry_ctx.adventure_card_id = entry.card_id
        entry_ctx.source_card_id = entry.card_id
        run = apply_card_effect(
            game, card, player_id=0, trigger=trigger, side=0, ctx=entry_ctx)
        results.append((entry.card_id, run))
    return results


def apply_ongoing_trigger(
    game,
    trigger: EffectTrigger | str,
    *,
    ctx: Any = None,
    card_id: int | None = None,
) -> list[tuple[int, CardEffectRun]]:
    """Применяет эффект активных карт Мифа (слухи/процессы) по триггеру.

    Обходит ВСЕ активные карты (`state.rumors` + `state.processes`; можно
    ограничить `card_id`). Для каждой берётся её карта (`Card.effect`,
    сторона 0) и применяется сторона с указанным триггером; в контекст
    подставляются `ongoing_card_id` и `source_card_id` этой карты (чтобы
    разметка «на эту карту» работала у каждой карты со своими жетонами).
    Возвращает список `(card_id, CardEffectRun)`.
    """
    from apps.game.engine import ongoing as ongoing_mod

    state = load_game_state(game)
    entries = ongoing_mod.ongoing_entries(state)
    if card_id is not None:
        entries = [e for e in entries if int(e.card_id) == int(card_id)]
    results: list[tuple[int, CardEffectRun]] = []
    for entry in entries:
        card = Card.objects.filter(id=entry.card_id).first()
        if card is None or not card.effect:
            continue
        entry_ctx = (
            effects.EffectContext.from_any(ctx)
            if ctx is not None else effects.EffectContext()
        )
        entry_ctx.ongoing_card_id = entry.card_id
        entry_ctx.source_card_id = entry.card_id
        run = apply_card_effect(
            game, card, player_id=0, trigger=trigger, side=0, ctx=entry_ctx)
        results.append((entry.card_id, run))
    return results


def apply_ongoing_checks(
    game, *, rng: Any = None
) -> list[tuple[int, CardEffectRun]]:
    """Проверяет правила активных карт Мифа «если …» (`on_state_check`).

    Вызывается после изменений состояния, на которые реагируют правила
    вида «если на этой карте нет жетонов Древних …» (3099/3101/3102/3103)
    и «если на всех картах слухов нет жетонов Древних или в игре нет карт
    слухов …» (3093 «Начало конца»): при входе карты в игру
    (`ongoing.register_ongoing`), после операций с жетонами карт и после
    прекращения активной карты.

    Обходит ВСЕ активные карты (слухи и процессы) и применяет сторону 0 с
    триггером `on_state_check` (основной или из `extra`). В контекст
    кладутся `ongoing_card_id`/`source_card_id` и `ongoing_check_active`
    (защита от повторного входа: операции внутри проверки не запускают её
    заново). Возвращает список `(card_id, CardEffectRun)` по сработавшим.
    """
    from apps.game.engine import ongoing as ongoing_mod

    state = load_game_state(game)
    entries = ongoing_mod.ongoing_entries(state)
    lead_id = getattr(game, "lead_investigator_id", None)
    if lead_id not in state.investigators:
        lead_id = min(state.investigators) if state.investigators else None
    results: list[tuple[int, CardEffectRun]] = []
    for entry in entries:
        card = Card.objects.filter(id=entry.card_id).first()
        if card is None or not card.effect:
            continue
        entry_ctx = effects.EffectContext(
            rng=rng,
            ongoing_card_id=entry.card_id,
            source_card_id=entry.card_id,
            ongoing_check_active=True,
            player_id=(int(lead_id) if lead_id is not None else None),
        )
        run = apply_card_effect(
            game, card, player_id=0,
            trigger=EffectTrigger.ON_STATE_CHECK, side=0, ctx=entry_ctx)
        if run.applied or run.log or run.error:
            results.append((entry.card_id, run))
    return results


def apply_investigator_passive(
    game,
    player_id: int,
    *,
    ctx: effects.EffectContext | dict | None = None,
    loss_guard: Any = None,
) -> CardEffectRun:
    """Применяет `passive`-эффект листа сыщика (сторона 0).

    Пассивки читаются действиями (например, `do_acquire` — скидка Боба
    `modify_cost` и подарки Чарли `acquire_gift`): эффект применяется,
    действие смотрит его лог. Контекст дополняется `player_id` и
    локацией сыщика.
    """
    from apps.game.engine.state import get_investigator

    inv = get_investigator(game, player_id)
    if inv is None or inv.card_id is None:
        return CardEffectRun()
    card = Card.objects.filter(id=inv.card_id).first()
    if card is None or not card.effect:
        return CardEffectRun()
    full_ctx = effects.EffectContext.from_any(ctx)
    if full_ctx.player_id is None:
        full_ctx.player_id = int(player_id)
    if not full_ctx.location:
        full_ctx.location = inv.location_id
    return apply_card_effect(
        game, card, player_id=int(player_id),
        trigger=EffectTrigger.PASSIVE, side=0, ctx=full_ctx,
        loss_guard=loss_guard)


def _iter_passive_logs(entries):
    """Рекурсивно обходит записи лога пассивок (включая ветки if/check)."""
    for entry in entries:
        yield entry
        for attr in ("branch", "back_log", "log"):
            sub = getattr(entry, attr, None)
            if isinstance(sub, list):
                yield from _iter_passive_logs(sub)


def investigator_passive_entries(game, player_id: int) -> list:
    """Записи лога применения passive-эффектов листа сыщика."""
    run = apply_investigator_passive(game, player_id)
    return list(_iter_passive_logs(run.log))


def investigator_passive_ops(game, player_id: int) -> set[str]:
    """Множество `op` passive-шагов листа сыщика (по логу применения)."""
    return {entry.op for entry in investigator_passive_entries(game, player_id)}


def investigator_has_passive_op(game, player_id: int, op: str) -> bool:
    """Есть ли у сыщика passive-шаг с данным `op` (например, prevent_delay)."""
    return op in investigator_passive_ops(game, player_id)


def _iter_effect_steps(steps):
    """Рекурсивный обход шагов эффекта (включая вложенные ветки/циклы)."""
    for step in steps or ():
        yield step
        for name in type(step).model_fields:
            sub = getattr(step, name, None)
            if isinstance(sub, list) and sub and hasattr(sub[0], "op"):
                yield from _iter_effect_steps(sub)


def ongoing_passive_steps(game, op: str) -> list[tuple[int, Any]]:
    """Активные карты Мифа с пассивным шагом `op` (`trigger=passive`).

    Обходит `ongoing.ongoing_entries(state)` (слухи + процессы) и читает
    разметку карты (`Card.effect`, сторона 0): если сторона помечена
    `trigger=passive` ИЛИ пассивные шаги лежат в её `extra`
    (`{"trigger": "passive", ...}` — случаи, когда основной триггер карты
    другой, напр. 3044 «Расколотая реальность»: контакт + пассивка), —
    рекурсивно ищет шаги с этим `op`. Возвращает пары `(card_id, step)`
    (например, 3192 «Земля содрогнётся» — `replace_doom_increase` с
    вложенными `steps` замены; 3024 «Под наблюдением» — маркер
    `forbid_rest` для `actions.do_rest`).

    Битые/неразмеченные карты пропускаются (ошибку разметки сообщит
    `mark_effects --validate`).
    """
    from apps.game.engine import effect_models as emodels
    from apps.game.engine import ongoing as ongoing_mod

    state = load_game_state(game)
    out: list[tuple[int, Any]] = []
    for entry in ongoing_mod.ongoing_entries(state):
        card = Card.objects.filter(id=entry.card_id).first()
        if card is None or not card.effect:
            continue
        data = card.effect
        raw = (
            data.get("front")
            if isinstance(data, dict) and ("front" in data or "back" in data)
            else data
        )
        if not isinstance(raw, dict):
            continue
        try:
            side = emodels.EffectSide.model_validate(raw)
        except emodels.ValidationError:
            continue
        passive: list = []
        if side.trigger == EffectTrigger.PASSIVE:
            passive.extend(side.steps)
        for extra in side.extra:
            if extra.trigger == EffectTrigger.PASSIVE:
                passive.extend(extra.steps)
        for step in _iter_effect_steps(passive):
            if getattr(step, "op", None) == op:
                out.append((entry.card_id, step))
    return out


def ongoing_has_passive_op(game, op: str) -> bool:
    """Есть ли у активных карт Мифа пассивный шаг с данным `op`."""
    return bool(ongoing_passive_steps(game, op))


def apply_mythos_end(game, *, rng: Any = None) -> list[CardEffectRun]:
    """Конец фазы Мифа: триггеры `on_mythos_end` листа Древнего и прелюдии.

    Вызывается `phases.advance_phase` при переходе от фазы Мифа к новому
    раунду (Сизигия: «Если в конце фазы Мифа разгаданы 2 тайны или на
    красном делении круга знамений 3 жетона Древних, переверните этот
    лист»). Контекст: `$ctx.doom`, `$ctx.awakened`. Возвращает список
    запусков с эффектом (пустой — если эффектов нет).
    """
    from apps.game.engine import preludes

    state = load_game_state(game)
    ctx = effects.EffectContext(
        rng=rng, doom=int(state.doom), awakened=bool(state.ancient_awakened))
    runs = [
        apply_ancient_trigger(game, EffectTrigger.ON_MYTHOS_END, ctx=ctx),
        preludes.apply_prelude_trigger(
            game, EffectTrigger.ON_MYTHOS_END, ctx=ctx),
    ]
    return [run for run in runs if run is not None]


def investigator_check_bonus(
    game, actor_id: int, skill: str, *, combat: bool = False,
    use_options=(),
) -> int:
    """Суммарные доп. кубики к проверке от пассивок сыщиков в локации.

    Применяет passive-эффекты сыщиков, находящихся в той же локации, что
    и `actor_id` (Джим/Лео/Сайлас/Лола и т.п.), и суммирует `bonus_dice`
    с учётом навыка (`skill=None` — любой) и области (`any`/`combat`).
    Бонусы с `once_per_round` («можете … раз в раунд», Лола) учитываются
    ТОЛЬКО если игрок выбрал соответствующую опцию в pre-flight
    (`use_options` содержит `passive:<owner_id>:bonus_dice`), и расходуют
    отметку `GameState.passive_uses` (`<owner_id>:bonus_dice`).
    """
    from apps.game.engine.state import load_game_state, save_game_state

    selected = set(use_options or ())
    state = load_game_state(game)
    actor = state.investigators.get(int(actor_id))
    if actor is None:
        return 0
    used = set(state.passive_uses)
    once_keys: list[str] = []
    total = 0
    for owner_id, owner in state.investigators.items():
        if owner.location_id != actor.location_id:
            continue
        oid = int(owner_id)
        for entry in investigator_passive_entries(game, oid):
            if entry.op != "bonus_dice":
                continue
            if entry.skill and entry.skill != skill:
                continue
            if entry.scope == "combat" and not combat:
                continue
            if getattr(entry, "once_per_round", False):
                oid_key = f"passive:{oid}:bonus_dice"
                if oid_key not in selected:
                    continue
                key = f"{oid}:bonus_dice"
                if key in used or key in once_keys:
                    continue
                once_keys.append(key)
            total += int(entry.amount or 0)
    if once_keys:
        state = load_game_state(game)
        state.passive_uses = list(
            dict.fromkeys(list(state.passive_uses) + once_keys))
        save_game_state(game, state)
    return total


def _item_is_magical(card: Card, bucket: str) -> bool:
    """Бонус предмета считается «магическим» (заклинание/волшебное)."""
    if bucket == "spells":
        return True
    from apps.game.engine import traits

    try:
        return bool(traits.parse_traits(card.subtype or "").magical)
    except Exception:  # noqa: BLE001 — кривой признак не должен ронять бой
        return False


def _collect_bonus_dice(
    game, steps, ctx, *, skill: str, out: list[int]
) -> None:
    """Собирает `bonus_dice` из шагов эффекта (раскрывая ветвления `if`)."""
    for step in steps:
        op = getattr(step, "op", "")
        if op == "bonus_dice":
            if getattr(step, "scope", "any") not in ("any", "combat"):
                continue
            step_skill = getattr(step, "skill", None)
            if step_skill and step_skill != skill:
                continue
            out.append(int(getattr(step, "amount", 0) or 0))
        elif op == "if":
            try:
                ok = effects.evaluate_condition(game, step.condition, ctx)
            except Exception:  # noqa: BLE001
                ok = False
            branch = step.then if ok else step.else_steps
            _collect_bonus_dice(game, branch, ctx, skill=skill, out=out)


def _inventory_trigger_steps(game, player_id: int, triggers):
    """Шаги карт инвентаря сыщика с указанными триггерами.

    Обходит инвентарь (текущая сторона каждой карты, `item.side`),
    разбирает `Card.effect` и отдаёт `(bucket, card, steps)` для карт,
    у которых основная сторона или `extra` имеет один из `triggers`
    (значения `EffectTrigger`). Битые/неразмеченные карты пропускаются.
    """
    from apps.game.engine import effect_models
    from apps.game.engine.state import load_game_state
    from apps.game.engine.state_models import INVENTORY_BUCKETS

    state = load_game_state(game)
    inv = state.investigators.get(int(player_id))
    if inv is None:
        return
    wanted = {str(getattr(t, "value", t)) for t in triggers}
    for bucket in INVENTORY_BUCKETS:
        for item in list(getattr(inv.inventory, bucket)):
            card_id = getattr(item, "card_id", None)
            if card_id is None:
                continue
            card = Card.objects.filter(id=card_id).first()
            if card is None or not card.effect:
                continue
            try:
                parsed = effect_models.parse_effect(card.effect)
            except Exception:  # noqa: BLE001 — кривая разметка пропускается
                continue
            side = int(getattr(item, "side", 0) or 0)
            side_model = parsed.back if side == 1 else parsed.front
            if side_model is None:
                continue
            steps: list = []
            if str(side_model.trigger or "") in wanted:
                steps.extend(side_model.steps)
            for extra in side_model.extra or []:
                if str(extra.trigger or "") in wanted:
                    steps.extend(extra.steps)
            if steps:
                yield bucket, card, steps


def _iter_op_steps(game, steps, op: str, ctx):
    """Рекурсивно отдаёт шаги с данным `op` (раскрывая ветвления `if`)."""
    for step in steps or ():
        if getattr(step, "op", "") == op:
            yield step
        elif getattr(step, "op", "") == "if":
            try:
                ok = effects.evaluate_condition(game, step.condition, ctx)
            except Exception:  # noqa: BLE001
                ok = False
            branch = step.then if ok else step.else_steps
            yield from _iter_op_steps(game, branch, op, ctx)


def inventory_check_bonus(
    game, player_id: int, skill: str, *, use_options=(),
) -> int:
    """Суммарный бонус кубиков к НЕ-боевой проверке от имущества.

    Читает карты инвентаря с триггером `on_check`: шаги `bonus_dice`
    (с учётом навыка; `scope="combat"` в не-боевой проверке не
    учитывается; ветвления `if` раскрываются). В не-боевых проверках
    бонусы разных карт СУММИРУЮТСЯ (в бою — см. `inventory_combat_bonus`:
    один наибольший + устойчивость). `once_per_round`-шаги учитываются
    только при выбранной опции `passive:<player_id>:bonus_dice` и
    расходуют отметку в `GameState.passive_uses`.
    """
    from apps.game.engine.options import option_id
    from apps.game.engine.state import load_game_state, save_game_state

    state = load_game_state(game)
    inv = state.investigators.get(int(player_id))
    if inv is None:
        return 0
    ctx = effects.EffectContext(
        player_id=int(player_id), location=inv.location_id,
        use_options=list(use_options or ()),
    )
    selected = set(use_options or ())
    used = set(state.passive_uses)
    once_keys: list[str] = []
    total = 0
    for _bucket, _card, steps in _inventory_trigger_steps(
            game, player_id, (EffectTrigger.ON_CHECK,)):
        for step in _iter_op_steps(game, steps, "bonus_dice", ctx):
            step_skill = getattr(step, "skill", None)
            if step_skill and step_skill != skill:
                continue
            if getattr(step, "scope", "any") == "combat":
                continue
            if getattr(step, "once_per_round", False):
                if option_id(player_id, "bonus_dice") not in selected:
                    continue
                key = f"{int(player_id)}:bonus_dice"
                if key in used or key in once_keys:
                    continue
                once_keys.append(key)
            total += int(getattr(step, "amount", 0) or 0)
    if once_keys:
        state = load_game_state(game)
        state.passive_uses = list(
            dict.fromkeys(list(state.passive_uses) + once_keys))
        save_game_state(game, state)
    return total


def inventory_reroll_entries(
    game, player_id: int, skill: str, *, combat: bool = False,
    used=(),
) -> list[tuple[str, int, Any]]:
    """Шаги `reroll_dice` имущества, применимые к проверке.

    Возвращает список `(offer_id, card_id, step)` в детерминированном
    порядке (по корзинам инвентаря и картам). `offer_id` стабилен между
    вызовами (`card:<card_id>:<n>`), поэтому подходит для списка
    использованных опций проверки. Учитываются триггеры `on_check`
    (в бою также `on_combat`), фильтры `skill`/`scope` и `once_per_round`
    (если способность уже использована в этом раунде — пропускается).
    `used` — id опций, уже использованных в этой проверке (пропускаются).
    """
    from apps.game.engine.state import load_game_state

    state = load_game_state(game)
    inv = state.investigators.get(int(player_id))
    if inv is None:
        return []
    ctx = effects.EffectContext(
        player_id=int(player_id), location=inv.location_id)
    triggers = (
        (EffectTrigger.ON_CHECK, EffectTrigger.ON_COMBAT) if combat
        else (EffectTrigger.ON_CHECK,)
    )
    used_set = set(used or ())
    out: list[tuple[str, int, Any]] = []
    index = 0
    for _bucket, card, steps in _inventory_trigger_steps(
            game, player_id, triggers):
        for step in _iter_op_steps(game, steps, "reroll_dice", ctx):
            index += 1
            offer_id = f"card:{card.id}:{index}"
            if offer_id in used_set:
                continue
            step_skill = getattr(step, "skill", None)
            if step_skill and step_skill != skill:
                continue
            if getattr(step, "scope", "any") == "combat" and not combat:
                continue
            if getattr(step, "once_per_round", False):
                key = f"{int(player_id)}:reroll_dice:{card.id}"
                if key in state.passive_uses:
                    continue
            out.append((offer_id, card.id, step))
    return out


def _iter_ops(steps) -> set[str]:
    """Все `op` шагов списка (рекурсивно по вложенным спискам шагов)."""
    out: set[str] = set()
    for step in steps or ():
        op = getattr(step, "op", "")
        if op:
            out.add(op)
        for name in type(step).model_fields:
            sub = getattr(step, name, None)
            if isinstance(sub, list) and sub and hasattr(sub[0], "op"):
                out.update(_iter_ops(sub))
    return out


def inventory_passive_ops(game, player_id: int) -> set[str]:
    """Множество `op` пассивных шагов карт инвентаря сыщика."""
    ops: set[str] = set()
    for _bucket, _card, steps in _inventory_trigger_steps(
            game, player_id, (EffectTrigger.PASSIVE,)):
        ops.update(_iter_ops(steps))
    return ops


def inventory_passive_steps(
    game, player_id: int, op: str
) -> list[tuple[int, Any]]:
    """Пассивные шаги `op` карт инвентаря сыщика: список (card_id, step)."""
    ctx = effects.EffectContext(player_id=int(player_id))
    out: list[tuple[int, Any]] = []
    for _bucket, card, steps in _inventory_trigger_steps(
            game, player_id, (EffectTrigger.PASSIVE,)):
        for step in _iter_op_steps(game, steps, op, ctx):
            out.append((card.id, step))
    return out


def inventory_combat_bonus(
    game,
    player_id: int,
    skill: str,
    *,
    monster_token_id: int | None = None,
    use_options=(),
) -> int:
    """Бонус кубиков к боевой проверке от имущества сыщика.

    По правилам (FAQ arkham.town): в бою можно использовать несколько карт,
    но бонус к проверке даёт ТОЛЬКО ОДНА карта — та, что даёт наибольший
    бонус (числовые бонусы не складываются); свойства без бонуса
    (перебросы, эффекты) работают как обычно и применяются отдельно
    (`on_combat`). Устойчивость монстра фильтрует источники бонуса:

    - `magical_resistance` — нельзя бонусы от заклинаний и волшебного
      имущества (остаются обычные предметы);
    - `physical_resistance` — наоборот, только заклинания и волшебное
      имущество.

    Перебросы и «лишние кубики» пассивок сыщиков идут мимо этого фильтра
    (см. `investigator_check_bonus`, `checks.perform_check`).

    Читает разметку карт инвентаря: сторона/extra с триггером `on_combat`,
    шаги `bonus_dice` (`scope` any/combat, `skill` — любой или нужный;
    `if` раскрывается по условиям). Возвращает максимальный допустимый
    бонус одной карты (0 — бонусов нет).
    """
    from apps.game.engine import effect_models

    state = load_game_state(game)
    inv = state.investigators.get(int(player_id))
    if inv is None:
        return 0
    monster = None
    if monster_token_id is not None:
        monster = next(
            (m for m in state.monsters
             if int(m.token_id) == int(monster_token_id)),
            None,
        )
    physical = bool(getattr(monster, "physical_resistance", False))
    magical = bool(getattr(monster, "magical_resistance", False))
    ctx = effects.EffectContext(
        player_id=int(player_id),
        location=inv.location_id,
        monster_token_id=(
            int(monster_token_id) if monster_token_id is not None else None),
        use_options=list(use_options or ()),
    )
    best = 0
    for bucket in INVENTORY_BUCKETS:
        for item in list(getattr(inv.inventory, bucket)):
            card_id = getattr(item, "card_id", None)
            if card_id is None:
                continue
            card = Card.objects.filter(id=card_id).first()
            if card is None or not card.effect:
                continue
            try:
                parsed = effect_models.parse_effect(card.effect)
            except Exception:  # noqa: BLE001 — кривая разметка пропускается
                continue
            side = int(getattr(item, "side", 0) or 0)
            side_model = parsed.back if side == 1 else parsed.front
            if side_model is None:
                continue
            steps: list = []
            if str(side_model.trigger or "") == EffectTrigger.ON_COMBAT.value:
                steps.extend(side_model.steps)
            for extra in side_model.extra or []:
                if str(extra.trigger or "") == EffectTrigger.ON_COMBAT.value:
                    steps.extend(extra.steps)
            if not steps:
                continue
            amounts: list[int] = []
            _collect_bonus_dice(game, steps, ctx, skill=skill, out=amounts)
            if not amounts:
                continue
            is_magical = _item_is_magical(card, bucket)
            if magical and is_magical:
                continue
            if physical and not is_magical:
                continue
            best = max(best, sum(amounts))
    return best


def investigator_clue_reroll_dice(game, actor_id: int) -> int:
    """Сколько кубиков перебрасывает 1 улика для сыщика (обычно 1).

    Смотрит пассивки `clue_reroll` сыщиков в ТОЙ ЖЕ локации, что и актор:
    Триш Скарборо — «если сыщик в вашей локации тратит улику, чтобы
    перебросить кубик, вместо этого он может перебросить 2 кубика».
    Берётся максимум по подходящим пассивкам; по умолчанию 1.
    """
    from apps.game.engine.state import load_game_state

    state = load_game_state(game)
    actor = state.investigators.get(int(actor_id))
    if actor is None:
        return 1
    best = 1
    for owner_id, owner in state.investigators.items():
        if owner.location_id != actor.location_id or owner.defeated:
            continue
        for entry in investigator_passive_entries(game, int(owner_id)):
            if entry.op != "clue_reroll":
                continue
            best = max(best, int(getattr(entry, "dice_per_clue", 1) or 1))
    return best


def investigator_monster_caps(
    game, player_id: int
) -> tuple[int | None, int | None]:
    """Ограничения ужаса/ущерба монстра от пассивок сыщика (Диана: 1)."""
    run = apply_investigator_passive(game, player_id)
    horror_cap: int | None = None
    damage_cap: int | None = None
    for entry in _iter_passive_logs(run.log):
        if entry.op != "monster_check_cap":
            continue
        if entry.horror is not None:
            horror_cap = (entry.horror if horror_cap is None
                          else min(horror_cap, int(entry.horror)))
        if entry.damage is not None:
            damage_cap = (entry.damage if damage_cap is None
                          else min(damage_cap, int(entry.damage)))
    return horror_cap, damage_cap


def apply_inventory_trigger(
    game: Game,
    player_id: int,
    trigger: str | EffectTrigger,
    *,
    ctx: effects.EffectContext | dict[str, Any] | None = None,
    loss_guard: Any = None,
    buckets: tuple[str, ...] | None = None,
) -> InventoryTriggerResult:
    """Применяет эффекты всех карт инвентаря сыщика с данным триггером.

    Например, `trigger="on_rest"` — пассивные эффекты состояний/активов,
    срабатывающие при отдыхе. Для каждой карты берётся её текущая сторона
    (item["side"], по умолчанию 0).

    `buckets` — ограничить корзины инвентаря (например, `("conditions",)`
    для Расплаты только состояний — 3027 «Связанный тёмной волей»).

    Возвращает `InventoryTriggerResult` (модель).
    """
    from apps.game.engine.state import get_investigator

    inv = get_investigator(game, player_id)
    if inv is None:
        return InventoryTriggerResult()

    applied: list[int] = []
    log: list[EffectLogEntry] = []
    errors: list[EffectRunError] = []

    for bucket in (buckets if buckets is not None else INVENTORY_BUCKETS):
        for item in list(getattr(inv.inventory, bucket)):
            card_id = item.card_id
            if card_id is None:
                continue
            card = Card.objects.filter(id=card_id).first()
            if not card or not card.effect:
                continue
            side = int(item.side)
            res = apply_card_effect(
                game, card, player_id=player_id, trigger=trigger,
                side=side, ctx=ctx, loss_guard=loss_guard,
            )
            if res.error:
                errors.append(EffectRunError(
                    card_id=card_id, error=res.error))
            elif res.applied:
                applied.append(card_id)
                log.extend(res.log)

    return InventoryTriggerResult(
        applied=applied, log=log, errors=errors)


def apply_reckoning(
    game: Game,
    *,
    rng: Any = None,
    scope: str = "all",
) -> ReckoningResult:
    """Расплата: применяет эффекты on_reckoning источников на поле.

    По правилам в фазе Мифа (шаг «Расплата») срабатывает всё с красным
    значком: монстры на поле, Древний, слухи/процессы, а также карты в
    инвентаре сыщиков (активы, уникальные активы, заклинания — включая
    ауры, артефакты, состояния).
    Для каждого источника берётся его карта (Card.effect) и применяется
    сторона с trigger="on_reckoning".

    `scope` ограничивает источники: `all` — все (по умолчанию),
    `monsters` — только монстры на поле, `mythos` — только активные
    карты Мифа (слухи/процессы), `conditions` — только состояния в
    инвентарях сыщиков («Расплата каждого монстра / каждой карты Мифа /
    каждого состояния»: 3025/3026/3027).

    Возвращает `ReckoningResult` (модель). Меняет Game.state в памяти;
    сохранение/broadcast — в сервисе.
    """
    if scope not in ("all", "monsters", "mythos", "conditions"):
        raise ValueError(f"Неизвестный scope Расплаты: {scope}")
    state = load_game_state(game)
    applied: list[ReckoningEntry] = []
    log: list[EffectLogEntry] = []
    errors: list[EffectRunError] = []

    # «Ведущий сыщик …» в Расплате (слухи/Древний/монстры) адресуется
    # `target: "self"`: в контекст этих источников кладём ведущего.
    lead_id = getattr(game, "lead_investigator_id", None)
    if lead_id not in state.investigators:
        lead_id = min(state.investigators) if state.investigators else None

    def _ctx(**extra: Any) -> effects.EffectContext:
        """Контекст источника: rng + ведущий сыщик (+ доп. поля)."""
        if lead_id is not None:
            extra.setdefault("player_id", int(lead_id))
        return effects.EffectContext(rng=rng, **extra)

    def _run(
        card_id: int | None,
        *,
        source: str,
        ctx: effects.EffectContext,
        side: int = 0,
    ) -> None:
        if card_id is None:
            return
        card = Card.objects.filter(id=card_id).first()
        if not card or not card.effect:
            return
        res = apply_card_effect(
            game, card, player_id=0, trigger=EffectTrigger.ON_RECKONING,
            side=side, ctx=ctx,
        )
        if res.error:
            errors.append(EffectRunError(
                source=source, card_id=card_id, error=res.error))
        elif res.applied:
            applied.append(ReckoningEntry(
                source=source, card_id=card_id, name=card.name))
            log.extend(res.log)

    # 1) Монстры на поле (способности — на обороте карты, side=1)
    if scope in ("all", "monsters"):
        for m in list(state.monsters):
            _run(
                m.card_id, source="monster", side=1,
                ctx=_ctx(
                    monster_token_id=m.token_id,
                    location=m.location_id,
                ),
            )

    if scope == "all":
        # 2) Древний
        if game.ancient is not None:
            _run(game.ancient.id, source="ancient", ctx=_ctx())

        # 2b) Прелюдия партии и активные приключения (если есть Расплата)
        if state.prelude is not None:
            _run(state.prelude.card_id, source="prelude", ctx=_ctx())
        for adventure in list(state.adventures):
            _run(adventure.card_id, source="adventure", ctx=_ctx())

    # 3) Слухи и процессы («каждая карта Мифа в игре»)
    if scope in ("all", "mythos"):
        for key, source in (("rumors", "rumor"), ("processes", "process")):
            for entry in list(getattr(state, key)):
                _run(entry.card_id, source=source, ctx=_ctx())

    # 4) Инвентарь сыщиков: активы, уникальные активы, заклинания
    #    (чары/ритуалы/ауры), артефакты, состояния — всё с on_reckoning.
    #    scope="conditions" — только состояния (3027).
    if scope in ("all", "conditions"):
        buckets = ("conditions",) if scope == "conditions" else None
        for pid in list(state.investigators.keys()):
            res = apply_inventory_trigger(
                game, int(pid), EffectTrigger.ON_RECKONING,
                ctx=effects.EffectContext(rng=rng),
                buckets=buckets,
            )
            for cid in res.applied:
                applied.append(ReckoningEntry(
                    source="inventory", card_id=cid, player_id=int(pid)))
            log.extend(res.log)
            errors.extend(res.errors)

    return ReckoningResult(applied=applied, log=log, errors=errors)
