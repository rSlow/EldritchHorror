"""Тесты коллекций `GameState` с типизированными ключами.

Ключи коллекций в state — внешняя идентичность (player_id, код колоды).
В модели они типизированы (`int`, `EncounterDeck`), а в JSON остаются
строками; тесты фиксируют оба поведения.
"""

from __future__ import annotations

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
    Choice,
    Deck,
    EncounterDeck,
    GameState,
    InvestigatorState,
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
            {"investigators": {"7": {"location": "arkham"}}}
        )
        self.assertEqual(list(gs.investigators), [7])
        self.assertIn(7, gs.investigators)

    def test_encounter_deck_keys_typed(self):
        """Коды колод валидируются в EncounterDeck; неизвестный код — ошибка."""
        gs = GameState.model_validate(
            {"encounter_decks": {"america": {"cards": [1], "index": 0}}}
        )
        self.assertIn(EncounterDeck.AMERICA, gs.encounter_decks)
        with self.assertRaises(ValidationError):
            GameState.model_validate(
                {"encounter_decks": {"unknown": {"cards": []}}}
            )

    def test_save_game_state_writes_json_keys(self):
        """save_game_state пишет JSON (ключи-строки), но модель — типизирована."""
        gs = GameState()
        gs.investigators[1] = InvestigatorState(location="arkham")
        gs.encounter_decks[EncounterDeck.AMERICA] = Deck(cards=[5], index=0)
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
            "expedition": {"location": "rome"},
            "ruins": {"location": "himalayas"},
            "rumors": [{"card_id": 5, "name": "Слух",
                        "location": "london"}],
            "mythos_deck": [{"card_id": 7, "name": "Миф",
                             "stage": "stage_1"}],
        })
        self.assertEqual(state.world["arkham"].type, "city")
        self.assertEqual(state.world["arkham"].decks, ["america"])
        self.assertEqual(state.expedition.location_id, "rome")
        self.assertEqual(state.ruins.location_id, "himalayas")
        self.assertEqual(state.rumors[0].card_id, 5)
        self.assertEqual(state.mythos_deck[0].stage, "stage_1")

    def test_legacy_location_names_converted_to_ids(self):
        """Старые состояния с именами локаций нормализуются в id."""
        state = GameState.model_validate({
            "world": {
                "Аркхэм": {"id": "arkham", "name": "Аркхэм",
                           "type": "city"},
            },
            "investigators": {"1": {"location": "Аркхэм"}},
            "monsters": [{"token_id": 1, "location": "Аркхэм"}],
            "gates": [{"location": "Аркхэм"}],
            "clues_on_board": [{"location": "Аркхэм"}],
            "expedition": {"location": "Аркхэм"},
            "ruins": {"location": "Аркхэм"},
            "rumors": [{"card_id": 1, "location": "Архэм"}],
        })
        self.assertEqual(list(state.world), ["arkham"])
        self.assertEqual(state.investigators[1].location_id, "arkham")
        self.assertEqual(state.monsters[0].location_id, "arkham")
        self.assertEqual(state.gates[0].location_id, "arkham")
        self.assertEqual(state.clues_on_board[0].location_id, "arkham")
        self.assertEqual(state.expedition.location_id, "arkham")
        self.assertEqual(state.ruins.location_id, "arkham")

    def test_location_helpers(self):
        """resolve_location_id принимает имя/id; location_name — id → имя."""
        world = {"arkham": WorldLocation(id="arkham", name="Аркхэм")}
        self.assertEqual(resolve_location_id(world, "Аркхэм"), "arkham")
        self.assertEqual(resolve_location_id(world, "arkham"), "arkham")
        self.assertEqual(location_name(world, "arkham"), "Аркхэм")
        self.assertEqual(location_name(world, "unknown"), "unknown")

    def test_legacy_location_key_accepted_on_read(self):
        """Старый ключ `location` читается (алиас), но поле — location_id."""
        inv = InvestigatorState.model_validate({"location": "arkham"})
        self.assertEqual(inv.location_id, "arkham")

    def test_choice_accepts_arbitrary_keys(self):
        """`Choice` — модель с extra-полями (ключи задаёт разметка карты)."""
        choice = Choice.model_validate({"location": "arkham", "token_id": 7})
        self.assertEqual(choice.location, "arkham")
        self.assertEqual(choice.token_id, 7)

    def test_save_writes_location_id_key(self):
        """save_investigator пишет JSON-ключ `location_id`, не `location`."""
        self.game.state = {"investigators": {"1": {"location": "arkham"}}}
        save_investigator(self.game, 1, InvestigatorState(location_id="london"))
        raw = self.game.state["investigators"]["1"]
        self.assertEqual(raw["location_id"], "london")
        self.assertNotIn("location", raw)
