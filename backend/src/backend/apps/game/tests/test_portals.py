"""Тесты Мира грёз (срез B): перевёрнутые жетоны врат, порталы, врата."""

from __future__ import annotations

import random

from apps.game.engine import actions, effects, mythos, portals, reactions, tokens
from apps.game.engine import state as state_mod
from apps.game.engine.actions import ActionError
from apps.game.engine.reactions import ReactionError
from apps.game.tests.test_tokens import TokenAbilitiesTestBase


class GateRevealBase(TokenAbilitiesTestBase):
    def _state(self):
        return state_mod.load_game_state(self.game)

    def _save(self, gs):
        state_mod.save_game_state(self.game, gs)

    def _locations(self) -> list[str]:
        return [t["location_id"] for t in self._gate_cards()]


class GateRevealTests(GateRevealBase):
    def test_reveal_marks_top_face_up(self):
        self._set_gate_deck([
            ("london", "синий"),
            ("arkham", "красный"),
            ("amazon", "зелёный"),
        ])
        st = self._state()
        top = tokens.reveal_gate_tokens(st, 2)
        self._save(st)
        self.assertEqual([t.location_id for t in top], ["london", "arkham"])
        self.assertTrue(all(t.face_up for t in top))
        cards = self._gate_cards()
        self.assertEqual(
            [bool(c.get("face_up")) for c in cards], [True, True, False])

    def test_reveal_refills_discard_under_bottom(self):
        self._set_gate_deck(
            [("london", "синий")], discard=[("arkham", "красный")])
        st = self._state()
        tokens.reveal_gate_tokens(st, 2, rng=random.Random(1))
        self._save(st)
        cards = self._gate_cards()
        self.assertEqual(len(cards), 2)
        # Верх остался london (сброс лёг ПОД низ), оба жетона лицом вверх
        self.assertEqual(cards[0]["location_id"], "london")
        self.assertTrue(all(c.get("face_up") for c in cards))
        self.assertEqual(self.game.state["gate_deck"]["discard"], [])

    def test_shuffle_resets_face_up(self):
        self._set_gate_deck([
            ("london", "синий"), ("arkham", "красный"),
            ("amazon", "зелёный")])
        st = self._state()
        tokens.reveal_gate_tokens(st, 2)
        self._save(st)
        st = self._state()
        tokens.shuffle_gate_stack(st, rng=random.Random(3))
        self._save(st)
        cards = self._gate_cards()
        self.assertEqual(
            sorted(c["location_id"] for c in cards),
            ["amazon", "arkham", "london"])
        self.assertFalse(any(c.get("face_up") for c in cards))

    def test_rearrange_moves_tokens_to_bottom(self):
        self._set_gate_deck([
            ("london", "синий"), ("arkham", "красный"),
            ("amazon", "зелёный"), ("moon", "жёлтый")])
        st = self._state()
        new_top = tokens.rearrange_gate_tokens(
            st, top_indices=[2, 0], bottom_indices=[1], count=3)
        self._save(st)
        self.assertEqual(
            [t.location_id for t in new_top], ["amazon", "london"])
        # новый верх = сохранившийся хвост стопки (moon), затем сброшенное вниз
        self.assertEqual(
            self._locations(), ["amazon", "london", "moon", "arkham"])

    def test_rearrange_invalid_indices_returns_none(self):
        self._set_gate_deck([("london", "синий"), ("arkham", "красный")])
        st = self._state()
        # 0 и 1 повторены
        self.assertIsNone(tokens.rearrange_gate_tokens(
            st, top_indices=[0], bottom_indices=[0], count=2))
        # жетонов меньше, чем count
        self.assertIsNone(tokens.rearrange_gate_tokens(
            st, top_indices=[0, 1], bottom_indices=[2], count=3))


