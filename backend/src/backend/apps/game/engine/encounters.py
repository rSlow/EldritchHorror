"""Фаза контактов: доступные контакты, боевой контроллер и розыгрыш.

Модуль определяет, какие контакты доступны сыщику в его локации, порядок
боя с монстрами и розыгрыш контакта (вытягивание карты + эффект).

Правила (кратко):
- В фазе контактов сыщик сначала вступает в бой с каждым монстром в
  своей локации (обычные, затем эпические). Пока в локации есть монстры,
  небоевые контакты недоступны.
- После боя (или если монстров нет) сыщик может вступить в ОДИН контакт
  из доступных в локации. Если доступно несколько — игрок выбирает сам.
- Базовые контакты локации определяются картой мира (world.json):
  город → региональная колода (america/europe/asia/...), глушь/море →
  общая колода (general), египет → egypt/africa, Мир грёз →
  dreamland/dreamquest, Антарктида → mountains/outpost.
- Динамические контакты добавляются по состоянию поля:
  врата → Контакт в Ином мире; улика → Поисковый контакт (на антарктическом
  поле — своя колода «Поисковый контакт в Антарктиде»);
  жетон экспедиции → Экспедиционный контакт; жетон руин → Контакт в
  таинственных руинах; слух → контакт самого слуха (`kind="rumor:<id>"`,
  применяется его `on_encounter`: «В качестве контакта сыщик в локации N
  может …»); у слуха без разметки контакта — прежний fallback «Особый
  контакт» (колода `SPECIAL`).
- Поисковые колоды (`search`, `antarctica`) НЕ считаются базовыми, даже
  если перечислены в `world.json` у локации (у антарктических локаций
  карта мира перечисляет и базовую, и поисковую колоды): они доступны
  только при улике в локации.

Модуль чистый: меняет Game.state в памяти, без сохранения в БД и
broadcast (это делают сервисы).
"""

from __future__ import annotations

import random

from apps.game.engine import combat, effect_hooks
from apps.game.engine.effects import EffectContext
from apps.game.engine.results import (
    EncounterCardInfo,
    EncounterOption,
    EncounterResult,
)
from apps.game.models import Card, Game
from apps.game.engine.state import EncounterDeck, load_game_state, save_game_state
from apps.game.engine.state_models import (
    Choice,
    GameState,
    Monster,
    WorldLocation,
)
from apps.game.engine.triggers import EffectTrigger


class EncounterError(Exception):
    """Ошибка фазы контактов (преобразуется в HTTP 400)."""


# Поисковые колоды: доступны только при улике в локации, базовыми не
# считаются (в world.json у антарктических локаций перечислены и базовая
# колода, и поисковая). На антарктическом поле — своя поисковая колода
# («Поисковый контакт в Антарктиде»), в остальных локациях — общая.
SEARCH_DECKS = frozenset({EncounterDeck.SEARCH, EncounterDeck.ANTARCTICA})
FIELD_SEARCH_DECKS = {"antarctica": EncounterDeck.ANTARCTICA}

# Контакт самого слуха: код вида «rumor:<card_id>» (не колода — эффект
# берётся с активной карты Мифа, триггер on_encounter).
RUMOR_KIND_PREFIX = "rumor:"


def rumor_kind(card_id: int) -> str:
    """Код контакта слуха для активной карты Мифа (`rumor:<card_id>`)."""
    return f"{RUMOR_KIND_PREFIX}{int(card_id)}"


def is_rumor_encounter_kind(kind: str) -> bool:
    """Является ли код контакта контактом слуха (`rumor:<id>`)."""
    return isinstance(kind, str) and kind.startswith(RUMOR_KIND_PREFIX)


def _rumor_card_id(kind: str) -> int:
    """id карты слуха из кода контакта `rumor:<card_id>` (0 — не разобрать)."""
    try:
        return int(kind[len(RUMOR_KIND_PREFIX):])
    except (TypeError, ValueError):
        return 0


def effect_has_encounter(effect: dict | None) -> bool:
    """Есть ли в разметке карты триггер `on_encounter` (любая сторона).

    Проверяет основной триггер стороны (`front`/`back` или плоский эффект)
    и дополнительные (`extra`). Нужно, чтобы отличить слух с собственным
    контактом (3042/3045/3047/3050) от слуха без разметки.
    """
    if not isinstance(effect, dict) or not effect:
        return False
    if "front" in effect or "back" in effect:
        sides = [effect.get("front"), effect.get("back")]
    else:
        sides = [effect]
    for side in sides:
        if not isinstance(side, dict):
            continue
        if str(side.get("trigger") or "") == EffectTrigger.ON_ENCOUNTER.value:
            return True
        for extra in side.get("extra") or []:
            if (isinstance(extra, dict)
                    and str(extra.get("trigger") or "")
                    == EffectTrigger.ON_ENCOUNTER.value):
                return True
    return False


