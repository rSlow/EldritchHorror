"""Тесты бедствий и разрушенных городов (engine/disasters.py, DSL)."""

from __future__ import annotations

import random

from django.test import TestCase

from apps.game.engine import actions, disasters, effects, encounters, state
from apps.game.engine.state_models import EncounterDeck
from apps.game.models import Card, Expansion, Game
from apps.users.models import User


class DisasterBase(TestCase):
    _ext = 83000

    def setUp(self):
        self.host = User.objects.create_user(email="dis@test.ru", password="x")
        self.game = Game.objects.create(
            code="DIS001", host=self.host, max_players=4)
        self.core = Expansion.objects.create(code="core", name="Базовая игра")
        self.cir = Expansion.objects.create(
            code="cir", name="Разрушенные города")
        self.game.expansions.add(self.core)
        self.game.state = {
            "investigators": {},
            "doom": 15,
            "omen": 0,
            "gates": [],
            "monsters": [],
            "clues_on_board": [],
            "rumors": [],
            "processes": [],
            "destroyed_cities": [],
            "disaster_deck": {"cards": [], "discard": []},
            "world": {
                "arkham": {"id": "arkham", "name": "Аркхэм",
                           "type": "city", "decks": ["america"]},
                "amazon": {"id": "amazon", "name": "Амазония",
                           "type": "wild", "decks": ["general"]},
            },
        }
        self.game.save(update_fields=["state"])

    def make_disaster(self, name="Циклон", *, expansion=None, effect=None):
        type(self)._ext += 1
        return Card.objects.create(
            external_id=type(self)._ext, name=name, card_type="Бедствие",
            expansion=expansion or self.cir,
            data={"sides": [{"title": name,
                             "subtitle": "Экстренный выпуск · бедствие",
                             "text": ["текст"]}]},
            effect=effect or {})

    def inv(self, location="arkham"):
        return {
            "card_id": None, "name": "Test", "location_id": location,
            "health": 5, "max_health": 5, "sanity": 5, "max_sanity": 5,
            "skills": {"Знания": 2, "Общение": 3, "Внимание": 2,
                       "Сила": 2, "Воля": 2},
            "skill_modifiers": {},
            "inventory": {"assets": [], "spells": [], "artifacts": [],
                          "conditions": [], "tickets": [], "clues": [],
                          "focus": []},
            "defeated": False, "delayed": False,
        }

    def update_state(self, **updates):
        self.game.state.update(updates)
        self.game.save(update_fields=["state"])

    def load_state(self):
        return state.load_game_state(self.game)


class DisasterTests(DisasterBase):
    def test_build_disaster_deck_by_expansion(self):
        card = self.make_disaster()
        deck = disasters.build_disaster_deck(self.game, rng=random.Random(1))
        self.assertEqual(deck.cards, [])  # cir не включён
        self.game.expansions.add(self.cir)
        deck = disasters.build_disaster_deck(self.game, rng=random.Random(1))
        self.assertEqual(deck.cards, [card.id])

    def test_play_disaster_applies_effect_and_discards(self):
        card = self.make_disaster(effect={
            "trigger": "on_disaster",
            "steps": [{"op": "destroy_city", "location": "arkham"}]})
        self.update_state(disaster_deck={"cards": [card.id], "discard": []})
        res = disasters.play_disaster(self.game, rng=random.Random(1))
        self.assertEqual(res.card_id, card.id)
        self.assertEqual(res.name, "Циклон")
        self.assertIsNone(res.skipped)
        st = self.load_state()
        self.assertEqual(st.destroyed_cities, ["arkham"])
        self.assertEqual(st.disaster_deck.cards, [])
        self.assertEqual(st.disaster_deck.discard, [card.id])

    def test_play_disaster_empty(self):
        res = disasters.play_disaster(self.game)
        self.assertEqual(res.skipped, "no_disasters")

    def test_destroy_city_rules(self):
        self.assertTrue(disasters.destroy_city(self.game, "arkham"))
        self.assertFalse(disasters.destroy_city(self.game, "arkham"))
        self.assertFalse(disasters.destroy_city(self.game, "amazon"))
        self.assertFalse(disasters.destroy_city(self.game, "nowhere"))
        self.assertEqual(self.load_state().destroyed_cities, ["arkham"])

    def test_encounters_destroyed_city(self):
        self.update_state(
            destroyed_cities=["arkham"],
            investigators={"1": self.inv("arkham")})
        options = encounters.available_encounters(self.game, 1)
        kinds = {o.kind for o in options}
        self.assertIn(EncounterDeck.DESTROYED, kinds)
        self.assertNotIn(EncounterDeck.AMERICA, kinds)
        self.assertTrue(any(o.source == "destroyed" for o in options))

    def test_acquire_blocked_in_destroyed_city(self):
        self.update_state(
            destroyed_cities=["arkham"],
            investigators={"1": self.inv("arkham")},
            asset_reserve=[], asset_deck={"cards": [], "discard": []})
        with self.assertRaises(actions.ActionError):
            actions.do_acquire(self.game, 1, rng=random.Random(1))

    def test_dsl_destroy_and_condition(self):
        effect = {
            "trigger": "on_disaster",
            "steps": [
                {"op": "destroy_city", "location": "arkham"},
                {"op": "if",
                 "condition": {"type": "city_destroyed",
                               "location": "arkham"},
                 "then": [{"op": "place_elder_token",
                           "place": "location", "location": "arkham"}]},
                {"op": "play_disaster"},
            ],
        }
        self.assertEqual(effects.validate_effect(effect), [])
        logs = effects.apply_steps(self.game, [
            {"op": "destroy_city", "location": "arkham"},
            {"op": "if",
             "condition": {"type": "city_destroyed", "location": "arkham"},
             "then": [{"op": "place_elder_token", "place": "location",
                       "location": "arkham"}]},
        ], {})
        self.assertTrue(logs[0].destroyed)
        self.assertEqual(logs[1].op, "if")
        st = self.load_state()
        self.assertEqual(st.elder_tokens.locations, {"arkham": 1})

