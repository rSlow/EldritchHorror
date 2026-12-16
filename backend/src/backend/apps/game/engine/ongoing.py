"""Активные карты Мифа: Слухи и Процессы (`state.rumors`/`state.processes`).

Правила (по текстам 69 карт «Процесс»/«Процесс — слух»):
- Слух (`Процесс — слух`) кладётся в `state.rumors`, процесс — в
  `state.processes`; карта остаётся в игре, пока её не прекратят
  (`discard_ongoing` — «прекратите этот слух» / «сбросьте эту карту»).
- «Когда эта карта входит в игру, …» — триггер `on_enter` (применяется
  при постановке карты — `register_ongoing`).
- «В качестве контакта сыщик в <локации> может …» — локация слуха
  (`OngoingCard.location_id`): парсится из текста при постановке
  (`parse_rumor_location`: «локация N» → `space-N`, названия локаций — по
  карте мира). `encounters.available_encounters` уже даёт «Особый контакт»
  (source="rumor"), если слух лежит в локации сыщика.
- Жетоны на активной карте (`OngoingCard.tokens` — `CardTokens`): улики,
  жетоны Древних, здоровье, рассудок (`add_card_tokens` /
  `remove_card_tokens` / `count_card_tokens`). Жетоны Древних на слухах
  доступны и через `place="ongoing"` в `ancients.*_elder_tokens`.
- Триггеры активных карт: `effect_hooks.apply_ongoing_trigger(game,
  trigger, ctx)` — эффект каждой активной карты (сторона 0) с контекстом
  `ongoing_card_id`/`source_card_id`; используется для `on_enter`, `on_rest`,
  `on_acquire`, `on_gate_open`, `on_defeat`.
"""

from __future__ import annotations

import re

from apps.game.engine.state import load_game_state, save_game_state
from apps.game.engine.state_models import (
    CARD_TOKEN_KINDS,
    CardTokenKind,
    GameState,
    OngoingCard,
    WorldLocation,
)
from apps.game.engine.traits import MythosKind
from apps.game.models import Card, Game

RUMOR_KIND = MythosKind.RUMOR.value
PROCESS_KIND = MythosKind.PROCESS.value
ONGOING_KINDS = (RUMOR_KIND, PROCESS_KIND)

# Виды жетонов на активной карте — `state_models.CARD_TOKEN_KINDS`
# (единый источник — enum `CardTokenKind`; импортирован выше).

# «локация 8» в тексте контакта → space-8 (номер клетки; см. state._parse_start_location)
_LOCATION_NUM_RE = re.compile(r"локаци\w*\s+(\d+)", re.IGNORECASE)
# Предложение про контакт: «В качестве контакта сыщик в … может …»
_CONTACT_CLAUSE_RE = re.compile(r"[^.]*контакт[^.]*", re.IGNORECASE)
_VOWELS = "аяыиоеуюёьй"


def _card_text(card: Card | None) -> str:
    """Текст лицевой стороны карты Мифа (`sides[0].body_text`)."""
    if card is None:
        return ""
    sides = (card.data or {}).get("sides") or []
    if not sides:
        return ""
    return str(sides[0].get("body_text", "") or "")


def _name_root(name: str) -> str:
    """Корень названия локации для поиска в тексте (без падежного окончания).

    Берётся первое слово названия без последней гласной/ь/й:
    «Тунгуска» → «тунгуск» (найдётся в «Тунгуске»), «Шанхай» → «шанха»
    (в «Шанхае»), «Сан-Франциско» → «сан-франциск».
    """
    first = (name or "").strip().lower().split()[0] if name else ""
    if first.startswith("клетка"):
        return ""
    while len(first) > 2 and first[-1] in _VOWELS:
        first = first[:-1]
    return first


def parse_rumor_location(
    card: Card | None,
    world: dict[str, WorldLocation] | None = None,
) -> str:
    """Локация слуха из текста карты («В качестве контакта сыщик в …»).

    Правила:
    - «… в локации N …» → `space-N` (номер клетки поля);
    - название локации (Аркхэм, Тунгуска, Сердце Африки и т.п.) —
      ищется по карте мира `world` (корни названий, самое длинное
      совпадение);
    - динамические локации («экспедиционная локация», «локация с вратами»,
      «локации таинственных руин») — пустая строка.
    """
    text = _card_text(card)
    if not text:
        return ""
    clause_match = _CONTACT_CLAUSE_RE.search(text)
    if clause_match is None:
        return ""
    clause = clause_match.group(0)

    number = _LOCATION_NUM_RE.search(clause)
    if number:
        return f"space-{number.group(1)}"

    if not world:
        return ""
    low = clause.lower()
    best_id = ""
    best_len = 0
    for loc_id, place in world.items():
        root = _name_root(place.name if place is not None else "")
        if len(root) < 3:
            continue
        if re.search(rf"(?<![а-яёa-z]){re.escape(root)}", low):
            if len(root) > best_len:
                best_id, best_len = loc_id, len(root)
    return best_id


def ongoing_entries(state: GameState) -> list[OngoingCard]:
    """Все активные карты Мифа (слухи + процессы)."""
    return list(state.rumors) + list(state.processes)


def find_ongoing(state: GameState, card_id: int) -> OngoingCard | None:
    """Активная карта по `card_id` (или None)."""
    for entry in ongoing_entries(state):
        if int(entry.card_id) == int(card_id):
            return entry
    return None


def count_ongoing(state: GameState, *, kind: str = "any") -> int:
    """Сколько активных карт: "rumor"/"process" или "any" (все)."""
    if kind == "rumor":
        return len(state.rumors)
    if kind == "process":
        return len(state.processes)
    return len(state.rumors) + len(state.processes)


