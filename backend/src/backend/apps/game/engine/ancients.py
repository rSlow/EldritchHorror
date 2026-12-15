"""Лист Древнего (Ancient Sheet): модель данных, культисты, жетоны.

Данные листа лежат в `game.ancient.data["ancient"]` (парсер
`parse_cards._parse_ancient`):

- `doom` — стартовая безысходность;
- `epithet`, `lore` — тексты листа;
- `abilities` — правила Древнего (победа, пробуждение, [Расплата] …);
- `panels.setup` — текст сетапа партии (`on_start` разметка листа);
- `panels.cultists` — панель «Культисты»: статы монстра «Культист»;
- `panels.mythos_deck` — таблица колоды мифов (читает services);
- `awakening` — текст оборота листа (пробуждение: title/text/defeat).

Про культистов: у всех Древних в колоде монстров есть только «Культист»
(карта 3601 и аналоги: «Используйте информацию в графе «Культисты» на
листе Древнего»). Поэтому статы монстра «Культист» (стойкость, ужас,
ущерб) берутся из `panels.cultists` — `apply_cultist_panel`.

Жетоны Древних (`Game.state["elder_tokens"]` — `ElderTokensState`):
кладутся на деления круга знамений (индекс деления), на деления шкалы
безысходности (значение шкалы), в локации поля и «ваши жетоны Древних» у
сыщика; жетоны рассудка лежат на листе Древнего (`sheet_sanity`).
"""

from __future__ import annotations

import re

from pydantic import BaseModel, ConfigDict, Field

from apps.game.engine.state_models import (
    SKILL_NAMES,
    GameState,
    Monster,
    MonsterCheck,
)
from apps.game.models import Card, Game

# Имя монстра-культиста в колоде монстров
CULTIST_NAME = "Культист"

# Проверка культиста: «[Воля] −1», «[Сила] +1», «[Внимание] −1» и т.п.
_CULTIST_CHECK_RE = re.compile(
    r"\[\s*([^\]]+?)\s*\]\s*([+−-]\s*\d+)?"
)
# Правило Сизигии: «Если безысходность снижается до 0, сыщики проиграли.»
_DEFEAT_ON_ZERO_RE = re.compile(
    r"безысходност\w*\s+снижается\s+до\s+0,\s*сыщики\s+проиграли",
    re.IGNORECASE,
)


class CultistCheck(BaseModel):
    """Строка проверки культиста из панели (сырой текст: «[Воля] −1» / «2»)."""

    model_config = ConfigDict(extra="allow")

    check: str = ""
    value: str = ""


class CultistPanel(BaseModel):
    """Панель «Культисты» листа Древнего (`panels.cultists`)."""

    model_config = ConfigDict(extra="allow")

    toughness: str = "1"
    checks: list[CultistCheck] = Field(default_factory=list)
    text: str = ""


class AwakeningInfo(BaseModel):
    """Оборот листа Древнего (пробуждение): заголовок, текст, поражение."""

    model_config = ConfigDict(extra="allow")

    title: str = ""
    text: str = ""
    defeat: str = ""


class AncientSheet(BaseModel):
    """Разобранный лист Древнего партии (`game.ancient.data["ancient"]`)."""

    model_config = ConfigDict(extra="allow")

    card_id: int | None = None
    name: str = ""
    doom: int = 0
    epithet: str = ""
    lore: str = ""
    abilities: list[str] = Field(default_factory=list)
    setup: str = ""
    cultists: CultistPanel | None = None
    awakening: AwakeningInfo | None = None


def parse_sheet(card: Card | None) -> AncientSheet | None:
    """Собирает `AncientSheet` из карты листа Древнего.

    Возвращает None, если карты нет или в `card.data` нет блока `ancient`.
    """
    if card is None:
        return None
    raw = (card.data or {}).get("ancient")
    if not isinstance(raw, dict) or not raw:
        return None
    panels = raw.get("panels") or {}
    cultists_raw = panels.get("cultists")
    cultists = (
        CultistPanel.model_validate(cultists_raw)
        if isinstance(cultists_raw, dict) else None
    )
    awakening_raw = raw.get("awakening")
    awakening = (
        AwakeningInfo.model_validate(awakening_raw)
        if isinstance(awakening_raw, dict) else None
    )
    try:
        doom = int(raw.get("doom") or 0)
    except (TypeError, ValueError):
        doom = 0
    return AncientSheet(
        card_id=card.id,
        name=card.name,
        doom=doom,
        epithet=str(raw.get("epithet") or ""),
        lore=str(raw.get("lore") or ""),
        abilities=[str(a) for a in (raw.get("abilities") or [])],
        setup=str(panels.get("setup") or ""),
        cultists=cultists,
        awakening=awakening,
    )


