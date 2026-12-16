"""Тесты движка эффектов (effects.py)."""

from __future__ import annotations

import random

from django.test import TestCase
from pydantic import ValidationError

from apps.game.engine.state import monster_checks
from apps.game.engine import state as state_module
from apps.game.engine import combat, effect_models, effects, reactions
from apps.game.models import Card, Game
from apps.game.engine.state_models import MonsterCheck
from apps.game.engine.triggers import EffectTrigger
from apps.game.tests.test_helpers import (
    condition_deck,
    decline_check_reroll,
    finish_combat,
    make_condition_cards,
)
from apps.users.models import User


class EffectsTestBase(TestCase):
    def setUp(self):
        self.host = User.objects.create_user(email="h@test.ru", password="x")
        self.game = Game.objects.create(code="EFF001", host=self.host, max_players=4)
        self.game.state = {
            "investigators": {
                "1": self._inv("arkham"),
                "2": self._inv("london"),
            },
            "monsters": [],
            "clues_on_board": [],
            "doom": 15,
        }
        self.game.save(update_fields=["state"])
        # Карты состояний + колода (состояния — это карты с card_id)
        self.cond_cards = make_condition_cards()
        self.game.state["condition_deck"] = condition_deck(self.cond_cards)
        self.game.save(update_fields=["state"])

    def _inv(self, location):
        return {
            "card_id": None, "name": "Test", "location_id": location,
            "health": 3, "max_health": 5, "sanity": 3, "max_sanity": 5,
            "skills": {"Знания": 2, "Общение": 3, "Внимание": 2, "Сила": 2, "Воля": 2},
            "skill_modifiers": {"Знания": 0, "Общение": 0, "Внимание": 0, "Сила": 0, "Воля": 0},
            "inventory": {"assets": [], "spells": [], "artifacts": [],
                          "conditions": [], "tickets": [], "clues": [{"location_id": ""}]*2,
                          "focus": []},
            "defeated": False, "delayed": False,
        }

    def inv(self, pid):
        return self.game.state["investigators"][str(pid)]


class StartCombatTests(EffectsTestBase):
    def test_start_combat_sets_pending(self):
        """op=start_combat ставит pending kind=combat с монстром/сыщиком."""
        effect = {"steps": [{
            "op": "start_combat",
            "token_id": 7,
            "player_id": 1,
        }]}
        res = effects.apply_effect(self.game, effect, {"player_id": 1})
        pending = reactions.get_pending(self.game)
        self.assertIsNotNone(pending)
        self.assertEqual(pending.kind, "combat")
        self.assertEqual(pending.player_id, 1)
        self.assertEqual(pending.monster_token_id, 7)
        self.assertEqual(res["log"][0].pending_id, pending.id)


class MonsterChecksTests(EffectsTestBase):
    def test_real_monster_checks_loaded(self):
        """Характеристики монстра берутся из data/monster_checks.json."""
        card = Card.objects.create(
            external_id=3611,
            name="Пёс Тиндалоса",
            card_type="Монстр",
            data={},
        )
        horror, damage = monster_checks(card)
        self.assertEqual(horror.skill, "Воля")
        self.assertEqual(horror.amount, 2)
        self.assertEqual(horror.modifier, 0)
        self.assertEqual(damage.skill, "Сила")
        self.assertEqual(damage.amount, 3)
        self.assertEqual(damage.modifier, -1)


class RestoreLoseTests(EffectsTestBase):
    def test_restore_caps_at_max(self):
        eff = {"trigger": "on_acquire", "steps": [
            {"op": "restore", "target": "self", "health": 99, "sanity": 99}]}
        effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertEqual(self.inv(1)["health"], 5)
        self.assertEqual(self.inv(1)["sanity"], 5)

    def test_lose_health_and_sanity(self):
        eff = {"steps": [{"op": "lose", "target": "self", "health": 2, "sanity": 1}]}
        effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertEqual(self.inv(1)["health"], 1)
        self.assertEqual(self.inv(1)["sanity"], 2)

    def test_lose_defeats_at_zero(self):
        eff = {"steps": [{"op": "lose", "target": "self", "health": 99}]}
        effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertEqual(self.inv(1)["health"], 0)
        self.assertTrue(self.inv(1)["defeated"])


class GainSpendTests(EffectsTestBase):
    def test_gain_clues(self):
        eff = {"steps": [{"op": "gain", "target": "self", "clues": 2}]}
        effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertEqual(len(self.inv(1)["inventory"]["clues"]), 4)

    def test_spend_insufficient_raises(self):
        eff = {"steps": [{"op": "spend", "target": "self", "clues": 5}]}
        with self.assertRaises(effects.EffectError):
            effects.apply_effect(self.game, eff, {"player_id": 1})

    def test_spend_ok(self):
        eff = {"steps": [{"op": "spend", "target": "self", "clues": 1}]}
        effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertEqual(len(self.inv(1)["inventory"]["clues"]), 1)


class SkillItemTests(EffectsTestBase):
    def test_modify_skill(self):
        eff = {"steps": [{"op": "modify_skill", "target": "self", "skill": "Знания", "amount": 1}]}
        effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertEqual(self.inv(1)["skill_modifiers"]["Знания"], 1)

    def test_gain_and_discard_item(self):
        card = Card.objects.create(
            external_id=9001, name="Нож", card_type="Актив", effect={})
        self.game.state["asset_deck"] = {
            "cards": [card.id], "discard": []}
        self.game.save(update_fields=["state"])
        gain = {"steps": [{"op": "gain_item", "target": "self", "item_type": "asset",
                           "card_id": card.id, "name": "Нож"}]}
        effects.apply_effect(self.game, gain, {"player_id": 1})
        self.assertEqual(len(self.inv(1)["inventory"]["assets"]), 1)
        disc = {"steps": [{"op": "discard_item", "target": "self", "item_type": "asset",
                           "card_id": card.id}]}
        effects.apply_effect(self.game, disc, {"player_id": 1})
        self.assertEqual(len(self.inv(1)["inventory"]["assets"]), 0)

    def test_gain_condition(self):
        eff = {"steps": [{"op": "gain_condition", "target": "self", "code": "debt"}]}
        effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertIn("Долг", [c["name"] for c in self.inv(1)["inventory"]["conditions"]])


class MoveDelayTests(EffectsTestBase):
    def test_move(self):
        eff = {"steps": [{"op": "move", "target": "self", "to_location": "rome"}]}
        effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertEqual(self.inv(1)["location_id"], "rome")

    def test_move_random_location(self):
        # «Переместитесь в случайную локацию» — верхний жетон банка улик
        self.game.state["clue_deck"] = {
            "cards": [{"location_id": "rome"}], "discard": []}
        self.game.save(update_fields=["state"])
        eff = {"steps": [{"op": "move", "target": "self",
                          "random_location": True}]}
        effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertEqual(self.inv(1)["location_id"], "rome")
        self.assertEqual(self.game.state["clue_deck"]["cards"], [])

    def test_delay(self):
        eff = {"steps": [{"op": "delay", "target": "self"}]}
        effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertTrue(self.inv(1)["delayed"])


class CheckTests(EffectsTestBase):
    def test_check_then_branch(self):
        # rng с гарантированными успехами (5,6)
        eff = {"steps": [{"op": "check", "skill": "Знания",
                          "then": [{"op": "gain", "target": "self", "clues": 1}],
                          "else": [{"op": "lose", "target": "self", "sanity": 1}]}]}
        rng = random.Random(1)
        effects.apply_effect(self.game, eff, {"player_id": 1, "rng": rng})
        # Проверяем, что сработала одна из веток (не падает)
        self.assertIn(len(self.inv(1)["inventory"]["clues"]), (2, 3))

    def test_check_by_successes_branch(self):
        eff = {"steps": [{"op": "check_by_successes", "skill": "Знания",
                          "branches": [
                              {"min": 0, "max": 0, "steps": [{"op": "lose", "target": "self", "sanity": 1}]},
                              {"min": 1, "steps": [{"op": "gain", "target": "self", "clues": 1}]},
                          ]}]}
        rng = random.Random(1)
        effects.apply_effect(self.game, eff, {"player_id": 1, "rng": rng})
        decline_check_reroll(self.game)
        # Одна из веток применилась — состояние изменилось
        self.assertTrue(len(self.inv(1)["inventory"]["clues"]) != 2 or self.inv(1)["sanity"] != 3)


class ConditionTests(EffectsTestBase):
    def test_if_has_condition(self):
        self.inv(1)["inventory"]["conditions"].append({"card_id": self.cond_cards["Благословение"].id, "name": "Благословение", "side": 0})
        eff = {"steps": [{"op": "if",
                          "condition": {"type": "has_condition", "name": "Благословение"},
                          "then": [{"op": "discard_condition", "target": "self", "name": "Благословение"}],
                          "else": [{"op": "lose", "target": "self", "health": 2}]}]}
        effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertNotIn("Благословение", [c["name"] for c in self.inv(1)["inventory"]["conditions"]])
        self.assertEqual(self.inv(1)["health"], 3)

    def test_if_else_lose(self):
        eff = {"steps": [{"op": "if",
                          "condition": {"type": "has_condition", "name": "Благословение"},
                          "then": [{"op": "discard_condition", "target": "self", "name": "Благословение"}],
                          "else": [{"op": "lose", "target": "self", "health": 2}]}]}
        effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertEqual(self.inv(1)["health"], 1)

    def test_condition_all_any_not(self):
        cond = {"type": "all", "of": [
            {"type": "in_location", "location": "arkham"},
            {"type": "not", "of": {"type": "has_condition", "name": "Долг"}},
        ]}
        self.assertTrue(effects.evaluate_condition(self.game, cond, {"player_id": 1}))


class MonsterTests(EffectsTestBase):
    def _add_monster(self, token_id, location, toughness=2, epic=False):
        self.game.state["monsters"].append({
            "token_id": token_id, "name": "Гуль", "location_id": location,
            "toughness": toughness, "current_health": 0,
            "horror": None, "damage": None, "epic": epic, "abilities": [],
        })
        self.game.save(update_fields=["state"])

    def test_damage_monster(self):
        self._add_monster(7, "arkham", toughness=3)
        eff = {"steps": [{"op": "damage_monster", "token_id": 7, "amount": 2}]}
        effects.apply_effect(self.game, eff, {"player_id": 1})
        m = self.game.state["monsters"][0]
        self.assertEqual(m["current_health"], 2)

    def test_damage_monster_defeats(self):
        self._add_monster(7, "arkham", toughness=2)
        eff = {"steps": [{"op": "damage_monster", "token_id": 7, "amount": 2}]}
        effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertEqual(len(self.game.state["monsters"]), 0)

    def test_damage_monsters_in_location(self):
        self._add_monster(7, "arkham", toughness=5)
        self._add_monster(8, "arkham", toughness=5)
        self._add_monster(9, "london", toughness=5)
        eff = {"steps": [{"op": "damage_monsters_in_location",
                          "location": "arkham", "amount": 4}]}
        effects.apply_effect(self.game, eff, {"player_id": 1})
        by_id = {m["token_id"]: m for m in self.game.state["monsters"]}
        self.assertEqual(by_id[7]["current_health"], 4)
        self.assertEqual(by_id[8]["current_health"], 4)
        self.assertEqual(by_id[9]["current_health"], 0)

    def test_remove_epic_monster_blocked(self):
        self._add_monster(7, "arkham", epic=True)
        eff = {"steps": [{"op": "remove_monster", "token_id": 7}]}
        with self.assertRaises(Exception):
            effects.apply_effect(self.game, eff, {"player_id": 1})

    def test_spawn_monster(self):
        eff = {"steps": [{"op": "spawn_monster", "location": "arkham", "count": 2}]}
        effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertEqual(len(self.game.state["monsters"]), 2)

    def test_spawn_monster_by_card_id_epic(self):
        # Эпический монстр появляется по явному card_id (слух/тайна/расплата)
        from apps.game.models import Card
        card = Card.objects.create(
            external_id=99001, name="Орда зомби", card_type="Эпический монстр",
            data={"meta": {"Стойкость": "7"}}, effect={},
        )
        eff = {"steps": [{"op": "spawn_monster", "location": "arkham",
                          "card_id": card.id}]}
        effects.apply_effect(self.game, eff, {"player_id": 1})
        m = self.game.state["monsters"][0]
        self.assertEqual(m["card_id"], card.id)
        self.assertEqual(m["name"], "Орда зомби")
        self.assertEqual(m["toughness"], 7)
        self.assertTrue(m["epic"])

    def _spawn_world(self):
        """Мир для `each_location`: 2 именных города + 2 «клетки»."""
        self.game.state["world"] = {
            "arkham": {"id": "arkham", "name": "Аркхэм", "kind": "city",
                       "type": "city"},
            "london": {"id": "london", "name": "Лондон", "kind": "city",
                       "type": "city"},
            "space-5": {"id": "space-5", "name": "Клетка 5", "kind": "space",
                        "type": "city"},
            "space-9": {"id": "space-9", "name": "Клетка 9", "kind": "space",
                        "type": "wild"},
        }
        self.game.state["monster_deck"] = {"cards": [], "discard": []}
        self.game.save(update_fields=["state"])

    def test_spawn_monster_each_named_city(self):
        self._spawn_world()
        eff = {"steps": [{
            "op": "spawn_monster", "each_location": "named_city",
            "name": "Прислужник", "toughness": 2}]}
        res = effects.apply_effect(self.game, eff, {"player_id": 1})
        monsters = self.game.state["monsters"]
        # Только именные города (kind=city): «Клетка 5» (type=city) — нет
        self.assertEqual(
            sorted(m["location_id"] for m in monsters),
            ["arkham", "london"])
        self.assertTrue(all(m["name"] == "Прислужник" for m in monsters))
        self.assertTrue(all(m["toughness"] == 2 for m in monsters))
        self.assertEqual(res["log"][0].locations, ["arkham", "london"])

    def test_spawn_monster_each_city_type_includes_cells(self):
        self._spawn_world()
        eff = {"steps": [{
            "op": "spawn_monster", "each_location": "city",
            "name": "Тень"}]}
        effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertEqual(
            sorted(m["location_id"] for m in self.game.state["monsters"]),
            ["arkham", "london", "space-5"])

    def test_spawn_monster_each_gate_location(self):
        self._spawn_world()
        self.game.state["gates"] = [
            {"location_id": "arkham", "symbol": "синий"},
            {"location_id": "london", "symbol": "синий"},
        ]
        self.game.save(update_fields=["state"])
        eff = {"steps": [{
            "op": "spawn_monster", "each_location": "gate",
            "name": "Культист"}]}
        effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertEqual(
            sorted(m["location_id"] for m in self.game.state["monsters"]),
            ["arkham", "london"])

    def test_spawn_monster_without_card_draws_from_deck(self):
        from apps.game.models import Card
        card = Card.objects.create(
            external_id=99002, name="Гуль", card_type="Монстр",
            data={"meta": {"Стойкость": "3"}}, effect={},
        )
        self._spawn_world()
        self.game.state["world"] = {
            "arkham": {"id": "arkham", "name": "Аркхэм", "kind": "city",
                       "type": "city"},
        }
        self.game.state["monster_deck"] = {
            "cards": [card.id], "discard": []}
        self.game.save(update_fields=["state"])
        eff = {"steps": [{"op": "spawn_monster", "location": "arkham"}]}
        effects.apply_effect(self.game, eff, {"player_id": 1})
        m = self.game.state["monsters"][0]
        self.assertEqual(m["card_id"], card.id)
        self.assertEqual(m["name"], "Гуль")
        self.assertEqual(m["toughness"], 3)


class DoomClueTests(EffectsTestBase):
    def test_modify_doom(self):
        eff = {"steps": [{"op": "modify_doom", "amount": -2}]}
        effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertEqual(self.game.state["doom"], 13)

    def test_place_and_discard_clue(self):
        place = {"steps": [{"op": "place_clue", "location": "arkham"}]}
        effects.apply_effect(self.game, place, {"player_id": 1})
        self.assertEqual(len(self.game.state["clues_on_board"]), 1)
        disc = {"steps": [{"op": "discard_clue", "location": "arkham"}]}
        effects.apply_effect(self.game, disc, {"player_id": 1})
        self.assertEqual(len(self.game.state["clues_on_board"]), 0)

    def test_place_clue_can_stack_in_location(self):
        # По справочнику при выкладывании в конкретную локацию лицо
        # жетона игнорируется — две улики в одной локации допустимы
        place = {"steps": [
            {"op": "place_clue", "location": "arkham", "count": 2}]}
        effects.apply_effect(self.game, place, {"player_id": 1})
        self.assertEqual(len(self.game.state["clues_on_board"]), 2)


class TakeClueTests(EffectsTestBase):
    """op=take_clue — «получите эту улику»: жетон берётся с поля."""

    def _place(self, location="arkham"):
        self.game.state["clues_on_board"].append({"location_id": location})
        self.game.save(update_fields=["state"])

    def test_takes_clue_from_board(self):
        self._place("arkham")
        eff = {"steps": [{"op": "take_clue", "target": "self"}]}
        res = effects.apply_effect(
            self.game, eff, {"player_id": 1, "location": "arkham"})
        self.assertEqual(self.game.state["clues_on_board"], [])
        clues = self.inv(1)["inventory"]["clues"]
        self.assertEqual(len(clues), 3)          # было 2
        self.assertEqual(clues[-1]["location_id"], "arkham")
        self.assertTrue(res["log"][0].taken)

    def test_no_clue_on_board_is_noop(self):
        eff = {"steps": [{"op": "take_clue", "target": "self"}]}
        res = effects.apply_effect(
            self.game, eff, {"player_id": 1, "location": "arkham"})
        self.assertFalse(res["log"][0].taken)
        self.assertEqual(len(self.inv(1)["inventory"]["clues"]), 2)

    def test_takes_clue_in_given_location(self):
        self._place("london")
        eff = {"steps": [{"op": "take_clue", "location": "london"}]}
        res = effects.apply_effect(self.game, eff, {"player_id": 2})
        self.assertTrue(res["log"][0].taken)
        self.assertEqual(self.game.state["clues_on_board"], [])
        self.assertEqual(len(self.inv(2)["inventory"]["clues"]), 3)


class MoveClueTests(EffectsTestBase):
    """op=move_clue — перемещение улики с поля (в т.ч. в занятую локацию)."""

    def _place(self, location, count=1):
        for _ in range(count):
            self.game.state["clues_on_board"].append(
                {"location_id": location})
        self.game.save(update_fields=["state"])

    def test_moves_clue(self):
        self._place("arkham")
        eff = {"steps": [
            {"op": "move_clue", "from": "arkham", "to": "london"}]}
        res = effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertTrue(res["log"][0].moved)
        self.assertEqual(
            self.game.state["clues_on_board"],
            [{"location_id": "london", "token_location_id": ""}])

    def test_moves_into_occupied_location(self):
        # По справочнику в целевой локации может оказаться две улики
        self._place("arkham")
        self._place("london")
        eff = {"steps": [
            {"op": "move_clue", "from": "arkham", "to": "london"}]}
        effects.apply_effect(self.game, eff, {"player_id": 1})
        locations = sorted(
            c["location_id"] for c in self.game.state["clues_on_board"])
        self.assertEqual(locations, ["london", "london"])

    def test_no_clue_is_noop(self):
        eff = {"steps": [
            {"op": "move_clue", "from": "arkham", "to": "london"}]}
        res = effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertFalse(res["log"][0].moved)
        self.assertEqual(self.game.state["clues_on_board"], [])


class CloseGateTests(EffectsTestBase):
    """op=close_gate — сброс врат с поля."""

    def _gate(self, location):
        self.game.state.setdefault("gates", []).append(
            {"location_id": location, "symbol": "синий"})
        self.game.save(update_fields=["state"])

    def test_removes_gate_in_location(self):
        self._gate("arkham")
        eff = {"steps": [{"op": "close_gate", "location": "arkham"}]}
        res = effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertTrue(res["log"][0].removed)
        self.assertEqual(self.game.state["gates"], [])

    def test_no_gate_removed_false(self):
        eff = {"steps": [{"op": "close_gate", "location": "arkham"}]}
        res = effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertFalse(res["log"][0].removed)


