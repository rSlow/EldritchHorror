"""Единая точка проведения ПРОВЕРОК НАВЫКОВ (skill checks).

Все проверки игры идут через `perform_check`: эффекты карт
(`op=check` / `check_by_successes`), действия сыщиков (Общение при
приобретении, Воля при входе в Мир грёз), бой (ужас/ущерб), контакты.

Что делает `perform_check`:
1. доп. кубики: пассивки сыщиков в локации
   (`effect_hooks.investigator_check_bonus`), бонусы имущества
   (`effect_hooks.inventory_combat_bonus` в бою,
   `effect_hooks.inventory_check_bonus` вне боя); количество кубиков
   (`bonus_dice`/доп. кубики) определяется ДО броска;
2. бросок кубиков (`dice.roll_dice`), порог успеха — с учётом состояний
   (Благословение/Проклятие);
3. **строгий optional перебросов**: если после броска есть промах и у
   игрока есть доступные варианты переброса (способности имущества
   «можете перебросить…» / улики / пассивка `clue_reroll` — сколько
   кубиков даёт улика), проверка ПРИОСТАНАВЛИВАЕТСЯ: создаётся
   `pending_choice(kind="check_reroll")` (`PendingCheck`: кубики,
   варианты, лог). Игрок выбирает вариант (или отказ — оставить как
   есть) в `/reaction`; перебросы — только по его выбору;
4. после завершения — `dice.CheckResult` (успехи/перебросы/улики).

ВАЖНО: перебросы возможны только в ПРОВЕРКАХ. Чистый бросок кубика
(`op=roll_die`, например `[Расплата]` «Благословения») — не проверка:
улики на него не тратятся, `perform_check` не используется.

`dice.CheckResult.clues_spent` — единственный источник правды о числе
потраченных улик; наружу (в результаты/логи) оно выводится через
`results.CheckSummary.from_check`.
"""

from __future__ import annotations

import random
from dataclasses import dataclass

from apps.game.engine import dice as dice_mod
from apps.game.engine.dice import CheckResult
from apps.game.engine.state import (
    effective_skill,
    get_investigator,
    save_investigator,
)
from apps.game.engine.state_models import (
    CheckOffer,
    InvestigatorState,
    PendingCheck,
    PendingChoice,
)
from apps.game.models import Game

# Подсказка игроку при вопросе о перебросе кубиков.
CHECK_REROLL_PROMPT = (
    "Перебросить кубики? Выберите вариант или откажитесь — результат "
    "останется как есть."
)


@dataclass
class CheckOutcome:
    """Итог проверки навыка.

    Attributes:
        check: результат броска (`dice.CheckResult`, в т.ч. `clues_spent`);
            `None`, если проверка приостановлена (`pending` задан).
        inv: актуальная копия сыщика ПОСЛЕ списания улик (уже сохранена в
            state) — вызывающему коду продолжать работу с ней, а не со
            своей устаревшей копией.
        pending: созданный выбор переброса (`kind="check_reroll"`), если
            проверка приостановлена; `None` — проверка завершена.
    """

    check: CheckResult | None = None
    inv: InvestigatorState | None = None
    pending: PendingChoice | None = None


def return_spent_clue_tokens(game: Game, spent_items: list) -> None:
    """Возвращает потраченные улики-жетоны в сброс банка улик."""
    from apps.game.engine import tokens

    for item in spent_items:
        face = getattr(item, "location_id", "") or ""
        if face:
            tokens.return_clue_token_to_game(game, face)


def spend_reroll_clues(
    game: Game, inv: InvestigatorState, count: int
) -> int:
    """Списывает улики, потраченные на перебросы кубиков в проверке.

    Жетоны уходят в сброс банка улик (как при любой трате улики). `count`
    ограничивается числом улик в руке. `inv` — копия модели: вызывающий
    сохраняет её сам (`save_investigator`).

    Возвращает фактически потраченное число улик.
    """
    count = max(0, min(int(count or 0), inv.inventory.clue_count()))
    if count <= 0:
        return 0
    spent_items = list(inv.inventory.clues[:count])
    inv.inventory.spend_clues(count)
    return_spent_clue_tokens(game, spent_items)
    return count


