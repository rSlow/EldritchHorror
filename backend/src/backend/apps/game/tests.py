"""Тесты машины фаз и ходов (phases.py).

Проверяем порядок хода от ведущего, регистрацию действий (2 разных,
без повторов), переходы ход → фаза → раунд и передачу жетона.
"""

from __future__ import annotations

from django.test import TestCase

from apps.game import phases
from apps.game.models import Game, Player
from apps.users.models import User


class PhasesTestBase(TestCase):
    """Общая подготовка: игра с 3 игроками и заданной рассадкой."""

    def setUp(self):
        self.host = User.objects.create_user(email="host@test.ru", password="x")
        self.game = Game.objects.create(
            code="TEST01", host=self.host, max_players=4
        )
        self.players = []
        for i in range(3):
            u = User.objects.create_user(email=f"p{i}@test.ru", password="x")
            p = Player.objects.create(game=self.game, user=u, seat_order=i)
            self.players.append(p)
        # Ведущий — первый по рассадке; как в start_game — идёт раунд 1
        self.game.lead_investigator = self.players[0]
        self.game.current_round = 1
        self.game.save(update_fields=["lead_investigator", "current_round"])


class TurnOrderTests(PhasesTestBase):
    def test_turn_order_starts_from_lead(self):
        order = phases.turn_order(self.game)
        self.assertEqual([p.id for p in order], [p.id for p in self.players])

    def test_turn_order_wraps_from_lead(self):
        # Ведущий — второй игрок: порядок должен начинаться с него
        self.game.lead_investigator = self.players[1]
        self.game.save(update_fields=["lead_investigator"])
        order = phases.turn_order(self.game)
        expected = [self.players[1].id, self.players[2].id, self.players[0].id]
        self.assertEqual([p.id for p in order], expected)

    def test_next_player_wraps(self):
        nxt = phases.next_player(self.game, self.players[2].id)
        self.assertEqual(nxt.id, self.players[0].id)


class ActionPhaseTests(PhasesTestBase):
    def setUp(self):
        super().setUp()
        phases.init_turn(self.game)

    def test_init_turn_sets_lead_active(self):
        turn = phases.get_turn_state(self.game)
        self.assertEqual(turn["phase"], phases.PHASE_ACTION)
        self.assertEqual(turn["active_player_id"], self.players[0].id)

    def test_register_two_different_actions(self):
        pid = self.players[0].id
        phases.register_action(self.game, pid, "travel")
        phases.register_action(self.game, pid, "rest")
        self.assertEqual(phases.actions_left(self.game), 0)

    def test_cannot_repeat_action(self):
        pid = self.players[0].id
        phases.register_action(self.game, pid, "travel")
        with self.assertRaises(phases.PhaseError):
            phases.register_action(self.game, pid, "travel")

    def test_cannot_exceed_two_actions(self):
        pid = self.players[0].id
        phases.register_action(self.game, pid, "travel")
        phases.register_action(self.game, pid, "rest")
        with self.assertRaises(phases.PhaseError):
            phases.register_action(self.game, pid, "trade")

    def test_cannot_act_out_of_turn(self):
        with self.assertRaises(phases.PhaseError):
            phases.register_action(self.game, self.players[1].id, "travel")


class AdvanceTests(PhasesTestBase):
    def setUp(self):
        super().setUp()
        phases.init_turn(self.game)

    def test_advance_turn_passes_to_next(self):
        phases.advance_turn(self.game)
        turn = phases.get_turn_state(self.game)
        self.assertEqual(turn["active_player_id"], self.players[1].id)
        self.assertIn(self.players[0].id, turn["passed"])

    def test_all_passed_moves_to_encounter(self):
        for _ in range(3):
            phases.advance_turn(self.game)
        turn = phases.get_turn_state(self.game)
        self.assertEqual(turn["phase"], phases.PHASE_ENCOUNTER)
        self.assertEqual(turn["active_player_id"], self.players[0].id)
        self.assertEqual(turn["passed"], [])

    def test_full_round_returns_to_action(self):
        # 3 хода в действиях + 3 в контактах + 3 в мифе = новый раунд
        for _ in range(9):
            phases.advance_turn(self.game)
        turn = phases.get_turn_state(self.game)
        self.assertEqual(turn["phase"], phases.PHASE_ACTION)
        self.assertEqual(self.game.current_round, 2)


class TransferLeadTests(PhasesTestBase):
    def test_transfer_lead(self):
        phases.transfer_lead(self.game, self.players[2].id)
        self.assertEqual(self.game.lead_investigator_id, self.players[2].id)

    def test_transfer_lead_unknown_player(self):
        with self.assertRaises(phases.PhaseError):
            phases.transfer_lead(self.game, 999999)
