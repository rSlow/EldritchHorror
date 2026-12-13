"""Тесты API-моделей (схемы запросов/ответов)."""

from __future__ import annotations

from django.test import TestCase

from apps.game.api import (
    GameStateOut,
    MythosConfig,
    MythosRequirements,
)


class ApiModelTests(TestCase):
    def test_mythos_config_defaults_and_override(self):
        """MythosConfig: этапы/цвета по умолчанию + присланные значения."""
        config = MythosConfig.model_validate({
            "stage_1": {
                "green": {"easy": 1, "normal": 2, "hard": 3},
                "yellow": {"easy": 0, "normal": 1, "hard": 0},
            },
        })
        self.assertEqual(config.stage_1.green.normal, 2)
        self.assertEqual(config.stage_1.yellow.normal, 1)
        self.assertEqual(config.stage_2.green.easy, 0)
        dumped = config.model_dump()
        self.assertIn("stage_3", dumped)
        self.assertIn("blue", dumped["stage_1"])

    def test_mythos_requirements_keeps_stage_keys(self):
        """MythosRequirements: dict этап → цвета, без лишних null-полей."""
        req = MythosRequirements.model_validate({
            "stage_1": {"green": 1, "yellow": 2, "blue": 1},
        })
        self.assertEqual(req.root["stage_1"].yellow, 2)
        self.assertEqual(
            req.model_dump(),
            {"stage_1": {"green": 1, "yellow": 2, "blue": 1}},
        )

    def test_game_state_out_parses_turn(self):
        """GameStateOut.turn — модель TurnState, state — JSON-граница."""
        out = GameStateOut.model_validate({
            "state": {"doom": 5},
            "turn": {"phase": "action", "active_player_id": 1,
                     "actions_done": ["rest"]},
            "current_round": 1,
            "current_phase": "action",
        })
        self.assertEqual(out.turn.active_player_id, 1)
        self.assertEqual(out.turn.actions_done, ["rest"])
        self.assertEqual(out.state["doom"], 5)