def perform_check(
    game: Game,
    player_id: int,
    skill: str,
    *,
    modifier: int = 0,
    rerolls: int = 0,
    combat: bool = False,
    monster_token_id: int | None = None,
    use_options=(),
    rng: random.Random | None = None,
    resume=None,
    preset: CheckResult | None = None,
    location: str | None = None,
    source_card_id: int | None = None,
    ongoing_card_id: int | None = None,
    adventure_card_id: int | None = None,
) -> CheckOutcome:
    """Проводит проверку навыка (с паузой на выбор перебросов).

    Количество кубиков формируется ДО броска (навык + бонусы пассивок и
    имущества + `modifier`). После броска, если есть промах и доступные
    варианты переброса (способности «можете перебросить», улики),
    проверка приостанавливается: создаётся `pending kind="check_reroll"`
    и возвращается `CheckOutcome(pending=...)`. Игрок отвечает
    `/reaction` (`apply`/`choice`), см. `reactions._resolve_check_reroll`.

    Args:
        game: партия.
        player_id: кто проходит проверку.
        skill: навык (Воля/Знания/Внимание/Сила/Общение).
        modifier: ситуативный модификатор кубиков (может быть отрицательным).
        rerolls: бесплатные перебросы из разметки (`check.rerolls`) —
            применяются автоматически (не «можете»).
        combat: идёт боевой контакт (пассивки/имущество со `scope="combat"`).
        monster_token_id: монстр боя — бонус имущества в бою
            (`effect_hooks.inventory_combat_bonus`).
        use_options: выбранные pre-flight опции «можете».
        rng: источник случайности (для тестов).
        resume: данные продолжения (CheckActionResume/CheckCombatResume)
            для `PendingChoice.resume`.
        preset: готовый результат проверки (продолжение действия после
            паузы) — возвращается как есть, без нового броска.
        location/source_card_id/ongoing_card_id/adventure_card_id:
            контекст для отложенных шагов (пишутся в pending).

    Returns:
        `CheckOutcome`: результат броска + сыщик ИЛИ `pending` (пауза).

    Raises:
        EffectError: сыщик не найден в партии.
    """
    from apps.game.engine import effect_hooks, effects

    inv = get_investigator(game, player_id)
    if inv is None:
        raise effects.EffectError(f"Сыщик {player_id} не найден в партии")
    if preset is not None:
        return CheckOutcome(check=preset, inv=inv)

    bonus = effect_hooks.investigator_check_bonus(
        game, player_id, skill, combat=combat, use_options=use_options)
    item_bonus = 0
    if combat and monster_token_id is not None:
        item_bonus = effect_hooks.inventory_combat_bonus(
            game, player_id, skill, monster_token_id=monster_token_id,
            use_options=use_options)
    elif not combat:
        item_bonus = effect_hooks.inventory_check_bonus(
            game, player_id, skill, use_options=use_options)
    dice_count = max(
        1, effective_skill(inv, skill) + bonus + item_bonus + int(modifier))
    rolls = dice_mod.roll_dice(dice_count, rng)
    success_min = effects.success_threshold(inv)
    free_log = (
        dice_mod.reroll_worst(rolls, int(rerolls), success_min, rng)
        if rerolls else []
    )
    dice_per_clue = effect_hooks.investigator_clue_reroll_dice(game, player_id)
    state = PendingCheck(
        player_id=int(player_id),
        skill=skill,
        dice=list(rolls),
        dice_count=dice_count,
        success_min=int(success_min),
        dice_per_clue=int(dice_per_clue),
        rerolls_used=len(free_log),
        reroll_log=list(free_log),
        combat=bool(combat),
        use_options=[str(o) for o in (use_options or ())],
    )
    offers = build_offers(game, state)
    if offers:
        state.offers = offers
        pending = build_check_pending(
            game, state,
            resume=resume,
            location=location or inv.location_id,
            monster_token_id=monster_token_id,
            source_card_id=source_card_id,
            ongoing_card_id=ongoing_card_id,
            adventure_card_id=adventure_card_id,
        )
        return CheckOutcome(inv=inv, pending=pending)
    return CheckOutcome(check=finalize_check(state), inv=inv)


