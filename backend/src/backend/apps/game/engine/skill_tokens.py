"""Жетоны навыков (улучшения/ухудшения): единое хранилище и операции.

Правила (arkham.town, «Улучшение навыков» / «Жетоны ухудшений»):
- у навыка один двусторонний жетон улучшения: сначала «+1», повторное
  улучшение переворачивает его в «+2»; выше +2 нельзя;
- жетон ухудшения: «−1» → «−2»; нельзя ухудшить, если значение навыка
  упадёт ниже 1, и сильнее −2;
- жетоны улучшения и ухудшения одного навыка нейтрализуют друг друга
  («+2» = два «+1», «−2» = два «−1»).

Поэтому жетон один и знаковый: `InvestigatorState.skill_tokens[навык]` —
целое `+1/+2/−1/−2` (нет ключа — жетона нет). Временные модификаторы
(выданное действие: `grant_action`) в жетоны НЕ входят — они в
`temp_skill_modifiers`. Поле `skill_modifiers` — зеркало нетто
(жетон + временный), его пересчитывает `sync_modifiers`; читает его
`state.effective_skill`.

Старые партии: если `skill_tokens` пуст, жетоны выводятся из легаси-
полей (`improvement_tokens` списком и/или `skill_modifiers` без
временных) — см. `ensure_tokens`.
"""

from __future__ import annotations

from apps.game.engine.state_models import SKILL_NAMES, InvestigatorState

# Пределы жетона (двусторонний: 1 или 2; знак — улучшение/ухудшение).
MAX_TOKEN = 2


def _clamp(value: int) -> int:
    """Ограничивает значение жетона диапазоном [−2..+2]."""
    value = int(value or 0)
    return max(-MAX_TOKEN, min(MAX_TOKEN, value))


def _legacy_improvement_tokens(inv: InvestigatorState) -> dict:
    """Легаси-поле `improvement_tokens` старой партии (если есть)."""
    extra = getattr(inv, "model_extra", None) or {}
    legacy = extra.get("improvement_tokens")
    if not isinstance(legacy, dict):
        legacy = getattr(inv, "improvement_tokens", None)
    return legacy if isinstance(legacy, dict) else {}


def ensure_tokens(inv: InvestigatorState) -> dict[str, int]:
    """Гарантирует ведомость жетонов `skill_tokens` (миграция старых партий).

    Миграция выполняется ОДИН раз (флаг `skill_tokens_migrated`): если
    ведомости жетонов ещё нет:
    - сначала читается легаси `improvement_tokens` (списки «+1»/«+2» →
      сумма, не больше +2);
    - затем — легаси `skill_modifiers` без временных модификаторов
      (нетто в [−2..+2]).
    После миграции легаси-поле `improvement_tokens` убирается из extra,
    чтобы пустая ведомость (все жетоны сняты) не «воскрешалась» из него.
    Возвращает словарь `skill_tokens` (живая ссылка модели).
    """
    tokens = inv.skill_tokens
    if getattr(inv, "skill_tokens_migrated", False):
        return tokens
    inv.skill_tokens_migrated = True
    legacy = _legacy_improvement_tokens(inv)
    extra = getattr(inv, "model_extra", None)
    if isinstance(extra, dict):
        extra.pop("improvement_tokens", None)
    if tokens:
        return tokens
    for skill, values in legacy.items():
        if skill not in SKILL_NAMES:
            continue
        try:
            total = sum(int(v) for v in (values or []))
        except (TypeError, ValueError):
            continue
        total = max(0, min(MAX_TOKEN, total))
        if total:
            tokens[skill] = total
    temp = inv.temp_skill_modifiers or {}
    for skill in SKILL_NAMES:
        if skill in tokens or int(temp.get(skill, 0) or 0):
            # Временный модификатор — не жетон: такие навыки не мигрируем.
            continue
        mod = _clamp(int((inv.skill_modifiers or {}).get(skill, 0) or 0))
        if mod:
            tokens[skill] = mod
    return tokens


def token_of(inv: InvestigatorState, skill: str) -> int:
    """Значение жетона навыка: `+1/+2/−1/−2` (0 — жетона нет)."""
    tokens = ensure_tokens(inv)
    return _clamp(tokens.get(skill, 0))


def _sync_from_tokens(inv: InvestigatorState) -> None:
    """Пересчитывает зеркало `skill_modifiers` = жетон + временный (без миграции)."""
    tokens = inv.skill_tokens
    temp = inv.temp_skill_modifiers or {}
    inv.skill_modifiers = {
        skill: _clamp(tokens.get(skill, 0)) + int(temp.get(skill, 0) or 0)
        for skill in SKILL_NAMES
    }


def sync_modifiers(inv: InvestigatorState) -> None:
    """Пересчитывает зеркало `skill_modifiers` = жетон + временный модификатор."""
    ensure_tokens(inv)
    _sync_from_tokens(inv)


def improve(inv: InvestigatorState, skill: str, amount: int = 1) -> int:
    """Улучшить навык: жетон +1 за шаг (потолок +2, ухудшение гасится).

    Возвращает, сколько пунктов реально применено (0…`amount`).
    """
    tokens = ensure_tokens(inv)
    applied = 0
    for _ in range(max(0, int(amount))):
        cur = _clamp(tokens.get(skill, 0))
        if cur >= MAX_TOKEN:
            break
        new = cur + 1
        if new == 0:
            tokens.pop(skill, None)
        else:
            tokens[skill] = new
        applied += 1
    _sync_from_tokens(inv)
    return applied


def worsen(inv: InvestigatorState, skill: str, amount: int = 1) -> int:
    """Ухудшить навык: жетон −1 за шаг (нейтрализация улучшения, лимиты).

    По правилам нельзя ухудшить, если значение навыка (`печатное + жетон`)
    упадёт ниже 1, и сильнее −2. Возвращает, сколько пунктов применено.
    """
    tokens = ensure_tokens(inv)
    printed = int((inv.skills or {}).get(skill, 0) or 0)
    applied = 0
    for _ in range(max(0, int(amount))):
        cur = _clamp(tokens.get(skill, 0))
        new = cur - 1
        if new < -MAX_TOKEN or printed + new < 1:
            break
        if new == 0:
            tokens.pop(skill, None)
        else:
            tokens[skill] = new
        applied += 1
    _sync_from_tokens(inv)
    return applied


def lose_improvement(inv: InvestigatorState, skill: str) -> bool:
    """Сбросить 1 жетон улучшения навыка (смягчённо).

    «Сбросьте 1 жетон улучшения» (1218): «+2» → «+1» (перевернуть),
    «+1» → жетон сбрасывается. Ухудшение/отсутствие жетона — False.
    """
    tokens = ensure_tokens(inv)
    cur = _clamp(tokens.get(skill, 0))
    if cur <= 0:
        return False
    if cur == 1:
        tokens.pop(skill, None)
    else:
        tokens[skill] = cur - 1
    _sync_from_tokens(inv)
    return True


def improvement_skills(inv: InvestigatorState) -> list[str]:
    """Навыки с жетоном улучшения (для выбора игроком, порядок `SKILL_NAMES`)."""
    tokens = ensure_tokens(inv)
    return [
        skill for skill in SKILL_NAMES
        if _clamp(tokens.get(skill, 0)) > 0
    ]
