"""Тесты стартовых предметов/эффектов сыщиков (`on_start`) и новых операций."""

from __future__ import annotations

import io
import json

from django.test import TestCase

from apps.game.engine import effect_hooks, effects, reactions, state as state_mod
from apps.game.engine import world as world_mod
from apps.game.models import Card, Game
from apps.users.models import User

INVESTIGATORS_PATH = "data/effects/investigators.json"


class StartTestBase(TestCase):
    def setUp(self):
        self.host = User.objects.create_user(email="st@test.ru", password="x")
        self.game = Game.objects.create(
            code="START1", host=self.host, max_players=4)
        self.game.state = {
            "investigators": {"1": self._inv("arkham")},
            "monsters": [], "clues_on_board": [], "doom": 15,
            "world": {"arkham": {"id": "arkham", "name": "Аркхэм",
                                 "type": "city"}},
        }
        self.game.save(update_fields=["state"])

    def _inv(self, location):
        return {
            "card_id": None, "name": "Test", "location_id": location,
            "health": 3, "max_health": 5, "sanity": 3, "max_sanity": 5,
            "skills": {"Знания": 2, "Общение": 2, "Внимание": 2,
                       "Сила": 2, "Воля": 2},
            "skill_modifiers": {"Знания": 0, "Общение": 0, "Внимание": 0,
                                "Сила": 0, "Воля": 0},
            "inventory": {"assets": [], "uniques": [], "spells": [],
                          "artifacts": [], "conditions": [], "tickets": [],
                          "clues": [], "focus": [], "resources": []},
            "defeated": False, "delayed": False,
        }

    def inv(self):
        return self.game.state["investigators"]["1"]

    def _apply(self, steps):
        return effects.apply_effect(self.game, {"steps": steps},
                                    {"player_id": 1})


class StartOpsTests(StartTestBase):
    def test_gain_ticket_transports(self):
        for transport in ("train", "ship", "airship", "caravan"):
            self._apply([{"op": "gain_ticket", "target": "self",
                          "transport": transport}])
        transports = [t["transport"]
                      for t in self.inv()["inventory"]["tickets"]]
        self.assertEqual(transports,
                         ["train", "ship", "airship", "caravan"])

    def test_gain_and_spend_resources(self):
        res = self._apply([{"op": "gain", "target": "self",
                            "clues": 1, "resources": 2}])
        self.assertEqual(self.inv()["inventory"]["resources"], [{}, {}])
        self.assertEqual(res["log"][0].gained.resources, 2)
        self._apply([{"op": "spend", "target": "self", "resources": 1}])
        self.assertEqual(len(self.inv()["inventory"]["resources"]), 1)
        with self.assertRaises(effects.EffectError):
            self._apply([{"op": "spend", "target": "self",
                          "resources": 5}])

    def test_improve_skill_explicit_and_cap(self):
        eff = [{"op": "improve_skill", "target": "self",
                "skill": "Воля", "amount": 1}]
        self._apply(eff)
        self._apply(eff)
        self.assertEqual(self.inv()["skill_modifiers"]["Воля"], 2)
        self._apply(eff)  # выше +2 нельзя
        self.assertEqual(self.inv()["skill_modifiers"]["Воля"], 2)
        # Ухудшение нейтрализуется улучшением
        self.inv()["skill_tokens"]["Сила"] = -1
        self.inv()["skill_modifiers"]["Сила"] = -1
        self.game.save(update_fields=["state"])
        self._apply([{"op": "improve_skill", "target": "self",
                      "skill": "Сила"}])
        self.assertEqual(self.inv()["skill_modifiers"]["Сила"], 0)

    def test_improve_skill_choice_pending(self):
        res = self._apply([{"op": "improve_skill", "target": "self"}])
        self.assertTrue(res["log"][0].pending)
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "skill")
        self.assertEqual(len(pending.options), 5)
        self.assertEqual(pending.amount, 1)
        with self.assertRaises(reactions.ReactionError):
            reactions.resolve(self.game, 1, pending.id, apply=True,
                              choice={"skill": "Неведомый"})
        out = reactions.resolve(self.game, 1, pending.id, apply=True,
                                choice={"skill": "Воля"})
        self.assertTrue(out.applied)
        self.assertIsNone(reactions.get_pending(self.game))
        self.assertEqual(self.inv()["skill_modifiers"]["Воля"], 1)
        self.assertEqual(out.log[0].skill, "Воля")