def _plural_dice(n: int) -> str:
    """Склонение «кубик/кубика/кубиков» для подписи опции."""
    n = abs(int(n))
    if n % 10 == 1 and n % 100 != 11:
        return f"{n} кубик"
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return f"{n} кубика"
    return f"{n} кубиков"


def _cost_text(offer: CheckOffer) -> str:
    """Человекочитаемая цена опции переброса (для подписи игроку)."""
    parts: list[str] = []
    cost = offer.cost
    if cost is not None:
        if cost.clues:
            parts.append(f"{cost.clues} улик(и)")
        if cost.focus:
            parts.append(f"{cost.focus} собранность(и)")
        if cost.item_type:
            parts.append(f"сбросить {cost.item_type}")
    if offer.discard_self:
        parts.append("сбросить эту карту")
    return ", ".join(parts)


def offer_applicable(state: PendingCheck, offer: CheckOffer) -> bool:
    """Полезна ли опция на текущих кубиках (есть что перебрасывать)."""
    if offer.mode == "match":
        return bool(
            dice_mod.matching_miss_indices(state.dice, state.success_min))
    return dice_mod.has_miss(state.dice, state.success_min)


def _clue_offer(state: PendingCheck) -> CheckOffer:
    """Опция «потратить улику» (переброс по правилу улик)."""
    per = max(1, int(state.dice_per_clue or 1))
    return CheckOffer(
        id="clue",
        label=f"Потратить улику: перебросить {_plural_dice(per)}",
        description="1 улика",
        kind="clue",
        amount=per,
        mode="one",
        cost=None,
    )


def _focus_offer(state: PendingCheck) -> CheckOffer:
    """Опция «потратить жетон собранности» (правило «Собранность»).

    «Сыщик может потратить один жетон собранности, чтобы перебросить один
    кубик в ходе проверки. На переброс кубиков можно тратить любое число
    жетонов собранности» — опция остаётся в списке, пока жетоны есть
    (в `used` не пишется).
    """
    return CheckOffer(
        id="focus",
        label="Потратить собранность: перебросить 1 кубик",
        description="1 жетон собранности",
        kind="focus",
        amount=1,
        mode="one",
        cost=None,
    )


def _offer_from_step(offer_id: str, card_id: int, step) -> CheckOffer:
    """Строит `CheckOffer` из шага DSL `op=reroll_dice` карты."""
    from apps.game.models import Card

    raw = getattr(step, "amount", 1)
    if raw == "any":
        mode, amount = "any", 0
        action = "перебросить любое количество кубиков"
    elif raw == "match":
        mode, amount = "match", 2
        action = "перебросить 2 кубика с одинаковым значением"
    else:
        mode, amount = "one", max(1, int(raw or 1))
        action = f"перебросить {_plural_dice(amount)}"
    card = Card.objects.filter(id=card_id).first()
    name = card.name if card is not None else f"Карта {card_id}"
    offer = CheckOffer(
        id=offer_id,
        label=f"«{name}»: {action}",
        kind="card",
        card_id=card_id,
        amount=amount,
        mode=mode,
        cost=getattr(step, "cost", None),
        discard_self=bool(getattr(step, "discard_self", False)),
        once_per_round=bool(getattr(step, "once_per_round", False)),
    )
    offer.description = _cost_text(offer)
    return offer


