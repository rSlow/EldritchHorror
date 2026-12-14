"""Тесты перебросов уликами и пассивки Триш (`clue_reroll`).

Перебросы уликами — только в ПРОВЕРКАХ навыков (`checks.perform_check`):
`op=check` / `check_by_successes`, действия (Общение/Воля), бой, контакты.
Чистый бросок d6 (`op=roll_die`, например `[Расплата]` «Благословения») —
НЕ проверка: улики на него не тратятся.
"""

from __future__ import annotations

import io
import json
from unittest import mock

from django.test import SimpleTestCase

from apps.game import services
from apps.game.api import EncounterIn, FightIn
from apps.game.engine import (
    actions, checks, combat, dice, effect_hooks, effects,
)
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


class DiceClueRerollTests(SimpleTestCase):
    """Перебросы уликами в `dice.roll_check` (чистый движок кубиков)."""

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

    def test_no_clue_spent_when_all_successes(self):
        # Все кубики успешны → улика не тратится (лишних бросков нет).
        res = dice.roll_check(
            2, clue_rerolls=2, rng=SeqRng([5, 6]))
        self.assertEqual(res.clues_spent, 0)
        self.assertEqual(res.successes, 2)

    def test_stops_when_all_successes(self):
        # Три промаха, улик заявлено 3: третья не тратится — кубики уже
        # все успешны.
        res = dice.roll_check(
            3, clue_rerolls=3, rng=SeqRng([1, 1, 5, 6, 6]))
        self.assertEqual(res.rolls, [6, 6, 5])
        self.assertEqual(res.successes, 3)
        self.assertEqual(res.clues_spent, 2)
        self.assertEqual(res.rerolls_used, 2)

    def test_dice_per_clue_two(self):
        # Триш: 1 улика перебрасывает 2 кубика.
        res = dice.roll_check(
            3, clue_rerolls=2, dice_per_clue=2,
            rng=SeqRng([1, 1, 1, 6, 6, 6]))
        self.assertEqual(res.rolls, [6, 6, 6])
        self.assertEqual(res.successes, 3)
        self.assertEqual(res.clues_spent, 2)
        self.assertEqual(res.rerolls_used, 3)

    def test_dice_per_clue_two_one_clue(self):
        res = dice.roll_check(
            3, clue_rerolls=1, dice_per_clue=2,
            rng=SeqRng([1, 1, 1, 6, 6]))
        self.assertEqual(res.rolls, [6, 6, 1])
        self.assertEqual(res.successes, 2)
        self.assertEqual(res.clues_spent, 1)
        self.assertEqual(res.rerolls_used, 2)

    def test_free_rerolls_before_clues(self):
        # Бесплатный переброс (эффект) идёт первым и не считается уликой.
        res = dice.roll_check(
            2, rerolls=1, clue_rerolls=1, rng=SeqRng([1, 1, 6, 6]))
        self.assertEqual(res.rolls, [6, 6])
        self.assertEqual(res.rerolls_used, 2)
        self.assertEqual(res.clues_spent, 1)

    def test_blessing_threshold_applies_to_clue_rerolls(self):
        # Благословение: успех на 4 → кубики 4,4 успешны, улика не тратится.
        res = dice.roll_check(
            2, clue_rerolls=2, success_min=4, rng=SeqRng([4, 4]))
        self.assertEqual(res.successes, 2)
        self.assertEqual(res.clues_spent, 0)

    def test_curse_threshold_applies_to_clue_rerolls(self):
        # Проклятие: успех только на 6 → 5 перебрасывается уликой.
        res = dice.roll_check(
            1, clue_rerolls=1, success_min=6, rng=SeqRng([5, 6]))
        self.assertEqual(res.rolls, [6])
        self.assertEqual(res.successes, 1)
        self.assertEqual(res.clues_spent, 1)


