"""Тесты реактивных триггеров (on_event) в бою — pending reaction."""

from __future__ import annotations

from django.test import TestCase
from pydantic import ValidationError

from apps.game.engine import combat, reactions
from apps.game.models import Card, Game
from apps.game.engine.results import (
    CombatResumeResult,
    EffectLossResult,
    ReactionResolveResult,
)
from apps.game.engine.state_models import OptionalCost, PendingChoice
from apps.game.tests.test_helpers import make_condition_cards, condition_deck
from apps.users.models import User


class ReactionTestBase(TestCase):
    def setUp(self):
        self.host = User.objects.create_user(email="r@test.ru", password="x")
        self.game = Game.objects.create(code="REACT1", host=self.host, max_players=4)
        self.game.state = {
            "investigators": {"1": self._inv("arkham")},
            "monsters": [],
            "clues_on_board": [],
            "doom": 15,
            "turn": {"phase": "action", "active_player_id": 1,
                     "actions_done": [], "passed": []},
        }
        self.game.save(update_fields=["state"])
        # Карты состояний + колода (состояния — это карты с card_id)
        self.cond_cards = make_condition_cards()
        self.game.state["condition_deck"] = condition_deck(self.cond_cards)
        self.game.save(update_fields=["state"])

    def _inv(self, location):
        return {
            "card_id": None, "name": "Test", "location_id": location,
            "health": 3, "max_health": 5, "sanity": 3, "max_sanity": 5,
            "skills": {"Знания": 2, "Общение": 3, "Внимание": 2, "Сила": 2, "Воля": 2},
            "skill_modifiers": {"Знания": 0, "Общение": 0, "Внимание": 0, "Сила": 0, "Воля": 0},
            "inventory": {"assets": [], "spells": [], "artifacts": [],
                          "conditions": [], "tickets": [], "clues": [{"location_id": ""}]*2,
                          "focus": []},
            "defeated": False, "delayed": False, "local_actions_used": [],
        }

    def inv(self, pid=1):
        return self.game.state["investigators"][str(pid)]

    def _no_clues(self):
        """Убирает улики: иначе проверка встанет на выбор переброса."""
        self.inv()["inventory"]["clues"] = []
        self.game.save(update_fields=["state"])

    def _add_monster(self, token_id, location, horror=None, damage=None, toughness=5):
        self.game.state["monsters"].append({
            "token_id": token_id, "name": "Гуль", "location_id": location,
            "toughness": toughness, "current_health": 0,
            "horror": horror, "damage": damage, "epic": False, "abilities": [],
        })
        self.game.save(update_fields=["state"])

    def _reaction_card(self, ext_id, event, steps, optional=True, targets=None):
        effect = {"trigger": "on_event", "event": event,
                  "optional": optional, "steps": steps}
        if targets is not None:
            effect["targets"] = targets
        return Card.objects.create(
            external_id=ext_id, name=f"Реакция {ext_id}", card_type="Актив",
            effect=effect,
        )

    class FixedRng:
        def __init__(self, value=6):
            self.value = value

        def randint(self, a, b):
            return self.value


class FindReactionsTests(ReactionTestBase):
    def test_find_by_event(self):
        card = self._reaction_card(8001, "health_lost", [
            {"op": "prevent_loss", "amount": 99}])
        self.inv()["inventory"]["assets"].append(
            {"card_id": card.id, "name": card.name, "side": 0})
        found = reactions.find_reactions(self.game, 1, "health_lost")
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0].card_id, card.id)

    def test_find_other_event_not_matched(self):
        card = self._reaction_card(8002, "sanity_lost", [
            {"op": "prevent_loss", "amount": 99}])
        self.inv()["inventory"]["assets"].append(
            {"card_id": card.id, "name": card.name, "side": 0})
        found = reactions.find_reactions(self.game, 1, "health_lost")
        self.assertEqual(found, [])


