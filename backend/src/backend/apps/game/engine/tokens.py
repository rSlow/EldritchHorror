"""Жетоны врат (стопка/сброс) и жетоны улик (банк/сброс).

Данные компонентов — `backend/data/tokens.json` (см.
`scripts/parse_token_components.py`):
- `gate_tokens`: локация + знак знамения + дополнение (27 жетонов);
- `clue_tokens`: по одному жетону на локацию игрового мира (лицо — локация).

Правила (справочник):
- **Врата**: жетоны лежат в стопке лицом вниз. Открывая врата, возьмите
  верхний жетон и выложите врата в указанную на нём локацию (знак — с
  жетона), затем монстра. Если стопка пуста — перемешайте сброс в стопку
  лицом вниз. Если пусты и стопка, и сброс — вместо врат +1 безысходность.
  Закрытые врата: их жетон кладётся лицом вверх в сброс. Эффектам,
  которым нужно несколько верхних жетонов, при нехватке в стопке сброс
  перемешивается и кладётся ПОД низ стопки.
- **Улики**: лежат в банке лицом вниз. Выкладывая улику, вытяните жетон из
  банка (если банк пуст — перемешайте сброс в банк); при выкладывании в
  конкретную локацию лицо жетона игнорируется. «Случайная локация»:
  сбросьте жетон из банка и возьмите локацию с его лица; если банк и
  сброс пусты — локацию выбирает ведущий. Сброшенные улики кладутся лицом
  вверх в сброс.

Все функции со `state` меняют модель `GameState` в памяти (сохранение —
на вызывающем коде); функции `*_game` сами загружают/сохраняют state.
"""

from __future__ import annotations

import json
import random
from functools import lru_cache
from pathlib import Path
from typing import Any

from apps.game.engine.state_models import (
    ClueToken,
    Deck,
    GameState,
    GateToken,
)
from apps.game.models import Game

TOKENS_PATH = Path(__file__).resolve().parents[5] / "data" / "tokens.json"


@lru_cache(maxsize=1)
def _load_raw() -> dict[str, list[dict[str, Any]]]:
    """Читает data/tokens.json один раз (кэш)."""
    if not TOKENS_PATH.exists():
        return {"gate_tokens": [], "clue_tokens": []}
    raw = json.loads(TOKENS_PATH.read_text(encoding="utf-8"))
    return {
        "gate_tokens": list(raw.get("gate_tokens") or []),
        "clue_tokens": list(raw.get("clue_tokens") or []),
    }


def gate_token_defs() -> list[dict[str, Any]]:
    """Определения жетонов врат (локация/знак/дополнение)."""
    return list(_load_raw()["gate_tokens"])


def clue_token_defs() -> list[dict[str, Any]]:
    """Определения жетонов улик (локация/дополнение)."""
    return list(_load_raw()["clue_tokens"])


def build_gate_deck(
    expansion_codes: set[str] | list[str] | tuple[str, ...] | None,
    *,
    rng: random.Random | None = None,
) -> Deck[GateToken]:
    """Собирает перемешанную стопку жетонов врат включённых дополнений."""
    rng = rng or random.Random()
    enabled = set(expansion_codes or ())
    cards = [
        GateToken(location_id=str(item["location_id"]),
                  symbol=str(item.get("symbol") or ""))
        for item in gate_token_defs()
        if not enabled or item.get("expansion") in enabled
    ]
    rng.shuffle(cards)
    return Deck(cards=cards)


def build_clue_deck(
    world: dict[str, Any],
    *,
    rng: random.Random | None = None,
) -> Deck[ClueToken]:
    """Собирает перемешанный банк улик по локациям карты мира.

    На каждую локацию — один жетон с её id на лицевой стороне.
    """
    rng = rng or random.Random()
    cards = [ClueToken(location_id=str(loc_id)) for loc_id in world.keys()]
    rng.shuffle(cards)
    return Deck(cards=cards)


# ---------------------------------------------------------------------------
# Жетоны врат (операции над GameState)
# ---------------------------------------------------------------------------


def draw_gate_token(
    state: GameState, rng: random.Random | None = None
) -> GateToken | None:
    """Берёт верхний жетон врат из стопки (при пустой — из сброса).

    Использует `Deck.take_top`: при пустых cards сброс перемешивается в
    стопку. None — стопка и сброс пусты (или модель жетонов не
    используется: `state.gate_deck is None`).
    """
    if state.gate_deck is None:
        return None
    return state.gate_deck.take_top(rng or random.Random())


