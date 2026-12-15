"""Общие хелперы для тестов движка.

Состояния — это КАРТЫ (CardItem с обязательным card_id). Тестам нужны
реальные карты состояний в БД, чтобы gain_condition/колода работали.
"""

from __future__ import annotations

from apps.game.models import Card

# Стандартные состояния для тестов: имя → код типа (meta.code)
TEST_CONDITIONS = {
    "Долг": "debt",
    "Благословение": "blessing",
    "Проклятие": "curse",
    "Тёмная сделка": "dark_pact",
}


def make_condition_cards(start_id: int = 90000) -> dict[str, Card]:
    """Создаёт карты состояний в БД. Возвращает {имя: Card}."""
    cards: dict[str, Card] = {}
    for i, (name, code) in enumerate(TEST_CONDITIONS.items()):
        card = Card.objects.create(
            external_id=start_id + i,
            name=name,
            card_type="Состояние",
            data={"meta": {"code": code}},
        )
        cards[name] = card
    return cards


def condition_deck(cards: dict[str, Card]) -> dict:
    """Колода состояний из созданных карт (для state["condition_deck"])."""
    return {"cards": [c.id for c in cards.values()]}


def decline_check_reroll(game):
    """Отвечает отказом на ожидающий выбор переброса кубиков (если есть).

    Строгий optional: после броска с промахом проверка приостанавливается
    (`pending kind="check_reroll"`). Тесты, не проверяющие перебросы,
    вызывают помощник, чтобы получить итог проверки «как есть».

    Returns:
        `dice.CheckResult` (итог проверки) или None, если выбора не было.
    """
    from apps.game.engine import reactions
    from apps.game.engine.dice import CheckResult

    pending = reactions.get_pending(game)
    if pending is None or pending.kind != "check_reroll":
        return None
    res = reactions.resolve(
        game, pending.player_id, pending.id, apply=False)
    summary = getattr(res, "check", None)
    if summary is None:
        return None
    return CheckResult(
        skill=summary.skill,
        dice_count=int(summary.dice_count),
        rolls=list(summary.rolls),
        successes=int(summary.successes),
        clues_spent=int(summary.clues_spent),
    )


def finish_action(game, fn, *args, **kwargs):
    """Вызывает действие; при паузе на выборе переброса — отказ и дозавершение.

    `fn` — `actions.do_rest`/`actions.do_acquire` (принимают `preset_check`).
    """
    result = fn(*args, **kwargs)
    if getattr(result, "pending", None) is None:
        return result
    preset = decline_check_reroll(game)
    return fn(*args, **kwargs, preset_check=preset)


def finish_perform_action(
    game, player_id, action, payload, *, rng=None, use_options=None
):
    """`actions.perform_action` с автоматическим отказом от перебросов."""
    from apps.game.engine import actions

    out = actions.perform_action(
        game, player_id, action, payload, rng=rng,
        use_options=use_options)
    if getattr(out, "pending", None) is None:
        return out
    preset = decline_check_reroll(game)
    return actions.perform_action(
        game, player_id, action, payload, preset_check=preset,
        skip_register=True, use_options=use_options)


def finish_combat(game, player_id, token_id, *, rng=None, use_options=None):
    """Бой с автоматическим отказом от перебросов (для тестов без перебросов).

    Если проверка встала на выбор переброса — отказ и продолжение боя
    через `combat.resume_after_check` (аналогично сервису).
    """
    from apps.game.engine import combat

    result = combat.fight_monster(
        game, player_id, token_id, rng=rng, use_options=use_options)
    while result.pending_reaction is not None:
        pending = result.pending_reaction
        if pending.kind != "check_reroll":
            break
        preset = decline_check_reroll(game)
        resume = pending.resume
        if resume is None:
            break
        result = combat.resume_after_check(game, player_id, preset, resume)
    return result
