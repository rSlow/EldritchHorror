"""Тесты приключений (engine/adventures.py, DSL, контакты)."""

from __future__ import annotations

import random

from django.test import TestCase

from apps.game.engine import adventures, effects, encounters, state
from apps.game.engine.state_models import EncounterDeck
from apps.game.models import Card, Expansion, Game
from apps.users.models import User


class AdventureBase(TestCase):
    _ext = 81000

    def setUp(self):
        self.host = User.objects.create_user(email="adv@test.ru", password="x")
        self.game = Game.objects.create(
            code="ADV001", host=self.host, max_players=4)
        self.core = Expansion.objects.create(code="core", name="Базовая игра")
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
            "adventures": [],
            "world": {
                "arkham": {"id": "arkham", "name": "Аркхэм", "type": "city",
                           "decks": ["america"]},
            },
        }
        self.game.save(update_fields=["state"])

    def make_adventure(self, name, series, stage, *, expansion=None,
                       effect=None):
        type(self)._ext += 1
        deck = f"{series} — {stage}"
        return Card.objects.create(
            external_id=type(self)._ext, name=name,
            card_type="Приключение",
            expansion=expansion or self.core,
            data={"sides": [{
                "title": name, "deck": deck, "stage": stage,
                "text": ["текст"],
            }]},
            effect=effect or {})

    def update_state(self, **updates):
        self.game.state.update(updates)
        self.game.save(update_fields=["state"])

    def load_state(self):
        return state.load_game_state(self.game)


class AdventureSeriesTests(AdventureBase):
    def test_series_stage_parsing(self):
        c1 = self.make_adventure("Случайная встреча", "Сны об Ином мире", "I")
        c2 = Card.objects.create(
            external_id=81900, name="Антарктика", card_type="Приключение",
            expansion=self.core,
            data={"sides": [{"deck": "Антарктика II", "stage": "II"}]},
            effect={})
        self.assertEqual(adventures.card_series_stage(c1),
                         ("Сны об Ином мире", "I"))
        self.assertEqual(adventures.card_series_stage(c2),
                         ("Антарктика", "II"))

    def test_next_stage(self):
        self.assertEqual(adventures.next_stage_of("I"), "II")
        self.assertEqual(adventures.next_stage_of("III"), "IV")
        self.assertIsNone(adventures.next_stage_of("IV"))

    def test_adventure_cards_filter(self):
        a = self.make_adventure("А", "Серия", "I")
        self.make_adventure("Б", "Серия", "II")
        other = Expansion.objects.create(code="other", name="Другое")
        self.make_adventure("В", "Серия", "I", expansion=other)
        cards = adventures.adventure_cards(self.game, "Серия", "I")
        self.assertEqual([c.id for c in cards], [a.id])


class AdventureFlowTests(AdventureBase):
    def test_start_adventure_appends_and_runs_enter(self):
        card = self.make_adventure(
            "Случайная встреча", "Сны об Ином мире", "I",
            effect={"trigger": "on_enter", "steps": [
                {"op": "set_adventure_location", "location": "arkham"}]})
        result = adventures.start_adventure(
            self.game, "Сны об Ином мире", "I", rng=random.Random(1))
        self.assertEqual(result.id, card.id)
        st = self.load_state()
        self.assertEqual(len(st.adventures), 1)
        self.assertEqual(st.adventures[0].card_id, card.id)
        self.assertEqual(st.adventures[0].series, "Сны об Ином мире")
        self.assertEqual(st.adventures[0].stage, "I")
        self.assertEqual(st.adventures[0].location_id, "arkham")

    def test_multiple_adventures_coexist(self):
        a = self.make_adventure("Сны I", "Сны об Ином мире", "I")
        b = self.make_adventure("Дыра I", "Дыра во вселенной", "I")
        adventures.start_adventure(self.game, "Сны об Ином мире", "I")
        adventures.start_adventure(self.game, "Дыра во вселенной", "I")
        st = self.load_state()
        self.assertEqual(len(st.adventures), 2)
        self.assertEqual({x.card_id for x in st.adventures}, {a.id, b.id})

    def test_start_unknown_series_returns_none(self):
        self.assertIsNone(adventures.start_adventure(
            self.game, "Нет такой серии", "I"))

    def test_complete_adventure_opens_next_stage(self):
        first = self.make_adventure("Сны I", "Сны об Ином мире", "I")
        second = self.make_adventure(
            "Сны II", "Сны об Ином мире", "II",
            effect={"trigger": "on_enter", "steps": [
                {"op": "set_adventure_location", "location": "arkham"}]})
        adventures.start_adventure(self.game, "Сны об Ином мире", "I")
        prev, nxt = adventures.complete_adventure(self.game)
        self.assertEqual(prev.card_id, first.id)
        self.assertEqual(nxt.id, second.id)
        st = self.load_state()
        self.assertEqual(len(st.adventures), 1)
        self.assertEqual(st.adventures[0].stage, "II")
        self.assertEqual(st.adventures[0].location_id, "arkham")

    def test_complete_last_stage_removes_adventure(self):
        self.make_adventure("Финал", "Серия", "IV")
        adventures.start_adventure(self.game, "Серия", "IV")
        prev, nxt = adventures.complete_adventure(self.game)
        self.assertEqual(prev.stage, "IV")
        self.assertIsNone(nxt)
        self.assertEqual(self.load_state().adventures, [])

    def test_set_location_targets_specific_adventure(self):
        a = self.make_adventure("А I", "Серия А", "I")
        b = self.make_adventure("Б I", "Серия Б", "I")
        adventures.start_adventure(self.game, "Серия А", "I")
        adventures.start_adventure(self.game, "Серия Б", "I")
        adventures.set_adventure_location(self.game, "arkham", card_id=b.id)
        st = self.load_state()
        by_id = {x.card_id: x for x in st.adventures}
        self.assertEqual(by_id[a.id].location_id, "")
        self.assertEqual(by_id[b.id].location_id, "arkham")


