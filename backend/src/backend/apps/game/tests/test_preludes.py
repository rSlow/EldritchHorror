"""Тесты прелюдий (engine/preludes.py, Game.prelude, триггеры)."""

from __future__ import annotations

from django.test import TestCase

from apps.game import services
from apps.game.engine import effects, mythos, preludes, state
from apps.game.models import Card, Game
from apps.users.models import User


class PreludeBase(TestCase):
    _ext = 80000

    def setUp(self):
        self.host = User.objects.create_user(email="pre@test.ru", password="x")
        self.game = Game.objects.create(
            code="PRE001", host=self.host, max_players=4)
        self.game.state = {
            "investigators": {},
            "doom": 15,
            "omen": 0,
            "gates": [],
            "monsters": [],
            "world": {"arkham": {"id": "arkham", "name": "Аркхэм",
                                 "type": "city", "decks": []}},
        }
        self.game.save(update_fields=["state"])

    def make_prelude(self, name="Прелюдия", effect=None):
        type(self)._ext += 1
        return Card.objects.create(
            external_id=type(self)._ext, name=name, card_type="Прелюдия",
            data={"sides": [{"title": name, "subtitle": "Прелюдия",
                             "text": ["текст"]}]},
            effect=effect or {})

    def load_state(self):
        return state.load_game_state(self.game)


class PreludeApplyTests(PreludeBase):
    def test_apply_prelude_sets_ref_and_runs_start(self):
        card = self.make_prelude(effect={
            "trigger": "on_start",
            "steps": [{"op": "place_elder_token", "place": "doom",
                       "doom_value": 5}],
        })
        preludes.apply_prelude(self.game, card)
        st = self.load_state()
        self.assertIsNotNone(st.prelude)
        self.assertEqual(st.prelude.card_id, card.id)
        self.assertEqual(st.prelude.name, "Прелюдия")
        self.assertEqual(st.elder_tokens.doom, {5: 1})

    def test_apply_configured_prelude(self):
        self.assertIsNone(preludes.apply_configured_prelude(self.game))
        card = self.make_prelude(effect={
            "trigger": "on_start",
            "steps": [{"op": "place_elder_token", "place": "omen",
                       "symbol": "зелёный"}],
        })
        self.game.prelude = card
        self.game.save(update_fields=["prelude"])
        preludes.apply_configured_prelude(self.game)
        self.assertEqual(self.load_state().elder_tokens.omen, {0: 1})

    def test_prelude_trigger_on_doom(self):
        card = self.make_prelude(effect={
            "trigger": "on_doom",
            "steps": [{"op": "place_elder_token", "place": "location",
                       "location": "arkham"}],
        })
        self.game.prelude = card
        self.game.save(update_fields=["prelude"])
        preludes.apply_prelude(self.game, card)
        mythos.modify_doom(self.game, -1)
        self.assertEqual(
            self.load_state().elder_tokens.locations, {"arkham": 1})

    def test_prelude_trigger_on_omen(self):
        card = self.make_prelude(effect={
            "trigger": "on_omen",
            "steps": [{"op": "place_elder_token", "place": "location",
                       "location": "arkham"}],
        })
        self.game.prelude = card
        self.game.save(update_fields=["prelude"])
        preludes.apply_prelude(self.game, card)
        mythos.advance_omen(self.game, 1)
        self.assertEqual(
            self.load_state().elder_tokens.locations, {"arkham": 1})


class PreludeSettingsTests(PreludeBase):
    def test_update_settings_sets_and_clears_prelude(self):
        prelude = self.make_prelude("Апокалипсис грядёт")
        services.update_settings(self.host, self.game, prelude_id=prelude.id)
        self.game.refresh_from_db()
        self.assertEqual(self.game.prelude_id, prelude.id)
        services.update_settings(self.host, self.game, prelude_id=None)
        self.game.refresh_from_db()
        self.assertIsNone(self.game.prelude_id)

    def test_update_settings_rejects_non_prelude(self):
        card = Card.objects.create(
            external_id=80100, name="Актив", card_type="Актив", data={},
            effect={})
        with self.assertRaises(services.LobbyError):
            services.update_settings(
                self.host, self.game, prelude_id=card.id)
