"""Карта игрового мира (локации и их типы).

Источник данных — `backend/data/world.json` (см. scripts/parse_world.py).
На странице arkham.town/eh/world несколько ОТДЕЛЬНЫХ полей, каждое
привязано к дополнению:

    base        — основное поле (города/моря/глуши) — базовая игра (core)
    egypt       — египетское поле — «Под пирамидами» (utp)
    dreamlands  — Мир грёз — «Мир грёз» (dl)
    antarctica  — Антарктида — «Хребты безумия» (mom)

При старте партии берём только поля ВКЛЮЧЁННЫХ дополнений: локации
отключённых полей в игру не попадают.

Каждая локация:
    {
        "id": "arkham",
        "name": "Аркхэм",
        "kind": "city" | "wild" | "space" | "mark",
        "type": "city" | "wild" | "sea" | "",   # тип локации ("" у mark)
        "decks": ["america", "expedition"],      # колоды контактов локации
        "linked_cards": [1825, 1826]             # карты, привязанные к локации
    }

В `decks` у антарктических локаций карта мира перечисляет и базовую
колоду (`mountains`/`outpost`), и поисковую (`antarctica` — «Поисковый
контакт в Антарктиде»). Поисковые колоды не считаются базовыми — движок
отбрасывает их из базовых (`encounters.SEARCH_DECKS`), они доступны
только при улике в локации (`encounters.FIELD_SEARCH_DECKS`).

Модуль только читает снапшот и фильтрует по дополнениям; он не трогает
Game.state. Сборка карты в state — в state.build_initial_state.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from apps.game.engine.state_models import WorldLocation

# backend/data/world.json — относительно корня backend/
# (этот файл: backend/src/backend/apps/game/world.py)
WORLD_PATH = Path(__file__).resolve().parents[5] / "data" / "world.json"


class WorldError(Exception):
    """Ошибка загрузки карты мира."""


@lru_cache(maxsize=1)
def _load_raw() -> tuple[dict[str, Any], ...]:
    """Читает world.json один раз (кэш). Возвращает кортеж полей."""
    if not WORLD_PATH.exists():
        raise WorldError(f"Не найден файл карты мира: {WORLD_PATH}")
    data = json.loads(WORLD_PATH.read_text(encoding="utf-8"))
    return tuple(data)


def build_world(
    expansion_codes: list[str] | set[str] | None,
) -> dict[str, WorldLocation]:
    """Собирает карту мира для набора дополнений.

    Возвращает map: id локации → `WorldLocation`. Включаются только
    поля, чьё дополнение входит в expansion_codes. Если expansion_codes
    пуст/None — включаются ВСЕ поля (для тестов/отладки).
    """
    codes = set(expansion_codes or [])
    include_all = not codes

    world: dict[str, WorldLocation] = {}
    for field in _load_raw():
        exp = field.get("expansion")
        if not include_all and exp not in codes:
            continue
        for place in field.get("places", []):
            name = place.get("name")
            if not name:
                continue
            location_id = place.get("id") or name
            world[location_id] = WorldLocation(
                id=location_id,
                name=name,
                kind=place.get("kind", ""),
                type=place.get("type", ""),
                decks=list(place.get("decks", [])),
                linked_cards=list(place.get("linked_cards", [])),
                field=field.get("field", ""),
                expansion=exp or "",
            )
    return world


def location_type(world: dict[str, WorldLocation], location: str) -> str:
    """Тип локации: 'city' | 'wild' | 'sea' | '' (если неизвестна)."""
    place = world.get(location)
    return place.type if place else ""


def named_cities(world: dict[str, WorldLocation]) -> list[str]:
    """Id «именных» городских локаций поля (1231 «Знамения Каркозы»).

    Именные города — локации с типом «город» и собственным именем
    (`kind == "city"`, `type == "city"`): Аркхэм, Лондон, Токио, …
    Нумерованные клетки (`kind == "space"`) не входят: у них нет имени
    («Клетка 6»). Возвращает отсортированный список id локаций.
    """
    return sorted(
        location_id for location_id, place in world.items()
        if place.kind == "city" and place.type == "city")


def location_decks(
    world: dict[str, WorldLocation], location: str
) -> list[str]:
    """Базовые колоды контактов локации (пусто, если локация неизвестна)."""
    place = world.get(location)
    return list(place.decks) if place else []


@lru_cache(maxsize=1)
def _name_to_id() -> dict[str, str]:
    """Глобальный справочник имя локации → id из data/world.json."""
    mapping: dict[str, str] = {}
    for field in _load_raw():
        for place in field.get("places", []):
            name, location_id = place.get("name"), place.get("id")
            if name and location_id:
                mapping[name] = location_id
    return mapping


def known_location_id(name: str) -> str:
    """id локации по имени из world.json (независимо от дополнений).

    Нужен, когда локации нет в `GameState.world` (например, «Зачарованный
    лес» в тесте без карты мира). Неизвестное имя возвращается как есть.
    """
    return _name_to_id().get(name, name)
