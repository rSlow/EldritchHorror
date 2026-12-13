"""Тесты pydantic-моделей записей лога эффектов (`log_models.py`)."""

from __future__ import annotations

from django.test import TestCase
from pydantic import ValidationError

from apps.game.engine import effects, log_models


class LogModelTests(TestCase):
    """Записи лога — модели, union по `op` (как DSL шагов)."""

    def test_models_cover_all_ops(self):
        """На каждую операцию из effects.OPS есть модель записи лога."""
        model_ops = {
            model.model_fields["op"].default
            for model in log_models.LOG_MODELS
        }
        self.assertEqual(model_ops, set(effects.OPS))

    def test_unknown_op_rejected(self):
        """Неизвестный op не проходит дискриминированный union."""
        with self.assertRaises(ValidationError):
            log_models.EffectLogEntryAdapter.validate_python(
                {"op": "explode"}
            )

    def test_parse_nested_branch(self):
        """Вложенный branch парсится в модели записей."""
        entry = log_models.EffectLogEntryAdapter.validate_python({
            "op": "if",
            "condition_met": True,
            "branch": [{"op": "discard_self"}],
        })
        self.assertIsInstance(entry, log_models.IfLog)
        self.assertIsInstance(entry.branch[0], log_models.DiscardSelfLog)

    def test_move_aliases(self):
        """В JSON перемещение пишет ключи from/to (как раньше)."""
        entry = log_models.MoveLog(
            player_id=1, from_location="arkham", to_location="london"
        )
        data = entry.model_dump(by_alias=True)
        self.assertEqual(data["from"], "arkham")
        self.assertEqual(data["to"], "london")
