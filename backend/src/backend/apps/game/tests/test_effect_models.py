"""Тесты pydantic-моделей DSL эффектов (effect_models.py)."""

from __future__ import annotations

from django.test import TestCase
from pydantic import ValidationError

from apps.game.engine import effect_models, effects


class StepModelTests(TestCase):
    """Шаги эффекта: union по `op`, поля и вложенность."""

    def test_models_cover_all_ops(self):
        """На каждую операцию из effects.OPS есть модель шага."""
        model_ops = {
            model.model_fields["op"].default
            for model in effect_models.STEP_MODELS
        }
        self.assertEqual(model_ops, set(effects.OPS))

    def test_unknown_op_rejected(self):
        """Неизвестный op не проходит дискриминированный union."""
        with self.assertRaises(ValidationError):
            effect_models.parse_step({"op": "explode"})

    def test_unknown_field_rejected(self):
        """`extra=forbid`: опечатка в поле шага/эффекта — ошибка."""
        with self.assertRaises(ValidationError):
            effect_models.parse_step({"op": "restore", "bogus": 1})
        with self.assertRaises(ValidationError):
            effect_models.parse_effect({
                "trigger": "on_rest",
                "steps": [],
                "bogus": 1,
            })

    def test_parse_flat_effect(self):
        """Плоский эффект парсится в front (как в движке)."""
        effect = effect_models.parse_effect({
            "trigger": "on_rest",
            "steps": [{"op": "restore", "health": 1}],
        })
        self.assertIsNotNone(effect.front)
        self.assertEqual(effect.front.trigger, "on_rest")
        self.assertIsInstance(
            effect.front.steps[0], effect_models.RestoreStep)

    def test_parse_two_sided_effect(self):
        """Двусторонний эффект: front/back — поля модели, не dict."""
        effect = effect_models.parse_effect({
            "front": {"trigger": "on_play",
                      "steps": [{"op": "gain", "clues": 1}]},
            "back": {"trigger": "on_play",
                     "steps": [{"op": "lose", "sanity": 1}]},
        })
        self.assertIsInstance(effect.front.steps[0], effect_models.GainStep)
        self.assertIsInstance(effect.back.steps[0], effect_models.LoseStep)

    def test_else_alias_parsed_recursively(self):
        """`else` из разметки попадает в else_steps, вложенные шаги — модели."""
        step = effect_models.parse_step({
            "op": "check", "skill": "Воля",
            "then": [{"op": "gain", "clues": 1}],
            "else": [{"op": "lose", "sanity": 1}],
        })
        self.assertIsInstance(step.then[0], effect_models.GainStep)
        self.assertIsInstance(step.else_steps[0], effect_models.LoseStep)

    def test_branches_parsed(self):
        """Ветки (min/max/steps) — модель Branch с шагами-моделями."""
        step = effect_models.parse_step({
            "op": "check_by_successes", "skill": "Знания",
            "branches": [
                {"min": 0, "max": 1,
                 "steps": [{"op": "lose", "sanity": 2}]},
                {"min": 3, "steps": [{"op": "damage_monster", "amount": 1}]},
            ],
        })
        self.assertEqual(len(step.branches), 2)
        self.assertIsInstance(
            step.branches[0].steps[0], effect_models.LoseStep)

    def test_condition_parsed(self):
        """Условие `if` — модель по полю type."""
        step = effect_models.parse_step({
            "op": "if",
            "condition": {"type": "has_condition", "name": "Долг"},
            "then": [{"op": "log", "message": "ok"}],
        })
        self.assertIsInstance(
            step.condition, effect_models.HasConditionCondition)
        self.assertEqual(step.condition.name, "Долг")


class EffectValidationModelTests(TestCase):
    """`effects.validate_effect`: модельный слой ловит типы и условия."""

    def test_field_type_error(self):
        """Неверный тип поля шага попадает в ошибки валидации."""
        errors = effects.validate_effect(
            {"steps": [{"op": "restore", "health": "много"}]}
        )
        self.assertTrue(any("health" in e for e in errors))

    def test_unknown_condition_type(self):
        """Неизвестный type условия — ошибка (а не тихий проход)."""
        errors = effects.validate_effect({
            "steps": [{"op": "if", "condition": {"type": "bogus"}}],
        })
        self.assertTrue(any("bogus" in e for e in errors))

    def test_valid_effect_has_no_errors(self):
        self.assertEqual(effects.validate_effect({
            "trigger": "on_rest",
            "steps": [{"op": "restore", "health": 1}],
        }), [])