class PortalTests(GateRevealBase):
    def setUp(self):
        super().setUp()
        world = self.game.state["world"]
        for loc in ("unknown-kadath", "moon", "underworld"):
            world[loc] = {"id": loc, "type": "wild", "expansion": "dl"}
        self.game.save(update_fields=["state"])

    def test_spawn_portal_skips_dreamlands_and_reveals(self):
        self._set_gate_deck([
            ("moon", "жёлтый"), ("london", "синий"),
            ("arkham", "красный")])
        st = self._state()
        portal = portals.spawn_portal(st, "unknown-kadath")
        self._save(st)
        self.assertIsNotNone(portal)
        self.assertEqual(portal.location_id, "london")
        self.assertEqual(portal.dreamlands_location_id, "unknown-kadath")
        # Перевёрнутые врата: moon (пропущен) и london (портал) — лицом вверх
        cards = self._gate_cards()
        self.assertEqual(
            [bool(c.get("face_up")) for c in cards], [True, True, False])

    def test_spawn_portal_skips_location_with_portal(self):
        self.game.state["portals"] = [{
            "location_id": "london", "dreamlands_location_id": "moon"}]
        self.game.save(update_fields=["state"])
        self._set_gate_deck([
            ("london", "синий"), ("arkham", "красный")])
        st = self._state()
        portal = portals.spawn_portal(st, "underworld")
        self._save(st)
        self.assertIsNotNone(portal)
        self.assertEqual(portal.location_id, "arkham")
        self.assertEqual(len(self.game.state["portals"]), 2)

    def test_spawn_portal_refills_discard_under_bottom(self):
        self._set_gate_deck(
            [("moon", "жёлтый")], discard=[("london", "синий")])
        st = self._state()
        portal = portals.spawn_portal(st, "underworld")
        self._save(st)
        self.assertIsNotNone(portal)
        self.assertEqual(portal.location_id, "london")
        self.assertEqual(self._locations(), ["moon", "london"])
        self.assertTrue(all(
            c.get("face_up") for c in self._gate_cards()))

    def test_spawn_portal_none_when_no_tokens(self):
        self._set_gate_deck([])
        st = self._state()
        self.assertIsNone(portals.spawn_portal(st, "moon"))

    def test_setup_portals_creates_three(self):
        self._set_gate_deck([
            ("moon", "жёлтый"), ("arkham", "красный"),
            ("london", "синий"), ("amazon", "зелёный")])
        st = self._state()
        created = portals.setup_portals(st)
        self._save(st)
        self.assertEqual(len(created), 3)
        self.assertEqual(
            [(p.location_id, p.dreamlands_location_id) for p in created],
            [
                ("arkham", "unknown-kadath"),
                ("london", "moon"),
                ("amazon", "underworld"),
            ])

    def test_setup_portals_skipped_without_dreamlands(self):
        for loc in ("unknown-kadath", "moon", "underworld"):
            self.game.state["world"].pop(loc)
        self.game.save(update_fields=["state"])
        self._set_gate_deck([("arkham", "красный")])
        st = self._state()
        self.assertEqual(portals.setup_portals(st), [])
        self.assertEqual(st.portals, [])

    def test_open_gate_at_portal_location_redirects(self):
        self.game.state["portals"] = [{
            "location_id": "arkham", "dreamlands_location_id": "moon"}]
        self.game.save(update_fields=["state"])
        self._set_gate_deck([("arkham", "красный")])
        res = mythos.open_gate(self.game, "arkham", symbol="синий")
        self.assertEqual(res.location_id, "moon")
        gates = self.game.state["gates"]
        self.assertEqual(gates[0]["location_id"], "moon")
        self.assertEqual(gates[0]["token_location_id"], "arkham")

    def test_portal_gives_local_path_both_ways(self):
        self.game.state["portals"] = [{
            "location_id": "arkham", "dreamlands_location_id": "moon"}]
        self.game.save(update_fields=["state"])
        st = self._state()
        self.assertEqual(
            portals.path_type(st, "arkham", "moon"), "local")
        self.assertEqual(
            portals.path_type(st, "moon", "arkham"), "local")
        self.assertIn(
            "moon", [e["to"] for e in portals.neighbors(st, "arkham")])
        self.assertIsNone(portals.path_type(st, "arkham", "nowhere"))

    def test_local_move_through_portal(self):
        self.game.state["portals"] = [{
            "location_id": "arkham", "dreamlands_location_id": "moon"}]
        self.game.save(update_fields=["state"])
        res = actions.do_local_move(
            self.game, self.players[0].id, to_location="moon")
        self.assertEqual(res.to_location, "moon")
        self.assertEqual(res.path_type, "local")
        self.assertEqual(self.inv(0)["location_id"], "moon")
        with self.assertRaises(ActionError):
            actions.do_local_move(
                self.game, self.players[0].id, to_location="arkham")


