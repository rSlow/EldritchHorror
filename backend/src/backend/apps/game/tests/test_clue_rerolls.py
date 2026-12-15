"""Тесты перебросов кубиков: строгий optional после броска.

Правило: перебросы (уликами и способностями имущества «можете
перебросить…») делаются ПОСЛЕ броска и только по выбору игрока.
`checks.perform_check` при промахе и доступных вариантах создаёт
`pending_choice(kind="check_reroll")` (см. `PendingCheck`/`CheckOffer`),
игрок отвечает `/reaction` (`apply`, `choice={"option": ...}`).

Чистый бросок d6 (`op=roll_die`) — НЕ проверка: перебросов нет.
`dice.roll_check` — движковый авто-помощник (для тестов/утилит).
"""

from __future__ import annotations

import io
import json
from unittest import mock

from django.test import SimpleTestCase
from pydantic import ValidationError

from apps.game import services
from apps.game.engine import (
    actions, checks, combat, dice, effect_hooks, effects, reactions,
)
from apps.game.engine.dice import CheckResult
from apps.game.engine.results import (
    CheckSummary,
    CombatCheckResult,
    DamageCheckResult,
    HorrorCheckResult,
)
from apps.game.models import Card, Game
from apps.game.tests.test_actions import ActionsTestBase
from apps.game.tests.test_combat import CombatTestBase
from apps.game.tests.test_effects import EffectsTestBase


class SeqRng:
    """rng, выдающий значения из заданной последовательности."""

    def __init__(self, values):
        self.values = list(values)

    def randint(self, a, b):
        if not self.values:
            raise AssertionError("Последовательность rng исчерпана")
        return self.values.pop(0)


class FixedRng:
    """rng, всегда выдающий одно значение."""

    def __init__(self, value):
        self.value = value

    def randint(self, a, b):
        return self.value


def _preset_from(summary):
    """CheckResult из CheckSummary (продолжение проверки)."""
    return CheckResult(
        skill=summary.skill, dice_count=summary.dice_count,
        rolls=list(summary.rolls), successes=summary.successes,
        clues_spent=summary.clues_spent,
    )


class DiceClueRerollTests(SimpleTestCase):
    """Авто-помощник `dice.roll_check` (перебросы применяются сразу)."""

    def test_no_clues_no_rerolls(self):
        res = dice.roll_check(2, rng=FixedRng(1))
        self.assertEqual(res.successes, 0)
        self.assertEqual(res.clues_spent, 0)
        self.assertEqual(res.rerolls_used, 0)

    def test_clue_rerolls_worst_die(self):
        res = dice.roll_check(
            2, clue_rerolls=1, rng=SeqRng([1, 5, 6]))
        self.assertEqual(res.rolls, [6, 5])
        self.assertEqual(res.successes, 2)
        self.assertEqual(res.clues_spent, 1)
        self.assertEqual(res.rerolls_used, 1)
        self.assertEqual(res.reroll_log, [(0, 1, 6)])

    def test_stops_when_all_successes(self):
        res = dice.roll_check(
            3, clue_rerolls=3, rng=SeqRng([1, 1, 5, 6, 6]))
        self.assertEqual(res.rolls, [6, 6, 5])
        self.assertEqual(res.successes, 3)
        self.assertEqual(res.clues_spent, 2)
        self.assertEqual(res.rerolls_used, 2)

    def test_dice_per_clue_two(self):
        res = dice.roll_check(
            3, clue_rerolls=2, dice_per_clue=2,
            rng=SeqRng([1, 1, 1, 6, 6, 6]))
        self.assertEqual(res.rolls, [6, 6, 6])
        self.assertEqual(res.clues_spent, 2)
        self.assertEqual(res.rerolls_used, 3)


