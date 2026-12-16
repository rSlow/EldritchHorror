"""Движок кубиков и проверок.

По правилам «Древнего ужаса»:
- Кубиков = значение навыка (+ модификаторы от имущества/эффектов),
  но не меньше 1.
- Успех — выпало 5 или 6. Остальное — промах.
- Порог успеха может меняться состояниями: «Благословение» — успех на
  4, 5, 6 (success_min=4); «Проклятие» — только на 6 (success_min=6).
- Перебросы кубиков (за улику, по способности «можете перебросить»)
  делаются ПОСЛЕ броска и только по выбору игрока (строгий optional —
  см. `checks.perform_check` / `reactions._resolve_check_reroll`).

Кубики бросает СЕРВЕР (античит + простая синхронизация).

Модуль чистый (без БД и Django) — легко тестируется. Здесь собраны
примитивы броска и перебросов (`roll_dice`, `reroll_worst`, `reroll_all`,
`reroll_matching`) + авто-помощник `roll_check` (бросок с
автоматическими перебросами — для тестов/утилит).
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field

# Грань кубика: успех на 5 и 6
SUCCESS_MIN = 5
DICE_FACES = 6


class OnesRng:
    """Заглушка rng: на всех бросках кубиков выпадает 1.

    Нужна разметке «считая, что на всех бросках выпадают единицы»
    (3027 «Связанный тёмной волной»: Расплата состояний). Всё, что не
    бросок кубика (`shuffle`, `choice`), делегируется обычному rng.
    """

    def __init__(self, inner: random.Random | None = None) -> None:
        self._inner = inner if inner is not None else random.Random()

    def randint(self, a: int, b: int) -> int:
        """Всегда минимальное значение диапазона (для d6 это 1)."""
        return int(a)

    def __getattr__(self, name: str):
        """Остальные методы (choice/shuffle/…) — у обычного rng."""
        return getattr(self._inner, name)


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


def is_success(value: int, success_min: int = SUCCESS_MIN) -> bool:
    """Успех ли это (значение >= порога успеха)."""
    return _is_success(value, success_min)


def roll_dice(count: int, rng: random.Random | None = None) -> list[int]:
    """Бросает `count` кубиков (не меньше 1) и возвращает значения."""
    rng = rng or random
    return [_roll_die(rng) for _ in range(max(1, int(count)))]


def count_successes(
    rolls: list[int], success_min: int = SUCCESS_MIN
) -> int:
    """Число успехов среди кубиков (с учётом порога успеха)."""
    return sum(1 for v in rolls if _is_success(v, success_min))


def has_miss(rolls: list[int], success_min: int = SUCCESS_MIN) -> bool:
    """Есть ли среди кубиков хотя бы один промах."""
    return any(not _is_success(v, success_min) for v in rolls)


def worst_miss_index(
    rolls: list[int], success_min: int = SUCCESS_MIN
) -> int | None:
    """Индекс худшего (наименьшего) промаха; None — все кубики успешны."""
    indices = [
        i for i, v in enumerate(rolls) if not _is_success(v, success_min)
    ]
    if not indices:
        return None
    return min(indices, key=lambda i: rolls[i])


def reroll_worst(
    rolls: list[int],
    count: int,
    success_min: int = SUCCESS_MIN,
    rng: random.Random | None = None,
) -> list[tuple[int, int, int]]:
    """Перебрасывает до `count` худших промахов (по одному, по очереди).

    Перебрасываются только промахи (успех не трогаем); если все кубики
    стали успешны — перебросы прекращаются. Мутирует `rolls`, возвращает
    записи лога [(индекс, было, стало), ...].
    """
    rng = rng or random
    log: list[tuple[int, int, int]] = []
    for _ in range(max(0, int(count))):
        idx = worst_miss_index(rolls, success_min)
        if idx is None:
            break
        before = rolls[idx]
        after = _roll_die(rng)
        rolls[idx] = after
        log.append((idx, before, after))
    return log


def reroll_all(
    rolls: list[int],
    success_min: int = SUCCESS_MIN,
    rng: random.Random | None = None,
) -> list[tuple[int, int, int]]:
    """Перебрасывает все промахи один раз («любое количество кубиков»)."""
    rng = rng or random
    log: list[tuple[int, int, int]] = []
    for idx in range(len(rolls)):
        if _is_success(rolls[idx], success_min):
            continue
        before = rolls[idx]
        after = _roll_die(rng)
        rolls[idx] = after
        log.append((idx, before, after))
    return log


def matching_miss_indices(
    rolls: list[int], success_min: int = SUCCESS_MIN
) -> list[int]:
    """Индексы двух промахов с одинаковым (наименьшим) значением.

    «Можете перебросить 2 кубика, если на них выпало одинаковое значение»
    (268 «Счастливые кубики»). Возвращает до двух индексов промахов с
    наименьшим значением, выпавшим на ≥2 промахах; пусто — пары нет.
    """
    misses: dict[int, list[int]] = {}
    for idx, value in enumerate(rolls):
        if _is_success(value, success_min):
            continue
        misses.setdefault(value, []).append(idx)
    pairs = [
        (value, idxs) for value, idxs in misses.items() if len(idxs) >= 2
    ]
    if not pairs:
        return []
    _, indices = min(pairs, key=lambda item: item[0])
    return list(indices[:2])


def reroll_matching(
    rolls: list[int],
    count: int = 2,
    success_min: int = SUCCESS_MIN,
    rng: random.Random | None = None,
) -> list[tuple[int, int, int]]:
    """Перебрасывает до `count` кубиков-промахов с одинаковым значением."""
    rng = rng or random
    indices = matching_miss_indices(rolls, success_min)[: max(0, int(count))]
    log: list[tuple[int, int, int]] = []
    for idx in indices:
        before = rolls[idx]
        after = _roll_die(rng)
        rolls[idx] = after
        log.append((idx, before, after))
    return log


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
    """Бросает проверку навыка с АВТО-перебросами (движковый помощник).

    ВНИМАНИЕ: в игре проверки идут через `checks.perform_check` (строгий
    optional: перебросы — только по выбору игрока). Эта функция — простой
    авто-режим для тестов/утилит: перебросы применяются оптимально сами.

    Args:
        skill_value: базовое значение навыка (с учётом жетонов улучшений).
        modifier: ситуативный модификатор (оружие, эффекты).
        rerolls: бесплатные перебросы (эффекты карт, не улики).
        clue_rerolls: максимум улик, которые можно потратить на перебросы.
        dice_per_clue: сколько кубиков можно перебросить за 1 улику.
        skill: имя навыка (для логов/UI).
        success_min: минимальная грань, считающаяся успехом.
        rng: источник случайности (для тестов); по умолчанию random.

    Returns:
        CheckResult с итоговыми кубиками и числом успехов.
    """
    rng = rng or random
    dice_count = max(1, int(skill_value) + int(modifier))

    rolls = [_roll_die(rng) for _ in range(dice_count)]
    reroll_log: list[tuple[int, int, int]] = []

    # Перебрасываем худший кубик, пока есть перебросы и это выгодно
    # (перебрасываем только промахи — успех перебрасывать невыгодно).
    reroll_log.extend(reroll_worst(rolls, int(rerolls), success_min, rng))

    # Перебросы за улики: каждая улика даёт до `dice_per_clue` перебросов
    # худших промахов. Если все кубики уже успешны — улика не тратится.
    clues_spent = 0
    per_clue = max(1, int(dice_per_clue))
    for _ in range(max(0, int(clue_rerolls))):
        if not has_miss(rolls, success_min):
            break
        chunk = reroll_worst(rolls, per_clue, success_min, rng)
        if not chunk:
            break
        reroll_log.extend(chunk)
        clues_spent += 1

    return CheckResult(
        skill=skill,
        dice_count=dice_count,
        rolls=rolls,
        successes=count_successes(rolls, success_min),
        rerolls_used=len(reroll_log),
        clues_spent=clues_spent,
        reroll_log=reroll_log,
    )
