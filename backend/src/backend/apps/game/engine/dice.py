"""Движок кубиков и проверок.

По правилам «Древнего ужаса»:
- Кубиков = значение навыка (+ модификаторы от имущества/эффектов),
  но не меньше 1.
- Успех — выпало 5 или 6. Остальное — промах.
- Порог успеха может меняться состояниями: «Благословение» — успех на
  4, 5, 6 (success_min=4); «Проклятие» — только на 6 (success_min=6).
- Улику можно потратить, чтобы перебросить один кубик (за каждую улику —
  один переброс одного кубика).

Кубики бросает СЕРВЕР (античит + простая синхронизация). Клиент лишь
сообщает, сколько улик потратить на перебросы.

Модуль чистый (без БД и Django) — легко тестируется.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field

# Грань кубика: успех на 5 и 6
SUCCESS_MIN = 5
DICE_FACES = 6


@dataclass
class CheckResult:
    """Результат проверки навыка.

    Attributes:
        skill: имя навыка (для логов/UI), может быть пустым.
        dice_count: сколько кубиков бросалось (с учётом минимума 1).
        rolls: итоговые значения кубиков (после перебросов).
        successes: число успехов (5-6).
        rerolls_used: сколько перебросов потрачено (улик).
        reroll_log: история перебросов [(индекс, было, стало), ...].
    """

    skill: str
    dice_count: int
    rolls: list[int]
    successes: int
    rerolls_used: int = 0
    reroll_log: list[tuple[int, int, int]] = field(default_factory=list)

    @property
    def passed(self) -> bool:
        """Проверка пройдена, если есть хотя бы один успех."""
        return self.successes > 0

    def shortfall(self, threshold: int) -> int:
        """Насколько успехов не хватило до порога (0, если хватает).

        Используется в бою: ужас/ущерб монстра — это порог, за каждую
        единицу недостачи теряется 1 рассудок/здоровье.
        """
        return max(0, threshold - self.successes)


def _roll_die(rng: random.Random) -> int:
    return rng.randint(1, DICE_FACES)


def _is_success(value: int, success_min: int = SUCCESS_MIN) -> bool:
    return value >= success_min


def roll_check(
    skill_value: int,
    *,
    modifier: int = 0,
    rerolls: int = 0,
    skill: str = "",
    success_min: int = SUCCESS_MIN,
    rng: random.Random | None = None,
) -> CheckResult:
    """Бросает проверку навыка.

    Args:
        skill_value: базовое значение навыка (с учётом жетонов улучшений).
        modifier: ситуативный модификатор (оружие, эффекты). Может быть
            отрицательным. Итоговое число кубиков = skill_value + modifier,
            но не меньше 1.
        rerolls: сколько перебросов доступно (обычно = потраченные улики).
            Каждый переброс перебрасывает ОДИН кубик с наименьшим
            результатом (оптимальная стратегия игрока).
        skill: имя навыка (для логов/UI).
        success_min: минимальная грань, считающаяся успехом (по умолчанию
            5). «Благословение» → 4, «Проклятие» → 6.
        rng: источник случайности (для тестов); по умолчанию random.

    Returns:
        CheckResult с итоговыми кубиками и числом успехов.
    """
    rng = rng or random
    dice_count = max(1, int(skill_value) + int(modifier))

    rolls = [_roll_die(rng) for _ in range(dice_count)]
    reroll_log: list[tuple[int, int, int]] = []
    rerolls_used = 0

    # Перебрасываем худший кубик, пока есть перебросы и это выгодно
    # (перебрасываем только промахи — успех перебрасывать невыгодно).
    for _ in range(max(0, int(rerolls))):
        # индекс худшего (наименьшего) кубика
        worst_idx = min(range(len(rolls)), key=lambda i: rolls[i])
        if _is_success(rolls[worst_idx], success_min):
            # все кубики — успехи, перебрасывать нечего
            break
        before = rolls[worst_idx]
        after = _roll_die(rng)
        rolls[worst_idx] = after
        reroll_log.append((worst_idx, before, after))
        rerolls_used += 1

    successes = sum(1 for v in rolls if _is_success(v, success_min))

    return CheckResult(
        skill=skill,
        dice_count=dice_count,
        rolls=rolls,
        successes=successes,
        rerolls_used=rerolls_used,
        reroll_log=reroll_log,
    )
