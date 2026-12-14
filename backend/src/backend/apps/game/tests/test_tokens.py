"""Тесты жетонов врат (стопка/сброс) и улик (банк/сброс)."""

from __future__ import annotations

import io
import json
import random

from apps.game import services
from apps.game.engine import actions, effects, mythos, reactions, tokens
from apps.game.engine import world as world_mod
from apps.game.models import Card
from apps.game.tests.test_actions import ActionsTestBase


class TokenAbilitiesTestBase(ActionsTestBase):
    def setUp(self):
        super().setUp()
        self.game.lead_investigator = self.players[0]
        self.game.save(update_fields=["lead_investigator"])
        self._sheet_seq = 0

    def _set_gate_deck(self, cards, discard=None):
        self.game.state["gate_deck"] = {
            "cards": [
                {"location_id": loc, "symbol": sym} for loc, sym in cards],
            "discard": [
                {"location_id": loc, "symbol": sym}
                for loc, sym in (discard or [])],
        }
        self.game.save(update_fields=["state"])

    def _set_clue_deck(self, cards, discard=None):
        self.game.state["clue_deck"] = {
            "cards": [{"location_id": loc} for loc in cards],
            "discard": [{"location_id": loc} for loc in (discard or [])],
        }
        self.game.save(update_fields=["state"])

    def _sheet(self, idx: int, ext_id: int) -> Card:
        data = json.load(io.open(
            "data/effects/investigators.json", encoding="utf-8"))
        self._sheet_seq += 1
        card = Card.objects.create(
            external_id=99500 + self._sheet_seq,
            name=f"Лист {idx}", card_type="Лист сыщика",
            effect=data[str(ext_id)])
        self.inv(idx)["card_id"] = card.id
        self.game.save(update_fields=["state"])
        return card

    def _gate_cards(self) -> list[dict]:
        return list(self.game.state["gate_deck"]["cards"])

    def _clue_cards(self) -> list[dict]:
        return list(self.game.state["clue_deck"]["cards"])


class TokenDataTests(TokenAbilitiesTestBase):
    def test_tokens_data_and_initial_state(self):
        from apps.game.engine.state import build_initial_state

        self.assertEqual(len(tokens.gate_token_defs()), 27)
        self.assertEqual(len(tokens.clue_token_defs()), 55)
        state = build_initial_state(self.game, [], rng=random.Random(1))
        world = world_mod.build_world(None)
        for gate in tokens.gate_token_defs():
            self.assertIn(gate["location_id"], world)
            self.assertIn(gate["symbol"], mythos.OMEN_SYMBOLS)
        self.assertEqual(len(state.gate_deck.cards), 27)
        self.assertEqual(len(state.clue_deck.cards), 55)
        self.assertEqual(
            {t.location_id for t in state.clue_deck.cards},
            set(state.world.keys()))
        self.assertEqual(state.gate_deck.discard, [])
        self.assertEqual(state.clue_deck.discard, [])

    def test_build_decks_filter_by_expansion(self):
        gate_deck = tokens.build_gate_deck({"core"}, rng=random.Random(1))
        self.assertEqual(len(gate_deck.cards), 9)
        gate_utp = tokens.build_gate_deck(
            {"core", "utp"}, rng=random.Random(1))
        self.assertEqual(len(gate_utp.cards), 15)  # core 9 + utp 6

    def test_public_state_hides_token_order(self):
        self._set_gate_deck([("london", "синий"), ("arkham", "красный")])
        self._set_clue_deck(["london", "arkham"], discard=["amazon"])
        public = services._public_state(self.game.state)
        self.assertEqual(public["gate_deck"]["remaining"], 2)
        self.assertEqual(public["clue_deck"]["remaining"], 2)
        self.assertEqual(
            public["clue_deck"]["discard"], [{"location_id": "amazon"}])
        self.assertNotIn("cards", public["gate_deck"])