class LookGateTokensTests(GateRevealBase):
    def _apply_look(self, count: int = 3, steps=None):
        effect = {"steps": [{
            "op": "look_gate_tokens", "count": count,
            "prompt": "Разложите жетоны", "steps": list(steps or []),
        }]}
        return effects.apply_effect(
            self.game, effect, {"player_id": self.players[0].id})

    def test_look_gate_tokens_sets_pending_and_rearranges(self):
        self._set_gate_deck([
            ("london", "синий"), ("arkham", "красный"),
            ("amazon", "зелёный"), ("moon", "жёлтый")])
        res = self._apply_look(3)
        entry = res["log"][0]
        self.assertEqual(entry.op, "look_gate_tokens")
        self.assertTrue(entry.pending)
        self.assertEqual(
            [t.location_id for t in entry.tokens],
            ["london", "arkham", "amazon"])
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "gate_tokens")
        self.assertEqual(pending.options, ["0", "1", "2"])
        reactions.resolve(
            self.game, self.players[0].id, pending.id, apply=True,
            choice={"gate_tokens_top": [2], "gate_tokens_bottom": [0, 1]})
        # amazon наверх; moon остаётся в середине; london и arkham под низ
        self.assertEqual(
            self._locations(),
            ["amazon", "moon", "london", "arkham"])

    def test_look_gate_tokens_partial_top_only(self):
        self._set_gate_deck([
            ("london", "синий"), ("arkham", "красный"),
            ("amazon", "зелёный")])
        self._apply_look(3)
        pending = reactions.get_pending(self.game)
        reactions.resolve(
            self.game, self.players[0].id, pending.id, apply=True,
            choice={"gate_tokens_top": [1]})
        # Неуказанные жетоны возвращаются наверх в исходном порядке
        self.assertEqual(
            self._locations(), ["arkham", "london", "amazon"])

    def test_look_gate_tokens_partial_bottom_only(self):
        self._set_gate_deck([
            ("london", "синий"), ("arkham", "красный"),
            ("amazon", "зелёный")])
        self._apply_look(3)
        pending = reactions.get_pending(self.game)
        reactions.resolve(
            self.game, self.players[0].id, pending.id, apply=True,
            choice={"gate_tokens_bottom": [1]})
        self.assertEqual(
            self._locations(), ["arkham", "london", "amazon"])

    def test_look_gate_tokens_invalid_choice_raises(self):
        self._set_gate_deck([
            ("london", "синий"), ("arkham", "красный")])
        self._apply_look(2)
        pending = reactions.get_pending(self.game)
        with self.assertRaises(ReactionError):
            reactions.resolve(
                self.game, self.players[0].id, pending.id, apply=True,
                choice={"gate_tokens_top": [0], "gate_tokens_bottom": [0]})
        with self.assertRaises(ReactionError):
            reactions.resolve(
                self.game, self.players[0].id, pending.id, apply=True,
                choice={})

    def test_look_gate_tokens_less_than_two_skips(self):
        self._set_gate_deck([("london", "синий")])
        res = self._apply_look(2)
        self.assertTrue(res["log"][0].skipped)
        self.assertIsNone(reactions.get_pending(self.game))
        self.assertEqual(self._locations(), ["london"])

    def test_look_gate_tokens_deferred_steps_get_choice_locations(self):
        self._set_gate_deck([
            ("london", "синий"), ("arkham", "красный")])
        res = self._apply_look(2, steps=[{
            "op": "gain", "target": "self", "clues": 1,
        }])
        self.assertTrue(res["log"][0].pending)
        pending = reactions.get_pending(self.game)
        out = reactions.resolve(
            self.game, self.players[0].id, pending.id, apply=True,
            choice={"gate_tokens_top": [1], "gate_tokens_bottom": [0]})
        # Отложенный шаг применён (сыщик получил улику)
        self.assertEqual(len(self.inv(0)["inventory"]["clues"]), 3)
        self.assertEqual(out.log[0].op, "gain")


class RevealGateTokensOpTests(GateRevealBase):
    def _apply_reveal(self, count: int = 1, shuffle: bool = False):
        effect = {"steps": [{
            "op": "reveal_gate_tokens", "count": count, "shuffle": shuffle,
        }]}
        return effects.apply_effect(
            self.game, effect, {"player_id": self.players[0].id})

    def test_reveal_op_marks_top_token_face_up(self):
        self._set_gate_deck([
            ("london", "синий"), ("arkham", "красный"),
            ("amazon", "зелёный")])
        res = self._apply_reveal(1)
        entry = res["log"][0]
        self.assertEqual(entry.op, "reveal_gate_tokens")
        self.assertFalse(entry.shuffled)
        self.assertIsNone(entry.skipped)
        self.assertEqual(
            [t.location_id for t in entry.tokens], ["london"])
        cards = self._gate_cards()
        self.assertEqual(
            [bool(c.get("face_up")) for c in cards], [True, False, False])

    def test_reveal_op_reveals_several_tokens(self):
        self._set_gate_deck([
            ("london", "синий"), ("arkham", "красный"),
            ("amazon", "зелёный")])
        res = self._apply_reveal(3)
        self.assertEqual(
            [t.location_id for t in res["log"][0].tokens],
            ["london", "arkham", "amazon"])
        self.assertTrue(all(c.get("face_up") for c in self._gate_cards()))

    def test_reveal_op_shuffle_resets_previous_face_up(self):
        self._set_gate_deck([
            ("london", "синий"), ("arkham", "красный"),
            ("amazon", "зелёный")])
        self._apply_reveal(1)
        res = self._apply_reveal(1, shuffle=True)
        entry = res["log"][0]
        self.assertTrue(entry.shuffled)
        self.assertEqual(len(entry.tokens), 1)
        cards = self._gate_cards()
        # После перемешивания лицом вверх лежит ровно один жетон
        self.assertEqual(
            sum(1 for c in cards if c.get("face_up")), 1)
        self.assertTrue(cards[0].get("face_up"))

    def test_reveal_op_empty_stack_skips(self):
        self._set_gate_deck([])
        res = self._apply_reveal(1)
        entry = res["log"][0]
        self.assertTrue(entry.skipped)
        self.assertEqual(entry.tokens, [])
        self.assertEqual(self._gate_cards(), [])