def _offer_affordable(
    game: Game, state: PendingCheck, offer: CheckOffer
) -> bool:
    """Может ли сыщик заплатить цену опции (иначе не предлагаем)."""
    from apps.game.engine import effects

    inv = get_investigator(game, state.player_id)
    if inv is None:
        return False
    if offer.kind == "clue":
        return inv.inventory.clue_count() > 0
    if offer.kind == "focus":
        return inv.inventory.focus_count() > 0
    cost = offer.cost
    if cost is None:
        return True
    if cost.clues is not None:
        plan = effects.plan_clue_payment(
            game, inv, state.player_id, cost.clues,
            use_options=state.use_options)
        if plan is None:
            return False
    if cost.focus is not None and inv.inventory.focus_count() < cost.focus:
        return False
    if cost.item_type is not None:
        bucket = effects._item_bucket(cost.item_type)
        items = getattr(inv.inventory, bucket)
        if not any(effects._item_matches(x, cost.subtype) for x in items):
            return False
    return True


def build_offers(game: Game, state: PendingCheck) -> list[CheckOffer]:
    """Собирает доступные варианты переброса для текущего состояния.

    Источники: способности имущества (`op=reroll_dice` в картах
    инвентаря сыщика, см. `effect_hooks.inventory_reroll_entries`),
    правило улик (1 улика — переброс `dice_per_clue` кубиков) и правило
    собранности (1 жетон — переброс 1 кубика, любое число жетонов).
    Опции, которым нечего перебрасывать (нет промахов / нет пары
    одинаковых) или цена которых не по карману, не предлагаются.
    """
    from apps.game.engine import effect_hooks

    offers: list[CheckOffer] = []
    for offer_id, card_id, step in effect_hooks.inventory_reroll_entries(
            game, state.player_id, state.skill,
            combat=state.combat, used=state.used):
        offer = _offer_from_step(offer_id, card_id, step)
        if not offer_applicable(state, offer):
            continue
        if not _offer_affordable(game, state, offer):
            continue
        offers.append(offer)
    clue = _clue_offer(state)
    if offer_applicable(state, clue) and _offer_affordable(game, state, clue):
        offers.append(clue)
    focus = _focus_offer(state)
    if offer_applicable(state, focus) and _offer_affordable(
            game, state, focus):
        offers.append(focus)
    return offers


def finalize_check(state: PendingCheck) -> CheckResult:
    """Собирает итоговый `CheckResult` из состояния проверки."""
    return CheckResult(
        skill=state.skill,
        dice_count=state.dice_count,
        rolls=list(state.dice),
        successes=dice_mod.count_successes(state.dice, state.success_min),
        rerolls_used=int(state.rerolls_used),
        clues_spent=int(state.clues_spent),
        reroll_log=list(state.reroll_log),
    )


def build_check_pending(
    game: Game,
    state: PendingCheck,
    *,
    resume=None,
    prompt: str = CHECK_REROLL_PROMPT,
    location: str | None = None,
    monster_token_id: int | None = None,
    source_card_id: int | None = None,
    ongoing_card_id: int | None = None,
    adventure_card_id: int | None = None,
) -> PendingChoice:
    """Создаёт `pending kind="check_reroll"` (вопрос о перебросе кубиков).

    Если в голове очереди стоит боевой pending того же монстра
    (`start_combat`/засада), вопрос о перебросе ЗАМЕНЯЕТ его на месте,
    унаследовав послебоевые шаги («если победили / иначе»), локацию и
    монстра (как способности монстра в `_op_optional`).
    """
    from apps.game.engine import reactions
    from apps.game.engine.state_models import PendingOption

    choices = [
        PendingOption(
            id=offer.id,
            owner_id=int(state.player_id),
            kind=offer.kind,
            label=offer.label,
            description=offer.description,
            data=offer.model_dump(),
        )
        for offer in state.offers
    ]
    existing = reactions.get_pending(game)
    active_combat = None
    if (existing is not None and existing.kind == "combat"
            and monster_token_id is not None
            and existing.monster_token_id is not None
            and int(existing.monster_token_id) == int(monster_token_id)):
        active_combat = existing
    pending = reactions.build_check_reroll_pending(
        game,
        player_id=int(state.player_id),
        check=state,
        choices=choices,
        prompt=prompt,
        resume=resume,
        location=location,
        monster_token_id=monster_token_id,
        source_card_id=source_card_id,
        ongoing_card_id=ongoing_card_id,
        adventure_card_id=adventure_card_id,
        replace_id=active_combat.id if active_combat is not None else None,
    )
    if active_combat is not None:
        pending.victory_steps = list(active_combat.victory_steps)
        pending.otherwise_steps = list(active_combat.otherwise_steps)
        if pending.location is None:
            pending.location = active_combat.location
        reactions.store_pending(game, pending)
    return pending