def draw_gate_token_from_discard(
    state: GameState,
) -> GateToken | None:
    """Берёт верхний жетон из СБРОСА врат (последний сброшенный).

    Нужно для «откройте из стопки сброса столько врат, сколько указано
    на памятке» (3165 «Прорыв врат»). None — модель жетонов не
    используется (`gate_deck is None`) или сброс пуст.
    """
    deck = state.gate_deck
    if deck is None or not deck.discard:
        return None
    return deck.discard.pop()


def ensure_gate_tokens(
    state: GameState, count: int, rng: random.Random | None = None
) -> None:
    """Добирает стопку врат до `count` жетонов из сброса ПОД низ стопки.

    Правило для эффектов, которым нужно посмотреть/перевернуть несколько
    верхних жетонов: если в стопке не хватает, перемешайте сброс врат и
    положите его под низ стопки (`Deck.ensure_cards`).
    """
    if state.gate_deck is None:
        return
    state.gate_deck.ensure_cards(count, rng or random.Random())


def reveal_gate_tokens(
    state: GameState, count: int = 1, rng: random.Random | None = None
) -> list[GateToken]:
    """Переворачивает верхние `count` жетонов врат в стопке лицом вверх.

    Правило Мира грёз: перевёрнутые в стопке жетоны лежат в стопке лицом
    вверх, пока их не возьмут из стопки или не перемешают стопку. При
    нехватке жетонов в стопке сброс перемешивается и кладётся ПОД низ
    стопки (`ensure_gate_tokens`).

    Возвращает перевёрнутые жетоны (сверху вниз); пустой список — модель
    жетонов не используется (`gate_deck is None`) или стопка и сброс пусты.
    """
    if state.gate_deck is None:
        return []
    count = max(1, int(count))
    ensure_gate_tokens(state, count, rng or random.Random())
    top = state.gate_deck.peek_top(count)
    for token in top:
        token.face_up = True
    return top


def shuffle_gate_stack(
    state: GameState, rng: random.Random | None = None
) -> None:
    """Перемешивает стопку жетонов врат (правило Мира грёз).

    Все перевёрнутые лицом вверх жетоны снова ложатся лицом вниз; сброс
    со стопкой не смешивается (если стопка пуста — сброс перемешивается
    и становится стопкой лицом вниз, как `Deck.reshuffle`).
    """
    deck = state.gate_deck
    if deck is None:
        return
    rng = rng or random.Random()
    if deck.cards:
        rng.shuffle(deck.cards)
    else:
        deck.reshuffle(rng)
    for token in deck.cards:
        token.face_up = False


def rearrange_gate_tokens(
    state: GameState,
    top_indices: list[int],
    bottom_indices: list[int],
    count: int,
) -> list[GateToken] | None:
    """Раскладывает просмотренные верхние жетоны врат заново.

    Правило карт «посмотрите N верхних жетонов врат; положите любые из
    них под низ стопки, остальные верните наверх стопки в любом порядке»:
        top_indices    — индексы среди верхних `count` жетонов, которые
                         возвращаются на верх стопки (порядок сверху вниз);
        bottom_indices — индексы жетонов, которые кладутся под низ стопки
                         (порядок сверху вниз: первый — ближе к стопке).
    Все индексы 0..count-1 должны быть перечислены ровно по одному разу.
    Флаги `face_up` у жетонов сохраняются.

    Возвращает новые верхние жетоны (сверху вниз) или None — при неверных
    индексах / нехватке жетонов в стопке / отсутствии модели жетонов.
    """
    deck = state.gate_deck
    if deck is None:
        return None
    count = int(count)
    top = list(deck.cards[:count])
    if count <= 0 or len(top) < count:
        return None
    top_indices = [int(i) for i in top_indices]
    bottom_indices = [int(i) for i in bottom_indices]
    if sorted(top_indices + bottom_indices) != list(range(count)):
        return None
    new_top = [top[i] for i in top_indices]
    new_bottom = [top[i] for i in bottom_indices]
    rest = list(deck.cards[count:])
    deck.cards = new_top + rest + new_bottom
    return new_top


