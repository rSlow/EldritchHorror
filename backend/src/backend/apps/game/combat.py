"""Бой с монстрами (фаза контактов).

Логика боя над УЖЕ структурированным монстром из Game.state["monsters"].
Откуда берутся характеристики (ужас/ущерб/стойкость) — вопрос наполнения
данных (Этап B); здесь — чистая механика боя.

Структура монстра (state["monsters"][i]):
    {
        "token_id": 7,
        "name": "Глубоководный",
        "location": "Иннсмут",
        "toughness": 2,          # стойкость
        "current_health": 0,     # накопленные раны
        "horror": {"skill": "Воля", "modifier": 0, "amount": 2} | None,
        "damage": {"skill": "Сила", "modifier": 0, "amount": 2} | None,
        "epic": false,           # эпический монстр
        "is_cultist": false,     # культист (тип монстра)
        "abilities": []
    }

Правила боя:
- Сначала все ОБЫЧНЫЕ монстры в локации, затем все ЭПИЧЕСКИЕ.
- Проверка ужаса (horror.skill): недостача успехов → потеря рассудка.
- Проверка ущерба (damage.skill): недостача → потеря здоровья;
  каждый успех → рана монстру.
- Раны монстра >= toughness → монстр побеждён.
- Эпического нельзя убрать эффектом «сбросить/заменить», но урон
  (уменьшение здоровья) работает.
- Культист — отдельный тип; особые правила (если есть) приходят из
  листа Древнего (Этап B), не хардкодятся здесь.
"""

from __future__ import annotations

from typing import Any

from apps.game.dice import roll_check
from apps.game.models import Game
from apps.game.state import effective_skill, get_investigator_state


class CombatError(Exception):
    """Ошибка боя (преобразуется в HTTP 400)."""


# ---------------------------------------------------------------------------
# Хелперы
# ---------------------------------------------------------------------------


def _inv(game: Game, player_id: int) -> dict[str, Any]:
    inv = get_investigator_state(game, player_id)
    if inv is None:
        raise CombatError("Сыщик не найден в партии")
    if inv.get("defeated"):
        raise CombatError("Сыщик выбыл из игры")
    return inv


def _save_inv(game: Game, player_id: int, inv: dict[str, Any]) -> None:
    state = dict(game.state or {})
    investigators = dict(state.get("investigators", {}))
    investigators[str(player_id)] = inv
    state["investigators"] = investigators
    game.state = state


def _monsters(game: Game) -> list[dict[str, Any]]:
    return list((game.state or {}).get("monsters", []))


def _save_monsters(game: Game, monsters: list[dict[str, Any]]) -> None:
    state = dict(game.state or {})
    state["monsters"] = monsters
    game.state = state


def monsters_in_location(game: Game, location: str) -> list[dict[str, Any]]:
    """Монстры в локации в порядке боя: сначала обычные, затем эпические."""
    here = [m for m in _monsters(game) if m.get("location") == location]
    normal = [m for m in here if not m.get("epic")]
    epic = [m for m in here if m.get("epic")]
    return normal + epic


def _find_monster(game: Game, token_id: int) -> dict[str, Any]:
    for m in _monsters(game):
        if m.get("token_id") == token_id:
            return m
    raise CombatError("Монстр не найден")


# ---------------------------------------------------------------------------
# Бой с одним монстром
# ---------------------------------------------------------------------------