class PerformCheckTests(ActionsTestBase):
    """Единый менеджер проверок `checks.perform_check`."""

    def _set_clue_deck(self, cards, discard=None):
        self.game.state["clue_deck"] = {
            "cards": [{"location_id": loc} for loc in cards],
            "discard": [{"location_id": loc} for loc in (discard or [])],
        }
        self.game.save(update_fields=["state"])

    def test_clues_spent_and_tokens_returned(self):
        self._set_clue_deck(["arkham"])
        self.inv(0)["inventory"]["clues"] = [
            {"location_id": "london"}, {"location_id": "rome"}]
        self.game.save(update_fields=["state"])
        outcome = checks.perform_check(
            self.game, self.players[0].id, "Воля",
            clue_rerolls=1, rng=SeqRng([1, 1, 6]))
        self.assertEqual(outcome.check.clues_spent, 1)
        self.assertEqual(outcome.check.successes, 1)
        self.assertEqual(outcome.inv.inventory.clue_count(), 1)
        self.assertEqual(
            self.inv(0)["inventory"]["clues"],
            [{"location_id": "rome"}])
        # Потраченный жетон улики ушёл в сброс банка улик.
        self.assertEqual(
            self.game.state["clue_deck"]["discard"],
            [{"location_id": "london"}])

    def test_clue_rerolls_clamped_to_clues_in_hand(self):
        self.inv(0)["inventory"]["clues"] = [{"location_id": ""}]
        self.inv(0)["skills"]["Воля"] = 1
        self.game.save(update_fields=["state"])
        outcome = checks.perform_check(
            self.game, self.players[0].id, "Воля",
            clue_rerolls=5, rng=SeqRng([1, 6]))
        self.assertEqual(outcome.check.clues_spent, 1)
        self.assertEqual(outcome.inv.inventory.clue_count(), 0)

    def test_zero_clue_rerolls_does_not_spend(self):
        outcome = checks.perform_check(
            self.game, self.players[0].id, "Воля",
            rng=FixedRng(1))
        self.assertEqual(outcome.check.clues_spent, 0)
        self.assertEqual(outcome.inv.inventory.clue_count(), 2)


class ClueRerollCheckTests(EffectsTestBase):
    """Улики в DSL: `op=check` берёт улики, `op=roll_die` — нет."""

    def test_effect_check_uses_clue_reroll(self):
        eff = {"steps": [{"op": "check", "skill": "Воля",
                          "then": [{"op": "gain", "target": "self",
                                    "clues": 1}]}]}
        res = effects.apply_effect(
            self.game, eff,
            {"player_id": 1, "clue_rerolls": 1,
             "rng": SeqRng([1, 1, 6])})
        log = res["log"][0]
        self.assertEqual(log.clues_spent, 1)
        self.assertTrue(log.passed)
        # 2 улики − 1 потрачена + 1 получена за успех
        self.assertEqual(len(self.inv(1)["inventory"]["clues"]), 2)

    def test_check_without_clue_rerolls_keeps_clues(self):
        eff = {"steps": [{"op": "check", "skill": "Воля",
                          "else": [{"op": "gain", "target": "self",
                                    "clues": 1}]}]}
        res = effects.apply_effect(
            self.game, eff, {"player_id": 1, "rng": FixedRng(1)})
        self.assertEqual(res["log"][0].clues_spent, 0)
        # Промах, улика не трачена, ветка else дала +1 улику: 2 + 1 = 3
        self.assertEqual(len(self.inv(1)["inventory"]["clues"]), 3)

    def test_roll_die_is_not_a_check(self):
        # [Расплата] «Благословения»: чистый d6 — улики не тратятся.
        eff = {"steps": [{"op": "roll_die", "branches": [
            {"min": 1, "max": 6, "steps": []}]}]}
        res = effects.apply_effect(
            self.game, eff,
            {"player_id": 1, "clue_rerolls": 2, "rng": FixedRng(1)})
        self.assertEqual(res["log"][0].die, 1)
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
            clue_rerolls=1, rng=SeqRng([1, 1, 6, 6]))
        self.assertEqual(outcome.check.clues_spent, 1)
        self.assertEqual(outcome.check.rerolls_used, 2)
        self.assertEqual(outcome.check.successes, 2)
        self.assertEqual(outcome.inv.inventory.clue_count(), 1)


