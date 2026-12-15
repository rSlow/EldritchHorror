"""Тесты действий фазы действий (actions.py)."""

from __future__ import annotations

import random

from django.test import TestCase
from pydantic import ValidationError

from apps.game.engine import actions, effects, phases
from apps.game.models import Card, Expansion, Game, Player
from apps.game.tests.test_helpers import (
    condition_deck,
    finish_action,
    make_condition_cards,
)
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
                str(self.players[0].id): self._inv("arkham"),
                str(self.players[1].id): self._inv("arkham"),
            },
            "monsters": [],
            "world": {
                "arkham": {"id": "arkham", "type": "city"},
                "london": {"id": "london", "type": "city"},
                "amazon": {"id": "amazon", "type": "wild"},
            },
        }
        self.game.save(update_fields=["state"])
        # Карты состояний + колода (состояния — это карты с card_id)
        self.cond_cards = make_condition_cards()
        self.game.state["condition_deck"] = condition_deck(self.cond_cards)
        self.game.save(update_fields=["state"])
        phases.init_turn(self.game)

    def _inv(self, location):
        return {
            "card_id": None, "name": "Test", "location_id": location,
            "health": 3, "max_health": 5, "sanity": 3, "max_sanity": 5,
            "skills": {"Знания": 2, "Общение": 3, "Внимание": 2, "Сила": 2, "Воля": 2},
            "skill_modifiers": {"Знания": 0, "Общение": 0, "Внимание": 0, "Сила": 0, "Воля": 0},
            "inventory": {"assets": [], "spells": [], "artifacts": [],
                          "conditions": [], "tickets": [{"transport": "train"}], "clues": [{"location_id": ""}]*2,
                          "focus": []},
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
        self.assertEqual(res.health_restored, 1)
        self.assertEqual(res.sanity_restored, 1)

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
        self.assertEqual(inv["location_id"], "enchanted-wood")
        self.assertEqual(len(inv["inventory"]["clues"]), 1)


class AcquireTests(ActionsTestBase):
    def _asset(self, ext_id, name, cost=1):
        return Card.objects.create(
            external_id=ext_id, name=name, card_type="Актив",
            cost=cost, data={"meta": {}}, effect={})

    def _set_reserve(self, reserve_ids, deck_ids=()):
        self.game.state["asset_reserve"] = list(reserve_ids)
        self.game.state["asset_deck"] = {
            "cards": list(deck_ids), "discard": [],
        }
        self.game.save(update_fields=["state"])

    def test_acquire_not_in_city(self):
        self.inv(0)["location_id"] = "amazon"
        with self.assertRaises(actions.ActionError):
            finish_action(self.game, actions.do_acquire, self.game, self.players[0].id)

    def test_acquire_city_from_world_map(self):
        """Город берётся из карты мира, а не из зашитого списка названий."""
        self.game.state["world"] = {
            "phnom-penh": {"id": "phnom-penh", "type": "city"},
        }
        self.inv(0)["location_id"] = "phnom-penh"
        res = finish_action(
            self.game, actions.do_acquire, self.game, self.players[0].id, rng=random.Random(1)
        )
        self.assertEqual(res.action, actions.ACTION_ACQUIRE)

    def test_acquire_world_type_overrides_fallback_cities(self):
        """Карта мира важнее запасного списка: «Аркхэм»-глушь — не город."""
        self.game.state["world"] = {
            "arkham": {"id": "arkham", "type": "wild"},
        }
        with self.assertRaises(actions.ActionError):
            finish_action(
                self.game, actions.do_acquire, self.game,
                self.players[0].id, rng=random.Random(1)
            )

    def test_acquire_with_monsters_blocked(self):
        self.game.state["monsters"] = [{"location_id": "arkham", "name": "Гуль"}]
        with self.assertRaises(actions.ActionError):
            finish_action(self.game, actions.do_acquire, self.game, self.players[0].id)

    def test_acquire_loan_adds_condition(self):
        res = finish_action(self.game, actions.do_acquire, self.game, self.players[0].id, take_loan=True, rng=random.Random(1))
        self.assertTrue(res.loan_taken)
        self.assertIn("Долг", [c["name"] for c in self.inv(0)["inventory"]["conditions"]])

    def test_acquire_loan_debt_has_category_tag(self):
        """«Долг» получает признак карты — сброс по категории работает."""
        debt = Card.objects.create(
            external_id=95100, name="Долг", card_type="Состояние",
            subtype="Соглашение — Обычное",
            data={"meta": {"code": "debt"}}, effect={})
        self.game.state["condition_deck"] = {
            "cards": [debt.id], "discard": []}
        self.game.save(update_fields=["state"])
        finish_action(
            self.game, actions.do_acquire, self.game, self.players[0].id, take_loan=True,
            rng=random.Random(1))
        cond = self.inv(0)["inventory"]["conditions"][0]
        self.assertEqual(cond["subtype"], "Соглашение — Обычное")
        eff = {"steps": [{"op": "discard_condition", "target": "self",
                          "subtype": "Соглашение"}]}
        effects.apply_effect(
            self.game, eff, {"player_id": self.players[0].id})
        self.assertEqual(self.inv(0)["inventory"]["conditions"], [])

    def test_acquire_loan_twice_blocked(self):
        finish_action(self.game, actions.do_acquire, self.game, self.players[0].id, take_loan=True, rng=random.Random(1))
        with self.assertRaises(actions.ActionError):
            finish_action(self.game, actions.do_acquire, self.game, self.players[0].id, take_loan=True, rng=random.Random(1))

    def test_acquire_loan_blocked_by_debt_code(self):
        """Запрет ссуды — по КОДУ состояния (debt), а не по имени карты."""
        debt = Card.objects.create(
            external_id=95101, name="Bank Debt", card_type="Состояние",
            data={"meta": {"code": "debt"}}, effect={})
        self.inv(0)["inventory"]["conditions"].append(
            {"card_id": debt.id, "name": "Bank Debt", "subtype": ""})
        self.game.save(update_fields=["state"])
        rng = random.Random()
        rng.randint = lambda a, b: 1
        with self.assertRaises(actions.ActionError):
            finish_action(
                self.game, actions.do_acquire, self.game,
                self.players[0].id, take_loan=True, rng=rng)

    def test_acquire_loan_adds_card_name_from_deck(self):
        """Состояние добавляется с именем взятой карты (не хардкод «Долг»)."""
        debt = Card.objects.create(
            external_id=95102, name="Bank Debt", card_type="Состояние",
            data={"meta": {"code": "debt"}}, effect={})
        self.game.state["condition_deck"] = {
            "cards": [debt.id], "discard": []}
        self.game.save(update_fields=["state"])
        res = finish_action(
            self.game, actions.do_acquire, self.game,
            self.players[0].id, take_loan=True, rng=random.Random(1))
        self.assertTrue(res.loan_taken)
        names = [c["name"] for c in self.inv(0)["inventory"]["conditions"]]
        self.assertEqual(names, ["Bank Debt"])

    def test_acquire_buys_from_reserve_and_refills(self):
        axe = self._asset(95001, "Топор", cost=2)
        next_card = self._asset(95002, "Верёвка", cost=1)
        self._set_reserve([axe.id], deck_ids=[next_card.id])
        rng = random.Random()
        rng.randint = lambda a, b: 6
        res = finish_action(
            self.game, actions.do_acquire, self.game, self.players[0].id,
            buy_card_ids=[axe.id], rng=rng,
        )
        self.assertEqual([p.card_id for p in res.purchased], [axe.id])
        self.assertEqual(
            [a["card_id"] for a in self.inv(0)["inventory"]["assets"]],
            [axe.id])
        # Резерв добран из колоды
        self.assertEqual(res.reserve, [next_card.id])

    def test_acquire_card_not_in_reserve(self):
        card = self._asset(95003, "Книга", cost=1)
        self._set_reserve([], deck_ids=[])
        with self.assertRaises(actions.ActionError):
            finish_action(
                self.game, actions.do_acquire, self.game,
                self.players[0].id,
                buy_card_ids=[card.id], rng=random.Random(7),
            )

    def test_acquire_not_enough_money(self):
        card = self._asset(95004, "Меч", cost=4)
        self._set_reserve([card.id])
        # Общение 3, все кубики = 1 → 0 успехов
        rng = random.Random()
        rng.randint = lambda a, b: 1
        with self.assertRaises(actions.ActionError):
            finish_action(
                self.game, actions.do_acquire, self.game,
                self.players[0].id,
                buy_card_ids=[card.id], rng=rng,
            )

    def test_acquire_discard_reserve_card(self):
        card = self._asset(95005, "Хлам", cost=1)
        fillers = [self._asset(95007 + i, f"Запас{i}", cost=1)
                   for i in range(4)]
        self._set_reserve(
            [card.id], deck_ids=[f.id for f in fillers])
        res = finish_action(
            self.game, actions.do_acquire, self.game, self.players[0].id,
            discard_reserve_id=card.id, rng=random.Random(7),
        )
        self.assertEqual(res.discarded_reserve_id, card.id)
        deck = self.game.state["asset_deck"]
        self.assertEqual(deck["discard"], [card.id])
        self.assertEqual(
            self.game.state["asset_reserve"], [f.id for f in fillers])

    def test_acquire_cannot_buy_and_discard_together(self):
        card = self._asset(95006, "Вещь", cost=1)
        self._set_reserve([card.id])
        with self.assertRaises(actions.ActionError):
            finish_action(
                self.game, actions.do_acquire, self.game,
                self.players[0].id,
                buy_card_ids=[card.id], discard_reserve_id=card.id,
                rng=random.Random(7),
            )


class TradeTests(ActionsTestBase):
    def test_trade_clues(self):
        actions.do_trade(self.game, self.players[0].id, to_player_id=self.players[1].id,
                         items=[actions.TradeItem(type="clue", value=1)])
        self.assertEqual(len(self.inv(0)["inventory"]["clues"]), 1)
        self.assertEqual(len(self.inv(1)["inventory"]["clues"]), 3)

    def test_trade_ticket(self):
        actions.do_trade(self.game, self.players[0].id, to_player_id=self.players[1].id,
                         items=[actions.TradeItem(type="ticket", value="train")])
        self.assertNotIn("train", self.inv(0)["inventory"]["tickets"])
        self.assertIn("train", [t["transport"] for t in self.inv(1)["inventory"]["tickets"]])

    def test_trade_different_location_blocked(self):
        self.inv(1)["location_id"] = "london"
        with self.assertRaises(actions.ActionError):
            actions.do_trade(self.game, self.players[0].id, to_player_id=self.players[1].id,
                             items=[actions.TradeItem(type="clue", value=1)])

    def test_trade_restricted_blocked(self):
        with self.assertRaises(actions.ActionError):
            actions.do_trade(self.game, self.players[0].id, to_player_id=self.players[1].id,
                             items=[actions.TradeItem(type="spell", value=1)])


class TravelTests(ActionsTestBase):
    """Путешествие по графу путей (paths.py).

    Аркхэм (arkham) соседствует с: Лондон (ship), Клетка 5 (train),
    Клетка 6 (train), Клетка 8 (ship), Клетка 9 (path).
    """

    def setUp(self):
        super().setUp()
        self.game.state["world"] = {
            "arkham": {"id": "arkham", "type": "city"},
            "london": {"id": "london", "type": "city"},
            "space-5": {"id": "space-5", "type": "city"},
            "space-9": {"id": "space-9", "type": "wild"},
            "space-4": {"id": "space-4", "type": "wild"},
            "space-5": {"id": "space-5", "type": "city"},
            "tokyo": {"id": "tokyo", "type": "city"},
        }
        self.game.save(update_fields=["state"])

    def test_travel_with_ticket(self):
        self.inv(0)["inventory"]["tickets"].append({"transport": "ship"})
        self.game.save(update_fields=["state"])
        res = actions.do_travel(
            self.game, self.players[0].id, to_location="london", ticket="ship")
        self.assertEqual(self.inv(0)["location_id"], "london")
        self.assertNotIn("ship", self.inv(0)["inventory"]["tickets"])
        self.assertEqual(res.ticket_used, "ship")
        self.assertEqual(res.path_type, "ship")

    def test_travel_without_ticket_on_path(self):
        # Клетка 4 связана с Клеткой 5 тропой — без билета можно.
        # Ставим сыщика в Клетку 4.
        self.inv(0)["location_id"] = "space-4"
        self.game.save(update_fields=["state"])
        actions.do_travel(self.game, self.players[0].id, to_location="space-5")
        self.assertEqual(self.inv(0)["location_id"], "space-5")

    def test_travel_without_ticket_on_train_blocked(self):
        # Клетка 5 — путь поезда, без билета нельзя
        with self.assertRaises(actions.ActionError):
            actions.do_travel(
                self.game, self.players[0].id, to_location="space-5")

    def test_travel_wrong_ticket_type_blocked(self):
        # Лондон — путь корабля, билет поезда не подходит
        with self.assertRaises(actions.ActionError):
            actions.do_travel(
                self.game, self.players[0].id, to_location="london", ticket="train")

    def test_travel_missing_ticket(self):
        with self.assertRaises(actions.ActionError):
            actions.do_travel(
                self.game, self.players[0].id, to_location="london", ticket="ship")

    def test_travel_not_neighbor_blocked(self):
        # Токио не соседствует с Аркхэмом
        with self.assertRaises(actions.ActionError):
            actions.do_travel(
                self.game, self.players[0].id, to_location="tokyo", ticket="ship")

    def test_travel_same_location_blocked(self):
        with self.assertRaises(actions.ActionError):
            actions.do_travel(self.game, self.players[0].id, to_location="arkham")


class LocalMoveTests(ActionsTestBase):
    """Перемещение по местному пути (без действия, раз в раунд).

    Местные пути (paths.json): Каир — Пирамиды, Застава Мискатоника —
    Антарктида, Зачарованный лес — Ултар.
    """

    def setUp(self):
        super().setUp()
        self.game.state["world"] = {
            "cairo": {"id": "cairo", "type": "city"},
            "pyramids": {"id": "pyramids", "type": "wild"},
            "arkham": {"id": "arkham", "type": "city"},
            "london": {"id": "london", "type": "city"},
        }
        self.game.save(update_fields=["state"])

    def test_local_move_works(self):
        self.inv(0)["location_id"] = "cairo"
        self.game.save(update_fields=["state"])
        res = actions.do_local_move(
            self.game, self.players[0].id, to_location="pyramids")
        self.assertEqual(self.inv(0)["location_id"], "pyramids")
        self.assertEqual(res.path_type, "local")
        self.assertTrue(self.inv(0)["local_paths_used"])

    def test_local_move_once_per_round(self):
        self.inv(0)["location_id"] = "cairo"
        self.game.save(update_fields=["state"])
        actions.do_local_move(
            self.game, self.players[0].id, to_location="pyramids")
        with self.assertRaises(actions.ActionError):
            actions.do_local_move(
                self.game, self.players[0].id, to_location="cairo")

    def test_local_move_reset_next_round(self):
        self.inv(0)["location_id"] = "cairo"
        self.game.save(update_fields=["state"])
        actions.do_local_move(
            self.game, self.players[0].id, to_location="pyramids")
        phases.next_round(self.game)
        self.assertFalse(self.inv(0)["local_paths_used"])
        # Теперь снова можно
        actions.do_local_move(
            self.game, self.players[0].id, to_location="cairo")
        self.assertEqual(self.inv(0)["location_id"], "cairo")

    def test_local_move_not_local_path_blocked(self):
        # Аркхэм — Лондон кораблём, не местный путь
        with self.assertRaises(actions.ActionError):
            actions.do_local_move(
                self.game, self.players[0].id, to_location="london")

    def test_local_move_not_neighbor_blocked(self):
        self.inv(0)["location_id"] = "cairo"
        self.game.save(update_fields=["state"])
        with self.assertRaises(actions.ActionError):
            actions.do_local_move(
                self.game, self.players[0].id, to_location="arkham")

    def test_local_move_delayed_blocked(self):
        self.inv(0)["location_id"] = "cairo"
        self.inv(0)["delayed"] = True
        self.game.save(update_fields=["state"])
        with self.assertRaises(actions.ActionError):
            actions.do_local_move(
                self.game, self.players[0].id, to_location="pyramids")

    def test_local_move_same_location_blocked(self):
        self.inv(0)["location_id"] = "cairo"
        self.game.save(update_fields=["state"])
        with self.assertRaises(actions.ActionError):
            actions.do_local_move(
                self.game, self.players[0].id, to_location="cairo")

    def test_local_move_does_not_consume_action(self):
        # Перемещение по местному пути не регистрируется как действие
        self.inv(0)["location_id"] = "cairo"
        self.game.save(update_fields=["state"])
        actions.do_local_move(
            self.game, self.players[0].id, to_location="pyramids")
        turn = self.game.state["turn"]
        self.assertEqual(turn.get("actions_done", []), [])


class PerformActionTests(ActionsTestBase):
    def test_perform_registers_action(self):
        actions.perform_action(
            self.game, self.players[0].id, actions.ACTION_REST,
            actions.RestPayload(),
        )
        turn = phases.get_turn_state(self.game)
        self.assertIn(actions.ACTION_REST, turn.actions_done)

    def test_perform_unknown_action(self):
        with self.assertRaises(actions.ActionError):
            actions.perform_action(
                self.game, self.players[0].id, "fly", actions.RestPayload())

    def test_perform_requires_matching_payload(self):
        """Payload чужого действия → ActionError, а не «тихий» вызов."""
        with self.assertRaises(actions.ActionError):
            actions.perform_action(
                self.game, self.players[0].id, actions.ACTION_REST,
                actions.LocalPayload(),
            )

    def test_perform_trade_with_typed_payload(self):
        res = actions.perform_action(
            self.game, self.players[0].id, actions.ACTION_TRADE,
            actions.TradePayload(
                to_player_id=self.players[1].id,
                items=[actions.TradeItem(type="clue", value=1)],
            ),
        )
        self.assertEqual([(i.type, i.value) for i in res.items],
                         [("clue", 1)])
        self.assertEqual(len(self.inv(0)["inventory"]["clues"]), 1)
        self.assertEqual(len(self.inv(1)["inventory"]["clues"]), 3)


class PayloadModelTests(ActionsTestBase):
    """Модели payload действий: ловят опечатки/неверные типы."""

    def test_rest_rejects_unknown_key(self):
        with self.assertRaises(ValidationError):
            actions.RestPayload(enter_dreamland=True)

    def test_ticket_value_validated(self):
        with self.assertRaises(ValidationError):
            actions.TradeItem(type="ticket", value="plane")

    def test_trade_requires_target(self):
        with self.assertRaises(ValidationError):
            actions.TradePayload(items=[])


class LocalActionTests(ActionsTestBase):
    def test_local_marks_used(self):
        res = actions.do_local(self.game, self.players[0].id)
        self.assertEqual(res.location_id, "arkham")
        self.assertIn("arkham", self.inv(0)["local_actions_used"])

    def test_local_twice_same_round_blocked(self):
        actions.do_local(self.game, self.players[0].id)
        with self.assertRaises(actions.ActionError):
            actions.do_local(self.game, self.players[0].id)

    def test_local_wrong_location_blocked(self):
        with self.assertRaises(actions.ActionError):
            actions.do_local(self.game, self.players[0].id, location="london")

    def test_local_reset_on_new_round(self):
        actions.do_local(self.game, self.players[0].id)
        phases.next_round(self.game)
        # После нового раунда можно снова
        res = actions.do_local(self.game, self.players[0].id)
        self.assertEqual(res.location_id, "arkham")


class SpecialActionTests(ActionsTestBase):
    """Особое действие: ограничение «раз в раунд на компонент»."""

    _ext = 9100

    def _card(self, effect):
        type(self)._ext += 1
        return Card.objects.create(
            external_id=type(self)._ext, name=f"Карта {type(self)._ext}",
            card_type="Заклинание", effect=effect,
        )

    def _give(self, idx, card):
        self.inv(idx)["inventory"]["spells"].append(
            {"card_id": card.id, "name": card.name, "side": 0})
        self.game.save(update_fields=["state"])

    def _effect(self):
        return {"trigger": "on_play", "steps": [
            {"op": "restore", "target": "self", "sanity": 1},
        ]}

    def test_special_marks_component_used(self):
        card = self._card(self._effect())
        self._give(0, card)
        actions.do_special(self.game, self.players[0].id, card_id=card.id)
        self.assertIn(card.id, self.game.state["special_actions_used"])

    def test_special_twice_same_round_blocked(self):
        card = self._card(self._effect())
        self._give(0, card)
        actions.do_special(self.game, self.players[0].id, card_id=card.id)
        with self.assertRaises(actions.ActionError):
            actions.do_special(self.game, self.players[0].id, card_id=card.id)

    def test_special_blocked_for_other_owner_same_round(self):
        # Сыщик 0 выполнил действие компонента, передал карту сыщику 1 —
        # сыщик 1 не может повторить действие того же компонента в раунде.
        card = self._card(self._effect())
        self._give(0, card)
        actions.do_special(self.game, self.players[0].id, card_id=card.id)
        # передаём карту сыщику 1
        self.inv(0)["inventory"]["spells"] = []
        self._give(1, card)
        with self.assertRaises(actions.ActionError):
            actions.do_special(self.game, self.players[1].id, card_id=card.id)

    def test_special_allowed_again_new_round(self):
        card = self._card(self._effect())
        self._give(0, card)
        actions.do_special(self.game, self.players[0].id, card_id=card.id)
        phases.next_round(self.game)
        # В новом раунде компонент снова доступен
        res = actions.do_special(self.game, self.players[0].id, card_id=card.id)
        self.assertTrue(res.applied)

    def test_special_reset_clears_list(self):
        card = self._card(self._effect())
        self._give(0, card)
        actions.do_special(self.game, self.players[0].id, card_id=card.id)
        phases.next_round(self.game)
        self.assertEqual(self.game.state["special_actions_used"], [])
