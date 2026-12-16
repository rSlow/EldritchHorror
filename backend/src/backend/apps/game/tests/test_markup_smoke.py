"""Авто-smoke разметки эффектов (core.json / dl.json / fl.json / investigators.json).

Стратегия тестирования разметки (docs/backlog.md, «Тесты разметки контента:
гибрид + авто-smoke»): механика — юнит-тестами, сложные карты — детальными
семантическими тестами, простые — этим авто-smoke. Здесь КАЖДАЯ размеченная
карта из `data/effects/{core,dl,fl,investigators}.json` прогоняется через движок
в песочнице:

- все стороны карты и все триггеры (основной + `extra`);
- контакты — по всем зонам карты (из `data/cards`, обычно Город/Глушь/Море);
- детерминированный rng — два прогона: 1 (провал) и 6 (успех);
- pending-выборы разрешаются автоматически: обязательные — первым вариантом,
  необязательные/реакции/перебросы — отказом, немедленный бой — снятием;
- проверяется: нет исключений/ошибок разметки (`EffectError`) и
  `Game.state` после прогона валиден по `state_models.GameState`.

Ловит опечатки в op/полях/ссылках на всех картах при малом времени прогона;
соответствие тексту карты — вычитка при разметке.
"""

from __future__ import annotations

import io
import json
import random
from functools import lru_cache
from pathlib import Path

from django.test import TestCase

from apps.game.engine import effect_hooks, effects, phases, reactions
from apps.game.engine import state as state_mod
from apps.game.engine.state_models import (
    ITEM_BUCKETS,
    ClueOnBoard,
    Deck,
    EncounterDeck,
    Gate,
    Monster,
    TicketItem,
    make_card_item,
)
from apps.game.engine.traits import MythosKind, parse_traits
from apps.game.models import Card, Game, Player
from apps.users.models import User

# Разметка, которую прогоняем (файлы data/effects/<имя>.json)
MARKUP_FILES = ("core", "dl", "fl", "sr", "investigators")
# Детерминированный rng: провал (1) и успех (6) проверки
RNG_VALUES = (1, 6)
# Зоны контакта (fallback, если у карты нет зон в данных)
CONTACT_ZONES = ("Город", "Глушь", "Море")
# Типы карт-монстров (триггеры на обороте карты, контекст — монстр на поле)
MONSTER_TYPES = (Card.CardType.MONSTER, Card.CardType.EPIC_MONSTER)
MYTHOS_KINDS = {kind.value for kind in MythosKind}
# Предел авто-разрешения pending (защита от зацикливания разметки).
# 80 — с запасом: «Несметная орда» (3088) ставит бой с каждым монстром в
# локации, а в песочнице smoke все размеченные монстры лежат в Аркхэме.
MAX_PENDING_STEPS = 80


@lru_cache(maxsize=None)
def _load_markup(name: str) -> dict[str, dict]:
    """Разметка из `data/effects/<name>.json` (кэш на процесс)."""
    return json.load(io.open(f"data/effects/{name}.json", encoding="utf-8"))


@lru_cache(maxsize=1)
def _data_cards() -> dict[int, dict]:
    """Сырые карты всех наборов `data/cards/<set>/<group>.json`: {id: карта}."""
    cards: dict[int, dict] = {}
    for path in sorted(Path("data/cards").glob("*/*.json")):
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(raw, list):
            continue
        for card in raw:
            if isinstance(card, dict) and card.get("id") is not None:
                cards.setdefault(int(card["id"]), card)
    return cards


def _int_or_none(value) -> int | None:
    """Цена карты («Цена» в meta) → int или None."""
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _side_entries(effect: dict) -> list[tuple[int, str | None]]:
    """Пары (сторона, триггер) разметки: основной триггер + все `extra`.

    `trigger=None` — сторона без триггера, но с шагами (применяем сторону
    целиком). Сторона без триггера и без шагов пропускается.
    """
    if "front" in effect or "back" in effect:
        sides = ((0, effect.get("front")), (1, effect.get("back")))
    else:
        sides = ((0, effect),)
    entries: list[tuple[int, str | None]] = []
    for side, data in sides:
        if not isinstance(data, dict):
            continue
        triggers: list[str] = []
        if data.get("trigger"):
            triggers.append(data["trigger"])
        for extra in data.get("extra") or []:
            if isinstance(extra, dict) and extra.get("trigger"):
                triggers.append(extra["trigger"])
        if not triggers:
            if not data.get("steps"):
                continue
            triggers.append(None)
        for trigger in triggers:
            entries.append((side, trigger))
    return entries


