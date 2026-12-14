"""Тесты предметных колод и сброса (`engine/state.py`)."""

from __future__ import annotations

import random

from django.test import TestCase

from apps.game.engine import state
from apps.game.engine.state_models import Deck
from apps.game.models import Card, Expansion, Game
from apps.users.models import User


class DeckTestBase(TestCase):
    def setUp(self):
        self.host = User.objects.create_user(email="d@test.ru", password="x")
        self.game = Game.objects.create(
            code="DECK01", host=self.host, max_players=4)
        self.core = Expansion.objects.create(code="core", name="Базовая игра")
        self.other = Expansion.objects.create(code="other", name="Другое")
        self.game.expansions.add(self.core)

    def _card(self, ext_id, name, card_type="Актив", *, expansion=None,
              sides=None, subtype="", cost=None):
        data = {"meta": {}}
        if sides is not None:
            data["sides"] = sides
        return Card.objects.create(
            external_id=ext_id, name=name, card_type=card_type,
            expansion=expansion, data=data, effect={},
            subtype=subtype, cost=cost)

    def set_deck(self, attr, deck):
        self.game.state = self.game.state or {}
        self.game.state[attr] = deck.model_dump()
        self.game.save(update_fields=["state"])


class BuildDeckTests(DeckTestBase):
    def test_filters_by_expansions(self):
        core_card = self._card(100, "Книга", expansion=self.core)
        self._card(101, "Другое", expansion=self.other)
        deck = state.build_item_deck(self.game, "Актив")
        self.assertEqual(deck.cards, [core_card.id])

    def test_draw_top_and_reshuffle_discard(self):
        a = self._card(110, "A", expansion=self.core)
        b = self._card(111, "B", expansion=self.core)
        c = self._card(112, "C", expansion=self.core)
        self.set_deck("asset_deck", Deck(
            cards=[a.id, b.id], discard=[c.id]))
        self.assertEqual(state.draw_deck_card(
            self.game, "asset_deck").id, a.id)
        self.assertEqual(state.draw_deck_card(
            self.game, "asset_deck").id, b.id)
        # Колода исчерпана — тянем из перемешанного сброса
        self.assertEqual(state.draw_deck_card(
            self.game, "asset_deck").id, c.id)
        deck = state.load_game_state(self.game).asset_deck
        self.assertEqual(deck.discard, [])

    def test_draw_bottom_takes_last(self):
        s1 = self._card(120, "S1", card_type="Заклинание",
                        expansion=self.core)
        s2 = self._card(121, "S2", card_type="Заклинание",
                        expansion=self.core)
        self.set_deck("spell_deck", Deck(cards=[s1.id, s2.id]))
        card = state.draw_deck_card(self.game, "spell_deck", bottom=True)
        self.assertEqual(card.id, s2.id)
        deck = state.load_game_state(self.game).spell_deck
        self.assertEqual(deck.cards, [s1.id])

    def test_draw_by_name_from_deck_then_discard(self):
        a = self._card(130, "Топор", expansion=self.core)
        b = self._card(131, "Меч", expansion=self.core)
        c = self._card(132, "Лук", expansion=self.core)
        self.set_deck("asset_deck", Deck(
            cards=[a.id, b.id], discard=[c.id]))
        self.assertEqual(
            state.draw_deck_by_name(self.game, "asset_deck", "Меч").id,
            b.id)
        self.assertEqual(
            state.draw_deck_by_name(self.game, "asset_deck", "Лук").id,
            c.id)
        self.assertIsNone(
            state.draw_deck_by_name(self.game, "asset_deck", "Нет"))

    def test_return_two_sided_shuffles_into_remaining(self):
        spell = self._card(
            140, "Чары", card_type="Заклинание", expansion=self.core,
            sides=[{"side": 0}, {"side": 1}])
        self.set_deck("spell_deck", Deck(cards=[]))
        rng = random.Random(1)
        state.return_card_to_deck(self.game, spell, rng=rng)
        deck = state.load_game_state(self.game).spell_deck
        self.assertEqual(deck.cards, [spell.id])
        self.assertEqual(deck.discard, [])

    def test_return_asset_goes_to_discard(self):
        asset = self._card(150, "Вещь", expansion=self.core)
        self.set_deck("asset_deck", Deck(cards=[]))
        state.return_card_to_deck(self.game, asset)
        deck = state.load_game_state(self.game).asset_deck
        self.assertEqual(deck.discard, [asset.id])

    def test_draw_item_random_spell_from_bottom(self):
        s1 = self._card(160, "S1", card_type="Заклинание",
                        expansion=self.core)
        s2 = self._card(161, "S2", card_type="Заклинание",
                        expansion=self.core)
        self.set_deck("spell_deck", Deck(cards=[s1.id, s2.id]))
        self.assertEqual(state.draw_item(self.game, "spell").id, s2.id)

    def test_draw_item_empty_returns_none(self):
        self.set_deck("artifact_deck", Deck())
        self.assertIsNone(state.draw_item(self.game, "artifact"))