class OnSpawnTests(EffectsTestBase):
    """on_spawn монстров: текст на обороте + extra-триггер стороны."""

    def _load(self, ext_id):
        import io as _io
        import json as _json
        data = _json.load(
            _io.open("data/effects/core.json", encoding="utf-8"))
        return data[str(ext_id)]

    def _monster_card(self, ext_id, name):
        return Card.objects.create(
            external_id=ext_id, name=name, card_type="Монстр",
            data={"meta": {"Стойкость": "2"}}, effect=self._load(ext_id))

    def test_spawn_moves_monster_on_spawn(self):
        self._monster_card(3617, "Змеиный народ")
        eff = {"steps": [{"op": "spawn_monster", "location": "arkham",
                          "card_external_id": 3617}]}
        effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertEqual(
            self.game.state["monsters"][0]["location_id"], "amazon")

    def test_ambush_does_not_trigger_on_spawn(self):
        # По правилу «Засада» текст вторжения не разыгрывается
        self._monster_card(3617, "Змеиный народ")
        eff = {"steps": [{"op": "ambush", "card_external_id": 3617,
                          "player_id": 1}]}
        effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertEqual(
            self.game.state["monsters"][0]["location_id"], "arkham")

    def test_reckoning_with_extra_still_applies(self):
        self._monster_card(3617, "Змеиный народ")
        rng = random.Random()
        rng.randint = lambda a, b: 1
        res = effects.apply_effect(
            self.game, self._load(3617),
            {"player_id": 1, "monster_token_id": 1, "rng": rng},
            side=1, trigger="on_reckoning")
        self.assertTrue(res["applied"])

    def test_trigger_mismatch_is_noop(self):
        self._monster_card(3617, "Змеиный народ")
        res = effects.apply_effect(
            self.game, self._load(3617), {"player_id": 1},
            side=1, trigger="on_rest")
        self.assertFalse(res["applied"])


class ItemDeckGainTests(EffectsTestBase):
    """gain_item из колоды и возврат discard_item в колоду/сброс."""

    def _item_card(self, ext_id, name, card_type, *, sides=None,
                   subtype="", cost=None):
        data = {"meta": {}}
        if sides is not None:
            data["sides"] = sides
        card = Card.objects.create(
            external_id=ext_id, name=name, card_type=card_type,
            data=data, effect={}, subtype=subtype, cost=cost)
        return card

    def _set_deck(self, attr, cards=(), discard=()):
        self.game.state[attr] = {
            "cards": list(cards), "discard": list(discard),
        }
        self.game.save(update_fields=["state"])

    def test_gain_item_draws_random_artifact(self):
        artifact = self._item_card(90010, "Статуя", "Артефакт")
        self._set_deck("artifact_deck", cards=[artifact.id])
        eff = {"steps": [{"op": "gain_item", "target": "self",
                          "item_type": "artifact"}]}
        effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertEqual(
            self.inv(1)["inventory"]["artifacts"][0]["card_id"],
            artifact.id)
        deck = state_module.load_game_state(self.game).artifact_deck
        self.assertEqual(deck.cards, [])

    def test_gain_item_by_name_from_deck(self):
        axe = self._item_card(90011, "Топор", "Актив")
        sword = self._item_card(90012, "Меч", "Актив")
        self._set_deck("asset_deck", cards=[axe.id, sword.id])
        eff = {"steps": [{"op": "gain_item", "target": "self",
                          "item_type": "asset", "name": "Меч"}]}
        effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertEqual(
            self.inv(1)["inventory"]["assets"][0]["card_id"], sword.id)
        deck = state_module.load_game_state(self.game).asset_deck
        self.assertEqual(deck.cards, [axe.id])

    def test_discard_asset_goes_to_deck_discard(self):
        asset = self._item_card(90013, "Вещь", "Актив")
        self.inv(1)["inventory"]["assets"].append(
            {"card_id": asset.id, "name": "Вещь", "side": 0})
        self.game.save(update_fields=["state"])
        self._set_deck("asset_deck")
        eff = {"steps": [{"op": "discard_item", "target": "self",
                          "item_type": "asset"}]}
        effects.apply_effect(self.game, eff, {"player_id": 1})
        deck = state_module.load_game_state(self.game).asset_deck
        self.assertEqual(deck.discard, [asset.id])
        self.assertEqual(self.inv(1)["inventory"]["assets"], [])

    def test_discard_spell_shuffles_back_to_deck(self):
        spell = self._item_card(
            90014, "Чары", "Заклинание",
            sides=[{"side": 0}, {"side": 1}])
        self.inv(1)["inventory"]["spells"].append(
            {"card_id": spell.id, "name": "Чары", "side": 0})
        self.game.save(update_fields=["state"])
        self._set_deck("spell_deck")
        eff = {"steps": [{"op": "discard_item", "target": "self",
                          "item_type": "spell"}]}
        effects.apply_effect(self.game, eff, {"player_id": 1})
        deck = state_module.load_game_state(self.game).spell_deck
        self.assertEqual(deck.cards, [spell.id])
        self.assertEqual(deck.discard, [])

    def test_gain_item_by_subtype(self):
        weapon = self._item_card(
            90020, "Револьвер", "Актив", subtype="Вещь — Оружие")
        ally = self._item_card(
            90021, "Помощник", "Актив", subtype="Союзник — Персонаж")
        self._set_deck("asset_deck", cards=[weapon.id, ally.id])
        eff = {"steps": [{"op": "gain_item", "target": "self",
                          "item_type": "asset", "subtype": "Союзник"}]}
        effects.apply_effect(self.game, eff, {"player_id": 1})
        assets = self.inv(1)["inventory"]["assets"]
        self.assertEqual(assets[0]["card_id"], ally.id)
        self.assertEqual(assets[0]["kind"], "asset")
        deck = state_module.load_game_state(self.game).asset_deck
        self.assertNotIn(ally.id, deck.cards)

    def test_gain_item_by_max_cost(self):
        cheap = self._item_card(90022, "Камень", "Актив", cost=1)
        pricey = self._item_card(90023, "Реликвия", "Актив", cost=4)
        self._set_deck("asset_deck", cards=[pricey.id, cheap.id])
        eff = {"steps": [{"op": "gain_item", "target": "self",
                          "item_type": "asset", "max_cost": 2}]}
        effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertEqual(
            self.inv(1)["inventory"]["assets"][0]["card_id"], cheap.id)

    def test_gain_item_explicit_card_leaves_deck(self):
        axe = self._item_card(90024, "Топор", "Актив")
        self._set_deck("asset_deck", cards=[axe.id])
        eff = {"steps": [{"op": "gain_item", "target": "self",
                          "item_type": "asset", "card_external_id": 90024}]}
        effects.apply_effect(self.game, eff, {"player_id": 1})
        deck = state_module.load_game_state(self.game).asset_deck
        self.assertEqual(deck.cards, [])
        self.assertEqual(
            self.inv(1)["inventory"]["assets"][0]["card_id"], axe.id)

    def test_gain_item_explicit_card_from_discard(self):
        artifact = self._item_card(90032, "Статуя", "Артефакт")
        self._set_deck("artifact_deck", discard=[artifact.id])
        eff = {"steps": [{"op": "gain_item", "target": "self",
                          "item_type": "artifact",
                          "card_external_id": 90032}]}
        effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertEqual(
            self.inv(1)["inventory"]["artifacts"][0]["card_id"], artifact.id)
        deck = state_module.load_game_state(self.game).artifact_deck
        self.assertNotIn(artifact.id, deck.discard)
        self.assertNotIn(artifact.id, deck.cards)

    def test_gain_item_explicit_held_by_other_skipped(self):
        artifact = self._item_card(90033, "Рубин", "Артефакт")
        self.inv(2)["inventory"]["artifacts"].append(
            {"card_id": artifact.id, "name": artifact.name, "side": 0})
        self.game.save(update_fields=["state"])
        self._set_deck("artifact_deck")
        eff = {"steps": [{"op": "gain_item", "target": "self",
                          "item_type": "artifact",
                          "card_external_id": 90033}]}
        res = effects.apply_effect(self.game, eff, {"player_id": 1})
        # Второй сыщик держит карту — новый экземпляр не появляется
        self.assertEqual(self.inv(1)["inventory"]["artifacts"], [])
        self.assertEqual(
            self.inv(2)["inventory"]["artifacts"][0]["card_id"], artifact.id)
        log = res["log"][0]
        self.assertTrue(log.skipped)
        self.assertEqual(log.owner_player_id, 2)
        self.assertEqual(log.card_name, "Рубин")

    def test_gain_item_explicit_already_owned_skipped(self):
        artifact = self._item_card(90039, "Кубок", "Артефакт")
        self.inv(1)["inventory"]["artifacts"].append(
            {"card_id": artifact.id, "name": artifact.name, "side": 0})
        self.game.save(update_fields=["state"])
        self._set_deck("artifact_deck")
        eff = {"steps": [{"op": "gain_item", "target": "self",
                          "item_type": "artifact",
                          "card_external_id": 90039}]}
        res = effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertEqual(
            len(self.inv(1)["inventory"]["artifacts"]), 1)
        log = res["log"][0]
        self.assertTrue(log.skipped)
        self.assertEqual(log.owner_player_id, 1)

    def test_gain_item_explicit_uses_other_copy(self):
        exact = self._item_card(90034, "Ключ", "Артефакт")
        copy = self._item_card(90035, "Ключ", "Артефакт")
        self.inv(2)["inventory"]["artifacts"].append(
            {"card_id": exact.id, "name": exact.name, "side": 0})
        self.game.save(update_fields=["state"])
        self._set_deck("artifact_deck", cards=[copy.id])
        eff = {"steps": [{"op": "gain_item", "target": "self",
                          "item_type": "artifact",
                          "card_external_id": 90034}]}
        effects.apply_effect(self.game, eff, {"player_id": 1})
        # Взяли другую копию по имени, чужую не тронули
        self.assertEqual(
            self.inv(1)["inventory"]["artifacts"][0]["card_id"], copy.id)
        self.assertEqual(
            self.inv(2)["inventory"]["artifacts"][0]["card_id"], exact.id)
        deck = state_module.load_game_state(self.game).artifact_deck
        self.assertEqual(deck.cards, [])

    def test_gain_item_explicit_not_in_decks_skipped(self):
        self._item_card(90036, "Призрак", "Артефакт")
        self._set_deck("artifact_deck")
        eff = {"steps": [{"op": "gain_item", "target": "self",
                          "item_type": "artifact",
                          "card_external_id": 90036}]}
        res = effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertEqual(self.inv(1)["inventory"]["artifacts"], [])
        self.assertTrue(res["log"][0].skipped)

    def test_gain_item_explicit_missing_db_card_does_not_draw(self):
        """Явный external_id без карты в БД — не случайный добор."""
        filler = self._item_card(90037, "Статуя", "Артефакт")
        self._set_deck("artifact_deck", cards=[filler.id])
        eff = {"steps": [{"op": "gain_item", "target": "self",
                          "item_type": "artifact",
                          "card_external_id": 999999}]}
        res = effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertEqual(self.inv(1)["inventory"]["artifacts"], [])
        self.assertTrue(res["log"][0].skipped)
        deck = state_module.load_game_state(self.game).artifact_deck
        self.assertEqual(deck.cards, [filler.id])

    def test_discard_item_explicit_missing_does_not_discard_last(self):
        keeper = self._item_card(90038, "Статуя", "Артефакт")
        self.inv(1)["inventory"]["artifacts"].append(
            {"card_id": keeper.id, "name": keeper.name, "side": 0})
        self.game.save(update_fields=["state"])
        eff = {"steps": [{"op": "discard_item", "target": "self",
                          "item_type": "artifact",
                          "card_external_id": 999998}]}
        effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertEqual(
            self.inv(1)["inventory"]["artifacts"][0]["card_id"], keeper.id)

    def test_gain_item_duplicate_spell_redraws(self):
        copy1 = self._item_card(90025, "Око", "Заклинание")
        copy2 = self._item_card(90026, "Око", "Заклинание")
        other = self._item_card(90027, "Карта", "Заклинание")
        self.inv(1)["inventory"]["spells"].append(
            {"card_id": copy1.id, "name": "Око", "side": 0})
        self.game.save(update_fields=["state"])
        # Двусторонняя колода тянется снизу: сначала дубликат, потом другая.
        self._set_deck("spell_deck", cards=[other.id, copy2.id])
        eff = {"steps": [{"op": "gain_item", "target": "self",
                          "item_type": "spell"}]}
        effects.apply_effect(self.game, eff, {"player_id": 1})
        names = [c["name"] for c in self.inv(1)["inventory"]["spells"]]
        self.assertEqual(names, ["Око", "Карта"])

    def test_gain_item_unique_goes_to_uniques_bucket(self):
        unique = self._item_card(
            90028, "Альберт", "Уникальный актив",
            sides=[{"side": 0}, {"side": 1}],
            subtype="Союзник — Персонаж")
        self._set_deck("unique_deck", cards=[unique.id])
        eff = {"steps": [{"op": "gain_item", "target": "self",
                          "item_type": "unique"}]}
        effects.apply_effect(self.game, eff, {"player_id": 1})
        inv = self.inv(1)["inventory"]
        self.assertEqual(inv["assets"], [])
        self.assertEqual(inv["uniques"][0]["card_id"], unique.id)
        self.assertEqual(inv["uniques"][0]["kind"], "unique")

    def test_gain_item_empty_deck_skipped(self):
        self._set_deck("asset_deck")
        eff = {"steps": [{"op": "gain_item", "target": "self",
                          "item_type": "asset"}]}
        res = effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertEqual(self.inv(1)["inventory"]["assets"], [])
        self.assertTrue(res["log"][0].skipped)

    def test_gain_condition_by_subtype(self):
        madness = self._item_card(
            90029, "Безумие", "Состояние", subtype="Безумие")
        gift = self._item_card(90030, "Дар", "Состояние", subtype="Дар")
        self._set_deck("condition_deck", cards=[madness.id, gift.id])
        eff = {"steps": [{"op": "gain_condition", "target": "self",
                          "subtype": "Дар"}]}
        effects.apply_effect(self.game, eff, {"player_id": 1})
        conditions = self.inv(1)["inventory"]["conditions"]
        self.assertEqual(conditions[0]["name"], "Дар")
        self.assertEqual(conditions[0]["subtype"], "Дар")
        self.assertEqual(conditions[0]["kind"], "condition")

    def test_discard_condition_by_subtype(self):
        self.inv(1)["inventory"]["conditions"] = [
            {"card_id": 1, "name": "Безумие", "side": 0, "subtype": "Безумие"},
            {"card_id": 2, "name": "Дар", "side": 0, "subtype": "Дар"},
        ]
        self.game.save(update_fields=["state"])
        eff = {"steps": [{"op": "discard_condition", "target": "self",
                          "subtype": "Безумие"}]}
        effects.apply_effect(self.game, eff, {"player_id": 1})
        names = [c["name"] for c in self.inv(1)["inventory"]["conditions"]]
        self.assertEqual(names, ["Дар"])

    def test_discard_condition_subtype_falls_back_to_card(self):
        """У предмета нет subtype — берём признак из карты в БД."""
        card = self._item_card(90031, "Дар", "Состояние", subtype="Дар")
        self.inv(1)["inventory"]["conditions"] = [
            {"card_id": card.id, "name": "Дар", "side": 0},
        ]
        self.game.save(update_fields=["state"])
        eff = {"steps": [{"op": "discard_condition", "target": "self",
                          "subtype": "Дар"}]}
        effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertEqual(self.inv(1)["inventory"]["conditions"], [])


class NearestTypeTests(EffectsTestBase):
    """nearest_location по типу локации (city/wild/sea) и равенство."""

    def setUp(self):
        super().setUp()
        self._set_world()

    def _set_world(self):
        self.game.state["world"] = {
            "arkham": {"id": "arkham", "name": "Аркхэм", "type": "city"},
            "london": {"id": "london", "name": "Лондон", "type": "city"},
            "space-5": {"id": "space-5", "name": "Клетка 5", "type": "city"},
            "space-8": {"id": "space-8", "name": "Клетка 8", "type": "sea"},
            "space-9": {"id": "space-9", "name": "Клетка 9", "type": "wild"},
            "space-13": {"id": "space-13", "name": "Клетка 13", "type": "sea"},
        }
        self.game.save(update_fields=["state"])

    def test_nearest_sea(self):
        eff = {"steps": [{
            "op": "nearest_location", "target_kind": "sea",
            "from": "arkham", "store_as": "loc",
        }]}
        res = effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertEqual(res["log"][0].location, "space-8")

    def test_nearest_wild(self):
        eff = {"steps": [{
            "op": "nearest_location", "target_kind": "wild",
            "from": "arkham", "store_as": "loc",
        }]}
        res = effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertEqual(res["log"][0].location, "space-9")

    def test_ties_stored_for_player_choice(self):
        # Делаем Клетку 9 тоже морем — два моря на равном расстоянии
        world = self.game.state["world"]
        world["space-9"]["type"] = "sea"
        self.game.save(update_fields=["state"])
        eff = {"steps": [
            {"op": "nearest_location", "target_kind": "sea",
             "from": "arkham", "store_ties_as": "opts"},
            {"op": "choose_location", "locations": "$ctx.opts",
             "steps": []},
        ]}
        effects.apply_effect(self.game, eff, {"player_id": 1})
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.options, ["space-8", "space-9"])

    def test_off_board_locations_are_not_candidates(self):
        del self.game.state["world"]["space-8"]
        self.game.save(update_fields=["state"])
        eff = {"steps": [{
            "op": "nearest_location", "target_kind": "sea",
            "from": "arkham", "store_as": "loc",
        }]}
        res = effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertEqual(res["log"][0].location, "space-13")


class ForEachTests(EffectsTestBase):
    def test_for_each_investigator(self):
        eff = {"steps": [{"op": "for_each_investigator", "steps": [
            {"op": "lose", "target": "self", "health": 1}]}]}
        effects.apply_effect(self.game, eff, {})
        self.assertEqual(self.inv(1)["health"], 2)
        self.assertEqual(self.inv(2)["health"], 2)


class ResolveTests(EffectsTestBase):
    def test_resolve_choice_location(self):
        eff = {"steps": [{"op": "move", "target": "self", "to_location": "$choice.location"}]}
        effects.apply_effect(self.game, eff, {"player_id": 1, "choice": {"location": "cairo"}})
        self.assertEqual(self.inv(1)["location_id"], "cairo")

    def test_resolve_ctx_monster(self):
        self.game.state["monsters"].append({
            "token_id": 7, "name": "Гуль", "location_id": "arkham",
            "toughness": 5, "current_health": 0, "horror": None,
            "damage": None, "epic": False, "abilities": [],
        })
        self.game.save(update_fields=["state"])
        eff = {"steps": [{"op": "damage_monster", "token_id": "$ctx.monster_token_id", "amount": 2}]}
        effects.apply_effect(self.game, eff, {"player_id": 1, "monster_token_id": 7})
        self.assertEqual(self.game.state["monsters"][0]["current_health"], 2)


class ValidateTests(EffectsTestBase):
    def test_valid_effect(self):
        eff = {"trigger": "on_acquire", "steps": [
            {"op": "restore", "target": "self", "health": 1}]}
        self.assertEqual(effects.validate_effect(eff), [])

    def test_unknown_op(self):
        eff = {"steps": [{"op": "explode"}]}
        errors = effects.validate_effect(eff)
        self.assertTrue(any("explode" in e for e in errors))

    def test_unknown_trigger(self):
        eff = {"trigger": "on_whatever", "steps": []}
        errors = effects.validate_effect(eff)
        self.assertTrue(any("триггер" in e for e in errors))

    def test_nested_validation(self):
        eff = {"steps": [{"op": "check", "skill": "Воля",
                          "then": [{"op": "bad_op"}]}]}
        errors = effects.validate_effect(eff)
        self.assertTrue(any("bad_op" in e for e in errors))

    def test_empty_effect_ok(self):
        self.assertEqual(effects.validate_effect(None), [])

    def test_apply_effect_rejects_invalid_step(self):
        """Движок валидирует разметку в модели: кривой тип → EffectError."""
        eff = {"steps": [{"op": "restore", "health": "много"}]}
        with self.assertRaises(effects.EffectError):
            effects.apply_effect(self.game, eff, {"player_id": 1})

    def test_move_needs_target_or_random(self):
        """`move` требует `to_location` или `random_location`."""
        errors = effects.validate_effect({"steps": [{"op": "move",
                                                     "target": "self"}]})
        self.assertTrue(any("move" in e for e in errors))

    def test_spawn_monster_bad_location_filter(self):
        """`each_location` — только известные фильтры локаций."""
        errors = effects.validate_effect({"steps": [{
            "op": "spawn_monster", "each_location": "nowhere"}]})
        self.assertTrue(any("each_location" in e for e in errors))


