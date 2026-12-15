"""Единая точка проведения ПРОВЕРОК НАВЫКОВ (skill checks).

Все проверки игры идут через `perform_check`: эффекты карт
(`op=check` / `check_by_successes`), действия сыщиков (Общение при
приобретении, Воля при входе в Мир грёз), бой (ужас/ущерб), контакты.

Что делает `perform_check`:
1. доп. кубики от пассивок сыщиков в локации
   (`effect_hooks.investigator_check_bonus`);
2. перебросы уликами: объявленный игроком максимум `clue_rerolls` (не
   больше числа улик в руке) и пассивка `clue_reroll` — сколько кубиков
   перебрасывает 1 улика (`effect_hooks.investigator_clue_reroll_dice`;
   Триш: 2 кубика за улику, обычно 1);
3. бросок `dice.roll_check` (порог успеха — с учётом состояний);
4. списание потраченных улик (жетоны — в сброс банка улик) и сохранение
   сыщика.

ВАЖНО: перебросы уликами возможны только в ПРОВЕРКАХ. Чистый бросок
кубика (`op=roll_die`, например `[Расплата]` «Благословения») — не
проверка: улики на него не тратятся, `perform_check` не используется.

`dice.CheckResult.clues_spent` — единственный источник правды о числе
потраченных улик; наружу (в результаты/логи) оно выводится через
`results.CheckSummary.from_check`.
"""

from __future__ import annotations

import random
from dataclasses import dataclass

from apps.game.engine.dice import CheckResult, roll_check
from apps.game.engine.state import (
    effective_skill,
    get_investigator,
    save_investigator,
)
from apps.game.engine.state_models import InvestigatorState
from apps.game.models import Game


@dataclass
class CheckOutcome:
    """Итог проверки навыка.

    Attributes:
        check: результат броска (`dice.CheckResult`, в т.ч. `clues_spent`).
        inv: актуальная копия сыщика ПОСЛЕ списания улик (уже сохранена в
            state) — вызывающему коду продолжать работу с ней, а не со
            своей устаревшей копией.
    """

    check: CheckResult
    inv: InvestigatorState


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
    clue_rerolls: int = 0,
    combat: bool = False,
    monster_token_id: int | None = None,
    use_options=(),
    rng: random.Random | None = None,
) -> CheckOutcome:
    """Проводит проверку навыка и списывает улики за перебросы.

    Args:
        game: партия.
        player_id: кто проходит проверку.
        skill: навык (Воля/Знания/Внимание/Сила/Общение).
        modifier: ситуативный модификатор кубиков (может быть отрицательным).
        rerolls: бесплатные перебросы (эффекты карт, не улики).
        clue_rerolls: сколько улик игрок готов потратить на перебросы
            (максимум; лишние не тратятся — см. `dice.roll_check`).
        combat: идёт боевой контакт (пассивки со `scope="combat"`).
        monster_token_id: монстр боя — добавляет бонус имущества
            (`effect_hooks.inventory_combat_bonus`: один максимальный бонус
            с учётом устойчивости монстра).
        use_options: выбранные pre-flight опции «можете».
        rng: источник случайности (для тестов).

    Returns:
        `CheckOutcome`: результат броска + актуальная копия сыщика.

    Raises:
        EffectError: сыщик не найден в партии.
    """
    from apps.game.engine import effect_hooks, effects

    inv = get_investigator(game, player_id)
    if inv is None:
        raise effects.EffectError(f"Сыщик {player_id} не найден в партии")
    bonus = effect_hooks.investigator_check_bonus(
        game, player_id, skill, combat=combat, use_options=use_options)
    item_bonus = 0
    if combat and monster_token_id is not None:
        item_bonus = effect_hooks.inventory_combat_bonus(
            game, player_id, skill, monster_token_id=monster_token_id,
            use_options=use_options)
    dice_per_clue = effect_hooks.investigator_clue_reroll_dice(game, player_id)
    max_clues = max(0, int(clue_rerolls or 0))
    max_clues = min(max_clues, inv.inventory.clue_count())
    check = roll_check(
        effective_skill(inv, skill) + bonus + item_bonus,
        modifier=modifier,
        rerolls=rerolls,
        clue_rerolls=max_clues,
        dice_per_clue=dice_per_clue,
        skill=skill,
        success_min=effects.success_threshold(inv),
        rng=rng,
    )
    if check.clues_spent:
        spend_reroll_clues(game, inv, check.clues_spent)
        save_investigator(game, player_id, inv)
    return CheckOutcome(check=check, inv=inv)
