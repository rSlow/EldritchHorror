"""Тесты системы тайн (mysteries.py, DSL, победа/поражение)."""

from __future__ import annotations

import random

from django.test import TestCase

from apps.game import services
from apps.game.engine import effects, mysteries, mythos, state
from apps.game.engine.state_models import Deck
from apps.game.models import Card, Expansion, Game, GameLog
from apps.users.models import User


class MysteriesRequiredTests(TestCase):
    """Число тайн для победы берётся из листа Древнего (не константа)."""

    _ext = 75000

    def make_ancient(self, abilities, name="Древний"):
        type(self)._ext += 1
        return Card.objects.create(
            external_id=type(self)._ext, name=name,
            card_type="Лист Древнего",
            data={"ancient": {"abilities": abilities}}, effect={})

    def test_default_three_without_phrase(self):
        ancient = self.make_ancient(["Какая-то способность."])
        self.assertEqual(mysteries.mysteries_required(ancient), 3)

    def test_none_ancient_default(self):
        self.assertEqual(mysteries.mysteries_required(None), 3)

    def test_four_mysteries_ancient(self):
        ancient = self.make_ancient(
            ["Если разгаданы 4 тайны, сыщики побеждают."],
            name="Возрождение Старцев")
        self.assertEqual(mysteries.mysteries_required(ancient), 4)

    def test_two_mysteries_ancient(self):
        ancient = self.make_ancient(
            ["Если разгаданы 2 тайны, сыщики побеждают."],
            name="Ньярлатхотеп")
        self.assertEqual(mysteries.mysteries_required(ancient), 2)

    def test_awakening_phrase_not_treated_as_victory(self):
        ancient = self.make_ancient([
            "Если в конце фазы Мифа разгаданы 2 тайны или на красном "
            "делении круга знамений 3 жетона Древних, переверните лист.",
            "Если разгаданы 3 тайны, сыщики побеждают.",
        ])
        self.assertEqual(mysteries.mysteries_required(ancient), 3)

    def test_sizigiya_without_victory_phrase_defaults_to_three(self):
        ancient = self.make_ancient([
            "Если в конце фазы Мифа разгаданы 2 тайны или на красном "
            "делении круга знамений 3 жетона Древних, переверните лист.",
        ], name="Сизигия")
        self.assertEqual(mysteries.mysteries_required(ancient), 3)


class MysteryTestBase(TestCase):
    """Общая база: партия, дополнение core, пустые тайны в state."""

    _ext = 76000

    def setUp(self):
        self.host = User.objects.create_user(email="mys@test.ru", password="x")
        self.game = Game.objects.create(
            code="MYS001", host=self.host, max_players=4)
        self.core = Expansion.objects.create(code="core", name="Базовая игра")
        self.game.expansions.add(self.core)
        self.game.state = {
            "investigators": {},
            "mystery_deck": {"cards": [], "discard": []},
            "mysteries": {
                "required": 3, "solved": [], "current": None,
                "final_active": False,
            },
        }
        self.game.save(update_fields=["state"])

    def make_mystery(self, name="Тайна", *, ancient="", expansion=None,
                     target=None):
        type(self)._ext += 1
        effect = (
            {"mystery_target": target, "steps": []}
            if target is not None else {}
        )
        return Card.objects.create(
            external_id=type(self)._ext, name=name, card_type="Тайна",
            ancient=ancient, expansion=expansion or self.core,
            data={"meta": {"Древний": ancient}}, effect=effect)

    def make_ancient(self, name, abilities=None):
        type(self)._ext += 1
        return Card.objects.create(
            external_id=type(self)._ext, name=name,
            card_type="Лист Древнего",
            data={"ancient": {"abilities": abilities or []}}, effect={})

    def setup_mysteries(self, cards, *, required=3, target=None):
        """Карты в колоду тайн; первая становится текущей тайной."""
        ids = [c.id for c in cards]
        current = None
        if ids:
            first = ids.pop(0)
            if target is None:
                target = mysteries.mystery_target(cards[0])
            current = {
                "card_id": first, "name": cards[0].name,
                "progress": 0, "target": target, "is_final": False,
            }
        self.game.state["mystery_deck"] = {
            "cards": ids, "discard": []}
        self.game.state["mysteries"] = {
            "required": required, "solved": [], "current": current,
            "final_active": False,
        }
        self.game.save(update_fields=["state"])

    def load_state(self):
        return state.load_game_state(self.game)


