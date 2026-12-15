"""Тесты пассивок/действий сыщиков: Чарли Кейн (12) и Боб Дженкинс (45)."""

from __future__ import annotations

import io
import json
import random

from apps.game.engine import (
    actions, combat, effect_hooks, effects, phases, reactions,
)
from apps.game.engine.actions import AcquirePayload, TradeItem
from apps.game.engine.options import option_id
from apps.game.engine.state_models import Choice
from apps.game.models import Card, Player
from apps.game.tests.test_actions import ActionsTestBase
from apps.game.tests.test_helpers import (
    decline_check_reroll,
    finish_action,
    finish_combat,
    finish_perform_action,
)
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
        out = finish_perform_action(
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
        out = finish_perform_action(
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
        from apps.game.engine import dice as dice_mod

        real = dice_mod.roll_dice

        def spy(count, rng=None):
            captured.append(count)
            return real(count, rng)

        with mock.patch("apps.game.engine.dice.roll_dice",
                        side_effect=spy):
            combat.fight_monster(
                self.game, self.players[0].id, 7, rng=self._rng(1))
        decline_check_reroll(self.game)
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
        res = finish_combat(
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



class CoreAbilitiesPart2Tests(ActionsTestBase):
    """Действия core-сыщиков: Диана, Жаклин, Лео, Лили, Марк, Норман, Сайлас."""

    def setUp(self):
        super().setUp()
        self._sheet_seq = 0

    def _sheet(self, idx: int, ext_id: int) -> Card:
        data = json.load(io.open(
            "data/effects/investigators.json", encoding="utf-8"))
        self._sheet_seq += 1
        card = Card.objects.create(
            external_id=98900 + self._sheet_seq,
            name=f"Лист {idx}", card_type="Лист сыщика",
            effect=data[str(ext_id)])
        self.inv(idx)["card_id"] = card.id
        self.game.save(update_fields=["state"])
        return card

    def _monster(
        self, token_id: int, *, name: str = "Гуль", location: str = "arkham",
        epic: bool = False, toughness: int = 5,
    ) -> None:
        self.game.state["monsters"].append({
            "token_id": token_id, "name": name, "location_id": location,
            "toughness": toughness, "current_health": 0,
            "horror": None, "damage": None, "epic": epic, "abilities": [],
        })
        self.game.save(update_fields=["state"])

    def _rng(self, value: int = 6):
        rng = random.Random()
        rng.randint = lambda a, b: value
        return rng

    def _ally(self, ext_id: int, name: str = "Друг") -> Card:
        return Card.objects.create(
            external_id=ext_id, name=name, card_type="Актив",
            subtype="Союзник — Персонаж", cost=1, data={"meta": {}},
            effect={})

    def _set_sources(self, reserve=(), deck=(), discard=()) -> None:
        self.game.state["asset_reserve"] = list(reserve)
        self.game.state["asset_deck"] = {
            "cards": list(deck), "discard": list(discard)}
        self.game.save(update_fields=["state"])

    # --- Диана Стэнли (3): сброс монстров / перемещение культиста ---

    def test_diana_action_discards_all_monsters_but_epic(self):
        self._sheet(0, 3)
        self._monster(7, name="Культист")
        self._monster(8, name="Гуль")
        self._monster(9, name="Ктулху", epic=True)
        res = actions.do_special(self.game, self.players[0].id)
        self.assertTrue(res.applied)
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "optional")
        reactions.resolve(
            self.game, self.players[0].id, pending.id, apply=True)
        names = [m["name"] for m in self.game.state["monsters"]]
        self.assertEqual(names, ["Ктулху"])

    def test_diana_action_needs_cultist(self):
        self._sheet(0, 3)
        self._monster(7, name="Гуль")
        actions.do_special(self.game, self.players[0].id)
        self.assertIsNone(reactions.get_pending(self.game))
        self.assertEqual(len(self.game.state["monsters"]), 1)

    def test_diana_moves_single_cultist_to_any_location(self):
        self._sheet(0, 3)
        self._monster(7, name="Культист")
        actions.do_special(self.game, self.players[0].id)
        opt = reactions.get_pending(self.game)
        self.assertEqual(opt.kind, "optional")
        reactions.resolve(
            self.game, self.players[0].id, opt.id, apply=False)
        loc_pending = reactions.get_pending(self.game)
        self.assertEqual(loc_pending.kind, "location")
        self.assertEqual(sorted(loc_pending.options), ["amazon", "london"])
        reactions.resolve(
            self.game, self.players[0].id, loc_pending.id,
            apply=True, location="london")
        self.assertEqual(
            self.game.state["monsters"][0]["location_id"], "london")

    def test_diana_choose_monster_when_several_cultists(self):
        self._sheet(0, 3)
        self._monster(7, name="Культист")
        self._monster(8, name="Культист")
        actions.do_special(self.game, self.players[0].id)
        opt = reactions.get_pending(self.game)
        reactions.resolve(
            self.game, self.players[0].id, opt.id, apply=False)
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "monster")
        self.assertEqual(sorted(pending.options), ["7", "8"])
        with self.assertRaises(reactions.ReactionError):
            reactions.resolve(
                self.game, self.players[0].id, pending.id, apply=True,
                choice={"monster_token_id": 999})
        reactions.resolve(
            self.game, self.players[0].id, pending.id, apply=True,
            choice={"monster_token_id": 8})
        loc_pending = reactions.get_pending(self.game)
        self.assertEqual(loc_pending.kind, "location")
        reactions.resolve(
            self.game, self.players[0].id, loc_pending.id,
            apply=True, location="london")
        moved = [
            m["token_id"] for m in self.game.state["monsters"]
            if m["location_id"] == "london"
        ]
        self.assertEqual(moved, [8])

    # --- Марк Хэрриган (8): вы и монстр теряете по 1 здоровью ---

    def test_mark_action_loses_health_and_damages_chosen_monster(self):
        self._sheet(0, 8)
        self._monster(7)
        self._monster(8)
        actions.do_special(self.game, self.players[0].id)
        self.assertEqual(self.inv(0)["health"], 2)
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "monster")
        self.assertEqual(sorted(pending.options), ["7", "8"])
        reactions.resolve(
            self.game, self.players[0].id, pending.id, apply=True,
            choice={"monster_token_id": 8})
        monsters = {m["token_id"]: m for m in self.game.state["monsters"]}
        self.assertEqual(monsters[8]["current_health"], 1)
        self.assertEqual(monsters[7]["current_health"], 0)

    def test_mark_action_single_monster_auto(self):
        self._sheet(0, 8)
        self._monster(7)
        actions.do_special(self.game, self.players[0].id)
        self.assertEqual(self.inv(0)["health"], 2)
        self.assertIsNone(reactions.get_pending(self.game))
        self.assertEqual(self.game.state["monsters"][0]["current_health"], 1)

    def test_mark_action_without_monsters_only_loses_health(self):
        self._sheet(0, 8)
        actions.do_special(self.game, self.players[0].id)
        self.assertEqual(self.inv(0)["health"], 2)
        self.assertIsNone(reactions.get_pending(self.game))

    # --- Лили Чен (6): обмен здоровья и рассудка ---

    def test_lili_action_health_to_sanity(self):
        self._sheet(0, 6)
        actions.do_special(
            self.game, self.players[0].id,
            choice=Choice(source="health", amount=2))
        inv = self.inv(0)
        self.assertEqual(inv["health"], 1)
        self.assertEqual(inv["sanity"], 5)

    def test_lili_action_sanity_to_health(self):
        self._sheet(0, 6)
        self.inv(0)["health"] = 1
        self.game.save(update_fields=["state"])
        actions.do_special(
            self.game, self.players[0].id,
            choice=Choice(source="sanity", amount=2))
        inv = self.inv(0)
        self.assertEqual(inv["health"], 3)
        self.assertEqual(inv["sanity"], 1)

    def test_lili_action_without_choice_skipped(self):
        self._sheet(0, 6)
        res = actions.do_special(self.game, self.players[0].id)
        self.assertEqual(self.inv(0)["health"], 3)
        self.assertEqual(self.inv(0)["sanity"], 3)
        self.assertTrue(res.log[0].skipped)

    def test_lili_action_insufficient_skipped(self):
        self._sheet(0, 6)
        res = actions.do_special(
            self.game, self.players[0].id,
            choice=Choice(source="health", amount=5))
        self.assertIn("недостаточно", res.log[0].skipped)
        self.assertEqual(self.inv(0)["health"], 3)

    # --- Лео Андерсон (5): проверка Общения -> союзник из резерва/сброса ---

    def test_leo_action_from_reserve(self):
        self._sheet(0, 5)
        ally = self._ally(98601)
        weapon = Card.objects.create(
            external_id=98602, name="Револьвер", card_type="Актив",
            subtype="Вещь — Оружие", cost=1, data={"meta": {}}, effect={})
        self._set_sources(reserve=[weapon.id, ally.id])
        actions.do_special(
            self.game, self.players[0].id, rng=self._rng(6))
        names = [a["name"] for a in self.inv(0)["inventory"]["assets"]]
        self.assertEqual(names, ["Друг"])
        self.assertNotIn(ally.id, self.game.state["asset_reserve"])
        self.assertIn(weapon.id, self.game.state["asset_reserve"])

    def test_leo_action_from_discard(self):
        self._sheet(0, 5)
        ally = self._ally(98603)
        self._set_sources(discard=[ally.id])
        actions.do_special(
            self.game, self.players[0].id, rng=self._rng(6))
        names = [a["name"] for a in self.inv(0)["inventory"]["assets"]]
        self.assertEqual(names, ["Друг"])
        self.assertEqual(self.game.state["asset_deck"]["discard"], [])

    def test_leo_action_does_not_take_from_deck(self):
        self._sheet(0, 5)
        ally = self._ally(98604)
        self._set_sources(deck=[ally.id])
        actions.do_special(
            self.game, self.players[0].id, rng=self._rng(6))
        self.assertEqual(self.inv(0)["inventory"]["assets"], [])
        self.assertIn(ally.id, self.game.state["asset_deck"]["cards"])

    def test_leo_action_choice_picks_specific_ally(self):
        self._sheet(0, 5)
        first = self._ally(98605, "Первый")
        second = self._ally(98606, "Второй")
        self._set_sources(reserve=[first.id], discard=[second.id])
        actions.do_special(
            self.game, self.players[0].id, rng=self._rng(6),
            choice=Choice(card_id=second.id))
        names = [a["name"] for a in self.inv(0)["inventory"]["assets"]]
        self.assertEqual(names, ["Второй"])
        self.assertIn(first.id, self.game.state["asset_reserve"])

    def test_leo_action_failed_check_gains_nothing(self):
        self._sheet(0, 5)
        ally = self._ally(98607)
        self._set_sources(reserve=[ally.id])
        actions.do_special(
            self.game, self.players[0].id, rng=self._rng(1))
        self.assertEqual(self.inv(0)["inventory"]["assets"], [])
        self.assertIn(ally.id, self.game.state["asset_reserve"])

    # --- Жаклин Файн (4): обмен уликами в любой локации ---

    def test_jacqueline_trades_clues_anywhere(self):
        self._sheet(0, 4)
        self.inv(1)["location_id"] = "london"
        self.game.save(update_fields=["state"])
        actions.do_trade(
            self.game, self.players[0].id,
            to_player_id=self.players[1].id,
            items=[TradeItem(type="clue", value=1)])
        self.assertEqual(len(self.inv(0)["inventory"]["clues"]), 1)
        self.assertEqual(len(self.inv(1)["inventory"]["clues"]), 3)

    def test_jacqueline_cannot_trade_assets_anywhere(self):
        self._sheet(0, 4)
        self.inv(1)["location_id"] = "london"
        item = Card.objects.create(
            external_id=98610, name="Вещь", card_type="Актив",
            subtype="Вещь", cost=1, data={"meta": {}}, effect={})
        self.inv(0)["inventory"]["assets"].append(
            {"card_id": item.id, "name": item.name, "side": 0})
        self.game.save(update_fields=["state"])
        with self.assertRaises(actions.ActionError):
            actions.do_trade(
                self.game, self.players[0].id,
                to_player_id=self.players[1].id,
                items=[TradeItem(type="asset", value=item.id)])

    def test_jacqueline_asset_trade_same_location_ok(self):
        self._sheet(0, 4)
        item = Card.objects.create(
            external_id=98611, name="Вещь", card_type="Актив",
            subtype="Вещь", cost=1, data={"meta": {}}, effect={})
        self.inv(0)["inventory"]["assets"].append(
            {"card_id": item.id, "name": item.name, "side": 0})
        self.game.save(update_fields=["state"])
        actions.do_trade(
            self.game, self.players[0].id,
            to_player_id=self.players[1].id,
            items=[TradeItem(type="asset", value=item.id)])
        self.assertEqual(
            self.inv(1)["inventory"]["assets"][0]["card_id"], item.id)

    # --- Сайлас Марш (10): переход по пути корабля + доп. действие ---

    def test_silas_action_ship_path_and_extra_action(self):
        self.game.state["world"]["space-8"] = {
            "id": "space-8", "type": "sea"}
        self.game.save(update_fields=["state"])
        self._sheet(0, 10)
        actions.do_special(self.game, self.players[0].id)
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "location")
        self.assertIn("london", pending.options)
        self.assertIn("space-8", pending.options)
        self.assertNotIn("arkham", pending.options)
        reactions.resolve(
            self.game, self.players[0].id, pending.id,
            apply=True, location="london")
        self.assertEqual(self.inv(0)["location_id"], "london")
        turn = phases.get_turn_state(self.game)
        entries = turn.granted_actions.get(self.players[0].id) or []
        self.assertEqual(len(entries), 1)
        self.assertIsNone(entries[0].action)
        out = actions.perform_action(
            self.game, self.players[0].id, "rest", actions.RestPayload())
        self.assertEqual(out.health_restored, 1)
        self.assertIsNone(
            phases.get_turn_state(self.game).granted_actions.get(
                self.players[0].id))

    def test_silas_action_without_ship_neighbor(self):
        self._sheet(0, 10)
        self.inv(0)["location_id"] = "amazon"
        self.game.save(update_fields=["state"])
        actions.do_special(self.game, self.players[0].id)
        self.assertIsNone(reactions.get_pending(self.game))
        self.assertFalse(
            phases.get_turn_state(self.game).granted_actions.get(
                self.players[0].id))

    # --- Норман Уизерс (9): 2 улики -> сброс монстра из локации с вратами ---

    def test_norman_action_removes_monster_from_gate_location(self):
        self._sheet(0, 9)
        self._monster(7, location="london")
        self.game.state["gates"] = [
            {"location_id": "london", "symbol": "green"}]
        self.game.save(update_fields=["state"])
        actions.do_special(self.game, self.players[0].id)
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "optional")
        self.assertEqual(pending.cost.clues, 2)
        reactions.resolve(
            self.game, self.players[0].id, pending.id, apply=True)
        self.assertEqual(self.game.state["monsters"], [])
        self.assertEqual(len(self.inv(0)["inventory"]["clues"]), 0)

    def test_norman_action_needs_gate(self):
        self._sheet(0, 9)
        self._monster(7, location="london")
        actions.do_special(self.game, self.players[0].id)
        self.assertIsNone(reactions.get_pending(self.game))
        self.assertEqual(len(self.game.state["monsters"]), 1)
        self.assertEqual(len(self.inv(0)["inventory"]["clues"]), 2)

    def test_norman_action_needs_two_clues(self):
        self._sheet(0, 9)
        self.inv(0)["inventory"]["clues"] = []
        self._monster(7, location="london")
        self.game.state["gates"] = [{"location_id": "london"}]
        self.game.save(update_fields=["state"])
        actions.do_special(self.game, self.players[0].id)
        self.assertIsNone(reactions.get_pending(self.game))
        self.assertEqual(len(self.game.state["monsters"]), 1)


