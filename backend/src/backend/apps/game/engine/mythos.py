"""Фаза Мифа: розыгрыш карты Мифа слева направо.

Ведущий тянет верхнюю карту Мифа и разыгрывает её по разделам
(слева направо на карте):

1. **Знамение** — сдвиг жетона знамений; за каждые открытые врата с тем
   же знаком +1 безысходность.
2. **Расплата** — срабатывает всё с красным значком (монстры, Древний,
   слухи, состояния). Реализуется через эффекты карт (on_mythos) и
   способности Древнего; здесь — только точка вызова.
3. **Врата** — открыть новые врата (сколько указано на памятке); с
   каждыми приходит монстр. Если стопка и сброс врат пусты — +1 doom.
4. **Наплыв монстров** — к вратам со знаком текущего знамения приходят
   монстры.
5. **Улики** — выложить новые улики.
6. **Текст** — Событие (разово, в сброс) / Слух / Процесс (остаётся).

Безысходность (doom):
- повышение → жетон к нулю; понижение → от нуля;
- достиг нуля → Древний пробуждается;
- после пробуждения doom не может снижаться.

Модуль чистый: меняет Game.state в памяти, без сохранения в БД и
broadcast (это делают сервисы).
"""

from __future__ import annotations

import random
from typing import Any

from apps.game.engine import effect_hooks
from apps.game.engine.effects import EffectContext
from apps.game.models import Card, Game
from apps.game.engine.state import load_game_state, save_game_state
from apps.game.engine.state_models import ClueOnBoard, GameState, Gate, Monster
from apps.game.engine.state_models import MythosCardRef, OngoingCard
from apps.game.engine.results import (
    CluesResult,
    DoomResult,
    GateResult,
    MythosCardInfo,
    OmenResult,
    ResolveMythosResult,
    SurgeResult,
)
from apps.game.engine.triggers import EffectTrigger

# Знаки (символы) круга знамений. Порядок — по часовой стрелке.
# Жетон знамений двигается по кругу; у врат тоже есть знак.
OMEN_SYMBOLS = ("зелёный", "жёлтый", "синий", "красный")

# Сколько врат открывается за карту Мифа (по памятке базовой игры).
GATES_PER_MYTHOS = 1
# Сколько улик выкладывается за карту Мифа.
CLUES_PER_MYTHOS = 1


class MythosError(Exception):
    """Ошибка фазы Мифа (преобразуется в HTTP 400)."""


# ---------------------------------------------------------------------------
# Доступ к состоянию
# ---------------------------------------------------------------------------


def _state(game: Game) -> GameState:
    """Состояние партии как модель GameState (единая точка чтения)."""
    return load_game_state(game)


def _save_state(game: Game, state: GameState) -> None:
    """Сохраняет GameState обратно в Game.state (единая точка записи)."""
    save_game_state(game, state)


def _load_monsters(state: GameState) -> list[Monster]:
    """Монстры из state (уже модели Monster)."""
    return list(state.monsters)


def _dump_monsters(monsters: list[Monster]) -> list[Monster]:
    """Монстры для записи в state (модели Monster)."""
    return list(monsters)


def _world(game: Game) -> dict[str, dict[str, Any]]:
    return (game.state or {}).get("world", {}) or {}


def _locations(game: Game) -> list[str]:
    """Все локации на поле (имена)."""
    return list(_world(game).keys())


# ---------------------------------------------------------------------------
# Безысходность (doom)
# ---------------------------------------------------------------------------


def is_awakened(game: Game) -> bool:
    """Пробудился ли Древний (doom дошёл до нуля)."""
    return bool((game.state or {}).get("ancient_awakened", False))


