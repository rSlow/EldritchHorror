"""Тесты боя с монстрами (combat.py)."""

from __future__ import annotations

import random

from django.test import TestCase

from apps.game import combat
from apps.game.models import Game, Player
from apps.users.models import User


class CombatTestBase(TestCase):
    def setUp(self):
        self.host = User.objects.create_user(email="ch@test.ru", password="x")
        self.game = Game.objects.create(code="CMB001", host=self.host, max_players=4)
        self.players = []
        for i in range(2):
            u = User.objects.create_user(email=f"c{i}@test.ru", password="x")
            p = Player.objects.create(game=self.game, user=u, seat_order=i)
            self.players.append(p)
        self.game.state = {
            "investigators": {
                str(self.players[0].id): self._inv("Аркхэм"),
                str(self.players[1].id): self._inv("Аркхэм"),
            },
            "monsters": [],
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

    def inv(self, idx):
        return self.game.state["investigators"][str(self.players[idx].id)]

    def add_monster(self, **kw):
        m = {
            "token_id": 1, "name": "Гуль", "location": "Аркхэм",
            "toughness": 2, "current_health": 0,
            "horror": {"skill": "Воля", "modifier": 0, "amount": 1},
            "damage": {"skill": "Сила", "modifier": 0, "amount": 1},
            "epic": False, "is_cultist": False, "abilities": [],
        }
        m.update(kw)
        self.game.state["monsters"].append(m)
        return m


class OrderTests(CombatTestBase):
    def test_normal_before_epic(self):
        self.add_monster(token_id=1, epic=True)
        self.add_monster(token_id=2, epic=False)
        order = combat.monsters_in_location(self.game, "Аркхэм")
        self.assertEqual([m["token_id"] for m in order], [2, 1])

    def test_only_location(self):
        self.add_monster(token_id=1, location="Лондон")
        self.assertEqual(combat.monsters_in_location(self.game, "Аркхэм"), [])


class FightTests(CombatTestBase):
    def test_fight_wrong_location(self):
        self.add_monster(token_id=1, location="Лондон")
        with self.assertRaises(combat.CombatError):
            combat.fight_monster(self.game, self.players[0].id, 1)

    def test_fight_defeats_monster(self):
        # Без ужаса, Сила 3, стойкость 1 — с сидом 1 есть успех
        self.add_monster(token_id=1, toughness=1, horror=None)
        res = combat.fight_monster(self.game, self.players[0].id, 1, rng=random.Random(1))
        self.assertTrue(res["monster_defeated"])
        self.assertEqual(combat.monsters_in_location(self.game, "Аркхэм"), [])

    def test_fight_horror_loss(self):
        # Воля 3, ужас 5 — недостача почти гарантирована
        self.add_monster(token_id=1, horror={"skill": "Воля", "modifier": 0, "amount": 5},
                         damage=None, toughness=99)
        res = combat.fight_monster(self.game, self.players[0].id, 1, rng=random.Random(2))
        self.assertGreater(res["horror"]["sanity_lost"], 0)
        self.assertLess(self.inv(0)["sanity"], 5)

    def test_fight_no_checks(self):
        # Без ужаса и ущерба — ничего не происходит
        self.add_monster(token_id=1, horror=None, damage=None, toughness=99)
        res = combat.fight_monster(self.game, self.players[0].id, 1, rng=random.Random(3))
        self.assertIsNone(res["horror"])
        self.assertIsNone(res["damage"])
        self.assertFalse(res["monster_defeated"])


class EffectTests(CombatTestBase):
    def test_remove_normal_by_effect(self):
        self.add_monster(token_id=1, epic=False)
        combat.remove_monster_by_effect(self.game, 1)
        self.assertEqual(combat.monsters_in_location(self.game, "Аркхэм"), [])

    def test_remove_epic_by_effect_blocked(self):
        self.add_monster(token_id=1, epic=True)
        with self.assertRaises(combat.CombatError):
            combat.remove_monster_by_effect(self.game, 1)

    def test_damage_epic_works(self):
        self.add_monster(token_id=1, epic=True, toughness=3)
        res = combat.damage_monster(self.game, 1, 2)
        self.assertFalse(res["defeated"])
        res = combat.damage_monster(self.game, 1, 1)
        self.assertTrue(res["defeated"])