class MysteryDeckTests(MysteryTestBase):
    def test_build_filters_by_ancient_and_expansions(self):
        ancient = self.make_ancient("Азатот")
        self.game.ancient = ancient
        self.game.save(update_fields=["ancient"])
        a = self.make_mystery("Тайна А", ancient="Азатот")
        self.make_mystery("Тайна Б", ancient="Ктулху")
        other = Expansion.objects.create(code="other", name="Другое")
        self.make_mystery("Тайна В", ancient="Азатот", expansion=other)
        deck = state.build_mystery_deck(self.game, rng=random.Random(1))
        self.assertEqual(deck.cards, [a.id])
        self.assertEqual(deck.discard, [])

    def test_init_mysteries_takes_first_card_and_required(self):
        ancient = self.make_ancient(
            "Возрождение Старцев",
            ["Если разгаданы 4 тайны, сыщики побеждают."])
        self.game.ancient = ancient
        self.game.save(update_fields=["ancient"])
        first = self.make_mystery("Первая")
        second = self.make_mystery("Вторая")
        deck = Deck(cards=[first.id, second.id])
        ms = mysteries.init_mysteries(self.game, deck, rng=random.Random(1))
        self.assertEqual(ms.required, 4)
        self.assertIsNotNone(ms.current)
        self.assertEqual(ms.current.card_id, first.id)
        self.assertEqual(ms.current.name, "Первая")
        self.assertFalse(ms.current.is_final)
        self.assertEqual(deck.cards, [second.id])


class AdvanceMysteryTests(MysteryTestBase):
    def test_progress_increments(self):
        m = self.make_mystery("Тайна")
        self.setup_mysteries([m])
        res = mysteries.advance_mystery(self.game, 2)
        self.assertEqual(res.progress, 2)
        self.assertFalse(res.solved)
        self.assertEqual(self.load_state().mysteries.current.progress, 2)

    def test_target_solves_mystery_and_draws_next(self):
        m1 = self.make_mystery("Первая")
        m2 = self.make_mystery("Вторая")
        self.setup_mysteries([m1, m2], target=2)
        first = mysteries.advance_mystery(self.game, 1)
        self.assertFalse(first.solved)
        second = mysteries.advance_mystery(self.game, 1)
        self.assertTrue(second.solved)
        self.assertEqual(second.solved_count, 1)
        loaded = self.load_state()
        self.assertEqual(loaded.mysteries.solved[0].card_id, m1.id)
        self.assertEqual(loaded.mysteries.current.card_id, m2.id)
        self.assertEqual(loaded.mystery_deck.discard, [m1.id])

    def test_explicit_solve(self):
        m1 = self.make_mystery("Первая")
        m2 = self.make_mystery("Вторая")
        self.setup_mysteries([m1, m2])
        res = mysteries.advance_mystery(self.game, solve=True)
        self.assertTrue(res.solved)
        self.assertEqual(res.solved_count, 1)
        self.assertEqual(res.card_id, m1.id)

    def test_negative_amount_clamps_at_zero(self):
        m = self.make_mystery("Тайна")
        self.setup_mysteries([m])
        res = mysteries.advance_mystery(self.game, -5)
        self.assertEqual(res.progress, 0)

    def test_victory_at_three(self):
        cards = [self.make_mystery(f"Тайна {i}", target=1) for i in range(4)]
        self.setup_mysteries(cards, required=3)
        self.assertFalse(mysteries.advance_mystery(self.game, 1).victory)
        self.assertFalse(mysteries.advance_mystery(self.game, 1).victory)
        res = mysteries.advance_mystery(self.game, 1)
        self.assertTrue(res.victory)
        self.assertEqual(res.solved_count, 3)
        self.assertEqual(res.required, 3)
        loaded = self.load_state()
        self.assertEqual(loaded.outcome, "victory")
        self.assertIsNone(loaded.mysteries.current)

    def test_victory_at_four(self):
        cards = [self.make_mystery(f"Тайна {i}", target=1) for i in range(5)]
        self.setup_mysteries(cards, required=4)
        results = [
            mysteries.advance_mystery(self.game, 1) for _ in range(4)]
        self.assertEqual([r.victory for r in results],
                         [False, False, False, True])
        self.assertEqual(results[-1].required, 4)

    def test_victory_at_two(self):
        cards = [self.make_mystery(f"Тайна {i}", target=1) for i in range(3)]
        self.setup_mysteries(cards, required=2)
        self.assertFalse(mysteries.advance_mystery(self.game, 1).victory)
        self.assertTrue(mysteries.advance_mystery(self.game, 1).victory)

    def test_no_mystery_skipped(self):
        self.setup_mysteries([])
        res = mysteries.advance_mystery(self.game, 1)
        self.assertFalse(res.solved)
        self.assertEqual(res.skipped, "no_mystery")

    def test_after_game_over_skipped(self):
        m = self.make_mystery("Тайна")
        self.setup_mysteries([m])
        self.game.state["outcome"] = "victory"
        self.game.save(update_fields=["state"])
        res = mysteries.advance_mystery(self.game, 1)
        self.assertEqual(res.skipped, "game_over")


