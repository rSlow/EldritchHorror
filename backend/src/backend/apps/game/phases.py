"""Машина фаз и ходов.

Отвечает за прогресс раунда: какая фаза идёт, чей ход, кто уже прошёл,
переходы между ходами/фазами/раундами, порядок хода от ведущего и
передачу жетона ведущего.

Порядок ходов берётся из существующей модели:
- `Player.seat_order` — рассадка (фиксируется при старте);
- `Game.lead_investigator` — текущий ведущий (жетон).

Прогресс хранится в `Game.state["turn"]`:
    {
        "phase": "action" | "encounter" | "mythos",
        "active_player_id": int | None,
        "actions_done": [str, ...],   # действия активного в фазе действий
        "passed": [player_id, ...]    # кто завершил ход в текущей фазе
    }

Модуль не делает broadcast и не пишет в БД сам — это делают сервисы
(services.py), оборачивая вызовы в транзакцию.
"""

from __future__ import annotations

from typing import Any

from apps.game.models import Game, Player

# Фазы раунда в порядке прохождения
PHASE_ACTION = "action"
PHASE_ENCOUNTER = "encounter"
PHASE_MYTHOS = "mythos"
PHASE_ORDER = (PHASE_ACTION, PHASE_ENCOUNTER, PHASE_MYTHOS)

# Максимум действий за ход в фазе действий
MAX_ACTIONS_PER_TURN = 2


class PhaseError(Exception):
    """Ошибка перехода фаз/ходов (преобразуется в HTTP 400)."""


# ---------------------------------------------------------------------------
# Порядок хода
# ---------------------------------------------------------------------------


def turn_order(game: Game) -> list[Player]:
    """Игроки в порядке хода: от ведущего по seat_order по кругу.

    Если ведущий не задан — начинаем с первого по рассадке.
    """
    players = list(game.players.order_by("seat_order", "joined_at"))
    if not players:
        return []

    lead_id = game.lead_investigator_id
    start = 0
    if lead_id is not None:
        for i, p in enumerate(players):
            if p.id == lead_id:
                start = i
                break

    return players[start:] + players[:start]


def next_player(game: Game, current_id: int) -> Player | None:
    """Следующий по порядку хода игрок после current_id (по кругу)."""
    order = turn_order(game)
    if not order:
        return None
    ids = [p.id for p in order]
    if current_id not in ids:
        return order[0]
    idx = ids.index(current_id)
    return order[(idx + 1) % len(order)]


def _next_unpassed(
    order: list[Player], current_id: int, passed: list[int]
) -> Player | None:
    """Следующий по кругу игрок, который ещё не прошёл."""
    ids = [p.id for p in order]
    start = ids.index(current_id) if current_id in ids else 0
    n = len(order)
    for step in range(1, n + 1):
        cand = order[(start + step) % n]
        if cand.id not in passed:
            return cand
    return None


# ---------------------------------------------------------------------------
# Состояние хода
# ---------------------------------------------------------------------------


def get_turn_state(game: Game) -> dict[str, Any]:
    """Возвращает блок state["turn"] (создаёт дефолт, если нет)."""
    state = game.state or {}
    turn = state.get("turn")
    if not turn:
        turn = {
            "phase": PHASE_ACTION,
            "active_player_id": None,
            "actions_done": [],
            "passed": [],
        }
    return turn


def _save_turn_state(game: Game, turn: dict[str, Any]) -> None:
    """Записывает блок turn обратно в game.state (без сохранения в БД)."""
    state = dict(game.state or {})
    state["turn"] = turn
    game.state = state


def init_turn(game: Game) -> dict[str, Any]:
    """Инициализирует прогресс хода в начале партии.

    Первая фаза — действия, активный — ведущий.
    """
    order = turn_order(game)
    first_id = order[0].id if order else None
    turn = {
        "phase": PHASE_ACTION,
        "active_player_id": first_id,
        "actions_done": [],
        "passed": [],
    }
    _save_turn_state(game, turn)
    game.current_phase = PHASE_ACTION
    return turn


# ---------------------------------------------------------------------------
# Действия в фазе действий
# ---------------------------------------------------------------------------