# ---------------------------------------------------------------------------
# Доступ к состоянию
# ---------------------------------------------------------------------------


def _state(game: Game) -> GameState:
    """Состояние партии как модель GameState (единая точка чтения)."""
    return load_game_state(game)


def _inv(game: Game, player_id: int):
    from apps.game.engine.state import get_investigator

    inv = get_investigator(game, player_id)
    if inv is None:
        raise EncounterError("Сыщик не найден в партии")
    return inv


def _location(game: Game, player_id: int) -> str:
    return _inv(game, player_id).location_id


def _world(game: Game) -> dict[str, WorldLocation]:
    return _state(game).world


def _has_gate(state: GameState, location: str) -> bool:
    return any(g.location_id == location for g in state.gates)


def _has_clue(state: GameState, location: str) -> bool:
    return any(c.location_id == location for c in state.clues_on_board)


def _expedition_location(state: GameState) -> str:
    """Локация жетона текущей экспедиции ('' если экспедиции нет)."""
    exp = state.expedition
    return exp.location_id if exp is not None else ""


def _has_ruins(state: GameState, location: str) -> bool:
    """Есть ли в локации жетон таинственных руин."""
    ruins = state.ruins
    return ruins is not None and ruins.location_id == location


def _has_rumor(state: GameState, location: str) -> bool:
    """Есть ли в локации активный слух (особый контакт)."""
    return any(rumor.location_id == location for rumor in state.rumors)


def _rumor_encounter_areas(card: Card | None) -> list[str]:
    """Области контакта слуха без фиксированной локации (`encounter_areas`).

    Слух «Старинные реликвии» (3101): «В качестве контакта сыщик в
    экспедиционной локации или локации таинственных руин может …» — в
    разметке стороны 0 перечислены спец-значения (`expedition`, `ruins`).
    """
    effect = getattr(card, "effect", None) or {}
    if not isinstance(effect, dict):
        return []
    side = effect.get("front") if "front" in effect else effect
    if not isinstance(side, dict):
        return []
    raw = side.get("encounter_areas") or []
    if not isinstance(raw, (list, tuple)):
        return []
    return [str(x) for x in raw]


def _rumor_available_at(
    state: GameState, rumor, card: Card | None, location: str
) -> bool:
    """Доступен ли контакт слуха сыщику в этой локации.

    Обычно слух лежит в своей локации (`OngoingCard.location_id`); слух с
    `encounter_areas` (3101) доступен ещё в локациях спец-жетонов
    (`expedition`/`ruins`), даже если сам жетон слуха не в локации.
    """
    if not location:
        return False
    if rumor.location_id == location:
        return True
    areas = _rumor_encounter_areas(card)
    if not areas:
        return False
    expedition = (
        state.expedition.location_id if state.expedition is not None else "")
    ruins = state.ruins.location_id if state.ruins is not None else ""
    if expedition and expedition == location and "expedition" in areas:
        return True
    if ruins and ruins == location and "ruins" in areas:
        return True
    return False


# ---------------------------------------------------------------------------
# Боевой контроллер
# ---------------------------------------------------------------------------


def pending_combat(game: Game, player_id: int) -> list[Monster]:
    """Монстры в локации сыщика в порядке боя (обычные → эпические).

    Если список непуст — небоевые контакты недоступны: сначала нужно
    победить всех монстров (или иным способом покинуть локацию).
    """
    location = _location(game, player_id)
    return combat.monsters_in_location(game, location)


# ---------------------------------------------------------------------------
# Доступные контакты
# ---------------------------------------------------------------------------


def _base_decks(
    world: dict[str, WorldLocation], location: str
) -> list[str]:
    """Базовые колоды контактов локации (из карты мира)."""
    place = world.get(location)
    return list(place.decks) if place else []


