"""Тесты жетонов навыков (`engine/skill_tokens.py`) и op=lose_improvement.

Правила: один двусторонний жетон на навык (±1/±2), нейтрализация
улучшения/ухудшения, потолок +2, ухудшение не ниже значения 1 и не
сильнее −2; временные модификаторы (выданное действие) — не жетоны.
"""

from __future__ import annotations

from django.test import SimpleTestCase

from apps.game.engine import effects, reactions, skill_tokens
from apps.game.engine.state import get_investigator, save_investigator
from apps.game.engine.state_models import InvestigatorState
from apps.game.tests.test_effects import EffectsTestBase


def _inv(skills=None, tokens=None, temp=None):
    inv = InvestigatorState(
        skills=skills or {"Знания": 3, "Общение": 2, "Внимание": 2,
                          "Сила": 2, "Воля": 4},
        skill_tokens=dict(tokens or {}),
        temp_skill_modifiers=dict(temp or {}),
    )
    skill_tokens.sync_modifiers(inv)
    return inv


class SkillTokenRulesTests(SimpleTestCase):
    """Правила жетонов: ±1/±2, потолки, нейтрализация (чистые хелперы)."""

    def test_improve_twice_flips_to_plus_two_and_caps(self):
        inv = _inv()
        self.assertEqual(skill_tokens.improve(inv, "Воля"), 1)
        self.assertEqual(skill_tokens.token_of(inv, "Воля"), 1)
        self.assertEqual(skill_tokens.improve(inv, "Воля"), 1)
        self.assertEqual(skill_tokens.token_of(inv, "Воля"), 2)
        self.assertEqual(inv.skill_modifiers["Воля"], 2)
        # Выше +2 нельзя
        self.assertEqual(skill_tokens.improve(inv, "Воля"), 0)
        self.assertEqual(skill_tokens.token_of(inv, "Воля"), 2)

    def test_worsen_limits_depend_on_printed_value(self):
        # Печатная 2: можно до −1 (значение 1), дальше нельзя
        inv = _inv()
        self.assertEqual(skill_tokens.worsen(inv, "Сила"), 1)
        self.assertEqual(skill_tokens.token_of(inv, "Сила"), -1)
        self.assertEqual(inv.skill_modifiers["Сила"], -1)
        self.assertEqual(skill_tokens.worsen(inv, "Сила"), 0)
        self.assertEqual(skill_tokens.token_of(inv, "Сила"), -1)
        # Печатная 4: можно до −2
        inv = _inv()
        self.assertEqual(skill_tokens.worsen(inv, "Воля", 5), 2)
        self.assertEqual(skill_tokens.token_of(inv, "Воля"), -2)
        self.assertEqual(inv.skill_modifiers["Воля"], -2)
        # Печатная 1: ухудшить нельзя (значение упало бы ниже 1)
        inv = _inv(skills={"Знания": 1, "Общение": 2, "Внимание": 2,
                           "Сила": 2, "Воля": 4})
        self.assertEqual(skill_tokens.worsen(inv, "Знания"), 0)
        self.assertEqual(skill_tokens.token_of(inv, "Знания"), 0)

    def test_improve_and_worsen_neutralize(self):
        inv = _inv()
        skill_tokens.improve(inv, "Воля", 2)
        self.assertEqual(inv.skill_tokens["Воля"], 2)
        # +2 и −1 → +1 (одна пара «+1/−1» нейтрализована)
        skill_tokens.worsen(inv, "Воля")
        self.assertEqual(inv.skill_tokens["Воля"], 1)
        # +1 и −1 → оба сброшены
        skill_tokens.worsen(inv, "Воля")
        self.assertNotIn("Воля", inv.skill_tokens)
        self.assertEqual(inv.skill_modifiers["Воля"], 0)

    def test_worsen_then_improve_neutralizes(self):
        inv = _inv()
        skill_tokens.worsen(inv, "Воля", 2)
        self.assertEqual(inv.skill_tokens["Воля"], -2)
        skill_tokens.improve(inv, "Воля")
        self.assertEqual(inv.skill_tokens["Воля"], -1)
        skill_tokens.improve(inv, "Воля")
        self.assertNotIn("Воля", inv.skill_tokens)
        skill_tokens.improve(inv, "Воля")
        self.assertEqual(inv.skill_tokens["Воля"], 1)

    def test_lose_improvement_softened(self):
        inv = _inv(tokens={"Воля": 2})
        self.assertTrue(skill_tokens.lose_improvement(inv, "Воля"))
        self.assertEqual(inv.skill_tokens["Воля"], 1)
        self.assertTrue(skill_tokens.lose_improvement(inv, "Воля"))
        self.assertNotIn("Воля", inv.skill_tokens)
        # Ухудшение/нет жетона — нельзя
        self.assertFalse(skill_tokens.lose_improvement(inv, "Воля"))
        inv2 = _inv(tokens={"Сила": -1})
        self.assertFalse(skill_tokens.lose_improvement(inv2, "Сила"))
        self.assertEqual(inv2.skill_tokens["Сила"], -1)

    def test_temp_modifier_not_a_token(self):
        inv = _inv(temp={"Общение": 2})
        self.assertEqual(skill_tokens.token_of(inv, "Общение"), 0)
        self.assertEqual(inv.skill_modifiers["Общение"], 2)
        # Улучшение/ухудшение не трогает временный модификатор
        skill_tokens.worsen(inv, "Общение")
        self.assertEqual(inv.skill_tokens["Общение"], -1)
        self.assertEqual(inv.skill_modifiers["Общение"], 1)

    def test_legacy_improvement_tokens_migrated(self):
        inv = InvestigatorState(skills={"Воля": 4}, skill_modifiers={"Воля": 2})
        inv.model_extra["improvement_tokens"] = {"Воля": [1, 1]}
        self.assertEqual(skill_tokens.token_of(inv, "Воля"), 2)

    def test_legacy_modifiers_migrated(self):
        inv = InvestigatorState(skills={"Воля": 4}, skill_modifiers={"Воля": -1})
        self.assertEqual(skill_tokens.token_of(inv, "Воля"), -1)

    def test_improvement_skills_only_positive(self):
        inv = _inv(tokens={"Воля": 2, "Сила": -1, "Знания": 1})
        self.assertEqual(
            skill_tokens.improvement_skills(inv), ["Знания", "Воля"])