def return_gate_token(
    state: GameState,
    *,
    location_id: str,
    symbol: str = "",
) -> None:
    """Кладёт жетон закрытых врат лицом вверх в сброс врат."""
    if state.gate_deck is None or not location_id:
        return
    state.gate_deck.discard.append(GateToken(
        location_id=location_id, symbol=symbol))


def take_matching_gate_token(
    state: GameState, location_id: str
) -> GateToken | None:
    """Забирает жетон врат указанной локации из стопки или сброса.

    Нужно для явного открытия врат в конкретной локации (нестандартный
    вызов/тесты): если жетон есть — используем его (символ берётся с
    жетона). Иначе None.
    """
    deck = state.gate_deck
    if deck is None:
        return None
    for i, token in enumerate(deck.cards):
        if token.location_id == location_id:
            return deck.take_at(i)
    for i, token in enumerate(deck.discard):
        if token.location_id == location_id:
            return deck.discard.pop(i)
    return None


def pick_gate_token(
    state: GameState, index: int, count: int
) -> GateToken | None:
    """Перекладывает выбранный из верхних `count` жетонов на верх стопки.

    Выбранный жетон (по индексу среди верхних) возвращается на верх
    стопки, остальные просмотренные — в конец стопки (под низ) в исходном
    порядке. Возвращает выбранный жетон (None — ошибка индекса).
    """
    deck = state.gate_deck
    if deck is None:
        return None
    top = deck.cards[:count]
    if index < 0 or index >= len(top):
        return None
    chosen = top[index]
    others = [token for i, token in enumerate(top) if i != index]
    rest = list(deck.cards[count:])
    deck.cards = [chosen] + rest + others
    return chosen


# ---------------------------------------------------------------------------
# Жетоны улик (операции над GameState)
# ---------------------------------------------------------------------------


def draw_clue_token(
    state: GameState, rng: random.Random | None = None
) -> ClueToken | None:
    """Берёт верхний жетон улики из банка (при пустом — из сброса).

    Использует `Deck.take_top`: при пустых cards сброс перемешивается в
    банк. None — банк и сброс пусты (или модель банка не используется:
    `state.clue_deck is None`).
    """
    if state.clue_deck is None:
        return None
    return state.clue_deck.take_top(rng or random.Random())


def return_clue_token(state: GameState, face_location: str) -> None:
    """Кладёт жетон улики лицом вверх в сброс (если модель банка есть)."""
    if state.clue_deck is None or not face_location:
        return
    state.clue_deck.discard.append(ClueToken(location_id=face_location))


# ---------------------------------------------------------------------------
# Удобные обёртки с загрузкой/сохранением Game.state
# ---------------------------------------------------------------------------


def draw_clue_token_from_game(
    game: Game, rng: random.Random | None = None
) -> ClueToken | None:
    """Тянет жетон улики из банка партии (с сохранением state)."""
    from apps.game.engine.state import load_game_state, save_game_state

    state = load_game_state(game)
    if state.clue_deck is None:
        return None
    token = draw_clue_token(state, rng=rng)
    if token is not None:
        save_game_state(game, state)
    return token


def return_clue_token_to_game(game: Game, face_location: str) -> None:
    """Возвращает жетон улики в сброс партии (с сохранением state)."""
    from apps.game.engine.state import load_game_state, save_game_state

    state = load_game_state(game)
    if state.clue_deck is None or not face_location:
        return
    return_clue_token(state, face_location)
    save_game_state(game, state)


def draw_gate_token_from_game(
    game: Game, rng: random.Random | None = None
) -> GateToken | None:
    """Тянет верхний жетон врат из стопки партии (с сохранением state)."""
    from apps.game.engine.state import load_game_state, save_game_state

    state = load_game_state(game)
    if state.gate_deck is None:
        return None
    token = draw_gate_token(state, rng=rng)
    if token is not None:
        save_game_state(game, state)
    return token


def return_gate_token_to_game(
    game: Game, *, location_id: str, symbol: str = ""
) -> None:
    """Кладёт жетон закрытых врат в сброс партии (с сохранением state)."""
    from apps.game.engine.state import load_game_state, save_game_state

    state = load_game_state(game)
    if state.gate_deck is None or not location_id:
        return
    return_gate_token(state, location_id=location_id, symbol=symbol)
    save_game_state(game, state)