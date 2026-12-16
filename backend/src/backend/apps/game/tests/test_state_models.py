"""Тесты коллекций `GameState` с типизированными ключами.

Ключи коллекций в state — внешняя идентичность (player_id, код колоды).
В модели они типизированы (`int`, `EncounterDeck`), а в JSON остаются
строками; тесты фиксируют оба поведения.
"""

from __future__ import annotations

from typing import get_args

from django.test import TestCase
from pydantic import ValidationError

from apps.game.models import Game
from apps.game.engine.state import (
    location_name,
    resolve_location_id,
    save_game_state,
    save_investigator,
)
from apps.game.engine.state_models import (
    INVENTORY_ALL_BUCKETS,
    INVENTORY_BUCKETS,
    ITEM_BUCKETS,
    ITEM_CLASSES,
    CardTokenKind,
    Choice,
    Deck,
    EncounterDeck,
    GameState,
    Inventory,
    InvestigatorState,
    ItemType,
    Monster,
    WorldLocation,
)
from apps.users.models import User


class CollectionKeyTests(TestCase):
    """Ключи investigators/encounter_decks: типы и JSON-граница."""

    def setUp(self):
        self.host = User.objects.create_user(email="sm@test.ru", password="x")
        self.game = Game.objects.create(code="SM001", host=self.host)

    def test_investigator_keys_coerced_to_int(self):
        """JSON-ключи "7" валидируются в int 7 (внешняя идентичность)."""
        gs = GameState.model_validate(
            {"investigators": {"7": {"location_id": "arkham"}}}
        )
        self.assertEqual(list(gs.investigators), [7])
        self.assertIn(7, gs.investigators)

    def test_encounter_deck_keys_typed(self):
        """Коды колод валидируются в EncounterDeck; неизвестный код — ошибка."""
        gs = GameState.model_validate(
            {"encounter_decks": {"america": {"cards": [1]}}}
        )
        self.assertIn(EncounterDeck.AMERICA, gs.encounter_decks)
        with self.assertRaises(ValidationError):
            GameState.model_validate(
                {"encounter_decks": {"unknown": {"cards": []}}}
            )

    def test_save_game_state_writes_json_keys(self):
        """save_game_state пишет JSON (ключи-строки), но модель — типизирована."""
        gs = GameState()
        gs.investigators[1] = InvestigatorState(location_id="arkham")
        gs.encounter_decks[EncounterDeck.AMERICA] = Deck(cards=[5])
        save_game_state(self.game, gs)
        self.assertEqual(list(self.game.state["investigators"]), ["1"])
        self.assertEqual(list(self.game.state["encounter_decks"]), ["america"])

    def test_monster_checks_parsed_to_model(self):
        """horror/damage монстра валидируются из JSON в MonsterCheck."""
        monster = Monster.model_validate({
            "token_id": 1,
            "horror": {"skill": "Воля", "amount": 2},
            "damage": {"skill": "Сила", "modifier": -1, "amount": 1},
        })
        self.assertEqual(monster.horror.skill, "Воля")
        self.assertEqual(monster.horror.amount, 2)
        self.assertEqual(monster.damage.modifier, -1)

    def test_world_and_board_entities_parsed(self):
        """world/expedition/ruins/rumors/mythos_deck — модели, не dict."""
        state = GameState.model_validate({
            "world": {"arkham": {"id": "arkham", "type": "city",
                                 "decks": ["america"]}},
            "expedition": {"location_id": "rome"},
            "ruins": {"location_id": "himalayas"},
            "rumors": [{"card_id": 5, "name": "Слух",
                        "location_id": "london"}],
            "mythos_deck": [{"card_id": 7, "name": "Миф",
                             "stage": "stage_1"}],
        })
        self.assertEqual(state.world["arkham"].type, "city")
        self.assertEqual(state.world["arkham"].decks, ["america"])
        self.assertEqual(state.expedition.location_id, "rome")
        self.assertEqual(state.ruins.location_id, "himalayas")
        self.assertEqual(state.rumors[0].card_id, 5)
        self.assertEqual(state.mythos_deck[0].stage, "stage_1")

    def test_location_helpers(self):
        """resolve_location_id принимает имя/id; location_name — id → имя."""
        world = {"arkham": WorldLocation(id="arkham", name="Аркхэм")}
        self.assertEqual(resolve_location_id(world, "Аркхэм"), "arkham")
        self.assertEqual(resolve_location_id(world, "arkham"), "arkham")
        self.assertEqual(location_name(world, "arkham"), "Аркхэм")
        self.assertEqual(location_name(world, "unknown"), "unknown")

    def test_choice_accepts_arbitrary_keys(self):
        """`Choice` — модель с extra-полями (ключи задаёт разметка карты)."""
        choice = Choice.model_validate({"location": "arkham", "token_id": 7})
        self.assertEqual(choice.location, "arkham")
        self.assertEqual(choice.token_id, 7)

    def test_save_writes_location_id_key(self):
        """save_investigator пишет JSON-ключ `location_id`, не `location`."""
        self.game.state = {"investigators": {"1": {"location_id": "arkham"}}}
        save_investigator(self.game, 1, InvestigatorState(location_id="london"))
        raw = self.game.state["investigators"]["1"]
        self.assertEqual(raw["location_id"], "london")
        self.assertNotIn("location", raw)


