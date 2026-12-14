"""Тесты пассивок/действий сыщиков: Чарли Кейн (12) и Боб Дженкинс (45)."""

from __future__ import annotations

import io
import json
import random

from apps.game.engine import (
    actions, combat, effect_hooks, effects, phases, reactions,
)
from apps.game.engine.actions import AcquirePayload, TradeItem
from apps.game.models import Card, Player
from apps.game.tests.test_actions import ActionsTestBase
from apps.users.models import User


class InvestigatorAbilitiesTests(ActionsTestBase):
    def _sheet(self, idx: int, effect: dict) -> Card:
        card = Card.objects.create(
            external_id=98000 + idx, name=f"Лист {idx}",
            card_type="Лист сыщика", effect=effect)
        self.inv(idx)["card_id"] = card.id
        self.game.save(update_fields=["state"])
        return card

    def _asset(self, ext_id, name="Вещь", cost=1, effect=None):
        return Card.objects.create(
            external_id=ext_id, name=name, card_type="Актив", cost=cost,
            data={"meta": {}}, effect=effect or {})

    def _set_reserve(self, ids, deck_ids=()):
        self.game.state["asset_reserve"] = list(ids)
        self.game.state["asset_deck"] = {
            "cards": list(deck_ids), "discard": []}
        self.game.save(update_fields=["state"])

    def _rng(self, value=6):
        rng = random.Random()
        rng.randint = lambda a, b: value
        return rng

    def _add_third_player(self):
        user = User.objects.create_user(email="a2@test.ru", password="x")
        player = Player.objects.create(
            game=self.game, user=user, seat_order=2)
        self.game.state["investigators"][str(player.id)] = self._inv("arkham")
        self.game.save(update_fields=["state"])
        return player

    def _apply(self, steps):
        return effects.apply_effect(
            self.game, {"steps": steps},
            {"player_id": self.players[0].id})

    # --- Боб Дженкинс: скидка в резерве (modify_cost) ---

    def test_bob_discount_in_reserve(self):
        self._sheet(0, {
            "trigger": "on_start", "steps": [],
            "extra": [{"trigger": "passive", "steps": [
                {"op": "modify_cost", "amount": -1, "min": 1}]}],
        })
        pricey = self._asset(98101, "Реликвия", cost=4)
        self._set_reserve([pricey.id])
        res = actions.do_acquire(
            self.game, self.players[0].id,
            buy_card_ids=[pricey.id], rng=self._rng(6))
        item = res.purchased[0]
        self.assertEqual(item.base_cost, 4)
        self.assertEqual(item.cost, 3)
        self.assertEqual(res.spent, 3)

    def test_bob_discount_min_one(self):
        self._sheet(0, {
            "trigger": "on_start", "steps": [],
            "extra": [{"trigger": "passive", "steps": [
                {"op": "modify_cost", "amount": -1, "min": 1}]}],
        })
        cheap = self._asset(98102, "Камень", cost=1)
        self._set_reserve([cheap.id])
        res = actions.do_acquire(
            self.game, self.players[0].id,
            buy_card_ids=[cheap.id], rng=self._rng(6))
        self.assertEqual(res.purchased[0].cost, 1)
        self.assertEqual(res.purchased[0].base_cost, 1)

    # --- Чарли Кейн: подарки купленных активов (acquire_gift) ---

    def test_charlie_gift_to_other_investigator(self):
        self._sheet(0, {
            "trigger": "on_start", "steps": [],
            "extra": [{"trigger": "passive",
                       "steps": [{"op": "acquire_gift"}]}],
        })
        clue_asset = self._asset(
            98103, "Подарок", cost=1,
            effect={"trigger": "on_acquire", "steps": [
                {"op": "gain", "target": "self", "clues": 1}]})
        service = self._asset(
            98104, "Услуга", cost=1,
            effect={"trigger": "on_acquire", "steps": [
                {"op": "discard_self"}]})
        self._set_reserve([clue_asset.id, service.id])
        p1 = self.players[1].id
        res = actions.do_acquire(
            self.game, self.players[0].id,
            buy_card_ids=[clue_asset.id, service.id],
            recipients={clue_asset.id: p1, service.id: p1},
            rng=self._rng(6),
        )
        self.assertEqual([i.recipient_id for i in res.purchased], [p1, p1])
        names = [a["name"] for a in self.inv(1)["inventory"]["assets"]]
        self.assertEqual(names, ["Подарок"])
        self.assertEqual(len(self.inv(1)["inventory"]["clues"]), 3)
        self.assertEqual(len(self.inv(0)["inventory"]["clues"]), 2)
        self.assertEqual(self.inv(0)["inventory"]["assets"], [])

    def test_gift_requires_passive(self):
        asset = self._asset(98105, "Вещь", cost=1)
        self._set_reserve([asset.id])
        with self.assertRaises(actions.ActionError):
            actions.do_acquire(
                self.game, self.players[0].id,
                buy_card_ids=[asset.id],
                recipients={asset.id: self.players[1].id},
                rng=self._rng(6),
            )

    # --- Чарли Кейн: действие «дать другому сыщику доп. действие» ---

    def test_charlie_action_grants_extra_action(self):
        third = self._add_third_player()
        self._sheet(0, {
            "trigger": "on_start", "steps": [],
            "extra": [{"trigger": "on_play", "steps": [
                {"op": "choose_player", "steps": [
                    {"op": "grant_action", "target": "$choice.player_id"},
                ]},
            ]}],
        })
        res = actions.do_special(self.game, self.players[0].id)
        self.assertTrue(res.applied)
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "player")
        self.assertEqual(
            sorted(int(x) for x in pending.options),
            sorted([self.players[1].id, third.id]))
        target_id = self.players[1].id
        reactions.resolve(self.game, self.players[0].id, pending.id,
                          apply=True, choice={"player_id": target_id})
        # Активный всё ещё Чарли, но цель может действовать вне очереди
        turn = phases.get_turn_state(self.game)
        self.assertEqual(turn.active_player_id, self.players[0].id)
        entries = turn.granted_actions.get(target_id) or []
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0].action, None)
        phases.register_action(self.game, target_id, "rest")
        turn = phases.get_turn_state(self.game)
        self.assertNotIn(target_id, turn.granted_actions)
        self.assertEqual(turn.active_player_id, self.players[0].id)
        with self.assertRaises(phases.PhaseError):
            phases.register_action(self.game, target_id, "acquire")

    def test_charlie_action_single_option_no_pending(self):
        self._sheet(0, {
            "trigger": "on_start", "steps": [],
            "extra": [{"trigger": "on_play", "steps": [
                {"op": "choose_player", "steps": [
                    {"op": "grant_action", "target": "$choice.player_id"},
                ]},
            ]}],
        })
        res = actions.do_special(self.game, self.players[0].id)
        self.assertTrue(res.applied)
        self.assertIsNone(reactions.get_pending(self.game))
        turn = phases.get_turn_state(self.game)
        entries = turn.granted_actions.get(self.players[1].id) or []
        self.assertEqual(len(entries), 1)

    def test_charlie_action_once_per_round(self):
        self._sheet(0, {
            "trigger": "on_start", "steps": [],
            "extra": [{"trigger": "on_play", "steps": [
                {"op": "choose_player", "steps": [
                    {"op": "grant_action", "target": "$choice.player_id"},
                ]},
            ]}],
        })
        actions.do_special(self.game, self.players[0].id)
        with self.assertRaises(actions.ActionError):
            actions.do_special(self.game, self.players[0].id)

    def test_grant_action_deferred_without_target(self):
        res = effects.apply_effect(
            self.game,
            {"steps": [{"op": "grant_action", "target": "other"}]},
            {"player_id": self.players[0].id})
        self.assertTrue(res["log"][0].deferred)

    # --- Боб Дженкинс: обмен в любой локации (trade_anywhere) ---

    def test_bob_trade_anywhere(self):
        self._sheet(0, {
            "trigger": "on_start", "steps": [],
            "extra": [{"trigger": "passive",
                       "steps": [{"op": "trade_anywhere"}]}],
        })
        self.inv(1)["location_id"] = "london"
        item = self._asset(98106, "Вещь", cost=1)
        self.inv(0)["inventory"]["assets"].append(
            {"card_id": item.id, "name": item.name, "side": 0})
        self.game.save(update_fields=["state"])
        actions.do_trade(
            self.game, self.players[0].id,
            to_player_id=self.players[1].id,
            items=[TradeItem(type="asset", value=item.id)],
        )
        self.assertEqual(
            self.inv(1)["inventory"]["assets"][0]["card_id"], item.id)

    def test_trade_anywhere_requires_passive(self):
        self.inv(1)["location_id"] = "london"
        item = self._asset(98107, "Вещь", cost=1)
        self.inv(0)["inventory"]["assets"].append(
            {"card_id": item.id, "name": item.name, "side": 0})
        self.game.save(update_fields=["state"])
        with self.assertRaises(actions.ActionError):
            actions.do_trade(
                self.game, self.players[0].id,
                to_player_id=self.players[1].id,
                items=[TradeItem(type="asset", value=item.id)],
            )


    # --- Дженни Барнс: acquire с +2 Общение на выданное действие ---

    def _jenny_sheet(self):
        return self._sheet(0, {
            "trigger": "on_start", "steps": [],
            "extra": [{"trigger": "on_play", "steps": [
                {"op": "choose_player", "exclude_self": False,
                 "location_type": "city", "steps": [
                     {"op": "grant_action", "target": "$choice.player_id",
                      "action": "acquire", "skill": "Общение",
                      "modifier": 2},
                 ]},
            ]}],
        })

    def test_jenny_grants_acquire_with_bonus(self):
        self._jenny_sheet()
        res = actions.do_special(self.game, self.players[0].id)
        self.assertTrue(res.applied)
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "player")
        self.assertEqual(
            sorted(int(x) for x in pending.options),
            sorted([self.players[0].id, self.players[1].id]))
        target = self.players[1].id
        reactions.resolve(
            self.game, self.players[0].id, pending.id, apply=True,
            choice={"player_id": target})
        turn = phases.get_turn_state(self.game)
        entries = turn.granted_actions.get(target) or []
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0].action, "acquire")
        self.assertEqual(entries[0].skill, "Общение")
        self.assertEqual(entries[0].modifier, 2)
        # Другое действие кредит не тратит (ограничение acquire)
        with self.assertRaises(phases.PhaseError):
            actions.perform_action(
                self.game, target, "rest", actions.RestPayload())
        out = actions.perform_action(
            self.game, target, "acquire", AcquirePayload(),
            rng=self._rng(1))
        # Общение 3 + 2 = 5 кубиков; модификатор откатился после действия
        self.assertEqual(len(out.check.rolls), 5)
        self.assertEqual(self.inv(1)["skill_modifiers"]["Общение"], 0)
        self.assertIsNone(
            phases.get_turn_state(self.game).granted_actions.get(target))

    def test_jenny_city_filter_and_self_grant(self):
        self._jenny_sheet()
        self.inv(1)["location_id"] = "amazon"  # глушь — не город
        self.game.save(update_fields=["state"])
        res = actions.do_special(self.game, self.players[0].id)
        self.assertTrue(res.applied)
        # В городе только сама Дженни — единственный вариант, без вопроса
        self.assertIsNone(reactions.get_pending(self.game))
        entries = (
            phases.get_turn_state(self.game)
            .granted_actions.get(self.players[0].id) or []
        )
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0].action, "acquire")
        out = actions.perform_action(
            self.game, self.players[0].id, "acquire", AcquirePayload(),
            rng=self._rng(1))
        self.assertEqual(len(out.check.rolls), 5)
        self.assertEqual(self.inv(0)["skill_modifiers"]["Общение"], 0)


    # --- Core-пассивки: хуки проверок и простые действия ---

    def _markup_sheet(self, idx: int, ext_id: int) -> Card:
        data = json.load(io.open(
            "data/effects/investigators.json", encoding="utf-8"))
        return self._sheet(idx, data[str(ext_id)])

    def test_leo_wild_bonus_and_check_log(self):
        self._markup_sheet(1, 5)  # Лео у игрока 1
        self.inv(0)["location_id"] = "amazon"
        self.inv(1)["location_id"] = "amazon"
        self.game.save(update_fields=["state"])
        self.assertEqual(
            effect_hooks.investigator_check_bonus(
                self.game, self.players[0].id, "Сила"), 1)
        res = effects.apply_effect(
            self.game,
            {"steps": [{"op": "check", "skill": "Сила", "then": []}]},
            {"player_id": self.players[0].id, "rng": self._rng(1)})
        self.assertEqual(res["log"][0].dice_count, 3)  # Сила 2 + 1
        self.inv(0)["location_id"] = "arkham"
        self.inv(1)["location_id"] = "arkham"
        self.game.save(update_fields=["state"])
        self.assertEqual(
            effect_hooks.investigator_check_bonus(
                self.game, self.players[0].id, "Сила"), 0)

    def test_silas_sea_bonus(self):
        self.game.state["world"]["sea-zone"] = {
            "id": "sea-zone", "type": "sea"}
        self._markup_sheet(1, 10)  # Силиас у игрока 1
        self.inv(0)["location_id"] = "sea-zone"
        self.inv(1)["location_id"] = "sea-zone"
        self.game.save(update_fields=["state"])
        self.assertEqual(
            effect_hooks.investigator_check_bonus(
                self.game, self.players[0].id, "Воля"), 1)

    def test_jim_combat_bonus_only(self):
        from unittest import mock

        self._markup_sheet(1, 2)  # Джим у игрока 1
        self.assertEqual(
            effect_hooks.investigator_check_bonus(
                self.game, self.players[0].id, "Воля", combat=False), 0)
        self.game.state["monsters"].append({
            "token_id": 7, "name": "Гуль", "location_id": "arkham",
            "toughness": 99, "current_health": 0,
            "horror": {"skill": "Воля", "modifier": 0, "amount": 1},
            "damage": None, "epic": False, "abilities": [],
        })
        self.game.save(update_fields=["state"])
        captured = []
        real = combat.roll_check

        def spy(skill_value, **kw):
            captured.append(skill_value)
            return real(skill_value, **kw)

        with mock.patch("apps.game.engine.combat.roll_check",
                        side_effect=spy):
            combat.fight_monster(
                self.game, self.players[0].id, 7, rng=self._rng(1))
        self.assertEqual(captured[0], 3)  # Воля 2 + 1 (Джим)

    def test_jim_action_restores_sanity_in_location(self):
        self._markup_sheet(0, 2)  # Джим — игрок 0
        third = self._add_third_player()
        self.inv(1)["sanity"] = 1
        self.game.state["investigators"][str(third.id)]["location_id"] = (
            "london")
        self.inv(0)["sanity"] = 1
        self.game.save(update_fields=["state"])
        actions.do_special(self.game, self.players[0].id)
        self.assertEqual(self.inv(0)["sanity"], 2)
        self.assertEqual(self.inv(1)["sanity"], 2)
        self.assertEqual(
            self.game.state["investigators"][str(third.id)]["sanity"], 3)


    def test_diana_caps_horror(self):
        self._markup_sheet(0, 3)  # Диана
        self.inv(0)["sanity"] = 3
        self.game.state["monsters"].append({
            "token_id": 7, "name": "Гуль", "location_id": "arkham",
            "toughness": 99, "current_health": 0,
            "horror": {"skill": "Воля", "modifier": 0, "amount": 4},
            "damage": None, "epic": False, "abilities": [],
        })
        self.game.save(update_fields=["state"])
        res = combat.fight_monster(
            self.game, self.players[0].id, 7, rng=self._rng(1))
        self.assertEqual(res.horror.sanity_lost, 1)
        self.assertEqual(self.inv(0)["sanity"], 2)

    def test_mark_cannot_be_delayed(self):
        self._markup_sheet(0, 8)  # Марк
        res = effects.apply_effect(
            self.game, {"steps": [{"op": "delay", "target": "self"}]},
            {"player_id": self.players[0].id})
        self.assertTrue(res["log"][0].prevented)
        self.assertFalse(self.inv(0)["delayed"])
        plain = Card.objects.create(
            external_id=98200, name="Без пассивки",
            card_type="Лист сыщика",
            effect={"trigger": "on_start", "steps": []})
        self.inv(0)["card_id"] = plain.id
        self.game.save(update_fields=["state"])
        res = effects.apply_effect(
            self.game, {"steps": [{"op": "delay", "target": "self"}]},
            {"player_id": self.players[0].id})
        self.assertFalse(res["log"][0].prevented)
        self.assertTrue(self.inv(0)["delayed"])

    def test_lili_double_improve(self):
        self._markup_sheet(0, 6)  # Лили
        self._apply([{"op": "improve_skill", "target": "self",
                      "skill": "Воля", "amount": 1}])
        self.assertEqual(self.inv(0)["skill_modifiers"]["Воля"], 2)
        self._apply([{"op": "improve_skill", "target": "self"}])
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.amount, 2)
        reactions.resolve(self.game, self.players[0].id, pending.id,
                          apply=True, choice={"skill": "Знания"})
        self.assertEqual(self.inv(0)["skill_modifiers"]["Знания"], 2)

    def test_trish_action_gains_clue_if_none(self):
        self._markup_sheet(0, 11)  # Триш
        self.inv(0)["inventory"]["clues"] = []
        self.game.save(update_fields=["state"])
        actions.do_special(self.game, self.players[0].id)
        self.assertEqual(len(self.inv(0)["inventory"]["clues"]), 1)
        # Раз в раунд: сбрасываем отметку и пробуем снова — улика уже есть
        state = effects.load_game_state(self.game)
        state.special_actions_used = []
        effects.save_game_state(self.game, state)
        actions.do_special(self.game, self.players[0].id)
        self.assertEqual(len(self.inv(0)["inventory"]["clues"]), 1)

