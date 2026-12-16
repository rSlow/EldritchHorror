"""Структура игрового состояния партии.

Полное состояние хранится в Game.state (JSON). Здесь описано, как оно
устроено, и хелперы для инициализации/чтения/изменения.

Почему JSON, а не отдельные таблицы:
- состояние сложное и динамическое (колоды, инвентарь, эффекты);
- его нужно целиком сохранять/восстанавливать при паузе;
- структура будет меняться по мере разработки — JSON гибче.

Структура Game.state:
{
    "mythos_deck": [...],        # собранная колода мифов
    "mythos_index": 0,           # текущая позиция в колоде
    "investigators": {           # состояние сыщиков по player_id
        "<player_id>": {
            "card_id": 1,                 # id листа сыщика
            "name": "Акачи Оньеле",
            "location_id": "south-africa",   # id локации (имя — в world)
            "health": 5,                  # текущее здоровье
            "max_health": 5,              # максимум здоровья
            "sanity": 7,                  # текущий рассудок
            "max_sanity": 7,              # максимум рассудка
            "skills": {                   # базовые навыки
                "Знания": 3, "Общение": 2, "Внимание": 2,
                "Сила": 2, "Воля": 4
            },
            "skill_tokens": {             # жетоны навыков: +1/+2/−1/−2
                "Знания": 0, ...
            },
            "temp_skill_modifiers": {},   # временные модификаторы (действие)
            "skill_modifiers": {          # зеркало нетто (жетон + временный)
                "Знания": 0, ...
            },
            "inventory": {                # инвентарь
                "assets": [],             # активы (обычные/уникальные)
                "spells": [],             # заклинания (чары/ритуалы/ауры)
                "artifacts": [],          # артефакты
                "conditions": [],         # состояния
                "tickets": [],            # билеты (до 2)
                "clues": 0,               # улики (счётчик)
                "focus": 0,               # собранность (жетоны)
                "resources": 0            # ресурсы
            },
            "defeated": false,            # выбыл (смерть/безумие)
            "delayed": false              # задержан (пропускает ход)
        }
    },
    "doom": 15,                  # трек безысходности
    "rumors": [],                # активные слухи
    "gates": [],                 # открытые врата
    "monsters": [],              # монстры на поле
    "clues_on_board": [],        # улики на поле
    "expedition": {"location": "cairo"},  # жетон экспедиции (id)
    "world": {                   # карта мира: индекс по id локации
        "arkham": {"id": "arkham", "name": "Аркхэм", "type": "city", ...}
    },
    "encounter_decks": {         # перемешанные колоды контактов
        "america": {"cards": [id, ...], "discard": []},
        ...
    }
}
"""

from __future__ import annotations

import json
import random
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

from django.db.models import Q

from apps.game.engine import traits
from apps.game.engine import world as world_mod
from apps.game.models import Card, Game, Player
from apps.game.engine.state_models import (
    INVENTORY_BUCKETS,
    ClueOnBoard,
    Deck,
    EncounterDeck,
    Expedition,
    GameState,
    Gate,
    InvestigatorState,
    Inventory,
    MonsterCheck,
    MythosCardRef,
    Skill,
)

# data/monster_checks.json — external_id → {horror/damage: {skill,modifier,amount}}
MONSTER_CHECKS_PATH = (
    Path(__file__).resolve().parents[5] / "data" / "monster_checks.json"
)

# Базовые навыки сыщика (порядок важен для UI) — источник: state_models.Skill
SKILL_NAMES = tuple(skill.value for skill in Skill)


# ---------------------------------------------------------------------------
# Колоды контактов
# ---------------------------------------------------------------------------


# Колоды, карты которых фильтруются по Древнему партии (meta.Древний).
ANCIENT_FILTERED_DECKS = frozenset({EncounterDeck.SEARCH, EncounterDeck.SPECIAL})

# Предметные колоды: item_type (DSL) → атрибут GameState
ITEM_DECK_ATTRS = {
    "asset": "asset_deck",
    "artifact": "artifact_deck",
    "spell": "spell_deck",
    "condition": "condition_deck",
    "unique": "unique_deck",
}
# Тип карты → item_type (ключи — значения Card.CardType, чтобы не
# дублировать русские литералы типов карт по коду).
CARD_TYPE_ITEMS = {
    Card.CardType.ASSET.value: "asset",
    Card.CardType.UNIQUE_ASSET.value: "unique",
    Card.CardType.ARTIFACT.value: "artifact",
    Card.CardType.SPELL.value: "spell",
    Card.CardType.CONDITION.value: "condition",
}
# Резерв активов (лицом вверх) по правилам
RESERVE_SIZE = 4


def _deck_card_ids(
    card_type: str,
    expansion_codes: set[str],
    ancient_name: str | None,
    *,
    filter_ancient: bool,
) -> list[int]:
    """Собирает id карт колоды по типу и включённым дополнениям.

    filter_ancient — оставить только карты текущего Древнего (meta.Древний).
    """
    qs = Card.objects.filter(card_type=card_type)
    if expansion_codes:
        qs = qs.filter(expansion__code__in=expansion_codes)
    if filter_ancient and ancient_name:
        qs = qs.filter(ancient=ancient_name)
    return list(qs.values_list("id", flat=True))