def apply_offer(
    game: Game,
    state: PendingCheck,
    offer: CheckOffer,
    *,
    rng: random.Random | None = None,
) -> None:
    """Применяет выбранную игроком опцию переброса (цена + переброс).

    Списывает цену (`cost`/улика/жетон собранности/`discard_self`),
    отмечает «раз в раунд» и перебрасывает кубики согласно
    `mode`/`amount`. Мутирует `state` (dice/лог/used); `inv` сохраняется
    в state.

    Raises:
        EffectError: не хватает цены.
    """
    from apps.game.engine import effects

    inv = get_investigator(game, state.player_id)
    if inv is None:
        raise effects.EffectError("Сыщик не найден в партии")
    if offer.kind == "clue":
        spent = spend_reroll_clues(game, inv, 1)
        if spent <= 0:
            raise effects.EffectError("Нет улик для переброса")
        save_investigator(game, state.player_id, inv)
        state.clues_spent += spent
        log = dice_mod.reroll_worst(
            state.dice, max(1, int(state.dice_per_clue or 1)),
            state.success_min, rng)
    elif offer.kind == "focus":
        if inv.inventory.focus_count() < 1:
            raise effects.EffectError("Нет собранности для переброса")
        inv.inventory.spend_focus(1)
        save_investigator(game, state.player_id, inv)
        log = dice_mod.reroll_worst(state.dice, 1, state.success_min, rng)
    else:
        cost = offer.cost
        if cost is not None:
            if cost.clues is not None:
                effects.pay_clues(
                    game, inv, state.player_id, cost.clues,
                    use_options=state.use_options)
            if cost.focus is not None:
                if inv.inventory.focus_count() < cost.focus:
                    raise effects.EffectError("Недостаточно собранности")
                inv.inventory.spend_focus(cost.focus)
            if cost.item_type is not None:
                bucket = effects._item_bucket(cost.item_type)
                items = getattr(inv.inventory, bucket)
                item = next(
                    (x for x in items
                     if effects._item_matches(x, cost.subtype)),
                    None,
                )
                if item is None:
                    raise effects.EffectError("Нечем оплатить переброс")
                items.remove(item)
        if offer.discard_self and offer.card_id is not None:
            _discard_inventory_card(game, inv, int(offer.card_id))
        save_investigator(game, state.player_id, inv)
        if offer.once_per_round and offer.card_id is not None:
            effects.mark_passive_use(
                game, state.player_id, f"reroll_dice:{int(offer.card_id)}")
        if offer.mode == "any":
            log = dice_mod.reroll_all(state.dice, state.success_min, rng)
        elif offer.mode == "match":
            log = dice_mod.reroll_matching(
                state.dice, int(offer.amount or 2), state.success_min, rng)
        else:
            log = dice_mod.reroll_worst(
                state.dice, int(offer.amount or 1), state.success_min, rng)
        state.used.append(offer.id)
    state.rerolls_used = int(state.rerolls_used) + len(log)
    state.reroll_log = list(state.reroll_log) + list(log)


def _discard_inventory_card(
    game: Game, inv: InvestigatorState, card_id: int
) -> None:
    """Убирает карту из инвентаря и возвращает её в колоду/сброс."""
    from apps.game.engine.state import return_card_to_deck
    from apps.game.engine.state_models import INVENTORY_BUCKETS
    from apps.game.models import Card

    for bucket in INVENTORY_BUCKETS:
        items = getattr(inv.inventory, bucket)
        for i, item in enumerate(items):
            if item.card_id == card_id:
                items.pop(i)
                card = Card.objects.filter(id=card_id).first()
                if card is not None:
                    return_card_to_deck(game, card)
                return