class CombatPauseTests(ReactionTestBase):
    def test_combat_pauses_on_health_loss_with_reaction(self):
        self._no_clues()
        # Монстр с ущербом 2, Сила=2 → 2 кубика, rng=1 (провал) → потеря 2
        self._add_monster(7, "arkham",
                          damage={"skill": "Сила", "modifier": 0, "amount": 2})
        card = self._reaction_card(8010, "health_lost", [
            {"op": "prevent_loss", "amount": 99}])
        self.inv()["inventory"]["assets"].append(
            {"card_id": card.id, "name": card.name, "side": 0})

        res = combat.fight_monster(self.game, 1, 7, rng=self.FixedRng(1))
        # Бой приостановлен, потеря НЕ применена
        self.assertIsNotNone(res.pending_reaction)
        self.assertEqual(self.inv()["health"], 3)
        pending = reactions.get_pending(self.game)
        self.assertIsNotNone(pending)
        self.assertEqual(pending.event, "health_lost")
        self.assertEqual(pending.amount, 2)

    def test_combat_no_pause_without_reaction(self):
        self._no_clues()
        self._add_monster(7, "arkham",
                          damage={"skill": "Сила", "modifier": 0, "amount": 2})
        res = combat.fight_monster(self.game, 1, 7, rng=self.FixedRng(1))
        self.assertIsNone(res.pending_reaction)
        self.assertEqual(self.inv()["health"], 1)  # 3 - 2
        self.assertIsNone(reactions.get_pending(self.game))


class ResolveReactionTests(ReactionTestBase):
    def _setup_paused_combat(self):
        self._no_clues()
        self._add_monster(7, "arkham",
                          damage={"skill": "Сила", "modifier": 0, "amount": 2})
        card = self._reaction_card(8020, "health_lost", [
            {"op": "check", "skill": "Знания",
             "then": [{"op": "prevent_loss", "amount": 99}]}])
        self.inv()["inventory"]["assets"].append(
            {"card_id": card.id, "name": card.name, "side": 0})
        combat.fight_monster(self.game, 1, 7, rng=self.FixedRng(1))
        return reactions.get_pending(self.game)

    def test_resolve_apply_prevents_loss(self):
        pending = self._setup_paused_combat()
        # Знания=2, rng=6 → успех → prevent_loss 99 → потеря 0
        res = reactions.resolve(
            self.game, 1, pending.id, apply=True, rng=self.FixedRng(6))
        self.assertIsInstance(res, ReactionResolveResult)
        self.assertTrue(res.applied)
        self.assertEqual(res.prevented, 99)
        self.assertEqual(res.remaining, 0)
        self.assertIsNone(reactions.get_pending(self.game))

    def test_resolve_skip_keeps_loss(self):
        pending = self._setup_paused_combat()
        res = reactions.resolve(self.game, 1, pending.id, apply=False)
        self.assertFalse(res.applied)
        self.assertEqual(res.prevented, 0)
        self.assertEqual(res.remaining, 2)

    def test_resolve_wrong_player_raises(self):
        pending = self._setup_paused_combat()
        with self.assertRaises(reactions.ReactionError):
            reactions.resolve(self.game, 999, pending.id, apply=True)

    def test_resolve_wrong_id_raises(self):
        self._setup_paused_combat()
        with self.assertRaises(reactions.ReactionError):
            reactions.resolve(self.game, 1, "bad-id", apply=True)


class ResumeCombatTests(ReactionTestBase):
    def test_resume_applies_remaining_loss(self):
        self._no_clues()
        self._add_monster(7, "arkham",
                          damage={"skill": "Сила", "modifier": 0, "amount": 2})
        card = self._reaction_card(8030, "health_lost", [
            {"op": "prevent_loss", "amount": 1}])
        self.inv()["inventory"]["assets"].append(
            {"card_id": card.id, "name": card.name, "side": 0})
        combat.fight_monster(self.game, 1, 7, rng=self.FixedRng(1))
        pending = reactions.get_pending(self.game)
        res = reactions.resolve(self.game, 1, pending.id, apply=True)
        # Защита 1 из 2 → остаток 1
        self.assertEqual(res.remaining, 1)
        resume = combat.resume_after_reaction(
            self.game, 1, remaining_loss=res.remaining,
            resume=res.pending.resume)
        self.assertEqual(self.inv()["health"], 2)  # 3 - 1
        self.assertTrue(resume.resumed)
        self.assertIsInstance(resume, CombatResumeResult)

    def test_resume_defeats_investigator(self):
        self._no_clues()
        self.inv()["health"] = 1
        self._add_monster(7, "arkham",
                          damage={"skill": "Сила", "modifier": 0, "amount": 2})
        card = self._reaction_card(8031, "health_lost", [
            {"op": "prevent_loss", "amount": 0}])
        self.inv()["inventory"]["assets"].append(
            {"card_id": card.id, "name": card.name, "side": 0})
        combat.fight_monster(self.game, 1, 7, rng=self.FixedRng(1))
        pending = reactions.get_pending(self.game)
        res = reactions.resolve(self.game, 1, pending.id, apply=True)
        resume = combat.resume_after_reaction(
            self.game, 1, remaining_loss=res.remaining,
            resume=res.pending.resume)
        self.assertTrue(resume.investigator_defeated)
        self.assertTrue(self.inv()["defeated"])