class InventoryBucketTests(TestCase):
    """Корзины инвентаря: единый источник (`ITEM_BUCKETS`/`INVENTORY_BUCKETS`)."""

    def test_item_types_match_buckets_and_classes(self):
        """Ключи `ITEM_BUCKETS` = `ItemType` = ключи `ITEM_CLASSES`."""
        self.assertEqual(set(ITEM_BUCKETS), set(get_args(ItemType)))
        self.assertEqual(set(ITEM_BUCKETS), set(ITEM_CLASSES))

    def test_buckets_are_inventory_fields(self):
        """Все корзины — поля модели `Inventory` (карты + жетоны)."""
        fields = set(Inventory.model_fields)
        self.assertEqual(set(INVENTORY_BUCKETS), set(ITEM_BUCKETS.values()))
        self.assertTrue(set(INVENTORY_ALL_BUCKETS) <= fields)

    def test_item_bucket_maps_and_errors(self):
        """`effects._item_bucket` берёт корзину из `ITEM_BUCKETS`."""
        from apps.game.engine.effects import EffectError, _item_bucket

        self.assertEqual(_item_bucket("asset"), "assets")
        self.assertEqual(_item_bucket("condition"), "conditions")
        with self.assertRaises(EffectError):
            _item_bucket("unknown")


class CardTokenKindTests(TestCase):
    """Виды жетонов на карте: единый enum `CardTokenKind`.

    Значения enum — поля `CardTokens`, а также виды жетонов в
    `ongoing.CARD_TOKEN_KINDS`, `personal.TOKEN_KINDS` и DSL
    (`place_card_token`/`discard_card_token`/`count`/`card_tokens_at_least`).
    """

    def test_enum_values_are_card_tokens_fields(self):
        """Каждое значение enum — поле модели `CardTokens` (и наоборот)."""
        from apps.game.engine.state_models import CARD_TOKEN_KINDS, CardTokens

        self.assertEqual(CARD_TOKEN_KINDS, tuple(k.value for k in CardTokenKind))
        self.assertEqual(set(CARD_TOKEN_KINDS), set(CardTokens.model_fields))

    def test_engine_lists_use_same_enum(self):
        """`ongoing`/`personal` не дублируют список видов жетонов."""
        from apps.game.engine import ongoing, personal
        from apps.game.engine.state_models import CARD_TOKEN_KINDS

        self.assertEqual(ongoing.CARD_TOKEN_KINDS, CARD_TOKEN_KINDS)
        self.assertEqual(personal.TOKEN_KINDS, CARD_TOKEN_KINDS)

    def test_focus_is_card_token_kind(self):
        """Жетон собранности (`focus`) — жетон карты (4450 «Исследовать руины»)."""
        from apps.game.engine import ongoing
        from apps.game.engine.state_models import CardTokens

        self.assertIn(CardTokenKind.FOCUS.value, ongoing.CARD_TOKEN_KINDS)
        tokens = CardTokens(focus=2)
        self.assertEqual(tokens.focus, 2)
        self.assertEqual(tokens.clue, 0)

    def test_unknown_kind_rejected(self):
        """Неизвестный вид жетона — `ValueError` в `ongoing`/`personal`."""
        from apps.game.engine import ongoing, personal
        from apps.game.engine.state_models import GameState

        state = GameState()
        with self.assertRaises(ValueError):
            ongoing.add_card_tokens(state, kind="unknown", card_id=1)
        with self.assertRaises(ValueError):
            personal.count_personal_tokens(state, 1, kind="unknown")

    def test_dsl_accepts_enum_kinds(self):
        """DSL валидирует `kind` по enum: `focus` — ок, мусор — ошибка."""
        from apps.game.engine import effect_models

        step = effect_models.parse_step(
            {"op": "place_card_token", "kind": "focus"})
        self.assertEqual(step.kind, "focus")
        cond = effect_models.parse_condition(
            {"type": "card_tokens_at_least", "kind": "focus", "amount": 1})
        self.assertEqual(cond.kind, "focus")
        with self.assertRaises(ValidationError):
            effect_models.parse_step(
                {"op": "place_card_token", "kind": "unknown"})
        with self.assertRaises(ValidationError):
            effect_models.parse_condition(
                {"type": "card_tokens_at_least", "kind": "unknown",
                 "amount": 1})


class FocusTokensTests(TestCase):
    """Жетоны собранности: максимум 2 одновременно (правило «Собранность»)."""

    def test_add_focus_capped_at_two(self):
        inv = Inventory()
        inv.add_focus(5)
        self.assertEqual(inv.focus_count(), 2)
        inv.spend_focus(1)
        inv.add_focus(2)
        self.assertEqual(inv.focus_count(), 2)