def _zones_for(raw: dict) -> list[str]:
    """Зоны контакта из данных карты (`sides[0].zones`), иначе дефолтные."""
    sides = raw.get("sides") or []
    if sides and isinstance(sides[0], dict):
        zones = [
            zone.get("name") for zone in (sides[0].get("zones") or [])
            if isinstance(zone, dict) and zone.get("name")
        ]
        if zones:
            return zones
    return list(CONTACT_ZONES)


def _mythos_kind(raw: dict) -> str | None:
    """Тип карты Мифа (`meta.Признак`) для `ctx.mythos_kind` (или None)."""
    value = (raw.get("meta") or {}).get("Признак")
    return value if value in MYTHOS_KINDS else None


def _iter_steps(steps):
    """Обходит шаги разметки рекурсивно (ветки/варианты/отложенные шаги).

    Рекурсия — только по спискам шагов: одноимённые числовые поля (например
    `advance_omen.steps` — число делений знамения) не обходятся.
    """
    if not isinstance(steps, list):
        return
    for step in steps:
        if not isinstance(step, dict):
            continue
        yield step
        for key in ("then", "else", "steps", "victory_steps",
                    "otherwise_steps"):
            yield from _iter_steps(step.get(key))
        for variant in step.get("variants") or []:
            if isinstance(variant, dict):
                yield from _iter_steps(variant.get("steps"))
        for branch in step.get("branches") or []:
            if isinstance(branch, dict):
                yield from _iter_steps(branch.get("steps"))


@lru_cache(maxsize=1)
def _needed_conditions() -> tuple[frozenset[str], frozenset[str]]:
    """Коды и категории состояний, встречающиеся в разметке.

    Нужны, чтобы колода состояний в песочнице была КОМПАКТНОЙ: поиск по
    коду/категории (`draw_condition`) перебирает колоду запросами к БД, и
    полная колода (231 карта) замедляет прогон на секунды.
    """
    codes: set[str] = set()
    subtypes: set[str] = set()
    for name in MARKUP_FILES:
        for effect in _load_markup(name).values():
            sides = (
                [effect.get("front"), effect.get("back")]
                if ("front" in effect or "back" in effect) else [effect])
            for side in sides:
                if not isinstance(side, dict):
                    continue
                steps = list(side.get("steps") or [])
                for extra in side.get("extra") or []:
                    if isinstance(extra, dict):
                        steps.extend(extra.get("steps") or [])
                for step in _iter_steps(steps):
                    if step.get("op") == "gain_condition":
                        if step.get("code"):
                            codes.add(str(step["code"]))
                        if step.get("subtype"):
                            subtypes.add(str(step["subtype"]))
    return frozenset(codes), frozenset(subtypes)