class BlessingCurseTests(EffectsTestBase):
    """Благословение (успех 4-6) и Проклятие (успех только 6)."""

    def test_threshold_default(self):
        self.assertEqual(effects.success_threshold(self.inv(1)), 5)

    def test_threshold_blessed(self):
        self.inv(1)["inventory"]["conditions"].append({"card_id": self.cond_cards["Благословение"].id, "name": "Благословение", "side": 0})
        self.assertEqual(effects.success_threshold(self.inv(1)), 4)

    def test_threshold_cursed(self):
        self.inv(1)["inventory"]["conditions"].append({"card_id": self.cond_cards["Проклятие"].id, "name": "Проклятие", "side": 0})
        self.assertEqual(effects.success_threshold(self.inv(1)), 6)

    def test_gain_blessing_replaces_curse(self):
        self.inv(1)["inventory"]["conditions"].append({"card_id": self.cond_cards["Проклятие"].id, "name": "Проклятие", "side": 0})
        eff = {"steps": [{"op": "gain_condition", "target": "self", "code": "blessing"}]}
        res = effects.apply_effect(self.game, eff, {"player_id": 1})
        conds = self.inv(1)["inventory"]["conditions"]
        self.assertIn("Благословение", [c["name"] for c in conds])
        self.assertNotIn("Проклятие", [c["name"] for c in conds])
        self.assertEqual(res["log"][0].replaced, "Проклятие")

    def test_gain_curse_replaces_blessing(self):
        self.inv(1)["inventory"]["conditions"].append({"card_id": self.cond_cards["Благословение"].id, "name": "Благословение", "side": 0})
        eff = {"steps": [{"op": "gain_condition", "target": "self", "code": "curse"}]}
        effects.apply_effect(self.game, eff, {"player_id": 1})
        conds = self.inv(1)["inventory"]["conditions"]
        self.assertIn("Проклятие", [c["name"] for c in conds])
        self.assertNotIn("Благословение", [c["name"] for c in conds])

    def test_check_uses_blessing_threshold(self):
        # С Благословением успех на 4. rng, дающий 4, должен пройти.
        self.inv(1)["inventory"]["conditions"].append({"card_id": self.cond_cards["Благословение"].id, "name": "Благословение", "side": 0})
        self.inv(1)["skills"]["Знания"] = 1  # 1 кубик
        eff = {"steps": [{"op": "check", "skill": "Знания",
                          "then": [{"op": "gain", "target": "self", "clues": 1}],
                          "else": [{"op": "lose", "target": "self", "sanity": 1}]}]}
        # rng, который выдаёт 4 на первом броске
        class FixedRng:
            def randint(self, a, b):
                return 4
        effects.apply_effect(self.game, eff, {"player_id": 1, "rng": FixedRng()})
        # С Благословением 4 = успех → ветка then (clues +1)
        self.assertEqual(len(self.inv(1)["inventory"]["clues"]), 3)

    def test_check_uses_curse_threshold(self):
        # С Проклятием успех только на 6. rng, дающий 5, должен провалить.
        self.inv(1)["inventory"]["conditions"].append({"card_id": self.cond_cards["Проклятие"].id, "name": "Проклятие", "side": 0})
        self.inv(1)["skills"]["Знания"] = 1
        eff = {"steps": [{"op": "check", "skill": "Знания",
                          "then": [{"op": "gain", "target": "self", "clues": 1}],
                          "else": [{"op": "lose", "target": "self", "sanity": 1}]}]}
        class FixedRng:
            def randint(self, a, b):
                return 5
        effects.apply_effect(self.game, eff, {"player_id": 1, "rng": FixedRng()})
        decline_check_reroll(self.game)
        # С Проклятием 5 = промах → ветка else (sanity -1)
        self.assertEqual(self.inv(1)["sanity"], 2)
        self.assertEqual(len(self.inv(1)["inventory"]["clues"]), 2)


class TwoSidedTests(EffectsTestBase):
    """Двусторонние карты: front/back и flip_self."""

    def test_apply_front_side(self):
        eff = {
            "front": {"trigger": "on_play", "steps": [
                {"op": "gain", "target": "self", "clues": 1}]},
            "back": {"trigger": "on_play", "steps": [
                {"op": "lose", "target": "self", "sanity": 1}]},
        }
        effects.apply_effect(self.game, eff, {"player_id": 1}, side=0)
        self.assertEqual(len(self.inv(1)["inventory"]["clues"]), 3)
        self.assertEqual(self.inv(1)["sanity"], 3)

    def test_apply_back_side(self):
        eff = {
            "front": {"trigger": "on_play", "steps": [
                {"op": "gain", "target": "self", "clues": 1}]},
            "back": {"trigger": "on_play", "steps": [
                {"op": "lose", "target": "self", "sanity": 1}]},
        }
        effects.apply_effect(self.game, eff, {"player_id": 1}, side=1)
        self.assertEqual(len(self.inv(1)["inventory"]["clues"]), 2)
        self.assertEqual(self.inv(1)["sanity"], 2)

    def test_flat_effect_only_front(self):
        eff = {"trigger": "on_acquire", "steps": [
            {"op": "gain", "target": "self", "clues": 1}]}
        # side=1 для плоского эффекта — ничего не делает
        res = effects.apply_effect(self.game, eff, {"player_id": 1}, side=1)
        self.assertFalse(res["applied"])
        self.assertEqual(len(self.inv(1)["inventory"]["clues"]), 2)

    def test_flip_self_toggles_side(self):
        # Кладём заклинание в инвентарь
        self.inv(1)["inventory"]["spells"].append(
            {"card_id": 604, "name": "Иссушение", "side": 0})
        eff = {"front": {"trigger": "on_play", "steps": [{"op": "flip_self"}]}}
        effects.apply_effect(
            self.game, eff,
            {"player_id": 1, "source_card_id": 604}, side=0)
        spell = self.inv(1)["inventory"]["spells"][0]
        self.assertEqual(spell["side"], 1)

    def test_flip_self_twice_returns(self):
        self.inv(1)["inventory"]["spells"].append(
            {"card_id": 604, "name": "Иссушение", "side": 0})
        eff = {"front": {"trigger": "on_play", "steps": [{"op": "flip_self"}]}}
        effects.apply_effect(self.game, eff,
                             {"player_id": 1, "source_card_id": 604}, side=0)
        effects.apply_effect(self.game, eff,
                             {"player_id": 1, "source_card_id": 604}, side=0)
        self.assertEqual(self.inv(1)["inventory"]["spells"][0]["side"], 0)

    def test_validate_two_sided(self):
        eff = {
            "front": {"trigger": "on_play", "steps": [{"op": "flip_self"}]},
            "back": {"trigger": "on_play", "steps": [{"op": "bad_op"}]},
        }
        errors = effects.validate_effect(eff)
        self.assertTrue(any("bad_op" in e for e in errors))


class RollbackTests(EffectsTestBase):
    """Откат карты: flip_self(apply_back) + check_by_successes(use_ctx_successes)."""

    def _add_monster(self, token_id, location, toughness=5):
        self.game.state["monsters"].append({
            "token_id": token_id, "name": "Гуль", "location_id": location,
            "toughness": toughness, "current_health": 0,
            "horror": None, "damage": None, "epic": False, "abilities": [],
        })
        self.game.save(update_fields=["state"])

    def test_check_saves_successes_in_ctx(self):
        # apply_effect копирует ctx, поэтому проверяем через побочный
        # эффект: следующий check_by_successes(use_ctx_successes) видит
        # успехи предыдущей проверки.
        self._add_monster(7, "arkham", toughness=5)
        eff = {"steps": [
            {"op": "check", "skill": "Знания"},
            {"op": "check_by_successes", "skill": "Знания",
             "use_ctx_successes": True,
             "branches": [{"min": 1, "steps": [
                 {"op": "damage_monster", "token_id": 7, "amount": 1}]}]},
        ]}

        class FixedRng:
            def randint(self, a, b):
                return 6

        effects.apply_effect(self.game, eff, {"player_id": 1, "rng": FixedRng()})
        # Знания=2 → 2 успеха → ветка min=1 → урон 1
        self.assertEqual(self.game.state["monsters"][0]["current_health"], 1)

    def test_check_by_successes_uses_ctx(self):
        # ctx["successes"]=3 → ветка min=3 (damage_monster)
        self._add_monster(7, "arkham", toughness=5)
        eff = {"steps": [{"op": "check_by_successes", "skill": "Знания",
                          "use_ctx_successes": True,
                          "branches": [
                              {"min": 0, "max": 1, "steps": [
                                  {"op": "lose", "target": "self", "sanity": 2}]},
                              {"min": 3, "steps": [
                                  {"op": "damage_monster", "token_id": 7, "amount": 1}]},
                          ]}]}
        effects.apply_effect(self.game, eff, {"player_id": 1, "successes": 3})
        self.assertEqual(self.game.state["monsters"][0]["current_health"], 1)
        self.assertEqual(self.inv(1)["sanity"], 3)  # ветка 0-1 не сработала

    def test_flip_self_apply_back_runs_back_side(self):
        # Карта: лицо — flip_self(apply_back), оборот — gain clues
        from apps.game.models import Card
        card = Card.objects.create(
            external_id=999100, name="Тест-откат", card_type="Заклинание",
            effect={
                "front": {"trigger": "on_play", "steps": [
                    {"op": "flip_self", "apply_back": True}]},
                "back": {"trigger": "on_play", "steps": [
                    {"op": "gain", "target": "self", "clues": 1}]},
            },
        )
        self.inv(1)["inventory"]["spells"].append(
            {"card_id": card.id, "name": card.name, "side": 0})
        effects.apply_effect(
            self.game, card.effect,
            {"player_id": 1, "source_card_id": card.id}, side=0)
        # Оборот применён (clues +1) и карта перевёрнута
        self.assertEqual(len(self.inv(1)["inventory"]["clues"]), 3)
        self.assertEqual(self.inv(1)["inventory"]["spells"][0]["side"], 1)

    def test_flip_self_without_apply_back_does_not_run_back(self):
        from apps.game.models import Card
        card = Card.objects.create(
            external_id=999101, name="Тест-без-отката", card_type="Заклинание",
            effect={
                "front": {"trigger": "on_play", "steps": [{"op": "flip_self"}]},
                "back": {"trigger": "on_play", "steps": [
                    {"op": "gain", "target": "self", "clues": 1}]},
            },
        )
        self.inv(1)["inventory"]["spells"].append(
            {"card_id": card.id, "name": card.name, "side": 0})
        effects.apply_effect(
            self.game, card.effect,
            {"player_id": 1, "source_card_id": card.id}, side=0)
        # Оборот НЕ применён, но карта перевёрнута
        self.assertEqual(len(self.inv(1)["inventory"]["clues"]), 2)
        self.assertEqual(self.inv(1)["inventory"]["spells"][0]["side"], 1)

    def test_dessication_full_rollback(self):
        # Полный сценарий «Иссушения»: лицо бьёт монстра на 2, оборот по
        # успехам лица (3+) — ещё 1 урон. Успехи фиксируем через ctx.
        from apps.game.models import Card
        card = Card.objects.create(
            external_id=999102, name="Иссушение-тест", card_type="Заклинание",
            effect={
                "front": {"trigger": "on_play", "steps": [
                    {"op": "check", "skill": "Знания",
                     "then": [{"op": "damage_monster",
                               "token_id": "$ctx.monster_token_id", "amount": 2}]},
                    {"op": "flip_self", "apply_back": True}]},
                "back": {"trigger": "on_play", "steps": [
                    {"op": "check_by_successes", "skill": "Знания",
                     "use_ctx_successes": True,
                     "branches": [
                         {"min": 0, "max": 1, "steps": [
                             {"op": "lose", "target": "self", "sanity": 2}]},
                         {"min": 2, "max": 2, "steps": []},
                         {"min": 3, "steps": [
                             {"op": "damage_monster",
                              "token_id": "$ctx.monster_token_id", "amount": 1}]},
                     ]},
                    {"op": "flip_self"}]},
            },
        )
        self.inv(1)["inventory"]["spells"].append(
            {"card_id": card.id, "name": card.name, "side": 0})
        self.inv(1)["skills"]["Знания"] = 3  # 3 кубика → 3 успеха (ветка 3+)
        self._add_monster(7, "arkham", toughness=10)

        class FixedRng:
            def randint(self, a, b):
                return 6  # все успехи

        effects.apply_effect(
            self.game, card.effect,
            {"player_id": 1, "source_card_id": card.id,
             "monster_token_id": 7, "rng": FixedRng()}, side=0)
        # Лицо: 2 урона; оборот (3+ успехов): ещё 1 урон → итого 3
        self.assertEqual(self.game.state["monsters"][0]["current_health"], 3)
        # Карта вернулась на лицо (оборот перевернул обратно)
        self.assertEqual(self.inv(1)["inventory"]["spells"][0]["side"], 0)


class AdminFormTests(EffectsTestBase):
    """Валидация разметки эффекта в админке (CardAdminForm)."""

    def _make_card(self, effect):
        from apps.game.models import Card
        return Card.objects.create(
            external_id=999001, name="Тест", card_type="Актив",
            effect=effect,
        )

    def test_form_accepts_valid_effect(self):
        from apps.game.admin import CardAdminForm
        card = self._make_card({})
        form = CardAdminForm(
            instance=card,
            data={
                "external_id": 999001, "name": "Тест", "card_type": "Актив",
                "subtype": "", "number": "", "ancient": "", "cost": "",
                "effect": '{"front": {"trigger": "on_acquire", '
                          '"steps": [{"op": "discard_self"}]}}',
                "data": "{}", "source_url": "", "images": "[]",
            },
        )
        self.assertTrue(form.is_valid(), form.errors)

    def test_form_rejects_bad_effect(self):
        from apps.game.admin import CardAdminForm
        card = self._make_card({})
        form = CardAdminForm(
            instance=card,
            data={
                "external_id": 999001, "name": "Тест", "card_type": "Актив",
                "subtype": "", "number": "", "ancient": "", "cost": "",
                "effect": '{"steps": [{"op": "explode"}]}',
                "data": "{}", "source_url": "", "images": "[]",
            },
        )
        self.assertFalse(form.is_valid())
        self.assertIn("effect", form.errors)


class ExportEffectsTests(EffectsTestBase):
    """Экспорт разметки из БД в JSON-файлы."""

    def test_export_writes_file(self):
        import json
        import tempfile
        from pathlib import Path

        from django.core.management import call_command

        from apps.game.models import Card, Expansion

        exp = Expansion.objects.create(code="core", name="Базовая игра")
        Card.objects.create(
            external_id=999002, name="Тест", card_type="Актив",
            expansion=exp,
            effect={"front": {"trigger": "on_acquire",
                              "steps": [{"op": "discard_self"}]}},
        )
        with tempfile.TemporaryDirectory() as tmp:
            call_command("export_effects", dir=tmp)
            path = Path(tmp) / "core.json"
            self.assertTrue(path.exists())
            data = json.loads(path.read_text(encoding="utf-8"))
            self.assertIn("999002", data)


class FixedDieRng:
    """rng, всегда выдающий заданное значение кубика (для roll_die)."""

    def __init__(self, value):
        self.value = value

    def randint(self, a, b):
        return self.value


class RollDieTests(EffectsTestBase):
    """op=roll_die — простой бросок кубика (не проверка навыка)."""

    def test_roll_die_high_branch(self):
        eff = {"steps": [{"op": "roll_die", "branches": [
            {"min": 4, "max": 6, "steps": [
                {"op": "gain", "target": "self", "clues": 1}]},
            {"min": 1, "max": 3, "steps": []},
        ]}]}
        effects.apply_effect(self.game, eff, {"player_id": 1, "rng": FixedDieRng(5)})
        self.assertEqual(len(self.inv(1)["inventory"]["clues"]), 3)

    def test_roll_die_low_branch(self):
        eff = {"steps": [{"op": "roll_die", "branches": [
            {"min": 4, "max": 6, "steps": [
                {"op": "gain", "target": "self", "clues": 1}]},
            {"min": 1, "max": 3, "steps": [
                {"op": "lose", "target": "self", "sanity": 1}]},
        ]}]}
        effects.apply_effect(self.game, eff, {"player_id": 1, "rng": FixedDieRng(2)})
        self.assertEqual(len(self.inv(1)["inventory"]["clues"]), 2)
        self.assertEqual(self.inv(1)["sanity"], 2)

    def test_roll_die_no_branches_logs(self):
        eff = {"steps": [{"op": "roll_die"}]}
        res = effects.apply_effect(self.game, eff, {"player_id": 1, "rng": FixedDieRng(6)})
        self.assertEqual(res["log"][0].die, 6)


class NewConditionTests(EffectsTestBase):
    """Новые условия: skill_at_least, no_condition, location_has_*, doom, round."""

    def _if(self, condition, then_steps):
        return {"steps": [{"op": "if", "condition": condition, "then": then_steps}]}

    def test_skill_at_least(self):
        eff = self._if({"type": "skill_at_least", "skill": "Общение", "amount": 3},
                       [{"op": "gain", "target": "self", "clues": 1}])
        effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertEqual(len(self.inv(1)["inventory"]["clues"]), 3)

    def test_skill_at_least_false(self):
        eff = self._if({"type": "skill_at_least", "skill": "Общение", "amount": 5},
                       [{"op": "gain", "target": "self", "clues": 1}])
        effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertEqual(len(self.inv(1)["inventory"]["clues"]), 2)

    def test_no_condition(self):
        eff = self._if({"type": "no_condition", "name": "Благословение"},
                       [{"op": "gain_condition", "target": "self", "code": "blessing"}])
        effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertIn("Благословение", [c["name"] for c in self.inv(1)["inventory"]["conditions"]])

    def test_location_has_clue(self):
        self.game.state["clues_on_board"] = [{"location_id": "arkham"}]
        self.game.save(update_fields=["state"])
        eff = self._if({"type": "location_has_clue"},
                       [{"op": "gain", "target": "self", "clues": 1}])
        effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertEqual(len(self.inv(1)["inventory"]["clues"]), 3)

    def test_location_has_gate(self):
        self.game.state["gates"] = [{"location_id": "arkham"}]
        self.game.save(update_fields=["state"])
        eff = self._if({"type": "location_has_gate"},
                       [{"op": "gain", "target": "self", "clues": 1}])
        effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertEqual(len(self.inv(1)["inventory"]["clues"]), 3)

    def test_monsters_in_location(self):
        self.game.state["monsters"] = [{"token_id": 1, "location_id": "arkham"}]
        self.game.save(update_fields=["state"])
        eff = self._if({"type": "monsters_in_location"},
                       [{"op": "gain", "target": "self", "clues": 1}])
        effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertEqual(len(self.inv(1)["inventory"]["clues"]), 3)

    def test_doom_at_most(self):
        eff = self._if({"type": "doom_at_most", "amount": 15},
                       [{"op": "gain", "target": "self", "clues": 1}])
        effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertEqual(len(self.inv(1)["inventory"]["clues"]), 3)

    def test_round_at_least(self):
        self.game.current_round = 3
        eff = self._if({"type": "round_at_least", "amount": 2},
                       [{"op": "gain", "target": "self", "clues": 1}])
        effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertEqual(len(self.inv(1)["inventory"]["clues"]), 3)

    def test_ctx_set(self):
        cond = {"type": "ctx_set", "field": "found"}
        self.assertFalse(
            effects.evaluate_condition(self.game, cond, {"player_id": 1}))
        self.assertTrue(effects.evaluate_condition(
            self.game, cond, {"player_id": 1, "found": "arkham"}))


class GrantActionTests(EffectsTestBase):
    """op=grant_action — заглушка (Этап 3), не падает и помечает deferred."""

    def test_grant_action_deferred(self):
        eff = {"steps": [{"op": "grant_action", "target": "other", "modifier": 1}]}
        res = effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertTrue(res["applied"])
        self.assertTrue(res["log"][0].deferred)


