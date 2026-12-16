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
4. **Наплыв монстров** — по символу карты Мифа: в каждой локации с
   вратами текущего знамения появляется N монстров; если подходящих
   врат нет — открыть 1 врата.
5. **Улики** — выложить новые улики (сколько указано на памятке).
6. **Текст** — Событие (разово, в сброс) / Слух / Процесс (остаётся).

Безысходность (doom):
- повышение → жетон к нулю; понижение → от нуля;
- достиг нуля → Древний пробуждается;
- после пробуждения doom не может снижаться.

Модуль чистый: меняет Game.state в памяти, без сохранения в БД и
broadcast (это делают сервисы).
"""

from __future__ import annotations

import json
import random
from enum import Enum
from functools import lru_cache
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from apps.game.engine import effect_hooks
from apps.game.engine.effects import EffectContext
from apps.game.models import Card, Game
from apps.game.engine.state import (
    investigator_count,
    load_game_state,
    save_game_state,
)
from apps.game.engine.state_models import ClueOnBoard, GameState, Gate, Monster
from apps.game.engine.state_models import MythosCardRef, OngoingCard
from apps.game.engine.results import (
    CluesResult,
    DoomResult,
    GateResult,
    MythosCardInfo,
    OmenResult,
    ReckoningResult,
    ResolveMythosResult,
    SurgeResult,
)
from apps.game.engine.traits import MYTHOS_KINDS, MythosKind
from apps.game.engine.triggers import EffectTrigger

# Знаки (символы) круга знамений. Порядок — по часовой стрелке.
# Жетон знамений двигается по кругу; у врат тоже есть знак.
OMEN_SYMBOLS = ("зелёный", "синий", "красный", "синий")

# data/mythos_symbols.json — card_id → [omen/rec/gate/clue/surge/rum]
MYTHOS_SYMBOLS_PATH = (
    Path(__file__).resolve().parents[5] / "data" / "mythos_symbols.json"
)


class MythosSymbol(str, Enum):
    """Символы/шаги на карте Мифа (классы иконок на arkham.town)."""

    OMEN = "omen"
    RECKONING = "rec"
    GATE = "gate"
    CLUE = "clue"
    SURGE = "surge"
    RUMOR = "rum"


class MythosCardPlan(BaseModel):
    """План розыгрыша карты Мифа: какие шаги указаны на карте."""

    model_config = ConfigDict(extra="allow")

    symbols: list[MythosSymbol] = Field(default_factory=list)


@lru_cache(maxsize=1)
def _load_symbol_map() -> dict[int, tuple[str, ...]]:
    """Читает разметку символов карт Мифа (id → коды) из data/."""
    if not MYTHOS_SYMBOLS_PATH.exists():
        return {}
    raw = json.loads(MYTHOS_SYMBOLS_PATH.read_text(encoding="utf-8"))
    result: dict[int, tuple[str, ...]] = {}
    for key, values in raw.items():
        result[int(key)] = tuple(str(v) for v in values)
    return result


def card_symbols(card: Card) -> list[MythosSymbol]:
    """Символы карты Мифа из `card.data["symbols"]` или data-файла."""
    raw = (card.data or {}).get("symbols")
    if raw is None:
        raw = _load_symbol_map().get(card.external_id, ())
    symbols: list[MythosSymbol] = []
    for value in raw or []:
        try:
            symbol = MythosSymbol(value)
        except ValueError:
            continue
        if symbol not in symbols:
            symbols.append(symbol)
    return symbols


class MythosScaling(BaseModel):
    """Сколько врат/улик/монстров за фазу Мифа при данном числе игроков.

    Значения — с памяток 4001–4004 (`data/cards/core/reference.json`).
    """

    model_config = ConfigDict(frozen=True)

    max_players: int
    gates: int
    clues: int
    monsters: int


# Порог числа игроков → значения (памятки 1–2 / 3–4 / 5–6 / 7–8).
MYTHOS_SCALING = (
    MythosScaling(max_players=2, gates=1, clues=1, monsters=1),
    MythosScaling(max_players=4, gates=1, clues=2, monsters=2),
    MythosScaling(max_players=6, gates=2, clues=3, monsters=2),
    MythosScaling(max_players=8, gates=2, clues=4, monsters=3),
)


def mythos_scaling(game: Game) -> MythosScaling:
    """Масштабирование фазы Мифа по числу сыщиков в партии."""
    n = investigator_count(game)
    for row in MYTHOS_SCALING:
        if n <= row.max_players:
            return row
    return MYTHOS_SCALING[-1]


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
    just_awakened = False
    if new_doom <= 0 and not awakened:
        from apps.game.engine import ancients

        if ancients.defeat_on_zero_doom(ancients.ancient_sheet(game)):
            # Сизигия: безысходность на нуле — сразу поражение (лист не
            # переворачивается; пробуждение у неё по тайнам/жетонам).
            state.outcome = "defeat"
        else:
            state.ancient_awakened = True
            awakened = True
            just_awakened = True
    _save_state(game, state)
    if just_awakened:
        # Древний пробудился: открывается последняя тайна (is_final).
        from apps.game.engine import mysteries

        mysteries.on_awakening(game)

    # Триггеры листа Древнего и прелюдии: ход безысходности и пробуждение.
    current = _state(game)
    doom_ctx = EffectContext(
        doom=current.doom,
        doom_delta=amount,
        doom_elder_tokens=int(
            current.elder_tokens.doom.get(current.doom, 0)),
        awakened=awakened,
    )
    effect_hooks.apply_ancient_trigger(
        game, EffectTrigger.ON_DOOM, ctx=doom_ctx)
    from apps.game.engine import preludes

    preludes.apply_prelude_trigger(
        game, EffectTrigger.ON_DOOM, ctx=doom_ctx)
    if just_awakened:
        _fire_awakening_triggers(game)

    return DoomResult(
        doom=_state(game).doom, awakened=awakened, delta=amount)


def _fire_awakening_triggers(game: Game) -> None:
    """Триггеры пробуждения: лист Древнего и прелюдия партии (on_awakening).

    Контекст: `$ctx.doom` (текущая безысходность), `$ctx.awakened = True`.
    """
    from apps.game.engine import preludes

    current = _state(game)
    awakening_ctx = EffectContext(doom=current.doom, awakened=True)
    effect_hooks.apply_ancient_trigger(
        game, EffectTrigger.ON_AWAKENING, ctx=awakening_ctx)
    preludes.apply_prelude_trigger(
        game, EffectTrigger.ON_AWAKENING, ctx=awakening_ctx)


def awaken(game: Game) -> bool:
    """Переворачивает лист Древнего (op=awaken_ancient; Сизигия).

    Сизигия: «Если в конце фазы Мифа разгаданы 2 тайны или на красном
    делении круга знамений 3 жетона Древних, переверните этот лист и
    выполните то, что описано в разделе «Портал открывается!».

    Ставит `ancient_awakened`, открывает последнюю тайну
    (`mysteries.on_awakening`) и применяет триггеры `on_awakening` листа и
    прелюдии. Возвращает True, если лист перевёрнут этим вызовом; False —
    если Древний уже пробуждён или партия завершена.
    """
    state = _state(game)
    if state.ancient_awakened or state.outcome:
        return False
    state.ancient_awakened = True
    _save_state(game, state)
    from apps.game.engine import mysteries

    mysteries.on_awakening(game)
    _fire_awakening_triggers(game)
    return True


# ---------------------------------------------------------------------------
# Знамение
# ---------------------------------------------------------------------------


def omen_index(game: Game) -> int:
    """Текущая позиция жетона знамений (индекс в OMEN_SYMBOLS)."""
    return int((game.state or {}).get("omen", 0) or 0)


def omen_symbol(game: Game) -> str:
    """Текущий знак (символ) жетона знамений."""
    return OMEN_SYMBOLS[omen_index(game) % len(OMEN_SYMBOLS)]


# Английские алиасы знаков (встречаются в разметке/тестах) → русские.
_SYMBOL_ALIASES = {
    "green": "зелёный",
    "зеленый": "зелёный",
    "blue": "синий",
    "red": "красный",
}


def normalize_symbol(value: str | None, *, omen: str = "") -> str | None:
    """Приводит знак к русскому названию (`зелёный`/`синий`/`красный`).

    Понимает английские алиасы (`green`/`blue`/`red`), «зелёный»/
    «зеленый», а также специальные значения: `"omen"` — текущий знак
    жетона знамений (передаётся в `omen`), `"any"`/пусто — без фильтра.
    Неизвестный знак тоже даёт None (врата с таким знаком не ищем).
    """
    if value is None:
        return None
    key = str(value).strip().lower()
    if not key or key in ("any", "all", "любой"):
        return None
    if key == "omen":
        return omen or None
    key = _SYMBOL_ALIASES.get(key, key)
    if key in ("зелёный", "синий", "красный"):
        return key
    return None


def advance_omen(game: Game, steps: int = 1) -> OmenResult:
    """Сдвигает жетон знамений на steps делений по кругу.

    За каждые открытые врата с тем же знаком, что и НОВОЕ положение
    жетона, повышается безысходность на 1.

    Возвращает `OmenResult` (omen/symbol/doom/gates).
    """
    idx = (omen_index(game) + int(steps)) % len(OMEN_SYMBOLS)
    return set_omen(game, idx, advance_doom=True)


def set_omen(
    game: Game, index: int, *, advance_doom: bool = True
) -> OmenResult:
    """Ставит жетон знамений на деление `index` круга (0..3).

    Используется сдвигом (`advance_omen`) и выбором деления игроком
    (3011 «Доброе предзнаменование»: «переместить жетон знамений на любое
    деление круга по своему выбору, не повышая безысходность» —
    `advance_doom=False`).

    `advance_doom` — повышать ли безысходность за каждые открытые врата с
    тем же знаком, что и НОВОЕ положение жетона (правило «Знамение»).
    Триггеры `on_omen` (лист Древнего, прелюдии) срабатывают всегда: жетон
    переместился. Возвращает `OmenResult` (omen/symbol/doom/gates).
    """
    state = _state(game)
    idx = int(index) % len(OMEN_SYMBOLS)
    state.omen = idx
    _save_state(game, state)

    symbol = OMEN_SYMBOLS[idx]
    matching = [g for g in state.gates if g.symbol == symbol]
    if advance_doom and matching:
        modify_doom(game, len(matching))

    # Триггер листа Древнего и прелюдии: «Когда жетон знамений
    # передвигается на …»
    current = _state(game)
    omen_ctx = EffectContext(
        omen_index=idx,
        omen_symbol=symbol,
        omen_elder_tokens=int(current.elder_tokens.omen.get(idx, 0)),
        doom=current.doom,
    )
    effect_hooks.apply_ancient_trigger(
        game, EffectTrigger.ON_OMEN, ctx=omen_ctx)
    from apps.game.engine import preludes

    preludes.apply_prelude_trigger(
        game, EffectTrigger.ON_OMEN, ctx=omen_ctx)
    return OmenResult(
        omen=idx,
        symbol=symbol,
        doom=_state(game).doom,
        gates=len(matching),
    )


# ---------------------------------------------------------------------------
# Врата
# ---------------------------------------------------------------------------


def _next_token_id(monsters: list[Monster]) -> int:
    return max([m.token_id for m in monsters], default=0) + 1


def open_gate(
    game: Game,
    location: str | None = None,
    *,
    symbol: str | None = None,
    rng: random.Random | None = None,
) -> GateResult:
    """Открывает врата и выкладывает монстра.

    По правилам локацию и знак врат определяет верхний жетон стопки врат
    (`location=None`): если стопка пуста — сброс перемешивается в стопку;
    если пусты и стопка, и сброс — вместо врат +1 безысходность.

    Явная `location` (нестандартный вызов/тесты): если жетон врат этой
    локации есть в стопке/сбросе — берём его (знак с жетона); иначе
    открываем врата без жетона (знак — `symbol` или текущее знамение).
    Если модель жетонов не используется (`state.gate_deck is None`), для
    `location=None` выбирается случайная локация без врат.

    Возвращает `GateResult` (location_id/symbol/monster_token_id/doom).
    """
    from apps.game.engine import tokens

    rng = rng or random.Random()
    state = _state(game)
    token = None
    if state.gate_deck is not None:
        if location is None:
            token = tokens.draw_gate_token(state, rng=rng)
            if token is None:
                res = modify_doom(game, 1)
                return GateResult(location_id="", doom=res.doom)
            location = token.location_id
            symbol = symbol or token.symbol
        else:
            token = tokens.take_matching_gate_token(state, location)
            if token is not None:
                symbol = symbol or token.symbol
            else:
                symbol = symbol or omen_symbol(game)
    else:
        if location is None:
            occupied = {g.location_id for g in state.gates}
            candidates = [
                loc for loc in state.world.keys() if loc not in occupied]
            if not candidates:
                res = modify_doom(game, 1)
                return GateResult(location_id="", doom=res.doom)
            rng.shuffle(candidates)
            location = candidates[0]
        symbol = symbol or omen_symbol(game)

    # Портал в Мир грёз: врата с локации с порталом открываются в
    # локации Мира грёз, указанной на жетоне портала (engine/portals.py).
    from apps.game.engine import portals

    target = portals.portal_target(state, location)
    if target:
        location = target

    state.gates.append(Gate(
        location_id=location, symbol=symbol,
        token_location_id=(
            token.location_id if token is not None else None),
    ))

    # С вратами приходит монстр
    monsters = _load_monsters(state)
    token_id = _next_token_id(monsters)
    monster = _make_monster(game, token_id, location, rng=rng)
    monsters.append(monster)
    state.monsters = _dump_monsters(monsters)
    _save_state(game, state)

    # «Когда этот монстр выкладывается на поле…»
    from apps.game.engine import effect_hooks

    effect_hooks.apply_monster_spawn(game, monster, rng=rng)

    # Триггер активных карт Мифа: «Когда открываются врата …»
    effect_hooks.apply_ongoing_trigger(
        game, EffectTrigger.ON_GATE_OPEN,
        ctx=EffectContext(
            rng=rng, location=location, symbol=symbol,
            doom=int(_state(game).doom)),
    )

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

    При исчерпании сброс перемешивается и становится колодой
    (`Deck.take_top`). Возвращает Card или None, если колода пуста.
    """
    rng = rng or random.Random()
    state = _state(game)
    deck = state.monster_deck
    card_id = deck.take_top(rng)
    if card_id is None:
        return None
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
    ужаса/ущерба (horror/damage) — из `data/monster_checks.json` по
    `external_id` (или `card.data["checks"]` для тестов/разметки).
    Если колода пуста — монстр-заглушка без карты.
    """
    card = _draw_monster_card(game, rng=rng)
    if card is None:
        return Monster(token_id=token_id, name="Монстр", location_id=location)
    meta = (card.data or {}).get("meta", {}) or {}
    from apps.game.engine.state import monster_checks, parse_toughness
    toughness = parse_toughness(meta.get("Стойкость", "1"), game)
    horror, damage = monster_checks(card)
    monster = Monster(
        token_id=token_id,
        card_id=card.id,
        name=card.name,
        location_id=location,
        toughness=toughness,
        horror=horror,
        damage=damage,
    )
    # Устойчивость монстра (текст оборота карты)
    from apps.game.engine.state import apply_monster_resistances

    apply_monster_resistances(monster, card)
    # Культист использует статы из панели «Культисты» листа Древнего.
    from apps.game.engine import ancients

    return ancients.apply_cultist_panel(monster, game)


# ---------------------------------------------------------------------------
# Наплыв монстров
# ---------------------------------------------------------------------------


def monster_surge(
    game: Game, *, rng: random.Random | None = None
) -> SurgeResult:
    """Наплыв: в каждую локацию с вратами текущего знака приходит N монстров.

    N — по памятке (1–2 игрока: 1; 3–6: 2; 7–8: 3). Если подходящих
    врат нет — вместо наплыва открываются 1 врата (по правилам).

    Возвращает `SurgeResult` (symbol/spawned/gate).
    """
    state = _state(game)
    symbol = omen_symbol(game)
    scaling = mythos_scaling(game)
    gates = [g for g in state.gates if g.symbol == symbol]

    monsters = _load_monsters(state)
    spawned: list[int] = []
    new_monsters: list[Monster] = []
    for gate in gates:
        for _ in range(scaling.monsters):
            token_id = _next_token_id(monsters)
            monster = _make_monster(game, token_id, gate.location_id, rng=rng)
            monsters.append(monster)
            new_monsters.append(monster)
            spawned.append(token_id)

    if not gates:
        # Нет подходящих врат — открываем 1 врата (с монстром).
        gate = _open_random_gate(game, rng=rng)
        if gate is not None and gate.monster_token_id is not None:
            spawned.append(gate.monster_token_id)
        return SurgeResult(symbol=symbol, spawned=spawned, gate=gate)

    state.monsters = _dump_monsters(monsters)
    _save_state(game, state)

    # «Когда этот монстр выкладывается на поле…»
    from apps.game.engine import effect_hooks

    for monster in new_monsters:
        effect_hooks.apply_monster_spawn(game, monster, rng=rng)

    return SurgeResult(symbol=symbol, spawned=spawned)


def surge_in_location(
    game: Game, location: str, *, rng: random.Random | None = None
) -> SurgeResult:
    """Наплыв монстров в одну локацию (слух 3057 «Призванные в наш мир»).

    В отличие от `monster_surge` (по монстру в каждую локацию с вратами
    текущего знака) выкладывает монстров по памятке фазы Мифа
    (`mythos_scaling`: 1–2 игрока — 1; 3–6 — 2; 7–8 — 3) в указанную
    локацию. Врата не открываются, даже если врат нет.

    Параметры:
        game — партия;
        location — id локации, куда приходит наплыв;
        rng — источник случайности (выбор карт монстров).

    Возвращает `SurgeResult` (symbol/spawned); у каждого монстра
    срабатывает триггер `on_spawn`.
    """
    state = _state(game)
    scaling = mythos_scaling(game)
    monsters = _load_monsters(state)
    spawned: list[int] = []
    new_monsters: list[Monster] = []
    for _ in range(scaling.monsters):
        token_id = _next_token_id(monsters)
        monster = _make_monster(game, token_id, location, rng=rng)
        monsters.append(monster)
        new_monsters.append(monster)
        spawned.append(token_id)

    state.monsters = _dump_monsters(monsters)
    _save_state(game, state)

    # «Когда этот монстр выкладывается на поле…»
    from apps.game.engine import effect_hooks

    for monster in new_monsters:
        effect_hooks.apply_monster_spawn(game, monster, rng=rng)

    return SurgeResult(symbol=omen_symbol(game), spawned=spawned)


# ---------------------------------------------------------------------------
# Улики
# ---------------------------------------------------------------------------


def place_clues(
    game: Game, count: int | None = None, *, rng: random.Random | None = None
) -> CluesResult:
    """Выкладывает улики из банка жетонов (лицо жетона → локация).

    `count` по умолчанию — значение с памятки для числа игроков.
    Каждая улика вытягивает жетон из банка и кладётся в локацию с его
    лица. Если банк и сброс пусты — локацию выбирает ведущий
    (`pending kind="location"`; `pending_ids` в результате). Если модель
    жетонов не используется (`state.clue_deck is None`) — прежнее
    поведение: случайные локации без улики.

    Возвращает `CluesResult` (placed — id локаций, pending_ids).
    """
    from apps.game.engine import tokens

    if count is None:
        count = mythos_scaling(game).clues
    rng = rng or random.Random()
    state = _state(game)
    if state.clue_deck is not None:
        placed: list[str] = []
        pending_ids: list[str] = []
        for _ in range(max(0, int(count))):
            current = _state(game)
            token = tokens.draw_clue_token(current, rng=rng)
            if token is not None:
                current.clues_on_board.append(ClueOnBoard(
                    location_id=token.location_id,
                    token_location_id=token.location_id,
                ))
                _save_state(game, current)
                placed.append(token.location_id)
                continue
            # Жетонов нет ни в банке, ни в сбросе — выбирает ведущий.
            pending = lead_location_pending(
                game,
                prompt=(
                    "Жетонов улик не осталось: выберите локацию для улики"),
                steps=[{
                    "op": "place_clue",
                    "location": "$choice.location",
                    "from_bank": False,
                }],
            )
            if pending is not None:
                pending_ids.append(pending.id)
        return CluesResult(placed=placed, pending_ids=pending_ids)

    # Legacy (state без модели жетонов): случайные локации без улики.
    clues = list(state.clues_on_board)
    occupied = {c.location_id for c in clues}
    candidates = [loc for loc in _locations(game) if loc not in occupied]
    rng.shuffle(candidates)
    placed = []
    for loc in candidates[:count]:
        clues.append(ClueOnBoard(location_id=loc))
        placed.append(loc)
    state.clues_on_board = clues
    _save_state(game, state)
    return CluesResult(placed=placed)


def lead_location_pending(
    game: Game,
    *,
    prompt: str = "",
    steps: list[dict[str, Any]] | None = None,
):
    """Pending-выбор локации ведущим сыщиком (когда жетонов улик нет).

    Варианты — все локации карты мира; отложенные `steps` применяются с
    `$choice.location`. Возвращает PendingChoice (или None, если нет
    ведущего/локаций).
    """
    from apps.game.engine import reactions

    state = _state(game)
    lead_id = getattr(game, "lead_investigator_id", None)
    if lead_id not in state.investigators:
        lead_id = min(state.investigators) if state.investigators else None
    if lead_id is None:
        return None
    options = list(state.world.keys())
    if not options:
        return None
    return reactions.build_location_pending(
        game, player_id=int(lead_id), options=options,
        steps=list(steps or []), prompt=prompt, location=None,
    )


def random_location(
    game: Game, *, rng: random.Random | None = None
) -> str | None:
    """Случайная локация по правилу «Случайные локации».

    Сбрасывает верхний жетон улики из банка (лицом вверх в сброс) и
    возвращает локацию с его лица. None — банк и сброс пусты (локацию
    выбирает ведущий; см. `lead_location_pending`).
    """
    from apps.game.engine import tokens

    rng = rng or random.Random()
    state = _state(game)
    if state.clue_deck is None:
        locs = list(state.world.keys())
        if not locs:
            return None
        rng.shuffle(locs)
        return locs[0]
    token = tokens.draw_clue_token(state, rng=rng)
    if token is None:
        return None
    state.clue_deck.discard.append(token)
    _save_state(game, state)
    return token.location_id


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
    """Тип карты Мифа (`meta["Признак"]`): Событие / Процесс / Процесс — слух.

    Значения — `traits.MythosKind`. Неизвестное или пустое значение
    трактуется как «Событие» (разовая карта).
    """
    meta = (card.data or {}).get("meta", {}) or {}
    raw = str(meta.get("Признак") or "").strip()
    if raw in MYTHOS_KINDS:
        return raw
    return MythosKind.EVENT.value


def resolve_mythos(
    game: Game,
    *,
    rng: random.Random | None = None,
) -> ResolveMythosResult:
    """Разыгрывает верхнюю карту Мифа по её символам.

    Набор шагов зависит от карты (символы на её лице):
    `omen` — сдвиг знамения; `rec` — Расплата; `gate` — открыть врата;
    `surge` — наплыв монстров; `clue` — выложить улики. Текст карты
    разыгрывается всегда (эффект `on_mythos`, если размечен).

    Возвращает `ResolveMythosResult` (вложенные модели omen/reckoning/
    gates/surge/clues + card/text/log/effect_errors).
    Меняет Game.state в памяти; сохранение и broadcast — в сервисе.
    """
    rng = rng or random.Random()
    entry = _draw_mythos_card(game)
    if entry is None:
        raise MythosError("Колода мифов исчерпана")

    card = Card.objects.filter(id=entry.card_id).first()
    if card is None:
        raise MythosError(f"Карта Мифа {entry.card_id} не найдена")

    symbols = card_symbols(card)
    symbol_set = set(symbols)
    state = _state(game)

    # 1) Знамение — только если символ есть на карте.
    if MythosSymbol.OMEN in symbol_set:
        omen = advance_omen(game, 1)
    else:
        omen = OmenResult(
            omen=state.omen,
            symbol=omen_symbol(game),
            doom=state.doom,
        )

    # 2) Расплата — только по символу.
    if MythosSymbol.RECKONING in symbol_set:
        reckoning = effect_hooks.apply_reckoning(game, rng=rng)
    else:
        reckoning = ReckoningResult()

    scaling = mythos_scaling(game)

    # 3) Врата — только по символу (сколько указано на памятке).
    gates: list[GateResult] = []
    if MythosSymbol.GATE in symbol_set:
        for _ in range(scaling.gates):
            gate = _open_random_gate(game, rng=rng)
            if gate is not None and gate.location_id:
                gates.append(gate)

    # 4) Наплыв — только по символу.
    if MythosSymbol.SURGE in symbol_set:
        surge = monster_surge(game, rng=rng)
    else:
        surge = SurgeResult(symbol=omen_symbol(game), spawned=[])

    # 5) Улики — только по символу.
    if MythosSymbol.CLUE in symbol_set:
        clues = place_clues(game, scaling.clues, rng=rng)
    else:
        clues = CluesResult()

    # 6) Текст карты (эффект on_mythos) — всегда.
    # В контексте `player_id` — ведущий сыщик: карты вида «Ведущий сыщик
    # берёт …» адресуются `target: "self"`, а «Каждый сыщик …» обходят
    # всех через `for_each_investigator`.
    # ВНИМАНИЕ: `location` в on_mythos НЕ заполняется (пустая): от неё
    # зависит «своя локация» в `count`/`discard_gates` без параметров
    # (3023/3035). Локацию ведущего для «в локацию с ведущим сыщиком»
    # (3167) даёт `spawn_monster` с `player_id` (по умолчанию —
    # `ctx.player_id`).
    kind = _card_kind(card)
    lead_id = game.lead_investigator_id
    ctx = EffectContext(
        rng=rng,
        mythos_kind=kind,
        player_id=int(lead_id) if lead_id else None,
        # Текущее знамение — для текстов вида «если символ на сброшенных
        # вратах отличается от текущего знамения» (3033 «То, что гложет»)
        omen_symbol=omen.symbol,
        omen_index=omen.omen,
    )
    res = effect_hooks.apply_card_effect(
        game, card, player_id=0, trigger=EffectTrigger.ON_MYTHOS, side=0, ctx=ctx
    )

    # Слух/Процесс остаются в игре, Событие — в сброс
    if kind in (MythosKind.PROCESS.value, MythosKind.RUMOR.value):
        _register_ongoing(game, card, kind, rng=rng)

    return ResolveMythosResult(
        card=MythosCardInfo(
            id=card.id,
            name=card.name,
            kind=kind,
            symbols=[s.value for s in symbols],
        ),
        omen=omen,
        reckoning=reckoning,
        gates=gates,
        surge=surge,
        clues=clues,
        text=_card_text(card),
        log=res.log,
        effect_errors=[res.error] if res.error else [],
    )


def _open_random_gate(
    game: Game, *, rng: random.Random | None = None
) -> GateResult:
    """Открывает врата по правилам: локацию определяет жетон врат.

    Обёртка над `open_gate(game, None)`: при пустых стопке и сбросе
    врат повышается безысходность (GateResult с пустой локацией).
    """
    return open_gate(game, None, rng=rng)


def _register_ongoing(
    game: Game, card: Card, kind: str, *, rng=None
) -> None:
    """Регистрирует Слух/Процесс как активную карту Мифа.

    Делегирует в `ongoing.register_ongoing`: слух кладётся в
    `state["rumors"]` (с локацией, распарсенной из текста), процесс — в
    `state["processes"]`, затем применяется триггер `on_enter`
    («Когда эта карта входит в игру, …»).
    """
    from apps.game.engine import ongoing

    ongoing.register_ongoing(game, card, kind, rng=rng)


def _card_text(card: Card) -> str:
    """Текст лицевой стороны карты Мифа (для лога/UI)."""
    sides = (card.data or {}).get("sides") or []
    if not sides:
        return ""
    return sides[0].get("body_text", "") or ""
