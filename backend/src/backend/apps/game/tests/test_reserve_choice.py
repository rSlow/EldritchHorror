"""Тесты выбора карты из резерва (`pending kind="item"`).

Правило «Получение карты из резерва»: когда сыщику нужно взять карту
(в т.ч. определённого подтипа) из резерва, он берёт одну подходящую карту
**на свой выбор**. `gain_item` с `from_reserve`: несколько подходящих карт
в резерве → `pending kind="item"` (ответ `/reaction` с
`choice={"card_id": N}`); одна — берётся сразу; ни одной — сброс
(`from_discard`) или пропуск.
"""

from __future__ import annotations

from apps.game.engine import effects, reactions
from apps.game.engine.state_models import Choice
from apps.game.models import Card
from apps.game.tests.test_actions import ActionsTestBase


class ReserveChoiceTests(ActionsTestBase):
    """Выбор карты из резерва при `gain_item` с `from_reserve`."""

    def _asset(self, ext_id, name, subtype="", cost=1) -> Card:
        return Card.objects.create(
            external_id=ext_id, name=name, card_type="Актив",
            subtype=subtype, cost=cost, data={"meta": {}}, effect={})

    def _set_sources(self, reserve=(), deck=(), discard=()) -> None:
        self.game.state["asset_reserve"] = list(reserve)
        self.game.state["asset_deck"] = {
            "cards": list(deck), "discard": list(discard)}
        self.game.save(update_fields=["state"])

    def _gain(self, **step):
        step.setdefault("op", "gain_item")
        step.setdefault("item_type", "asset")
        step.setdefault("from_reserve", True)
        return effects.apply_effect(
            self.game, {"steps": [step]},
            {"player_id": self.players[0].id})

    def _assets(self):
        return [a["name"] for a in self.inv(0)["inventory"]["assets"]]

    def test_multiple_candidates_sets_item_pending(self):
        a1 = self._asset(96001, "Друг 1", subtype="Союзник — Персонаж")
        a2 = self._asset(96002, "Друг 2", subtype="Союзник — Персонаж")
        other = self._asset(96003, "Револьвер", subtype="Вещь — Оружие")
        self._set_sources(reserve=[a1.id, other.id, a2.id])
        res = self._gain(subtype="Союзник")
        log = res["log"][0]
        self.assertTrue(log.pending)
        self.assertEqual(log.options, [a1.id, a2.id])
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "item")
        self.assertEqual(pending.player_id, self.players[0].id)
        self.assertEqual(pending.options, [str(a1.id), str(a2.id)])
        self.assertEqual(
            [choice.label for choice in pending.choices],
            ["Друг 1", "Друг 2"])
        self.assertEqual(self._assets(), [])

    def test_resolve_item_pending_gains_chosen_card(self):
        a1 = self._asset(96011, "Друг 1", subtype="Союзник — Персонаж")
        a2 = self._asset(96012, "Друг 2", subtype="Союзник — Персонаж")
        refill = self._asset(96013, "Новичок")
        self._set_sources(reserve=[a1.id, a2.id], deck=[refill.id])
        self._gain(subtype="Союзник")
        pending = reactions.get_pending(self.game)
        result = reactions.resolve(
            self.game, self.players[0].id, pending.id, True,
            choice=Choice(card_id=a2.id))
        self.assertTrue(result.applied)
        self.assertEqual(self._assets(), ["Друг 2"])
        reserve = self.game.state["asset_reserve"]
        self.assertIn(a1.id, reserve)
        self.assertNotIn(a2.id, reserve)
        self.assertIn(refill.id, reserve)  # резерв добран

    def test_resolve_item_pending_wrong_card_rejected(self):
        a1 = self._asset(96021, "Друг 1", subtype="Союзник — Персонаж")
        a2 = self._asset(96022, "Друг 2", subtype="Союзник — Персонаж")
        self._set_sources(reserve=[a1.id, a2.id])
        self._gain(subtype="Союзник")
        pending = reactions.get_pending(self.game)
        with self.assertRaises(reactions.ReactionError):
            reactions.resolve(
                self.game, self.players[0].id, pending.id, True,
                choice=Choice(card_id=999999))
        self.assertEqual(self._assets(), [])

    def test_single_candidate_taken_immediately(self):
        a1 = self._asset(96031, "Друг 1", subtype="Союзник — Персонаж")
        other = self._asset(96032, "Револьвер", subtype="Вещь — Оружие")
        self._set_sources(reserve=[a1.id, other.id])
        res = self._gain(subtype="Союзник")
        self.assertFalse(res["log"][0].pending)
        self.assertEqual(self._assets(), ["Друг 1"])
        self.assertIsNone(reactions.get_pending(self.game))

    def test_name_filter_limits_candidates(self):
        a1 = self._asset(96041, "Друг", subtype="Союзник — Персонаж")
        a2 = self._asset(96042, "Помощник", subtype="Союзник — Персонаж")
        self._set_sources(reserve=[a1.id, a2.id])
        self._gain(name="Помощник")
        self.assertEqual(self._assets(), ["Помощник"])
        self.assertIsNone(reactions.get_pending(self.game))

    def test_no_candidates_falls_back_to_discard(self):
        a1 = self._asset(96051, "Друг 1", subtype="Союзник — Персонаж")
        a2 = self._asset(96052, "Друг 2", subtype="Союзник — Персонаж")
        weapon = self._asset(96053, "Револьвер", subtype="Вещь — Оружие")
        self._set_sources(reserve=[weapon.id], discard=[a1.id, a2.id])
        res = self._gain(subtype="Союзник", from_discard=True)
        self.assertFalse(res["log"][0].pending)
        self.assertEqual(self._assets(), ["Друг 1"])
        self.assertIsNone(reactions.get_pending(self.game))

    def test_continuation_steps_wait_for_choice(self):
        a1 = self._asset(96061, "Друг 1", subtype="Союзник — Персонаж")
        a2 = self._asset(96062, "Друг 2", subtype="Союзник — Персонаж")
        self._set_sources(reserve=[a1.id, a2.id])
        res = effects.apply_effect(
            self.game,
            {"steps": [
                {"op": "gain_item", "item_type": "asset",
                 "from_reserve": True, "subtype": "Союзник"},
                {"op": "gain", "target": "self", "clues": 1},
            ]},
            {"player_id": self.players[0].id})
        self.assertTrue(res["log"][0].pending)
        # Продолжение цепочки отложено до ответа: улика ещё не получена
        self.assertEqual(len(self.inv(0)["inventory"]["clues"]), 2)
        pending = reactions.get_pending(self.game)
        reactions.resolve(
            self.game, self.players[0].id, pending.id, True,
            choice=Choice(card_id=a1.id))
        self.assertEqual(self._assets(), ["Друг 1"])
        self.assertEqual(len(self.inv(0)["inventory"]["clues"]), 3)