def build_encounter_decks(
    game: Game,
    *,
    rng: random.Random | None = None,
) -> dict[EncounterDeck, Deck]:
    """Собирает и перемешивает колоды контактов для партии.

    Берёт карты контактов включённых дополнений, для поисковых/особых —
    только карты текущего Древнего. Каждая колода перемешивается один раз
    (порядок фиксируется в state для паузы/восстановления).

    Возвращает {EncounterDeck: Deck(cards=[id, ...])}.
    Пустые колоды не включаются.
    """
    rng = rng or random.Random()
    expansion_codes = set(game.expansions.values_list("code", flat=True))
    ancient_name = game.ancient.name if game.ancient else None

    decks: dict[EncounterDeck, Deck] = {}
    for deck in EncounterDeck:
        ids = _deck_card_ids(
            deck.card_type,
            expansion_codes,
            ancient_name,
            filter_ancient=deck in ANCIENT_FILTERED_DECKS,
        )
        if not ids:
            continue
        rng.shuffle(ids)
        decks[deck] = Deck(cards=ids)
    return decks


def build_monster_deck(
    game: Game,
    *,
    rng: random.Random | None = None,
) -> Deck:
    """Собирает и перемешивает колоду ОБЫЧНЫХ монстров для партии.

    Только карты типа «Монстр» (эпические сюда НЕ входят — они
    появляются лишь по прямому указанию: слух, тайна, расплата и т.п.).
    Фильтр по текущему Древнему (meta.Древний), если он задан: монстры
    этого Древнего + общие (без привязки).

    Возвращает `Deck(cards=[id, ...])`.
    """
    rng = rng or random.Random()
    expansion_codes = set(game.expansions.values_list("code", flat=True))
    ancient_name = game.ancient.name if game.ancient else None

    qs = Card.objects.filter(card_type=Card.CardType.MONSTER)
    if expansion_codes:
        qs = qs.filter(expansion__code__in=expansion_codes)
    if ancient_name:
        qs = qs.filter(Q(ancient=ancient_name) | Q(ancient__isnull=True) | Q(ancient=""))
    ids = list(qs.values_list("id", flat=True))
    rng.shuffle(ids)
    return Deck(cards=ids)


def build_condition_deck(
    game: Game,
    *,
    rng: random.Random | None = None,
) -> Deck:
    """Собирает и перемешивает колоду состояний для партии.

    Состояния (Долг, Благословение, Проклятие и т.п.) — карты типа
    «Состояние». Когда игра предписывает «возьмите состояние», карта
    тянется из этой колоды (случайная из оставшихся), а не создаётся
    «из воздуха». Фильтр по включённым дополнениям.

    Возвращает `Deck(cards=[id, ...])`.
    """
    rng = rng or random.Random()
    expansion_codes = set(game.expansions.values_list("code", flat=True))

    qs = Card.objects.filter(card_type=Card.CardType.CONDITION.value)
    if expansion_codes:
        qs = qs.filter(expansion__code__in=expansion_codes)
    ids = list(qs.values_list("id", flat=True))
    rng.shuffle(ids)
    return Deck(cards=ids)


def build_item_deck(
    game: Game,
    card_type: str,
    *,
    rng: random.Random | None = None,
) -> Deck:
    """Собирает и перемешивает предметную колоду (по типу карт).

    Активы / уникальные активы / артефакты / заклинания — отдельные колоды,
    фильтр по включённым дополнениям. Возвращает `Deck(cards)`.
    """
    rng = rng or random.Random()
    expansion_codes = set(game.expansions.values_list("code", flat=True))
    qs = Card.objects.filter(card_type=card_type)
    if expansion_codes:
        qs = qs.filter(expansion__code__in=expansion_codes)
    ids = list(qs.values_list("id", flat=True))
    rng.shuffle(ids)
    return Deck(cards=ids)


def build_mystery_deck(
    game: Game,
    *,
    rng: random.Random | None = None,
) -> Deck:
    """Собирает и перемешивает колоду тайн партии.

    Карты типа «Тайна» (`Card.card_type`), только включённые дополнения
    и текущий Древний (`meta.Древний` → `Card.ancient`). Возвращает
    `Deck(cards=[Card.id, ...])` (порядок — порядок вытягивания).
    """
    rng = rng or random.Random()
    expansion_codes = set(game.expansions.values_list("code", flat=True))
    ancient_name = game.ancient.name if game.ancient else None
    ids = _deck_card_ids(
        "Тайна", expansion_codes, ancient_name, filter_ancient=True)
    rng.shuffle(ids)
    return Deck(cards=ids)


def draw_condition(
    game: Game,
    *,
    code: str | None = None,
    subtype: str | None = None,
    rng: random.Random | None = None,
) -> Card | None:
    """Тянет карту состояния из колоды (state["condition_deck"]).

    `code` — код типа состояния (meta.code: "debt", "blessing", "curse", …).
    `subtype` — категория/подтип состояния («Безумие», «Дар», «Соглашение»;
    нормализуется `traits.item_matches`).

    С фильтрами поиск идёт так: колода (сверху вниз), затем сброс; после
    найденной карты колода тасуется (правило «Получение имущества»).
    Без фильтров случайное состояние берётся **снизу** (двусторонняя
    колода). При исчерпании сброс становится новой колодой.
    Возвращает Card или None.
    """
    rng = rng or random.Random()
    state = load_game_state(game)
    deck = state.condition_deck

    def _matches(card: Card | None) -> bool:
        if card is None:
            return False
        if code is not None:
            if (card.data or {}).get("meta", {}).get("code") != code:
                return False
        if subtype and not traits.item_matches(card, subtype):
            return False
        return True

    if code is not None or subtype:
        chosen = None
        # Карты колоды читаем одним запросом (иначе поиск по коду/подтипу
        # делает запрос на каждую просмотренную карту)
        deck_cards = Card.objects.in_bulk([*deck.cards, *deck.discard])
        # 1) колода (сверху вниз)
        for pos, card_id in enumerate(deck.cards):
            card = deck_cards.get(card_id)
            if _matches(card):
                chosen = card
                deck.cards.pop(pos)
                break
        # 2) сброс
        if chosen is None:
            for pos, card_id in enumerate(deck.discard):
                card = deck_cards.get(card_id)
                if _matches(card):
                    chosen = card
                    deck.discard.pop(pos)
                    break
        if chosen is None:
            return None
        # Правило: после поиска по подтипу/имени колода тасуется.
        rng.shuffle(deck.cards)
        save_game_state(game, state)
        return chosen

    card_id = deck.take_bottom(rng)
    save_game_state(game, state)
    return Card.objects.filter(id=card_id).first() if card_id else None