class HealMoveMonsterTests(EffectsTestBase):
    """op=heal_monster / op=move_monster."""

    def _add_monster(self, token_id, location, toughness=5, current_health=0):
        self.game.state["monsters"].append({
            "token_id": token_id, "name": "Гуль", "location_id": location,
            "toughness": toughness, "current_health": current_health,
            "horror": None, "damage": None, "epic": False, "abilities": [],
        })
        self.game.save(update_fields=["state"])

    def test_heal_monster_amount(self):
        self._add_monster(7, "arkham", current_health=3)
        eff = {"steps": [{"op": "heal_monster", "token_id": 7, "amount": 2}]}
        effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertEqual(self.game.state["monsters"][0]["current_health"], 1)

    def test_heal_monster_full(self):
        self._add_monster(7, "arkham", current_health=4)
        eff = {"steps": [{"op": "heal_monster", "token_id": 7, "full": True}]}
        effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertEqual(self.game.state["monsters"][0]["current_health"], 0)

    def test_heal_monster_from_ctx(self):
        self._add_monster(7, "arkham", current_health=2)
        eff = {"steps": [{"op": "heal_monster", "amount": 1}]}
        effects.apply_effect(self.game, eff, {"player_id": 1, "monster_token_id": 7})
        self.assertEqual(self.game.state["monsters"][0]["current_health"], 1)

    def test_move_monster(self):
        self._add_monster(7, "arkham")
        eff = {"steps": [{"op": "move_monster", "token_id": 7, "to_location": "london"}]}
        effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertEqual(self.game.state["monsters"][0]["location_id"], "london")

    def test_move_monster_from_ctx(self):
        self._add_monster(7, "arkham")
        eff = {"steps": [{"op": "move_monster", "to_location": "london"}]}
        effects.apply_effect(self.game, eff, {"player_id": 1, "monster_token_id": 7})
        self.assertEqual(self.game.state["monsters"][0]["location_id"], "london")


class NearestLocationTests(EffectsTestBase):
    """op=nearest_location — BFS по графу путей."""

    def test_nearest_investigator(self):
        eff = {"steps": [{"op": "nearest_location", "target_kind": "investigator",
                          "from": "arkham", "exclude": "arkham"}]}
        res = effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertEqual(res["log"][0].op, "nearest_location")

    def test_nearest_clue(self):
        self.game.state["clues_on_board"] = [{"location_id": "london"}]
        self.game.save(update_fields=["state"])
        eff = {"steps": [{"op": "nearest_location", "target_kind": "clue",
                          "from": "arkham", "store_as": "found"}]}
        res = effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertEqual(res["log"][0].target_kind, "clue")

    def test_nearest_unknown_kind_raises(self):
        eff = {"steps": [{"op": "nearest_location", "target_kind": "bogus"}]}
        with self.assertRaises(effects.EffectError):
            effects.apply_effect(self.game, eff, {"player_id": 1})


class NearestVictimTests(EffectsTestBase):
    """nearest_location: store_player_as и цель-ссылка $ctx.victim."""

    def test_store_player_as(self):
        eff = {"steps": [{
            "op": "nearest_location", "target_kind": "investigator",
            "from": "arkham", "store_player_as": "victim",
        }]}
        res = effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertEqual(res["log"][0].player_id, 1)

    def test_target_by_ctx_reference(self):
        eff = {"steps": [
            {"op": "nearest_location", "target_kind": "investigator",
             "from": "london", "store_player_as": "victim"},
            {"op": "gain_condition", "code": "curse",
             "target": "$ctx.victim"},
        ]}
        effects.apply_effect(self.game, eff, {"player_id": 1})
        names = [c.get("name") for c in self.inv(2)["inventory"]["conditions"]]
        self.assertIn("Проклятие", names)
        self.assertEqual(self.inv(1)["inventory"]["conditions"], [])


class MoveTowardTests(EffectsTestBase):
    """op=move_toward — движение по кратчайшему пути к цели."""

    def _add_monster(self, token_id, location):
        self.game.state["monsters"].append({
            "token_id": token_id, "name": "Гуль", "location_id": location,
            "toughness": 2, "current_health": 0,
            "horror": None, "damage": None, "epic": False, "abilities": [],
        })
        self.game.save(update_fields=["state"])

    def test_monster_moves_one_step_toward_player(self):
        self._add_monster(7, "rome")
        eff = {"steps": [{
            "op": "move_toward", "target_kind": "monster",
            "token_id": 7, "toward_player_id": 1, "distance": 1,
        }]}
        res = effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertEqual(
            self.game.state["monsters"][0]["location_id"], "london")
        self.assertTrue(res["log"][0].moved)

    def test_monster_moves_two_steps(self):
        self._add_monster(7, "pyramids")
        eff = {"steps": [{
            "op": "move_toward", "target_kind": "monster",
            "token_id": 7, "toward_player_id": 1, "distance": 2,
        }]}
        effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertEqual(
            self.game.state["monsters"][0]["location_id"], "london")

    def test_investigator_moves_toward_monster(self):
        self._add_monster(7, "rome")
        eff = {"steps": [{
            "op": "move_toward", "target_kind": "investigator",
            "player_id": 2, "toward_token_id": 7, "distance": 1,
        }]}
        effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertEqual(self.inv(2)["location_id"], "rome")

    def test_without_target_does_nothing(self):
        self._add_monster(7, "rome")
        eff = {"steps": [{
            "op": "move_toward", "target_kind": "monster",
            "token_id": 7, "distance": 1,
        }]}
        res = effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertFalse(res["log"][0].moved)
        self.assertEqual(
            self.game.state["monsters"][0]["location_id"], "rome")

    def test_missing_monster_raises(self):
        eff = {"steps": [{
            "op": "move_toward", "target_kind": "monster", "token_id": 99,
        }]}
        with self.assertRaises(effects.EffectError):
            effects.apply_effect(self.game, eff, {"player_id": 1})


class AmbushTests(EffectsTestBase):
    """op=ambush — монстр нападает из засады (бой без выкладывания)."""

    def _monster_card(self, external_id, name="Глубоководный"):
        return Card.objects.create(
            external_id=external_id, name=name, card_type="Монстр",
            data={"meta": {"Стойкость": "2"}}, effect={})

    def test_ambush_by_external_id(self):
        self._monster_card(3606)
        eff = {"steps": [{
            "op": "ambush", "card_external_id": 3606, "player_id": 1,
        }]}
        res = effects.apply_effect(self.game, eff, {"player_id": 1})
        pending = reactions.get_pending(self.game)
        self.assertIsNotNone(pending)
        self.assertEqual(pending.kind, "combat")
        self.assertEqual(pending.player_id, 1)
        monster = self.game.state["monsters"][0]
        self.assertEqual(monster["name"], "Глубоководный")
        self.assertTrue(monster["ambush"])
        self.assertEqual(monster["location_id"], "arkham")
        self.assertEqual(res["log"][0].op, "ambush")

    def test_ambush_without_card_draws_blind(self):
        eff = {"steps": [{"op": "ambush", "player_id": 2}]}
        effects.apply_effect(self.game, eff, {"player_id": 2})
        monster = self.game.state["monsters"][0]
        self.assertTrue(monster["ambush"])
        self.assertEqual(monster["location_id"], "london")

    def test_ambush_blind_draw_advances_deck(self):
        cards = [
            Card.objects.create(
                external_id=3610 + i, name=f"Монстр {i}",
                card_type="Монстр", data={"meta": {"Стойкость": "2"}},
                effect={})
            for i in range(2)
        ]
        self.game.state["monster_deck"] = {
            "cards": [c.id for c in cards]}
        self.game.save(update_fields=["state"])
        eff = {"steps": [{"op": "ambush", "player_id": 1}]}
        effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertEqual(self.game.state["monster_deck"]["cards"], [cards[1].id])
        self.assertEqual(
            self.game.state["monsters"][0]["card_id"], cards[0].id)

    def test_ambush_queued_after_existing_pending(self):
        first = reactions.build_combat_pending(
            self.game, player_id=1, monster_token_id=99)
        eff = {"steps": [{
            "op": "ambush", "card_external_id": 3606, "player_id": 1,
        }]}
        res = effects.apply_effect(self.game, eff, {"player_id": 1})
        # Вторая засада не теряется — встаёт в очередь за первой
        self.assertEqual(len(self.game.state["monsters"]), 1)
        queue = reactions.get_pending_queue(self.game)
        self.assertEqual([p.id for p in queue],
                         [first.id, res["log"][0].pending_id])
        self.assertEqual(queue[0].kind, "combat")
        self.assertEqual(queue[1].kind, "combat")

    def test_two_ambushes_queued(self):
        self._monster_card(3606)
        self._monster_card(3607)
        eff = {"steps": [
            {"op": "ambush", "card_external_id": 3606, "player_id": 1},
            {"op": "ambush", "card_external_id": 3607, "player_id": 1},
        ]}
        effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertEqual(len(self.game.state["monsters"]), 2)
        queue = reactions.get_pending_queue(self.game)
        self.assertEqual(len(queue), 2)
        self.assertEqual(
            len({p.monster_token_id for p in queue}), 2)

    def test_ambush_stores_outcome_steps(self):
        self._monster_card(3606)
        eff = {"steps": [{
            "op": "ambush", "card_external_id": 3606, "player_id": 1,
            "victory_steps": [
                {"op": "take_clue", "target": "self"}],
            "otherwise_steps": [
                {"op": "gain_condition", "target": "self", "code": "curse"}],
        }]}
        effects.apply_effect(
            self.game, eff, {"player_id": 1, "location": "arkham"})
        pending = reactions.get_pending(self.game)
        self.assertEqual(
            pending.victory_steps,
            [{"op": "take_clue", "target": "self", "location": None}])
        self.assertEqual(len(pending.otherwise_steps), 1)
        self.assertEqual(pending.location, "arkham")


class ChooseLocationTests(EffectsTestBase):
    """op=choose_location — выбор локации игроком (pending kind=location)."""

    def test_sets_location_pending(self):
        eff = {"steps": [{
            "op": "choose_location", "from": "arkham",
            "steps": [{"op": "gain", "target": "self", "clues": 1}],
        }]}
        res = effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertTrue(res["log"][0].pending)
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "location")
        self.assertIn("london", pending.options)
        self.assertEqual(pending.player_id, 1)

    def test_explicit_locations(self):
        eff = {"steps": [{
            "op": "choose_location", "locations": ["arkham", "london"],
        }]}
        effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertEqual(
            reactions.get_pending(self.game).options, ["arkham", "london"])

    def test_player_falls_back_when_ctx_is_not_investigator(self):
        # Расплата: ctx.player_id=0 → выбирает первый сыщик партии
        eff = {"steps": [{"op": "choose_location", "from": "arkham"}]}
        effects.apply_effect(self.game, eff, {"player_id": 0})
        self.assertEqual(reactions.get_pending(self.game).player_id, 1)

    def test_ctx_refs_bound_in_steps(self):
        eff = {"steps": [{
            "op": "choose_location", "from": "london",
            "steps": [{"op": "move", "target": "$ctx.victim",
                       "to_location": "$choice.location"}],
        }]}
        effects.apply_effect(self.game, eff, {"player_id": 1, "victim": 2})
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.steps[0]["target"], 2)
        self.assertEqual(
            pending.steps[0]["to_location"], "$choice.location")

    def test_queued_after_existing_pending(self):
        existing = reactions.build_combat_pending(
            self.game, player_id=1, monster_token_id=99)
        eff = {"steps": [{"op": "choose_location", "from": "arkham"}]}
        res = effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertTrue(res["log"][0].pending)
        queue = reactions.get_pending_queue(self.game)
        self.assertEqual([p.id for p in queue],
                         [existing.id, res["log"][0].pending_id])

    def test_no_options_skipped(self):
        eff = {"steps": [{"op": "choose_location", "from": "nowhere"}]}
        res = effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertIsNone(reactions.get_pending(self.game))
        self.assertIsNotNone(res["log"][0].skipped)

    def test_single_option_applies_immediately(self):
        eff = {"steps": [
            {"op": "choose_location", "locations": ["london"],
             "steps": [{"op": "move", "target": "self",
                        "to_location": "$choice.location"}]},
        ]}
        res = effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertIsNone(reactions.get_pending(self.game))
        self.assertEqual(self.inv(1)["location_id"], "london")
        self.assertEqual(res["log"][0].chosen, "london")
        self.assertTrue(res["log"][0].log)

    def test_locations_from_ctx_reference(self):
        eff = {"steps": [
            {"op": "choose_location", "locations": "$ctx.opts"},
        ]}
        effects.apply_effect(
            self.game, eff,
            {"player_id": 1, "opts": ["arkham", "london"]})
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.options, ["arkham", "london"])


class RollDieBoundTests(EffectsTestBase):
    """op=roll_die с вычисляемыми границами half_investigators/investigators."""

    def test_roll_die_half_bound(self):
        eff = {"steps": [{"op": "roll_die", "branches": [
            {"min": 1, "max": "half_investigators",
             "steps": [{"op": "gain", "target": "self", "clues": 1}]},
        ]}]}
        rng = random.Random()
        rng.randint = lambda a, b: 1
        effects.apply_effect(self.game, eff, {"player_id": 1, "rng": rng})
        self.assertEqual(len(self.inv(1)["inventory"]["clues"]), 3)

    def test_roll_die_half_bound_miss(self):
        eff = {"steps": [{"op": "roll_die", "branches": [
            {"min": 1, "max": "half_investigators",
             "steps": [{"op": "gain", "target": "self", "clues": 1}]},
        ]}]}
        rng = random.Random()
        rng.randint = lambda a, b: 2
        effects.apply_effect(self.game, eff, {"player_id": 1, "rng": rng})
        self.assertEqual(len(self.inv(1)["inventory"]["clues"]), 2)


class ParseToughnessTests(TestCase):
    """state.parse_toughness / half_investigators."""

    def _game(self, n):
        host = User.objects.create_user(email=f"t{n}@test.ru", password="x")
        g = Game.objects.create(code=f"T{n:03d}", host=host, max_players=8)
        g.state = {"investigators": {str(i): {} for i in range(n)}}
        return g

    def test_plain_number(self):
        from apps.game.engine.state import parse_toughness
        self.assertEqual(parse_toughness("5", self._game(3)), 5)

    def test_half_investigators_plus(self):
        from apps.game.engine.state import parse_toughness
        self.assertEqual(parse_toughness("½ + 2", self._game(3)), 4)
        self.assertEqual(parse_toughness("½ + 2", self._game(4)), 4)
        self.assertEqual(parse_toughness("½ + 3", self._game(5)), 6)

    def test_investigators_plus(self):
        from apps.game.engine.state import parse_toughness
        self.assertEqual(parse_toughness("[число сыщиков] + 2", self._game(3)), 5)

    def test_star_footnote(self):
        from apps.game.engine.state import parse_toughness
        self.assertEqual(parse_toughness("3*", self._game(3)), 3)

    def test_half_investigators(self):
        from apps.game.engine.state import half_investigators
        self.assertEqual(half_investigators(self._game(1)), 1)
        self.assertEqual(half_investigators(self._game(2)), 1)
        self.assertEqual(half_investigators(self._game(3)), 2)
        self.assertEqual(half_investigators(self._game(4)), 2)
        self.assertEqual(half_investigators(self._game(5)), 3)


class EffectTriggerEnumTests(TestCase):
    """Единый энум триггеров (triggers.EffectTrigger)."""

    def test_enum_matches_triggers_tuple(self):
        self.assertEqual(tuple(t.value for t in EffectTrigger), effects.TRIGGERS)

    def test_values_unique_and_comparable_with_str(self):
        values = [t.value for t in EffectTrigger]
        self.assertEqual(len(values), len(set(values)))
        self.assertEqual(EffectTrigger.ON_REST, "on_rest")
        self.assertIn(EffectTrigger.ON_REST, effects.TRIGGERS)

    def test_enum_trigger_passes_validation(self):
        eff = {"trigger": EffectTrigger.ON_REST,
               "steps": [{"op": "restore", "target": "self", "health": 1}]}
        self.assertEqual(effects.validate_effect(eff), [])

    def test_on_event_is_valid_trigger(self):
        # on_event описан в docs/effects.md (реакции) — должен проходить валидацию
        eff = {"trigger": EffectTrigger.ON_EVENT, "event": "health_lost",
               "steps": [{"op": "prevent_loss", "amount": 1}]}
        self.assertEqual(effects.validate_effect(eff), [])

    def test_unknown_trigger_still_invalid(self):
        eff = {"trigger": "on_whatever", "steps": []}
        errors = effects.validate_effect(eff)
        self.assertTrue(any("триггер" in e for e in errors))


class EffectContextTests(EffectsTestBase):
    """Контекст эффектов: модель EffectContext вместо dict[str, Any]."""

    def test_from_any_defaults(self):
        ctx = effects.EffectContext.from_any(None)
        self.assertIsNone(ctx.player_id)
        self.assertEqual(ctx.location, "")
        self.assertEqual(ctx.prevented, 0)

    def test_from_any_validates_dict(self):
        ctx = effects.EffectContext.from_any(
            {"player_id": "7", "location": None, "zone": "city"}
        )
        self.assertEqual(ctx.player_id, 7)
        self.assertEqual(ctx.location, "")
        self.assertEqual(ctx.zone, "city")

    def test_from_any_model_returns_copy(self):
        original = effects.EffectContext(player_id=1)
        copy = effects.EffectContext.from_any(original)
        self.assertIsNot(original, copy)
        copy.prevented = 5
        self.assertEqual(original.prevented, 0)

    def test_extra_keys_are_kept(self):
        # nearest_location кладёт результат в произвольный ключ store_as
        ctx = effects.EffectContext.from_any(
            {"nearest_location": "london", "die": 4}
        )
        self.assertEqual(ctx.nearest_location, "london")
        self.assertEqual(ctx.die, 4)

    def test_resolve_ctx_from_model(self):
        ctx = effects.EffectContext.from_any(
            {"player_id": 1, "nearest_location": "rome"}
        )
        self.assertEqual(effects._resolve("$ctx.player_id", ctx), 1)
        self.assertEqual(effects._resolve("$ctx.nearest_location", ctx), "rome")
        self.assertIsNone(effects._resolve("$ctx.unknown", ctx))

    def test_apply_effect_with_model(self):
        eff = {"steps": [{"op": "gain", "target": "self", "clues": 1}]}
        res = effects.apply_effect(
            self.game, eff, effects.EffectContext(player_id=1)
        )
        self.assertTrue(res["applied"])
        self.assertEqual(len(self.inv(1)["inventory"]["clues"]), 3)

    def test_apply_effect_does_not_mutate_caller_model(self):
        eff = {"steps": [{"op": "prevent_loss", "amount": 2}]}
        ctx = effects.EffectContext(player_id=1)
        effects.apply_effect(self.game, eff, ctx)
        self.assertEqual(ctx.prevented, 0)

    def test_apply_effect_does_not_mutate_caller_dict(self):
        eff = {"steps": [{"op": "prevent_loss", "amount": 2}]}
        ctx = {"player_id": 1, "prevented": 0}
        effects.apply_effect(self.game, eff, ctx)
        self.assertEqual(ctx["prevented"], 0)
        self.assertNotIn("successes", ctx)


