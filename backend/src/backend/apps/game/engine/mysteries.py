"""Тайны (Mysteries): колода тайн, активная тайна, прогресс и победа.

Правила (кратко):
- В начале партии собирается колода тайн Древнего (`card_type="Тайна"`,
  фильтр по включённым дополнениям и `meta.Древний`); верхняя тайна
  становится текущей.
- Тайна разгадывается, когда её прогресс достигает порога (`target`,
  задаётся разметкой карты) или эффект явно разгадывает её
  (`solve=True`).
- Победа: разгадано `required` тайн. Число берётся из листа Древнего
  («Если разгаданы N тайн, сыщики побеждают»): Ньярлатхотеп и Хастур —
  2, «Возрождение Старцев» — 4, остальные — 3. Это НЕ константа.
- Пробуждение (`doom == 0`, см. `mythos.modify_doom`): `on_awakening`
  помечает идущую/следующую тайну как последнюю (`is_final=True`,
  `MysteriesState.final_active=True`).

Модуль чистый: меняет `Game.state` в памяти и сохраняет через
`save_game_state` (без транзакций/HTTP/WebSocket — это делает сервис).
"""

from __future__ import annotations

import random
import re

from apps.game.models import Card, Game
from apps.game.engine.results import MysteryResult
from apps.game.engine.state import load_game_state, save_game_state
from apps.game.engine.state_models import (
    ActiveMystery,
    Deck,
    GameState,
    MysteriesState,
    SolvedMysteryRef,
)

# Тип карт тайн в данных (Card.card_type)
MYSTERY_CARD_TYPE = "Тайна"
# Сколько тайн нужно разгадать по умолчанию (если лист Древнего без фразы)
DEFAULT_MYSTERIES_REQUIRED = 3

# Фраза условия победы из листа Древнего: «Если разгаданы N тайн, сыщики
# побеждают.» (у Ньярлатхотепа/Хастура — 2, «Возрождение Старцев» — 4).
# Строго про победу: фразы пробуждения вида «Если ... разгаданы 2 тайны
# или ... переверните лист» (Сизигия) числом победы НЕ считаются.
_REQUIRED_RE = re.compile(
    r"разгадан\w*\s+(\d+)\s+тайн\w*,?\s*сыщики побеждают",
    re.IGNORECASE,
)


def mysteries_required(ancient: Card | None) -> int:
    """Сколько тайн нужно разгадать для победы (из листа Древнего).

    Ищет в `ancient.data["ancient"]["abilities"]` фразу «разгаданы N
    тайн, сыщики побеждают» (Ньярлатхотеп/Хастур — 2, «Возрождение
    Старцев» — 4, остальные — 3). Если фразы нет — значение по
    умолчанию (`DEFAULT_MYSTERIES_REQUIRED`). Особые Древние (Сизигия,
    Ми-го) с нестандартными условиями разбираются разметкой листа.
    """
    if ancient is None:
        return DEFAULT_MYSTERIES_REQUIRED
    abilities = ((ancient.data or {}).get("ancient") or {}).get("abilities") or []
    for text in abilities:
        match = _REQUIRED_RE.search(str(text))
        if match:
            value = int(match.group(1))
            if value > 0:
                return value
    return DEFAULT_MYSTERIES_REQUIRED


def _card(card_id: int) -> Card | None:
    """Карта тайны по id (None — карты нет в БД)."""
    return Card.objects.filter(id=card_id).first()


def mystery_target(card: Card | None) -> int | None:
    """Порог прогресса тайны из разметки карты (`Card.effect`).

    Читает `mystery_target` из плоского эффекта или его лицевой стороны
    (`front`). None — порог не задан (тайна разгадывается только явным
    `advance_mystery(solve=True)`).

    Пример разметки: `{"mystery_target": 4, "steps": []}`.
    """
    if card is None:
        return None
    effect = card.effect or {}
    if not isinstance(effect, dict):
        return None
    raw = effect.get("mystery_target")
    if raw is None:
        front = effect.get("front")
        if isinstance(front, dict):
            raw = front.get("mystery_target")
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return None
    return value if value > 0 else None


def _active_from_card(
    card_id: int, *, is_final: bool = False
) -> ActiveMystery:
    """Собирает `ActiveMystery` из карты (имя и порог прогресса)."""
    card = _card(card_id)
    return ActiveMystery(
        card_id=card_id,
        name=card.name if card is not None else "",
        target=mystery_target(card),
        is_final=is_final,
    )