def condition_code(card: Card | None) -> str:
    """Код типа состояния (`Card.data.meta.code`: "debt", "blessing", …)."""
    if card is None:
        return ""
    meta = (card.data or {}).get("meta") or {}
    return str(meta.get("code") or "").strip().lower()


def has_condition_code(game: Game, player_id: int, code: str) -> bool:
    """Есть ли у сыщика состояние с данным кодом типа (`meta.code`).

    В отличие от `Inventory.has_condition(name)` (поиск по ИМЕНИ карты),
    опирается на код типа состояния из данных карты (`"debt"`,
    `"blessing"`, `"curse"`, …) — имя/локализация не важны. Используется
    для правил вида «Если у сыщика уже есть «Долг», он не может взять
    банковскую ссуду».
    """
    inv = get_investigator(game, player_id)
    if inv is None:
        return False
    wanted = str(code or "").strip().lower()
    if not wanted:
        return False
    card_ids: list[int] = []
    for item in inv.inventory.conditions:
        # Сначала сохранённый в состоянии код (быстро, без БД)…
        stored = str(getattr(item, "code", "") or "").strip().lower()
        if stored == wanted:
            return True
        # …затем код карты в БД (состояния, добавленные до появления поля).
        if item.card_id:
            card_ids.append(item.card_id)
    if not card_ids:
        return False
    for card in Card.objects.filter(id__in=card_ids):
        if condition_code(card) == wanted:
            return True
    return False


def is_two_sided_card(card: Card) -> bool:
    """Двусторонняя ли карта (заклинания/состояния/уникальные активы — да)."""
    return len((card.data or {}).get("sides") or []) > 1


def _card_matches(
    card: Card,
    *,
    subtype: str | None = None,
    spell_kind: str | None = None,
    max_cost: int | None = None,
) -> bool:
    """Подходит ли карта под фильтры выдачи предмета.

    `subtype` — признак/категория («Союзник», «оружие», «Ореол», «Задача»);
    `spell_kind` — вид заклинания (Ореол/Чары/Ритуал); `max_cost` — цена
    не выше (для активов). «Задача» — обычный подтип (личное задание):
    отдельного исключения из случайных выдач нет.
    """
    parsed = traits.parse_traits(card.subtype)
    if spell_kind and parsed.spell_kind != spell_kind:
        return False
    if subtype and not parsed.matches(subtype):
        return False
    if max_cost is not None:
        if card.cost is None or int(card.cost) > int(max_cost):
            return False
    return True


# Корзины инвентаря, в которых лежат КАРТЫ (для поиска владельца/деталей).
# Единый источник — `state_models.INVENTORY_BUCKETS`; имя оставлено для
# совместимости (используется в `find_card_owner`).
INVENTORY_CARD_BUCKETS = INVENTORY_BUCKETS


def _remove_card_from_deck(deck: Deck, card_id: int) -> bool:
    """Убирает карту из неоткрытых или сброса. True — найдена."""
    return deck.take_by_id(card_id)


def find_card_owner(game: Game, card_id: int) -> int | None:
    """player_id сыщика, у которого на руках эта карта. None — ни у кого.

    Нужно для правила «Получение определённой карты»: если все экземпляры
    у других сыщиков (в т.ч. побеждённых), карту взять нельзя.
    """
    state = load_game_state(game)
    for pid, inv in state.investigators.items():
        for bucket in INVENTORY_CARD_BUCKETS:
            if any(item.card_id == card_id
                   for item in getattr(inv.inventory, bucket)):
                return int(pid)
    return None


def take_card_from_decks(
    game: Game,
    card: Card,
    *,
    rng: random.Random | None = None,
    refill_reserve: bool = True,
) -> bool:
    """Забирает КОНКРЕТНУЮ карту из колоды/сброса/резерва активов.

    Нужно для `gain_item` по `card_id`/`card_external_id`: иначе карта
    попадёт в инвентарь, оставаясь в колоде (дубль). После поиска карты
    колода тасуется (правило «Получение определённой карты»). Если карта
    ушла из резерва активов, место сразу добирается (правила резерва),
    кроме случая `refill_reserve=False` (например, «Приобретение»).
    Возвращает True, если карта где-то была найдена и убрана.
    """
    rng = rng or random.Random()
    state = load_game_state(game)
    removed = False
    reserve_touched = False
    item_type = CARD_TYPE_ITEMS.get(card.card_type or "")
    # Резерв содержит только обычные активы — не-активы оттуда не берём,
    # даже если в state попал некорректный id.
    if item_type == "asset" and card.id in state.asset_reserve:
        state.asset_reserve.remove(card.id)
        reserve_touched = True
        removed = True
    attr = ITEM_DECK_ATTRS.get(item_type or "")
    deck = getattr(state, attr) if attr else None
    if deck is not None and _remove_card_from_deck(deck, card.id):
        removed = True
        # Правило: после поиска карты колода тасуется.
        rng.shuffle(deck.cards)
    save_game_state(game, state)
    if reserve_touched and refill_reserve:
        refill_asset_reserve(game, rng=rng)
    return removed


