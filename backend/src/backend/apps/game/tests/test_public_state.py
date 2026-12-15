"""Тесты публичного вида состояния (без скрытого порядка колод)."""

from __future__ import annotations

from django.test import TestCase

from apps.game import services
from apps.game.models import Game
from apps.users.models import User


class PublicStateTests(TestCase):
    def setUp(self):
        self.host = User.objects.create_user(email="ps@test.ru", password="x")
        self.game = Game.objects.create(
            code="PUB001", host=self.host, max_players=4)
        self.game.state = {
            "investigators": {},
            "asset_deck": {"cards": [2, 3], "discard": [4]},
            "spell_deck": {"cards": [5, 6], "discard": []},
            "encounter_decks": {
                "america": {"cards": [8], "discard": []},
            },
            "mythos_deck": [{"card_id": 10}, {"card_id": 11}],
            "mythos_index": 1,
            "asset_reserve": [9],
            "turn": {"phase": "action", "active_player_id": 1,
                     "actions_done": [], "passed": []},
        }
        self.game.save(update_fields=["state"])

    def test_gate_face_up_tokens_exposed_as_revealed(self):
        self.game.state["gate_deck"] = {
            "cards": [
                {"location_id": "arkham", "symbol": "синий",
                 "face_up": True},
                {"location_id": "london", "symbol": "красный"},
            ],
            "discard": [],
        }
        self.game.save(update_fields=["state"])
        state = services.get_game_state(self.game)["state"]
        deck = state["gate_deck"]
        self.assertEqual(deck["remaining"], 2)
        self.assertNotIn("cards", deck)
        self.assertEqual(deck["revealed"], [{
            "location_id": "arkham", "symbol": "синий", "face_up": True}])

    def test_hides_deck_order_keeps_open_info(self):
        state = services.get_game_state(self.game)["state"]
        asset = state["asset_deck"]
        self.assertNotIn("cards", asset)
        self.assertNotIn("index", asset)
        self.assertEqual(asset["remaining"], 2)
        # Сброс лежит лицом вверх — открыт
        self.assertEqual(asset["discard"], [4])
        # Резерв открыт
        self.assertEqual(state["asset_reserve"], [9])

    def test_hides_encounter_and_mythos_order(self):
        state = services.get_game_state(self.game)["state"]
        self.assertEqual(
            state["encounter_decks"]["america"]["remaining"], 1)
        self.assertNotIn(
            "cards", state["encounter_decks"]["america"])
        self.assertEqual(state["mythos_deck"], [])
        self.assertEqual(state["mythos_remaining"], 1)

    def test_does_not_mutate_game_state(self):
        services.get_game_state(self.game)
        self.assertIn("cards", self.game.state["asset_deck"])
        self.assertEqual(len(self.game.state["mythos_deck"]), 2)

    def test_uniques_bucket_visible_and_unique_deck_hidden(self):
        # Корзина уникальных активов у сыщика видна, порядок колоды скрыт.
        self.game.state["unique_deck"] = {
            "cards": [21, 22], "discard": [23]}
        self.game.state["investigators"] = {
            "1": {"inventory": {
                "assets": [], "uniques": [
                    {"card_id": 21, "name": "Задание"}],
                "spells": [], "artifacts": [], "conditions": [],
            }},
        }
        self.game.save(update_fields=["state"])
        state = services.get_game_state(self.game)["state"]
        unique = state["unique_deck"]
        self.assertNotIn("cards", unique)
        self.assertEqual(unique["remaining"], 2)
        self.assertEqual(unique["discard"], [23])
        uniques = state["investigators"]["1"]["inventory"]["uniques"]
        self.assertEqual(uniques[0]["card_id"], 21)