def ancient_sheet(game: Game) -> AncientSheet | None:
    """Лист Древнего партии (None, если Древний не выбран/нет данных)."""
    return parse_sheet(getattr(game, "ancient", None))


def awakening_info(game: Game) -> AwakeningInfo | None:
    """Текст оборота листа Древнего (пробуждение) или None."""
    sheet = ancient_sheet(game)
    return sheet.awakening if sheet is not None else None


def defeat_on_zero_doom(sheet: AncientSheet | None) -> bool:
    """Правило «безысходность снизилась до 0 — сыщики проиграли» (Сизигия).

    Если у Древнего в способностях есть такая фраза, обнуление
    безысходности НЕ пробуждает его, а сразу приносит поражение
    (см. `mythos.modify_doom`).
    """
    if sheet is None:
        return False
    return any(
        _DEFEAT_ON_ZERO_RE.search(text or "") for text in sheet.abilities
    )


# ---------------------------------------------------------------------------
# Панель «Культисты» (статы монстра «Культист»)
# ---------------------------------------------------------------------------


def _parse_cultist_check(
    raw_check: str, raw_value: str
) -> MonsterCheck | None:
    """Разбирает строку проверки культиста в `MonsterCheck`.

    Формат панели: `{"check": "[Воля] −1", "value": "2"}` — навык с
    модификатором и количество потери при провале. Возвращает None:
    - «—» — проверки нет;
    - «*» — динамическая величина (панель Сизигии/Ньярлатхотепа,
      размечается текстом панели, а не числом).
    """
    check = (raw_check or "").strip()
    value = (raw_value or "").strip()
    if not check or check in ("—", "-", "–"):
        return None
    match = _CULTIST_CHECK_RE.search(check)
    if not match:
        return None
    skill = match.group(1).strip()
    if skill not in SKILL_NAMES:
        return None
    modifier = 0
    if match.group(2):
        raw_mod = match.group(2).replace("−", "-").replace(" ", "")
        try:
            modifier = int(raw_mod)
        except ValueError:
            modifier = 0
    if not re.fullmatch(r"-?\d+", value):
        # «*» — динамическая величина (ужас равен числу жетонов Древних и т.п.)
        return None
    return MonsterCheck(skill=skill, modifier=modifier, amount=int(value))


def cultist_checks(
    game: Game,
) -> tuple[MonsterCheck | None, MonsterCheck | None]:
    """Проверки ужаса/ущерба культиста из панели листа Древнего.

    Возвращает `(horror, damage)`; None — проверки нет («—» или «*»).
    """
    sheet = ancient_sheet(game)
    if sheet is None or sheet.cultists is None:
        return None, None
    checks = sheet.cultists.checks
    horror = (
        _parse_cultist_check(checks[0].check, checks[0].value)
        if len(checks) > 0 else None
    )
    damage = (
        _parse_cultist_check(checks[1].check, checks[1].value)
        if len(checks) > 1 else None
    )
    return horror, damage


def cultist_toughness(game: Game) -> int:
    """Стойкость культиста из панели листа Древнего (`parse_toughness`)."""
    from apps.game.engine.state import parse_toughness

    sheet = ancient_sheet(game)
    raw = sheet.cultists.toughness if (
        sheet is not None and sheet.cultists is not None) else "1"
    return parse_toughness(raw, game)


def is_cultist_name(name: str) -> bool:
    """Имя монстра — «Культист»."""
    return (name or "").strip().lower() == CULTIST_NAME.lower()