def take_card_copy_by_name(
    game: Game, card: Card, *, rng: random.Random | None = None
) -> Card | None:
    """Берёт ДРУГУЮ копию карты по имени: резерв → колода → сброс.

    Нужно, когда конкретный экземпляр недоступен (например, у другого
    сыщика), но в колодах есть другая копия той же карты. Резерв — только
    для обычных активов; после найденной карты колода тасуется, резерв
    добирается. Возвращает Card или None.
    """
    rng = rng or random.Random()
    item_type = CARD_TYPE_ITEMS.get(card.card_type or "")
    if item_type == "asset":
        state = load_game_state(game)
        for card_id in list(state.asset_reserve):
            candidate = Card.objects.filter(id=card_id).first()
            if (candidate is not None and candidate.id != card.id
                    and candidate.name.strip() == card.name.strip()):
                state.asset_reserve.remove(card_id)
                save_game_state(game, state)
                refill_asset_reserve(game, rng=rng)
                return candidate
    attr = ITEM_DECK_ATTRS.get(item_type or "")
    if attr:
        twin = draw_deck_by_name(game, attr, card.name, rng=rng)
        if twin is not None and twin.id != card.id:
            return twin
    return None


def _draw_filtered(
    game: Game,
    attr: str,
    *,
    subtype: str | None = None,
    spell_kind: str | None = None,
    max_cost: int | None = None,
    rng: random.Random | None = None,
) -> Card | None:
    """Ищет карту по фильтру: неразобранная часть колоды, затем сброс.

    По правилам «Получение имущества» поиск по подтипу сначала идёт по
    колоде, затем по сбросу. Найденная карта забирается из колоды/сброса.
    """
    rng = rng or random.Random()
    state = load_game_state(game)
    deck = getattr(state, attr)
    deck.reshuffle(rng)
    chosen: Card | None = None

    for pos, card_id in enumerate(deck.cards):
        card = Card.objects.filter(id=card_id).first()
        if card is not None and _card_matches(
            card, subtype=subtype, spell_kind=spell_kind,
            max_cost=max_cost,
        ):
            chosen = card
            deck.cards.pop(pos)
            break

    if chosen is None:
        for pos, card_id in enumerate(deck.discard):
            card = Card.objects.filter(id=card_id).first()
            if card is not None and _card_matches(
                card, subtype=subtype, spell_kind=spell_kind,
                max_cost=max_cost,
            ):
                chosen = card
                deck.discard.pop(pos)
                break

    if chosen is not None:
        # Правило: после поиска по подтипу/имени колода тасуется.
        rng.shuffle(deck.cards)
    save_game_state(game, state)
    return chosen


def reserve_candidates(
    game: Game,
    *,
    name: str | None = None,
    subtype: str | None = None,
    max_cost: int | None = None,
) -> list[Card]:
    """Подходящие карты резерва активов (в порядке резерва).

    Нужно для правила «Получение карты из резерва»: когда сыщику нужно
    взять карту из резерва (в т.ч. определённого подтипа), он берёт одну
    подходящую карту **на свой выбор** (`gain_item` с `from_reserve` и
    `pending kind="item"` при нескольких кандидатах).
    """
    state = load_game_state(game)
    target_name = (name or "").strip().lower()
    out: list[Card] = []
    for card_id in state.asset_reserve:
        card = Card.objects.filter(id=card_id).first()
        if card is None:
            continue
        if target_name and card.name.strip().lower() != target_name:
            continue
        if not _card_matches(card, subtype=subtype, max_cost=max_cost):
            continue
        out.append(card)
    return out


def _draw_from_reserve(
    game: Game,
    *,
    subtype: str | None = None,
    max_cost: int | None = None,
    name: str | None = None,
    rng: random.Random | None = None,
) -> Card | None:
    """Берёт подходящий актив из резерва (лицом вверх) и добирает резерв."""
    rng = rng or random.Random()
    state = load_game_state(game)
    reserve = list(state.asset_reserve)
    chosen: Card | None = None
    for card_id in reserve:
        card = Card.objects.filter(id=card_id).first()
        if card is not None and _card_matches(
            card, subtype=subtype, max_cost=max_cost,
        ):
            if name and card.name.strip() != name.strip():
                continue
            chosen = card
            reserve.remove(card_id)
            break
    if chosen is None:
        return None
    state.asset_reserve = reserve
    save_game_state(game, state)
    refill_asset_reserve(game, rng=rng)
    return chosen


def draw_deck_card(
    game: Game,
    deck_attr: str,
    *,
    rng: random.Random | None = None,
    bottom: bool = False,
) -> Card | None:
    """Тянет карту из предметной колоды (верх или низ).

    При исчерпании колода перемешивается из сброса. Двусторонние карты
    (заклинания/состояния) по правилам берутся **снизу** (`bottom=True`).
    Возвращает Card или None (колода и сброс пусты).
    """
    rng = rng or random.Random()
    state = load_game_state(game)
    deck = getattr(state, deck_attr)
    card_id = deck.take_bottom(rng) if bottom else deck.take_top(rng)
    if card_id is None:
        return None
    save_game_state(game, state)
    return Card.objects.filter(id=card_id).first()


