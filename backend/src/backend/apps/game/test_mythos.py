"""Тесты фазы Мифа (mythos.py)."""

from __future__ import annotations

import random

from django.test import TestCase

from apps.game import mythos
from apps.game.models import Card, Game, Player
from apps.users.models import User


class MythosTestBase(TestCase):
    def setUp(self):
        self.host = User.objects.create_user(email="myth@test.ru", password="x")
        self.game = Game.objects.create(code="MYT001", host=self.host, max_players=4)
        self.player = Player.objects.create(
            game=self.game, user=self.host, seat_order=0
        )
        self.game.state = {
            "investigators": {str(self.player.id): self._inv("Аркхэм")},
            "doom": 15,
            "omen": 0,
            "gates": [],
            "monsters": [],
            "clues_on_board": [],
            "rumors": [],
            "processes": [],
            "mythos_deck": [],
            "mythos_index": 0,
            "world": {
                "Аркхэм": {"type": "city", "decks": ["america"]},
                "Лондон": {"type": "city", "decks": ["europe"]},
                "Клетка 2": {"type": "sea", "decks": ["general"]},
                "Амазония": {"type": "wild", "decks": ["expedition"]},
            },
        }
        self.game.save(update_fields=["state"])

    def _inv(self, location):
        return {
            "card_id": None, "name": "Test", "location": location,
            "health": 5, "max_health": 5, "sanity": 5, "max_sanity": 5,
            "skills": {"Знания": 2, "Общение": 2, "Внимание": 2, "Сила": 3, "Воля": 3},
            "skill_modifiers": {"Знания": 0, "Общение": 0, "Внимание": 0, "Сила": 0, "Воля": 0},
            "inventory": {"assets": [], "spells": [], "artifacts": [],
                          "conditions": [], "tickets": [], "clues": 0,
                          "focus": 0, "resources": 0},
            "defeated": False, "delayed": False, "local_actions_used": [],
        }

    def state(self):
        return self.game.state

    def add_gate(self, location, symbol):
        self.state()["gates"].append({"location": location, "symbol": symbol})
        self.game.save(update_fields=["state"])

    _ext = 9000

    def make_mythos_card(self, name="Тест", kind="Событие", effect=None):
        type(self)._ext += 1
        card = Card.objects.create(
            external_id=type(self)._ext,
            name=name, card_type="Карта Мифа",
            data={"meta": {"Признак": kind}, "sides": [{"body_text": "текст"}]},
            effect=effect or {},
        )
        self.state()["mythos_deck"].append({"card_id": card.id, "name": name})
        self.game.save(update_fields=["state"])
        return card


class DoomTests(MythosTestBase):
    def test_increase(self):
        res = mythos.modify_doom(self.game, 2)
        self.assertEqual(res["doom"], 17)
        self.assertFalse(res["awakened"])

    def test_decrease(self):
        res = mythos.modify_doom(self.game, -3)
        self.assertEqual(res["doom"], 12)

    def test_not_below_zero(self):
        res = mythos.modify_doom(self.game, -100)
        self.assertEqual(res["doom"], 0)

    def test_awakening_at_zero(self):
        res = mythos.modify_doom(self.game, -15)
        self.assertEqual(res["doom"], 0)
        self.assertTrue(res["awakened"])
        self.assertTrue(mythos.is_awakened(self.game))

    def test_no_decrease_after_awakening(self):
        mythos.modify_doom(self.game, -15)  # пробуждение
        res = mythos.modify_doom(self.game, -5)
        self.assertEqual(res["doom"], 0)
        self.assertEqual(res["delta"], 0)

    def test_increase_after_awakening_allowed(self):
        mythos.modify_doom(self.game, -15)
        res = mythos.modify_doom(self.game, 3)
        self.assertEqual(res["doom"], 3)


class OmenTests(MythosTestBase):
    def test_initial_symbol(self):
        self.assertEqual(mythos.omen_symbol(self.game), "зелёный")

    def test_advance_wraps(self):
        for _ in range(len(mythos.OMEN_SYMBOLS)):
            mythos.advance_omen(self.game, 1)
        self.assertEqual(mythos.omen_index(self.game), 0)

    def test_advance_no_gates_no_doom(self):
        res = mythos.advance_omen(self.game, 1)
        self.assertEqual(res["doom"], 15)
        self.assertEqual(res["gates"], 0)

    def test_advance_matching_gate_raises_doom(self):
        # после сдвига на 1 знак станет "жёлтый"
        self.add_gate("Аркхэм", "жёлтый")
        res = mythos.advance_omen(self.game, 1)
        self.assertEqual(res["symbol"], "жёлтый")
        self.assertEqual(res["gates"], 1)
        self.assertEqual(res["doom"], 16)

    def test_advance_multiple_matching_gates(self):
        self.add_gate("Аркхэм", "жёлтый")
        self.add_gate("Лондон", "жёлтый")
        res = mythos.advance_omen(self.game, 1)
        self.assertEqual(res["doom"], 17)

    def test_non_matching_gate_ignored(self):
        self.add_gate("Аркхэм", "синий")
        res = mythos.advance_omen(self.game, 1)
        self.assertEqual(res["doom"], 15)


