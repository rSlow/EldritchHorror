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
            "location": "Южная Африка",   # текущая локация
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
    "expedition": {...},         # текущая экспедиция
    "world": {                   # карта мира (локации включённых полей)
        "Аркхэм": {"type": "city", "decks": ["america", "expedition"], ...}
    },
    "encounter_decks": {         # перемешанные колоды контактов
        "america": {"cards": [id, ...], "index": 0},
        ...
    }
}
"""

from __future__ import annotations

import random
from enum import Enum
from typing import Any

from django.db.models import Q

from apps.game import world as world_mod
from apps.game.models import Card, Game, Player
from apps.game.state_models import (
    ClueOnBoard,
    GameState,
    Gate,
    InvestigatorState,
)

# Базовые навыки сыщика (порядок важен для UI)
SKILL_NAMES = ("Знания", "Общение", "Внимание", "Сила", "Воля")


# ---------------------------------------------------------------------------
# Колоды контактов
# ---------------------------------------------------------------------------


class EncounterDeck(str, Enum):
    """Колоды контактов: код колоды (как в world.json/state) + тип карт.

    Наследуемся от str, чтобы значение (value) оставалось строкой —
    совместимо с world.json и JSON-полем state. card_type — тип карт
    (Card.card_type), из которых собирается колода.
    """

    # Базовые колоды локаций (из world.json)
    GENERAL = ("general", "Общий контакт")
    AMERICA = ("america", "Контакт в Америке")
    EUROPE = ("europe", "Контакт в Европе")
    ASIA = ("asia", "Контакт в Азии и Австралии")
    EGYPT = ("egypt", "Контакт в Египте")
    AFRICA = ("africa", "Контакт в Африке")
    DREAMLAND = ("dreamland", "Контакт в Мире грёз")
    DREAMQUEST = ("dreamquest", "Сновидческий контакт")
    MOUNTAINS = ("mountains", "Контакт в горах")
    OUTPOST = ("outpost", "Контакт в Мискатоникской экспедиции")
    ANTARCTICA = ("antarctica", "Поисковый контакт в Антарктиде")
    EXPEDITION = ("expedition", "Экспедиционный контакт")
    # Динамические колоды (добавляются по состоянию поля)
    OTHERWORLD = ("otherworld", "Контакт в Ином мире")
    SPECIAL = ("special", "Особый контакт")
    RUINS = ("ruins", "Контакт в таинственных руинах")
    SEARCH = ("search", "Поисковый контакт")

    def __new__(cls, code: str, card_type: str):
        obj = str.__new__(cls, code)
        obj._value_ = code
        obj.card_type = card_type
        return obj

    @property
    def code(self) -> str:
        return self.value


# Колоды, карты которых фильтруются по Древнему партии (meta.Древний).
ANCIENT_FILTERED_DECKS = frozenset({EncounterDeck.SEARCH, EncounterDeck.SPECIAL})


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
) -> dict[str, dict[str, Any]]:
    """Собирает и перемешивает колоды контактов для партии.

    Берёт карты контактов включённых дополнений, для поисковых/особых —
    только карты текущего Древнего. Каждая колода перемешивается один раз
    (порядок фиксируется в state для паузы/восстановления).

    Возвращает {deck_code: {"cards": [id, ...], "index": 0}}.
    Пустые колоды не включаются.
    """
    rng = rng or random.Random()
    expansion_codes = set(game.expansions.values_list("code", flat=True))
    ancient_name = game.ancient.name if game.ancient else None

    decks: dict[str, dict[str, Any]] = {}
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
        decks[deck.code] = {"cards": ids, "index": 0}
    return decks


def build_monster_deck(
    game: Game,
    *,
    rng: random.Random | None = None,
) -> dict[str, Any]:
    """Собирает и перемешивает колоду ОБЫЧНЫХ монстров для партии.

    Только карты типа «Монстр» (эпические сюда НЕ входят — они
    появляются лишь по прямому указанию: слух, тайна, расплата и т.п.).
    Фильтр по текущему Древнему (meta.Древний), если он задан: монстры
    этого Древнего + общие (без привязки).

    Возвращает {"cards": [id, ...], "index": 0}.
    """
    rng = rng or random.Random()
    expansion_codes = set(game.expansions.values_list("code", flat=True))
    ancient_name = game.ancient.name if game.ancient else None

    qs = Card.objects.filter(card_type="Монстр")
    if expansion_codes:
        qs = qs.filter(expansion__code__in=expansion_codes)
    if ancient_name:
        qs = qs.filter(Q(ancient=ancient_name) | Q(ancient__isnull=True) | Q(ancient=""))
    ids = list(qs.values_list("id", flat=True))
    rng.shuffle(ids)
    return {"cards": ids, "index": 0}


def build_condition_deck(
    game: Game,
    *,
    rng: random.Random | None = None,
) -> dict[str, Any]:
    """Собирает и перемешивает колоду состояний для партии.

    Состояния (Долг, Благословение, Проклятие и т.п.) — карты типа
    «Состояние». Когда игра предписывает «возьмите состояние», карта
    тянется из этой колоды (случайная из оставшихся), а не создаётся
    «из воздуха». Фильтр по включённым дополнениям.

    Возвращает {"cards": [id, ...], "index": 0}.
    """
    rng = rng or random.Random()
    expansion_codes = set(game.expansions.values_list("code", flat=True))

    qs = Card.objects.filter(card_type="Состояние")
    if expansion_codes:
        qs = qs.filter(expansion__code__in=expansion_codes)
    ids = list(qs.values_list("id", flat=True))
    rng.shuffle(ids)
    return {"cards": ids, "index": 0}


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
    state = dict(game.state or {})
    deck = dict(state.get("condition_deck") or {})
    cards = list(deck.get("cards", []))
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
        deck["cards"] = cards
        state["condition_deck"] = deck
        game.state = state
        return Card.objects.filter(id=card_id).first()

    index = int(deck.get("index", 0) or 0)
    if index >= len(cards):
        rng.shuffle(cards)
        index = 0
    card_id = cards[index]
    deck["cards"] = cards
    deck["index"] = index + 1
    state["condition_deck"] = deck
    game.state = state
    return Card.objects.filter(id=card_id).first()


def init_investigator_state(player: Player) -> dict[str, Any]:
    """Создаёт начальное состояние сыщика из листа сыщика.

    Берёт данные из Card.investigator (health, sanity, skills, start_location)
    и формирует структуру для Game.state["investigators"][player_id].
    """
    card: Card = player.investigator
    inv_data = (card.data or {}).get("investigator", {}) if card else {}

    health = int(inv_data.get("health", 0) or 0)
    sanity = int(inv_data.get("sanity", 0) or 0)
    skills = dict(inv_data.get("skills", {}) or {})

    # Стартовая локация: "Южная Африка (локация 15)" -> "Южная Африка"
    start_location = inv_data.get("start_location", "") or ""
    location = _clean_location(start_location)

    return {
        "card_id": card.id if card else None,
        "name": card.name if card else "",
        "location": location,
        "health": health,
        "max_health": health,
        "sanity": sanity,
        "max_sanity": sanity,
        "skills": {name: int(skills.get(name, 0) or 0) for name in SKILL_NAMES},
        "skill_modifiers": {name: 0 for name in SKILL_NAMES},
        "inventory": {
            "assets": [],
            "spells": [],
            "artifacts": [],
            "conditions": [],
            "tickets": [],
            "clues": 0,
            "focus": 0,
            "resources": 0,
        },
        "defeated": False,
        "delayed": False,
        # Локации, чьё местное действие сыщик уже использовал в этом
        # раунде (сбрасывается в начале раунда). Ограничение — на сыщика.
        "local_actions_used": [],
        # Использовал ли сыщик перемещение по местному пути в этом раунде
        # (без действия, раз в раунд). Сбрасывается в начале раунда.
        "local_paths_used": False,
    }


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
    mythos_deck: list[dict[str, Any]],
    *,
    rng: random.Random | None = None,
) -> dict[str, Any]:
    """Собирает начальное Game.state при старте партии.

    Включает колоду мифов, состояние всех сыщиков, безысходность, карту
    мира (локации включённых дополнений) и перемешанные колоды контактов.
    """
    investigators: dict[str, Any] = {}
    for player in game.players.select_related("investigator").all():
        investigators[str(player.id)] = init_investigator_state(player)

    # Безысходность (doom) — из листа Древнего
    doom = 0
    if game.ancient:
        doom = int((game.ancient.data or {}).get("ancient", {}).get("doom", 0) or 0)

    # Карта мира: только поля включённых дополнений
    expansion_codes = list(game.expansions.values_list("code", flat=True))
    world = world_mod.build_world(expansion_codes)

    # Колоды контактов (перемешаны один раз)
    encounter_decks = build_encounter_decks(game, rng=rng)

    # Колода обычных монстров (перемешана один раз)
    monster_deck = build_monster_deck(game, rng=rng)

    # Колода состояний (перемешана один раз)
    condition_deck = build_condition_deck(game, rng=rng)

    return {
        "mythos_deck": mythos_deck,
        "mythos_index": 0,
        "investigators": investigators,
        "doom": doom,
        "rumors": [],
        "gates": [],
        "monsters": [],
        "clues_on_board": [],
        "expedition": {},
        "world": world,
        "encounter_decks": encounter_decks,
        "monster_deck": monster_deck,
        "condition_deck": condition_deck,
    }


def get_investigator_state(game: Game, player_id: int) -> dict[str, Any] | None:
    """Возвращает состояние сыщика по player_id из Game.state."""
    return (game.state or {}).get("investigators", {}).get(str(player_id))


# ---------------------------------------------------------------------------
# Типизированный доступ к состоянию (pydantic-модели)
# ---------------------------------------------------------------------------
#
# Game.state хранится как JSON (dict), но в коде работаем через модели:
# get_investigator() -> InvestigatorState, save_investigator(модель).
# model_dump() вызывается только на границе (сохранение в Game.state).
# Это устраняет разнобой форматов (состояния строкой vs dict) — см.
# docs/backlog.md.


def get_investigator(game: Game, player_id: int) -> "InvestigatorState | None":
    """Состояние сыщика как модель InvestigatorState (или None)."""
    raw = (game.state or {}).get("investigators", {}).get(str(player_id))
    if raw is None:
        return None
    return InvestigatorState.model_validate(raw)


def save_investigator(
    game: Game, player_id: int, inv: "InvestigatorState"
) -> None:
    """Сохраняет модель InvestigatorState обратно в Game.state."""
    state = dict(game.state or {})
    investigators = dict(state.get("investigators", {}))
    investigators[str(player_id)] = inv.model_dump()
    state["investigators"] = investigators
    game.state = state


def load_gates(game: Game) -> list["Gate"]:
    """Врата на поле как модели Gate."""
    return [Gate.model_validate(g) for g in (game.state or {}).get("gates", [])]


def save_gates(game: Game, gates: list["Gate"]) -> None:
    """Сохраняет список Gate обратно в Game.state."""
    state = dict(game.state or {})
    state["gates"] = [g.model_dump() for g in gates]
    game.state = state


def load_clues(game: Game) -> list["ClueOnBoard"]:
    """Улики на поле как модели ClueOnBoard."""
    return [
        ClueOnBoard.model_validate(c)
        for c in (game.state or {}).get("clues_on_board", [])
    ]


def save_clues(game: Game, clues: list["ClueOnBoard"]) -> None:
    """Сохраняет список ClueOnBoard обратно в Game.state."""
    state = dict(game.state or {})
    state["clues_on_board"] = [c.model_dump() for c in clues]
    game.state = state


def load_game_state(game: Game) -> GameState:
    """Корневое состояние партии как модель GameState.

    Единая точка чтения: Game.state (JSON dict) -> GameState.
    Неизвестные поля сохраняются благодаря extra="allow".
    """
    return GameState.model_validate(game.state or {})


def save_game_state(game: Game, gs: GameState) -> None:
    """Сохраняет модель GameState обратно в Game.state (единая точка записи)."""
    game.state = gs.model_dump()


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