class PerformCheckTests(ActionsTestBase):
    """`checks.perform_check`: строгий optional перебросов."""

    def _set_clue_deck(self, cards, discard=None):
        self.game.state["clue_deck"] = {
            "cards": [{"location_id": loc} for loc in cards],
            "discard": [{"location_id": loc} for loc in (discard or [])],
        }
        self.game.save(update_fields=["state"])

    def test_miss_with_clues_pauses_for_choice(self):
        outcome = checks.perform_check(
            self.game, self.players[0].id, "Воля",
            rng=SeqRng([1, 1]))
        self.assertIsNone(outcome.check)
        pending = outcome.pending
        self.assertIsNotNone(pending)
        self.assertEqual(pending.kind, "check_reroll")
        self.assertEqual(pending.options, ["clue"])
        self.assertEqual(pending.choices[0].kind, "clue")
        self.assertEqual(pending.check.dice, [1, 1])
        # Улики ещё не потрачены — ждём решения игрока
        self.assertEqual(self.inv(0)["inventory"]["clues"],
                         [{"location_id": ""}, {"location_id": ""}])
        self.assertEqual(reactions.get_pending(self.game).id, pending.id)

    def test_accept_clue_spends_and_rerolls(self):
        self._set_clue_deck(["arkham"])
        self.inv(0)["inventory"]["clues"] = [
            {"location_id": "london"}, {"location_id": "rome"}]
        self.inv(0)["skills"]["Воля"] = 1
        self.game.save(update_fields=["state"])
        outcome = checks.perform_check(
            self.game, self.players[0].id, "Воля",
            rng=SeqRng([1]))
        pending = outcome.pending
        res = reactions.resolve(
            self.game, self.players[0].id, pending.id, apply=True,
            choice={"option": "clue"}, rng=SeqRng([6]))
        # Все кубики успешны → вопросов больше нет
        self.assertIsNotNone(res.check)
        self.assertEqual(res.check.successes, 1)
        self.assertEqual(res.check.clues_spent, 1)
        self.assertEqual(res.check.rolls, [6])
        self.assertEqual(
            self.inv(0)["inventory"]["clues"],
            [{"location_id": "rome"}])
        self.assertEqual(
            self.game.state["clue_deck"]["discard"],
            [{"location_id": "london"}])
        self.assertIsNone(reactions.get_pending(self.game))

    def test_decline_keeps_result(self):
        outcome = checks.perform_check(
            self.game, self.players[0].id, "Воля",
            rng=SeqRng([1, 1]))
        pending = outcome.pending
        res = reactions.resolve(
            self.game, self.players[0].id, pending.id, apply=False)
        self.assertEqual(res.check.successes, 0)
        self.assertEqual(res.check.clues_spent, 0)
        self.assertEqual(res.check.rolls, [1, 1])
        self.assertEqual(
            len(self.inv(0)["inventory"]["clues"]), 2)

    def test_no_question_without_miss(self):
        outcome = checks.perform_check(
            self.game, self.players[0].id, "Воля",
            rng=SeqRng([6, 6]))
        self.assertIsNone(outcome.pending)
        self.assertEqual(outcome.check.successes, 2)
        self.assertIsNone(reactions.get_pending(self.game))

    def test_no_question_without_clues(self):
        self.inv(0)["inventory"]["clues"] = []
        self.game.save(update_fields=["state"])
        outcome = checks.perform_check(
            self.game, self.players[0].id, "Воля",
            rng=SeqRng([1, 1]))
        self.assertIsNone(outcome.pending)
        self.assertEqual(outcome.check.successes, 0)

    def test_asks_again_while_miss_and_clues_remain(self):
        outcome = checks.perform_check(
            self.game, self.players[0].id, "Воля",
            rng=SeqRng([1, 1]))
        pending = outcome.pending
        res = reactions.resolve(
            self.game, self.players[0].id, pending.id, apply=True,
            choice={"option": "clue"}, rng=SeqRng([6]))
        # [6, 1]: промах ещё есть, улика есть — новый вопрос
        self.assertIsNone(res.check)
        pending2 = reactions.get_pending(self.game)
        self.assertEqual(pending2.kind, "check_reroll")
        self.assertEqual(pending2.check.dice, [6, 1])
        res2 = reactions.resolve(
            self.game, self.players[0].id, pending2.id, apply=False)
        self.assertEqual(res2.check.successes, 1)
        self.assertEqual(res2.check.clues_spent, 1)
        self.assertEqual(len(self.inv(0)["inventory"]["clues"]), 1)

    def test_blessing_threshold_no_question(self):
        self.inv(0)["inventory"]["conditions"].append({
            "card_id": self.cond_cards["Благословение"].id,
            "name": "Благословение", "side": 0})
        self.game.save(update_fields=["state"])
        outcome = checks.perform_check(
            self.game, self.players[0].id, "Воля",
            rng=SeqRng([4, 4]))
        self.assertIsNone(outcome.pending)
        self.assertEqual(outcome.check.successes, 2)

    def test_curse_threshold_asks_and_decline(self):
        self.inv(0)["inventory"]["conditions"].append({
            "card_id": self.cond_cards["Проклятие"].id,
            "name": "Проклятие", "side": 0})
        self.game.save(update_fields=["state"])
        outcome = checks.perform_check(
            self.game, self.players[0].id, "Воля",
            rng=SeqRng([5, 5]))
        self.assertIsNotNone(outcome.pending)
        res = reactions.resolve(
            self.game, self.players[0].id, outcome.pending.id, apply=False)
        self.assertEqual(res.check.successes, 0)