def draw_deck_by_name(
    game: Game,
    deck_attr: str,
    name: str,
    *,
    rng: random.Random | None = None,
) -> Card | None:
    """Ищет карту по имени: сначала в колоде (неразобранная часть), затем в сбросе.

    Найденная карта забирается из колоды/сброса. Возвращает Card или None.
    """
    rng = rng or random.Random()
    target = (name or "").strip()
    if not target:
        return None
    state = load_game_state(game)
    deck = getattr(state, deck_attr)
    chosen: Card | None = None

    for pos, card_id in enumerate(deck.cards):
        card = Card.objects.filter(id=card_id).first()
        if card is not None and card.name.strip() == target:
            chosen = card
            deck.cards.pop(pos)
            break

    if chosen is None:
        for pos, card_id in enumerate(deck.discard):
            card = Card.objects.filter(id=card_id).first()
            if card is not None and card.name.strip() == target:
                chosen = card
                deck.discard.pop(pos)
                break

    if chosen is None:
        return None
    # Правило: после поиска определённой карты колода тасуется.
    rng.shuffle(deck.cards)
    save_game_state(game, state)
    return chosen


def return_card_to_deck(
    game: Game, card: Card, *, rng: random.Random | None = None
) -> None:
    """Возвращает сброшенную карту в её колоду по правилам сброса.

    Двусторонние карты (заклинания/состояния) сразу замешиваются в
    оставшуюся часть колоды; остальные — кладутся в стопку сброса.
    """
    rng = rng or random.Random()
    item_type = CARD_TYPE_ITEMS.get(card.card_type or "")
    if item_type is None:
        return
    attr = ITEM_DECK_ATTRS[item_type]
    state = load_game_state(game)
    deck = getattr(state, attr)
    if is_two_sided_card(card):
        # Двусторонняя карта сразу замешивается в колоду (правило «Сброс»).
        pos = rng.randint(0, len(deck.cards))
        deck.cards.insert(pos, card.id)
    else:
        deck.discard.append(card.id)
    save_game_state(game, state)


def draw_item(
    game: Game,
    item_type: str,
    *,
    name: str | None = None,
    subtype: str | None = None,
    spell_kind: str | None = None,
    max_cost: int | None = None,
    from_reserve: bool = False,
    rng: random.Random | None = None,
) -> Card | None:
    """Берёт предмет из соответствующей колоды.

    - `name` задан — поиск по имени (колода, затем сброс).
    - `subtype`/`spell_kind`/`max_cost` — поиск по признаку (колода,
      затем сброс); `max_cost` — цена актива не выше указанной.
    - `from_reserve=True` (только актив) — взять из резерва лицом вверх.
    - без фильтров — случайная: актив/артефакт — верх, заклинание/
      состояние/уникальный актив — низ (двусторонние колоды). «Задача» —
      обычный подтип (личное задание), отдельно не исключается.
    """
    rng = rng or random.Random()
    attr = ITEM_DECK_ATTRS.get(item_type)
    if attr is None:
        return None
    if from_reserve and item_type != "asset":
        # Резерв — только обычные активы; иначе это ошибка разметки.
        raise ValueError(
            "В резерве только обычные активы (item_type='asset')")
    if name and name.strip():
        if item_type == "asset":
            # Правило: нужная карта в резерве — берём её из резерва,
            # а не ищем в колоде.
            card = _draw_from_reserve(game, name=name, rng=rng)
            if card is not None:
                return card
            if from_reserve:
                return None
        return draw_deck_by_name(game, attr, name, rng=rng)
    if from_reserve and item_type == "asset":
        return _draw_from_reserve(
            game, subtype=subtype, max_cost=max_cost, rng=rng)
    if subtype or spell_kind or max_cost is not None:
        return _draw_filtered(
            game, attr, subtype=subtype, spell_kind=spell_kind,
            max_cost=max_cost, rng=rng)
    bottom = item_type in ("spell", "condition", "unique")
    return draw_deck_card(game, attr, rng=rng, bottom=bottom)


def draw_from_discard(
    game: Game,
    item_type: str,
    *,
    name: str | None = None,
    subtype: str | None = None,
    spell_kind: str | None = None,
    max_cost: int | None = None,
    rng: random.Random | None = None,
) -> Card | None:
    """Ищет карту по фильтру ТОЛЬКО в сбросе предметной колоды.

    Нужно для эффектов вида «возьмите … из резерва или сброса» (Лео
    Андерсон): колоду не трогаем. Карта забирается из `deck.discard`;
    колода не тасуется (из неё ничего не брали).
    """
    rng = rng or random.Random()
    attr = ITEM_DECK_ATTRS.get(item_type)
    if attr is None:
        return None
    state = load_game_state(game)
    deck = getattr(state, attr)
    target_name = (name or "").strip()
    chosen: Card | None = None
    for pos, card_id in enumerate(deck.discard):
        card = Card.objects.filter(id=card_id).first()
        if card is None:
            continue
        if target_name and card.name.strip() != target_name:
            continue
        if not _card_matches(
            card, subtype=subtype, spell_kind=spell_kind, max_cost=max_cost,
        ):
            continue
        chosen = card
        deck.discard.pop(pos)
        break
    if chosen is None:
        return None
    save_game_state(game, state)
    return chosen


def take_card_from_sources(
    game: Game,
    card: Card,
    *,
    reserve: bool = False,
    discard: bool = False,
    rng: random.Random | None = None,
) -> bool:
    """Забирает КОНКРЕТНУЮ карту только из указанных источников.

    `reserve` — резерв активов (только обычные активы), `discard` — сброс
    предметной колоды. Нужно для «возьмите карту X из резерва или
    сброса» (явный выбор игрока в `gain_item`). Возвращает True, если
    карта найдена и убрана; место в резерве добирается.
    """
    rng = rng or random.Random()
    state = load_game_state(game)
    item_type = CARD_TYPE_ITEMS.get(card.card_type or "")
    removed = False
    reserve_touched = False
    if reserve and item_type == "asset" and card.id in state.asset_reserve:
        state.asset_reserve.remove(card.id)
        reserve_touched = True
        removed = True
    attr = ITEM_DECK_ATTRS.get(item_type or "")
    deck = getattr(state, attr) if attr else None
    if discard and deck is not None and card.id in deck.discard:
        deck.discard.remove(card.id)
        removed = True
    if removed:
        save_game_state(game, state)
    if reserve_touched:
        refill_asset_reserve(game, rng=rng)
    return removed


