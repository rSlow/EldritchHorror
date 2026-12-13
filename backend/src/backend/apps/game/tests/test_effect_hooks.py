"""Тесты подключения эффектов к действиям/бою (effect_hooks + actions/combat)."""

from __future__ import annotations

from django.test import TestCase

from apps.game.engine import actions, combat, effect_hooks
from apps.game.models import Card, Game
from apps.game.tests.test_helpers import make_condition_cards, condition_deck
from apps.users.models import User


class HookTestBase(TestCase):
    def setUp(self):
        self.host = User.objects.create_user(email="h@test.ru", password="x")
        self.game = Game.objects.create(code="HOOK01", host=self.host, max_players=4)
        self.game.state = {
            "investigators": {"1": self._inv("arkham")},
            "monsters": [],
            "clues_on_board": [],
            "doom": 15,
            "turn": {"phase": "action", "active_player_id": 1,
                     "actions_done": [], "passed": []},
            "world": {
                "arkham": {"id": "arkham", "type": "city"},
            },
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
            "defeated": False, "delayed": False, "local_actions_used": [],
        }

    def inv(self, pid=1):
        return self.game.state["investigators"][str(pid)]

    def _card(self, ext_id, effect, card_type="Актив", cost=0):
        return Card.objects.create(
            external_id=ext_id, name=f"Карта {ext_id}", card_type=card_type,
            cost=cost, effect=effect,
        )

    class FixedRng:
        """rng, всегда выдающий 6 (успех) — для детерминированных проверок."""

        def randint(self, a, b):
            return 6


class ApplyCardEffectTests(HookTestBase):
    def test_apply_card_effect_runs(self):
        card = self._card(9001, {"trigger": "on_acquire", "steps": [
            {"op": "gain", "target": "self", "clues": 1}]})
        res = effect_hooks.apply_card_effect(
            self.game, card, player_id=1, trigger="on_acquire")
        self.assertTrue(res.applied)
        self.assertEqual(len(self.inv()["inventory"]["clues"]), 3)

    def test_trigger_mismatch_skips(self):
        card = self._card(9002, {"trigger": "on_play", "steps": [
            {"op": "gain", "target": "self", "clues": 1}]})
        res = effect_hooks.apply_card_effect(
            self.game, card, player_id=1, trigger="on_acquire")
        self.assertFalse(res.applied)
        self.assertEqual(len(self.inv()["inventory"]["clues"]), 2)

    def test_empty_effect_skips(self):
        card = self._card(9003, {})
        res = effect_hooks.apply_card_effect(self.game, card, player_id=1)
        self.assertFalse(res.applied)

    def test_effect_error_captured(self):
        card = self._card(9004, {"trigger": "on_acquire", "steps": [
            {"op": "spend", "target": "self", "clues": 99}]})
        res = effect_hooks.apply_card_effect(
            self.game, card, player_id=1, trigger="on_acquire")
        self.assertFalse(res.applied)
        self.assertIsNotNone(res.error)


class InventoryTriggerTests(HookTestBase):
    def test_on_rest_trigger(self):
        card = self._card(9010, {"trigger": "on_rest", "steps": [
            {"op": "gain", "target": "self", "clues": 1}]}, card_type="Состояние")
        self.inv()["inventory"]["conditions"].append(
            {"card_id": card.id, "name": card.name, "side": 0})
        res = effect_hooks.apply_inventory_trigger(self.game, 1, "on_rest")
        self.assertEqual(res.applied, [card.id])
        self.assertEqual(len(self.inv()["inventory"]["clues"]), 3)

    def test_trigger_not_matching_skipped(self):
        card = self._card(9011, {"trigger": "on_combat", "steps": [
            {"op": "gain", "target": "self", "clues": 1}]}, card_type="Состояние")
        self.inv()["inventory"]["conditions"].append(
            {"card_id": card.id, "name": card.name, "side": 0})
        res = effect_hooks.apply_inventory_trigger(self.game, 1, "on_rest")
        self.assertEqual(res.applied, [])
        self.assertEqual(len(self.inv()["inventory"]["clues"]), 2)

    def test_back_side_trigger(self):
        # Двусторонняя карта: на обороте триггер on_rest
        card = self._card(9012, {
            "front": {"trigger": "passive", "steps": []},
            "back": {"trigger": "on_rest", "steps": [
                {"op": "gain", "target": "self", "clues": 1}]},
        }, card_type="Состояние")
        self.inv()["inventory"]["conditions"].append(
            {"card_id": card.id, "name": card.name, "side": 1})
        res = effect_hooks.apply_inventory_trigger(self.game, 1, "on_rest")
        self.assertEqual(res.applied, [card.id])
        self.assertEqual(len(self.inv()["inventory"]["clues"]), 3)


class RestActionEffectTests(HookTestBase):
    def test_rest_applies_on_rest_effect(self):
        card = self._card(9020, {"trigger": "on_rest", "steps": [
            {"op": "gain", "target": "self", "clues": 1}]}, card_type="Состояние")
        self.inv()["inventory"]["conditions"].append(
            {"card_id": card.id, "name": card.name, "side": 0})
        res = actions.do_rest(self.game, 1)
        self.assertIsNotNone(res.effects)
        self.assertEqual(len(self.inv()["inventory"]["clues"]), 3)
        # Базовое восстановление тоже сработало
        self.assertEqual(self.inv()["health"], 4)


