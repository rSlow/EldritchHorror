"""Тесты pre-flight опций «можете» (вариант C: confirm-pending)."""

from __future__ import annotations

import io
import json

from apps.game import services
from apps.game.engine import effects, options, phases, reactions
from apps.game.engine.actions import AcquirePayload, RestPayload
from apps.game.engine.options import option_id
from apps.game.engine.state_models import PendingIntent
from apps.game.models import Card, Game
from apps.game.tests.test_actions import ActionsTestBase


class OptionsPreflightTests(ActionsTestBase):
    def setUp(self):
        super().setUp()
        self.game.status = Game.Status.IN_PROGRESS
        self.game.save(update_fields=["status"])
        self._sheet_seq = 0

    def _sheet(self, idx: int, ext_id: int) -> Card:
        data = json.load(io.open(
            "data/effects/investigators.json", encoding="utf-8"))
        self._sheet_seq += 1
        card = Card.objects.create(
            external_id=99300 + self._sheet_seq,
            name=f"Лист {idx}", card_type="Лист сыщика",
            effect=data[str(ext_id)])
        self.inv(idx)["card_id"] = card.id
        self.game.save(update_fields=["state"])
        return card

    def _users(self) -> dict[int, object]:
        return {player.id: player.user for player in self.players}

    def _finish_action_check(self, res, actor_idx: int = 0):
        """Итог действия после confirm: если проверка встала на выбор
        переброса кубиков (строгий optional) — отказ и дозавершение."""
        pending = reactions.get_pending(self.game)
        if pending is None or pending.kind != "check_reroll":
            return res["intent_result"]
        res2 = services.resolve_reaction(
            self.players[actor_idx].user, self.game, pending.id, False)
        return res2["resume"]

    # --- Действие: Лола даёт +1 кубик после подтверждения ---

    def test_action_preflight_confirm_lola_bonus(self):
        self._sheet(1, 7)  # Лола у игрока 1
        opt = option_id(self.players[1].id, "bonus_dice")
        data = services.perform_action(
            self.players[0].user, self.game, "acquire", AcquirePayload())
        self.assertTrue(data["awaiting_choices"])
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "confirm")
        self.assertEqual(pending.player_id, self.players[1].id)
        self.assertEqual(pending.options, [opt])
        self.assertEqual(pending.choices[0].kind, "check_bonus")
        self.assertTrue(pending.choices[0].label)
        # Действие ещё не выполнено, пока игрок не ответил
        self.assertEqual(
            phases.get_turn_state(self.game).actions_done, [])
        res = services.resolve_reaction(
            self.players[1].user, self.game, pending.id, True,
            choice={"selected": [opt]})
        intent_res = self._finish_action_check(res)
        self.assertIsNotNone(intent_res)
        # Общение 3 + 1 (бонус Лолы) = 4 кубика
        self.assertEqual(len(intent_res["check"]["rolls"]), 4)
        self.assertTrue(effects.passive_was_used(
            self.game, self.players[1].id, "bonus_dice"))
        self.assertIn(
            "acquire", phases.get_turn_state(self.game).actions_done)

    def test_action_preflight_refusal_no_bonus(self):
        self._sheet(1, 7)
        services.perform_action(
            self.players[0].user, self.game, "acquire", AcquirePayload())
        pending = reactions.get_pending(self.game)
        res = services.resolve_reaction(
            self.players[1].user, self.game, pending.id, False)
        intent_res = self._finish_action_check(res)
        # Общение 3 без бонуса; пассивка не потрачена
        self.assertEqual(len(intent_res["check"]["rolls"]), 3)
        self.assertFalse(effects.passive_was_used(
            self.game, self.players[1].id, "bonus_dice"))

    def test_multiple_owners_two_confirms(self):
        self._sheet(0, 7)  # Лола у игрока 0
        self._sheet(1, 7)  # Лола у игрока 1
        services.perform_action(
            self.players[0].user, self.game, "acquire", AcquirePayload())
        queue = reactions.get_pending_queue(self.game)
        self.assertEqual(len(queue), 2)
        self.assertEqual(
            {p.player_id for p in queue},
            {self.players[0].id, self.players[1].id})
        users = self._users()
        first, second = queue[0], queue[1]
        res1 = services.resolve_reaction(
            users[first.player_id], self.game, first.id, True,
            choice={"selected": [first.options[0]]})
        # Второй ещё не ответил — намерение не выполнено
        self.assertIsNone(res1["intent_result"])
        self.assertIsNotNone(reactions.get_pending(self.game))
        res2 = services.resolve_reaction(
            users[second.player_id], self.game, second.id, True,
            choice={"selected": []})
        intent_res = self._finish_action_check(res2)
        self.assertIsNotNone(intent_res)
        # Выбрал только первый владелец: 3 + 1 = 4 кубика
        self.assertEqual(len(intent_res["check"]["rolls"]), 4)
        self.assertTrue(effects.passive_was_used(
            self.game, first.player_id, "bonus_dice"))
        self.assertFalse(effects.passive_was_used(
            self.game, second.player_id, "bonus_dice"))

    # --- Оплата: Норман подтверждает замену улики рассудком ---

    def test_norman_preflight_rest_dreamlands_sanity(self):
        self._sheet(0, 9)
        self.inv(0)["inventory"]["clues"] = []
        self.game.save(update_fields=["state"])
        opt = option_id(self.players[0].id, "clue_to_sanity")
        data = services.perform_action(
            self.players[0].user, self.game, "rest",
            RestPayload(enter_dreamlands=True, spend_clue=True))
        self.assertTrue(data["awaiting_choices"])
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "confirm")
        self.assertEqual(pending.player_id, self.players[0].id)
        self.assertEqual(pending.options, [opt])
        self.assertEqual(pending.choices[0].kind, "clue_to_sanity")
        res = services.resolve_reaction(
            self.players[0].user, self.game, pending.id, True,
            choice={"selected": [opt]})
        intent_res = res["intent_result"]
        self.assertIsNotNone(intent_res)
        self.assertEqual(intent_res["dreamlands"], "clue")
        self.assertEqual(self.inv(0)["location_id"], "enchanted-wood")
        # отдых +1 рассудок (3→4), затем потрачен 1 рассудок (4→3)
        self.assertEqual(self.inv(0)["sanity"], 3)
        self.assertTrue(effects.passive_was_used(
            self.game, self.players[0].id, "clue_to_sanity"))

    def test_invalid_selected_option_rejected(self):
        self._sheet(1, 7)
        services.perform_action(
            self.players[0].user, self.game, "acquire", AcquirePayload())
        pending = reactions.get_pending(self.game)
        with self.assertRaises(reactions.ReactionError):
            reactions.resolve(
                self.game, self.players[1].id, pending.id, apply=True,
                choice={"selected": ["bad-option"]})

    # --- Бой: pre-flight перед проверками боя ---

    def test_fight_preflight_lola_bonus(self):
        self._sheet(0, 7)
        self.game.state["monsters"] = [{
            "token_id": 7, "name": "Гуль", "location_id": "arkham",
            "toughness": 5, "current_health": 0,
            "horror": None,
            "damage": {"skill": "Сила", "modifier": 0, "amount": 1},
            "epic": False, "abilities": [],
        }]
        self.game.save(update_fields=["state"])
        opt = option_id(self.players[0].id, "bonus_dice")
        data = services.fight(self.players[0].user, self.game, 7)
        self.assertTrue(data["awaiting_choices"])
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "confirm")
        self.assertEqual(pending.options, [opt])
        res = services.resolve_reaction(
            self.players[0].user, self.game, pending.id, True,
            choice={"selected": [opt]})
        intent_res = res["intent_result"]
        self.assertIsNotNone(intent_res)
        self.assertIn("monster_defeated", intent_res)
        self.assertTrue(effects.passive_was_used(
            self.game, self.players[0].id, "bonus_dice"))

    # --- Сбор опций по видам намерений ---

    def test_collect_options_for_encounter(self):
        self._sheet(0, 9)  # Норман — актор
        self._sheet(1, 7)  # Лола — в той же локации
        intent = PendingIntent(kind="encounter", actor_id=self.players[0].id)
        opts = options.collect_options(
            self.game, self.players[0].id, intent)
        self.assertEqual(
            {o.kind for o in opts}, {"check_bonus", "clue_to_sanity"})
        self.assertEqual(
            {o.owner_id for o in opts},
            {self.players[0].id, self.players[1].id})