class MysteryDslTests(MysteryTestBase):
    def test_validate_advance_mystery_and_end_game(self):
        effect = {
            "trigger": "on_mythos",
            "steps": [
                {"op": "advance_mystery", "amount": 1},
                {"op": "if",
                 "condition": {"type": "mystery_at_least", "amount": 1},
                 "then": [{"op": "end_game", "result": "victory"}]},
            ],
        }
        self.assertEqual(effects.validate_effect(effect), [])

    def test_validate_end_game_bad_result(self):
        effect = {"trigger": "on_mythos",
                  "steps": [{"op": "end_game", "result": "draw"}]}
        self.assertTrue(effects.validate_effect(effect))

    def test_mystery_target_from_card_effect(self):
        card = self.make_mystery("Цель", target=4)
        self.assertEqual(mysteries.mystery_target(card), 4)
        self.assertEqual(effects.validate_effect(
            {"mystery_target": 4, "steps": []}), [])
        card.effect = {"front": {"mystery_target": 2}}
        self.assertEqual(mysteries.mystery_target(card), 2)
        card.effect = {}
        self.assertIsNone(mysteries.mystery_target(card))
        self.assertIsNone(mysteries.mystery_target(None))

    def test_apply_advance_mystery_op(self):
        m = self.make_mystery("Тайна")
        self.setup_mysteries([m], target=2)
        logs = effects.apply_steps(
            self.game, [{"op": "advance_mystery", "amount": 2}], {})
        self.assertEqual(logs[0].op, "advance_mystery")
        self.assertEqual(logs[0].progress, 2)
        self.assertTrue(logs[0].solved)
        self.assertEqual(logs[0].solved_count, 1)
        self.assertEqual(self.load_state().mysteries.solved[0].card_id, m.id)

    def test_apply_end_game_op(self):
        logs = effects.apply_steps(
            self.game,
            [{"op": "end_game", "result": "defeat", "reason": "Портал"}],
            {})
        self.assertEqual(logs[0].op, "end_game")
        self.assertEqual(self.load_state().outcome, "defeat")

    def test_conditions(self):
        m = self.make_mystery("Тайна")
        self.setup_mysteries([m], target=2)
        ctx = {}
        self.assertFalse(effects.evaluate_condition(
            self.game, {"type": "mystery_at_least", "amount": 1}, ctx))
        self.assertFalse(effects.evaluate_condition(
            self.game, {"type": "mystery_progress_at_least", "amount": 1},
            ctx))
        self.assertFalse(effects.evaluate_condition(
            self.game, {"type": "ancient_awakened"}, ctx))
        mysteries.advance_mystery(self.game, 1)
        self.assertTrue(effects.evaluate_condition(
            self.game, {"type": "mystery_progress_at_least", "amount": 1},
            ctx))
        mysteries.advance_mystery(self.game, 1)
        self.assertTrue(effects.evaluate_condition(
            self.game, {"type": "mystery_at_least", "amount": 1}, ctx))
        self.game.state["ancient_awakened"] = True
        self.game.save(update_fields=["state"])
        self.assertTrue(effects.evaluate_condition(
            self.game, {"type": "ancient_awakened"}, ctx))

    def test_if_branch_on_mystery_progress(self):
        m = self.make_mystery("Тайна")
        self.setup_mysteries([m], target=2)
        logs = effects.apply_steps(self.game, [{
            "op": "if",
            "condition": {"type": "mystery_progress_at_least", "amount": 1},
            "then": [{"op": "advance_mystery", "amount": 1}],
            "else": [{"op": "log", "message": "нет прогресса"}],
        }], {})
        self.assertEqual([entry.op for entry in logs], ["if"])
        self.assertEqual(
            self.load_state().mysteries.current.progress, 0)
        # С прогрессом ≥ 1 ветка then выполняется и разгадывает тайну
        mysteries.advance_mystery(self.game, 1)
        effects.apply_steps(self.game, [{
            "op": "if",
            "condition": {"type": "mystery_progress_at_least", "amount": 1},
            "then": [{"op": "advance_mystery", "amount": 1}],
        }], {})
        self.assertEqual(len(self.load_state().mysteries.solved), 1)