def available_encounters(game: Game, player_id: int) -> list[EncounterOption]:
    """Список доступных контактов в локации сыщика.

    Возвращает список моделей `EncounterOption` (kind/card_type/source).

    Если в локации есть монстры — возвращает пустой список (сначала бой;
    см. pending_combat). Иначе — все доступные контакты; игрок выбирает
    ОДИН из них.

    source — откуда контакт доступен:
        "location"  — базовая колода локации (по карте мира);
        "gate"      — открыты врата (Контакт в Ином мире);
        "clue"      — улика в локации (Поисковый контакт; на антарктическом
                      поле — «Поисковый контакт в Антарктиде»);
        "expedition"— жетон текущей экспедиции;
        "ruins"     — жетон таинственных руин;
        "rumor"     — активный слух (контакт самого слуха
                      `rumor:<id>`; у слуха без разметки — «Особый
                      контакт» из колоды `SPECIAL`).
    """
    if pending_combat(game, player_id):
        return []

    state = _state(game)
    inv = state.investigators.get(int(player_id))
    if inv is not None and inv.encounters_locked:
        # Запрет контактов в этой фазе (op=forbid_encounter: Гуг и т.п.)
        return []
    location = _location(game, player_id)
    world = _world(game)
    place = world.get(location)

    result: list[EncounterOption] = []
    seen: set[str] = set()

    def add(deck: EncounterDeck, source: str) -> None:
        if deck.code in seen:
            return
        seen.add(deck.code)
        result.append(EncounterOption(
            kind=deck.code, card_type=deck.card_type, source=source))

    # 1) Базовые колоды локации (по карте мира). Поисковые колоды из
    #    `decks` не берём: они доступны только при улике (см. п. 2).
    #    В разрушенном городе («Разрушенные города») вместо базовых
    #    контактов — колода «Контакт в разрушенном городе».
    if location in state.destroyed_cities:
        add(EncounterDeck.DESTROYED, "destroyed")
    else:
        for deck_code in _base_decks(world, location):
            try:
                deck = EncounterDeck(deck_code)
            except ValueError:
                continue  # неизвестный код колоды — пропускаем
            if deck in SEARCH_DECKS:
                continue
            add(deck, "location")

    # 2) Динамические контакты по состоянию поля
    if _has_gate(state, location):
        add(EncounterDeck.OTHERWORLD, "gate")
    if _has_clue(state, location):
        field = place.field if place is not None else ""
        add(FIELD_SEARCH_DECKS.get(field, EncounterDeck.SEARCH), "clue")
    if _expedition_location(state) == location:
        if not effect_hooks.ongoing_has_passive_op(game, "forbid_expedition"):
            add(EncounterDeck.EXPEDITION, "expedition")
    if _has_ruins(state, location):
        add(EncounterDeck.RUINS, "ruins")
    if state.rumors:
        # Контакт самого слуха («В качестве контакта сыщик в локации N
        # может …»): у карты слуха есть разметка on_encounter. У слуха без
        # разметки — прежний fallback «Особый контакт» (колода SPECIAL).
        # Слух без фиксированной локации может перечислять области контакта
        # (`encounter_areas`: expedition/ruins — 3101).
        unmarked_rumor = False
        for rumor in state.rumors:
            card = Card.objects.filter(id=rumor.card_id).first()
            if not _rumor_available_at(state, rumor, card, location):
                continue
            if card is not None and effect_has_encounter(card.effect):
                kind = rumor_kind(rumor.card_id)
                if kind not in seen:
                    seen.add(kind)
                    result.append(EncounterOption(
                        kind=kind, card_type=card.card_type, source="rumor"))
            else:
                unmarked_rumor = True
        if unmarked_rumor:
            add(EncounterDeck.SPECIAL, "rumor")
    if any(a.location_id == location for a in state.adventures):
        add(EncounterDeck.SPECIAL, "adventure")

    return result


def is_encounter_available(game: Game, player_id: int, kind: str) -> bool:
    """Доступен ли контакт указанного вида (код колоды) сыщику сейчас."""
    return any(e.kind == kind for e in available_encounters(game, player_id))


# ---------------------------------------------------------------------------
# Розыгрыш контакта
# ---------------------------------------------------------------------------


def _draw_card(
    game: Game, kind: str, *, rng: random.Random | None = None
) -> int:
    """Вытягивает верхнюю карту колоды контактов, возвращает её id.

    Колода хранится в state["encounter_decks"][kind] — модель `Deck`
    («неоткрытые» + «сброс»). При исчерпании сброс перемешивается и
    становится колодой (`Deck.take_top`). Меняет state в памяти.
    """
    state = _state(game)
    deck = state.encounter_decks.get(kind)
    if not deck or deck.is_empty():
        raise EncounterError(f"Колода контактов «{kind}» пуста или не собрана")

    rng = rng or random.Random()
    card_id = deck.take_top(rng)
    if card_id is None:
        raise EncounterError(f"Колода контактов «{kind}» пуста")
    save_game_state(game, state)
    return int(card_id)