class GateTests(MythosTestBase):
    def test_open_gate_adds_gate_and_monster(self):
        res = mythos.open_gate(self.game, "Аркхэм", symbol="синий")
        self.assertEqual(res["symbol"], "синий")
        self.assertEqual(len(self.state()["gates"]), 1)
        self.assertEqual(len(self.state()["monsters"]), 1)
        self.assertEqual(self.state()["monsters"][0]["location"], "Аркхэм")

    def test_open_gate_uses_omen_symbol(self):
        res = mythos.open_gate(self.game, "Аркхэм")
        self.assertEqual(res["symbol"], mythos.omen_symbol(self.game))

    def test_gates_exhausted_raises_doom(self):
        self.state()["gates_exhausted"] = True
        self.game.save(update_fields=["state"])
        res = mythos.open_gate(self.game, "Аркхэм")
        self.assertIsNone(res["monster_token_id"])
        self.assertEqual(res["doom"], 16)
        self.assertEqual(len(self.state()["gates"]), 0)


class SurgeTests(MythosTestBase):
    def test_surge_spawns_at_matching_gates(self):
        self.add_gate("Аркхэм", "зелёный")  # текущий знак — зелёный
        self.add_gate("Лондон", "синий")
        res = mythos.monster_surge(self.game)
        self.assertEqual(res["symbol"], "зелёный")
        self.assertEqual(len(res["spawned"]), 1)
        self.assertEqual(len(self.state()["monsters"]), 1)
        self.assertEqual(self.state()["monsters"][0]["location"], "Аркхэм")

    def test_surge_no_gates(self):
        res = mythos.monster_surge(self.game)
        self.assertEqual(res["spawned"], [])


class ClueTests(MythosTestBase):
    def test_place_clues(self):
        res = mythos.place_clues(self.game, 2, rng=random.Random(1))
        self.assertEqual(len(res["placed"]), 2)
        self.assertEqual(len(self.state()["clues_on_board"]), 2)

    def test_place_clues_avoids_occupied(self):
        self.state()["clues_on_board"].append({"location": "Аркхэм"})
        self.game.save(update_fields=["state"])
        res = mythos.place_clues(self.game, 10, rng=random.Random(1))
        self.assertNotIn("Аркхэм", res["placed"])


class ResolveMythosTests(MythosTestBase):
    def test_empty_deck_raises(self):
        with self.assertRaises(mythos.MythosError):
            mythos.resolve_mythos(self.game)

    def test_full_cycle(self):
        self.make_mythos_card("Событие 1", kind="Событие")
        res = mythos.resolve_mythos(self.game, rng=random.Random(1))
        self.assertEqual(res["card"]["name"], "Событие 1")
        self.assertEqual(res["omen"]["symbol"], "жёлтый")
        self.assertIsNotNone(res["gate"])
        self.assertEqual(len(self.state()["gates"]), 1)
        self.assertEqual(len(self.state()["clues_on_board"]), 1)
        self.assertEqual(self.state()["mythos_index"], 1)

    def test_event_not_registered(self):
        self.make_mythos_card("Событие", kind="Событие")
        mythos.resolve_mythos(self.game, rng=random.Random(1))
        self.assertEqual(self.state()["rumors"], [])
        self.assertEqual(self.state()["processes"], [])

    def test_rumor_registered(self):
        self.make_mythos_card("Слух", kind="Процесс — слух")
        mythos.resolve_mythos(self.game, rng=random.Random(1))
        self.assertEqual(len(self.state()["rumors"]), 1)

    def test_process_registered(self):
        self.make_mythos_card("Процесс", kind="Процесс")
        mythos.resolve_mythos(self.game, rng=random.Random(1))
        self.assertEqual(len(self.state()["processes"]), 1)

    def test_applies_on_mythos_effect(self):
        effect = {"trigger": "on_mythos", "steps": [
            {"op": "modify_doom", "amount": 2},
        ]}
        self.make_mythos_card("С эффектом", effect=effect)
        res = mythos.resolve_mythos(self.game, rng=random.Random(1))
        # doom: +2 от эффекта (знамение без врат не меняет doom)
        self.assertEqual(self.state()["doom"], 17)
        self.assertEqual(res["effect_errors"], [])

    def test_ignores_other_trigger(self):
        effect = {"trigger": "on_rest", "steps": [
            {"op": "modify_doom", "amount": 5},
        ]}
        self.make_mythos_card("Чужой триггер", effect=effect)
        mythos.resolve_mythos(self.game, rng=random.Random(1))
        self.assertEqual(self.state()["doom"], 15)

    def test_gate_opens_in_location_without_gate(self):
        self.add_gate("Аркхэм", "синий")
        self.make_mythos_card("Событие")
        res = mythos.resolve_mythos(self.game, rng=random.Random(1))
        self.assertNotEqual(res["gate"]["location"], "Аркхэм")