class EffectLossReactionTests(ReactionTestBase):
    """Реакции вне боя: потеря здоровья/рассудка через effects._op_lose."""

    def _add_investigator(self, pid, location="arkham"):
        self.game.state["investigators"][str(pid)] = self._inv(location)
        self.game.save(update_fields=["state"])

    def _apply_lose(self, steps, player_id=1):
        from apps.game.engine import effects, reactions

        guard = reactions.make_loss_guard(self.game)
        eff = {"steps": steps}
        return effects.apply_effect(
            self.game, eff, {"player_id": player_id, "loss_guard": guard})

    def test_no_reaction_applies_loss_immediately(self):
        res = self._apply_lose([{"op": "lose", "target": "self", "sanity": 2}])
        self.assertEqual(self.inv()["sanity"], 1)  # 3 - 2
        self.assertIsNone(reactions.get_pending(self.game))
        self.assertEqual(res["log"][0].deferred, [])

    def test_reaction_own_card_pauses_loss(self):
        card = self._reaction_card(8100, "sanity_lost", [
            {"op": "prevent_loss", "amount": 99}])
        self.inv()["inventory"]["assets"].append(
            {"card_id": card.id, "name": card.name, "side": 0})
        res = self._apply_lose([{"op": "lose", "target": "self", "sanity": 2}])
        # Потеря отложена — рассудок не изменился
        self.assertEqual(self.inv()["sanity"], 3)
        self.assertEqual(res["log"][0].deferred, ["sanity"])
        pending = reactions.get_pending(self.game)
        self.assertIsNotNone(pending)
        self.assertEqual(pending.event, "sanity_lost")
        self.assertEqual(pending.amount, 2)
        self.assertEqual(pending.target_player_id, 1)
        self.assertEqual(pending.player_id, 1)

    def test_reaction_other_player_any_targets(self):
        # Реакция у игрока 2, targets=any → защищает игрока 1
        self._add_investigator(2)
        card = self._reaction_card(8101, "health_lost", [
            {"op": "prevent_loss", "amount": 99}], targets="any")
        self.inv(2)["inventory"]["assets"].append(
            {"card_id": card.id, "name": card.name, "side": 0})
        self._apply_lose([{"op": "lose", "target": "self", "health": 2}])
        self.assertEqual(self.inv(1)["health"], 3)  # не изменилось
        pending = reactions.get_pending(self.game)
        self.assertIsNotNone(pending)
        self.assertEqual(pending.player_id, 2)          # отвечает владелец
        self.assertEqual(pending.target_player_id, 1)   # цель — жертва

    def test_reaction_other_player_self_targets_not_applied(self):
        # Реакция у игрока 2 с targets=self → НЕ защищает игрока 1
        self._add_investigator(2)
        card = self._reaction_card(8102, "health_lost", [
            {"op": "prevent_loss", "amount": 99}], targets="self")
        self.inv(2)["inventory"]["assets"].append(
            {"card_id": card.id, "name": card.name, "side": 0})
        self._apply_lose([{"op": "lose", "target": "self", "health": 2}])
        self.assertEqual(self.inv(1)["health"], 1)  # 3 - 2, потеря применена
        self.assertIsNone(reactions.get_pending(self.game))

    def test_reaction_own_card_other_targets_not_applied(self):
        # Реакция у игрока 1 с targets=other → НЕ защищает себя
        card = self._reaction_card(8103, "health_lost", [
            {"op": "prevent_loss", "amount": 99}], targets="other")
        self.inv()["inventory"]["assets"].append(
            {"card_id": card.id, "name": card.name, "side": 0})
        self._apply_lose([{"op": "lose", "target": "self", "health": 2}])
        self.assertEqual(self.inv()["health"], 1)
        self.assertIsNone(reactions.get_pending(self.game))

    def test_order_preserved_after_deferred_loss(self):
        # Потеря отложена, но следующий шаг (получить улику) выполнен
        card = self._reaction_card(8104, "sanity_lost", [
            {"op": "prevent_loss", "amount": 99}])
        self.inv()["inventory"]["assets"].append(
            {"card_id": card.id, "name": card.name, "side": 0})
        self._apply_lose([
            {"op": "lose", "target": "self", "sanity": 2},
            {"op": "gain", "target": "self", "clues": 1},
        ])
        self.assertEqual(self.inv()["sanity"], 3)          # отложено
        self.assertEqual(len(self.inv()["inventory"]["clues"]), 3)  # 2 + 1

    def test_two_losses_queue_two_reactions(self):
        # Две потери в одном эффекте — обе реакции встают в очередь
        card = self._reaction_card(8110, "health_lost", [
            {"op": "prevent_loss", "amount": 1}])
        self.inv()["inventory"]["assets"].append(
            {"card_id": card.id, "name": card.name, "side": 0})
        self._apply_lose([
            {"op": "lose", "target": "self", "health": 1},
            {"op": "lose", "target": "self", "health": 1},
        ])
        self.assertEqual(self.inv()["health"], 3)  # обе потери отложены
        self.assertEqual(len(reactions.get_pending_queue(self.game)), 2)

    def test_resolve_and_resume_applies_remaining(self):
        from apps.game.engine import reactions

        card = self._reaction_card(8105, "sanity_lost", [
            {"op": "prevent_loss", "amount": 1}])
        self.inv()["inventory"]["assets"].append(
            {"card_id": card.id, "name": card.name, "side": 0})
        self._apply_lose([{"op": "lose", "target": "self", "sanity": 2}])
        pending = reactions.get_pending(self.game)
        res = reactions.resolve(self.game, 1, pending.id, apply=True)
        self.assertEqual(res.prevented, 1)
        self.assertEqual(res.remaining, 1)
        # Применяем остаток через сервисную логику
        from apps.game.services import _resume_effect_loss
        out = _resume_effect_loss(self.game, res, res.pending.resume)
        self.assertIsInstance(out, EffectLossResult)
        self.assertEqual(out.remaining_loss, 1)
        self.assertEqual(self.inv()["sanity"], 2)  # 3 - 1


