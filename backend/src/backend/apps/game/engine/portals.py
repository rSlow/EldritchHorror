"""Порталы в Мир грёз (жетоны порталов, `GameState.portals`).

Правила (справочник, дополнение «Мир грёз»):
- при подготовке партии с Миром грёз открываются три портала — к
  локациям «Неведомый Кадат», «Луна» и «Подземный мир»
  (`PORTAL_TARGETS`);
- чтобы открыть портал, переворачивайте врата сверху стопки лицом вверх,
  пока не найдёте врата, чья локация не на поле Мира грёз и ещё без
  портала; туда кладётся портал. Перевёрнутые врата остаются наверху
  стопки лицом вверх в том же порядке, стопка не перемешивается. При
  нехватке жетонов сброс перемешивается и кладётся ПОД низ стопки;
- каждая локация с порталом связана МЕСТНЫМ путём с локацией Мира грёз,
  указанной на жетоне портала (плюс к путям из `paths.py`);
- если в локации с порталом должны открыться врата, они открываются в
  локации, указанной на жетоне портала (`portal_target`).

Модуль меняет `GameState` в памяти; сохранение — на вызывающем коде.
"""

from __future__ import annotations

import random

from apps.game.engine import paths, tokens
from apps.game.engine.state_models import DreamPortal, GameState

# Дополнение Мира грёз (код в `Game.expansions` / `WorldLocation.expansion`)
DREAMLANDS_EXPANSION = "dl"

# Локации Мира грёз, на которые указывают три жетона порталов
PORTAL_TARGETS = ("unknown-kadath", "moon", "underworld")


def is_dreamlands_location(state: GameState, location_id: str) -> bool:
    """Локация относится к полю Мира грёз (дополнение dl)?."""
    place = state.world.get(location_id)
    return place is not None and place.expansion == DREAMLANDS_EXPANSION


def portal_target(state: GameState, location_id: str) -> str | None:
    """Локация Мира грёз, на которую указывает портал в `location_id`.

    None — в локации портала нет.
    """
    for portal in state.portals:
        if portal.location_id == location_id:
            return portal.dreamlands_location_id
    return None


def has_portal(state: GameState, location_id: str) -> bool:
    """Есть ли в локации жетон портала в Мир грёз."""
    return any(
        portal.location_id == location_id for portal in state.portals)


def spawn_portal(
    state: GameState,
    dreamlands_location: str,
    rng: random.Random | None = None,
) -> DreamPortal | None:
    """Открывает портал к указанной локации Мира грёз.

    Переворачивает (лицом вверх) врата сверху стопки, пока не найдёт
    врата, чья локация не на поле Мира грёз и ещё без портала; кладёт
    туда портал. Перевёрнутые врата остаются в стопке лицом вверх в том
    же порядке. При нехватке жетонов сброс перемешивается и кладётся
    ПОД низ стопки (`tokens.ensure_gate_tokens`).

    Возвращает созданный `DreamPortal` или None — нет модели жетонов
    врат / не нашлось подходящей локации (стопка и сброс пусты).
    """
    deck = state.gate_deck
    if deck is None:
        return None
    rng = rng or random.Random()
    if not deck.cards:
        deck.reshuffle(rng)
    index = 0
    while True:
        while index < len(deck.cards):
            token = deck.cards[index]
            token.face_up = True
            index += 1
            if token.location_id not in state.world:
                continue
            if is_dreamlands_location(state, token.location_id):
                continue
            if has_portal(state, token.location_id):
                continue
            portal = DreamPortal(
                location_id=token.location_id,
                dreamlands_location_id=dreamlands_location,
            )
            state.portals.append(portal)
            return portal
        if not deck.discard:
            return None
        tokens.ensure_gate_tokens(
            state, len(deck.cards) + len(deck.discard), rng)


def setup_portals(
    state: GameState, rng: random.Random | None = None
) -> list[DreamPortal]:
    """Открывает стартовые порталы при подготовке партии (Мир грёз).

    Три портала к `PORTAL_TARGETS` — только если поле Мира грёз есть в
    партии (в `state.world` есть локации «dl»). Возвращает созданные
    порталы (пусто — Мир грёз не включён).
    """
    if not any(
        place.expansion == DREAMLANDS_EXPANSION
        for place in state.world.values()
    ):
        return []
    created: list[DreamPortal] = []
    for target in PORTAL_TARGETS:
        if target not in state.world:
            continue
        portal = spawn_portal(state, target, rng)
        if portal is not None:
            created.append(portal)
    return created


def portal_edges(state: GameState, location_id: str) -> list[dict[str, str]]:
    """Рёбра порталов локации в формате `paths.neighbors` (местный путь)."""
    edges: list[dict[str, str]] = []
    for portal in state.portals:
        if portal.location_id == location_id:
            edges.append({
                "to": portal.dreamlands_location_id,
                "type": paths.PATH_LOCAL,
                "portal": "1",
            })
        elif portal.dreamlands_location_id == location_id:
            edges.append({
                "to": portal.location_id,
                "type": paths.PATH_LOCAL,
                "portal": "1",
            })
    return edges


def neighbors(state: GameState, location_id: str) -> list[dict[str, str]]:
    """Соседние локации с учётом порталов: [{to, type}, ...]."""
    return list(paths.neighbors(location_id)) + portal_edges(
        state, location_id)


def path_type(state: GameState, a: str, b: str) -> str | None:
    """Тип пути между локациями с учётом порталов (None — не соседние)."""
    ptype = paths.path_type(a, b)
    if ptype is not None:
        return ptype
    for edge in portal_edges(state, a):
        if edge["to"] == b:
            return edge["type"]
    return None