def _is_search_kind(kind: str) -> bool:
    """Поисковая ли колода контактов (`search` / `antarctica`)."""
    try:
        return EncounterDeck(kind) in SEARCH_DECKS
    except ValueError:
        return False


def _ambush_instead_of_search(
    game: Game,
    player_id: int,
    kind: str,
    *,
    zone: str | None = None,
    choice: Choice | None = None,
    rng: random.Random | None = None,
) -> EncounterResult:
    """Засада вместо поискового контакта (3100 «Тщательно оберегаемые секреты»).

    «Если сыщик должен разыграть поисковый контакт, вместо этого Монстр
    нападает из засады! Если сыщик победил его, он разыгрывает поисковый
    контакт как обычно». Собирает `AmbushStep` (монстр вслепую из колоды
    обычных монстров; после победы — `ResolveEncounterStep` с
    `ignore_ambush=True`) и применяет через `effects.apply_steps`: монстр
    встаёт в очередь засад (`pending_choice`, kind="combat").

    Возвращает `EncounterResult` без карты (`card=None`, `ambushed=True`).
    """
    from apps.game.engine import effect_models, effects

    location = _location(game, player_id)
    ctx = EffectContext(
        player_id=player_id,
        location=location,
        zone=zone,
        encounter_kind=kind,
        choice=choice or {},
        rng=rng,
    )
    step = effect_models.AmbushStep(
        player_id=player_id,
        victory_steps=[effect_models.ResolveEncounterStep(
            kind=kind, zone=zone, ignore_ambush=True)],
    )
    log = effects.apply_steps(game, [step], ctx)
    return EncounterResult(
        card=None, text="", zone=zone, log=log, ambushed=True)


def resolve_encounter(
    game: Game,
    player_id: int,
    kind: str,
    *,
    zone: str | None = None,
    choice: Choice | None = None,
    use_options: list[str] | None = None,
    rng: random.Random | None = None,
    ignore_ambush: bool = False,
    force: bool = False,
    ongoing_card_id: int | None = None,
) -> EncounterResult:
    """Разыгрывает контакт указанного вида (код колоды) для сыщика.

    Шаги:
    1. Проверяет, что контакт доступен сыщику сейчас (available_encounters).
    2. Вытягивает верхнюю карту колоды (при исчерпании — перетасовка).
    3. Применяет эффект карты с триггером on_encounter (лицевая сторона),
       передавая в контекст локацию, зону и выбор игрока.
    4. Возвращает {card, text, zone, log, effect_errors}.

    zone — выбранная зона для контактов, где нужно выбрать город/глушь/море
    (например, общий контакт). choice — произвольный выбор игрока (передаётся
    в эффект как $choice.*). rng — для детерминированных тестов.

    `force=True` — разыграть контакт БЕЗ проверки доступности (3044
    «Расколотая реальность»: «сыщик в локации 2 может войти в древний
    портал … он разыгрывает контакт в Ином мире» — врат в локации может не
    быть). `ongoing_card_id` — активная карта Мифа, в рамках контакта
    которой разыгрывается этот контакт (пробрасывается в контекст: та же
    карта может менять правила закрытия врат — 3044).

    Меняет Game.state в памяти (колода, эффекты); сохранение и broadcast —
    на стороне сервиса.
    """
    if not force and not is_encounter_available(game, player_id, kind):
        raise EncounterError(f"Контакт «{kind}» недоступен в этой локации")

    if is_rumor_encounter_kind(kind):
        return resolve_rumor_encounter(
            game, player_id, kind, zone=zone, choice=choice,
            use_options=use_options, rng=rng)

    if not ignore_ambush and effect_hooks.ongoing_has_passive_op(
            game, "search_ambush") and _is_search_kind(kind):
        # «Если сыщик должен разыграть поисковый контакт, вместо этого
        # Монстр нападает из засады!» (3100 «Тщательно оберегаемые секреты»)
        return _ambush_instead_of_search(
            game, player_id, kind, zone=zone, choice=choice, rng=rng)

    location = _location(game, player_id)
    card_id = _draw_card(game, kind, rng=rng)

    card = Card.objects.filter(id=card_id).first()
    if card is None:
        raise EncounterError(f"Карта контакта {card_id} не найдена")

    ctx = EffectContext(
        player_id=player_id,
        location=location,
        zone=zone,
        encounter_kind=kind,
        choice=choice or {},
        use_options=list(use_options or []),
        rng=rng,
        ongoing_card_id=ongoing_card_id,
        source_card_id=ongoing_card_id,
    )
    res = effect_hooks.apply_card_effect(
        game, card, player_id=player_id, trigger=EffectTrigger.ON_ENCOUNTER,
        side=0, ctx=ctx
    )

    # «После того, как вы разыграете … контакт» (3099 «Дальние закоулки
    # планеты»): триггер активных карт Мифа после розыгрыша контакта.
    effect_hooks.apply_ongoing_trigger(
        game, EffectTrigger.ON_ENCOUNTER_RESOLVED,
        ctx=EffectContext(
            rng=rng, player_id=player_id, location=location,
            encounter_kind=kind),
    )

    return EncounterResult(
        card=EncounterCardInfo(
            id=card.id,
            name=card.name,
            card_type=card.card_type,
        ),
        text=_card_text(card, zone),
        zone=zone,
        log=res.log,
        effect_errors=[res.error] if res.error else [],
    )