class GateTokenTests(TokenAbilitiesTestBase):
    def test_open_gate_uses_token_location_and_symbol(self):
        self._set_gate_deck([("london", "синий"), ("arkham", "красный")])
        res = mythos.open_gate(self.game, rng=random.Random(1))
        self.assertEqual(res.location_id, "london")
        self.assertEqual(res.symbol, "синий")
        self.assertIsNotNone(res.monster_token_id)
        gate = self.game.state["gates"][0]
        self.assertEqual(gate["location_id"], "london")
        self.assertEqual(gate["symbol"], "синий")
        self.assertEqual(gate["token_location_id"], "london")
        self.assertEqual(
            [t["location_id"] for t in self._gate_cards()], ["arkham"])
        self.assertEqual(
            self.game.state["monsters"][0]["location_id"], "london")

    def test_open_gate_refills_from_discard(self):
        self._set_gate_deck([], discard=[("arkham", "красный")])
        res = mythos.open_gate(self.game, rng=random.Random(1))
        self.assertEqual(res.location_id, "arkham")
        self.assertEqual(res.symbol, "красный")
        self.assertEqual(self._gate_cards(), [])
        self.assertEqual(self.game.state["gate_deck"]["discard"], [])

    def test_open_gate_exhausted_raises_doom(self):
        self.game.state["doom"] = 15
        self._set_gate_deck([], discard=[])
        res = mythos.open_gate(self.game, rng=random.Random(1))
        self.assertEqual(res.location_id, "")
        self.assertIsNone(res.monster_token_id)
        self.assertEqual(res.doom, 16)
        self.assertEqual(self.game.state["gates"], [])

    def test_close_gate_returns_token_to_discard(self):
        self._set_gate_deck([("london", "синий")])
        mythos.open_gate(self.game, rng=random.Random(1))
        effects.apply_effect(
            self.game,
            {"steps": [{"op": "close_gate", "location": "london"}]},
            {"player_id": self.players[0].id})
        self.assertEqual(self.game.state["gates"], [])
        discard = self.game.state["gate_deck"]["discard"]
        self.assertEqual(
            discard, [{"location_id": "london", "symbol": "синий"}])

    def test_explicit_location_uses_matching_token(self):
        self._set_gate_deck([("london", "синий"), ("arkham", "красный")])
        res = mythos.open_gate(self.game, "arkham")
        self.assertEqual(res.symbol, "красный")
        self.assertEqual(
            [t["location_id"] for t in self._gate_cards()], ["london"])

    def test_choose_gate_token_reorders_stack(self):
        self._set_gate_deck([
            ("london", "синий"),
            ("arkham", "красный"),
            ("amazon", "зелёный"),
        ])
        self._sheet(0, 1)  # Акачи
        res = actions.do_special(self.game, self.players[0].id)
        self.assertTrue(res.applied)
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "gate_token")
        self.assertEqual(pending.options, ["0", "1"])
        self.assertEqual(
            [(c.data.get("location_id"), c.data.get("symbol"))
             for c in pending.choices],
            [("london", "синий"), ("arkham", "красный")])
        reactions.resolve(
            self.game, self.players[0].id, pending.id, apply=True,
            choice={"gate_token": 1})
        # Выбранный (arkham) — наверх; остальные верхние (london) — под низ,
        # невыбранная часть стопки (amazon) остаётся между ними.
        self.assertEqual(
            [t["location_id"] for t in self._gate_cards()],
            ["arkham", "amazon", "london"])

    def test_choose_gate_token_refills_from_discard_to_bottom(self):
        self._set_gate_deck(
            [("london", "синий")], discard=[("amazon", "зелёный")])
        self._sheet(0, 1)
        actions.do_special(self.game, self.players[0].id)
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "gate_token")
        # «amazon» из сброса добавился ПОД низ: верх остался london
        self.assertEqual(
            [t["location_id"] for t in self._gate_cards()],
            ["london", "amazon"])
        reactions.resolve(
            self.game, self.players[0].id, pending.id, apply=True,
            choice={"gate_token": 0})
        self.assertEqual(
            [t["location_id"] for t in self._gate_cards()],
            ["london", "amazon"])

    def test_choose_gate_token_less_than_two_skips(self):
        self._set_gate_deck([("london", "синий")])
        self._sheet(0, 1)
        res = actions.do_special(self.game, self.players[0].id)
        self.assertTrue(res.applied)
        self.assertIsNone(reactions.get_pending(self.game))
        self.assertTrue(res.log[0].skipped)
        self.assertEqual(
            [t["location_id"] for t in self._gate_cards()], ["london"])