def apply_cultist_panel(monster: Monster, game: Game) -> Monster:
    """Подменяет статы монстра «Культист» панелью листа Древнего.

    У всех Древних в колоде монстров есть только «Культист»; его
    стойкость/ужас/ущерб указаны на листе Древнего (панель «Культисты»).
    Не-культист возвращается без изменений.
    """
    if not is_cultist_name(monster.name):
        return monster
    monster.toughness = cultist_toughness(game)
    horror, damage = cultist_checks(game)
    monster.horror = horror
    monster.damage = damage
    return monster


# ---------------------------------------------------------------------------
# Жетоны Древних и жетоны рассудка на листе
# ---------------------------------------------------------------------------


def omen_indices_for_symbol(symbol: str) -> list[int]:
    """Индексы делений круга знамений с данным символом (синий — два)."""
    from apps.game.engine.mythos import OMEN_SYMBOLS

    wanted = str(symbol).strip().lower()
    return [
        i for i, sym in enumerate(OMEN_SYMBOLS)
        if sym.lower() == wanted
    ]


def _as_int(value, default: int = 0) -> int:
    """Приводит значение к int (иначе default)."""
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _omen_targets(
    tokens, division: int | None, symbol: str | None
) -> list[int]:
    """Деления круга знамений для операции с жетонами.

    `division` — конкретный индекс; `symbol` — все деления с символом
    («синий» — оба синих деления); ничего не задано — все деления с
    жетонами.
    """
    if division is not None:
        return [int(division)]
    if symbol:
        return omen_indices_for_symbol(symbol)
    return list(tokens.omen.keys())


def add_elder_tokens(
    state: GameState,
    *,
    place: str,
    count: int = 1,
    division: int | None = None,
    symbol: str | None = None,
    doom_value: int | None = None,
    location: str = "",
    player_id: int | None = None,
    card_id: int | None = None,
) -> int:
    """Кладёт жетоны Древних в указанное место (меняет state в памяти).

    `place`:
    - "omen" — круг знамений: `division` (индекс деления) или `symbol`
      («зелёный»/«синий»/«красный» — жетоны кладутся на КАЖДОЕ деление
      с этим символом, напр. «на каждое синее деление»);
    - "doom" — деление шкалы безысходности `doom_value`;
    - "location" — локация поля `location`;
    - "investigator" — «ваши жетоны Древних» у сыщика `player_id`;
    - "ongoing" — активная карта Мифа (слух/процесс) `card_id`
      (`OngoingCard.tokens.elder`; «положите 1 жетон Древних на эту
      карту»).

    Возвращает, сколько жетонов положено.
    """
    tokens = state.elder_tokens
    n = max(0, _as_int(count, 0))
    if n <= 0:
        return 0
    if place == "omen":
        indices = _omen_targets(tokens, division, symbol)
        if not indices:
            return 0
        for idx in indices:
            tokens.omen[int(idx)] = tokens.omen.get(int(idx), 0) + n
        return n * len(indices)
    if place == "doom":
        if doom_value is None:
            return 0
        key = int(doom_value)
        tokens.doom[key] = tokens.doom.get(key, 0) + n
        return n
    if place == "location":
        if not location:
            return 0
        tokens.locations[str(location)] = (
            tokens.locations.get(str(location), 0) + n)
        return n
    if place == "investigator":
        if player_id is None:
            return 0
        pid = int(player_id)
        tokens.investigators[pid] = tokens.investigators.get(pid, 0) + n
        return n
    if place == "ongoing":
        from apps.game.engine import ongoing as ongoing_mod

        if card_id is None:
            return 0
        entry = ongoing_mod.find_ongoing(state, int(card_id))
        if entry is None:
            return 0
        entry.tokens.elder = int(entry.tokens.elder) + n
        return n
    raise ValueError(f"Неизвестное место жетона Древних: {place}")