class ClueRerollCheckTests(EffectsTestBase):
    """Улики в DSL: `op=check` спрашивает после броска, `roll_die` — нет."""

    def test_effect_check_uses_clue_reroll(self):
        self.inv(1)["skills"]["Воля"] = 1
        self.game.save(update_fields=["state"])
        eff = {"steps": [{"op": "check", "skill": "Воля",
                          "then": [{"op": "gain", "target": "self",
                                    "clues": 1}]}]}
        res = effects.apply_effect(
            self.game, eff,
            {"player_id": 1, "rng": SeqRng([1])})
        log = res["log"][0]
        self.assertTrue(log.pending)
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "check_reroll")
        out = reactions.resolve(
            self.game, 1, pending.id, apply=True,
            choice={"option": "clue"}, rng=SeqRng([6]))
        self.assertEqual(out.check.successes, 1)
        self.assertEqual(out.check.clues_spent, 1)
        # Ветка then применилась: 2 − 1 потрачена + 1 получена = 2
        self.assertEqual(len(self.inv(1)["inventory"]["clues"]), 2)

    def test_check_decline_applies_else(self):
        eff = {"steps": [{"op": "check", "skill": "Воля",
                          "else": [{"op": "gain", "target": "self",
                                    "clues": 1}]}]}
        res = effects.apply_effect(
            self.game, eff, {"player_id": 1, "rng": FixedRng(1)})
        self.assertTrue(res["log"][0].pending)
        pending = reactions.get_pending(self.game)
        out = reactions.resolve(
            self.game, 1, pending.id, apply=False)
        self.assertEqual(out.check.successes, 0)
        self.assertEqual(out.check.clues_spent, 0)
        # Промах, улика не трачена, ветка else дала +1 улику: 2 + 1 = 3
        self.assertEqual(len(self.inv(1)["inventory"]["clues"]), 3)

    def test_roll_die_is_not_a_check(self):
        # [Расплата] «Благословения»: чистый d6 — перебросов нет.
        eff = {"steps": [{"op": "roll_die", "branches": [
            {"min": 1, "max": 6, "steps": []}]}]}
        res = effects.apply_effect(
            self.game, eff, {"player_id": 1, "rng": FixedRng(1)})
        self.assertEqual(res["log"][0].die, 1)
        self.assertIsNone(reactions.get_pending(self.game))
        self.assertEqual(len(self.inv(1)["inventory"]["clues"]), 2)


