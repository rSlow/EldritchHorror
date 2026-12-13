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
            "skill_modifiers": {          # жетоны улучшений/ухудшений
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
        "america": {"cards": [id, ...], "index": 0},
        ...
    }
}
"""

from __future__ import annotations

import json
import random
from functools import lru_cache
from pathlib import Path
from typing import Any

from django.db.models import Q

from apps.game.engine import world as world_mod
from apps.game.models import Card, Game, Player
from apps.game.engine.state_models import (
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
# Тип карты → item_type
CARD_TYPE_ITEMS = {
    "Актив": "asset",
    "Уникальный актив": "unique",
    "Артефакт": "artifact",
    "Заклинание": "spell",
    "Состояние": "condition",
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

    Возвращает {EncounterDeck: Deck(cards=[id, ...], index=0)}.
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
        decks[deck] = Deck(cards=ids, index=0)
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

    Возвращает `Deck(cards=[id, ...], index=0)`.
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
    return Deck(cards=ids, index=0)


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

    Возвращает `Deck(cards=[id, ...], index=0)`.
    """
    rng = rng or random.Random()
    expansion_codes = set(game.expansions.values_list("code", flat=True))

    qs = Card.objects.filter(card_type="Состояние")
    if expansion_codes:
        qs = qs.filter(expansion__code__in=expansion_codes)
    ids = list(qs.values_list("id", flat=True))
    rng.shuffle(ids)
    return Deck(cards=ids, index=0)


def build_item_deck(
    game: Game,
    card_type: str,
    *,
    rng: random.Random | None = None,
) -> Deck:
    """Собирает и перемешивает предметную колоду (по типу карт).

    Активы / уникальные активы / артефакты / заклинания — отдельные колоды,
    фильтр по включённым дополнениям. Возвращает `Deck(cards, index=0)`.
    """
    rng = rng or random.Random()
    expansion_codes = set(game.expansions.values_list("code", flat=True))
    qs = Card.objects.filter(card_type=card_type)
    if expansion_codes:
        qs = qs.filter(expansion__code__in=expansion_codes)
    ids = list(qs.values_list("id", flat=True))
    rng.shuffle(ids)
    return Deck(cards=ids, index=0)


def draw_condition(
    game: Game,
    *,
    code: str | None = None,
    rng: random.Random | None = None,
) -> Card | None:
    """Тянет карту состояния из колоды (state["condition_deck"]).

    code — код типа состояния (meta.code: "debt", "blessing", "curse", …).
    Если задан — ищем в колоде карту с этим кодом (например, любой «Долг»);
    если не задан — берём верхнюю (случайную) карту.
    При исчерпании колода перетасовывается. Возвращает Card или None.
    """
    rng = rng or random.Random()
    state = load_game_state(game)
    deck = state.condition_deck
    cards = list(deck.cards)
    if not cards:
        return None

    if code is not None:
        # Ищем карту с нужным кодом типа среди оставшихся
        candidates = [
            c.id for c in Card.objects.filter(id__in=cards)
            if (c.data or {}).get("meta", {}).get("code") == code
        ]
        if not candidates:
            return None
        card_id = rng.choice(candidates)
        cards.remove(card_id)
        state.condition_deck = Deck(cards=cards, index=deck.index)
        save_game_state(game, state)
        return Card.objects.filter(id=card_id).first()

    index = int(deck.index or 0)
    if index >= len(cards):
        rng.shuffle(cards)
        index = 0
    card_id = cards[index]
    state.condition_deck = Deck(cards=cards, index=index + 1)
    save_game_state(game, state)
    return Card.objects.filter(id=card_id).first()


def is_two_sided_card(card: Card) -> bool:
    """Двусторонняя ли карта (заклинания/состояния — да)."""
    return len((card.data or {}).get("sides") or []) > 1