class CorePassivesPart3Tests(ActionsTestBase):
    """Пассивки/действие core-сыщиков, часть 3: Лола, Жаклин, Норман,
    Дженни, Акачи (учёт «раз в раунд», наблюдатели состояний)."""

    def setUp(self):
        super().setUp()
        self._sheet_seq = 0

    def _sheet(self, idx: int, ext_id: int) -> Card:
        data = json.load(io.open(
            "data/effects/investigators.json", encoding="utf-8"))
        self._sheet_seq += 1
        card = Card.objects.create(
            external_id=99000 + self._sheet_seq,
            name=f"Лист {idx}", card_type="Лист сыщика",
            effect=data[str(ext_id)])
        self.inv(idx)["card_id"] = card.id
        self.game.save(update_fields=["state"])
        return card

    def _rng(self, value: int = 6):
        rng = random.Random()
        rng.randint = lambda a, b: value
        return rng

    def _reset_special(self) -> None:
        state = effects.load_game_state(self.game)
        state.special_actions_used = []
        effects.save_game_state(self.game, state)

    def _gain_condition(self, code: str, target_idx: int = 0) -> dict:
        return effects.apply_effect(
            self.game,
            {"steps": [{"op": "gain_condition", "target": "self",
                        "code": code}]},
            {"player_id": self.players[target_idx].id})

    # --- Лола Хейз (7): действие и пассивка ---

    def test_lola_action_reallocates_improvements(self):
        self._sheet(0, 7)
        self.inv(0)["skill_tokens"] = {"Знания": 2}
        self.inv(0)["skill_modifiers"].update({"Знания": 2, "Воля": 0})
        self.game.save(update_fields=["state"])
        res = actions.do_special(
            self.game, self.players[0].id,
            choice=Choice(spend={"Знания": 2}, improve={"Воля": 2}))
        mods = self.inv(0)["skill_modifiers"]
        self.assertEqual(mods["Знания"], 0)
        self.assertEqual(mods["Воля"], 2)
        self.assertEqual(res.log[0].spent, {"Знания": 2})
        self.assertEqual(res.log[0].improved, {"Воля": 2})

    def test_lola_action_cannot_exceed_cap(self):
        self._sheet(0, 7)
        self.inv(0)["skill_tokens"] = {"Знания": 2, "Воля": 1}
        self.inv(0)["skill_modifiers"].update({"Знания": 2, "Воля": 1})
        self.game.save(update_fields=["state"])
        res = actions.do_special(
            self.game, self.players[0].id,
            choice=Choice(spend={"Знания": 2}, improve={"Воля": 2}))
        self.assertTrue(res.log[0].skipped)
        mods = self.inv(0)["skill_modifiers"]
        self.assertEqual(mods["Знания"], 2)
        self.assertEqual(mods["Воля"], 1)

    def test_lola_action_invalid_choices_skipped(self):
        self._sheet(0, 7)
        self.inv(0)["skill_tokens"] = {"Знания": 1}
        self.inv(0)["skill_modifiers"]["Знания"] = 1
        self.game.save(update_fields=["state"])
        bad_choices = [
            Choice(),
            Choice(spend={"Знания": 1}, improve={"Воля": 2}),
            Choice(spend={"Сила": 1}, improve={"Воля": 1}),
            Choice(spend={"Знания": 1}, improve={"Знания": 1}),
            Choice(spend={"Неведомый": 1}, improve={"Воля": 1}),
        ]
        for choice in bad_choices:
            self._reset_special()
            res = actions.do_special(
                self.game, self.players[0].id, choice=choice)
            self.assertTrue(res.log[0].skipped, choice)
        mods = self.inv(0)["skill_modifiers"]
        self.assertEqual(mods["Знания"], 1)
        self.assertEqual(mods["Воля"], 0)

    def test_lola_passive_bonus_once_per_round(self):
        self._sheet(1, 7)  # Лола у игрока 1
        opt = option_id(self.players[1].id, "bonus_dice")
        # Без выбранной опции бонус не применяется
        self.assertEqual(
            effect_hooks.investigator_check_bonus(
                self.game, self.players[0].id, "Воля"), 0)
        self.assertEqual(
            effect_hooks.investigator_check_bonus(
                self.game, self.players[0].id, "Воля",
                use_options=[opt]), 1)
        self.assertEqual(
            effect_hooks.investigator_check_bonus(
                self.game, self.players[0].id, "Воля",
                use_options=[opt]), 0)
        phases.next_round(self.game)
        self.assertEqual(
            effect_hooks.investigator_check_bonus(
                self.game, self.players[1].id, "Сила",
                use_options=[opt]), 1)

    def test_lola_passive_requires_same_location(self):
        self._sheet(1, 7)
        self.inv(1)["location_id"] = "london"
        self.game.save(update_fields=["state"])
        opt = option_id(self.players[1].id, "bonus_dice")
        self.assertEqual(
            effect_hooks.investigator_check_bonus(
                self.game, self.players[0].id, "Воля",
                use_options=[opt]), 0)

    # --- Жетоны улучшений: «+2»-жетон тратится целиком ---

    def test_improvement_tokens_tracked_and_neutralized(self):
        effects.apply_effect(
            self.game,
            {"steps": [{"op": "improve_skill", "target": "self",
                        "skill": "Воля", "amount": 1}]},
            {"player_id": self.players[0].id})
        inv = self.inv(0)
        self.assertEqual(inv["skill_tokens"]["Воля"], 1)
        effects.apply_effect(
            self.game,
            {"steps": [{"op": "improve_skill", "target": "self",
                        "skill": "Воля", "amount": 1}]},
            {"player_id": self.players[0].id})
        inv = self.inv(0)
        # Один двусторонний жетон: «+1» → «+2»
        self.assertEqual(inv["skill_tokens"]["Воля"], 2)
        self.assertEqual(inv["skill_modifiers"]["Воля"], 2)
        # Ухудшение переворачивает жетон обратно (+2 → +1)
        effects.apply_effect(
            self.game,
            {"steps": [{"op": "modify_skill", "target": "self",
                        "skill": "Воля", "amount": -1}]},
            {"player_id": self.players[0].id})
        inv = self.inv(0)
        self.assertEqual(inv["skill_tokens"]["Воля"], 1)
        self.assertEqual(inv["skill_modifiers"]["Воля"], 1)

    def test_lola_spends_whole_plus_two_token(self):
        self._sheet(0, 7)
        self.inv(0)["skill_tokens"] = {"Знания": 2}
        self.inv(0)["skill_modifiers"].update({"Знания": 2, "Воля": 0})
        self.game.save(update_fields=["state"])
        # «+2»-жетон нельзя разменять на один пункт
        res = actions.do_special(
            self.game, self.players[0].id,
            choice=Choice(spend={"Знания": 1}, improve={"Воля": 1}))
        self.assertTrue(res.log[0].skipped)
        self._reset_special()
        # Целиком — даёт два улучшения (жетон «+2» на Воле)
        res = actions.do_special(
            self.game, self.players[0].id,
            choice=Choice(spend={"Знания": 2}, improve={"Воля": 2}))
        self.assertFalse(res.log[0].skipped)
        inv = self.inv(0)
        self.assertNotIn("Знания", inv.get("skill_tokens", {}))
        self.assertEqual(inv["skill_tokens"]["Воля"], 2)
        self.assertEqual(inv["skill_modifiers"]["Знания"], 0)
        self.assertEqual(inv["skill_modifiers"]["Воля"], 2)

    # --- Жаклин Файн (4): пассивка «улика за чужое состояние» ---

    def test_jacqueline_gains_clue_for_other_condition_once(self):
        self._sheet(1, 4)  # Жаклин у игрока 1
        p1 = self.players[1].id
        res = self._gain_condition("curse", target_idx=0)
        log = res["log"][0]
        self.assertEqual(log.clue_offers, [p1])
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "optional")
        self.assertEqual(pending.player_id, p1)
        self.assertEqual(pending.passive_op, "clue_on_other_condition")
        self.assertEqual(
            pending.reveal_card_id, self.cond_cards["Проклятие"].id)
        # Отказ: улика не выдана, пассивка не потрачена
        reactions.resolve(
            self.game, p1, pending.id, apply=False)
        self.assertEqual(len(self.inv(1)["inventory"]["clues"]), 2)
        self.assertFalse(
            effects.passive_was_used(self.game, p1, "clue_on_other_condition"))
        self.assertIn("Проклятие", [
            c["name"] for c in self.inv(0)["inventory"]["conditions"]])
        # Согласие: +1 улика, «раз в раунд» потрачено
        self._gain_condition("dark_pact", target_idx=0)
        pending = reactions.get_pending(self.game)
        self.assertIsNotNone(pending)
        reactions.resolve(
            self.game, p1, pending.id, apply=True)
        self.assertEqual(len(self.inv(1)["inventory"]["clues"]), 3)
        self.assertTrue(
            effects.passive_was_used(
                self.game, p1, "clue_on_other_condition"))
        # Третье состояние в том же раунде — предложения нет
        res = self._gain_condition("blessing", target_idx=0)
        self.assertEqual(res["log"][0].clue_offers, [])
        self.assertIsNone(reactions.get_pending(self.game))

    def test_jacqueline_ignores_own_condition(self):
        self._sheet(1, 4)
        res = self._gain_condition("curse", target_idx=1)
        self.assertEqual(res["log"][0].clue_offers, [])
        self.assertIsNone(reactions.get_pending(self.game))
        self.assertEqual(len(self.inv(1)["inventory"]["clues"]), 2)

    def test_jacqueline_ignores_common_condition(self):
        common_debt = Card.objects.create(
            external_id=98700, name="Долг", card_type="Состояние",
            subtype="Соглашение — Обычное",
            data={"meta": {"code": "debt"}})
        self.game.state["condition_deck"] = {
            "cards": [common_debt.id], "discard": []}
        self.game.save(update_fields=["state"])
        self._sheet(1, 4)
        res = self._gain_condition("debt", target_idx=0)
        self.assertEqual(res["log"][0].clue_offers, [])
        self.assertIsNone(reactions.get_pending(self.game))
        self.assertEqual(len(self.inv(1)["inventory"]["clues"]), 2)
        self.assertIn("Долг", [
            c["name"] for c in self.inv(0)["inventory"]["conditions"]])

    # --- Дженни Барнс (34): пассивка сброса «Долга» ---

    def _set_debt_deck(self, count: int = 4) -> list[int]:
        ids: list[int] = []
        for i in range(count):
            card = Card.objects.create(
                external_id=98710 + i, name="Долг",
                card_type="Состояние", data={"meta": {"code": "debt"}})
            ids.append(card.id)
        self.game.state["condition_deck"] = {
            "cards": ids, "discard": []}
        self.game.save(update_fields=["state"])
        return ids

    def test_jenny_removes_debt_once_per_round(self):
        self._set_debt_deck(4)
        self._sheet(1, 34)  # Дженни у игрока 1
        p1 = self.players[1].id
        # Отказ: «Долг» остаётся, пассивка не потрачена
        res = self._gain_condition("debt", target_idx=0)
        self.assertEqual(res["log"][0].debt_offers, [p1])
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "optional")
        self.assertEqual(pending.player_id, p1)
        self.assertEqual(pending.passive_op, "remove_debt_once")
        self.assertIn("Долг", [
            c["name"] for c in self.inv(0)["inventory"]["conditions"]])
        reactions.resolve(self.game, p1, pending.id, apply=False)
        self.assertFalse(
            effects.passive_was_used(self.game, p1, "remove_debt_once"))
        self.assertIn("Долг", [
            c["name"] for c in self.inv(0)["inventory"]["conditions"]])
        # Согласие: Дженни сбрасывает свой «Долг» и тратит «раз в раунд»
        self._gain_condition("debt", target_idx=1)
        pending = reactions.get_pending(self.game)
        self.assertIsNotNone(pending)
        reactions.resolve(self.game, p1, pending.id, apply=True)
        self.assertTrue(
            effects.passive_was_used(self.game, p1, "remove_debt_once"))
        self.assertNotIn("Долг", [
            c["name"] for c in self.inv(1)["inventory"]["conditions"]])
        # В том же раунде ещё один «Долг» — предложения нет
        res = self._gain_condition("debt", target_idx=1)
        self.assertEqual(res["log"][0].debt_offers, [])
        self.assertIsNone(reactions.get_pending(self.game))
        self.assertIn("Долг", [
            c["name"] for c in self.inv(1)["inventory"]["conditions"]])
        # Новый раунд: сначала убираем «Долг», затем снова можно
        effects.apply_effect(
            self.game,
            {"steps": [{"op": "discard_condition", "target": "self",
                        "name": "Долг"}]},
            {"player_id": p1})
        phases.next_round(self.game)
        self._gain_condition("debt", target_idx=1)
        pending = reactions.get_pending(self.game)
        self.assertIsNotNone(pending)
        reactions.resolve(self.game, p1, pending.id, apply=True)
        self.assertNotIn("Долг", [
            c["name"] for c in self.inv(1)["inventory"]["conditions"]])

    def test_jenny_removes_debt_from_acquire_loan(self):
        self._sheet(1, 34)
        p1 = self.players[1].id
        res = finish_action(
            self.game, actions.do_acquire, self.game,
            self.players[0].id, take_loan=True,
            rng=self._rng(1))
        self.assertTrue(res.loan_taken)
        self.assertIn("Долг", [
            c["name"] for c in self.inv(0)["inventory"]["conditions"]])
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "optional")
        self.assertEqual(pending.passive_op, "remove_debt_once")
        reactions.resolve(self.game, p1, pending.id, apply=True)
        self.assertNotIn("Долг", [
            c["name"] for c in self.inv(0)["inventory"]["conditions"]])

    def test_discard_condition_returns_card_to_deck(self):
        curse = self.cond_cards["Проклятие"]
        self._gain_condition("curse", target_idx=0)
        effects.apply_effect(
            self.game,
            {"steps": [{"op": "discard_condition", "target": "self",
                        "name": "Проклятие"}]},
            {"player_id": self.players[0].id})
        deck = effects.load_game_state(self.game).condition_deck
        self.assertIn(curse.id, deck.cards + deck.discard)

    # --- Норман Уизерс (9): пассивка «рассудок вместо улики» ---

    def _norman_opt(self) -> str:
        return option_id(self.players[0].id, "clue_to_sanity")

    def test_norman_spends_sanity_instead_of_missing_clue(self):
        self._sheet(0, 9)
        opt = self._norman_opt()
        self.inv(0)["inventory"]["clues"] = [{"location_id": ""}]
        self.game.save(update_fields=["state"])
        effects.apply_effect(
            self.game,
            {"steps": [{"op": "spend", "target": "self", "clues": 2}]},
            {"player_id": self.players[0].id, "use_options": [opt]})
        inv = self.inv(0)
        self.assertEqual(len(inv["inventory"]["clues"]), 0)
        self.assertEqual(inv["sanity"], 2)
        # раз в раунд: второй обмен невозможен
        with self.assertRaises(effects.EffectError):
            effects.apply_effect(
                self.game,
                {"steps": [{"op": "spend", "target": "self", "clues": 1}]},
                {"player_id": self.players[0].id, "use_options": [opt]})
        phases.next_round(self.game)
        effects.apply_effect(
            self.game,
            {"steps": [{"op": "spend", "target": "self", "clues": 1}]},
            {"player_id": self.players[0].id, "use_options": [opt]})
        self.assertEqual(self.inv(0)["sanity"], 1)

    def test_norman_needs_selected_option(self):
        self._sheet(0, 9)
        self.inv(0)["inventory"]["clues"] = [{"location_id": ""}]
        self.game.save(update_fields=["state"])
        with self.assertRaises(effects.EffectError):
            effects.apply_effect(
                self.game,
                {"steps": [{"op": "spend", "target": "self", "clues": 2}]},
                {"player_id": self.players[0].id})
        self.assertEqual(len(self.inv(0)["inventory"]["clues"]), 1)
        self.assertEqual(self.inv(0)["sanity"], 3)

    def test_norman_optional_cost_uses_sanity(self):
        self._sheet(0, 9)
        opt = self._norman_opt()
        self.inv(0)["inventory"]["clues"] = [{"location_id": ""}]
        self.game.save(update_fields=["state"])
        # Без выбранной опции цена не по карману — шаг пропускается
        res = effects.apply_effect(
            self.game,
            {"steps": [{"op": "optional", "cost": {"clues": 2},
                        "steps": []}]},
            {"player_id": self.players[0].id})
        self.assertTrue(res["log"][0].skipped)
        self.assertIsNone(reactions.get_pending(self.game))
        effects.apply_effect(
            self.game,
            {"steps": [{"op": "optional", "cost": {"clues": 2},
                        "steps": []}]},
            {"player_id": self.players[0].id, "use_options": [opt]})
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "optional")
        self.assertEqual(pending.use_options, [opt])
        reactions.resolve(
            self.game, self.players[0].id, pending.id, apply=True)
        inv = self.inv(0)
        self.assertEqual(len(inv["inventory"]["clues"]), 0)
        self.assertEqual(inv["sanity"], 2)

    def test_norman_dreamlands_rest_by_sanity(self):
        self._sheet(0, 9)
        opt = self._norman_opt()
        self.inv(0)["inventory"]["clues"] = []
        self.game.save(update_fields=["state"])
        with self.assertRaises(actions.ActionError):
            actions.do_rest(
                self.game, self.players[0].id,
                enter_dreamlands=True, spend_clue=True)
        res = actions.do_rest(
            self.game, self.players[0].id,
            enter_dreamlands=True, spend_clue=True,
            use_options=[opt])
        self.assertEqual(res.dreamlands, "clue")
        # отдых +1 рассудок (3→4), затем потрачен 1 рассудок (4→3)
        self.assertEqual(self.inv(0)["sanity"], 3)

    # --- Акачи Оньеле (1): пассивка перемещения после закрытия врат ---

    def _close_gate_effect(self, *, encounter_kind: str):
        return effects.apply_effect(
            self.game,
            {"trigger": "on_encounter", "steps": [
                {"op": "close_gate", "location": "arkham"}]},
            {"player_id": self.players[0].id, "location": "arkham",
             "encounter_kind": encounter_kind})

    def test_akachi_moves_after_closing_gate_in_otherworld(self):
        self._sheet(0, 1)
        self.game.state["gates"] = [
            {"location_id": "arkham", "symbol": "green"},
            {"location_id": "london", "symbol": "green"},
        ]
        self.game.state["clues_on_board"] = [{"location_id": "amazon"}]
        self.game.save(update_fields=["state"])
        res = self._close_gate_effect(encounter_kind="otherworld")
        log = res["log"][0]
        self.assertTrue(log.removed)
        self.assertTrue(log.log)
        opt = reactions.get_pending(self.game)
        self.assertEqual(opt.kind, "optional")
        reactions.resolve(self.game, self.players[0].id, opt.id, apply=True)
        loc = reactions.get_pending(self.game)
        self.assertEqual(loc.kind, "location")
        self.assertEqual(sorted(loc.options), ["amazon", "london"])
        reactions.resolve(
            self.game, self.players[0].id, loc.id, apply=True,
            location="amazon")
        self.assertEqual(self.inv(0)["location_id"], "amazon")

    def test_akachi_passive_only_in_otherworld(self):
        self._sheet(0, 1)
        self.game.state["gates"] = [
            {"location_id": "arkham", "symbol": "green"},
            {"location_id": "london", "symbol": "green"},
        ]
        self.game.state["clues_on_board"] = [{"location_id": "amazon"}]
        self.game.save(update_fields=["state"])
        res = self._close_gate_effect(encounter_kind="general")
        self.assertTrue(res["log"][0].removed)
        self.assertEqual(res["log"][0].log, [])
        self.assertIsNone(reactions.get_pending(self.game))

    def test_akachi_no_destinations_no_question(self):
        self._sheet(0, 1)
        self.game.state["gates"] = [
            {"location_id": "arkham", "symbol": "green"}]
        self.game.state["clues_on_board"] = []
        self.game.save(update_fields=["state"])
        res = self._close_gate_effect(encounter_kind="otherworld")
        self.assertTrue(res["log"][0].removed)
        self.assertEqual(res["log"][0].log, [])
        self.assertIsNone(reactions.get_pending(self.game))