class AdventureDslTests(AdventureBase):
    def _inv(self):
        return {
            "card_id": None, "name": "Test", "location_id": "arkham",
            "health": 5, "max_health": 5, "sanity": 5, "max_sanity": 5,
            "skills": {}, "skill_modifiers": {}, "inventory": {},
            "defeated": False, "delayed": False,
        }

    def test_validate_markup(self):
        effect = {
            "trigger": "on_enter",
            "steps": [
                {"op": "set_adventure_location", "location": "arkham"},
                {"op": "start_adventure", "series": "Сны об Ином мире",
                 "stage": "II"},
                {"op": "complete_adventure"},
                {"op": "if",
                 "condition": {"type": "adventure_active", "series": "X"},
                 "then": [{"op": "log", "message": "ok"}]},
            ],
        }
        self.assertEqual(effects.validate_effect(effect), [])

    def test_dsl_start_and_complete(self):
        self.make_adventure("Сны I", "Сны об Ином мире", "I")
        self.make_adventure("Сны II", "Сны об Ином мире", "II")
        logs = effects.apply_steps(self.game, [
            {"op": "start_adventure", "series": "Сны об Ином мире",
             "stage": "I"},
        ], {})
        self.assertEqual(logs[0].op, "start_adventure")
        self.assertTrue(logs[0].started)
        st = self.load_state()
        card_id = st.adventures[0].card_id
        logs = effects.apply_steps(self.game, [
            {"op": "complete_adventure"},
        ], {"adventure_card_id": card_id})
        self.assertEqual(logs[0].op, "complete_adventure")
        self.assertEqual(logs[0].stage, "I")
        self.assertEqual(self.load_state().adventures[0].stage, "II")

    def test_condition_adventure_active(self):
        self.make_adventure("Сны I", "Сны об Ином мире", "I")
        adventures.start_adventure(self.game, "Сны об Ином мире", "I")
        self.assertTrue(effects.evaluate_condition(
            self.game, {"type": "adventure_active"}, {}))
        self.assertTrue(effects.evaluate_condition(self.game, {
            "type": "adventure_active", "series": "Сны об Ином мире"}, {}))
        self.assertFalse(effects.evaluate_condition(self.game, {
            "type": "adventure_active", "series": "Другая"}, {}))

    def test_encounter_available_at_adventure_location(self):
        self.update_state(investigators={"1": self._inv()})
        self.make_adventure("Сны I", "Сны об Ином мире", "I")
        adventures.start_adventure(self.game, "Сны об Ином мире", "I")
        adventures.set_adventure_location(self.game, "arkham")
        options = encounters.available_encounters(self.game, 1)
        self.assertIn("adventure", {o.source for o in options})
        self.assertIn(EncounterDeck.SPECIAL,
                      [o.kind for o in options if o.source == "adventure"])


