"""Движок кубиков и проверок.

По правилам «Древнего ужаса»:
- Кубиков = значение навыка (+ модификаторы от имущества/эффектов),
  но не меньше 1.
- Успех — выпало 5 или 6. Остальное — промах.
- Порог успеха может меняться состояниями: «Благословение» — успех на
  4, 5, 6 (success_min=4); «Проклятие» — только на 6 (success_min=6).
- Улику можно потратить, чтобы перебросить один кубик (за каждую улику —
  один переброс одного кубика). Пассивка Триш («вместо этого он может
  перебросить 2 кубика») задаёт `dice_per_clue=2`.
- Перебросы за улики останавливаются, когда все кубики стали успехами
  (лишние улики не тратятся); число потраченных улик — `clues_spent`.

Кубики бросает СЕРВЕР (античит + простая синхронизация). Клиент лишь
сообщает, сколько улик потратить на перебросы (`clue_rerolls`).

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
        rerolls_used: сколько перебросов кубиков сделано (с учётом бонуса
            за улику).
        clues_spent: сколько улик потрачено на перебросы.
        reroll_log: история перебросов [(индекс, было, стало), ...].
    """

    skill: str
    dice_count: int
    rolls: list[int]
    successes: int
    rerolls_used: int = 0
    clues_spent: int = 0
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
    clue_rerolls: int = 0,
    dice_per_clue: int = 1,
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
        rerolls: бесплатные перебросы (эффекты карт, не улики). Каждый
            переброс перебрасывает ОДИН кубик с наименьшим результатом
            (оптимальная стратегия игрока).
        clue_rerolls: максимум улик, которые можно потратить на перебросы.
            Перебросы за улики идут ПОСЛЕ бесплатных и прекращаются, когда
            все кубики стали успехами (лишние улики не тратятся).
        dice_per_clue: сколько кубиков можно перебросить за 1 улику
            (обычно 1; пассивка Триш — 2).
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

    # Перебросы за улики: каждая улика даёт до `dice_per_clue` перебросов
    # худших промахов. Если все кубики уже успешны — улика не тратится.
    clues_spent = 0
    per_clue = max(1, int(dice_per_clue))
    for _ in range(max(0, int(clue_rerolls))):
        if all(_is_success(v, success_min) for v in rolls):
            break
        used_in_clue = False
        for _ in range(per_clue):
            worst_idx = min(range(len(rolls)), key=lambda i: rolls[i])
            if _is_success(rolls[worst_idx], success_min):
                break
            before = rolls[worst_idx]
            after = _roll_die(rng)
            rolls[worst_idx] = after
            reroll_log.append((worst_idx, before, after))
            rerolls_used += 1
            used_in_clue = True
        if not used_in_clue:
            break
        clues_spent += 1

    successes = sum(1 for v in rolls if _is_success(v, success_min))

    return CheckResult(
        skill=skill,
        dice_count=dice_count,
        rolls=rolls,
        successes=successes,
        rerolls_used=rerolls_used,
        clues_spent=clues_spent,
        reroll_log=reroll_log,
    )