class EnumValidationTests(TestCase):
    """Навыки/коды состояний в DSL — enum: опечатка ловится валидацией."""

    def test_skill_accepted_as_string(self):
        step = effect_models.parse_step(
            {"op": "check", "skill": "Внимание"})
        # use_enum_values — в модели остаётся обычная строка
        self.assertEqual(step.skill, "Внимание")
        self.assertIsInstance(step.skill, str)

    def test_skill_typo_rejected(self):
        # «Вниманее» — намеренная опечатка (нет такого навыка), не «Внимание»
        with self.assertRaises(ValidationError):
            effect_models.parse_step({"op": "check", "skill": "Вниманее"})

    def test_validate_effect_reports_skill_typo(self):
        errors = effects.validate_effect(
            {"steps": [{"op": "check", "skill": "Вниманее"}]})
        self.assertTrue(errors)

    def test_condition_code_typo_rejected(self):
        with self.assertRaises(ValidationError):
            effect_models.parse_step(
                {"op": "gain_condition", "code": "cursse"})
        step = effect_models.parse_step(
            {"op": "gain_condition", "code": "curse"})
        self.assertEqual(step.code, "curse")

    def test_monster_check_skill_is_enum(self):
        check = MonsterCheck(skill="Воля", amount=2)
        self.assertEqual(check.skill, "Воля")
        with self.assertRaises(ValidationError):
            # заведомо несуществующий навык — должен отклоняться
            MonsterCheck(skill="Неведомый навык")

    def test_item_subtype_is_enum(self):
        step = effect_models.parse_step(
            {"op": "gain_item", "item_type": "asset", "subtype": "Союзник"})
        self.assertEqual(step.subtype, "Союзник")
        self.assertIsInstance(step.subtype, str)
        # Опечатка и неверный регистр — ошибка валидации
        with self.assertRaises(ValidationError):
            effect_models.parse_step(
                {"op": "gain_item", "item_type": "asset",
                 "subtype": "Союзникк"})
        with self.assertRaises(ValidationError):
            effect_models.parse_step(
                {"op": "gain_item", "item_type": "asset",
                 "subtype": "союзник"})

    def test_spell_kind_is_enum(self):
        step = effect_models.parse_step(
            {"op": "gain_item", "item_type": "spell",
             "spell_kind": "Ореол"})
        self.assertEqual(step.spell_kind, "Ореол")
        with self.assertRaises(ValidationError):
            effect_models.parse_step(
                {"op": "gain_item", "item_type": "spell",
                 "spell_kind": "Аура"})

    def test_condition_category_is_enum(self):
        step = effect_models.parse_step(
            {"op": "gain_condition", "subtype": "Дар"})
        self.assertEqual(step.subtype, "Дар")
        discard = effect_models.parse_step(
            {"op": "discard_condition", "subtype": "Соглашение"})
        self.assertEqual(discard.subtype, "Соглашение")
        with self.assertRaises(ValidationError):
            effect_models.parse_step(
                {"op": "gain_condition", "subtype": "Дары"})
        with self.assertRaises(ValidationError):
            effect_models.parse_step(
                {"op": "discard_condition", "subtype": "соглашение"})

    def test_from_reserve_only_for_asset(self):
        good = {"steps": [{
            "op": "gain_item", "item_type": "asset", "from_reserve": True,
        }]}
        self.assertEqual(effects.validate_effect(good), [])
        for item_type in ("artifact", "spell", "unique", "condition"):
            bad = {"steps": [{
                "op": "gain_item", "item_type": item_type,
                "from_reserve": True,
            }]}
            self.assertTrue(
                effects.validate_effect(bad), item_type)
        good = {
            "steps": [{
                "op": "optional",
                "cost": {"item_type": "asset", "subtype": "Союзник"},
                "steps": [],
            }]
        }
        self.assertEqual(effects.validate_effect(good), [])
        bad = {
            "steps": [{
                "op": "optional",
                "cost": {"item_type": "asset", "subtype": "Соратник"},
                "steps": [],
            }]
        }
        self.assertTrue(effects.validate_effect(bad))


class ContactMarkupTests(EffectsTestBase):
    """Разметка контактов (core.json): зоны, проверки, засада, optional."""

    def _rng(self, value):
        rng = random.Random()
        rng.randint = lambda a, b: value
        return rng

    def _load(self, ext_id):
        import io as _io
        import json as _json
        data = _json.load(
            _io.open("data/effects/core.json", encoding="utf-8"))
        return data[str(ext_id)]

    def _card(self, ext_id, name, card_type="Монстр", toughness="2"):
        card = Card.objects.create(
            external_id=ext_id, name=name, card_type=card_type,
            data={"meta": {"Стойкость": toughness}}, effect={})
        # Явный gain_item ищет карту в колоде/сбросе/резерве — кладём её
        # в соответствующую колоду (как в реальной партии).
        deck_attrs = {
            "Артефакт": "artifact_deck",
            "Заклинание": "spell_deck",
            "Актив": "asset_deck",
            "Уникальный актив": "unique_deck",
        }
        attr = deck_attrs.get(card_type)
        if attr:
            deck = self.game.state.setdefault(
                attr, {"cards": [], "discard": []})
            deck.setdefault("cards", []).append(card.id)
            deck.setdefault("discard", [])
            self.game.save(update_fields=["state"])
        return card

    def _place_clue(self, location="arkham"):
        self.game.state["clues_on_board"].append({"location_id": location})
        self.game.save(update_fields=["state"])

    def _set_world(self):
        """Мини-карта мира для «ближайшего моря/глуши» в тестах."""
        self.game.state["world"] = {
            "arkham": {"id": "arkham", "name": "Аркхэм", "type": "city"},
            "london": {"id": "london", "name": "Лондон", "type": "city"},
            "space-8": {"id": "space-8", "name": "Клетка 8", "type": "sea"},
            "space-9": {"id": "space-9", "name": "Клетка 9", "type": "wild"},
        }
        self.game.save(update_fields=["state"])

    def _add_condition_card(self, ext_id, name, code):
        """Кладёт карту состояния в колоду (если нет в стандартном наборе)."""
        card = Card.objects.create(
            external_id=ext_id, name=name, card_type="Состояние",
            data={"meta": {"code": code}}, effect={})
        self.game.state["condition_deck"]["cards"].append(card.id)
        self.game.save(update_fields=["state"])
        return card

    def _run(self, ext_id, zone, rng_value=6, location="arkham",
             choice=None):
        eff = self._load(ext_id)
        res = effects.apply_effect(
            self.game, eff,
            {"player_id": 1, "zone": zone, "location": location,
             "choice": choice or {}, "rng": self._rng(rng_value)})
        decline_check_reroll(self.game)
        return res

    def _add_spell(self, ext_id=7010, name="Туманы Релеха"):
        card = Card.objects.create(
            external_id=ext_id, name=name, card_type="Заклинание", effect={})
        self.inv(1)["inventory"]["spells"].append(
            {"card_id": card.id, "name": name, "side": 0})
        self.game.save(update_fields=["state"])
        return card

    def _add_monster(self, token_id, location):
        self.game.state["monsters"].append({
            "token_id": token_id, "name": "Гуль", "location_id": location,
            "toughness": 5, "current_health": 0,
            "horror": None, "damage": None, "epic": False, "abilities": [],
        })
        self.game.save(update_fields=["state"])

    def test_2019_sea_success_gains_artifact(self):
        artifact = self._card(513, "Причудливая статуя", "Артефакт")
        self.inv(1)["sanity"] = 5
        self._run(2019, "Море", rng_value=6)
        artifacts = self.inv(1)["inventory"]["artifacts"]
        self.assertEqual(artifacts[0]["card_id"], artifact.id)
        self.assertEqual(artifacts[0]["name"], "Причудливая статуя")

    def test_2019_sea_fail_loses_sanity_and_ambushes(self):
        deep_one = self._card(3606, "Глубоководный")
        self.inv(1)["sanity"] = 5
        self._run(2019, "Море", rng_value=1)
        self.assertEqual(self.inv(1)["sanity"], 2)
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "combat")
        monster = self.game.state["monsters"][0]
        self.assertEqual(monster["name"], "Глубоководный")
        self.assertEqual(monster["card_id"], deep_one.id)

    def test_2032_wild_fail_ambushes_named_monster(self):
        self._card(3610, "Козлиное отродье")
        self._run(2032, "Глушь", rng_value=1)
        monster = self.game.state["monsters"][0]
        self.assertEqual(monster["name"], "Козлиное отродье")
        self.assertEqual(reactions.get_pending(self.game).kind, "combat")

    def test_2032_city_optional_gives_pact_clue_artifact(self):
        artifact = self._card(510, "Меч святого Иеронима", "Артефакт")
        self._place_clue("arkham")
        self._run(2032, "Город")
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "optional")
        reactions.resolve(self.game, 1, pending.id, apply=True)
        names = [c["name"] for c in self.inv(1)["inventory"]["conditions"]]
        self.assertIn("Тёмная сделка", names)
        # «эту улику» взяли с поля, а не из банка
        self.assertEqual(self.game.state["clues_on_board"], [])
        self.assertEqual(len(self.inv(1)["inventory"]["clues"]), 3)
        artifacts = self.inv(1)["inventory"]["artifacts"]
        self.assertEqual(artifacts[0]["card_id"], artifact.id)

    def test_2019_city_success_takes_clue_and_one_more(self):
        self._place_clue("arkham")
        self._run(2019, "Город", rng_value=6)
        self.assertEqual(self.game.state["clues_on_board"], [])
        # 2 имевшихся + взятая с поля + «ещё 1 улика»
        self.assertEqual(len(self.inv(1)["inventory"]["clues"]), 4)

    def test_core_markup_all_valid(self):
        import io as _io
        import json as _json
        data = _json.load(
            _io.open("data/effects/core.json", encoding="utf-8"))
        bad = {k: effects.validate_effect(v) for k, v in data.items()}
        self.assertEqual({k: v for k, v in bad.items() if v}, {})

    def test_2020_wild_fail_moves_clue_to_nearest_sea(self):
        self._set_world()
        self._place_clue("arkham")
        self._run(2020, "Глушь", rng_value=1)
        self.assertEqual(
            self.game.state["clues_on_board"],
            [{"location_id": "space-8", "token_location_id": ""}])
        self.assertIsNone(reactions.get_pending(self.game))

    def test_2029_sea_fail_moves_clue_to_nearest_wild(self):
        self._set_world()
        self._place_clue("arkham")
        self._run(2029, "Море", rng_value=1)
        self.assertEqual(
            self.game.state["clues_on_board"],
            [{"location_id": "space-9", "token_location_id": ""}])

    def test_2029_wild_fail_ambushes_dark_young(self):
        self._card(3605, "Тёмная молодь")
        self._run(2029, "Глушь", rng_value=1)
        monster = self.game.state["monsters"][0]
        self.assertEqual(monster["name"], "Тёмная молодь")
        self.assertEqual(reactions.get_pending(self.game).kind, "combat")

    def test_2020_city_success_takes_clue(self):
        self._place_clue("arkham")
        self._run(2020, "Город", rng_value=6)
        self.assertEqual(self.game.state["clues_on_board"], [])
        self.assertEqual(len(self.inv(1)["inventory"]["clues"]), 3)

    def test_2021_sea_fail_ambush_doom_on_victory(self):
        self._card(3620, "Звёздное отродье")
        self._run(2021, "Море", rng_value=1)
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "combat")
        before = self.game.state["doom"]
        combat.apply_combat_aftermath(
            self.game, pending, monster_defeated=True)
        self.assertEqual(self.game.state["doom"], before - 1)

    def test_2023_city_otherwise_amnesia_and_clue_move(self):
        self._set_world()
        self._place_clue("arkham")
        self._add_condition_card(870, "Амнезия", "amnesia")
        self._card(3601, "Культист")
        self._run(2023, "Город", rng_value=6)
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "combat")
        res = combat.apply_combat_aftermath(
            self.game, pending, monster_defeated=False)
        self.assertTrue(res.applied)
        names = [c["name"] for c in self.inv(1)["inventory"]["conditions"]]
        self.assertIn("Амнезия", names)
        self.assertEqual(
            self.game.state["clues_on_board"],
            [{"location_id": "space-8", "token_location_id": ""}])

    def test_2024_sea_victory_gives_ruby(self):
        artifact = self._card(505, "Рубин Р’льеха", "Артефакт")
        self._card(3606, "Глубоководный")
        self._run(2024, "Море", rng_value=6)
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "combat")
        res = combat.apply_combat_aftermath(
            self.game, pending, monster_defeated=True)
        self.assertTrue(res.applied)
        artifacts = self.inv(1)["inventory"]["artifacts"]
        self.assertEqual(artifacts[0]["card_id"], artifact.id)

    def test_2009_city_optional_spell_for_artifact(self):
        artifact = self._card(504, "Серебряный ключ", "Артефакт")
        spell = self._add_spell()
        self._place_clue("arkham")
        self._run(2009, "Город", rng_value=6)
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "optional")
        reactions.resolve(
            self.game, 1, pending.id, apply=True,
            choice={"card_id": spell.id})
        self.assertEqual(self.inv(1)["inventory"]["spells"], [])
        artifacts = self.inv(1)["inventory"]["artifacts"]
        self.assertEqual(artifacts[0]["card_id"], artifact.id)

    def test_2009_sea_fail_without_spell_discards_clue(self):
        self._place_clue("arkham")
        self._run(2009, "Море", rng_value=1)
        self.assertEqual(self.game.state["clues_on_board"], [])
        self.assertIsNone(reactions.get_pending(self.game))

    def test_2017_sea_decline_discards_clue_and_ambushes(self):
        self._card(3620, "Звёздное отродье")
        self._place_clue("arkham")
        self._run(2017, "Море")
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "optional")
        reactions.resolve(self.game, 1, pending.id, apply=False)
        self.assertEqual(self.game.state["clues_on_board"], [])
        combat_pending = reactions.get_pending(self.game)
        self.assertEqual(combat_pending.kind, "combat")

    def test_2015_sea_spell_closes_gate(self):
        spell = self._add_spell(7011)
        self.game.state.setdefault("gates", []).append(
            {"location_id": "london", "symbol": "синий"})
        self.game.save(update_fields=["state"])
        self._place_clue("arkham")
        self._run(2015, "Море", rng_value=6)
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "optional")
        reactions.resolve(
            self.game, 1, pending.id, apply=True,
            choice={"card_id": spell.id, "gate_location": "london"})
        self.assertEqual(self.game.state["gates"], [])
        self.assertEqual(self.inv(1)["inventory"]["spells"], [])

    def test_2025_city_removes_chosen_monster(self):
        self._add_monster(7, "arkham")
        self._place_clue("arkham")
        self._run(
            2025, "Город", rng_value=6,
            choice={"monster_token_id": 7})
        self.assertEqual(self.game.state["monsters"], [])


class MonsterAbilitiesTests(EffectsTestBase):
    """Способности монстров по исходу проверок ужаса/ущерба."""

    def _load(self, ext_id):
        import io as _io
        import json as _json
        data = _json.load(
            _io.open("data/effects/core.json", encoding="utf-8"))
        return data[str(ext_id)]

    def _monster_card(self, ext_id, name):
        return Card.objects.create(
            external_id=ext_id, name=name, card_type="Монстр",
            data={"meta": {"Стойкость": "5"}}, effect=self._load(ext_id))

    def _effect_card(self, ext_id, name, effect):
        return Card.objects.create(
            external_id=ext_id, name=name, card_type="Монстр",
            data={"meta": {}}, effect=effect)

    def _add_monster(self, token_id, card, *, horror=None, damage=None,
                     toughness=5, current_health=0):
        self.game.state["monsters"].append({
            "token_id": token_id, "card_id": card.id, "name": card.name,
            "location_id": "arkham", "toughness": toughness,
            "current_health": current_health, "horror": horror,
            "damage": damage, "epic": False, "abilities": [],
        })
        self.game.save(update_fields=["state"])

    def _rng(self, value):
        rng = random.Random()
        rng.randint = lambda a, b: value
        return rng

    def test_horror_fail_gains_curse(self):
        card = self._monster_card(3625, "Ведьма")
        self._add_monster(
            7, card,
            horror={"skill": "Воля", "modifier": 0, "amount": 1})
        finish_combat(self.game, 1, 7, rng=self._rng(1))
        names = [c["name"] for c in self.inv(1)["inventory"]["conditions"]]
        self.assertIn("Проклятие", names)

    def test_horror_fail_loses_health(self):
        card = self._monster_card(3627, "Колдун")
        self._add_monster(
            7, card,
            horror={"skill": "Воля", "modifier": 0, "amount": 1})
        finish_combat(self.game, 1, 7, rng=self._rng(1))
        self.assertEqual(self.inv(1)["health"], 2)

    def test_horror_fail_skips_damage(self):
        card = self._monster_card(3902, "Прядильщик Сетей")
        self._add_monster(
            7, card,
            horror={"skill": "Воля", "modifier": 0, "amount": 1},
            damage={"skill": "Сила", "modifier": 0, "amount": 9})
        res = finish_combat(self.game, 1, 7, rng=self._rng(1))
        self.assertTrue(res.skipped_damage)
        self.assertIsNone(res.damage)
        self.assertEqual(self.inv(1)["health"], 3)

    def test_health_lost_heals_vampire(self):
        card = self._monster_card(3628, "Вампир")
        self._add_monster(
            7, card, current_health=3,
            damage={"skill": "Сила", "modifier": 0, "amount": 2})
        finish_combat(self.game, 1, 7, rng=self._rng(1))
        self.assertEqual(self.inv(1)["health"], 1)
        self.assertEqual(
            self.game.state["monsters"][0]["current_health"], 1)

    def test_health_lost_discards_ally(self):
        card = self._monster_card(3904, "Орда зомби")
        asset = Card.objects.create(
            external_id=99010, name="Союзник", card_type="Актив", effect={})
        self.inv(1)["inventory"]["assets"].append(
            {"card_id": asset.id, "name": "Союзник", "side": 0})
        self.game.save(update_fields=["state"])
        self._add_monster(
            7, card,
            damage={"skill": "Сила", "modifier": 0, "amount": 2})
        finish_combat(self.game, 1, 7, rng=self._rng(1))
        self.assertEqual(self.inv(1)["inventory"]["assets"], [])

    def test_horror_success_can_defeat_monster(self):
        card = self._effect_card(
            99100, "Тест-успех",
            {"back": {"trigger": "on_horror_success", "steps": [
                {"op": "remove_monster",
                 "token_id": "$ctx.monster_token_id"}]}})
        self._add_monster(
            7, card,
            horror={"skill": "Воля", "modifier": 0, "amount": 1},
            damage={"skill": "Сила", "modifier": 0, "amount": 9})
        res = finish_combat(self.game, 1, 7, rng=self._rng(6))
        self.assertTrue(res.monster_defeated)
        self.assertIsNone(res.damage)
        self.assertEqual(self.game.state["monsters"], [])

    def test_damage_fail_can_prevent_loss(self):
        card = self._effect_card(
            99101, "Тест-щит",
            {"back": {"trigger": "on_damage_fail", "steps": [
                {"op": "prevent_loss", "amount": 99}]}})
        self._add_monster(
            7, card,
            damage={"skill": "Сила", "modifier": 0, "amount": 9})
        res = finish_combat(self.game, 1, 7, rng=self._rng(1))
        self.assertEqual(self.inv(1)["health"], 3)
        self.assertEqual(res.damage.health_lost, 0)


class ReckoningStepTests(EffectsTestBase):
    """op=reckoning — Расплата по требованию карты."""

    def test_reckoning_times(self):
        eff = {"steps": [{"op": "reckoning", "times": 2}]}
        res = effects.apply_effect(self.game, eff, {"player_id": 1})
        log = res["log"][0]
        self.assertEqual(log.times, 2)
        self.assertIsInstance(log.log, list)

    def test_reckoning_times_from_ctx(self):
        eff = {"steps": [
            {"op": "count", "what": "investigators"},
            {"op": "reckoning", "times": "$ctx.count"},
        ]}
        res = effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertEqual(res["log"][1].times, 2)


class DiscardGatesTests(EffectsTestBase):
    """op=discard_gates — снятие врат в сброс врат."""

    def _setup_gates(self):
        self.game.state["gate_deck"] = {"cards": [], "discard": []}
        self.game.state["gates"] = [
            {"location_id": "arkham", "symbol": "синий",
             "token_location_id": "arkham"},
            {"location_id": "london", "symbol": "красный",
             "token_location_id": "london"},
        ]
        self.game.save(update_fields=["state"])

    def test_discard_by_symbol_returns_token(self):
        self._setup_gates()
        eff = {"steps": [{"op": "discard_gates", "symbol": "синий"}]}
        res = effects.apply_effect(self.game, eff, {"player_id": 1})
        log = res["log"][0]
        self.assertEqual(log.locations, ["arkham"])
        self.assertEqual(
            [g["location_id"] for g in self.game.state["gates"]],
            ["london"])
        discard = self.game.state["gate_deck"]["discard"]
        self.assertEqual(
            [t["location_id"] for t in discard], ["arkham"])

    def test_discard_all_gates(self):
        self._setup_gates()
        eff = {"steps": [{"op": "discard_gates"}]}
        res = effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertEqual(res["log"][0].count, 2)
        self.assertEqual(self.game.state["gates"], [])


