"""Тесты действий фазы действий (actions.py)."""

from __future__ import annotations

import random

from django.test import TestCase

from apps.game import actions, phases
from apps.game.models import Card, Expansion, Game, Player
from apps.users.models import User


class ActionsTestBase(TestCase):
    def setUp(self):
        self.host = User.objects.create_user(email="h@test.ru", password="x")
        self.game = Game.objects.create(code="ACT001", host=self.host, max_players=4)
        self.players = []
        for i in range(2):
            u = User.objects.create_user(email=f"a{i}@test.ru", password="x")
            p = Player.objects.create(game=self.game, user=u, seat_order=i)
            self.players.append(p)
        self.game.lead_investigator = self.players[0]
        self.game.current_round = 1
        self.game.save(update_fields=["lead_investigator", "current_round"])

        # Состояние сыщиков
        self.game.state = {
            "investigators": {
                str(self.players[0].id): self._inv("Аркхэм"),
                str(self.players[1].id): self._inv("Аркхэм"),
            },
            "monsters": [],
        }
        self.game.save(update_fields=["state"])
        phases.init_turn(self.game)

    def _inv(self, location):
        return {
            "card_id": None, "name": "Test", "location": location,
            "health": 3, "max_health": 5, "sanity": 3, "max_sanity": 5,
            "skills": {"Знания": 2, "Общение": 3, "Внимание": 2, "Сила": 2, "Воля": 2},
            "skill_modifiers": {"Знания": 0, "Общение": 0, "Внимание": 0, "Сила": 0, "Воля": 0},
            "inventory": {"assets": [], "spells": [], "artifacts": [],
                          "conditions": [], "tickets": ["train"], "clues": 2,
                          "focus": 0, "resources": 0},
            "defeated": False, "delayed": False,
        }

    def inv(self, idx):
        return self.game.state["investigators"][str(self.players[idx].id)]


class RestTests(ActionsTestBase):
    def test_rest_restores_both(self):
        res = actions.do_rest(self.game, self.players[0].id)
        inv = self.inv(0)
        self.assertEqual(inv["health"], 4)
        self.assertEqual(inv["sanity"], 4)
        self.assertEqual(res["health_restored"], 1)
        self.assertEqual(res["sanity_restored"], 1)

    def test_rest_caps_at_max(self):
        inv = self.inv(0)
        inv["health"] = 5
        inv["sanity"] = 5
        actions.do_rest(self.game, self.players[0].id)
        self.assertEqual(inv["health"], 5)
        self.assertEqual(inv["sanity"], 5)

    def test_rest_dreamlands_by_clue(self):
        actions.do_rest(self.game, self.players[0].id, enter_dreamlands=True, spend_clue=True)
        inv = self.inv(0)
        self.assertEqual(inv["location"], "Зачарованный лес")
        self.assertEqual(inv["inventory"]["clues"], 1)


class AcquireTests(ActionsTestBase):
    def test_acquire_not_in_city(self):
        self.inv(0)["location"] = "Амазония"
        with self.assertRaises(actions.ActionError):
            actions.do_acquire(self.game, self.players[0].id)

    def test_acquire_with_monsters_blocked(self):
        self.game.state["monsters"] = [{"location": "Аркхэм", "name": "Гуль"}]
        with self.assertRaises(actions.ActionError):
            actions.do_acquire(self.game, self.players[0].id)

    def test_acquire_loan_adds_condition(self):
        res = actions.do_acquire(self.game, self.players[0].id, take_loan=True, rng=random.Random(1))
        self.assertTrue(res["loan_taken"])
        self.assertIn("Долг", self.inv(0)["inventory"]["conditions"])

    def test_acquire_loan_twice_blocked(self):
        actions.do_acquire(self.game, self.players[0].id, take_loan=True, rng=random.Random(1))
        with self.assertRaises(actions.ActionError):
            actions.do_acquire(self.game, self.players[0].id, take_loan=True, rng=random.Random(1))


class TradeTests(ActionsTestBase):
    def test_trade_clues(self):
        actions.do_trade(self.game, self.players[0].id, to_player_id=self.players[1].id,
                         items=[{"type": "clue", "value": 1}])
        self.assertEqual(self.inv(0)["inventory"]["clues"], 1)
        self.assertEqual(self.inv(1)["inventory"]["clues"], 3)

    def test_trade_ticket(self):
        actions.do_trade(self.game, self.players[0].id, to_player_id=self.players[1].id,
                         items=[{"type": "ticket", "value": "train"}])
        self.assertNotIn("train", self.inv(0)["inventory"]["tickets"])
        self.assertIn("train", self.inv(1)["inventory"]["tickets"])

    def test_trade_different_location_blocked(self):
        self.inv(1)["location"] = "Лондон"
        with self.assertRaises(actions.ActionError):
            actions.do_trade(self.game, self.players[0].id, to_player_id=self.players[1].id,
                             items=[{"type": "clue", "value": 1}])

    def test_trade_restricted_blocked(self):
        with self.assertRaises(actions.ActionError):
            actions.do_trade(self.game, self.players[0].id, to_player_id=self.players[1].id,
                             items=[{"type": "spell", "value": 1}])


class TravelTests(ActionsTestBase):
    def test_travel_with_ticket(self):
        res = actions.do_travel(self.game, self.players[0].id, to_location="Лондон", ticket="train")
        self.assertEqual(self.inv(0)["location"], "Лондон")
        self.assertNotIn("train", self.inv(0)["inventory"]["tickets"])
        self.assertEqual(res["ticket_used"], "train")

    def test_travel_without_ticket(self):
        actions.do_travel(self.game, self.players[0].id, to_location="Лондон")
        self.assertEqual(self.inv(0)["location"], "Лондон")

    def test_travel_missing_ticket(self):
        with self.assertRaises(actions.ActionError):
            actions.do_travel(self.game, self.players[0].id, to_location="Лондон", ticket="ship")


class PerformActionTests(ActionsTestBase):
    def test_perform_registers_action(self):
        actions.perform_action(self.game, self.players[0].id, actions.ACTION_REST)
        turn = phases.get_turn_state(self.game)
        self.assertIn(actions.ACTION_REST, turn["actions_done"])

    def test_perform_unknown_action(self):
        with self.assertRaises(actions.ActionError):
            actions.perform_action(self.game, self.players[0].id, "fly")

class LocalActionTests(ActionsTestBase):
    def test_local_marks_used(self):
        res = actions.do_local(self.game, self.players[0].id)
        self.assertEqual(res["location"], "Аркхэм")
        self.assertIn("Аркхэм", self.inv(0)["local_actions_used"])

    def test_local_twice_same_round_blocked(self):
        actions.do_local(self.game, self.players[0].id)
        with self.assertRaises(actions.ActionError):
            actions.do_local(self.game, self.players[0].id)

    def test_local_wrong_location_blocked(self):
        with self.assertRaises(actions.ActionError):
            actions.do_local(self.game, self.players[0].id, location="Лондон")

    def test_local_reset_on_new_round(self):
        actions.do_local(self.game, self.players[0].id)
        phases.next_round(self.game)
        # После нового раунда можно снова
        res = actions.do_local(self.game, self.players[0].id)
        self.assertEqual(res["location"], "Аркхэм")