def modify_doom(game: Game, amount: int) -> DoomResult:
    """Меняет безысходность с учётом правил пробуждения.

    - Повышение: doom += amount (не выше стартового значения).
    - Понижение: doom -= amount, но не ниже 0; после пробуждения
      понижать нельзя.
    - Достиг нуля → Древний пробуждается (флаг ancient_awakened).

    Возвращает `DoomResult` (doom/awakened/delta).
    """
    state = _state(game)
    current = state.doom
    awakened = state.ancient_awakened

    if amount < 0 and awakened:
        # После пробуждения doom не может снижаться
        amount = 0

    new_doom = current + amount
    if new_doom < 0:
        new_doom = 0

    state.doom = new_doom
    if new_doom <= 0 and not awakened:
        state.ancient_awakened = True
        awakened = True
    _save_state(game, state)

    return DoomResult(doom=new_doom, awakened=awakened, delta=amount)


# ---------------------------------------------------------------------------
# Знамение
# ---------------------------------------------------------------------------


def omen_index(game: Game) -> int:
    """Текущая позиция жетона знамений (индекс в OMEN_SYMBOLS)."""
    return int((game.state or {}).get("omen", 0) or 0)


def omen_symbol(game: Game) -> str:
    """Текущий знак (символ) жетона знамений."""
    return OMEN_SYMBOLS[omen_index(game) % len(OMEN_SYMBOLS)]


def advance_omen(game: Game, steps: int = 1) -> OmenResult:
    """Сдвигает жетон знамений на steps делений по кругу.

    За каждые открытые врата с тем же знаком, что и НОВОЕ положение
    жетона, повышается безысходность на 1.

    Возвращает `OmenResult` (omen/symbol/doom/gates).
    """
    state = _state(game)
    idx = (state.omen + steps) % len(OMEN_SYMBOLS)
    state.omen = idx
    _save_state(game, state)

    symbol = OMEN_SYMBOLS[idx]
    matching = [g for g in state.gates if g.symbol == symbol]
    doom_result = DoomResult(doom=state.doom)
    if matching:
        doom_result = modify_doom(game, len(matching))

    return OmenResult(
        omen=idx,
        symbol=symbol,
        doom=doom_result.doom,
        gates=len(matching),
    )


# ---------------------------------------------------------------------------
# Врата
# ---------------------------------------------------------------------------


def _next_token_id(monsters: list[Monster]) -> int:
    return max([m.token_id for m in monsters], default=0) + 1


def open_gate(
    game: Game,
    location: str,
    *,
    symbol: str | None = None,
    rng: random.Random | None = None,
) -> GateResult:
    """Открывает врата в локации и выкладывает монстра.

    Если стопка и сброс врат пусты — вместо открытия +1 doom (по
    правилам). Здесь стопка врат не моделируется отдельно: считаем, что
    врата есть, пока не исчерпан пул (упрощение — открываем всегда, но
    проверяем флаг gates_exhausted в state).

    Возвращает `GateResult` (location_id/symbol/monster_token_id/doom).
    """
    state = _state(game)
    if state.gates_exhausted:
        res = modify_doom(game, 1)
        return GateResult(location_id=location, doom=res.doom)

    symbol = symbol or omen_symbol(game)
    state.gates.append(Gate(location_id=location, symbol=symbol))

    # С вратами приходит монстр
    monsters = _load_monsters(state)
    token_id = _next_token_id(monsters)
    monsters.append(_make_monster(game, token_id, location, rng=rng))
    state.monsters = _dump_monsters(monsters)
    _save_state(game, state)

    return GateResult(
        location_id=location,
        symbol=symbol,
        monster_token_id=token_id,
        doom=state.doom,
    )


def _draw_monster_card(
    game: Game, *, rng: random.Random | None = None
) -> Card | None:
    """Тянет верхнюю карту из колоды обычных монстров (state["monster_deck"]).

    При исчерпании колода перетасовывается. Возвращает Card или None,
    если колода пуста (нет карт монстров в партии).
    """
    rng = rng or random.Random()
    state = _state(game)
    deck = state.monster_deck
    cards = list(deck.cards)
    index = deck.index
    if not cards:
        return None
    if index >= len(cards):
        rng.shuffle(cards)
        index = 0
    card_id = cards[index]
    deck.cards = cards
    deck.index = index + 1
    _save_state(game, state)
    return Card.objects.filter(id=card_id).first()