class DiscardDefeatedTests(EffectsTestBase):
    """op=discard_defeated — имущество побеждённых сыщиков в сброс."""

    def _defeat_with_inventory(self):
        asset = Card.objects.create(
            external_id=99150, name="Револьвер", card_type="Актив",
            effect={})
        inv2 = self.inv(2)
        inv2["defeated"] = True
        inv2["inventory"]["assets"].append(
            {"card_id": asset.id, "name": "Револьвер", "side": 0})
        inv2["inventory"]["tickets"].append({"transport": "train"})
        self.game.save(update_fields=["state"])
        return asset

    def test_discards_inventory_and_keeps_investigator(self):
        asset = self._defeat_with_inventory()
        eff = {"steps": [{"op": "discard_defeated"}]}
        res = effects.apply_effect(self.game, eff, {"player_id": 1})
        log = res["log"][0]
        self.assertEqual(log.player_ids, [2])
        self.assertEqual(log.cards, 1)
        self.assertEqual(self.inv(2)["inventory"]["assets"], [])
        self.assertEqual(self.inv(2)["inventory"]["tickets"], [])
        self.assertIn("2", self.game.state["investigators"])
        self.assertIn(asset.id, self.game.state["asset_deck"]["discard"])

    def test_remove_defeated_investigators(self):
        self._defeat_with_inventory()
        eff = {"steps": [{"op": "discard_defeated", "remove": True}]}
        res = effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertEqual(res["log"][0].removed, [2])
        self.assertNotIn("2", self.game.state["investigators"])
        self.assertIn("1", self.game.state["investigators"])


class DiscardTicketsTests(EffectsTestBase):
    """op=discard_tickets — убрать билеты у сыщиков."""

    def test_discard_transport_all_investigators(self):
        self.inv(1)["inventory"]["tickets"] = [
            {"transport": "train"}, {"transport": "ship"}]
        self.inv(2)["inventory"]["tickets"] = [{"transport": "train"}]
        self.game.save(update_fields=["state"])
        eff = {"steps": [{"op": "discard_tickets", "transport": "train"}]}
        res = effects.apply_effect(self.game, eff, {"player_id": 1})
        log = res["log"][0]
        self.assertEqual(log.count, 2)
        self.assertEqual(
            [t["transport"] for t in self.inv(1)["inventory"]["tickets"]],
            ["ship"])
        self.assertEqual(self.inv(2)["inventory"]["tickets"], [])

    def test_discard_only_target_self(self):
        self.inv(1)["inventory"]["tickets"] = [{"transport": "train"}]
        self.inv(2)["inventory"]["tickets"] = [{"transport": "train"}]
        self.game.save(update_fields=["state"])
        eff = {"steps": [{"op": "discard_tickets", "target": "self"}]}
        res = effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertEqual(res["log"][0].player_ids, [1])
        self.assertEqual(self.inv(1)["inventory"]["tickets"], [])
        self.assertEqual(len(self.inv(2)["inventory"]["tickets"]), 1)


class RemoveEncounterCardsTests(EffectsTestBase):
    """op=remove_encounter_cards — изъятие карт локации из колоды."""

    def _make_cards(self):
        london = Card.objects.create(
            external_id=99160, name="Лондон #1",
            card_type="Экспедиционный контакт",
            data={"sides": [{"side": 0, "title": "Лондон"}]})
        paris = Card.objects.create(
            external_id=99161, name="Париж #1",
            card_type="Экспедиционный контакт",
            data={"sides": [{"side": 0, "title": "Париж"}]})
        london2 = Card.objects.create(
            external_id=99162, name="Лондон #2",
            card_type="Экспедиционный контакт",
            data={"sides": [{"side": 0, "title": "Лондон"}]})
        self.game.state["expedition"] = {"location_id": "london"}
        world = dict(self.game.state.get("world") or {})
        world["london"] = {
            "id": "london", "name": "Лондон", "type": "city"}
        self.game.state["world"] = world
        self.game.state["encounter_decks"] = {
            "expedition": {
                "cards": [london.id, paris.id, london2.id],
                "discard": [london2.id],
            },
        }
        self.game.save(update_fields=["state"])
        return london, london2, paris

    def test_removes_location_cards_and_shuffles(self):
        london, london2, paris = self._make_cards()
        eff = {"steps": [{"op": "remove_encounter_cards"}]}
        res = effects.apply_effect(self.game, eff, {"player_id": 1})
        log = res["log"][0]
        self.assertEqual(log.location, "london")
        self.assertEqual(
            sorted(log.card_ids), sorted([london.id, london2.id]))
        deck = self.game.state["encounter_decks"]["expedition"]
        self.assertEqual(deck["cards"], [paris.id])
        self.assertEqual(deck["discard"], [])

    def test_shuffle_false_keeps_order(self):
        london, _, paris = self._make_cards()
        extra = Card.objects.create(
            external_id=99163, name="Каир #1",
            card_type="Экспедиционный контакт",
            data={"sides": [{"side": 0, "title": "Каир"}]})
        self.game.state["encounter_decks"]["expedition"]["cards"] = [
            london.id, paris.id, extra.id]
        self.game.state["encounter_decks"]["expedition"]["discard"] = []
        self.game.save(update_fields=["state"])
        eff = {"steps": [
            {"op": "remove_encounter_cards", "shuffle": False}]}
        effects.apply_effect(self.game, eff, {"player_id": 1})
        deck = self.game.state["encounter_decks"]["expedition"]
        self.assertEqual(deck["cards"], [paris.id, extra.id])


class CountDynamicTests(EffectsTestBase):
    """op=count — подсчёт объектов и динамические количества разметки."""

    def test_count_gates_then_lose_sanity(self):
        self.game.state["gates"] = [
            {"location_id": "arkham", "symbol": "синий"},
            {"location_id": "london", "symbol": "красный"},
            {"location_id": "arkham", "symbol": "синий"},
        ]
        self.game.save(update_fields=["state"])
        eff = {"steps": [
            {"op": "count", "what": "gates", "location": "arkham"},
            {"op": "lose", "target": "self", "sanity": "$ctx.count"},
        ]}
        res = effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertEqual(res["log"][0].count, 2)
        self.assertEqual(self.inv(1)["sanity"], 1)

    def test_count_gates_by_omen_symbol_custom_store(self):
        # знак жетона знамений на делении 1 — «синий»
        self.game.state["omen"] = 1
        self.game.state["gates"] = [
            {"location_id": "arkham", "symbol": "синий"},
            {"location_id": "london", "symbol": "красный"},
        ]
        self.game.save(update_fields=["state"])
        eff = {"steps": [
            {"op": "count", "what": "gates", "symbol": "omen",
             "store_as": "blue"},
            {"op": "gain", "target": "self", "focus": "$ctx.blue"},
        ]}
        res = effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertEqual(res["log"][0].count, 1)
        inv = state_module.get_investigator(self.game, 1)
        self.assertEqual(inv.inventory.focus_count(), 1)

    def test_spawn_and_count_monsters_at_expedition(self):
        self.game.state["expedition"] = {"location_id": "london"}
        self.game.save(update_fields=["state"])
        eff = {"steps": [
            {"op": "spawn_monster", "location": "expedition", "count": 2,
             "name": "Культист", "toughness": 1},
            {"op": "count", "what": "monsters", "location": "expedition"},
            {"op": "lose", "target": "self", "health": "$ctx.count"},
        ]}
        effects.apply_effect(self.game, eff, {"player_id": 1})
        monsters = self.game.state["monsters"]
        self.assertEqual(len(monsters), 2)
        self.assertTrue(
            all(m["location_id"] == "london" for m in monsters))
        self.assertEqual(self.inv(1)["health"], 1)

    def test_count_clues_at_ruins(self):
        self.game.state["ruins"] = {"location_id": "london"}
        self.game.state["clues_on_board"] = [
            {"location_id": "london"},
            {"location_id": "arkham"},
        ]
        self.game.save(update_fields=["state"])
        eff = {"steps": [
            {"op": "count", "what": "clues", "location": "ruins"},
            {"op": "lose", "target": "self", "health": "$ctx.count"},
        ]}
        effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertEqual(self.inv(1)["health"], 2)

    def test_place_clue_at_expedition(self):
        self.game.state["expedition"] = {"location_id": "arkham"}
        self.game.save(update_fields=["state"])
        eff = {"steps": [{"op": "place_clue", "location": "expedition"}]}
        res = effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertEqual(res["log"][0].location, "arkham")
        self.assertTrue(any(
            c["location_id"] == "arkham"
            for c in self.game.state["clues_on_board"]))

    def test_count_defeated_into_custom_key(self):
        self.inv(2)["defeated"] = True
        self.game.save(update_fields=["state"])
        eff = {"steps": [
            {"op": "count", "what": "defeated", "store_as": "fallen"},
            {"op": "gain", "target": "self", "focus": "$ctx.fallen"},
        ]}
        res = effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertEqual(res["log"][0].count, 1)
        inv = state_module.get_investigator(self.game, 1)
        self.assertEqual(inv.inventory.focus_count(), 1)

    def test_count_tickets_by_transport(self):
        self.inv(1)["inventory"]["tickets"] = [
            {"transport": "train"}, {"transport": "ship"},
            {"transport": "train"},
        ]
        self.game.save(update_fields=["state"])
        eff = {"steps": [
            {"op": "count", "what": "tickets", "subtype": "train",
             "target": "self"},
            {"op": "lose", "target": "self", "sanity": "$ctx.count"},
        ]}
        effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertEqual(self.inv(1)["sanity"], 1)


class AdvanceOmenStepTests(EffectsTestBase):
    """op=advance_omen — сдвиг жетона знамений через разметку."""

    def test_advance_moves_omen_and_raises_doom(self):
        self.game.state["gates"] = [
            {"location_id": "arkham", "symbol": "синий"}]
        self.game.save(update_fields=["state"])
        eff = {"steps": [{"op": "advance_omen", "steps": 1}]}
        res = effects.apply_effect(self.game, eff, {"player_id": 1})
        log = res["log"][0]
        self.assertEqual(log.omen, 1)
        self.assertEqual(log.symbol, "синий")
        self.assertEqual(log.gates, 1)
        self.assertEqual(self.game.state["omen"], 1)
        self.assertEqual(self.game.state["doom"], 16)

    def test_negative_steps_moves_counter_clockwise(self):
        eff = {"steps": [{"op": "advance_omen", "steps": -1}]}
        res = effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertEqual(res["log"][0].omen, 3)
        self.assertEqual(res["log"][0].symbol, "синий")


class ConditionCodeTests(EffectsTestBase):
    """Состояния определяются по коду типа (`meta.code`), а не по имени."""

    def _make_condition(self, ext_id, name, code):
        return Card.objects.create(
            external_id=ext_id, name=name, card_type="Состояние",
            data={"meta": {"code": code}}, effect={})

    def _set_deck(self, cards):
        self.game.state["condition_deck"] = {
            "cards": [c.id for c in cards], "discard": [],
        }
        self.game.save(update_fields=["state"])

    def _gain(self, **step):
        step.setdefault("op", "gain_condition")
        step.setdefault("target", "self")
        return effects.apply_effect(
            self.game, {"steps": [step]}, {"player_id": 1})

    def test_curse_and_blessing_by_code_other_names(self):
        """Имена «Curse»/«Blessing» — порог и замена работают по коду."""
        from apps.game.engine.state import get_investigator

        curse = self._make_condition(96101, "Curse", "curse")
        blessing = self._make_condition(96102, "Blessing", "blessing")
        self._set_deck([curse, blessing])
        self._gain(code="curse")
        cond = self.inv(1)["inventory"]["conditions"][0]
        self.assertEqual(cond["name"], "Curse")
        self.assertEqual(cond["code"], "curse")
        inv = get_investigator(self.game, 1)
        self.assertEqual(effects.success_threshold(inv), 6)
        # Благословение заменяет Проклятие (по коду, имена другие)
        res = self._gain(code="blessing")
        self.assertEqual(res["log"][0].replaced, "Curse")
        conds = self.inv(1)["inventory"]["conditions"]
        self.assertEqual([c["name"] for c in conds], ["Blessing"])
        self.assertEqual(conds[0]["code"], "blessing")
        inv = get_investigator(self.game, 1)
        self.assertEqual(effects.success_threshold(inv), 4)

    def test_duplicate_condition_by_code_different_name(self):
        """Второе состояние с тем же кодом (другое имя) не добавляется."""
        debt = self._make_condition(96103, "Долг", "debt")
        other_debt = self._make_condition(96104, "Bank Debt", "debt")
        self._set_deck([debt, other_debt])
        self._gain(card_id=debt.id)
        self._gain(card_id=other_debt.id)
        conds = self.inv(1)["inventory"]["conditions"]
        self.assertEqual(len(conds), 1)
        self.assertEqual(conds[0]["name"], "Долг")

    def test_gain_item_condition_duplicate_by_code(self):
        """`gain_item` состояния: дубликат по коду (имя другое) — skipped."""
        debt = self._make_condition(96105, "Долг", "debt")
        other_debt = self._make_condition(96106, "Bank Debt", "debt")
        self._set_deck([debt, other_debt])
        self._gain(card_id=debt.id)
        res = effects.apply_effect(
            self.game,
            {"steps": [{"op": "gain_item", "target": "self",
                       "item_type": "condition"}]},
            {"player_id": 1})
        self.assertEqual(res["log"][0].skipped,
                         "колода пуста или все карты уже есть у сыщика")
        conds = self.inv(1)["inventory"]["conditions"]
        self.assertEqual([c["name"] for c in conds], ["Долг"])


class HealAllMonstersTests(EffectsTestBase):
    """op=heal_monster `all=true`: все монстры поля (3004 «Тёмная сила»)."""

    def _add_monster(self, token_id, current_health, location="arkham"):
        self.game.state["monsters"].append({
            "token_id": token_id, "name": "Гуль", "location_id": location,
            "toughness": 5, "current_health": current_health,
            "horror": None, "damage": None, "epic": False, "abilities": [],
        })
        self.game.save(update_fields=["state"])

    def test_heal_all_full(self):
        self._add_monster(1, 2)
        self._add_monster(2, 4, location="london")
        res = effects.apply_effect(
            self.game,
            {"steps": [{"op": "heal_monster", "all": True, "full": True}]},
            {"player_id": 1})
        self.assertEqual(
            [m["current_health"] for m in self.game.state["monsters"]],
            [0, 0])
        log = res["log"][0]
        self.assertEqual(log.token_ids, [1, 2])
        self.assertEqual(log.healed_total, 6)

    def test_heal_all_amount(self):
        self._add_monster(1, 3)
        self._add_monster(2, 1, location="london")
        effects.apply_effect(
            self.game,
            {"steps": [{"op": "heal_monster", "all": True, "amount": 2}]},
            {"player_id": 1})
        self.assertEqual(
            [m["current_health"] for m in self.game.state["monsters"]],
            [1, 0])


class SpawnByMonsterLocationTests(EffectsTestBase):
    """`each_location={"monster": …}` — локации с монстром (3028)."""

    def _spawn_world(self):
        self.game.state["world"] = {
            "arkham": {"id": "arkham", "name": "Аркхэм", "type": "city"},
            "london": {"id": "london", "name": "Лондон", "type": "city"},
            "space-9": {"id": "space-9", "name": "Клетка 9", "type": "wild"},
        }
        self.game.state["monster_deck"] = {"cards": [], "discard": []}
        self.game.save(update_fields=["state"])

    def _add_monster(self, token_id, name, location):
        self.game.state["monsters"].append({
            "token_id": token_id, "name": name, "location_id": location,
            "toughness": 1, "current_health": 0,
            "horror": None, "damage": None, "epic": False, "abilities": [],
        })
        self.game.save(update_fields=["state"])

    def test_cultist_locations(self):
        self._spawn_world()
        self._add_monster(1, "Культист", "arkham")
        self._add_monster(2, "Культист", "arkham")
        self._add_monster(3, "Культист", "london")
        self._add_monster(4, "Гуль", "space-9")
        eff = {"steps": [{
            "op": "spawn_monster",
            "each_location": {"monster": "Культист"},
            "name": "Тень", "toughness": 2,
        }]}
        res = effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertEqual(res["log"][0].locations, ["arkham", "london"])
        spawned = [
            m for m in self.game.state["monsters"] if m["name"] == "Тень"]
        self.assertEqual(
            sorted(m["location_id"] for m in spawned), ["arkham", "london"])

    def test_no_matching_monsters_spawns_nothing(self):
        self._spawn_world()
        self._add_monster(1, "Гуль", "arkham")
        eff = {"steps": [{
            "op": "spawn_monster",
            "each_location": {"monster": "Культист"}, "name": "Тень"}]}
        effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertEqual(
            len(self.game.state["monsters"]), 1)

    def test_unknown_filter_key_invalid(self):
        errors = effects.validate_effect({"steps": [{
            "op": "spawn_monster", "each_location": {"nope": "x"}}]})
        self.assertTrue(errors)


class MythosMechanicsConditionsTests(EffectsTestBase):
    """Условия карт Мифа: `encounter_deck_empty`, `conditions_at_least`,
    `ctx_equals` со ссылкой в `value`."""

    def test_encounter_deck_empty(self):
        self.game.state["encounter_decks"] = {
            "expedition": {"cards": [10, 11], "discard": []}}
        self.game.save(update_fields=["state"])
        cond = {"type": "encounter_deck_empty", "deck": "expedition"}
        self.assertFalse(
            effects.evaluate_condition(self.game, cond, {"player_id": 1}))
        self.game.state["encounter_decks"]["expedition"]["cards"] = []
        self.game.save(update_fields=["state"])
        self.assertTrue(
            effects.evaluate_condition(self.game, cond, {"player_id": 1}))

    def test_encounter_deck_discard_counts_as_not_empty(self):
        self.game.state["encounter_decks"] = {
            "expedition": {"cards": [], "discard": [10]}}
        self.game.save(update_fields=["state"])
        cond = {"type": "encounter_deck_empty", "deck": "expedition"}
        self.assertFalse(
            effects.evaluate_condition(self.game, cond, {"player_id": 1}))

    def test_encounter_deck_missing_is_empty(self):
        cond = {"type": "encounter_deck_empty", "deck": "expedition"}
        self.assertTrue(
            effects.evaluate_condition(self.game, cond, {"player_id": 1}))

    def test_conditions_at_least(self):
        cond = {"type": "conditions_at_least", "amount": 1}
        self.assertFalse(
            effects.evaluate_condition(self.game, cond, {"player_id": 1}))
        card = self.cond_cards["Долг"]
        self.inv(1)["inventory"]["conditions"].append(
            {"card_id": card.id, "name": "Долг", "side": 0})
        self.game.save(update_fields=["state"])
        self.assertTrue(
            effects.evaluate_condition(self.game, cond, {"player_id": 1}))

    def test_conditions_at_least_by_category(self):
        card = Card.objects.create(
            external_id=99210, name="Галлюцинации", card_type="Состояние",
            subtype="Безумие", data={"meta": {"code": "hallucinations"}})
        self.inv(1)["inventory"]["conditions"].append(
            {"card_id": card.id, "name": "Галлюцинации", "side": 0,
             "subtype": "Безумие"})
        self.game.save(update_fields=["state"])
        self.assertTrue(effects.evaluate_condition(
            self.game,
            {"type": "conditions_at_least", "amount": 1,
             "subtype": "Безумие"},
            {"player_id": 1}))
        self.assertFalse(effects.evaluate_condition(
            self.game,
            {"type": "conditions_at_least", "amount": 1,
             "subtype": "Травма"},
            {"player_id": 1}))

    def test_ctx_equals_with_reference_value(self):
        cond = {"type": "ctx_equals", "field": "omen_symbol",
                "value": "$choice.symbol"}
        self.assertTrue(effects.evaluate_condition(
            self.game, cond,
            {"player_id": 1, "omen_symbol": "синий",
             "choice": {"symbol": "синий"}}))
        self.assertFalse(effects.evaluate_condition(
            self.game, cond,
            {"player_id": 1, "omen_symbol": "красный",
             "choice": {"symbol": "синий"}}))

    def test_omen_symbol_matches_choice(self):
        # omen=0 → «зелёный»
        cond = {"type": "omen_symbol_matches",
                "symbol": "$choice.symbol"}
        self.assertTrue(effects.evaluate_condition(
            self.game, cond,
            {"player_id": 1, "choice": {"symbol": "зелёный"}}))
        self.assertFalse(effects.evaluate_condition(
            self.game, cond,
            {"player_id": 1, "choice": {"symbol": "красный"}}))

    def test_omen_symbol_matches_uses_state_not_ctx(self):
        # Знамение берётся из состояния: ctx.omen_symbol не нужен
        self.game.state["omen"] = 2   # «красный»
        self.game.save(update_fields=["state"])
        cond = {"type": "omen_symbol_matches", "symbol": "красный"}
        self.assertTrue(effects.evaluate_condition(
            self.game, cond, {"player_id": 1}))
        # ctx.omen_symbol (устаревший) не влияет — состояние главнее
        self.assertTrue(effects.evaluate_condition(
            self.game, cond, {"player_id": 1, "omen_symbol": "зелёный"}))


