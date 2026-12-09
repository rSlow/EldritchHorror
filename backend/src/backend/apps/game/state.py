"""Структура игрового состояния партии.

Полное состояние хранится в Game.state (JSON). Здесь описано, как оно
устроено, и хелперы для инициализации/чтения/изменения.

Почему JSON, а не отдельные таблицы:
- состояние сложное и динамическое (колоды, инвентарь, эффекты);
- его нужно целиком сохранять/восстанавливать при паузе;
- структура будет меняться по мере разработки — JSON гибче.

Структура Game.state:
{
    "mythos_deck": [...],        # собранная колода мифов
    "mythos_index": 0,           # текущая позиция в колоде
    "investigators": {           # состояние сыщиков по player_id
        "<player_id>": {
            "card_id": 1,                 # id листа сыщика
            "name": "Акачи Оньеле",
            "location": "Южная Африка",   # текущая локация
            "health": 5,                  # текущее здоровье
            "max_health": 5,              # максимум здоровья
            "sanity": 7,                  # текущий рассудок
            "max_sanity": 7,              # максимум рассудка
            "skills": {                   # базовые навыки
                "Знания": 3, "Общение": 2, "Внимание": 2,
                "Сила": 2, "Воля": 4
            },
            "skill_modifiers": {          # жетоны улучшений/ухудшений
                "Знания": 0, ...
            },
            "inventory": {                # инвентарь
                "assets": [],             # активы (обычные/уникальные)
                "spells": [],             # заклинания (чары/ритуалы/ауры)
                "artifacts": [],          # артефакты
                "conditions": [],         # состояния
                "tickets": [],            # билеты (до 2)
                "clues": 0,               # улики (счётчик)
                "focus": 0,               # собранность (жетоны)
                "resources": 0            # ресурсы
            },
            "defeated": false,            # выбыл (смерть/безумие)
            "delayed": false              # задержан (пропускает ход)
        }
    },
    "doom": 15,                  # трек безысходности
    "rumors": [],                # активные слухи
    "gates": [],                 # открытые врата
    "monsters": [],              # монстры на поле
    "clues_on_board": [],        # улики на поле
    "expedition": {...}          # текущая экспедиция
}
"""

from __future__ import annotations

from typing import Any

from apps.game.models import Card, Game, Player

# Базовые навыки сыщика (порядок важен для UI)
SKILL_NAMES = ("Знания", "Общение", "Внимание", "Сила", "Воля")


def init_investigator_state(player: Player) -> dict[str, Any]:
    """Создаёт начальное состояние сыщика из листа сыщика.

    Берёт данные из Card.investigator (health, sanity, skills, start_location)
    и формирует структуру для Game.state["investigators"][player_id].
    """
    card: Card = player.investigator
    inv_data = (card.data or {}).get("investigator", {}) if card else {}

    health = int(inv_data.get("health", 0) or 0)
    sanity = int(inv_data.get("sanity", 0) or 0)
    skills = dict(inv_data.get("skills", {}) or {})

    # Стартовая локация: "Южная Африка (локация 15)" -> "Южная Африка"
    start_location = inv_data.get("start_location", "") or ""
    location = _clean_location(start_location)

    return {
        "card_id": card.id if card else None,
        "name": card.name if card else "",
        "location": location,
        "health": health,
        "max_health": health,
        "sanity": sanity,
        "max_sanity": sanity,
        "skills": {name: int(skills.get(name, 0) or 0) for name in SKILL_NAMES},
        "skill_modifiers": {name: 0 for name in SKILL_NAMES},
        "inventory": {
            "assets": [],
            "spells": [],
            "artifacts": [],
            "conditions": [],
            "tickets": [],
            "clues": 0,
            "focus": 0,
            "resources": 0,
        },
        "defeated": False,
        "delayed": False,
        # Локации, чьё местное действие сыщик уже использовал в этом
        # раунде (сбрасывается в начале раунда). Ограничение — на сыщика.
        "local_actions_used": [],
    }


def _clean_location(raw: str) -> str:
    """'Южная Африка (локация 15)' -> 'Южная Африка'."""
    if not raw:
        return ""
    # Отрезаем хвост в скобках
    idx = raw.find("(")
    if idx > 0:
        return raw[:idx].strip()
    return raw.strip()


def build_initial_state(game: Game, mythos_deck: list[dict[str, Any]]) -> dict[str, Any]:
    """Собирает начальное Game.state при старте партии.

    Включает колоду мифов, состояние всех сыщиков, безысходность и т.п.
    """
    investigators: dict[str, Any] = {}
    for player in game.players.select_related("investigator").all():
        investigators[str(player.id)] = init_investigator_state(player)

    # Безысходность (doom) — из листа Древнего
    doom = 0
    if game.ancient:
        doom = int((game.ancient.data or {}).get("ancient", {}).get("doom", 0) or 0)

    return {
        "mythos_deck": mythos_deck,
        "mythos_index": 0,
        "investigators": investigators,
        "doom": doom,
        "rumors": [],
        "gates": [],
        "monsters": [],
        "clues_on_board": [],
        "expedition": {},
    }


def get_investigator_state(game: Game, player_id: int) -> dict[str, Any] | None:
    """Возвращает состояние сыщика по player_id из Game.state."""
    return (game.state or {}).get("investigators", {}).get(str(player_id))


def effective_skill(inv_state: dict[str, Any], skill: str) -> int:
    """Итоговое значение навыка с учётом жетонов улучшений/ухудшений."""
    base = int(inv_state.get("skills", {}).get(skill, 0) or 0)
    mod = int(inv_state.get("skill_modifiers", {}).get(skill, 0) or 0)
    return base + mod