def _make_monster(
    game: Game,
    token_id: int,
    location: str,
    *,
    rng: random.Random | None = None,
) -> Monster:
    """Создаёт монстра на поле, вытягивая карту из колоды обычных монстров.

    Берёт card_id, имя и стойкость (meta.Стойкость) из карты. Проверки
    ужаса/ущерба (horror/damage) в данных карт отсутствуют — они на
    жетонах монстров, поэтому здесь None (проверка не проходится).
    Если колода пуста — монстр-заглушка без карты.
    """
    card = _draw_monster_card(game, rng=rng)
    if card is None:
        return Monster(token_id=token_id, name="Монстр", location_id=location)
    meta = (card.data or {}).get("meta", {}) or {}
    from apps.game.engine.state import parse_toughness
    toughness = parse_toughness(meta.get("Стойкость", "1"), game)
    return Monster(
        token_id=token_id,
        card_id=card.id,
        name=card.name,
        location_id=location,
        toughness=toughness,
    )


# ---------------------------------------------------------------------------
# Наплыв монстров
# ---------------------------------------------------------------------------


def monster_surge(
    game: Game, *, rng: random.Random | None = None
) -> SurgeResult:
    """Наплыв: к каждым вратам со знаком текущего знамения приходит монстр.

    Возвращает `SurgeResult` (symbol/spawned).
    """
    state = _state(game)
    symbol = omen_symbol(game)
    gates = [g for g in state.gates if g.symbol == symbol]

    monsters = _load_monsters(state)
    spawned: list[int] = []
    for gate in gates:
        token_id = _next_token_id(monsters)
        monsters.append(_make_monster(game, token_id, gate.location_id, rng=rng))
        spawned.append(token_id)
    state.monsters = _dump_monsters(monsters)
    _save_state(game, state)

    return SurgeResult(symbol=symbol, spawned=spawned)


# ---------------------------------------------------------------------------
# Улики
# ---------------------------------------------------------------------------


def place_clues(
    game: Game, count: int = CLUES_PER_MYTHOS, *, rng: random.Random | None = None
) -> CluesResult:
    """Выкладывает улики в случайные локации без улики.

    Возвращает `CluesResult` (placed — id локаций).
    """
    state = _state(game)
    rng = rng or random.Random()
    clues = list(state.clues_on_board)
    occupied = {c.location_id for c in clues}
    candidates = [loc for loc in _locations(game) if loc not in occupied]
    rng.shuffle(candidates)

    placed: list[str] = []
    for loc in candidates[:count]:
        clues.append(ClueOnBoard(location_id=loc))
        placed.append(loc)
    state.clues_on_board = clues
    _save_state(game, state)
    return CluesResult(placed=placed)


# ---------------------------------------------------------------------------
# Розыгрыш карты Мифа
# ---------------------------------------------------------------------------


def _draw_mythos_card(game: Game) -> MythosCardRef | None:
    """Тянет верхнюю карту колоды мифов (`GameState.mythos_deck`).

    Колода — список `MythosCardRef`. При исчерпании возвращает None
    (колода мифов не перетасовывается — по правилам партия к этому
    моменту обычно заканчивается).
    """
    state = _state(game)
    deck = state.mythos_deck
    index = state.mythos_index
    if index >= len(deck):
        return None
    entry = deck[index]
    state.mythos_index = index + 1
    _save_state(game, state)
    return entry


def _card_kind(card: Card) -> str:
    """Признак карты Мифа: Событие / Процесс / Процесс — слух."""
    meta = (card.data or {}).get("meta", {}) or {}
    return meta.get("Признак", "Событие")


