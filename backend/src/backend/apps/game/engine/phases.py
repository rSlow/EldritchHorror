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

from apps.game.models import Game, Player
from apps.game.engine.state_models import Phase, TurnState

# Фазы раунда в порядке прохождения (значения — строки из enum `Phase`)
PHASE_ACTION = Phase.ACTION.value
PHASE_ENCOUNTER = Phase.ENCOUNTER.value
PHASE_MYTHOS = Phase.MYTHOS.value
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


def get_turn_state(game: Game) -> TurnState:
    """Возвращает блок state["turn"] как модель (дефолт, если нет)."""
    state = game.state or {}
    raw = state.get("turn")
    if not raw:
        return TurnState(phase=PHASE_ACTION)
    return TurnState.model_validate(raw)


def _save_turn_state(game: Game, turn: TurnState) -> None:
    """Записывает блок turn обратно в game.state (без сохранения в БД)."""
    state = dict(game.state or {})
    state["turn"] = turn.model_dump()
    game.state = state


def init_turn(game: Game) -> TurnState:
    """Инициализирует прогресс хода в начале партии.

    Первая фаза — действия, активный — ведущий.
    """
    order = turn_order(game)
    first_id = order[0].id if order else None
    turn = TurnState(phase=PHASE_ACTION, active_player_id=first_id)
    _save_turn_state(game, turn)
    game.current_phase = PHASE_ACTION
    return turn


# ---------------------------------------------------------------------------
# Действия в фазе действий
# ---------------------------------------------------------------------------


def grant_action(
    game: Game,
    player_id: int,
    *,
    count: int = 1,
    action: str | None = None,
    skill: str | None = None,
    modifier: int | None = None,
) -> TurnState:
    """Выдать сыщику дополнительное действие (немедленно, вне очереди).

    Например, действие Чарли Кейна или Дженни Барнс. Кредит хранится в
    `turn.granted_actions[player_id]` (список `GrantedAction`);
    `register_action` разрешает такое действие (в т.ч. не активному
    сыщику). `action` — ограничение вида действия; `skill`/`modifier` —
    временный модификатор навыка на время этого действия.
    """
    from apps.game.engine.state import load_game_state
    from apps.game.engine.state_models import GrantedAction

    if int(player_id) not in load_game_state(game).investigators:
        raise PhaseError("Сыщик не найден в партии")
    turn = get_turn_state(game)
    if turn.phase != PHASE_ACTION:
        raise PhaseError("Дополнительное действие доступно только в фазе действий")
    pid = int(player_id)
    entry = GrantedAction(
        count=max(1, int(count)), action=action, skill=skill,
        modifier=modifier)
    turn.granted_actions.setdefault(pid, []).append(entry)
    _save_turn_state(game, turn)
    return turn


def peek_granted_action(
    game: Game, player_id: int, action: str
) -> "GrantedAction | None":
    """Первый подходящий кредит доп. действия (без расхода)."""
    turn = get_turn_state(game)
    for entry in turn.granted_actions.get(int(player_id), []):
        if entry.action is None or entry.action == action:
            return entry
    return None


def _consume_granted(turn: TurnState, player_id: int, action: str) -> bool:
    """Расходует подходящий кредит доп. действия. True — был и потрачен."""
    entries = turn.granted_actions.get(int(player_id))
    if not entries:
        return False
    for i, entry in enumerate(entries):
        if entry.action is not None and entry.action != action:
            continue
        if entry.count > 1:
            entry.count -= 1
        else:
            entries.pop(i)
        if not entries:
            turn.granted_actions.pop(int(player_id), None)
        return True
    return False


def validate_action(game: Game, player_id: int, action: str) -> None:
    """Проверяет допустимость действия БЕЗ регистрации (для pre-flight).

    Те же условия, что в `register_action`: фаза действий, кредит доп.
    действия или ход активного игрока, действие ещё не выполнялось, лимит
    двух действий. Нужно, чтобы не задавать вопросы игроку о «можете»
    для заведомо невозможного действия.
    """
    turn = get_turn_state(game)
    if turn.phase != PHASE_ACTION:
        raise PhaseError("Сейчас не фаза действий")
    for entry in turn.granted_actions.get(int(player_id), []):
        if entry.action is None or entry.action == action:
            return
    if turn.active_player_id != player_id:
        raise PhaseError("Сейчас не ваш ход")
    if action in turn.actions_done:
        raise PhaseError("Это действие уже выполнено в этом раунде")
    if len(turn.actions_done) >= MAX_ACTIONS_PER_TURN:
        raise PhaseError("За ход можно выполнить не больше двух действий")