def register_action(game: Game, player_id: int, action: str) -> dict[str, Any]:
    """Регистрирует выполненное действие активного игрока.

    Правила:
    - ход только активного игрока;
    - одно и то же действие нельзя дважды за раунд;
    - не больше двух действий за ход.

    Возвращает обновлённый turn. НЕ переключает ход — это делает
    advance_turn (после 2 действий или явного «пас»).
    """
    turn = get_turn_state(game)
    if turn["phase"] != PHASE_ACTION:
        raise PhaseError("Сейчас не фаза действий")
    if turn["active_player_id"] != player_id:
        raise PhaseError("Сейчас не ваш ход")

    done = list(turn.get("actions_done", []))
    if action in done:
        raise PhaseError("Это действие уже выполнено в этом раунде")
    if len(done) >= MAX_ACTIONS_PER_TURN:
        raise PhaseError("За ход можно выполнить не больше двух действий")

    done.append(action)
    turn["actions_done"] = done
    _save_turn_state(game, turn)
    return turn


def actions_left(game: Game) -> int:
    """Сколько действий осталось у активного игрока (0..2)."""
    turn = get_turn_state(game)
    return max(0, MAX_ACTIONS_PER_TURN - len(turn.get("actions_done", [])))


# ---------------------------------------------------------------------------
# Переходы
# ---------------------------------------------------------------------------


def advance_turn(game: Game) -> dict[str, Any]:
    """Завершает ход активного игрока и передаёт следующему.

    Если все игроки прошли — переходит к следующей фазе.
    Возвращает обновлённый turn.
    """
    turn = get_turn_state(game)
    active = turn.get("active_player_id")
    if active is None:
        raise PhaseError("Нет активного игрока")

    passed = list(turn.get("passed", []))
    if active not in passed:
        passed.append(active)
    turn["passed"] = passed
    turn["actions_done"] = []

    order = turn_order(game)
    all_ids = [p.id for p in order]
    remaining = [pid for pid in all_ids if pid not in passed]

    if not remaining:
        # Все прошли — следующая фаза
        return advance_phase(game)

    # Следующий непрошедший по порядку после текущего
    nxt = _next_unpassed(order, active, passed)
    turn["active_player_id"] = nxt.id if nxt else remaining[0]
    _save_turn_state(game, turn)
    return turn


def advance_phase(game: Game) -> dict[str, Any]:
    """Переходит к следующей фазе (или к новому раунду после Мифа)."""
    turn = get_turn_state(game)
    current = turn.get("phase", PHASE_ACTION)
    idx = PHASE_ORDER.index(current) if current in PHASE_ORDER else 0

    if idx + 1 < len(PHASE_ORDER):
        new_phase = PHASE_ORDER[idx + 1]
        turn["phase"] = new_phase
        turn["passed"] = []
        turn["actions_done"] = []
        order = turn_order(game)
        turn["active_player_id"] = order[0].id if order else None
        _save_turn_state(game, turn)
        game.current_phase = new_phase
        return turn

    # После Мифа — новый раунд
    return next_round(game)


def _reset_round_flags(game: Game) -> None:
    """Сбрасывает флаги, действующие «раз в раунд».

    - local_actions_used (у сыщиков) — местные действия локаций;
    - local_paths_used (у сыщиков) — перемещение по местному пути;
    - special_actions_used (глобально) — особые действия компонентов
      (ограничение «раз в раунд на компонент», а не на сыщика).
    """
    state = dict(game.state or {})
    investigators = state.get("investigators", {})
    for inv in investigators.values():
        inv["local_actions_used"] = []
        inv["local_paths_used"] = False
    state["investigators"] = investigators
    state["special_actions_used"] = []
    game.state = state


def next_round(game: Game) -> dict[str, Any]:
    """Начинает новый раунд: round += 1, фаза действий, активный — ведущий.

    Также сбрасывает у всех сыщиков отметки об использованных местных
    действиях (ограничение «раз в раунд» на сыщика).
    """
    game.current_round = (game.current_round or 0) + 1
    _reset_round_flags(game)
    order = turn_order(game)
    turn = {
        "phase": PHASE_ACTION,
        "active_player_id": order[0].id if order else None,
        "actions_done": [],
        "passed": [],
    }
    _save_turn_state(game, turn)
    game.current_phase = PHASE_ACTION
    return turn


# ---------------------------------------------------------------------------
# Жетон ведущего
# ---------------------------------------------------------------------------


def transfer_lead(game: Game, to_player_id: int) -> None:
    """Передаёт жетон ведущего другому игроку (в конце фазы Мифа).

    Меняет game.lead_investigator (в памяти; сохранение — в сервисе).
    """
    player = game.players.filter(id=to_player_id).first()
    if not player:
        raise PhaseError("Игрок не найден в этой партии")
    game.lead_investigator = player
