"""Личные истории (Personal Stories): задание и награда/последствие.

Карты «Личное задание» (59) и «Награда или последствие» (59; двусторонняя:
`Награда` — сторона 0, `Последствие` — сторона 1) — `personal.json`
(дополнения journey/mon). У задания в `sides[0]`: `investigator` (имя
сыщика), `role`, `task`/`title`; в `sides[1]`: текст задания и `outcomes`
(ссылки на карту награды/последствия).

- `find_task_card(game, investigator_name)` — карта задания сыщика.
- `assign_all_personal_stories(game)` — в начале партии выдаёт каждому
  сыщику его личную историю (`InvestigatorState.personal_story`).
- `resolve_personal_story(game, player_id, outcome)` — разрешает историю
  ("reward"/"consequence"): запоминает исход и имя карты-исхода.
- жетоны на карте задания: `add_personal_tokens`/`remove_personal_tokens`/
  `count_personal_tokens`.
"""

from __future__ import annotations

from apps.game.engine.state import load_game_state, save_game_state
from apps.game.engine.state_models import (
    CARD_TOKEN_KINDS,
    CardTokenKind,
    GameState,
    PersonalStoryState,
)
from apps.game.models import Card, Game

TASK_TYPE = Card.CardType.TASK.value
OUTCOME_TYPE = Card.CardType.OUTCOME.value
# Виды жетонов на карте задания — единый источник `CardTokenKind`
# (`state_models`), как и у активных карт Мифа.
TOKEN_KINDS = CARD_TOKEN_KINDS


def _side(card: Card, index: int) -> dict:
    """Сторона карты (`sides[index]`) или пустой dict."""
    sides = (card.data or {}).get("sides") or []
    if 0 <= index < len(sides):
        return sides[index] or {}
    return {}


def task_info(card: Card) -> dict:
    """Данные задания: сыщик, роль, название, исходы (награда/последствие)."""
    side0 = _side(card, 0)
    side1 = _side(card, 1)
    title = str(side1.get("title") or side0.get("title") or card.name)
    outcomes = list(side1.get("outcomes") or [])
    reward = next(
        (o for o in outcomes if o.get("kind") == "good"), None)
    consequence = next(
        (o for o in outcomes if o.get("kind") == "bad"), None)
    return {
        "investigator": str(side0.get("investigator") or ""),
        "role": str(side0.get("role") or ""),
        "title": title,
        "outcomes": outcomes,
        "reward": reward,
        "consequence": consequence,
    }


def find_task_card(game: Game, investigator_name: str) -> Card | None:
    """Карта «Личное задание» данного сыщика (`sides[0].investigator`)."""
    if not investigator_name:
        return None
    codes = list(game.expansions.values_list("code", flat=True))
    qs = Card.objects.filter(card_type=TASK_TYPE)
    if codes:
        qs = qs.filter(expansion__code__in=codes)
    for card in qs:
        if task_info(card)["investigator"] == investigator_name:
            return card
    return None


def build_personal_story(card: Card) -> PersonalStoryState:
    """Собирает `PersonalStoryState` из карты «Личное задание»."""
    info = task_info(card)
    outcome_ids = [
        o.get("card_id") for o in info["outcomes"] if o.get("card_id")
    ]
    return PersonalStoryState(
        card_id=card.id,
        name=info["title"],
        investigator_name=info["investigator"],
        outcome_card_id=(int(outcome_ids[0]) if outcome_ids else None),
    )


def assign_personal_story(
    game: Game, player_id: int, card: Card
) -> PersonalStoryState:
    """Выдаёт личную историю конкретному сыщику партии."""
    story = build_personal_story(card)
    state = load_game_state(game)
    inv = state.investigators.get(int(player_id))
    if inv is None:
        return story
    inv.personal_story = story
    save_game_state(game, state)
    return story


def assign_all_personal_stories(
    game: Game,
) -> list[tuple[int, PersonalStoryState]]:
    """Выдаёт личные истории всем сыщикам (по имени листа сыщика).

    Ищет карту «Личное задание», у которой `sides[0].investigator`
    совпадает с именем сыщика; если карты нет среди включённых дополнений
    (личные истории есть только в journey/mon) — сыщик пропускается.
    Возвращает список `(player_id, PersonalStoryState)`.
    """
    state = load_game_state(game)
    result: list[tuple[int, PersonalStoryState]] = []
    changed = False
    for pid, inv in state.investigators.items():
        if inv.personal_story is not None or inv.card_id is None:
            continue
        sheet = Card.objects.filter(id=inv.card_id).first()
        name = inv.name or (sheet.name if sheet is not None else "")
        card = find_task_card(game, name)
        if card is None:
            continue
        inv.personal_story = build_personal_story(card)
        result.append((int(pid), inv.personal_story))
        changed = True
    if changed:
        save_game_state(game, state)
    return result


def resolve_personal_story(
    game: Game, player_id: int, outcome: str
) -> PersonalStoryState | None:
    """Разрешает личную историю сыщика: "reward" или "consequence".

    Запоминает исход (`outcome_kind`) и имя карты-исхода
    (`outcome_name`/`outcome_card_id` из `outcomes` карты задания).
    """
    state = load_game_state(game)
    inv = state.investigators.get(int(player_id))
    if inv is None or inv.personal_story is None:
        return None
    story = inv.personal_story
    story.outcome_kind = "reward" if outcome == "reward" else "consequence"
    card = Card.objects.filter(id=story.card_id).first()
    if card is not None:
        info = task_info(card)
        match = (
            info["reward"] if story.outcome_kind == "reward"
            else info["consequence"]
        )
        if match:
            story.outcome_name = str(match.get("name") or "")
            if match.get("card_id"):
                story.outcome_card_id = int(match["card_id"])
    save_game_state(game, state)
    return story


# ---------------------------------------------------------------------------
# Жетоны на карте личной истории
# ---------------------------------------------------------------------------


def _story_tokens(state: GameState, player_id: int):
    """Жетоны карты задания сыщика (или None)."""
    inv = state.investigators.get(int(player_id))
    if inv is None or inv.personal_story is None:
        return None
    return inv.personal_story.tokens


def _check_kind(kind: str) -> str:
    """Проверяет вид жетона карты (`CardTokenKind`) и возвращает его значение."""
    try:
        return CardTokenKind(kind).value
    except ValueError:
        raise ValueError(f"Неизвестный вид жетона карты: {kind}")


def add_personal_tokens(
    state: GameState, player_id: int, *, kind: str, count: int = 1
) -> int:
    """Положить жетоны вида `kind` на карту личной истории сыщика."""
    field = _check_kind(kind)
    tokens = _story_tokens(state, player_id)
    n = max(0, int(count or 0))
    if tokens is None or n <= 0:
        return 0
    setattr(tokens, field, int(getattr(tokens, field)) + n)
    return n


def remove_personal_tokens(
    state: GameState, player_id: int, *, kind: str, count: int = 1,
    all: bool = False,
) -> int:
    """Снять жетоны вида `kind` с карты личной истории сыщика."""
    field = _check_kind(kind)
    tokens = _story_tokens(state, player_id)
    if tokens is None:
        return 0
    current = int(getattr(tokens, field))
    take = current if all else min(current, max(0, int(count or 0)))
    if take <= 0:
        return 0
    setattr(tokens, field, current - take)
    return take


def count_personal_tokens(
    state: GameState, player_id: int, *, kind: str
) -> int:
    """Сколько жетонов вида `kind` на карте личной истории сыщика."""
    field = _check_kind(kind)
    tokens = _story_tokens(state, player_id)
    return int(getattr(tokens, field)) if tokens is not None else 0