class OptionalChoiceTests(ReactionTestBase):
    """op=optional — необязательный шаг «можете …» через pending_choice."""

    def _run_optional(self, step, rng=None):
        from apps.game.engine import effects
        eff = {"steps": [step]}
        return effects.apply_effect(self.game, eff, {"player_id": 1, "rng": rng})

    def test_optional_sets_pending(self):
        res = self._run_optional({
            "op": "optional", "cost": {"clues": 1},
            "steps": [{"op": "restore", "target": "self", "sanity": 1}],
        })
        self.assertTrue(res["log"][0].pending)
        pending = reactions.get_pending(self.game)
        self.assertIsNotNone(pending)
        self.assertIsInstance(pending.cost, OptionalCost)
        self.assertEqual(pending.kind, "optional")
        self.assertEqual(pending.player_id, 1)

    def test_optional_apply_pays_cost_and_runs(self):
        self._run_optional({
            "op": "optional", "cost": {"clues": 1},
            "steps": [{"op": "restore", "target": "self", "sanity": 1}],
        })
        pending = reactions.get_pending(self.game)
        res = reactions.resolve(self.game, 1, pending.id, apply=True)
        self.assertTrue(res.applied)
        self.assertTrue(res.paid)
        self.assertEqual(len(self.inv()["inventory"]["clues"]), 1)  # 2 - 1
        self.assertEqual(self.inv()["sanity"], 4)              # 3 + 1
        self.assertIsNone(reactions.get_pending(self.game))

    def test_optional_decline_no_effect(self):
        self._run_optional({
            "op": "optional", "cost": {"clues": 1},
            "steps": [{"op": "restore", "target": "self", "sanity": 1}],
        })
        pending = reactions.get_pending(self.game)
        res = reactions.resolve(self.game, 1, pending.id, apply=False)
        self.assertFalse(res.applied)
        self.assertEqual(len(self.inv()["inventory"]["clues"]), 2)  # не списано
        self.assertEqual(self.inv()["sanity"], 3)              # не применено

    def test_optional_insufficient_cost_skipped(self):
        # Цена 5 улик, а есть 2 — шаг не предлагается (pending не ставится)
        res = self._run_optional({
            "op": "optional", "cost": {"clues": 5},
            "steps": [{"op": "restore", "target": "self", "sanity": 1}],
        })
        self.assertFalse(res["log"][0].pending)
        self.assertIsNone(reactions.get_pending(self.game))

    def test_optional_no_cost(self):
        # «Можете взять состояние …» — без цены
        self._run_optional({
            "op": "optional",
            "steps": [{"op": "gain_condition", "target": "self", "code": "dark_pact"}],
        })
        pending = reactions.get_pending(self.game)
        reactions.resolve(self.game, 1, pending.id, apply=True)
        self.assertIn("Тёмная сделка", [c["name"] for c in self.inv()["inventory"]["conditions"]])

    def test_optional_only_owner_can_resolve(self):
        self._run_optional({
            "op": "optional", "cost": {"clues": 1},
            "steps": [{"op": "restore", "target": "self", "sanity": 1}],
        })
        pending = reactions.get_pending(self.game)
        with self.assertRaises(reactions.ReactionError):
            reactions.resolve(self.game, 2, pending.id, apply=True)

    def test_optional_queued_after_existing_pending(self):
        # Первый optional ставит pending; второй встаёт в очередь
        self._run_optional({
            "op": "optional", "cost": {"clues": 1},
            "steps": [{"op": "restore", "target": "self", "sanity": 1}],
        })
        first = reactions.get_pending(self.game)
        res = self._run_optional({
            "op": "optional", "cost": {"clues": 1},
            "steps": [{"op": "restore", "target": "self", "sanity": 1}],
        })
        self.assertTrue(res["log"][0].pending)
        queue = reactions.get_pending_queue(self.game)
        self.assertEqual([p.id for p in queue],
                         [first.id, res["log"][0].pending_id])

    def test_optional_queue_sequential_resolution(self):
        self._run_optional({
            "op": "optional", "cost": {"clues": 1},
            "steps": [{"op": "restore", "target": "self", "sanity": 1}],
        })
        second_res = self._run_optional({
            "op": "optional", "cost": {"clues": 1},
            "steps": [{"op": "restore", "target": "self", "sanity": 1}],
        })
        queue = reactions.get_pending_queue(self.game)
        self.assertEqual(len(queue), 2)
        first_id = queue[0].id
        second_id = second_res["log"][0].pending_id
        self.assertEqual(queue[1].id, second_id)
        # Не-голова очереди не разрешается, пока не отвечен первый
        with self.assertRaises(reactions.ReactionError):
            reactions.resolve(self.game, 1, second_id, apply=True)
        reactions.resolve(self.game, 1, first_id, apply=True)
        self.assertEqual(self.inv()["sanity"], 4)
        self.assertEqual(reactions.get_pending(self.game).id, second_id)
        reactions.resolve(self.game, 1, second_id, apply=True)
        self.assertIsNone(reactions.get_pending(self.game))
        self.assertEqual(self.inv()["sanity"], 5)

    def _add_spell(self, ext_id=7001, name="Туманы"):
        card = Card.objects.create(
            external_id=ext_id, name=name, card_type="Заклинание", effect={})
        self.inv()["inventory"]["spells"].append(
            {"card_id": card.id, "name": name, "side": 0})
        self.game.save(update_fields=["state"])
        return card

    def test_optional_item_cost_paid(self):
        spell = self._add_spell()
        self._run_optional({
            "op": "optional", "cost": {"item_type": "spell"},
            "steps": [{"op": "gain", "target": "self", "clues": 1}],
        })
        pending = reactions.get_pending(self.game)
        res = reactions.resolve(
            self.game, 1, pending.id, apply=True,
            choice={"card_id": spell.id})
        self.assertTrue(res.paid)
        self.assertEqual(self.inv()["inventory"]["spells"], [])
        self.assertEqual(len(self.inv()["inventory"]["clues"]), 3)

    def test_optional_decline_runs_else(self):
        self._run_optional({
            "op": "optional",
            "steps": [],
            "else": [{"op": "lose", "target": "self", "sanity": 1}],
        })
        pending = reactions.get_pending(self.game)
        reactions.resolve(self.game, 1, pending.id, apply=False)
        self.assertEqual(self.inv()["sanity"], 2)

    def test_optional_unaffordable_runs_else(self):
        # Нет заклинаний для цены → ветка «иначе» применяется сразу
        res = self._run_optional({
            "op": "optional", "cost": {"item_type": "spell"},
            "steps": [{"op": "gain", "target": "self", "clues": 1}],
            "else": [{"op": "lose", "target": "self", "sanity": 1}],
        })
        self.assertFalse(res["log"][0].pending)
        self.assertIsNone(reactions.get_pending(self.game))
        self.assertEqual(self.inv()["sanity"], 2)
        self.assertEqual(len(self.inv()["inventory"]["clues"]), 2)