class StartLocationTests(TestCase):
    def setUp(self):
        self.world = world_mod.build_world(["core"])

    def test_city_with_country(self):
        self.assertEqual(
            state_mod._parse_start_location("Токио, Япония", self.world),
            "tokyo")

    def test_numbered_location(self):
        self.assertEqual(
            state_mod._parse_start_location(
                "Карибские острова (локация 8)", self.world),
            "space-8")

    def test_luke_special(self):
        self.assertEqual(
            state_mod._parse_start_location(
                "Любая локация, в которой есть врата", self.world),
            "")


class StartingMarkupTests(TestCase):
    def _load(self):
        return json.load(io.open(INVESTIGATORS_PATH, encoding="utf-8"))

    def test_all_investigators_marked_and_valid(self):
        data = self._load()
        self.assertEqual(len(data), 59)
        for ext_id, effect in data.items():
            self.assertEqual(effect["trigger"], "on_start", ext_id)
            self.assertEqual(effects.validate_effect(effect), [], ext_id)

    def test_typical_starting_items(self):
        data = self._load()
        # Чарли Кейн: актив «Личный помощник»
        charlie = data["12"]["steps"]
        self.assertEqual(charlie[0]["op"], "gain_item")
        self.assertEqual(charlie[0]["item_type"], "asset")
        self.assertEqual(charlie[0]["name"], "Личный помощник")
        # Дженни: билет на корабль
        transports = [
            s["transport"] for s in data["34"]["steps"]
            if s["op"] == "gain_ticket"
        ]
        self.assertEqual(transports, ["ship"])
        # Урсула: улучшение навыка на выбор
        self.assertIn(
            {"op": "improve_skill", "target": "self"},
            data["19"]["steps"])
        # Мин Ти Фан: уникальный актив
        self.assertEqual(data["31"]["steps"][0]["item_type"], "unique")
        # Джером: культист в стартовой локации + задержание
        ops = [s["op"] for s in data["56"]["steps"]]
        self.assertIn("spawn_monster", ops)
        self.assertIn("delay", ops)
        # Валентино: собранность
        self.assertIn({"op": "gain", "target": "self", "focus": 1},
                      data["59"]["steps"])


class StartEffectsTests(StartTestBase):
    def _set_effect(self, effect):
        card = Card.objects.create(
            external_id=99001, name="Тест-сыщик", card_type="Лист сыщика",
            effect=effect)
        self.inv()["card_id"] = card.id
        self.game.save(update_fields=["state"])
        return card

    def test_on_start_gains_named_asset_from_deck(self):
        asset = Card.objects.create(
            external_id=99002, name="Личный помощник",
            card_type="Актив", effect={})
        self.game.state["asset_deck"] = {
            "cards": [asset.id], "discard": []}
        self.game.save(update_fields=["state"])
        self._set_effect({
            "trigger": "on_start",
            "steps": [{"op": "gain_item", "target": "self",
                       "item_type": "asset", "name": "Личный помощник"}],
        })
        runs = effect_hooks.apply_start_effects(self.game)
        self.assertEqual(len(runs), 1)
        assets = self.inv()["inventory"]["assets"]
        self.assertEqual([a["name"] for a in assets], ["Личный помощник"])
        deck = state_mod.load_game_state(self.game).asset_deck
        self.assertEqual(deck.cards, [])

    def test_on_start_skill_choice(self):
        self._set_effect({
            "trigger": "on_start",
            "steps": [{"op": "improve_skill", "target": "self"}],
        })
        effect_hooks.apply_start_effects(self.game)
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "skill")
        reactions.resolve(self.game, 1, pending.id, apply=True,
                          choice={"skill": "Знания"})
        self.assertEqual(self.inv()["skill_modifiers"]["Знания"], 1)

    def test_other_trigger_not_applied_at_start(self):
        self._set_effect({
            "trigger": "passive",
            "steps": [{"op": "gain", "target": "self", "clues": 1}],
        })
        effect_hooks.apply_start_effects(self.game)
        self.assertEqual(self.inv()["inventory"]["clues"], [])