class MarkupSmokeTests(TestCase):
    """Авто-smoke всех размеченных карт: нет исключений, state валиден.

    Песочница собирается один раз на класс (`setUpTestData`): партия с двумя
    сыщиками, ВСЕ карты данных (`data/cards`) с наложенной разметкой
    (`data/effects`), колоды/поле из `build_initial_state`, врата/улики на
    поле, монстры-токены для каждой размеченной карты монстра. Перед каждым
    прогоном `Game.state` восстанавливается из снимка (JSON).
    """

    maxDiff = None

    @classmethod
    def setUpTestData(cls):
        cls.host = User.objects.create_user(email="smoke@test.ru", password="x")
        cls.game = Game.objects.create(
            code="SMK001", host=cls.host, max_players=4)
        cls.players = []
        for index in range(2):
            user = User.objects.create_user(
                email=f"smoke{index}@test.ru", password="x")
            cls.players.append(Player.objects.create(
                game=cls.game, user=user, seat_order=index))
        # Разметка всех трёх файлов: {external_id: эффект}
        markup: dict[int, dict] = {}
        for name in MARKUP_FILES:
            for ext_id, effect in _load_markup(name).items():
                markup[int(ext_id)] = effect
        # Все карты данных + наложенная разметка (реальные типы/данные карт)
        rows = []
        for ext_id, raw in sorted(_data_cards().items()):
            meta = raw.get("meta") or {}
            rows.append(Card(
                external_id=ext_id,
                name=raw.get("name") or f"Карта {ext_id}",
                card_type=raw.get("type") or Card.CardType.OTHER,
                subtype=meta.get("Признак", ""),
                number=meta.get("Номер", ""),
                ancient=meta.get("Древний", ""),
                cost=_int_or_none(meta.get("Цена")),
                data=raw,
                effect=markup.get(ext_id) or {},
            ))
        Card.objects.bulk_create(rows, batch_size=500)
        # {external_id: pk} — объекты Card в TestData не держим (дорогой
        # deepcopy на каждый тест-метод); карты читаются в `_smoke_file`
        cls.markup_pks = {
            ext_id: card.id
            for ext_id, card in Card.objects.in_bulk(
                list(markup), field_name="external_id").items()
        }
        cls.player_ids = [player.id for player in cls.players]
        # Древний и листы сыщиков — реальные карты данных
        ancient = Card.objects.filter(
            card_type=Card.CardType.ANCIENT).order_by("external_id").first()
        sheets = list(Card.objects.filter(
            card_type=Card.CardType.INVESTIGATOR).order_by("external_id")[:2])
        for player, sheet in zip(cls.players, sheets):
            player.investigator = sheet
            player.save(update_fields=["investigator"])
        cls.game.ancient = ancient
        cls.game.lead_investigator = cls.players[0]
        cls.game.current_round = 1
        cls.game.save(update_fields=[
            "ancient", "lead_investigator", "current_round"])
        gs = state_mod.build_initial_state(cls.game, [], rng=random.Random(1))
        state_mod.save_game_state(cls.game, gs)
        cls._enrich_state()
        phases.init_turn(cls.game)
        cls.base_state_json = json.dumps(cls.game.state, ensure_ascii=False)

    @classmethod
    def _enrich_state(cls) -> None:
        """Наполняет песочницу сущностями, на которые ссылается разметка."""
        gs = state_mod.load_game_state(cls.game)
        gs.doom = 12  # далеко от пробуждения, эффекты безысходности работают
        locations = ("arkham", "london")
        item_cards = {
            "asset": list(Card.objects.filter(
                card_type=Card.CardType.ASSET).order_by("external_id")[:4]),
            "artifact": list(Card.objects.filter(
                card_type=Card.CardType.ARTIFACT).order_by("external_id")[:4]),
            "spell": list(Card.objects.filter(
                card_type=Card.CardType.SPELL).order_by("external_id")[:4]),
            "unique": list(Card.objects.filter(
                card_type=Card.CardType.UNIQUE_ASSET
            ).order_by("external_id")[:4]),
        }
        for index, player in enumerate(cls.players):
            inv = gs.investigators[player.id]
            inv.location_id = locations[index]
            inv.inventory.add_clues(3)
            inv.inventory.add_focus(1)
            inv.inventory.add_resources(1)
            inv.inventory.tickets.append(TicketItem(transport="train"))
            for kind, cards in item_cards.items():
                if not cards:
                    continue
                card = cards[index % len(cards)]
                bucket = ITEM_BUCKETS[kind]
                getattr(inv.inventory, bucket).append(make_card_item(
                    kind, card_id=card.id, name=card.name,
                    subtype=card.subtype))
        # Компактная колода состояний: по одной карте на каждый код и
        # каждую категорию из разметки (поиск по коду перебирает колоду)
        need_codes, need_subtypes = _needed_conditions()
        condition_cards = []
        have_codes: set[str] = set()
        have_subtypes: set[str] = set()
        conditions_by_code: dict[str, Card] = {}
        for card in Card.objects.filter(
                card_type=Card.CardType.CONDITION).order_by("external_id"):
            code = str(
                ((card.data or {}).get("meta") or {}).get("code") or "")
            card_traits = parse_traits(card.subtype)
            wanted_code = code in need_codes and code not in have_codes
            wanted_subtype = any(
                card_traits.matches(sub) and sub not in have_subtypes
                for sub in need_subtypes)
            if not (wanted_code or wanted_subtype):
                continue
            condition_cards.append(card)
            if wanted_code:
                have_codes.add(code)
            if code and code not in conditions_by_code:
                conditions_by_code[code] = card
            for sub in need_subtypes:
                if card_traits.matches(sub):
                    have_subtypes.add(sub)
        # Состояния сыщиков: «Проклятие» (сыщик 1) и «Долг» (сыщик 2) —
        # чтобы работали discard_condition/условия has_condition
        for index, code in enumerate(("curse", "debt")):
            card = conditions_by_code.get(code)
            if card is None:
                continue
            gs.investigators[cls.players[index].id].inventory.add_condition(
                card.name, card_id=card.id, subtype=card.subtype, code=code)
        # Монстры-токены: по одному на каждую размеченную карту монстра
        monsters = []
        for card in Card.objects.filter(
                card_type__in=list(MONSTER_TYPES)).order_by("external_id"):
            if not card.effect:
                continue
            meta = (card.data or {}).get("meta") or {}
            horror, damage = state_mod.monster_checks(card)
            monsters.append(Monster(
                token_id=len(monsters) + 1,
                card_id=card.id,
                name=card.name,
                location_id=locations[0],
                toughness=state_mod.parse_toughness(
                    meta.get("Стойкость", "1"), cls.game),
                current_health=0,
                horror=horror,
                damage=damage,
                epic=card.card_type == Card.CardType.EPIC_MONSTER,
            ))
        # «Тренировочный» монстр (без карты, огромная стойкость): на него
        # указывает ctx.monster_token_id, чтобы цепочки урона не убивали
        # цель посреди эффекта (604/605: лицо + оборот бьют одного монстра)
        monsters.append(Monster(
            token_id=len(monsters) + 1,
            name="Тренировочный монстр",
            location_id=locations[0],
            toughness=99,
        ))
        gs.monsters = monsters
        gs.gates = [
            Gate(location_id=locations[0], symbol="синий"),
            Gate(location_id=locations[1], symbol="красный"),
        ]
        gs.clues_on_board = [
            ClueOnBoard(location_id=locations[0],
                        token_location_id=locations[0]),
            ClueOnBoard(location_id=locations[1],
                        token_location_id=locations[1]),
        ]
        # Компактные колоды: снимок состояния остаётся маленьким (иначе в
        # него попадают все 2757 карт данных и каждый прогон медленный)
        def _ids(card_type, limit=None):
            qs = Card.objects.filter(card_type=card_type).order_by(
                "external_id")
            if limit is not None:
                qs = qs[:limit]
            return [card.id for card in qs]

        asset_ids = [card.id for card in item_cards["asset"]]
        gs.asset_deck = Deck(cards=asset_ids[4:])
        gs.asset_reserve = asset_ids[:4]
        gs.artifact_deck = Deck(cards=[c.id for c in item_cards["artifact"]])
        gs.spell_deck = Deck(cards=[c.id for c in item_cards["spell"]])
        gs.unique_deck = Deck(cards=[c.id for c in item_cards["unique"]])
        gs.condition_deck = Deck(cards=[c.id for c in condition_cards])
        gs.monster_deck = Deck(cards=_ids(Card.CardType.MONSTER, 6))
        gs.encounter_decks = {
            EncounterDeck.GENERAL: Deck(cards=_ids("Общий контакт", 8)),
        }
        state_mod.save_game_state(cls.game, gs)

        cls.base_state_json = json.dumps(cls.game.state, ensure_ascii=False)

    @staticmethod
    def _rng(value: int) -> random.Random:
        """Детерминированный rng: `randint` всегда возвращает value."""
        rng = random.Random()
        rng.randint = lambda a, b: value
        return rng

    @staticmethod
    def _put_in_inventory(inv, card: Card) -> None:
        """Кладёт карту-источник в инвентарь сыщика.

        Нужно, чтобы `flip_self`/`discard_self` (поиск карты-источника в
        инвентаре) работали так же, как в реальной партии.
        """
        kind = {
            Card.CardType.ASSET: "asset",
            Card.CardType.UNIQUE_ASSET: "unique",
            Card.CardType.SPELL: "spell",
            Card.CardType.ARTIFACT: "artifact",
        }.get(card.card_type)
        if kind is not None:
            items = getattr(inv.inventory, ITEM_BUCKETS[kind])
            if not any(getattr(item, "card_id", None) == card.id
                       for item in items):
                items.append(make_card_item(
                    kind, card_id=card.id, name=card.name,
                    subtype=card.subtype))
        elif card.card_type == Card.CardType.CONDITION:
            if not any(c.card_id == card.id for c in inv.inventory.conditions):
                meta = (card.data or {}).get("meta") or {}
                inv.inventory.add_condition(
                    card.name, card_id=card.id, subtype=card.subtype,
                    code=meta.get("code", ""))

    def _resolve_pending(self, rng) -> None:
        """Авто-разрешение очереди pending-выборов после применения эффекта.

        Обязательные выборы — первый вариант (`options[0]`); необязательные
        шаги, реакции, pre-flight опции и перебросы — отказом (`apply=False`);
        немедленный бой (`kind="combat"`, разрешается через `/fight`) —
        снятием ожидания.
        """
        for _ in range(MAX_PENDING_STEPS):
            pending = reactions.get_pending(self.game)
            if pending is None:
                return
            kind = pending.kind
            if kind == "combat":
                reactions.clear_pending(self.game, pending.id)
                continue
            if kind in ("reaction", "optional", "confirm", "check_reroll",
                        "grant"):
                reactions.resolve(
                    self.game, pending.player_id, pending.id, False, rng=rng)
                continue
            options = list(pending.options or [])
            if not options:
                reactions.clear_pending(self.game, pending.id)
                continue
            first = options[0]
            if kind in ("location", "gate"):
                reactions.resolve(
                    self.game, pending.player_id, pending.id, True, rng=rng,
                    location=first)
            elif kind == "choose_effect":
                reactions.resolve(
                    self.game, pending.player_id, pending.id, True, rng=rng,
                    choice={"variant": int(first)})
            elif kind == "item":
                reactions.resolve(
                    self.game, pending.player_id, pending.id, True, rng=rng,
                    choice={"card_id": int(first)})
            elif kind == "items":
                reactions.resolve(
                    self.game, pending.player_id, pending.id, True, rng=rng,
                    choice={"card_ids": [int(first)]})
            elif kind == "monster":
                reactions.resolve(
                    self.game, pending.player_id, pending.id, True, rng=rng,
                    choice={"monster_token_id": int(first)})
            elif kind == "player":
                reactions.resolve(
                    self.game, pending.player_id, pending.id, True, rng=rng,
                    choice={"player_id": int(first)})
            elif kind == "skill":
                reactions.resolve(
                    self.game, pending.player_id, pending.id, True, rng=rng,
                    choice={"skill": first})
            elif kind == "condition":
                reactions.resolve(
                    self.game, pending.player_id, pending.id, True, rng=rng,
                    choice={"condition": first})
            elif kind == "gate_token":
                reactions.resolve(
                    self.game, pending.player_id, pending.id, True, rng=rng,
                    choice={"gate_token": int(first)})
            elif kind == "gate_tokens":
                reactions.resolve(
                    self.game, pending.player_id, pending.id, True, rng=rng,
                    choice={"gate_tokens_top": [int(first)]})
            elif kind == "omen":
                reactions.resolve(
                    self.game, pending.player_id, pending.id, True, rng=rng,
                    choice={"omen": int(first)})
            elif kind == "ongoing":
                reactions.resolve(
                    self.game, pending.player_id, pending.id, True, rng=rng,
                    choice={"ongoing_card_id": int(first)})
            else:
                # Неизвестный вид — снимаем, чтобы не зациклиться
                reactions.clear_pending(self.game, pending.id)
        self.fail("pending-выборы не разрешились за "
                  f"{MAX_PENDING_STEPS} шагов")

    @staticmethod
    def _choice_bag(gs, inv, player_id: int) -> dict:
        """«Выбор игрока» для legacy-ссылок `$choice.*` в разметке.

        Старые карты (204, 218, 2019, 2025 и др.) читают выбор клиента из
        `choice` запроса напрямую, новые спрашивают через pending. Даём
        осмысленные значения для всех ключей, встречающихся в разметке.
        """
        item_id = None
        asset_id = None
        for kind in ("asset", "unique", "spell", "artifact"):
            items = getattr(inv.inventory, ITEM_BUCKETS[kind])
            if not items:
                continue
            if item_id is None:
                item_id = items[0].card_id
            if kind == "asset":
                asset_id = items[0].card_id
        condition = (
            inv.inventory.conditions[0].name
            if inv.inventory.conditions else "")
        dummy = next((m for m in gs.monsters if m.card_id is None), None)
        gate = gs.gates[0] if gs.gates else None
        return {
            "location": inv.location_id,
            "gate_location": gate.location_id if gate else inv.location_id,
            "card_id": item_id,
            "asset_id": asset_id,
            "monster_token_id": dummy.token_id if dummy else None,
            "condition": condition,
            "player_id": player_id,
        }

    def _run_case(self, card: Card, side: int, trigger: str | None,
                  rng_value: int, zone: str | None = None) -> None:
        """Один прогон (карта, сторона, триггер[, зона]) в чистой песочнице."""
        self.game.state = json.loads(self.base_state_json)
        gs = state_mod.load_game_state(self.game)
        p1 = self.player_ids[0]
        inv = gs.investigators[p1]
        raw = card.data or {}
        rng = self._rng(rng_value)
        ctx = effects.EffectContext(
            rng=rng, choice=self._choice_bag(gs, inv, p1))
        hook_player_id = p1
        # Цель ctx.monster_token_id — тренировочный монстр (card_id=None)
        monster_at = next(
            (m for m in gs.monsters
             if m.location_id == inv.location_id and m.card_id is None), None)
        if card.card_type in MONSTER_TYPES:
            # Триггеры оборота карты монстра: контекст — монстр на поле
            monster = next(
                (m for m in gs.monsters if m.card_id == card.id), None)
            self.assertIsNotNone(
                monster, f"нет монстра-токена для карты {card.external_id}")
            ctx.player_id = p1
            ctx.location = monster.location_id
            ctx.monster_token_id = monster.token_id
        elif trigger == "on_mythos":
            # Карта Мифа: контекст — ведущий сыщик, player_id хука = 0
            ctx.player_id = self.game.lead_investigator_id or p1
            ctx.mythos_kind = _mythos_kind(raw)
            hook_player_id = 0
        elif card.card_type == Card.CardType.INVESTIGATOR:
            # Лист сыщика в песочнице — лист активного сыщика
            inv.card_id = card.id
            ctx.player_id = p1
            ctx.location = inv.location_id
            if monster_at is not None:
                ctx.monster_token_id = monster_at.token_id
        elif trigger == "on_encounter":
            # Контакт: зона из данных карты (Город/Глушь/Море)
            ctx.player_id = p1
            ctx.location = inv.location_id
            ctx.zone = zone
        else:
            # Карта у сыщика в инвентаре (имущество/состояние)
            ctx.player_id = p1
            ctx.location = inv.location_id
            if trigger == "on_check":
                ctx.successes = 1
            if monster_at is not None:
                ctx.monster_token_id = monster_at.token_id
            self._put_in_inventory(inv, card)
        state_mod.save_game_state(self.game, gs)
        run = effect_hooks.apply_card_effect(
            self.game, card, player_id=hook_player_id, trigger=trigger,
            side=side, ctx=ctx)
        self.assertFalse(run.error, f"ошибка разметки: {run.error}")
        self._resolve_pending(rng)
        # Состояние после прогона валидно по state_models.GameState
        state_mod.load_game_state(self.game)

    def _smoke_file(self, name: str) -> None:
        """Прогоняет все карты файла разметки по сторонам/триггерам/зонам."""
        markup = _load_markup(name)
        cards = Card.objects.in_bulk(list(self.markup_pks.values()))
        for ext_id in sorted(markup, key=int):
            card = cards[self.markup_pks[int(ext_id)]]
            raw = card.data or {}
            for side, trigger in _side_entries(markup[ext_id]):
                zones = (
                    _zones_for(raw) if trigger == "on_encounter" else [None])
                for zone in zones:
                    for rng_value in RNG_VALUES:
                        with self.subTest(
                                card=ext_id, side=side, trigger=trigger,
                                zone=zone, rng=rng_value):
                            self._run_case(
                                card, side, trigger, rng_value, zone=zone)

    def test_core_smoke(self):
        """Все размеченные карты core.json."""
        self._smoke_file("core")

    def test_dl_smoke(self):
        """Все размеченные карты dl.json."""
        self._smoke_file("dl")

    def test_fl_smoke(self):
        """Все размеченные карты fl.json."""
        self._smoke_file("fl")

    def test_sr_smoke(self):
        """Все размеченные карты sr.json («Таинственные руины»)."""
        self._smoke_file("sr")

    def test_investigators_smoke(self):
        """Все размеченные листы сыщиков investigators.json."""
        self._smoke_file("investigators")