class SkillModifyEffectsTests(EffectsTestBase):
    """DSL: improve_skill/modify_skill на жетонах ±1/±2."""

    def _apply(self, step, player_id=1):
        return effects.apply_effect(
            self.game, {"steps": [step]}, {"player_id": player_id})

    def _set_tokens(self, player_id=1, **tokens):
        inv = get_investigator(self.game, player_id)
        inv.skill_tokens.update(tokens)
        skill_tokens.sync_modifiers(inv)
        save_investigator(self.game, player_id, inv)

    def test_improve_skill_caps_at_plus_two(self):
        step = {"op": "improve_skill", "target": "self", "skill": "Воля"}
        self._apply(step)
        self._apply(step)
        self._apply(step)
        inv = get_investigator(self.game, 1)
        self.assertEqual(inv.skill_tokens["Воля"], 2)
        self.assertEqual(inv.skill_modifiers["Воля"], 2)

    def test_modify_skill_worsen_respects_limits(self):
        self.inv(1)["skills"]["Внимание"] = 1
        self.game.save(update_fields=["state"])
        self._apply({"op": "modify_skill", "target": "self",
                     "skill": "Внимание", "amount": -1})
        inv = get_investigator(self.game, 1)
        self.assertNotIn("Внимание", inv.skill_tokens)
        self.assertEqual(inv.skill_modifiers["Внимание"], 0)
        # Печатная 2 (Сила): можно до −1, дальше нельзя
        self._apply({"op": "modify_skill", "target": "self",
                     "skill": "Сила", "amount": -5})
        inv = get_investigator(self.game, 1)
        self.assertEqual(inv.skill_tokens["Сила"], -1)
        self.assertEqual(inv.skill_modifiers["Сила"], -1)

    def test_modify_skill_positive_and_negative_neutralize(self):
        self._apply({"op": "modify_skill", "target": "self",
                     "skill": "Воля", "amount": 2})
        inv = get_investigator(self.game, 1)
        self.assertEqual(inv.skill_tokens["Воля"], 2)
        self._apply({"op": "modify_skill", "target": "self",
                     "skill": "Воля", "amount": -1})
        inv = get_investigator(self.game, 1)
        self.assertEqual(inv.skill_tokens["Воля"], 1)


class LoseImprovementStepTests(EffectsTestBase):
    """op=lose_improvement: сброс жетона улучшения (1218)."""

    def _apply(self, step, player_id=1):
        return effects.apply_effect(
            self.game, {"steps": [step]}, {"player_id": player_id})

    def _set_tokens(self, **tokens):
        inv = get_investigator(self.game, 1)
        inv.skill_tokens.update(tokens)
        skill_tokens.sync_modifiers(inv)
        save_investigator(self.game, 1, inv)

    def test_explicit_skill_softens_plus_two(self):
        self._set_tokens(Воля=2)
        res = self._apply({"op": "lose_improvement", "target": "self",
                           "skill": "Воля"})
        self.assertTrue(res["log"][0].updated)
        inv = get_investigator(self.game, 1)
        self.assertEqual(inv.skill_tokens["Воля"], 1)
        self.assertEqual(inv.skill_modifiers["Воля"], 1)
        res = self._apply({"op": "lose_improvement", "target": "self",
                           "skill": "Воля"})
        self.assertTrue(res["log"][0].updated)
        inv = get_investigator(self.game, 1)
        self.assertNotIn("Воля", inv.skill_tokens)
        self.assertEqual(inv.skill_modifiers["Воля"], 0)
        # Жетона нет — no-op
        res = self._apply({"op": "lose_improvement", "target": "self",
                           "skill": "Воля"})
        self.assertFalse(res["log"][0].updated)

    def test_choice_pending_only_improvement_skills(self):
        self._set_tokens(Воля=2, Сила=-1)
        res = self._apply({"op": "lose_improvement", "target": "self"})
        self.assertTrue(res["log"][0].pending)
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "skill")
        self.assertEqual(pending.skill_action, "lose")
        # Ухудшение (−1 у Силы) не предлагается
        self.assertEqual(pending.options, ["Воля"])
        reactions.resolve(
            self.game, 1, pending.id, apply=True, choice={"skill": "Воля"})
        inv = get_investigator(self.game, 1)
        self.assertEqual(inv.skill_tokens["Воля"], 1)
        self.assertEqual(inv.skill_modifiers["Воля"], 1)

    def test_no_improvement_tokens_no_pending(self):
        self._set_tokens(Сила=-1)
        res = self._apply({"op": "lose_improvement", "target": "self"})
        self.assertFalse(res["log"][0].pending)
        self.assertIsNone(reactions.get_pending(self.game))