class DeckModelTests(TestCase):
    """Модель `Deck`: неоткрытые карты + сброс (без index)."""

    def test_take_top_and_bottom(self):
        deck = Deck(cards=[1, 2, 3])
        self.assertEqual(deck.take_top(random.Random(1)), 1)
        self.assertEqual(deck.take_bottom(random.Random(1)), 3)
        self.assertEqual(deck.cards, [2])

    def test_reshuffle_discard_when_empty(self):
        deck = Deck(cards=[], discard=[4, 5])
        card = deck.take_top(random.Random(1))
        self.assertIn(card, (4, 5))
        self.assertEqual(deck.discard, [])
        self.assertEqual(len(deck.cards), 1)

    def test_take_by_id_from_cards_and_discard(self):
        deck = Deck(cards=[1, 2], discard=[3])
        self.assertTrue(deck.take_by_id(2))
        self.assertTrue(deck.take_by_id(3))
        self.assertFalse(deck.take_by_id(99))
        self.assertEqual(deck.cards, [1])
        self.assertEqual(deck.discard, [])

    def test_is_empty(self):
        self.assertTrue(Deck().is_empty())
        self.assertFalse(Deck(cards=[1]).is_empty())
        self.assertFalse(Deck(discard=[1]).is_empty())


class FilteredDrawTests(DeckTestBase):
    """Добор по подтипу/цене/резерву, уникальные (в т.ч. «Задачи»), состояния."""

    def test_draw_by_subtype(self):
        weapon = self._card(
            200, "Револьвер", expansion=self.core, subtype="Вещь — Оружие")
        ally = self._card(
            201, "Помощник", expansion=self.core, subtype="Союзник — Персонаж")
        self.set_deck("asset_deck", Deck(cards=[weapon.id, ally.id]))
        card = state.draw_item(self.game, "asset", subtype="Союзник")
        self.assertEqual(card.id, ally.id)
        deck = state.load_game_state(self.game).asset_deck
        self.assertNotIn(ally.id, deck.cards)
        self.assertIn(weapon.id, deck.cards)

    def test_draw_max_cost(self):
        cheap = self._card(210, "Камень", expansion=self.core, cost=1)
        pricey = self._card(211, "Реликвия", expansion=self.core, cost=4)
        self.set_deck("asset_deck", Deck(cards=[pricey.id, cheap.id]))
        card = state.draw_item(self.game, "asset", max_cost=2)
        self.assertEqual(card.id, cheap.id)

    def test_draw_from_reserve_refills(self):
        ally = self._card(
            220, "Друг", expansion=self.core, subtype="Союзник")
        others = [
            self._card(221 + i, f"Вещь {i}", expansion=self.core,
                       subtype="Вещь")
            for i in range(4)
        ]
        reserve = [others[0].id, ally.id, others[1].id, others[2].id]
        deck_cards = [others[3].id]
        self.set_deck("asset_deck", Deck(cards=deck_cards))
        self.game.state["asset_reserve"] = list(reserve)
        self.game.save(update_fields=["state"])

        card = state.draw_item(
            self.game, "asset", subtype="Союзник", from_reserve=True)
        self.assertEqual(card.id, ally.id)
        self.assertNotIn(ally.id, self.game.state["asset_reserve"])
        self.assertEqual(len(self.game.state["asset_reserve"]), 4)
        self.assertIn(others[3].id, self.game.state["asset_reserve"])

    def test_unique_random_includes_tasks(self):
        # «Задача» — обычный подтип уникального актива (не исключается).
        task = self._card(
            230, "Задание", card_type="Уникальный актив",
            expansion=self.core, subtype="Задача")
        ally = self._card(
            231, "Альберт", card_type="Уникальный актив",
            expansion=self.core, subtype="Союзник — Персонаж")
        # Уникальные активы — двусторонняя колода: случайная карта снизу.
        self.set_deck("unique_deck", Deck(cards=[ally.id, task.id]))
        card = state.draw_item(self.game, "unique")
        self.assertEqual(card.id, task.id)
        deck = state.load_game_state(self.game).unique_deck
        self.assertNotIn(task.id, deck.cards)

    def test_unique_explicit_task_draw(self):
        task = self._card(
            232, "Задание 2", card_type="Уникальный актив",
            expansion=self.core, subtype="Задача")
        self.set_deck("unique_deck", Deck(cards=[task.id]))
        card = state.draw_item(self.game, "unique", subtype="Задача")
        self.assertEqual(card.id, task.id)

    def test_draw_condition_by_subtype(self):
        madness = self._card(
            240, "Безумие", card_type="Состояние", expansion=self.core,
            subtype="Безумие")
        gift = self._card(
            241, "Дар", card_type="Состояние", expansion=self.core,
            subtype="Дар")
        self.set_deck("condition_deck", Deck(cards=[madness.id, gift.id]))
        card = state.draw_condition(self.game, subtype="Дар")
        self.assertEqual(card.id, gift.id)

    def test_take_card_from_decks_removes_from_deck_and_reserve(self):
        a = self._card(250, "A", expansion=self.core)
        b = self._card(251, "B", expansion=self.core)
        self.set_deck("asset_deck", Deck(cards=[a.id]))
        self.game.state["asset_reserve"] = [b.id]
        self.game.save(update_fields=["state"])
        self.assertTrue(state.take_card_from_decks(self.game, a))
        self.assertTrue(state.take_card_from_decks(self.game, b))
        deck = state.load_game_state(self.game).asset_deck
        self.assertEqual(deck.cards, [])
        self.assertNotIn(b.id, self.game.state["asset_reserve"])

    def test_named_asset_taken_from_reserve_first(self):
        named = self._card(260, "Личный помощник", expansion=self.core)
        other = self._card(261, "Вещь", expansion=self.core)
        self.set_deck("asset_deck", Deck(cards=[other.id]))
        self.game.state["asset_reserve"] = [named.id]
        self.game.save(update_fields=["state"])
        card = state.draw_item(
            self.game, "asset", name="Личный помощник")
        self.assertEqual(card.id, named.id)
        self.assertEqual(self.game.state["asset_reserve"], [other.id])

    def test_draw_from_reserve_non_asset_raises(self):
        self.set_deck("artifact_deck", Deck(cards=[]))
        with self.assertRaises(ValueError):
            state.draw_item(self.game, "artifact", from_reserve=True)

    def test_take_card_from_decks_ignores_non_asset_reserve(self):
        # В резерве только активы: артефакт с id в резерве не забираем.
        artifact = self._card(252, "Статуя", card_type="Артефакт",
                              expansion=self.core)
        self.set_deck("artifact_deck", Deck(cards=[artifact.id]))
        self.game.state["asset_reserve"] = [artifact.id]
        self.game.save(update_fields=["state"])
        self.assertTrue(state.take_card_from_decks(self.game, artifact))
        self.assertEqual(self.game.state["asset_reserve"], [artifact.id])