def resolve_mythos(
    game: Game,
    *,
    rng: random.Random | None = None,
) -> ResolveMythosResult:
    """Разыгрывает верхнюю карту Мифа (весь цикл слева направо).

    Шаги:
    1. Тянет карту из колоды мифов.
    2. Знамение: сдвиг жетона + doom за совпавшие врата.
    3. Расплата: эффекты on_reckoning (монстры, Древний, слухи, состояния).
    4. Врата: открыть врата (с монстром) в случайной локации без врат.
    5. Наплыв: монстры к вратам со знаком текущего знамения.
    6. Улики: выложить улику.
    7. Текст: применяет эффект карты (on_mythos); Слух/Процесс остаются
       в игре, Событие — в сброс.

    Возвращает `ResolveMythosResult` (вложенные модели omen/reckoning/
    gate/surge/clues + card/text/log/effect_errors).
    Меняет Game.state в памяти; сохранение и broadcast — в сервисе.
    """
    rng = rng or random.Random()
    entry = _draw_mythos_card(game)
    if entry is None:
        raise MythosError("Колода мифов исчерпана")

    card = Card.objects.filter(id=entry.card_id).first()
    if card is None:
        raise MythosError(f"Карта Мифа {entry.card_id} не найдена")

    # 1) Знамение
    omen = advance_omen(game, 1)

    # 2) Расплата (монстры, Древний, слухи, состояния — on_reckoning)
    reckoning = effect_hooks.apply_reckoning(game, rng=rng)

    # 3) Врата (в случайной локации без врат)
    gate = _open_random_gate(game, rng=rng)

    # 4) Наплыв монстров
    surge = monster_surge(game, rng=rng)

    # 5) Улики
    clues = place_clues(game, CLUES_PER_MYTHOS, rng=rng)

    # 6) Текст карты (эффект on_mythos)
    kind = _card_kind(card)
    ctx = EffectContext(rng=rng, mythos_kind=kind)
    res = effect_hooks.apply_card_effect(
        game, card, player_id=0, trigger=EffectTrigger.ON_MYTHOS, side=0, ctx=ctx
    )

    # Слух/Процесс остаются в игре, Событие — в сброс
    if kind in ("Процесс", "Процесс — слух"):
        _register_ongoing(game, card, kind)

    return ResolveMythosResult(
        card=MythosCardInfo(id=card.id, name=card.name, kind=kind),
        omen=omen,
        reckoning=reckoning,
        gate=gate,
        surge=surge,
        clues=clues,
        text=_card_text(card),
        log=res["log"],
        effect_errors=[res["error"]] if res["error"] else [],
    )


def _open_random_gate(
    game: Game, *, rng: random.Random | None = None
) -> GateResult | None:
    """Открывает врата в случайной локации без врат (если есть куда)."""
    state = _state(game)
    rng = rng or random.Random()
    occupied = {g.location_id for g in state.gates}
    candidates = [loc for loc in _locations(game) if loc not in occupied]
    if not candidates:
        return None
    rng.shuffle(candidates)
    return open_gate(game, candidates[0], rng=rng)


def _register_ongoing(game: Game, card: Card, kind: str) -> None:
    """Регистрирует Слух/Процесс как активную карту Мифа.

    Слух кладётся в state["rumors"] (с локацией, если указана в тексте —
    здесь без разбора, локация пустая). Процесс — в state["processes"].
    """
    state = _state(game)
    entry = OngoingCard(card_id=card.id, name=card.name, kind=kind)
    if kind == "Процесс — слух":
        state.rumors.append(entry)
    else:
        state.processes.append(entry)
    _save_state(game, state)


def _card_text(card: Card) -> str:
    """Текст лицевой стороны карты Мифа (для лога/UI)."""
    sides = (card.data or {}).get("sides") or []
    if not sides:
        return ""
    return sides[0].get("body_text", "") or ""