class PendingChoiceModelTests(ReactionTestBase):
    """pending_choice — модель PendingChoice, не dict."""

    def test_store_and_read_as_model(self):
        """build_optional_pending пишет dict в очередь, get_pending — модель."""
        pending = reactions.build_optional_pending(
            self.game,
            player_id=1,
            steps=[{"op": "gain", "target": "self", "clues": 1}],
            cost={"clues": 1},
            prompt="Взять улику?",
        )
        self.assertIsInstance(pending, PendingChoice)
        stored = self.game.state["pending_choices"][0]
        self.assertIsInstance(stored, dict)  # в state — JSON, не модель
        self.assertEqual(stored["kind"], "optional")

        loaded = reactions.get_pending(self.game)
        self.assertIsInstance(loaded, PendingChoice)
        self.assertEqual(loaded.id, pending.id)
        self.assertEqual(loaded.cost.clues, 1)
        self.assertIsNone(loaded.cost.focus)
        self.assertEqual(loaded.steps, [{"op": "gain", "target": "self",
                                         "clues": 1}])
        self.assertEqual(loaded.prompt, "Взять улику?")

    def test_adopt_combat_pending_moves_to_front_and_copies(self):
        resolved = reactions.build_combat_pending(
            self.game, player_id=1, monster_token_id=7, location="arkham",
            victory_steps=[{"op": "restore", "sanity": 1}],
            otherwise_steps=[{"op": "lose", "health": 1}])
        reactions.remove_pending(self.game, resolved.id)
        extra = reactions.build_optional_pending(
            self.game, player_id=1, steps=[], prompt="после боя")
        new = reactions.build_optional_pending(
            self.game, player_id=1, steps=[], prompt="выбор способности")
        adopted = reactions.adopt_combat_pending(
            self.game, resolved, new.id)
        self.assertIsNotNone(adopted)
        self.assertEqual(reactions.get_pending(self.game).id, new.id)
        self.assertEqual(adopted.victory_steps, resolved.victory_steps)
        self.assertEqual(adopted.otherwise_steps, resolved.otherwise_steps)
        self.assertEqual(adopted.location, "arkham")
        self.assertEqual(adopted.monster_token_id, 7)
        queue = reactions.get_pending_queue(self.game)
        self.assertEqual([p.id for p in queue], [new.id, extra.id])

    def test_reaction_option_model(self):
        """find_reactions возвращает ReactionOption (не dict)."""
        card = self._reaction_card(8040, "health_lost", [
            {"op": "prevent_loss", "amount": 1}])
        self.inv()["inventory"]["assets"].append(
            {"card_id": card.id, "name": card.name, "side": 0})
        found = reactions.find_reactions(self.game, 1, "health_lost")
        self.assertEqual(len(found), 1)
        self.assertIsInstance(found[0], reactions.ReactionOption)
        self.assertEqual(found[0].card_id, card.id)
        self.assertEqual(found[0].owner_id, 1)
        self.assertTrue(found[0].optional)

    def test_invalid_kind_rejected(self):
        """kind ограничен Literal — опечатка ловится валидацией."""
        with self.assertRaises(ValidationError):
            PendingChoice(id="x", kind="unknown", player_id=1)