class DiscardConditionSelectTests(EffectsTestBase):
    """`discard_condition` `select=true`: игрок выбирает состояние (3013)."""

    def test_select_creates_pending_and_resolves(self):
        debt = self.cond_cards["Долг"]
        curse = self.cond_cards["Проклятие"]
        self.inv(1)["inventory"]["conditions"].extend([
            {"card_id": debt.id, "name": "Долг", "side": 0},
            {"card_id": curse.id, "name": "Проклятие", "side": 0},
        ])
        self.game.save(update_fields=["state"])
        eff = {"steps": [{"op": "discard_condition", "select": True,
                          "target": "self"}]}
        res = effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertTrue(res["log"][0].pending)
        pending = reactions.get_pending(self.game)
        self.assertIsNotNone(pending)
        self.assertEqual(pending.kind, "condition")
        self.assertEqual(sorted(pending.options), ["Долг", "Проклятие"])
        reactions.resolve(
            self.game, pending.player_id, pending.id, apply=True,
            choice={"condition": "Проклятие"})
        self.assertEqual(
            [c["name"] for c in self.inv(1)["inventory"]["conditions"]],
            ["Долг"])

    def test_select_without_conditions_skips(self):
        res = effects.apply_effect(
            self.game,
            {"steps": [{"op": "discard_condition", "select": True,
                        "target": "self"}]},
            {"player_id": 1})
        self.assertIsNone(reactions.get_pending(self.game))
        self.assertEqual(res["log"][0].name, "")

    def test_select_requires_no_name_or_subtype_validation(self):
        errors = effects.validate_effect(
            {"steps": [{"op": "discard_condition"}]})
        self.assertTrue(errors)
        self.assertEqual(
            effects.validate_effect(
                {"steps": [{"op": "discard_condition", "select": True}]}),
            [])


class DiscardItemsTests(EffectsTestBase):
    """`discard_items` — мультивыбор предметов (`pending kind="items"`).

    Проверяются: постановка множественного выбора (`select=true`), сброс
    выбранного (и только его), пустой выбор, отказ при чужом id, `count
    what="items"` (подсчёт оставшихся вещей/заклинаний), фактические потери
    в контексте (`ctx.lost_sanity`) + условие `ctx_at_least`, спец-локация
    `expedition` в условиях `in_location`/`in_neighbor_location`.
    """

    def _item_card(self, ext_id, name, card_type, *, subtype="", sides=None):
        """Создаёт карту-предмет (актив/артефакт/заклинание) в БД."""
        data = {"meta": {}}
        if sides is not None:
            data["sides"] = sides
        return Card.objects.create(
            external_id=ext_id, name=name, card_type=card_type,
            data=data, effect={}, subtype=subtype)

    def _give(self, bucket, card, subtype="", side=0, pid=1):
        """Кладёт карту в инвентарь сыщика (с признаком для фильтров)."""
        self.inv(pid)["inventory"][bucket].append({
            "card_id": card.id, "name": card.name, "side": side,
            "subtype": subtype,
        })
        self.game.save(update_fields=["state"])

    def _set_deck(self, attr, cards=(), discard=()):
        self.game.state[attr] = {"cards": list(cards), "discard": list(discard)}
        self.game.save(update_fields=["state"])

    def _select_effect(self, **extra):
        step = {"op": "discard_items", "target": "self", "select": True}
        step.update(extra)
        return {"steps": [step]}

    def test_select_builds_pending_and_discards_only_chosen(self):
        knife = self._item_card(
            93001, "Нож", "Актив", subtype="Вещь — Оружие")
        idol = self._item_card(
            93002, "Идол", "Артефакт", subtype="Вещь — Волшебная")
        self._give("assets", knife, subtype="Вещь — Оружие")
        self._give("artifacts", idol, subtype="Вещь — Волшебная")
        self._set_deck("asset_deck")
        self._set_deck("artifact_deck")
        res = effects.apply_effect(
            self.game, self._select_effect(subtype="Вещь"), {"player_id": 1})
        self.assertTrue(res["log"][0].pending)
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "items")
        self.assertEqual(pending.player_id, 1)
        self.assertEqual(
            sorted(pending.options), sorted([str(knife.id), str(idol.id)]))
        reactions.resolve(
            self.game, pending.player_id, pending.id, apply=True,
            choice={"card_ids": [knife.id]})
        self.assertEqual(self.inv(1)["inventory"]["assets"], [])
        self.assertEqual(
            [a["card_id"] for a in self.inv(1)["inventory"]["artifacts"]],
            [idol.id])
        deck = state_module.load_game_state(self.game).asset_deck
        self.assertEqual(deck.discard, [knife.id])
        self.assertIsNone(reactions.get_pending(self.game))

    def test_empty_selection_keeps_all_items(self):
        knife = self._item_card(
            93003, "Нож", "Актив", subtype="Вещь — Оружие")
        self._give("assets", knife, subtype="Вещь — Оружие")
        effects.apply_effect(
            self.game, self._select_effect(subtype="Вещь"), {"player_id": 1})
        pending = reactions.get_pending(self.game)
        reactions.resolve(
            self.game, pending.player_id, pending.id, apply=True,
            choice={"card_ids": []})
        self.assertEqual(
            [a["card_id"] for a in self.inv(1)["inventory"]["assets"]],
            [knife.id])
        self.assertIsNone(reactions.get_pending(self.game))


    def test_invalid_choice_is_rejected(self):
        knife = self._item_card(
            93004, "Нож", "Актив", subtype="Вещь — Оружие")
        self._give("assets", knife, subtype="Вещь — Оружие")
        effects.apply_effect(
            self.game, self._select_effect(subtype="Вещь"), {"player_id": 1})
        pending = reactions.get_pending(self.game)
        with self.assertRaises(reactions.ReactionError):
            reactions.resolve(
                self.game, pending.player_id, pending.id, apply=True,
                choice={"card_ids": [999999]})
        with self.assertRaises(reactions.ReactionError):
            reactions.resolve(
                self.game, pending.player_id, pending.id, apply=True,
                choice={})
        self.assertIsNotNone(reactions.get_pending(self.game))

    def test_no_matching_items_no_pending(self):
        ally = self._item_card(
            93005, "Помощник", "Актив", subtype="Союзник — Персонаж")
        self._give("assets", ally, subtype="Союзник — Персонаж")
        res = effects.apply_effect(
            self.game, self._select_effect(subtype="Вещь"), {"player_id": 1})
        self.assertFalse(res["log"][0].pending)
        self.assertIsNone(reactions.get_pending(self.game))

    def test_chain_loses_health_per_remaining_item(self):
        knife = self._item_card(
            93006, "Нож", "Актив", subtype="Вещь — Оружие")
        idol = self._item_card(
            93007, "Идол", "Артефакт", subtype="Вещь — Волшебная")
        ally = self._item_card(
            93008, "Помощник", "Актив", subtype="Союзник — Персонаж")
        self._give("assets", knife, subtype="Вещь — Оружие")
        self._give("artifacts", idol, subtype="Вещь — Волшебная")
        self._give("assets", ally, subtype="Союзник — Персонаж")
        eff = {"steps": [
            {"op": "discard_items", "target": "self", "subtype": "Вещь",
             "select": True},
            {"op": "count", "what": "items", "target": "self",
             "subtype": "Вещь", "store_as": "remaining"},
            # Ссылка на ещё не посчитанное поле остаётся строкой
            # (`bind_continuation`) и разрешается после ответа игрока.
            {"op": "lose", "target": "self", "health": "$ctx.remaining"},
        ]}
        effects.apply_effect(self.game, eff, {"player_id": 1})
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "items")
        reactions.resolve(
            self.game, pending.player_id, pending.id, apply=True,
            choice={"card_ids": [knife.id]})
        # Осталась одна вещь (идол); союзник — не «вещь».
        self.assertEqual(self.inv(1)["health"], 2)

    def test_count_items_with_item_type(self):
        charm1 = self._item_card(93009, "Око", "Заклинание", subtype="Ореол")
        charm2 = self._item_card(93010, "Карта", "Заклинание",
                                 subtype="Ритуал")
        asset = self._item_card(93011, "Нож", "Актив",
                                subtype="Вещь — Оружие")
        self._give("spells", charm1, subtype="Ореол")
        self._give("spells", charm2, subtype="Ритуал")
        self._give("assets", asset, subtype="Вещь — Оружие")
        eff = {"steps": [{"op": "count", "what": "items", "target": "self",
                          "item_type": "spell"}]}
        res = effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertEqual(res["log"][0].count, 2)


    def test_lose_reports_lost_sanity_and_ctx_at_least(self):
        # `lose` кладёт фактическую потерю в ctx (внутренняя копия
        # apply_steps) — проверяем следующим шагом цепочки (`if`).
        eff = {"steps": [
            {"op": "lose", "target": "self", "sanity": 2},
            {"op": "if",
             "condition": {"type": "ctx_at_least", "field": "lost_sanity",
                           "amount": 1},
             "then": [{"op": "log", "message": "потерян рассудок"}]},
            {"op": "if",
             "condition": {"type": "ctx_at_least", "field": "lost_health",
                           "amount": 1},
             "then": [{"op": "log", "message": "потеряно здоровье"}]},
        ]}
        res = effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertTrue(res["log"][1].condition_met)
        self.assertFalse(res["log"][2].condition_met)

    def test_lose_counts_actual_sanity_only(self):
        # Рассудка 3: теряем 5 — фактически потеряно 3 (не 5).
        eff = {"steps": [
            {"op": "lose", "target": "self", "sanity": 5},
            {"op": "if",
             "condition": {"type": "ctx_at_least", "field": "lost_sanity",
                           "amount": 4},
             "then": [{"op": "log", "message": "потеряно 5"}]},
            {"op": "if",
             "condition": {"type": "ctx_at_least", "field": "lost_sanity",
                           "amount": 3},
             "then": [{"op": "log", "message": "потеряно 3"}]},
        ]}
        res = effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertFalse(res["log"][1].condition_met)
        self.assertTrue(res["log"][2].condition_met)
        self.assertEqual(self.inv(1)["sanity"], 0)

    def test_lose_prevented_by_reaction_not_counted(self):
        eff = {"steps": [
            {"op": "lose", "target": "self", "sanity": 2},
            {"op": "if",
             "condition": {"type": "ctx_at_least", "field": "lost_sanity",
                           "amount": 1},
             "then": [{"op": "log", "message": "потерян рассудок"}]},
        ]}
        res = effects.apply_effect(
            self.game, eff,
            {"player_id": 1, "loss_guard": lambda event, amount, pid: True})
        self.assertFalse(res["log"][1].condition_met)
        self.assertEqual(self.inv(1)["sanity"], 3)

    def test_expedition_special_location_in_conditions(self):
        self.game.state["expedition"] = {"location_id": "london"}
        self.game.save(update_fields=["state"])
        # Сыщик 1 в arkham (соседняя с london), сыщик 2 в london.
        in_exp = {"type": "in_location", "location": "expedition"}
        near_exp = {"type": "in_neighbor_location", "location": "expedition"}
        self.assertTrue(effects.evaluate_condition(
            self.game, in_exp, {"player_id": 2}))
        self.assertFalse(effects.evaluate_condition(
            self.game, in_exp, {"player_id": 1}))
        self.assertTrue(effects.evaluate_condition(
            self.game, near_exp, {"player_id": 1}))
        self.assertFalse(effects.evaluate_condition(
            self.game, near_exp, {"player_id": 2}))
        # Жетона экспедиции нет — условия ложны.
        self.game.state["expedition"] = None
        self.game.save(update_fields=["state"])
        self.assertFalse(effects.evaluate_condition(
            self.game, in_exp, {"player_id": 2}))
        self.assertFalse(effects.evaluate_condition(
            self.game, near_exp, {"player_id": 1}))


class HasItemSubtypeTests(EffectsTestBase):
    """Условие has_item по подтипу (3020 «оружие», 3031 «Союзник»)."""

    def _give_asset(self, name, subtype, pid=1):
        card = Card.objects.create(
            external_id=94000 + len(self.inv(pid)["inventory"]["assets"]),
            name=name, card_type="Актив", data={"meta": {}}, effect={},
            subtype=subtype,
        )
        self.inv(pid)["inventory"]["assets"].append({
            "card_id": card.id, "name": name, "side": 0, "subtype": subtype,
        })
        self.game.save(update_fields=["state"])
        return card

    def test_weapon_subtype(self):
        cond = {"type": "has_item", "item_type": "asset",
                "subtype": "оружие"}
        self.assertFalse(effects.evaluate_condition(
            self.game, cond, {"player_id": 1}))
        self._give_asset("Нож", "Вещь — Оружие")
        self.assertTrue(effects.evaluate_condition(
            self.game, cond, {"player_id": 1}))
        self.assertFalse(effects.evaluate_condition(
            self.game, cond, {"player_id": 2}))

    def test_ally_subtype_and_plain_asset(self):
        cond = {"type": "has_item", "item_type": "asset",
                "subtype": "Союзник"}
        self._give_asset("Книга", "Вещь — Книга")
        self.assertFalse(effects.evaluate_condition(
            self.game, cond, {"player_id": 1}))
        self._give_asset("Доктор", "Союзник")
        self.assertTrue(effects.evaluate_condition(
            self.game, cond, {"player_id": 1}))


class SpendClampTests(EffectsTestBase):
    """Сброс улик с ограничением: spend clamp (3003/3006)."""

    def test_clamp_spends_available_only(self):
        logs = effects.apply_steps(
            self.game,
            [{"op": "spend", "target": "self", "clues": 5, "clamp": True}],
            {"player_id": 1},
        )
        self.assertEqual(logs[0].clues, 2)
        self.assertEqual(self.inv(1)["inventory"]["clues"], [])

    def test_clamp_zero_available_is_noop(self):
        self.inv(1)["inventory"]["clues"] = []
        self.game.save(update_fields=["state"])
        logs = effects.apply_steps(
            self.game,
            [{"op": "spend", "target": "self", "clues": 3, "clamp": True}],
            {"player_id": 1},
        )
        self.assertEqual(logs[0].clues, 0)

    def test_without_clamp_raises_on_shortage(self):
        with self.assertRaises(effects.EffectError):
            effects.apply_steps(
                self.game,
                [{"op": "spend", "target": "self", "clues": 5}],
                {"player_id": 1},
            )

    def test_clamp_resources_and_focus(self):
        self.inv(1)["inventory"]["resources"] = [{}]
        self.game.save(update_fields=["state"])
        logs = effects.apply_steps(
            self.game,
            [{"op": "spend", "target": "self", "resources": 4,
              "focus": 2, "clamp": True}],
            {"player_id": 1},
        )
        self.assertEqual(logs[0].resources, 1)
        self.assertEqual(logs[0].focus, 0)


class CountHalfSubtractTests(EffectsTestBase):
    """op=count: half (вверх) и subtract (не меньше нуля)."""

    def _count(self, step, pid=1):
        logs = effects.apply_steps(self.game, [step], {"player_id": pid})
        return logs[-1].count

    def test_half_investigators_round_up(self):
        # В базе 2 сыщика → половина 1; с третьим → 2 (вверх).
        self.assertEqual(self._count({
            "op": "count", "what": "investigators", "half": True}), 1)
        self.game.state["investigators"]["3"] = self._inv("arkham")
        self.game.save(update_fields=["state"])
        self.assertEqual(self._count({
            "op": "count", "what": "investigators", "half": True}), 2)

    def test_half_gates(self):
        self.game.state["gates"] = [
            {"location_id": "arkham", "symbol": "синий"}] * 3
        self.game.save(update_fields=["state"])
        self.assertEqual(self._count({
            "op": "count", "what": "gates", "half": True}), 2)

    def test_subtract_value_and_ref(self):
        self.assertEqual(self._count({
            "op": "count", "what": "investigators", "subtract": 1}), 1)
        self.assertEqual(self._count({
            "op": "count", "what": "investigators", "subtract": 5}), 0)
        self.game.state["gates"] = [
            {"location_id": "arkham", "symbol": "синий"}] * 3
        self.game.save(update_fields=["state"])
        logs = effects.apply_steps(self.game, [
            {"op": "count", "what": "investigators", "store_as": "n"},
            {"op": "count", "what": "gates", "subtract": "$ctx.n",
             "store_as": "rest"},
        ], {"player_id": 1})
        self.assertEqual(logs[1].count, 1)


class ReckoningScopeTests(EffectsTestBase):
    """op=reckoning: scope (monsters/mythos/conditions) и ones (3025/3027)."""

    _ext = 95000

    def _make_card(self, name, card_type, effect):
        type(self)._ext += 1
        return Card.objects.create(
            external_id=type(self)._ext, name=name, card_type=card_type,
            data={"meta": {}}, effect=effect,
        )

    def _setup_sources(self):
        """Три источника Расплаты: монстр, слух, состояние сыщика 1."""
        monster = self._make_card("Гуль", "Монстр", {
            "back": {"trigger": "on_reckoning", "steps": [
                {"op": "modify_doom", "amount": 1}]}})
        self.game.state["monsters"] = [{
            "token_id": 1, "card_id": monster.id, "name": "Гуль",
            "location_id": "arkham", "toughness": 2, "current_health": 0,
            "horror": None, "damage": None, "epic": False, "abilities": []}]
        rumor = self._make_card("Слух", "Карта Мифа", {
            "trigger": "on_reckoning", "steps": [
                {"op": "place_card_token", "kind": "clue", "count": 1}]})
        self.game.state["rumors"] = [{
            "card_id": rumor.id, "name": "Слух", "kind": "Процесс — слух",
            "location_id": "arkham"}]
        cond = self._make_card("Травма", "Состояние", {
            "trigger": "on_reckoning", "steps": [
                {"op": "lose", "target": "self", "sanity": 1}]})
        self.inv(1)["inventory"]["conditions"].append(
            {"card_id": cond.id, "name": "Травма", "side": 0})
        self.game.save(update_fields=["state"])

    def _repo(self):
        return state_module.load_game_state(self.game)

    def test_scope_monsters_only(self):
        self._setup_sources()
        effects.apply_steps(
            self.game, [{"op": "reckoning", "scope": "monsters"}],
            {"player_id": 1})
        self.assertEqual(self.game.state["doom"], 16)
        self.assertEqual(self._repo().rumors[0].tokens.clue, 0)
        self.assertEqual(self.inv(1)["sanity"], 3)

    def test_scope_monsters_times_two(self):
        self._setup_sources()
        logs = effects.apply_steps(
            self.game,
            [{"op": "reckoning", "scope": "monsters", "times": 2}],
            {"player_id": 1})
        self.assertEqual(logs[0].times, 2)
        self.assertEqual(self.game.state["doom"], 17)

    def test_scope_mythos_only(self):
        self._setup_sources()
        effects.apply_steps(
            self.game, [{"op": "reckoning", "scope": "mythos"}],
            {"player_id": 1})
        self.assertEqual(self.game.state["doom"], 15)
        self.assertEqual(self._repo().rumors[0].tokens.clue, 1)
        self.assertEqual(self.inv(1)["sanity"], 3)

    def test_scope_conditions_only(self):
        self._setup_sources()
        effects.apply_steps(
            self.game, [{"op": "reckoning", "scope": "conditions"}],
            {"player_id": 1})
        self.assertEqual(self.game.state["doom"], 15)
        self.assertEqual(self._repo().rumors[0].tokens.clue, 0)
        self.assertEqual(self.inv(1)["sanity"], 2)

    def test_scope_conditions_ones_forces_failure(self):
        # Расплата состояния с проверкой: «на всех бросках единицы».
        cond = self._make_card("Связанный", "Состояние", {
            "trigger": "on_reckoning",
            "steps": [{
                "op": "check", "target": "self", "skill": "Воля",
                "then": [{"op": "gain", "target": "self", "clues": 1}],
                "else": [{"op": "lose", "target": "self", "sanity": 1}],
            }]})
        self.inv(1)["inventory"]["conditions"].append(
            {"card_id": cond.id, "name": "Связанный", "side": 0})
        # Улик нет — строгий optional перебросов не встаёт.
        self.inv(1)["inventory"]["clues"] = []
        self.game.save(update_fields=["state"])
        rng = random.Random(1)
        rng.randint = lambda a, b: 6  # без `ones` был бы успех
        effects.apply_steps(
            self.game,
            [{"op": "reckoning", "scope": "conditions", "ones": True}],
            {"player_id": 1, "rng": rng})
        self.assertEqual(self.inv(1)["sanity"], 2)
        self.assertEqual(self.inv(1)["inventory"]["clues"], [])


