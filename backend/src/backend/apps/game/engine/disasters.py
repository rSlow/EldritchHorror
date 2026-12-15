"""Бедствия (Disasters) и разрушенные города («Разрушенные города»).

Карты «Бедствие» (16, `disasters.json`) — колода бедствий
(`Game.state["disaster_deck"]`): ведущий разыгрывает верхнюю карту
(`play_disaster` — эффект карты с триггером `on_disaster`). Часть бедствий
разрушает города (`destroy_city` → `Game.state["destroyed_cities"]`): в
разрушенном городе вместо базовых контактов доступен контакт в
разрушенном городе (`EncounterDeck.DESTROYED`, «Контакт в разрушенном
городе»), а город перестаёт считаться городом (нельзяacquire активы).
"""

from __future__ import annotations

import random

from apps.game.engine.results import DisasterResult
from apps.game.engine.state import (
    load_game_state,
    resolve_location_id,
    save_game_state,
)
from apps.game.engine.state_models import Deck, GameState, LocationType
from apps.game.engine.triggers import EffectTrigger
from apps.game.models import Card, Game

DISASTER_TYPE = Card.CardType.DISASTER.value


def build_disaster_deck(
    game: Game, *, rng: random.Random | None = None
) -> Deck:
    """Собирает и перемешивает колоду бедствий (включённые дополнения)."""
    rng = rng or random.Random()
    codes = set(game.expansions.values_list("code", flat=True))
    qs = Card.objects.filter(card_type=DISASTER_TYPE)
    if codes:
        qs = qs.filter(expansion__code__in=codes)
    ids = list(qs.values_list("id", flat=True))
    rng.shuffle(ids)
    return Deck(cards=ids)


def play_disaster(
    game: Game, *, rng: random.Random | None = None
) -> DisasterResult:
    """Разыгрывает верхнюю карту бедствия (`on_disaster`), карта — в сброс.

    Если колода пуста (и сброс пуст) — `DisasterResult.skipped =
    "no_disasters"`. Возвращает `DisasterResult` (card_id/name/log/errors).
    """
    from apps.game.engine import effect_hooks, effects

    rng = rng or random.Random()
    state = load_game_state(game)
    card_id = state.disaster_deck.take_top(rng)
    if card_id is None:
        return DisasterResult(skipped="no_disasters")
    save_game_state(game, state)
    card = Card.objects.filter(id=card_id).first()
    if card is None:
        return DisasterResult(card_id=card_id, skipped="card_not_found")
    lead_id = getattr(game, "lead_investigator_id", None)
    run = effect_hooks.apply_card_effect(
        game, card, player_id=0, trigger=EffectTrigger.ON_DISASTER,
        side=0,
        ctx=effects.EffectContext(
            rng=rng,
            player_id=int(lead_id) if lead_id is not None else None),
    )
    current = load_game_state(game)
    current.disaster_deck.discard.append(card_id)
    save_game_state(game, current)
    return DisasterResult(
        card_id=card.id,
        name=card.name,
        log=run.log,
        errors=[run.error] if run.error else [],
    )


def destroy_city(game: Game, location: str) -> bool:
    """Разрушает город (добавляет локацию в `state.destroyed_cities`).

    Разрушить можно только город (`world[loc].type == "city"`);
    неизвестная локация без записи в мире — тоже нельзя (False).
    Повторное разрушение — False.
    """
    state = load_game_state(game)
    loc = resolve_location_id(state.world, location) or (location or "").strip()
    if not loc or loc in state.destroyed_cities:
        return False
    place = state.world.get(loc)
    if place is None or place.type != LocationType.CITY:
        return False
    state.destroyed_cities.append(loc)
    save_game_state(game, state)
    return True


def is_destroyed(state: GameState, location: str) -> bool:
    """Разрушен ли город (`location` — id локации)."""
    return location in state.destroyed_cities