class AcquireActionEffectTests(HookTestBase):
    def _reserve(self, *cards):
        self.game.state["asset_reserve"] = [c.id for c in cards]
        self.game.save(update_fields=["state"])

    def test_acquire_applies_on_acquire_and_discards_service(self):
        # Услуга: восстановить здоровье до предела и сбросить себя
        card = self._card(9030, {"trigger": "on_acquire", "steps": [
            {"op": "restore", "target": "self", "health": 99, "sanity": 99},
            {"op": "discard_self"},
        ]}, cost=1)
        self._reserve(card)
        # Общение=3 → money=3, цена 1 — хватает
        res = actions.do_acquire(self.game, 1, buy_card_ids=[card.id], rng=self.FixedRng())
        self.assertEqual(self.inv()["health"], 5)
        self.assertEqual(self.inv()["sanity"], 5)
        # Карта-услуга сброшена из инвентаря
        self.assertEqual(len(self.inv()["inventory"]["assets"]), 0)
        self.assertTrue(res.effects)

    def test_acquire_keeps_card_without_discard_self(self):
        card = self._card(9031, {"trigger": "on_acquire", "steps": [
            {"op": "gain", "target": "self", "clues": 1}]}, cost=1)
        self._reserve(card)
        actions.do_acquire(self.game, 1, buy_card_ids=[card.id], rng=self.FixedRng())
        self.assertEqual(len(self.inv()["inventory"]["assets"]), 1)
        self.assertEqual(len(self.inv()["inventory"]["clues"]), 3)


class CombatEffectTests(HookTestBase):
    def _add_monster(self, token_id, location, toughness=5):
        self.game.state["monsters"].append({
            "token_id": token_id, "name": "Гуль", "location_id": location,
            "toughness": toughness, "current_health": 0,
            "horror": None, "damage": None, "epic": False, "abilities": [],
        })
        self.game.save(update_fields=["state"])

    def test_combat_effect_damages_monster(self):
        self._add_monster(7, "arkham", toughness=5)
        card = self._card(9040, {"trigger": "on_combat", "steps": [
            {"op": "damage_monster", "token_id": "$ctx.monster_token_id",
             "amount": 2}]}, card_type="Актив")
        self.inv()["inventory"]["assets"].append(
            {"card_id": card.id, "name": card.name, "side": 0})
        res = combat.fight_monster(self.game, 1, 7)
        self.assertIsNotNone(res.effects)
        m = self.game.state["monsters"][0]
        self.assertEqual(m["current_health"], 2)

    def test_combat_effect_defeats_monster_early(self):
        self._add_monster(7, "arkham", toughness=2)
        card = self._card(9041, {"trigger": "on_combat", "steps": [
            {"op": "damage_monster", "token_id": "$ctx.monster_token_id",
             "amount": 2}]}, card_type="Актив")
        self.inv()["inventory"]["assets"].append(
            {"card_id": card.id, "name": card.name, "side": 0})
        res = combat.fight_monster(self.game, 1, 7)
        self.assertTrue(res.monster_defeated)
        self.assertEqual(len(self.game.state["monsters"]), 0)


class SpecialPlayTests(HookTestBase):
    """Особое действие: розыгрыш карты с пометкой «Действие:» (on_play)."""

    def _add_monster(self, token_id, location, toughness=5):
        self.game.state["monsters"].append({
            "token_id": token_id, "name": "Гуль", "location_id": location,
            "toughness": toughness, "current_health": 0,
            "horror": None, "damage": None, "epic": False, "abilities": [],
        })
        self.game.save(update_fields=["state"])

    def test_special_without_card_is_noop(self):
        res = actions.do_special(self.game, 1)
        self.assertFalse(res.applied)

    def test_special_plays_card_on_play(self):
        # Заклинание: при успехе проверки Знания монстр теряет 2 здоровья
        card = self._card(9050, {"trigger": "on_play", "steps": [
            {"op": "check", "skill": "Знания",
             "then": [{"op": "damage_monster",
                       "token_id": "$ctx.monster_token_id", "amount": 2}]},
        ]}, card_type="Заклинание")
        self.inv()["inventory"]["spells"].append(
            {"card_id": card.id, "name": card.name, "side": 0})
        self._add_monster(7, "arkham", toughness=5)
        res = actions.do_special(
            self.game, 1, card_id=card.id, monster_token_id=7,
            rng=self.FixedRng())
        self.assertTrue(res.applied)
        self.assertEqual(self.game.state["monsters"][0]["current_health"], 2)

    def test_special_card_not_in_inventory_raises(self):
        card = self._card(9051, {"trigger": "on_play", "steps": [
            {"op": "gain", "target": "self", "clues": 1}]}, card_type="Заклинание")
        with self.assertRaises(actions.ActionError):
            actions.do_special(self.game, 1, card_id=card.id)

    def test_special_uses_back_side(self):
        # Двусторонняя карта: на обороте другой эффект
        card = self._card(9052, {
            "front": {"trigger": "on_play", "steps": [
                {"op": "gain", "target": "self", "clues": 1}]},
            "back": {"trigger": "on_play", "steps": [
                {"op": "gain", "target": "self", "clues": 5}]},
        }, card_type="Заклинание")
        self.inv()["inventory"]["spells"].append(
            {"card_id": card.id, "name": card.name, "side": 1})
        actions.do_special(self.game, 1, card_id=card.id)
        self.assertEqual(len(self.inv()["inventory"]["clues"]), 7)

    def test_special_discard_self_removes_card(self):
        card = self._card(9053, {"trigger": "on_play", "steps": [
            {"op": "gain", "target": "self", "clues": 1},
            {"op": "discard_self"},
        ]}, card_type="Заклинание")
        self.inv()["inventory"]["spells"].append(
            {"card_id": card.id, "name": card.name, "side": 0})
        actions.do_special(self.game, 1, card_id=card.id)
        self.assertEqual(len(self.inv()["inventory"]["spells"]), 0)