class TrishPassiveTests(ActionsTestBase):
    """Триш Скарборо (11): улика перебрасывает 2 кубика в её локации."""

    def setUp(self):
        super().setUp()
        self._sheet_seq = 0

    def _sheet(self, idx: int, ext_id: int) -> Card:
        data = json.load(io.open(
            "data/effects/investigators.json", encoding="utf-8"))
        self._sheet_seq += 1
        card = Card.objects.create(
            external_id=99700 + self._sheet_seq,
            name=f"Лист {idx}", card_type="Лист сыщика",
            effect=data[str(ext_id)])
        self.inv(idx)["card_id"] = card.id
        self.game.save(update_fields=["state"])
        return card

    def test_trish_markup_valid(self):
        data = json.load(io.open(
            "data/effects/investigators.json", encoding="utf-8"))
        effect = data["11"]
        self.assertEqual(effects.validate_effect(effect), [])
        passive = [
            extra for extra in effect.get("extra", [])
            if extra.get("trigger") == "passive"]
        self.assertTrue(passive)
        self.assertEqual(
            passive[0]["steps"][0],
            {"op": "clue_reroll", "dice_per_clue": 2})

    def test_dice_per_clue_near_and_far(self):
        self._sheet(1, 11)  # Триш у игрока 1 (та же локация arkham)
        self.assertEqual(
            effect_hooks.investigator_clue_reroll_dice(
                self.game, self.players[0].id), 2)
        # Себе самой — тоже 2 («сыщик в вашей локации» включает её саму)
        self.assertEqual(
            effect_hooks.investigator_clue_reroll_dice(
                self.game, self.players[1].id), 2)
        # В другой локации пассивка не действует
        self.inv(1)["location_id"] = "london"
        self.game.save(update_fields=["state"])
        self.assertEqual(
            effect_hooks.investigator_clue_reroll_dice(
                self.game, self.players[0].id), 1)

    def test_trish_rerolls_two_dice_per_clue(self):
        self._sheet(1, 11)
        outcome = checks.perform_check(
            self.game, self.players[0].id, "Воля",
            rng=SeqRng([1, 1]))
        pending = outcome.pending
        self.assertEqual(pending.check.dice_per_clue, 2)
        self.assertEqual(pending.choices[0].data["amount"], 2)
        res = reactions.resolve(
            self.game, self.players[0].id, pending.id, apply=True,
            choice={"option": "clue"}, rng=SeqRng([6, 6]))
        self.assertEqual(res.check.successes, 2)
        self.assertEqual(res.check.clues_spent, 1)
        self.assertEqual(len(self.inv(0)["inventory"]["clues"]), 1)


class ActionClueRerollTests(ActionsTestBase):
    """Действия: перебросы уликами в проверках Общения и Воли."""

    def test_acquire_clue_rerolls(self):
        self.inv(0)["skills"]["Общение"] = 1
        self.game.save(update_fields=["state"])
        res = actions.do_acquire(
            self.game, self.players[0].id, rng=SeqRng([1]))
        self.assertIsNotNone(res.pending)
        out = reactions.resolve(
            self.game, self.players[0].id, res.pending.id, apply=True,
            choice={"option": "clue"}, rng=SeqRng([6]))
        self.assertEqual(out.check.successes, 1)
        self.assertEqual(out.check.clues_spent, 1)
        done = actions.do_acquire(
            self.game, self.players[0].id,
            preset_check=_preset_from(out.check))
        self.assertEqual(done.money, 1)
        self.assertEqual(len(self.inv(0)["inventory"]["clues"]), 1)

    def test_rest_dreamlands_check_clue_rerolls(self):
        # Воля 2 − 1 = 1 кубик: 1 → улика → 6 (успех)
        res = actions.do_rest(
            self.game, self.players[0].id,
            enter_dreamlands=True, rng=SeqRng([1]))
        self.assertIsNotNone(res.pending)
        out = reactions.resolve(
            self.game, self.players[0].id, res.pending.id, apply=True,
            choice={"option": "clue"}, rng=SeqRng([6]))
        done = actions.do_rest(
            self.game, self.players[0].id, enter_dreamlands=True,
            preset_check=_preset_from(out.check))
        self.assertEqual(done.dreamlands, "check_passed")
        self.assertEqual(done.dreamlands_check.clues_spent, 1)
        inv = self.inv(0)
        self.assertEqual(inv["location_id"], "enchanted-wood")
        # Восстановление тоже применилось (3→4), улика списана (2→1)
        self.assertEqual(inv["health"], 4)
        self.assertEqual(inv["sanity"], 4)
        self.assertEqual(len(inv["inventory"]["clues"]), 1)

    def test_acquire_payload_has_no_clue_rerolls(self):
        # Перебросы выбираются после броска (pending), в payload их нет.
        payload = actions.AcquirePayload()
        self.assertFalse(hasattr(payload, "clue_rerolls"))
        with self.assertRaises(ValidationError):
            actions.AcquirePayload(clue_rerolls=2)