class AwakeningFinalMysteryTests(MysteryTestBase):
    def test_awakening_marks_final_mystery(self):
        m1 = self.make_mystery("Первая")
        m2 = self.make_mystery("Вторая")
        self.setup_mysteries([m1, m2])
        self.game.state["doom"] = 2
        self.game.save(update_fields=["state"])
        res = mythos.modify_doom(self.game, -2)
        self.assertTrue(res.awakened)
        loaded = self.load_state()
        self.assertTrue(loaded.mysteries.final_active)
        self.assertTrue(loaded.mysteries.current.is_final)

    def test_next_mystery_after_awakening_is_final(self):
        m1 = self.make_mystery("Первая", target=1)
        m2 = self.make_mystery("Вторая", target=1)
        self.setup_mysteries([m1, m2])
        self.game.state["doom"] = 1
        self.game.save(update_fields=["state"])
        mythos.modify_doom(self.game, -1)
        res = mysteries.advance_mystery(self.game, 1)
        self.assertTrue(res.solved)
        self.assertTrue(res.is_final)
        loaded = self.load_state()
        self.assertEqual(loaded.mysteries.current.card_id, m2.id)
        self.assertTrue(loaded.mysteries.current.is_final)


class MysteryPublicStateTests(MysteryTestBase):
    def test_mystery_deck_order_hidden(self):
        m1 = self.make_mystery("Первая")
        m2 = self.make_mystery("Вторая")
        m3 = self.make_mystery("Третья")
        self.setup_mysteries([m1, m2, m3])
        # Гасим первую тайну: следующая (m2) становится активной,
        # m3 остаётся в колоде, m1 — в сбросе и в списке разгаданных.
        mysteries.advance_mystery(self.game, solve=True)
        public = services.get_game_state(self.game)["state"]
        deck = public["mystery_deck"]
        self.assertNotIn("cards", deck)
        self.assertEqual(deck["remaining"], 1)
        self.assertEqual(deck["discard"], [m1.id])
        self.assertEqual(public["mysteries"]["current"]["card_id"], m2.id)
        self.assertEqual(len(public["mysteries"]["solved"]), 1)
        self.assertEqual(
            public["mysteries"]["solved"][0]["card_id"], m1.id)


class GameOutcomeTests(MysteryTestBase):
    def test_apply_outcome_finishes_game_victory(self):
        self.game.status = Game.Status.IN_PROGRESS
        self.game.state["outcome"] = "victory"
        self.game.save(update_fields=["status", "state"])
        res = services._apply_outcome(self.game)
        self.assertEqual(res, {"outcome": "victory"})
        self.game.refresh_from_db()
        self.assertEqual(self.game.status, Game.Status.FINISHED)
        self.assertIsNotNone(self.game.finished_at)
        self.assertTrue(GameLog.objects.filter(
            game=self.game, message="Сыщики победили!").exists())

    def test_apply_outcome_defeat_and_idempotent(self):
        self.game.status = Game.Status.IN_PROGRESS
        self.game.state["outcome"] = "defeat"
        self.game.save(update_fields=["status", "state"])
        services._apply_outcome(self.game)
        self.game.refresh_from_db()
        self.assertEqual(self.game.status, Game.Status.FINISHED)
        self.assertTrue(GameLog.objects.filter(
            game=self.game, message="Сыщики проиграли").exists())
        # Повторно ничего не делает (лог не дублируется)
        self.assertIsNone(services._apply_outcome(self.game))
        self.assertEqual(GameLog.objects.filter(
            game=self.game, message="Сыщики проиграли").count(), 1)

    def test_apply_outcome_does_nothing_without_outcome(self):
        self.game.status = Game.Status.IN_PROGRESS
        self.game.save(update_fields=["status"])
        self.assertIsNone(services._apply_outcome(self.game))
        self.game.refresh_from_db()
        self.assertEqual(self.game.status, Game.Status.IN_PROGRESS)