class ClueTokenTests(TokenAbilitiesTestBase):
    def test_place_clues_uses_bank_faces(self):
        self._set_clue_deck(["london", "arkham"])
        res = mythos.place_clues(self.game, 2, rng=random.Random(1))
        self.assertEqual(res.placed, ["london", "arkham"])
        self.assertEqual(self._clue_cards(), [])
        self.assertEqual(
            [(c["location_id"], c["token_location_id"])
             for c in self.game.state["clues_on_board"]],
            [("london", "london"), ("arkham", "arkham")])

    def test_place_clue_explicit_ignores_face_keeps_token(self):
        self._set_clue_deck(["london"])
        effects.apply_effect(
            self.game,
            {"steps": [{"op": "place_clue", "location": "arkham"}]},
            {"player_id": self.players[0].id})
        clue = self.game.state["clues_on_board"][0]
        self.assertEqual(clue["location_id"], "arkham")
        self.assertEqual(clue["token_location_id"], "london")
        self.assertEqual(self._clue_cards(), [])
        effects.apply_effect(
            self.game,
            {"steps": [{"op": "discard_clue", "location": "arkham"}]},
            {"player_id": self.players[0].id})
        self.assertEqual(self.game.state["clues_on_board"], [])
        self.assertEqual(
            self.game.state["clue_deck"]["discard"],
            [{"location_id": "london"}])

    def test_take_clue_keeps_face_and_spend_returns_token(self):
        self._set_clue_deck([])
        self.game.state["clues_on_board"] = [
            {"location_id": "arkham", "token_location_id": "london"}]
        inv = self.inv(0)
        inv["inventory"]["clues"] = []
        self.game.save(update_fields=["state"])
        effects.apply_effect(
            self.game,
            {"steps": [{"op": "take_clue", "target": "self"}]},
            {"player_id": self.players[0].id, "location": "arkham"})
        self.assertEqual(self.game.state["clues_on_board"], [])
        inv = self.inv(0)
        self.assertEqual(len(inv["inventory"]["clues"]), 1)
        self.assertEqual(
            inv["inventory"]["clues"][0]["location_id"], "london")
        # Трата улики возвращает жетон в сброс банка
        effects.apply_effect(
            self.game,
            {"steps": [{"op": "spend", "target": "self", "clues": 1}]},
            {"player_id": self.players[0].id})
        self.assertEqual(
            self.game.state["clue_deck"]["discard"],
            [{"location_id": "london"}])

    def test_gain_clues_draws_from_bank(self):
        self._set_clue_deck(["london"])
        inv = self.inv(0)
        inv["inventory"]["clues"] = []
        self.game.save(update_fields=["state"])
        effects.apply_effect(
            self.game,
            {"steps": [{"op": "gain", "target": "self", "clues": 1}]},
            {"player_id": self.players[0].id})
        inv = self.inv(0)
        self.assertEqual(len(inv["inventory"]["clues"]), 1)
        self.assertEqual(
            inv["inventory"]["clues"][0]["location_id"], "london")

    def test_random_location_discards_token(self):
        self._set_clue_deck(["london"], discard=["arkham"])
        loc = mythos.random_location(self.game, rng=random.Random(1))
        self.assertEqual(loc, "london")
        self.assertEqual(self._clue_cards(), [])
        self.assertEqual(
            [t["location_id"] for t in
             self.game.state["clue_deck"]["discard"]],
            ["arkham", "london"])
        # Банк пуст — берём из сброса (перетасовка)
        loc2 = mythos.random_location(self.game, rng=random.Random(2))
        self.assertIn(loc2, ("arkham", "london"))

    def test_random_location_empty_returns_none(self):
        self._set_clue_deck([], discard=[])
        self.assertIsNone(mythos.random_location(self.game))

    def test_place_clues_empty_bank_lead_choice(self):
        self._set_clue_deck([], discard=[])
        res = mythos.place_clues(self.game, 1, rng=random.Random(1))
        self.assertEqual(res.placed, [])
        self.assertEqual(len(res.pending_ids), 1)
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "location")
        self.assertEqual(pending.player_id, self.players[0].id)
        self.assertEqual(
            set(pending.options), {"arkham", "london", "amazon"})
        reactions.resolve(
            self.game, self.players[0].id, pending.id, apply=True,
            location="amazon")
        clues = self.game.state["clues_on_board"]
        self.assertEqual(len(clues), 1)
        self.assertEqual(clues[0]["location_id"], "amazon")
        self.assertEqual(clues[0]["token_location_id"], "")

    def test_place_clue_random_without_tokens_lead_choice(self):
        self._set_clue_deck([], discard=[])
        res = effects.apply_effect(
            self.game,
            {"steps": [{"op": "place_clue"}]},
            {"player_id": self.players[0].id, "location": "arkham"})
        self.assertTrue(res["log"][0].pending_ids)
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "location")
        reactions.resolve(
            self.game, self.players[0].id, pending.id, apply=True,
            location="london")
        self.assertEqual(
            self.game.state["clues_on_board"][0]["location_id"], "london")