def fight_monster(
    game: Game,
    player_id: int,
    token_id: int,
    *,
    rng=None,
) -> dict[str, Any]:
    """Проводит бой сыщика с одним монстром.

    Порядок:
    1. Проверка ужаса (если задана): недостача → потеря рассудка.
    2. Проверка ущерба (если задана): недостача → потеря здоровья;
       каждый успех → рана монстру.
    3. Раны >= toughness → монстр побеждён (убирается с поля).

    Возвращает подробный результат боя.
    """
    inv = _inv(game, player_id)
    monster = _find_monster(game, token_id)

    if monster.get("location") != inv.get("location"):
        raise CombatError("Монстр не в вашей локации")

    result: dict[str, Any] = {
        "token_id": token_id,
        "monster": monster.get("name"),
        "horror": None,
        "damage": None,
        "monster_defeated": False,
        "investigator_defeated": False,
    }

    # 1. Проверка ужаса
    horror = monster.get("horror")
    if horror:
        check = roll_check(
            effective_skill(inv, horror["skill"]),
            modifier=int(horror.get("modifier", 0) or 0),
            skill=horror["skill"],
            rng=rng,
        )
        loss = check.shortfall(int(horror.get("amount", 0) or 0))
        if loss:
            inv["sanity"] = max(0, inv["sanity"] - loss)
        result["horror"] = {
            "skill": horror["skill"],
            "successes": check.successes,
            "sanity_lost": loss,
        }
        if inv["sanity"] <= 0:
            inv["defeated"] = True
            result["investigator_defeated"] = True
            _save_inv(game, player_id, inv)
            return result

    # 2. Проверка ущерба
    damage = monster.get("damage")
    if damage:
        check = roll_check(
            effective_skill(inv, damage["skill"]),
            modifier=int(damage.get("modifier", 0) or 0),
            skill=damage["skill"],
            rng=rng,
        )
        loss = check.shortfall(int(damage.get("amount", 0) or 0))
        if loss:
            inv["health"] = max(0, inv["health"] - loss)
        # Каждый успех — рана монстру
        monster["current_health"] = int(monster.get("current_health", 0) or 0) + check.successes
        result["damage"] = {
            "skill": damage["skill"],
            "successes": check.successes,
            "health_lost": loss,
            "wounds_dealt": check.successes,
        }

        if inv["health"] <= 0:
            inv["defeated"] = True
            result["investigator_defeated"] = True

    # 3. Победа над монстром
    if int(monster.get("current_health", 0) or 0) >= int(monster.get("toughness", 0) or 0):
        result["monster_defeated"] = True
        _remove_monster(game, token_id)
    else:
        _update_monster(game, monster)

    _save_inv(game, player_id, inv)
    return result


def _update_monster(game: Game, monster: dict[str, Any]) -> None:
    monsters = _monsters(game)
    for i, m in enumerate(monsters):
        if m.get("token_id") == monster.get("token_id"):
            monsters[i] = monster
            break
    _save_monsters(game, monsters)


def _remove_monster(game: Game, token_id: int) -> None:
    monsters = [m for m in _monsters(game) if m.get("token_id") != token_id]
    _save_monsters(game, monsters)


# ---------------------------------------------------------------------------
# Удаление монстра эффектом (с учётом эпических)
# ---------------------------------------------------------------------------


def remove_monster_by_effect(game: Game, token_id: int) -> dict[str, Any]:
    """Убирает монстра с поля эффектом («сбросьте/замените монстра»).

    Эпического монстра так убрать НЕЛЬЗЯ (только уроном). Урон
    (уменьшение здоровья) — отдельная механика, работает и для эпических.
    """
    monster = _find_monster(game, token_id)
    if monster.get("epic"):
        raise CombatError("Эпического монстра нельзя убрать эффектом (только уроном)")
    _remove_monster(game, token_id)
    return {"token_id": token_id, "removed": True}


def damage_monster(game: Game, token_id: int, amount: int) -> dict[str, Any]:
    """Наносит монстру урон (уменьшение здоровья). Работает и для эпических."""
    if amount <= 0:
        raise CombatError("Урон должен быть положительным")
    monster = _find_monster(game, token_id)
    monster["current_health"] = int(monster.get("current_health", 0) or 0) + amount
    defeated = monster["current_health"] >= int(monster.get("toughness", 0) or 0)
    if defeated:
        _remove_monster(game, token_id)
    else:
        _update_monster(game, monster)
    return {"token_id": token_id, "damage": amount, "defeated": defeated}