def refill_asset_reserve(
    game: Game,
    *,
    size: int = RESERVE_SIZE,
    rng: random.Random | None = None,
) -> list[int]:
    """Добирает резерв активов до `size` из колоды активов.

    Вызывается после того, как карты резерва взяты или сброшены (но не
    во время действия «Приобретение активов» — там добор один раз в конце).
    При исчерпании колоды используется перемешанный сброс.
    """
    rng = rng or random.Random()
    state = load_game_state(game)
    reserve = list(state.asset_reserve)
    deck = state.asset_deck
    while len(reserve) < size:
        card_id = deck.take_top(rng)
        if card_id is None:
            break
        reserve.append(card_id)
    state.asset_deck = deck
    state.asset_reserve = reserve
    save_game_state(game, state)
    return reserve


def discard_asset_reserve(game: Game) -> list[int]:
    """Сбрасывает ВСЕ карты резерва активов в сброс колоды активов.

    Нужно для 3030 «Обнищание»: «Когда эта карта входит в игру, сбросьте
    все карты из резерва». Резерв после этого НЕ добирается (добор —
    отдельным действием: `refill_asset_reserve`/`op=fill_reserve`).
    Возвращает список сброшенных id карт (в порядке резерва).
    """
    state = load_game_state(game)
    discarded = list(state.asset_reserve)
    if not discarded:
        return []
    state.asset_deck.discard.extend(discarded)
    state.asset_reserve = []
    save_game_state(game, state)
    return discarded


def remove_assets_by_cost(game: Game, min_cost: int) -> list[int]:
    """Убирает из игры активы с ценой не меньше `min_cost` (3048).

    Ищет во всех местах, где лежат обычные активы: колода активов
    (неоткрытые и сброс) и резерв. Найденные карты уходят «в коробку» —
    просто удаляются из этих списков (резерв не добирается).
    Возвращает список id убранных карт.
    """
    state = load_game_state(game)
    deck = state.asset_deck
    reserve = list(state.asset_reserve)
    candidates = list(dict.fromkeys(
        list(deck.cards) + list(deck.discard) + reserve))
    if not candidates:
        return []
    cards = Card.objects.in_bulk(candidates)
    threshold = int(min_cost or 0)
    removed: list[int] = []
    for card_id in candidates:
        card = cards.get(card_id)
        if card is None:
            continue
        cost = card.cost
        if cost is None:
            continue
        if int(cost) < threshold:
            continue
        removed.append(card_id)
    if not removed:
        return []
    removed_set = set(removed)
    deck.cards = [cid for cid in deck.cards if cid not in removed_set]
    deck.discard = [cid for cid in deck.discard if cid not in removed_set]
    state.asset_reserve = [
        cid for cid in state.asset_reserve if cid not in removed_set]
    save_game_state(game, state)
    return removed


def init_investigator_state(
    player: Player,
    world: dict[str, WorldLocation] | None = None,
) -> InvestigatorState:
    """Создаёт начальное состояние сыщика из листа сыщика.

    Берёт данные из Card.investigator (health, sanity, skills, start_location)
    и возвращает модель `InvestigatorState` для `GameState.investigators`.
    Стартовая локация из текста карты (имя) переводится в `location_id`.
    """
    card: Card = player.investigator
    inv_data = (card.data or {}).get("investigator", {}) if card else {}

    health = int(inv_data.get("health", 0) or 0)
    sanity = int(inv_data.get("sanity", 0) or 0)
    skills = dict(inv_data.get("skills", {}) or {})

    # Стартовая локация: «Токио, Япония» → «Токио»; «(локация 8)» → space-8.
    start_location = inv_data.get("start_location", "") or ""
    location_id = _parse_start_location(start_location, world)

    return InvestigatorState(
        card_id=card.id if card else None,
        name=card.name if card else "",
        location_id=location_id,
        health=health,
        max_health=health,
        sanity=sanity,
        max_sanity=sanity,
        skills={name: int(skills.get(name, 0) or 0) for name in SKILL_NAMES},
        skill_modifiers={name: 0 for name in SKILL_NAMES},
        inventory=Inventory(),
        defeated=False,
        delayed=False,
        # Локации, чьё местное действие сыщик уже использовал в этом
        # раунде (сбрасывается в начале раунда). Ограничение — на сыщика.
        local_actions_used=[],
        # Использовал ли сыщик перемещение по местному пути в этом раунде
        # (без действия, раз в раунд). Сбрасывается в начале раунда.
        local_paths_used=False,
    )


def _parse_start_location(
    raw: str, world: dict[str, WorldLocation] | None = None
) -> str:
    """Стартовая локация листа сыщика → стабильный id локации.

    Форматы в данных карт:
    - «Токио, Япония» → имя до запятой («Токио»);
    - «Карибские острова (локация 8)» → `space-8` (номер клетки);
    - «Любая локация, в которой есть врата» (Люк Робинсон) → "" — особое
      правило, требует выбора локации с вратами (пока не реализовано).
    """
    text = (raw or "").strip()
    if not text:
        return ""
    if text.lower().startswith("любая локация"):
        return ""
    match = re.search(r"\(локация\s+(\d+)\)", text)
    if match:
        space_id = f"space-{match.group(1)}"
        if not world or space_id in world:
            return space_id
        return resolve_location_id(world, space_id)
    name = text.split(",")[0].strip()
    if world:
        return resolve_location_id(world, name)
    return _clean_location(name)