def init_mysteries(
    game: Game, deck: Deck[int], *, rng: random.Random | None = None
) -> MysteriesState:
    """Создаёт `MysteriesState` на старте партии и тянет первую тайну.

    `deck` — колода тайн (`Deck[int]`, id карт); верхняя карта забирается
    из колоды и становится текущей тайной (`MysteriesState.current`).
    `required` — число тайн для победы из листа Древнего.
    """
    rng = rng or random.Random()
    ms = MysteriesState(required=mysteries_required(game.ancient))
    card_id = deck.take_top(rng)
    if card_id is not None:
        ms.current = _active_from_card(card_id)
    return ms


def _draw_next(
    state: GameState, *, rng: random.Random | None = None
) -> ActiveMystery | None:
    """Тянет верхнюю тайну из колоды в `MysteriesState.current`.

    Меняет state в памяти (без сохранения). Возвращает новую активную
    тайну или None, если структуры тайн/колоды нет или колода пуста.
    """
    rng = rng or random.Random()
    ms = state.mysteries
    deck = state.mystery_deck
    if ms is None or deck is None:
        return None
    card_id = deck.take_top(rng)
    if card_id is None:
        return None
    current = _active_from_card(
        card_id, is_final=bool(ms.final_active))
    ms.current = current
    return current


def advance_mystery(
    game: Game,
    amount: int = 1,
    *,
    solve: bool = False,
    rng: random.Random | None = None,
) -> MysteryResult:
    """Приоткрывает текущую тайну (прогресс / разгадка / победа).

    `amount` — на сколько продвинуть прогресс активной тайны (может быть
    отрицательным; прогресс не опускается ниже 0). Тайна разгадывается,
    если достигнут её порог `target` (задан разметкой) или передан
    `solve=True`. После разгадки тайна уходит в `solved` (карта — в сброс
    колоды тайн) и открывается следующая тайна из колоды. Если разгадано
    `required` тайн — сыщики победили: `state.outcome = "victory"`
    (партию в `finished` переводит сервис).

    Возвращает `MysteryResult`.
    """
    rng = rng or random.Random()
    state = load_game_state(game)
    if state.mysteries is None:
        state.mysteries = MysteriesState(
            required=mysteries_required(game.ancient))
    ms = state.mysteries

    if state.outcome:
        # Партия уже завершена по правилам — тайну не двигаем.
        return MysteryResult(
            solved_count=len(ms.solved), required=ms.required,
            skipped="game_over")

    current = ms.current
    if current is None:
        # Активной тайны нет — открываем следующую из колоды (если есть).
        current = _draw_next(state, rng=rng)
    if current is None:
        save_game_state(game, state)
        return MysteryResult(
            solved_count=len(ms.solved), required=ms.required,
            skipped="no_mystery")

    try:
        delta = int(amount)
    except (TypeError, ValueError):
        delta = 0
    current.progress = max(0, current.progress + delta)

    solved = bool(solve) or (
        current.target is not None and current.progress >= current.target)
    victory = False
    if solved:
        ms.solved.append(SolvedMysteryRef(
            card_id=current.card_id, name=current.name))
        if state.mystery_deck is not None:
            state.mystery_deck.discard.append(current.card_id)
        ms.current = None
        if len(ms.solved) >= ms.required:
            victory = True
            state.outcome = "victory"
        else:
            _draw_next(state, rng=rng)

    save_game_state(game, state)
    return MysteryResult(
        card_id=current.card_id,
        name=current.name,
        progress=current.progress,
        target=current.target,
        solved=solved,
        solved_count=len(ms.solved),
        required=ms.required,
        victory=victory,
        is_final=current.is_final,
    )


def on_awakening(game: Game) -> None:
    """Древний пробудился (`doom == 0`) — начинается последняя тайна.

    Помечает активную тайну `is_final=True`, а также `final_active=True`
    (следующие открытые тайны тоже будут последними). Вызывается из
    `mythos.modify_doom` в момент перехода `doom` к нулю.
    """
    state = load_game_state(game)
    if state.mysteries is None:
        state.mysteries = MysteriesState(
            required=mysteries_required(game.ancient))
    ms = state.mysteries
    ms.final_active = True
    if ms.current is not None:
        ms.current.is_final = True
    save_game_state(game, state)