def register_action(game: Game, player_id: int, action: str) -> TurnState:
    """Регистрирует выполненное действие активного игрока.

    Правила:
    - ход только активного игрока;
    - одно и то же действие нельзя дважды за раунд;
    - не больше двух действий за ход;
    - выданное дополнительное действие (`granted_actions`, Чарли Кейн /
      Дженни Барнс) позволяет сыщику выполнить действие вне очереди (или
      сверх лимита), не меняя активного игрока. Сначала расходуется
      подходящий кредит (с учётом ограничения `action`).

    Возвращает обновлённый turn. НЕ переключает ход — это делает
    advance_turn (после 2 действий или явного «пас»).
    """
    turn = get_turn_state(game)
    if turn.phase != PHASE_ACTION:
        raise PhaseError("Сейчас не фаза действий")
    if _consume_granted(turn, player_id, action):
        _save_turn_state(game, turn)
        return turn
    if turn.active_player_id != player_id:
        raise PhaseError("Сейчас не ваш ход")

    if action in turn.actions_done:
        raise PhaseError("Это действие уже выполнено в этом раунде")
    if len(turn.actions_done) >= MAX_ACTIONS_PER_TURN:
        raise PhaseError("За ход можно выполнить не больше двух действий")

    turn.actions_done.append(action)
    _save_turn_state(game, turn)
    return turn


def actions_left(game: Game) -> int:
    """Сколько действий осталось у активного игрока (0..2)."""
    turn = get_turn_state(game)
    return max(0, MAX_ACTIONS_PER_TURN - len(turn.actions_done))


# ---------------------------------------------------------------------------
# Переходы
# ---------------------------------------------------------------------------


def advance_turn(game: Game) -> TurnState:
    """Завершает ход активного игрока и передаёт следующему.

    Если все игроки прошли — переходит к следующей фазе.
    Возвращает обновлённый turn.
    """
    turn = get_turn_state(game)
    active = turn.active_player_id
    if active is None:
        raise PhaseError("Нет активного игрока")

    if active not in turn.passed:
        turn.passed.append(active)
    turn.actions_done = []
    # Выданные дополнительные действия не переживают конец хода
    turn.granted_actions = {}

    order = turn_order(game)
    all_ids = [p.id for p in order]
    remaining = [pid for pid in all_ids if pid not in turn.passed]

    if not remaining:
        # Все прошли — следующая фаза
        return advance_phase(game)

    # Следующий непрошедший по порядку после текущего
    nxt = _next_unpassed(order, active, turn.passed)
    turn.active_player_id = nxt.id if nxt else remaining[0]
    _save_turn_state(game, turn)
    return turn


def advance_phase(game: Game) -> TurnState:
    """Переходит к следующей фазе (или к новому раунду после Мифа)."""
    turn = get_turn_state(game)
    current = turn.phase or PHASE_ACTION
    idx = PHASE_ORDER.index(current) if current in PHASE_ORDER else 0

    if idx + 1 < len(PHASE_ORDER):
        new_phase = PHASE_ORDER[idx + 1]
        turn.phase = new_phase
        turn.passed = []
        turn.actions_done = []
        turn.granted_actions = {}
        order = turn_order(game)
        turn.active_player_id = order[0].id if order else None
        _save_turn_state(game, turn)
        game.current_phase = new_phase
        if new_phase == PHASE_ENCOUNTER:
            _clear_encounter_locks(game)
        return turn

    # После Мифа — новый раунд: сначала триггеры конца фазы Мифа
    # (Сизигия: «Если в конце фазы Мифа разгаданы 2 тайны или на красном
    # делении круга знамений 3 жетона Древних, переверните этот лист»).
    from apps.game.engine import effect_hooks

    effect_hooks.apply_mythos_end(game)
    return next_round(game)


def _clear_encounter_locks(game: Game) -> None:
    """Снимает запрет контактов (`encounters_locked`) у всех сыщиков."""
    from apps.game.engine.state import load_game_state, save_game_state

    state = load_game_state(game)
    changed = False
    for inv in state.investigators.values():
        if inv.encounters_locked:
            inv.encounters_locked = False
            changed = True
    if changed:
        save_game_state(game, state)


def _reset_round_flags(game: Game) -> None:
    """Сбрасывает флаги, действующие «раз в раунд».

    - local_actions_used (у сыщиков) — местные действия локаций;
    - local_paths_used (у сыщиков) — перемещение по местному пути;
    - encounters_locked (у сыщиков) — запрет контактов в фазе контактов;
    - special_actions_used (глобально) — особые действия компонентов
      (ограничение «раз в раунд на компонент», а не на сыщика);
    - activated_cards (глобально) — активные способности имущества
      (`trigger="on_activate"`), использованные в этом раунде;
    - passive_uses (глобально) — использованные пассивки «раз в раунд»
      (ключи `<player_id>:<op>`).

    Работает через модели (`GameState`/`InvestigatorState`), а не через
    сырой dict state — чтобы не было рассинхрона форматов.
    """
    from apps.game.engine.state import load_game_state, save_game_state

    state = load_game_state(game)
    for inv in state.investigators.values():
        inv.local_actions_used = []
        inv.local_paths_used = False
        inv.encounters_locked = False
    state.special_actions_used = []
    state.activated_cards = []
    state.passive_uses = []
    if state.turn is not None:
        state.turn.granted_actions = {}
    save_game_state(game, state)


def next_round(game: Game) -> TurnState:
    """Начинает новый раунд: round += 1, фаза действий, активный — ведущий.

    Также сбрасывает у всех сыщиков отметки об использованных местных
    действиях (ограничение «раз в раунд» на сыщика).
    """
    game.current_round = (game.current_round or 0) + 1
    _reset_round_flags(game)
    order = turn_order(game)
    turn = TurnState(
        phase=PHASE_ACTION,
        active_player_id=order[0].id if order else None,
    )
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
