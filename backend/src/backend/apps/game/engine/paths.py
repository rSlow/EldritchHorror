"""Граф путей между локациями (соседство).

Источник данных — `backend/data/paths.json`: список рёбер
    {"a": "<id локации>", "b": "<id локации>", "type": "train|ship|path|local"}

Типы путей (по правилам, глоссарий «Пути»):
- train — поезд (перемещение по билету на поезд);
- ship  — корабль (по билету на корабль);
- path  — тропа (перемещение без билета);
- local — местный путь (перемещение без действия, раз в раунд).

Две локации соседние, если связаны одним путём (любого типа).
Модуль только читает снапшот; он не трогает Game.state.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

# backend/data/paths.json — относительно корня backend/
# (этот файл: backend/src/backend/apps/game/paths.py)
PATHS_PATH = Path(__file__).resolve().parents[5] / "data" / "paths.json"

# Типы путей
PATH_TRAIN = "train"
PATH_SHIP = "ship"
PATH_PATH = "path"
PATH_LOCAL = "local"
PATH_TYPES = (PATH_TRAIN, PATH_SHIP, PATH_PATH, PATH_LOCAL)


class PathsError(Exception):
    """Ошибка загрузки графа путей."""


@lru_cache(maxsize=1)
def _load_raw() -> tuple[dict[str, Any], ...]:
    """Читает paths.json один раз (кэш). Возвращает кортеж рёбер."""
    if not PATHS_PATH.exists():
        raise PathsError(f"Не найден файл путей: {PATHS_PATH}")
    data = json.loads(PATHS_PATH.read_text(encoding="utf-8"))
    return tuple(data)


def build_graph() -> dict[str, list[dict[str, str]]]:
    """Строит граф смежности: id локации -> [{to, type}, ...].

    Рёбра двунаправленные (путь соединяет две локации).
    """
    graph: dict[str, list[dict[str, str]]] = {}
    for edge in _load_raw():
        a = edge.get("a")
        b = edge.get("b")
        t = edge.get("type", PATH_PATH)
        if not a or not b:
            continue
        graph.setdefault(a, []).append({"to": b, "type": t})
        graph.setdefault(b, []).append({"to": a, "type": t})
    return graph


def neighbors(location_id: str) -> list[dict[str, str]]:
    """Соседние локации: [{to, type}, ...] (пусто, если нет)."""
    return list(build_graph().get(location_id, []))


def path_type(a: str, b: str) -> str | None:
    """Тип пути между двумя локациями (None, если не соседние)."""
    for edge in build_graph().get(a, []):
        if edge["to"] == b:
            return edge["type"]
    return None


def are_neighbors(a: str, b: str) -> bool:
    """Соседние ли локации (связаны одним путём любого типа)."""
    return path_type(a, b) is not None


def local_neighbors(location_id: str) -> list[str]:
    """Локации, связанные местным путём (перемещение без действия)."""
    return [e["to"] for e in neighbors(location_id) if e["type"] == PATH_LOCAL]


def shortest_path(a: str, b: str) -> list[str] | None:
    """Кратчайший путь между локациями (BFS по графу), включая обе.

    Нужен для эффектов вида «передвиньте на N локаций в сторону …»:
    берём маршрут `a → b` и идём по нему на нужное число шагов.

    Параметры:
        a — стартовая локация (id);
        b — целевая локация (id).

    Возвращает список id от `a` до `b` (для `a == b` — `[a]`) или
    None, если пути нет / локации нет в графе.
    """
    if a == b:
        return [a]
    graph = build_graph()
    prev: dict[str, str] = {}
    visited = {a}
    queue = [a]
    while queue:
        loc = queue.pop(0)
        for edge in graph.get(loc, []):
            nxt = edge["to"]
            if nxt in visited:
                continue
            visited.add(nxt)
            prev[nxt] = loc
            if nxt == b:
                path = [b]
                while path[-1] != a:
                    path.append(prev[path[-1]])
                path.reverse()
                return path
            queue.append(nxt)
    return None