def remove_elder_tokens(
    state: GameState,
    *,
    place: str,
    count: int = 1,
    all: bool = False,
    division: int | None = None,
    symbol: str | None = None,
    doom_value: int | None = None,
    location: str = "",
    player_id: int | None = None,
    card_id: int | None = None,
) -> int:
    """Снимает жетоны Древних (меняет state в памяти).

    Параметры те же, что у `add_elder_tokens`. `count` — сколько снять с
    каждого подходящего места; `all=True` — снять все подходящие жетоны.
    Возвращает, сколько жетонов снято.
    """
    tokens = state.elder_tokens
    n = max(0, _as_int(count, 0))

    def _take(mapping, key, *, is_int: bool) -> int:
        key = int(key) if is_int else str(key)
        have = mapping.get(key, 0)
        take = have if all else min(have, n)
        if take <= 0:
            return 0
        left = have - take
        if left > 0:
            mapping[key] = left
        else:
            mapping.pop(key, None)
        return take

    if place == "omen":
        indices = _omen_targets(tokens, division, symbol)
        return sum(_take(tokens.omen, idx, is_int=True) for idx in indices)
    if place == "doom":
        if doom_value is None:
            return 0
        return _take(tokens.doom, doom_value, is_int=True)
    if place == "location":
        if not location:
            return 0
        return _take(tokens.locations, location, is_int=False)
    if place == "investigator":
        if player_id is None:
            return 0
        return _take(tokens.investigators, player_id, is_int=True)
    if place == "ongoing":
        from apps.game.engine import ongoing as ongoing_mod

        if card_id is None:
            return 0
        entry = ongoing_mod.find_ongoing(state, int(card_id))
        if entry is None:
            return 0
        have = int(entry.tokens.elder)
        take = have if all else min(have, n)
        if take <= 0:
            return 0
        entry.tokens.elder = have - take
        return take
    raise ValueError(f"Неизвестное место жетона Древних: {place}")


def count_elder_tokens(
    state: GameState,
    *,
    place: str,
    division: int | None = None,
    symbol: str | None = None,
    doom_value: int | None = None,
    location: str = "",
    player_id: int | None = None,
    card_id: int | None = None,
) -> int:
    """Сколько жетонов Древних в указанном месте/местах.

    Для "omen" можно указать `division` (индекс), `symbol` (сумма по
    всем делениям с символом) или ничего (все деления). Для "doom" —
    `doom_value` или все деления; для "location"/"investigator" —
    конкретное место или все.
    """
    tokens = state.elder_tokens
    if place == "omen":
        if division is not None:
            return tokens.omen.get(int(division), 0)
        if symbol:
            return sum(
                tokens.omen.get(i, 0)
                for i in omen_indices_for_symbol(symbol)
            )
        return sum(tokens.omen.values())
    if place == "doom":
        if doom_value is None:
            return sum(tokens.doom.values())
        return tokens.doom.get(int(doom_value), 0)
    if place == "location":
        if not location:
            return sum(tokens.locations.values())
        return tokens.locations.get(str(location), 0)
    if place == "investigator":
        if player_id is None:
            return sum(tokens.investigators.values())
        return tokens.investigators.get(int(player_id), 0)
    if place == "ongoing":
        from apps.game.engine import ongoing as ongoing_mod

        if card_id is not None:
            entry = ongoing_mod.find_ongoing(state, int(card_id))
            return int(entry.tokens.elder) if entry is not None else 0
        return sum(
            int(e.tokens.elder)
            for e in ongoing_mod.ongoing_entries(state)
        )
    raise ValueError(f"Неизвестное место жетона Древних: {place}")


def modify_sheet_tokens(
    state: GameState, *, kind: str = "sanity", amount: int = 1
) -> int:
    """Меняет жетоны на листе Древнего (пока только «sanity» — рассудок).

    `amount` может быть отрицательным; значение не опускается ниже 0.
    Возвращает новое количество жетонов этого вида на листе.
    """
    if kind != "sanity":
        raise ValueError(f"Неизвестный вид жетонов на листе: {kind}")
    tokens = state.elder_tokens
    tokens.sheet_sanity = max(
        0, int(tokens.sheet_sanity) + _as_int(amount, 0))
    return int(tokens.sheet_sanity)


def count_sheet_tokens(state: GameState, *, kind: str = "sanity") -> int:
    """Сколько жетонов данного вида лежит на листе Древнего."""
    if kind != "sanity":
        raise ValueError(f"Неизвестный вид жетонов на листе: {kind}")
    return int(state.elder_tokens.sheet_sanity)