class ActionClueRerollTests(ActionsTestBase):
    """Действия: перебросы уликами в проверках Общения и Воли."""

    def test_acquire_clue_rerolls(self):
        res = actions.do_acquire(
            self.game, self.players[0].id,
            clue_rerolls=1, rng=SeqRng([1, 1, 1, 6]))
        self.assertEqual(res.check.clues_spent, 1)
        self.assertEqual(res.money, 1)
        self.assertEqual(len(self.inv(0)["inventory"]["clues"]), 1)

    def test_rest_dreamlands_check_clue_rerolls(self):
        # Воля 2 − 1 = 1 кубик: 1 → улика → 6 (успех)
        res = actions.do_rest(
            self.game, self.players[0].id,
            enter_dreamlands=True, clue_rerolls=1,
            rng=SeqRng([1, 6]))
        self.assertEqual(res.dreamlands, "check_passed")
        self.assertEqual(res.dreamlands_check.clues_spent, 1)
        inv = self.inv(0)
        self.assertEqual(inv["location_id"], "enchanted-wood")
        # Восстановление тоже применилось (3→4), улика списана (2→1)
        self.assertEqual(inv["health"], 4)
        self.assertEqual(inv["sanity"], 4)
        self.assertEqual(len(inv["inventory"]["clues"]), 1)

    def test_acquire_payload_clue_rerolls(self):
        payload = actions.AcquirePayload(clue_rerolls=2)
        self.assertEqual(payload.clue_rerolls, 2)


class CombatClueRerollTests(CombatTestBase):
    """Бой: перебросы уликами в проверках ужаса и ущерба."""

    def test_horror_check_uses_clue_reroll(self):
        inv = self.inv(0)
        inv["inventory"]["clues"] = [
            {"location_id": ""}, {"location_id": ""}]
        self.game.save(update_fields=["state"])
        self.add_monster(
            token_id=1, damage=None,
            horror={"skill": "Воля", "modifier": 0, "amount": 4})
        # Воля 3: [1,1,1] → улика → худший кубик 6 → 1 успех.
        res = combat.fight_monster(
            self.game, self.players[0].id, 1,
            clue_rerolls=1, rng=SeqRng([1, 1, 1, 6]))
        self.assertEqual(res.horror.clues_spent, 1)
        self.assertEqual(res.horror.successes, 1)
        self.assertEqual(res.horror.sanity_lost, 3)
        self.assertEqual(len(self.inv(0)["inventory"]["clues"]), 1)

    def test_damage_check_uses_clue_reroll(self):
        inv = self.inv(0)
        inv["inventory"]["clues"] = [{"location_id": ""}]
        self.game.save(update_fields=["state"])
        self.add_monster(
            token_id=1, horror=None,
            damage={"skill": "Сила", "modifier": 0, "amount": 2},
            toughness=99)
        # Сила 3: [1,1,1] → улика → 6 → 1 успех, рана монстру.
        res = combat.fight_monster(
            self.game, self.players[0].id, 1,
            clue_rerolls=1, rng=SeqRng([1, 1, 1, 6]))
        self.assertEqual(res.damage.clues_spent, 1)
        self.assertEqual(res.damage.successes, 1)
        self.assertEqual(self.inv(0)["inventory"]["clues"], [])


class ServiceClueRerollTests(CombatTestBase):
    """Сервис боя принимает `clue_rerolls` и передаёт его в движок."""

    def test_service_fight_passes_clue_rerolls(self):
        self.game.status = Game.Status.IN_PROGRESS
        inv = self.inv(0)
        inv["inventory"]["clues"] = [{"location_id": ""}]
        self.game.save(update_fields=["state"])
        self.add_monster(
            token_id=7, damage=None,
            horror={"skill": "Воля", "modifier": 0, "amount": 4})
        spent = dice.CheckResult(
            skill="Воля", dice_count=3, rolls=[6, 1, 1], successes=1,
            clues_spent=1)
        with mock.patch(
                "apps.game.engine.checks.roll_check", return_value=spent):
            data = services.fight(
                self.players[0].user, self.game, 7, clue_rerolls=1)
        self.assertEqual(data["horror"]["clues_spent"], 1)
        self.assertEqual(self.inv(0)["inventory"]["clues"], [])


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


class ApiClueRerollsTests(SimpleTestCase):
    """API-схемы боя/контакта принимают `clue_rerolls`."""

    def test_fight_in_default_and_value(self):
        self.assertEqual(FightIn(token_id=1).clue_rerolls, 0)
        self.assertEqual(
            FightIn(token_id=1, clue_rerolls=2).clue_rerolls, 2)

    def test_encounter_in_default_and_value(self):
        self.assertEqual(EncounterIn(kind="city").clue_rerolls, 0)
        self.assertEqual(
            EncounterIn(kind="city", clue_rerolls=1).clue_rerolls, 1)