class LocationChoiceTests(ReactionTestBase):
    """pending kind="location": выбор локации и применение шагов."""

    def _pending(self, steps):
        return reactions.build_location_pending(
            self.game, player_id=1, options=["arkham", "london"],
            steps=steps, prompt="Куда?")

    def test_resolve_moves_to_chosen_location(self):
        pending = self._pending([
            {"op": "move", "target": "self",
             "to_location": "$choice.location"},
        ])
        res = reactions.resolve(
            self.game, 1, pending.id, apply=True, location="london")
        self.assertTrue(res.applied)
        self.assertEqual(self.inv()["location_id"], "london")
        self.assertIsNone(reactions.get_pending(self.game))

    def test_invalid_location_rejected(self):
        pending = self._pending([])
        with self.assertRaises(reactions.ReactionError):
            reactions.resolve(
                self.game, 1, pending.id, apply=True, location="paris")
        self.assertIsNotNone(reactions.get_pending(self.game))

    def test_missing_location_rejected(self):
        pending = self._pending([])
        with self.assertRaises(reactions.ReactionError):
            reactions.resolve(self.game, 1, pending.id, apply=True)

    def test_only_owner_can_choose(self):
        pending = self._pending([])
        with self.assertRaises(reactions.ReactionError):
            reactions.resolve(
                self.game, 2, pending.id, apply=True, location="london")
