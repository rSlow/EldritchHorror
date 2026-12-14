"""Тесты пассивок/действий сыщиков: Чарли Кейн (12) и Боб Дженкинс (45)."""

from __future__ import annotations

import random

from apps.game.engine import actions, effects, phases, reactions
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