class CombatClueRerollTests(CombatTestBase):
    """Бой: перебросы уликами в проверках ужаса и ущерба."""

    def test_horror_check_uses_clue_reroll(self):
        inv = self.inv(0)
        inv["inventory"]["clues"] = [
            {"location_id": ""}, {"location_id": ""}]
        inv["skills"]["Воля"] = 1
        self.game.save(update_fields=["state"])
        self.add_monster(
            token_id=1, damage=None,
            horror={"skill": "Воля", "modifier": 0, "amount": 4})
        # Воля 1: [1] → вопрос → улика → 6 → 1 успех.
        res = combat.fight_monster(
            self.game, self.players[0].id, 1, rng=SeqRng([1]))
        pending = res.pending_reaction
        self.assertEqual(pending.kind, "check_reroll")
        out = reactions.resolve(
            self.game, self.players[0].id, pending.id, apply=True,
            choice={"option": "clue"}, rng=SeqRng([6]))
        resumed = combat.resume_after_check(
            self.game, self.players[0].id,
            _preset_from(out.check), pending.resume)
        self.assertEqual(resumed.horror.clues_spent, 1)
        self.assertEqual(resumed.horror.successes, 1)
        self.assertEqual(resumed.horror.sanity_lost, 3)
        self.assertEqual(len(self.inv(0)["inventory"]["clues"]), 1)

    def test_damage_check_uses_clue_reroll(self):
        inv = self.inv(0)
        inv["inventory"]["clues"] = [{"location_id": ""}]
        inv["skills"]["Сила"] = 1
        self.game.save(update_fields=["state"])
        self.add_monster(
            token_id=1, horror=None,
            damage={"skill": "Сила", "modifier": 0, "amount": 2},
            toughness=99)
        # Сила 1: [1] → вопрос → улика → 6 → 1 успех, рана монстру.
        res = combat.fight_monster(
            self.game, self.players[0].id, 1, rng=SeqRng([1]))
        pending = res.pending_reaction
        self.assertEqual(pending.kind, "check_reroll")
        out = reactions.resolve(
            self.game, self.players[0].id, pending.id, apply=True,
            choice={"option": "clue"}, rng=SeqRng([6]))
        resumed = combat.resume_after_check(
            self.game, self.players[0].id,
            _preset_from(out.check), pending.resume)
        self.assertEqual(resumed.damage.clues_spent, 1)
        self.assertEqual(resumed.damage.successes, 1)
        self.assertEqual(self.inv(0)["inventory"]["clues"], [])


class ServiceClueRerollTests(CombatTestBase):
    """Сервис боя: вопрос о перебросе после броска и продолжение."""

    def test_service_fight_asks_and_resumes(self):
        self.game.status = Game.Status.IN_PROGRESS
        inv = self.inv(0)
        inv["inventory"]["clues"] = [{"location_id": ""}]
        self.game.save(update_fields=["state"])
        self.add_monster(
            token_id=7, damage=None,
            horror={"skill": "Воля", "modifier": 0, "amount": 4})
        with mock.patch(
                "apps.game.engine.dice.roll_dice",
                return_value=[1, 1, 1]), mock.patch(
                "apps.game.engine.dice._roll_die", return_value=6):
            services.fight(self.players[0].user, self.game, 7)
            pending = reactions.get_pending(self.game)
            self.assertEqual(pending.kind, "check_reroll")
            payload = services.resolve_reaction(
                self.players[0].user, self.game, pending.id, apply=True,
                choice={"option": "clue"})
        self.assertEqual(payload["resume"]["horror"]["clues_spent"], 1)
        self.assertEqual(self.inv(0)["inventory"]["clues"], [])

    def test_service_fight_decline_keeps_result(self):
        self.game.status = Game.Status.IN_PROGRESS
        inv = self.inv(0)
        inv["inventory"]["clues"] = [{"location_id": ""}]
        self.game.save(update_fields=["state"])
        self.add_monster(
            token_id=7, damage=None,
            horror={"skill": "Воля", "modifier": 0, "amount": 4})
        with mock.patch(
                "apps.game.engine.dice.roll_dice",
                return_value=[1, 1, 1]):
            services.fight(self.players[0].user, self.game, 7)
            pending = reactions.get_pending(self.game)
            payload = services.resolve_reaction(
                self.players[0].user, self.game, pending.id, apply=False)
        self.assertEqual(payload["resume"]["horror"]["clues_spent"], 0)
        self.assertEqual(len(self.inv(0)["inventory"]["clues"]), 1)