def register_ongoing(
    game: Game, card: Card, kind: str, *, rng=None
) -> OngoingCard:
    """Регистрирует Слух/Процесс в state и применяет «Вход в игру».

    Слух (`Процесс — слух`) — в `state.rumors` (с локацией из текста),
    процесс — в `state.processes`. После сохранения применяется триггер
    `on_enter` карты («Когда эта карта входит в игру, …»).
    """
    from apps.game.engine import effect_hooks, effects
    from apps.game.engine.triggers import EffectTrigger

    state = load_game_state(game)
    location = ""
    if kind == RUMOR_KIND:
        location = parse_rumor_location(card, state.world)
    entry = OngoingCard(
        card_id=card.id, name=card.name, kind=kind, location_id=location)
    if kind == RUMOR_KIND:
        state.rumors.append(entry)
    else:
        state.processes.append(entry)
    # Стартовые жетоны Древних слуха («Слух · жетонов Древних: N» на карте —
    # `data.sides[0].elder_tokens`, заполняет парсер) кладутся на карту до
    # `on_enter`, чтобы правила «если на этой карте нет жетонов Древних …»
    # (3099/3101/3102/3103) видели их при входе в игру.
    sides = (card.data or {}).get("sides") or []
    elder = int(sides[0].get("elder_tokens", 0) or 0) if sides else 0
    if kind == RUMOR_KIND and elder > 0:
        add_card_tokens(state, kind="elder", count=elder, card_id=card.id)
    save_game_state(game, state)

    # «Когда эта карта входит в игру, …»: в контексте — ведущий сыщик
    # (target: "self" — «Ведущий сыщик задержан», 3164 «Не доверяй
    # никому») и локация слуха (для процессов пусто) — «выложите
    # эпического монстра … в эту локацию» (3172 «Рвущий завесу»).
    lead_id = getattr(game, "lead_investigator_id", None)
    if lead_id not in state.investigators:
        lead_id = min(state.investigators) if state.investigators else None
    effect_hooks.apply_ongoing_trigger(
        game, EffectTrigger.ON_ENTER,
        ctx=effects.EffectContext(
            rng=rng,
            location=location,
            player_id=int(lead_id) if lead_id is not None else None,
        ),
        card_id=card.id)
    # «Если на этой карте нет жетонов Древних …» — проверка правил
    # активных карт (3093/3099/3101/3102/3103) сразу после входа в игру.
    effect_hooks.apply_ongoing_checks(game, rng=rng)
    return entry


def discard_ongoing(
    game: Game,
    *,
    card_id: int | None = None,
    name: str = "",
    kind: str = "any",
) -> OngoingCard | None:
    """Прекращает слух / сбрасывает процесс (убирает активную карту).

    Ищет по `card_id` или имени (`name`); `kind`: "rumor" (только слухи),
    "process" (процессы) или "any". Возвращает убранную карту или None.
    """
    state = load_game_state(game)
    lists = []
    if kind in ("rumor", "any"):
        lists.append(state.rumors)
    if kind in ("process", "any"):
        lists.append(state.processes)
    removed: OngoingCard | None = None
    for entries in lists:
        for i, entry in enumerate(entries):
            if card_id is not None and int(entry.card_id) != int(card_id):
                continue
            if card_id is None and (not name or entry.name != name):
                continue
            removed = entries.pop(i)
            break
        if removed is not None:
            break
    if removed is not None:
        save_game_state(game, state)
    return removed


# ---------------------------------------------------------------------------
# Жетоны на активной карте (CardTokens)
# ---------------------------------------------------------------------------


def _token_field(kind: str) -> str:
    """Проверяет вид жетона карты и возвращает имя поля CardTokens.

    Принимает значение `CardTokenKind` (и его str-значение); неизвестный
    вид — `ValueError`.
    """
    try:
        return CardTokenKind(kind).value
    except ValueError:
        raise ValueError(f"Неизвестный вид жетона карты: {kind}")


def add_card_tokens(
    state: GameState,
    *,
    kind: str,
    count: int = 1,
    card_id: int | None = None,
) -> int:
    """Положить жетоны вида `kind` на активную карту `card_id`.

    Возвращает, сколько жетонов положено (0 — карта не найдена).
    """
    field = _token_field(kind)
    n = max(0, int(count or 0))
    if card_id is None or n <= 0:
        return 0
    entry = find_ongoing(state, card_id)
    if entry is None:
        return 0
    setattr(entry.tokens, field, int(getattr(entry.tokens, field)) + n)
    return n


def remove_card_tokens(
    state: GameState,
    *,
    kind: str,
    count: int = 1,
    card_id: int | None = None,
    all: bool = False,
) -> int:
    """Снять жетоны вида `kind` с активной карты `card_id`.

    `all=True` — снять все. Возвращает, сколько снято.
    """
    field = _token_field(kind)
    n = max(0, int(count or 0))
    if card_id is None:
        return 0
    entry = find_ongoing(state, card_id)
    if entry is None:
        return 0
    current = int(getattr(entry.tokens, field))
    take = current if all else min(current, n)
    if take <= 0:
        return 0
    setattr(entry.tokens, field, current - take)
    return take


def count_card_tokens(
    state: GameState,
    *,
    kind: str,
    card_id: int | None = None,
) -> int:
    """Жетоны вида `kind`: на конкретной карте или сумма по всем активным."""
    field = _token_field(kind)
    if card_id is not None:
        entry = find_ongoing(state, card_id)
        return int(getattr(entry.tokens, field)) if entry is not None else 0
    return sum(int(getattr(e.tokens, field)) for e in ongoing_entries(state))
