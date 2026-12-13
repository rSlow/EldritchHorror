"""Тесты коллекций `GameState` с типизированными ключами.

Ключи коллекций в state — внешняя идентичность (player_id, код колоды).
В модели они типизированы (`int`, `EncounterDeck`), а в JSON остаются
строками; тесты фиксируют оба поведения.
"""

from __future__ import annotations

from django.test import TestCase
from pydantic import ValidationError

from apps.game.models import Game
from apps.game.engine.state import save_game_state
from apps.game.engine.state_models import (
    Deck,
    EncounterDeck,
    GameState,
    InvestigatorState,
    Monster,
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
            {"investigators": {"7": {"location": "Аркхэм"}}}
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
        gs.investigators[1] = InvestigatorState(location="Аркхэм")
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
            "world": {"Аркхэм": {"id": "arkham", "type": "city",
                                 "decks": ["america"]}},
            "expedition": {"location": "Рим"},
            "ruins": {"location": "Гималаи"},
            "rumors": [{"card_id": 5, "name": "Слух",
                        "location": "Лондон"}],
            "mythos_deck": [{"card_id": 7, "name": "Миф",
                             "stage": "stage_1"}],
        })
        self.assertEqual(state.world["Аркхэм"].type, "city")
        self.assertEqual(state.world["Аркхэм"].decks, ["america"])
        self.assertEqual(state.expedition.location, "Рим")
        self.assertEqual(state.ruins.location, "Гималаи")
        self.assertEqual(state.rumors[0].card_id, 5)
        self.assertEqual(state.mythos_deck[0].stage, "stage_1")