class DreamlandsMarkupTests(GateRevealBase):
    """Разметка карт Мира грёз (`data/effects/dl.json`): 328, 3158, 3161.

    - 328 «Предсказание будущего» — актив-услуга: `on_acquire`,
      `look_gate_tokens` (3 жетона) + `discard_self`;
    - 3158 «Предвестие катастрофы» — карта Мифа: `on_mythos`,
      `reveal_gate_tokens` (перемешать стопку + перевернуть верхний);
    - 3161 «Миг просветления» — карта Мифа: `on_mythos`,
      `reveal_gate_tokens` (3 верхних жетона).
    """

    EXT_IDS = (328, 3158, 3161)

    def _load_effect(self, ext_id: int):
        import io as _io
        import json as _json

        data = _json.load(
            _io.open("data/effects/dl.json", encoding="utf-8"))
        return data[str(ext_id)]

    def _apply_card(self, ext_id: int, name: str, card_type: str,
                    trigger_name: str):
        from apps.game.engine import effect_hooks
        from apps.game.engine.effects import EffectContext
        from apps.game.engine.triggers import EffectTrigger
        from apps.game.models import Card

        card = Card.objects.create(
            external_id=ext_id, name=name, card_type=card_type, cost=1,
            data={"meta": {"Признак": "Событие"}, "symbols": []},
            effect=self._load_effect(ext_id),
        )
        return effect_hooks.apply_card_effect(
            self.game, card, player_id=self.players[0].id,
            trigger=getattr(EffectTrigger, trigger_name), side=0,
            ctx=EffectContext(location="arkham"),
        )

    def test_markup_valid(self):
        for ext_id in self.EXT_IDS:
            self.assertEqual(
                effects.validate_effect(self._load_effect(ext_id)), [],
                ext_id)

    def test_328_acquire_looks_three_tokens_and_discards_self(self):
        self._set_gate_deck([
            ("london", "синий"), ("arkham", "красный"),
            ("amazon", "зелёный"), ("moon", "жёлтый")])
        res = self._apply_card(
            328, "Предсказание будущего", "Актив", "ON_ACQUIRE")
        ops = [entry.op for entry in res.log]
        self.assertIn("look_gate_tokens", ops)
        self.assertIn("discard_self", ops)
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "gate_tokens")
        self.assertEqual(pending.options, ["0", "1", "2"])

    def test_3161_reveals_three_top_tokens(self):
        self._set_gate_deck([
            ("london", "синий"), ("arkham", "красный"),
            ("amazon", "зелёный"), ("moon", "жёлтый")])
        res = self._apply_card(
            3161, "Миг просветления", "Карта Мифа", "ON_MYTHOS")
        entry = res.log[0]
        self.assertEqual(entry.op, "reveal_gate_tokens")
        self.assertFalse(entry.shuffled)
        self.assertEqual(
            [t.location_id for t in entry.tokens],
            ["london", "arkham", "amazon"])
        cards = self._gate_cards()
        self.assertEqual(
            [bool(c.get("face_up")) for c in cards],
            [True, True, True, False])

    def test_3158_shuffles_stack_and_reveals_top_token(self):
        self._set_gate_deck([
            ("london", "синий"), ("arkham", "красный"),
            ("amazon", "зелёный")])
        res = self._apply_card(
            3158, "Предвестие катастрофы", "Карта Мифа", "ON_MYTHOS")
        entry = res.log[0]
        self.assertEqual(entry.op, "reveal_gate_tokens")
        self.assertTrue(entry.shuffled)
        self.assertEqual(len(entry.tokens), 1)
        cards = self._gate_cards()
        # Стопка перемешана (все жетоны на месте), лицом вверх — только верхний
        self.assertEqual(
            sorted(c["location_id"] for c in cards),
            ["amazon", "arkham", "london"])
        self.assertEqual(
            [bool(c.get("face_up")) for c in cards], [True, False, False])