class FocusRerollTests(ActionsTestBase):
    """Правило «Собранность»: 1 жетон — переброс 1 кубика в проверке.

    «Сыщик может потратить один жетон собранности, чтобы перебросить один
    кубик в ходе проверки. На переброс кубиков можно тратить любое число
    жетонов собранности. У сыщика не может быть более двух жетонов
    собранности одновременно».
    """

    def _set_focus(self, count, clues=None):
        self.inv(0)["inventory"]["focus"] = [{} for _ in range(count)]
        if clues is not None:
            self.inv(0)["inventory"]["clues"] = clues
        self.game.save(update_fields=["state"])

    def test_focus_offer_after_miss(self):
        self._set_focus(1, clues=[])
        out = checks.perform_check(
            self.game, self.players[0].id, "Воля", rng=SeqRng([1, 1]))
        pending = out.pending
        self.assertIsNotNone(pending)
        self.assertEqual(pending.options, ["focus"])
        choice = pending.choices[0]
        self.assertEqual(choice.kind, "focus")
        self.assertIn("собранности", choice.description)
        # Жетон ещё не потрачен — ждём решения игрока
        self.assertEqual(len(self.inv(0)["inventory"]["focus"]), 1)

    def test_spend_focus_rerolls_one_die(self):
        self._set_focus(1, clues=[])
        out = checks.perform_check(
            self.game, self.players[0].id, "Воля", rng=SeqRng([1, 1]))
        pending = out.pending
        res = reactions.resolve(
            self.game, self.players[0].id, pending.id, apply=True,
            choice={"option": "focus"}, rng=SeqRng([6]))
        self.assertEqual(res.check.successes, 1)
        self.assertEqual(res.check.rolls, [6, 1])
        self.assertEqual(res.check.clues_spent, 0)
        self.assertEqual(self.inv(0)["inventory"]["focus"], [])

    def test_any_number_of_focus_may_be_spent(self):
        self._set_focus(2, clues=[])
        out = checks.perform_check(
            self.game, self.players[0].id, "Воля", rng=SeqRng([1, 1]))
        pending = out.pending
        res = reactions.resolve(
            self.game, self.players[0].id, pending.id, apply=True,
            choice={"option": "focus"}, rng=SeqRng([6]))
        # [6, 1]: промах остался, жетон ещё есть — новый вопрос
        self.assertIsNone(res.check)
        pending2 = reactions.get_pending(self.game)
        self.assertEqual(pending2.kind, "check_reroll")
        self.assertEqual(pending2.options, ["focus"])
        res2 = reactions.resolve(
            self.game, self.players[0].id, pending2.id, apply=True,
            choice={"option": "focus"}, rng=SeqRng([6]))
        self.assertEqual(res2.check.successes, 2)
        self.assertEqual(res2.check.rolls, [6, 6])
        self.assertEqual(self.inv(0)["inventory"]["focus"], [])

    def test_focus_and_clue_offers_together(self):
        self._set_focus(1)  # улики по умолчанию (2) остаются
        out = checks.perform_check(
            self.game, self.players[0].id, "Воля", rng=SeqRng([1, 1]))
        self.assertEqual(out.pending.options, ["clue", "focus"])


class CheckSummaryInheritanceTests(SimpleTestCase):
    """`CheckSummary` — единая модель итога проверки (и база боевых)."""

    def test_combat_results_inherit_check_summary(self):
        for cls in (HorrorCheckResult, DamageCheckResult, CombatCheckResult):
            self.assertTrue(issubclass(cls, CheckSummary))

    def test_from_check_fills_fields(self):
        res = dice.CheckResult(
            skill="Воля", dice_count=3, rolls=[6, 1, 2], successes=1,
            rerolls_used=1, clues_spent=1)
        summary = CheckSummary.from_check(res)
        self.assertEqual(summary.skill, "Воля")
        self.assertEqual(summary.dice_count, 3)
        self.assertEqual(summary.rolls, [6, 1, 2])
        self.assertEqual(summary.successes, 1)
        self.assertTrue(summary.passed)
        self.assertEqual(summary.clues_spent, 1)
        horror = HorrorCheckResult.from_check(res, sanity_lost=2)
        self.assertEqual(horror.sanity_lost, 2)
        self.assertEqual(horror.clues_spent, 1)