def _clean_location(raw: str) -> str:
    """'Южная Африка (локация 15)' -> 'Южная Африка'."""
    if not raw:
        return ""
    # Отрезаем хвост в скобках
    idx = raw.find("(")
    if idx > 0:
        return raw[:idx].strip()
    return raw.strip()


def build_initial_state(
    game: Game,
    mythos_deck: list[MythosCardRef],
    *,
    rng: random.Random | None = None,
) -> GameState:
    """Собирает начальное `GameState` при старте партии.

    Включает колоду мифов, состояние всех сыщиков, безысходность, карту
    мира (локации включённых дополнений) и перемешанные колоды контактов.
    В JSON (`Game.state`) сохраняется сервисом через `save_game_state`.
    """
    from apps.game.engine import tokens as tokens_mod

    rng = rng or random.Random()
    # Карта мира: только поля включённых дополнений (ключ — id локации)
    expansion_codes = list(game.expansions.values_list("code", flat=True))
    world = world_mod.build_world(expansion_codes)
    # Жетоны: стопка врат и банк улик (перемешаны; только включённые поля)
    gate_deck = tokens_mod.build_gate_deck(expansion_codes, rng=rng)
    clue_deck = tokens_mod.build_clue_deck(world, rng=rng)

    investigators: dict[int, InvestigatorState] = {}
    for player in game.players.select_related("investigator").all():
        investigators[player.id] = init_investigator_state(player, world)

    # Безысходность (doom) — из листа Древнего
    doom = 0
    if game.ancient:
        doom = int((game.ancient.data or {}).get("ancient", {}).get("doom", 0) or 0)

    # Колоды контактов (перемешаны один раз)
    encounter_decks = build_encounter_decks(game, rng=rng)

    # Колода обычных монстров и состояний (перемешаны один раз)
    monster_deck = build_monster_deck(game, rng=rng)
    condition_deck = build_condition_deck(game, rng=rng)

    # Предметные колоды и резерв активов (4 карты лицом вверх)
    asset_deck = build_item_deck(game, Card.CardType.ASSET, rng=rng)
    artifact_deck = build_item_deck(game, Card.CardType.ARTIFACT, rng=rng)
    spell_deck = build_item_deck(game, Card.CardType.SPELL, rng=rng)
    unique_deck = build_item_deck(
        game, Card.CardType.UNIQUE_ASSET, rng=rng)
    reserve_ids = list(asset_deck.cards[:RESERVE_SIZE])
    asset_deck = Deck(
        cards=list(asset_deck.cards[RESERVE_SIZE:]),
        discard=list(asset_deck.discard),
    )

    # Тайны: колода Древнего + первая активная тайна
    from apps.game.engine import disasters as disasters_mod
    from apps.game.engine import mysteries as mysteries_mod

    mystery_deck = build_mystery_deck(game, rng=rng)
    mysteries_state = mysteries_mod.init_mysteries(
        game, mystery_deck, rng=rng)
    # Бедствия («Разрушенные города») — если дополнение включено
    disaster_deck = disasters_mod.build_disaster_deck(game, rng=rng)

    state = GameState(
        mythos_deck=list(mythos_deck),
        mythos_index=0,
        mystery_deck=mystery_deck,
        mysteries=mysteries_state,
        disaster_deck=disaster_deck,
        investigators=investigators,
        doom=doom,
        rumors=[],
        gates=[],
        monsters=[],
        clues_on_board=[],
        gate_deck=gate_deck,
        clue_deck=clue_deck,
        expedition=Expedition(),
        world=world,
        encounter_decks=encounter_decks,
        monster_deck=monster_deck,
        condition_deck=condition_deck,
        asset_deck=asset_deck,
        artifact_deck=artifact_deck,
        spell_deck=spell_deck,
        unique_deck=unique_deck,
        asset_reserve=reserve_ids,
    )
    # Подготовка Мира грёз: три портала (если поле «dl» в партии)
    from apps.game.engine import portals as portals_mod

    portals_mod.setup_portals(state, rng=rng)
    return state


def get_investigator(game: Game, player_id: int) -> "InvestigatorState | None":
    """Состояние сыщика как модель InvestigatorState (или None).

    Единая точка чтения: `GameState` (без ручного dict-доступа).
    """
    return load_game_state(game).investigators.get(int(player_id))


def save_investigator(
    game: Game, player_id: int, inv: "InvestigatorState"
) -> None:
    """Сохраняет модель InvestigatorState через `save_game_state`."""
    state = load_game_state(game)
    state.investigators[int(player_id)] = inv
    save_game_state(game, state)


def load_gates(game: Game) -> list["Gate"]:
    """Врата на поле как модели Gate."""
    return load_game_state(game).gates


def save_gates(game: Game, gates: list["Gate"]) -> None:
    """Сохраняет список Gate через `save_game_state`."""
    state = load_game_state(game)
    state.gates = gates
    save_game_state(game, state)


def load_clues(game: Game) -> list["ClueOnBoard"]:
    """Улики на поле как модели ClueOnBoard."""
    return load_game_state(game).clues_on_board


def save_clues(game: Game, clues: list["ClueOnBoard"]) -> None:
    """Сохраняет список ClueOnBoard через `save_game_state`."""
    state = load_game_state(game)
    state.clues_on_board = clues
    save_game_state(game, state)


def load_game_state(game: Game) -> GameState:
    """Корневое состояние партии как модель GameState.

    Единая точка чтения: Game.state (JSON dict) -> GameState.
    Неизвестные поля сохраняются благодаря extra="allow".
    """
    return GameState.model_validate(game.state or {})