def resolve_rumor_encounter(
    game: Game,
    player_id: int,
    kind: str,
    *,
    zone: str | None = None,
    choice: Choice | None = None,
    use_options: list[str] | None = None,
    rng: random.Random | None = None,
) -> EncounterResult:
    """Разыгрывает контакт самого слуха (`kind="rumor:<card_id>"`).

    Контакт слуха — это текст активной карты Мифа («В качестве контакта
    сыщик в локации N может …»): вместо вытягивания карты из колоды
    применяется триггер `on_encounter` карты слуха. В контекст передаются
    `ongoing_card_id`/`source_card_id` этой карты (чтобы «прекратите этот
    слух» работало через `discard_ongoing`), локация сыщика, зона и выбор
    игрока. Карта из колоды не тянется.

    Возвращает `EncounterResult` (card — карта слуха, text — её текст).
    """
    state = _state(game)
    card_id = _rumor_card_id(kind)
    location = _location(game, player_id)
    card = Card.objects.filter(id=card_id).first()
    if card is None:
        raise EncounterError(f"Карта слуха {card_id} не найдена")
    entry = next(
        (r for r in state.rumors
         if int(r.card_id) == card_id
         and _rumor_available_at(state, r, card, location)),
        None,
    )
    if entry is None:
        raise EncounterError("Слух недоступен в этой локации")

    ctx = EffectContext(
        player_id=player_id,
        location=location,
        zone=zone,
        encounter_kind=kind,
        choice=choice or {},
        use_options=list(use_options or []),
        rng=rng,
        ongoing_card_id=card_id,
        source_card_id=card_id,
    )
    res = effect_hooks.apply_card_effect(
        game, card, player_id=player_id,
        trigger=EffectTrigger.ON_ENCOUNTER, side=0, ctx=ctx,
    )
    effect_hooks.apply_ongoing_trigger(
        game, EffectTrigger.ON_ENCOUNTER_RESOLVED,
        ctx=EffectContext(
            rng=rng, player_id=player_id, location=location,
            encounter_kind=kind),
    )
    return EncounterResult(
        card=EncounterCardInfo(
            id=card.id, name=card.name, card_type=card.card_type),
        text=_card_text(card, zone),
        zone=zone,
        log=res.log,
        effect_errors=[res.error] if res.error else [],
    )


def _card_text(card: Card, zone: str | None = None) -> str:
    """Текст лицевой стороны карты контакта (для лога/UI).

    У контактов текст разбит по зонам (Город/Глушь/Море). Если zone задан —
    возвращаем текст этой зоны; иначе — все зоны через пустую строку.
    Для карт Мифа (контакт слуха) зон нет — берём `body_text` стороны
    (или тексты `parts`).
    """
    sides = (card.data or {}).get("sides") or []
    if not sides:
        return ""
    zones = sides[0].get("zones") or []
    if zone:
        for z in zones:
            if isinstance(z, dict) and z.get("name") == zone:
                return z.get("text", "")
    texts = [z.get("text", "") for z in zones if isinstance(z, dict)]
    if texts:
        return "\n\n".join(t for t in texts if t)
    body = sides[0].get("body_text")
    if body:
        return str(body)
    parts = sides[0].get("parts") or []
    return "\n\n".join(
        str(p.get("text") or "") for p in parts
        if isinstance(p, dict) and p.get("text")
    )