class SetExpeditionTests(EffectsTestBase):
    """op=set_expedition: постановка/перемещение/снятие жетона экспедиции."""

    def setUp(self):
        super().setUp()
        self.game.state["world"] = {
            "london": {"id": "london", "name": "Лондон", "type": "city"},
            "space-8": {"id": "space-8", "name": "Клетка 8", "type": "sea"},
            "arkham": {"id": "arkham", "name": "Аркхэм", "type": "city"},
        }
        self.game.state["expedition"] = None
        self.game.save(update_fields=["state"])

    def _expedition(self):
        exp = state_module.load_game_state(self.game).expedition
        return exp.location_id if exp is not None else None

    def test_set_by_id_and_name(self):
        logs = effects.apply_steps(
            self.game, [{"op": "set_expedition", "location": "london"}], {})
        self.assertEqual(logs[0].location_id, "london")
        self.assertFalse(logs[0].removed)
        self.assertEqual(self._expedition(), "london")
        logs = effects.apply_steps(
            self.game, [{"op": "set_expedition", "location": "Клетка 8"}], {})
        self.assertEqual(logs[0].location_id, "space-8")
        self.assertEqual(self._expedition(), "space-8")

    def test_set_by_choice_ref_and_ctx_location(self):
        effects.apply_steps(
            self.game,
            [{"op": "set_expedition", "location": "$choice.location"}],
            {"choice": {"location": "london"}})
        self.assertEqual(self._expedition(), "london")
        effects.apply_steps(
            self.game, [{"op": "set_expedition"}], {"location": "arkham"})
        self.assertEqual(self._expedition(), "arkham")

    def test_remove_expedition(self):
        effects.apply_steps(
            self.game, [{"op": "set_expedition", "location": "london"}], {})
        logs = effects.apply_steps(
            self.game, [{"op": "set_expedition", "remove": True}], {})
        self.assertTrue(logs[0].removed)
        self.assertIsNone(self._expedition())

    def test_unknown_location_raises(self):
        with self.assertRaises(effects.EffectError):
            effects.apply_steps(
                self.game,
                [{"op": "set_expedition", "location": "Атлантида"}], {})
        with self.assertRaises(effects.EffectError):
            effects.apply_steps(self.game, [{"op": "set_expedition"}], {})


class OptionalCostRefTests(EffectsTestBase):
    """Цена `optional` со ссылкой `$ctx.*` («половина [число сыщиков]»)."""

    def _optional_effect(self):
        return [
            {"op": "count", "what": "investigators", "half": True,
             "store_as": "need"},
            {"op": "optional", "target": "self", "prompt": "Потратить?",
             "cost": {"clues": "$ctx.need"},
             "steps": [{"op": "log", "message": "ok"}]},
        ]

    def test_dynamic_cost_resolved_in_pending(self):
        # 3 сыщика → половина 2 (вверх); 3 улики у сыщика 1.
        self.game.state["investigators"]["3"] = self._inv("arkham")
        self.inv(1)["inventory"]["clues"] = [
            {"location_id": ""}, {"location_id": ""}, {"location_id": ""}]
        self.game.save(update_fields=["state"])
        effects.apply_steps(
            self.game, self._optional_effect(), {"player_id": 1})
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "optional")
        self.assertEqual(pending.cost.clues, 2)
        reactions.resolve(self.game, 1, pending.id, apply=True)
        self.assertEqual(len(self.inv(1)["inventory"]["clues"]), 1)

    def test_not_offered_when_not_enough_clues(self):
        self.game.state["investigators"]["3"] = self._inv("arkham")
        self.inv(1)["inventory"]["clues"] = [{"location_id": ""}]
        self.game.save(update_fields=["state"])
        logs = effects.apply_steps(
            self.game, self._optional_effect(), {"player_id": 1})
        self.assertIsNone(reactions.get_pending(self.game))
        self.assertTrue(logs[-1].skipped)


class MaybeOptionalMarkupTests(EffectsTestBase):
    """«может» = строгий optional (218, 828, 830): отказ возможен."""

    def _load(self, ext_id):
        import io as _io
        import json as _json
        data = _json.load(
            _io.open("data/effects/core.json", encoding="utf-8"))
        return data[str(ext_id)]

    def _add_condition_item(self, name):
        card = self.cond_cards[name]
        self.inv(1)["inventory"]["conditions"].append({
            "card_id": card.id, "name": name, "side": 0})
        self.game.save(update_fields=["state"])
        return card

    def _add_monster(self, token_id):
        self.game.state.setdefault("monsters", []).append({
            "token_id": token_id, "name": "Гуль", "location_id": "arkham",
            "toughness": 2, "current_health": 0,
            "horror": None, "damage": None, "epic": False, "abilities": []})
        self.game.save(update_fields=["state"])

    def _apply(self, ext_id, *, side=0, trigger, pid=1):
        return effects.apply_effect(
            self.game, self._load(ext_id), {"player_id": pid},
            side=side, trigger=trigger)

    # --- 218 «Святилище» ---

    def test_218_decline_keeps_condition(self):
        self._add_condition_item("Проклятие")
        self._apply(218, trigger="on_acquire")
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "optional")
        reactions.resolve(self.game, 1, pending.id, apply=False)
        self.assertIsNone(reactions.get_pending(self.game))
        self.assertEqual(
            [c["name"] for c in self.inv(1)["inventory"]["conditions"]],
            ["Проклятие"])

    def test_218_accept_chooses_condition_to_discard(self):
        self._add_condition_item("Проклятие")
        self._add_condition_item("Долг")
        self._apply(218, trigger="on_acquire")
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "optional")
        reactions.resolve(self.game, 1, pending.id, apply=True)
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "condition")
        reactions.resolve(
            self.game, 1, pending.id, apply=True,
            choice={"condition": "Проклятие"})
        self.assertEqual(
            [c["name"] for c in self.inv(1)["inventory"]["conditions"]],
            ["Долг"])

    # --- 828 «Благословение Ноденса» ---

    def test_828_decline_keeps_monster(self):
        self._add_monster(1)
        self._apply(828, side=1, trigger="on_play")
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "optional")
        reactions.resolve(self.game, 1, pending.id, apply=False)
        self.assertIsNone(reactions.get_pending(self.game))
        self.assertEqual(len(self.game.state["monsters"]), 1)

    def test_828_accept_removes_chosen_monster(self):
        self._add_monster(1)
        self._add_monster(2)
        self._apply(828, side=1, trigger="on_play")
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "optional")
        reactions.resolve(self.game, 1, pending.id, apply=True)
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "monster")
        reactions.resolve(
            self.game, 1, pending.id, apply=True,
            choice={"monster_token_id": 2})
        self.assertEqual(
            [m["token_id"] for m in self.game.state["monsters"]], [1])

    # --- 830 «Возлюбленный Баст» ---

    def test_830_accept_restores_health_and_sanity(self):
        self._apply(830, side=1, trigger="on_play")
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "optional")
        reactions.resolve(self.game, 1, pending.id, apply=True)
        self.assertEqual(self.inv(1)["health"], 5)
        self.assertEqual(self.inv(1)["sanity"], 5)

    def test_830_decline_keeps_health_and_sanity(self):
        self._apply(830, side=1, trigger="on_play")
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "optional")
        reactions.resolve(self.game, 1, pending.id, apply=False)
        self.assertEqual(self.inv(1)["health"], 3)
        self.assertEqual(self.inv(1)["sanity"], 3)



class MythosRemainingOpsTests(EffectsTestBase):
    """Механики блока 18 (оставшиеся 9 карт Мифа): set_omen, выбор слуха,
    резерв активов, откат разгаданной тайны, set_doom, удаление активов
    по цене, совместная трата улик, локация сыщика в for_each_investigator,
    «закрыть врата → прекратить слух»."""

    def _asset(self, ext_id: int, name: str, cost: int) -> Card:
        return Card.objects.create(
            external_id=ext_id, name=name, card_type="Актив", cost=cost,
            data={"meta": {}}, effect={})

    def _ongoing(self, ext_id: int, name: str, kind: str = "Процесс — слух",
                 location: str = "arkham") -> None:
        self.game.state.setdefault("rumors", []).append({
            "card_id": ext_id, "name": name, "kind": kind,
            "location_id": location})
        self.game.save(update_fields=["state"])

    # --- op=set_omen ---

    def test_set_omen_choose_pending(self):
        self.game.state["omen"] = 0
        self.game.state["gates"] = [
            {"location_id": "arkham", "symbol": "красный"}]
        self.game.save(update_fields=["state"])
        eff = {"steps": [{"op": "set_omen", "choose": True}]}
        effects.apply_effect(self.game, eff, {"player_id": 1})
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "omen")
        self.assertEqual(pending.options, ["0", "1", "2", "3"])
        self.assertEqual(
            [c.label for c in pending.choices],
            ["деление 1: зелёный", "деление 2: синий",
             "деление 3: красный", "деление 4: синий"])
        reactions.resolve(
            self.game, 1, pending.id, apply=True, choice={"omen": 2})
        self.assertIsNone(reactions.get_pending(self.game))
        self.assertEqual(self.game.state["omen"], 2)
        # «не повышая безысходность»: врата «красный» doom не меняют
        self.assertEqual(self.game.state["doom"], 15)

    def test_set_omen_rejects_unknown_division(self):
        eff = {"steps": [{"op": "set_omen", "choose": True}]}
        effects.apply_effect(self.game, eff, {"player_id": 1})
        pending = reactions.get_pending(self.game)
        with self.assertRaises(reactions.ReactionError):
            reactions.resolve(
                self.game, 1, pending.id, apply=True, choice={"omen": 9})

    def test_set_omen_direct_index(self):
        eff = {"steps": [{"op": "set_omen", "index": 3}]}
        effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertEqual(self.game.state["omen"], 3)
        self.assertIsNone(reactions.get_pending(self.game))

    # --- op=discard_ongoing с select ---

    def test_discard_ongoing_select_pending(self):
        self._ongoing(91001, "Слух A")
        self._ongoing(91002, "Слух B")
        eff = {"steps": [{"op": "discard_ongoing", "kind": "rumor",
                          "select": True}]}
        effects.apply_effect(self.game, eff, {"player_id": 1})
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "ongoing")
        self.assertEqual(set(pending.options), {"91001", "91002"})
        reactions.resolve(
            self.game, 1, pending.id, apply=True,
            choice={"ongoing_card_id": 91002})
        self.assertEqual(
            [r["card_id"] for r in self.game.state["rumors"]], [91001])

    def test_discard_ongoing_select_single_removed_immediately(self):
        self._ongoing(91003, "Слух A")
        eff = {"steps": [{"op": "discard_ongoing", "kind": "rumor",
                          "select": True}]}
        log = effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertIsNone(reactions.get_pending(self.game))
        self.assertEqual(self.game.state["rumors"], [])
        self.assertTrue(log["log"][0].removed)

    def test_discard_ongoing_select_none_skipped(self):
        eff = {"steps": [{"op": "discard_ongoing", "kind": "rumor",
                          "select": True}]}
        out = effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertIsNone(reactions.get_pending(self.game))
        self.assertEqual(out["log"][0].skipped, "нет активных карт")

    # --- Резерв активов (3030) ---

    def test_discard_reserve_moves_cards_to_discard(self):
        a = self._asset(92001, "Актив A", 1)
        b = self._asset(92002, "Актив B", 2)
        self.game.state["asset_reserve"] = [a.id, b.id]
        self.game.state["asset_deck"] = {"cards": [], "discard": []}
        self.game.save(update_fields=["state"])
        eff = {"steps": [{"op": "discard_reserve"}]}
        out = effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertEqual(out["log"][0].count, 2)
        self.assertEqual(self.game.state["asset_reserve"], [])
        self.assertEqual(self.game.state["asset_deck"]["discard"], [a.id, b.id])

    def test_fill_reserve_from_asset_deck(self):
        cards = [self._asset(92010 + i, f"Актив {i}", 1) for i in range(6)]
        self.game.state["asset_deck"] = {
            "cards": [c.id for c in cards], "discard": []}
        self.game.state["asset_reserve"] = []
        self.game.save(update_fields=["state"])
        eff = {"steps": [{"op": "fill_reserve", "count": 4}]}
        effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertEqual(
            self.game.state["asset_reserve"], [c.id for c in cards[:4]])
        self.assertEqual(
            self.game.state["asset_deck"]["cards"],
            [c.id for c in cards[4:]])

    # --- Откат разгаданной тайны (3007) ---

    def test_return_solved_mystery_moves_card_back(self):
        solved = Card.objects.create(
            external_id=93001, name="Тайна 1", card_type="Тайна", data={})
        self.game.state["mysteries"] = {
            "required": 3,
            "current": {"card_id": 93002, "name": "Тайна 2", "target": 3},
            "solved": [{"card_id": solved.id, "name": solved.name}],
        }
        self.game.state["mystery_deck"] = {
            "cards": [93003], "discard": [solved.id]}
        self.game.save(update_fields=["state"])
        eff = {"steps": [{"op": "return_solved_mystery", "count": 1}]}
        out = effects.apply_effect(
            self.game, eff, {"player_id": 1, "rng": random.Random(1)})
        self.assertEqual(out["log"][0].count, 1)
        self.assertEqual(self.game.state["mysteries"]["solved"], [])
        deck = self.game.state["mystery_deck"]
        self.assertIn(solved.id, deck["cards"])
        self.assertEqual(deck["discard"], [])

    # --- op=set_doom (3046) ---

    def test_set_doom_zero_awakens_ancient(self):
        eff = {"steps": [{"op": "set_doom", "value": 0}]}
        out = effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertEqual(self.game.state["doom"], 0)
        self.assertTrue(self.game.state["ancient_awakened"])
        self.assertTrue(out["log"][0].awakened)
        self.assertEqual(out["log"][0].delta, -15)

    def test_set_doom_to_value_clamps_at_zero(self):
        eff = {"steps": [{"op": "set_doom", "value": 3}]}
        effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertEqual(self.game.state["doom"], 3)
        self.assertFalse(self.game.state.get("ancient_awakened", False))

    # --- Удаление активов по цене (3048) ---

    def test_remove_assets_by_cost_from_deck_discard_and_reserve(self):
        cheap = self._asset(92101, "Дешёвый", 1)
        pricey = self._asset(92102, "Дорогой", 4)
        reserve_card = self._asset(92103, "Резервный", 3)
        self.game.state["asset_deck"] = {
            "cards": [cheap.id], "discard": [pricey.id]}
        self.game.state["asset_reserve"] = [reserve_card.id]
        self.game.save(update_fields=["state"])
        eff = {"steps": [{"op": "remove_assets_by_cost", "min_cost": 3}]}
        out = effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertEqual(out["log"][0].count, 2)
        self.assertEqual(self.game.state["asset_deck"]["cards"], [cheap.id])
        self.assertEqual(self.game.state["asset_deck"]["discard"], [])
        self.assertEqual(self.game.state["asset_reserve"], [])

    # --- Совместная трата улик (3007/3026) ---

    def _give_clue(self, pid: int, count: int = 1) -> None:
        self.inv(pid)["inventory"]["clues"] = [
            {"location_id": ""} for _ in range(count)]
        self.game.save(update_fields=["state"])

    def test_joint_optional_group_pays_clues(self):
        # 2 сыщика по 1 улике; цена 2 — платят оба (сначала ведущий)
        self._give_clue(1)
        self._give_clue(2)
        eff = {"steps": [
            {"op": "optional", "joint": True, "target": "self",
             "prompt": "Сыщики тратят улики?",
             "cost": {"clues": 2}, "steps": []}]}
        effects.apply_effect(self.game, eff, {"player_id": 1})
        pending = reactions.get_pending(self.game)
        self.assertTrue(pending.joint)
        reactions.resolve(self.game, 1, pending.id, apply=True)
        self.assertEqual(self.inv(1)["inventory"]["clues"], [])
        self.assertEqual(self.inv(2)["inventory"]["clues"], [])

    def test_joint_optional_skips_when_group_cannot_pay(self):
        # 2 сыщика, всего 1 улика — цена 2 не по карману: «иначе» сразу
        self.inv(2)["inventory"]["clues"] = []
        self.game.save(update_fields=["state"])
        self._give_clue(1)
        eff = {"steps": [
            {"op": "optional", "joint": True, "target": "self",
             "prompt": "Сыщики тратят улики?",
             "cost": {"clues": 2}, "steps": [],
             "else": [{"op": "modify_doom", "amount": 1}]}]}
        effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertIsNone(reactions.get_pending(self.game))
        self.assertEqual(self.game.state["doom"], 16)
        self.assertEqual(len(self.inv(1)["inventory"]["clues"]), 1)

    # --- for_each_investigator: локация сыщика ---

    def test_for_each_investigator_uses_own_location(self):
        self.game.state["world"] = {
            "arkham": {"type": "city", "decks": []},
            "london": {"type": "city", "decks": []},
        }
        self.game.state["monsters"] = [
            {"token_id": 1, "name": "Гуль", "location_id": "arkham",
             "toughness": 1},
            {"token_id": 2, "name": "Гуль", "location_id": "london",
             "toughness": 1},
        ]
        self.game.save(update_fields=["state"])
        eff = {"steps": [{"op": "for_each_investigator", "steps": [
            {"op": "choose_monster", "epic": False, "steps": [
                {"op": "remove_monster",
                 "token_id": "$choice.monster_token_id"}]}]}]}
        effects.apply_effect(self.game, eff, {"player_id": 1})
        # каждый сыщик сбросил монстра ИЗ СВОЕЙ локации
        self.assertEqual(self.game.state["monsters"], [])

    def test_for_each_investigator_no_monster_in_own_location(self):
        self.game.state["world"] = {
            "arkham": {"type": "city", "decks": []},
            "london": {"type": "city", "decks": []},
        }
        # оба сыщика в Аркхэме, монстр — в Лондоне
        self.game.state["investigators"]["2"]["location_id"] = "arkham"
        self.game.state["monsters"] = [
            {"token_id": 2, "name": "Гуль", "location_id": "london",
             "toughness": 1},
        ]
        self.game.save(update_fields=["state"])
        eff = {"steps": [{"op": "for_each_investigator", "steps": [
            {"op": "choose_monster", "epic": False, "steps": [
                {"op": "remove_monster",
                 "token_id": "$choice.monster_token_id"}]}]}]}
        effects.apply_effect(self.game, eff, {"player_id": 1})
        # у сыщика в Аркхэме монстров нет — его шаг пропущен
        self.assertEqual(
            [m["token_id"] for m in self.game.state["monsters"]], [2])

    # --- «закрыть врата → прекратить слух» (3044) ---

    def _close_gate_rumor(self) -> Card:
        card = Card.objects.create(
            external_id=94001, name="Расколотая реальность",
            card_type="Карта Мифа", data={"meta": {}},
            effect={"trigger": "passive",
                    "steps": [{"op": "close_gate_ends_rumor"}]})
        self._ongoing(card.id, card.name)
        return card

    def test_close_gate_ends_rumor_of_contact(self):
        card = self._close_gate_rumor()
        self.game.state["gates"] = [
            {"location_id": "arkham", "symbol": "зелёный"}]
        self.game.save(update_fields=["state"])
        eff = {"steps": [{"op": "close_gate"}]}
        out = effects.apply_effect(
            self.game, eff,
            {"player_id": 1, "location": "arkham",
             "ongoing_card_id": card.id})
        entry = out["log"][0]
        self.assertTrue(entry.ended_rumor)
        self.assertFalse(entry.removed)
        # врата на месте, слух прекращён
        self.assertEqual(len(self.game.state["gates"]), 1)
        self.assertEqual(self.game.state["rumors"], [])

    def test_close_gate_without_rumor_context_closes_gate(self):
        self._close_gate_rumor()
        self.game.state["gates"] = [
            {"location_id": "arkham", "symbol": "зелёный"}]
        self.game.save(update_fields=["state"])
        eff = {"steps": [{"op": "close_gate"}]}
        out = effects.apply_effect(
            self.game, eff, {"player_id": 1, "location": "arkham"})
        self.assertTrue(out["log"][0].removed)
        self.assertFalse(out["log"][0].ended_rumor)
        self.assertEqual(self.game.state["gates"], [])
        self.assertEqual(len(self.game.state["rumors"]), 1)