def _reshuffle_discard(deck: Deck, rng: random.Random) -> None:
    """Если карты кончились — сброс становится новой колодой."""
    if deck.index >= len(deck.cards) and deck.discard:
        deck.cards = list(deck.discard)
        deck.discard = []
        rng.shuffle(deck.cards)
        deck.index = 0


def _save_deck(game: Game, attr: str, deck: Deck) -> None:
    """Записывает колоду в state (модель → JSON)."""
    state = load_game_state(game)
    setattr(state, attr, deck)
    save_game_state(game, state)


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
    _reshuffle_discard(deck, rng)
    cards = list(deck.cards)
    index = int(deck.index or 0)
    if bottom:
        if index >= len(cards):
            return None
        card_id = cards.pop()
    else:
        if not cards or index >= len(cards):
            return None
        card_id = cards[index]
        index += 1
    _save_deck(game, deck_attr, Deck(
        cards=cards, index=index, discard=list(deck.discard)))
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
    cards = list(deck.cards)
    index = int(deck.index or 0)
    discard = list(deck.discard)

    for pos in range(index, len(cards)):
        card = Card.objects.filter(id=cards[pos]).first()
        if card is not None and card.name.strip() == target:
            cards.pop(pos)
            _save_deck(game, deck_attr, Deck(
                cards=cards, index=index, discard=discard))
            return card

    for pos, card_id in enumerate(discard):
        card = Card.objects.filter(id=card_id).first()
        if card is not None and card.name.strip() == target:
            discard.pop(pos)
            _save_deck(game, deck_attr, Deck(
                cards=cards, index=index, discard=discard))
            return card
    return None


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
    cards = list(deck.cards)
    index = int(deck.index or 0)
    discard = list(deck.discard)
    if is_two_sided_card(card):
        # Замешиваем в НЕразобранную часть (после index), чтобы не вернуть
        # уже использованные карты в оборот.
        pos = rng.randint(index, len(cards))
        cards.insert(pos, card.id)
    else:
        discard.append(card.id)
    _save_deck(game, attr, Deck(cards=cards, index=index, discard=discard))


def draw_item(
    game: Game,
    item_type: str,
    *,
    name: str | None = None,
    rng: random.Random | None = None,
) -> Card | None:
    """Берёт предмет из соответствующей колоды.

    `name` задан — поиск по имени (колода, затем сброс); иначе случайная:
    актив/артефакт — верх, заклинание/состояние — низ (двусторонние).
    """
    rng = rng or random.Random()
    attr = ITEM_DECK_ATTRS.get(item_type)
    if attr is None:
        return None
    if name and name.strip():
        return draw_deck_by_name(game, attr, name, rng=rng)
    bottom = item_type in ("spell", "condition")
    return draw_deck_card(game, attr, rng=rng, bottom=bottom)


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
    cards = list(deck.cards)
    index = int(deck.index or 0)
    discard = list(deck.discard)
    while len(reserve) < size:
        if index >= len(cards):
            if not discard:
                break
            cards = list(discard)
            discard = []
            rng.shuffle(cards)
            index = 0
        reserve.append(cards[index])
        index += 1
    state.asset_deck = Deck(cards=cards, index=index, discard=discard)
    state.asset_reserve = reserve
    save_game_state(game, state)
    return reserve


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

    # Стартовая локация: "Южная Африка (локация 15)" -> "Южная Африка"
    start_location = inv_data.get("start_location", "") or ""
    location_id = _clean_location(start_location)
    if world:
        location_id = resolve_location_id(world, location_id)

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
    # Карта мира: только поля включённых дополнений (ключ — id локации)
    expansion_codes = list(game.expansions.values_list("code", flat=True))
    world = world_mod.build_world(expansion_codes)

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
        cards=list(asset_deck.cards),
        index=len(reserve_ids),
        discard=list(asset_deck.discard),
    )

    return GameState(
        mythos_deck=list(mythos_deck),
        mythos_index=0,
        investigators=investigators,
        doom=doom,
        rumors=[],
        gates=[],
        monsters=[],
        clues_on_board=[],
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
