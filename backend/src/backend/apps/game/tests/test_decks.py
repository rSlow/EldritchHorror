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
              sides=None):
        data = {"meta": {}}
        if sides is not None:
            data["sides"] = sides
        return Card.objects.create(
            external_id=ext_id, name=name, card_type=card_type,
            expansion=expansion, data=data, effect={})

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
            cards=[a.id, b.id], index=0, discard=[c.id]))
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
        self.set_deck("spell_deck", Deck(cards=[s1.id, s2.id], index=0))
        card = state.draw_deck_card(self.game, "spell_deck", bottom=True)
        self.assertEqual(card.id, s2.id)
        deck = state.load_game_state(self.game).spell_deck
        self.assertEqual(deck.cards, [s1.id])

    def test_draw_by_name_from_deck_then_discard(self):
        a = self._card(130, "Топор", expansion=self.core)
        b = self._card(131, "Меч", expansion=self.core)
        c = self._card(132, "Лук", expansion=self.core)
        self.set_deck("asset_deck", Deck(
            cards=[a.id, b.id], index=0, discard=[c.id]))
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
        self.set_deck("spell_deck", Deck(cards=[], index=0))
        rng = random.Random(1)
        state.return_card_to_deck(self.game, spell, rng=rng)
        deck = state.load_game_state(self.game).spell_deck
        self.assertEqual(deck.cards, [spell.id])
        self.assertEqual(deck.discard, [])

    def test_return_asset_goes_to_discard(self):
        asset = self._card(150, "Вещь", expansion=self.core)
        self.set_deck("asset_deck", Deck(cards=[], index=0))
        state.return_card_to_deck(self.game, asset)
        deck = state.load_game_state(self.game).asset_deck
        self.assertEqual(deck.discard, [asset.id])

    def test_draw_item_random_spell_from_bottom(self):
        s1 = self._card(160, "S1", card_type="Заклинание",
                        expansion=self.core)
        s2 = self._card(161, "S2", card_type="Заклинание",
                        expansion=self.core)
        self.set_deck("spell_deck", Deck(cards=[s1.id, s2.id], index=0))
        self.assertEqual(state.draw_item(self.game, "spell").id, s2.id)

    def test_draw_item_empty_returns_none(self):
        self.set_deck("artifact_deck", Deck())
        self.assertIsNone(state.draw_item(self.game, "artifact"))