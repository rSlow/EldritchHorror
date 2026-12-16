"""Триггеры эффектов карт (DSL, см. `docs/effects.md`).

Единый источник истины для строк-триггеров: вместо «магических» литералов
(`"on_rest"`, `"on_combat"`, …) в коде используется `EffectTrigger`.
Значения совпадают со строками в данных карт (`Card.effect` — JSON), поэтому
энум наследуется от `str`: `EffectTrigger.ON_REST == "on_rest"` и его можно
сравнивать со строками напрямую. Валидация DSL по-прежнему работает со
строками (`effects.TRIGGERS` выводится из этого энума).

ВАЖНО: `str`-энум можно сравнивать со строками и искать в кортеже/списке,
но НЕ стоит использовать его как ключ dict вперемешку со строками —
у членов энума другой hash (`hash(name)`, а не `hash(value)`).
"""

from __future__ import annotations

from enum import Enum


class EffectTrigger(str, Enum):
    """Известные триггеры DSL-эффектов (значения — как в данных карт)."""

    ON_ACQUIRE = "on_acquire"
    ON_PLAY = "on_play"
    # Активная способность имущества «Раз в раунд в фазу Действий …»
    # (не тратит действие; активируется `actions.do_activate`).
    ON_ACTIVATE = "on_activate"
    ON_REST = "on_rest"
    ON_CHECK = "on_check"
    ON_COMBAT = "on_combat"
    ON_ENCOUNTER = "on_encounter"
    ON_MYTHOS = "on_mythos"
    ON_RECKONING = "on_reckoning"
    ON_SPAWN = "on_spawn"
    ON_DEFEAT = "on_defeat"
    ON_HORROR_FAIL = "on_horror_fail"
    ON_HORROR_SUCCESS = "on_horror_success"
    ON_DAMAGE_FAIL = "on_damage_fail"
    ON_DAMAGE_SUCCESS = "on_damage_success"
    ON_HEALTH_LOST = "on_health_lost"
    ON_SANITY_LOST = "on_sanity_lost"
    ON_EVENT = "on_event"
    ON_START = "on_start"
    # Лист Древнего: сдвиг знамения / ход безысходности / пробуждение
    ON_OMEN = "on_omen"
    ON_DOOM = "on_doom"
    ON_AWAKENING = "on_awakening"
    # Лист Древнего: конец фазы Мифа (Сизигия, «Парад светил»)
    ON_MYTHOS_END = "on_mythos_end"
    # Активные карты Мифа (слухи/процессы): вход в игру, открытие врат,
    # замена повышения безысходности (3192 «Земля содрогнётся»)
    ON_ENTER = "on_enter"
    ON_GATE_OPEN = "on_gate_open"
    # Закрытие врат («После того, как сыщик закрыл врата …», 3102 «Око бури»)
    ON_GATE_CLOSE = "on_gate_close"
    # Контакт разыгран целиком (после эффекта карты контакта; 3099 «Дальние
    # закоулки планеты» — после экспедиционного контакта/контакта руин)
    ON_ENCOUNTER_RESOLVED = "on_encounter_resolved"
    # Проверка правила активной карты Мифа «если на этой карте нет жетонов…»
    # (`effect_hooks.apply_ongoing_checks`; 3093/3099/3101/3102/3103)
    ON_STATE_CHECK = "on_state_check"
    ON_DOOM_INCREASE = "on_doom_increase"
    # Бедствие (колода «Разрушенные города»)
    ON_DISASTER = "on_disaster"
    PASSIVE = "passive"
    MANUAL = "manual"