def save_game_state(game: Game, gs: GameState) -> None:
    """Сохраняет модель GameState обратно в Game.state (единая точка записи).

    Используется `mode="json"`: Game.state — JSON-поле, поэтому ключи
    коллекций (player_id, коды колод) снова становятся строками, а
    модели/энумы — простыми значениями.
    """
    game.state = gs.model_dump(mode="json", by_alias=True)


def resolve_location_id(
    world: dict[str, WorldLocation], value: str | None
) -> str:
    """Имя локации → стабильный id по карте мира.

    Если значение уже id (есть в `world`) или пустое — возвращаем как есть.
    Неизвестное имя тоже возвращаем как есть (ошибку даст вызывающий код).
    """
    if not value:
        return ""
    if value in world:
        return value
    for location_id, place in world.items():
        if place.name == value:
            return location_id
    return world_mod.known_location_id(value)


def location_name(
    world: dict[str, WorldLocation], location_id: str | None
) -> str:
    """id локации → имя (для UI/логов); неизвестное — как есть."""
    if not location_id:
        return ""
    place = world.get(location_id)
    return place.name if place else location_id


def investigator_count(game: Game) -> int:
    """Число сыщиков в партии."""
    return len((game.state or {}).get("investigators", {}))


def half_investigators(game: Game) -> int:
    """Половина числа сыщиков, округлённая ВВЕРХ.

    На картах это иконка «число сыщиков» (half.svg, alt «числа сыщиков»).
    «Половина [число сыщиков]» = ceil(сыщиков / 2). Используется в
    стойкости эпических монстров (½ + N) и в порогах текста карт.
    """
    n = investigator_count(game)
    return (n + 1) // 2


@lru_cache(maxsize=1)
def _load_monster_checks() -> dict[int, dict[str, Any]]:
    """Читает проверки монстров (external_id → horror/damage) из data/."""
    if not MONSTER_CHECKS_PATH.exists():
        return {}
    raw = json.loads(MONSTER_CHECKS_PATH.read_text(encoding="utf-8"))
    return {int(key): value for key, value in raw.items()}


def monster_checks(
    card: Card,
) -> tuple[MonsterCheck | None, MonsterCheck | None]:
    """Возвращает (horror, damage) монстра из data или карты.

    `card.data["checks"]` имеет приоритет (удобно в тестах/разметке).
    """
    raw = (card.data or {}).get("checks")
    if raw is None:
        raw = _load_monster_checks().get(card.external_id, {})
    if not isinstance(raw, dict):
        return None, None

    def make(key: str) -> MonsterCheck | None:
        value = raw.get(key)
        if not value:
            return None
        try:
            return MonsterCheck.model_validate(value)
        except ValueError:
            return None

    return make("horror"), make("damage")


def monster_resistances(card: Card) -> tuple[bool, bool]:
    """Устойчивость монстра из текста оборота карты (`sides[*].text`).

    Возвращает `(physical, magical)`:
    - «Физическое сопротивление» / «Физическая устойчивость» → physical;
    - «Магическое сопротивление» / «Магическая устойчивость» → magical.

    По правилам устойчивость не уменьшает урон, а ограничивает бонусы в
    бою (см. `effect_hooks.inventory_combat_bonus`).
    """
    sides = (card.data or {}).get("sides") or []
    physical = False
    magical = False
    for side in sides:
        if not isinstance(side, dict):
            continue
        for text in side.get("text") or []:
            low = str(text).lower()
            if "физическ" in low and (
                    "сопротивлен" in low or "устойчивост" in low):
                physical = True
            if "магическ" in low and (
                    "сопротивлен" in low or "устойчивост" in low):
                magical = True
    return physical, magical


def apply_monster_resistances(monster: Any, card: Card) -> None:
    """Проставляет устойчивость монстру из карты (`Monster.*_resistance`)."""
    physical, magical = monster_resistances(card)
    monster.physical_resistance = physical
    monster.magical_resistance = magical


def parse_toughness(raw: Any, game: Game) -> int:
    """Разбирает стойкость монстра из meta.Стойкость.

    Поддерживает:
        "5"            -> 5
        "½ + 2"        -> ceil(сыщиков/2) + 2
        "[число сыщиков] + 2" -> сыщиков + 2
        "3*"           -> 3 (звёздочка — сноска, игнорируется)
    Неизвестный формат -> 1 (безопасный минимум).
    """
    import re

    if raw is None:
        return 1
    text = str(raw).strip()
    if not text:
        return 1
    # Убираем сноски-звёздочки
    text = text.replace("*", "").strip()

    half = half_investigators(game)
    count = investigator_count(game)

    # Заменяем спец-обозначения на числа
    text = text.replace("½", str(half))
    text = text.replace("[число сыщиков]", str(count))
    text = text.replace("[half]", str(count))

    # Простое число
    try:
        return int(text)
    except ValueError:
        pass

    # Выражение вида "N + M" / "N - M"
    m = re.fullmatch(r"\s*(\d+)\s*([+-])\s*(\d+)\s*", text)
    if m:
        a, op, b = int(m.group(1)), m.group(2), int(m.group(3))
        return a + b if op == "+" else a - b

    return 1


def effective_skill(inv_state: Any, skill: str) -> int:
    """Итоговое значение навыка с учётом жетонов улучшений/ухудшений.

    Принимает и модель InvestigatorState, и сырой dict (переходный период).
    """
    if hasattr(inv_state, "skills"):
        base = int(inv_state.skills.get(skill, 0) or 0)
        mod = int(inv_state.skill_modifiers.get(skill, 0) or 0)
    else:
        base = int(inv_state.get("skills", {}).get(skill, 0) or 0)
        mod = int(inv_state.get("skill_modifiers", {}).get(skill, 0) or 0)
    return base + mod
