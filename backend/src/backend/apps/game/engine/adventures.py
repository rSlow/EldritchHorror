"""Приключения (Adventure): серии/этапы, текущее приключение, жетон.

Карты «Приключение» (56 шт., `adventures.json`): у стороны есть `deck`
(«Сны об Ином мире — I», «Антарктика I») и `stage` («I»…«IV»). Серия —
это `deck` без этапа. В партии может быть НЕСКОЛЬКО активных приключений
одновременно (`Game.state["adventures"]: list[AdventureState]` — разные
серии/дополнения; запись той же серии заменяется): карта, серия/этап,
локация жетона приключения (`location_id`), жетоны на карте (`tokens`).

- `start_adventure(game, series, stage="I", rng=None)` — открывает
  случайную карту серии/этапа (из включённых дополнений), ставит её
  текущей и применяет триггер `on_enter` («Когда эта карта входит в
  игру, …»: жетон приключения, эпический монстр и т.п.).
- `complete_adventure(game)` — завершает текущее приключение: если у
  серии есть следующий этап (I→II→…), открывается случайная карта
  следующего этапа; иначе приключение заканчивается.
- `set_adventure_location(game, location)` — положить жетон приключения
  в локацию («положите жетон приключения в Аркхэм»).
"""

from __future__ import annotations

import random
import re

from apps.game.engine import effect_hooks, effects
from apps.game.engine.state import (
    load_game_state,
    resolve_location_id,
    save_game_state,
)
from apps.game.engine.state_models import AdventureState
from apps.game.engine.triggers import EffectTrigger
from apps.game.models import Card, Game

ADVENTURE_TYPE = Card.CardType.ADVENTURE.value
STAGE_ORDER = ("I", "II", "III", "IV")


def card_series_stage(card: Card) -> tuple[str, str]:
    """Серия и этап карты приключения из `sides[0]` (`deck`, `stage`)."""
    sides = (card.data or {}).get("sides") or [{}]
    side = sides[0] if sides else {}
    stage = str(side.get("stage") or "").strip()
    deck = str(side.get("deck") or "").strip()
    series = deck
    if stage:
        series = re.sub(
            rf"\s*[—–-]?\s*{re.escape(stage)}\s*$", "", deck).strip()
    return series, stage


def next_stage_of(stage: str) -> str | None:
    """Следующий этап серии (I→II→III→IV) или None."""
    try:
        index = STAGE_ORDER.index(stage)
    except ValueError:
        return None
    if index + 1 >= len(STAGE_ORDER):
        return None
    return STAGE_ORDER[index + 1]


def adventure_cards(game: Game, series: str, stage: str) -> list[Card]:
    """Карты приключений серии и этапа (только включённые дополнения)."""
    codes = set(game.expansions.values_list("code", flat=True))
    qs = Card.objects.filter(card_type=ADVENTURE_TYPE)
    if codes:
        qs = qs.filter(expansion__code__in=codes)
    result: list[Card] = []
    for card in qs:
        card_series, card_stage = card_series_stage(card)
        if card_series == series and card_stage == stage:
            result.append(card)
    return result


def find_adventure(
    state,
    *,
    card_id: int | None = None,
    series: str | None = None,
) -> AdventureState | None:
    """Активное приключение по `card_id` / `series` (или первое из списка)."""
    adventures = list(state.adventures)
    if card_id is not None:
        return next(
            (a for a in adventures if int(a.card_id) == int(card_id)), None)
    if series:
        return next((a for a in adventures if a.series == series), None)
    return adventures[0] if adventures else None


def start_adventure(
    game: Game, series: str, stage: str = "I", *, rng: random.Random | None = None
) -> Card | None:
    """Открывает случайную карту приключения серии/этапа.

    Приключение добавляется в `state.adventures` (одновременно может быть
    несколько приключений из разных серий; запись той же серии заменяется
    новым этапом). Возвращает карту или None, если подходящих карт нет.
    """
    rng = rng or random.Random()
    candidates = adventure_cards(game, series, stage)
    if not candidates:
        return None
    card = rng.choice(candidates)
    state = load_game_state(game)
    entry = AdventureState(
        card_id=card.id, name=card.name, series=series, stage=stage)
    replaced = False
    for index, existing in enumerate(state.adventures):
        if existing.series == series:
            state.adventures[index] = entry
            replaced = True
            break
    if not replaced:
        state.adventures.append(entry)
    save_game_state(game, state)
    # «Когда эта карта входит в игру, …» (только для новой карты)
    effect_hooks.apply_adventure_trigger(
        game, EffectTrigger.ON_ENTER, card_id=card.id,
        ctx=effects.EffectContext(rng=rng))
    return card


def set_adventure_location(
    game: Game,
    location: str,
    *,
    card_id: int | None = None,
    series: str | None = None,
) -> bool:
    """Кладёт жетон приключения в локацию (`AdventureState.location_id`).

    Приключение выбирается по `card_id`/`series` (по умолчанию первое
    активное; при разметке `on_enter` используется `$ctx.adventure_card_id`).
    """
    state = load_game_state(game)
    adventure = find_adventure(state, card_id=card_id, series=series)
    if adventure is None:
        return False
    loc = resolve_location_id(state.world, location) or (location or "").strip()
    if not loc:
        return False
    adventure.location_id = loc
    save_game_state(game, state)
    return True


def complete_adventure(
    game: Game,
    *,
    card_id: int | None = None,
    series: str | None = None,
    next_series: str | None = None,
    next_stage: str | None = None,
    rng: random.Random | None = None,
) -> tuple[AdventureState | None, Card | None]:
    """Завершает активное приключение и открывает его следующий этап.

    Приключение выбирается по `card_id`/`series` (по умолчанию первое
    активное). По умолчанию берётся следующий этап той же серии
    (I→II→…); `next_series`/`next_stage` — задать явно. Если следующего
    этапа нет (или карт нет) — приключение убирается из `adventures`.
    Возвращает `(завершённое_приключение, следующая_карта | None)`.
    """
    rng = rng or random.Random()
    state = load_game_state(game)
    current = find_adventure(state, card_id=card_id, series=series)
    if current is None:
        return None, None
    target_series = next_series or current.series
    target_stage = next_stage or next_stage_of(current.stage)
    candidates = (
        adventure_cards(game, target_series, target_stage)
        if target_stage else []
    )
    index = next(
        i for i, a in enumerate(state.adventures) if a is current
    )
    if not candidates:
        state.adventures.pop(index)
        save_game_state(game, state)
        return current, None
    card = rng.choice(candidates)
    state.adventures[index] = AdventureState(
        card_id=card.id, name=card.name,
        series=target_series, stage=target_stage)
    save_game_state(game, state)
    effect_hooks.apply_adventure_trigger(
        game, EffectTrigger.ON_ENTER, card_id=card.id,
        ctx=effects.EffectContext(rng=rng))
    return current, card


def adventure_at_location(state, location: str) -> bool:
    """Есть ли в локации жетон любого активного приключения."""
    return any(a.location_id == location for a in state.adventures)
