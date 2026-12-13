"""Интеграционные тесты игровых эндпоинтов API."""

from __future__ import annotations

import json

from django.test import Client, TestCase
from ninja_jwt.tokens import AccessToken

from apps.game.engine import phases
from apps.game.models import Game, Player
from apps.users.models import User


class ApiTestBase(TestCase):
    def setUp(self):
        self.client = Client()
        self.host = User.objects.create_user(email="api_host@test.ru", password="x")
        self.game = Game.objects.create(code="API001", host=self.host, max_players=4)
        self.players = []
        for i in range(2):
            u = User.objects.create_user(email=f"api{i}@test.ru", password="x")
            p = Player.objects.create(game=self.game, user=u, seat_order=i)
            self.players.append(p)
        self.game.lead_investigator = self.players[0]
        self.game.current_round = 1
        self.game.status = Game.Status.IN_PROGRESS
        self.game.state = {
            "investigators": {
                str(self.players[0].id): self._inv("arkham"),
                str(self.players[1].id): self._inv("arkham"),
            },
            "monsters": [],
        }
        self.game.save()
        phases.init_turn(self.game)
        self.game.save()

    def _inv(self, location):
        return {
            "card_id": None, "name": "Test", "location_id": location,
            "health": 3, "max_health": 5, "sanity": 3, "max_sanity": 5,
            "skills": {"Знания": 2, "Общение": 3, "Внимание": 2, "Сила": 3, "Воля": 3},
            "skill_modifiers": {"Знания": 0, "Общение": 0, "Внимание": 0, "Сила": 0, "Воля": 0},
            "inventory": {"assets": [], "spells": [], "artifacts": [],
                          "conditions": [], "tickets": [{"transport": "train"}], "clues": [{"location_id": ""}]*2,
                          "focus": []},
            "defeated": False, "delayed": False, "local_actions_used": [],
        }

    def auth(self, idx):
        token = str(AccessToken.for_user(self.players[idx].user))
        return {"HTTP_AUTHORIZATION": f"Bearer {token}"}

    def post(self, url, data, idx):
        return self.client.post(url, data=json.dumps(data),
                                content_type="application/json", **self.auth(idx))

    def get(self, url, idx):
        return self.client.get(url, **self.auth(idx))


class StateApiTests(ApiTestBase):
    def test_get_state(self):
        r = self.get("/api/game/games/API001/state", 0)
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertIn("state", body)
        self.assertIn("turn", body)
        self.assertEqual(body["turn"]["phase"], "action")

    def test_state_requires_member(self):
        outsider = User.objects.create_user(email="out@test.ru", password="x")
        token = str(AccessToken.for_user(outsider))
        r = self.client.get("/api/game/games/API001/state",
                            HTTP_AUTHORIZATION=f"Bearer {token}")
        self.assertEqual(r.status_code, 403)


class ActionApiTests(ApiTestBase):
    def test_rest_action(self):
        r = self.post("/api/game/games/API001/action",
                      {"action": "rest", "payload": {}}, 0)
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual(body["action"], "rest")
        self.assertEqual(body["health_restored"], 1)

    def test_action_out_of_turn(self):
        r = self.post("/api/game/games/API001/action",
                      {"action": "rest", "payload": {}}, 1)
        self.assertEqual(r.status_code, 400)

    def test_action_invalid_payload_rejected(self):
        """Опечатка в ключе payload ловится Ninja (422), а не игнорируется."""
        r = self.post("/api/game/games/API001/action",
                      {"action": "rest",
                       "payload": {"enter_dreamland": True}}, 0)
        self.assertEqual(r.status_code, 422)

    def test_trade_payload_requires_target(self):
        """Без to_player_id Ninja возвращает 422 (раньше был KeyError → 500)."""
        r = self.post("/api/game/games/API001/action",
                      {"action": "trade", "payload": {"items": []}}, 0)
        self.assertEqual(r.status_code, 422)

    def test_pass_turn(self):
        r = self.post("/api/game/games/API001/pass", {}, 0)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["active_player_id"], self.players[1].id)


class LocalMoveApiTests(ApiTestBase):
    def test_local_move(self):
        self.game.state["world"] = {
            "cairo": {"id": "cairo", "type": "city"},
            "pyramids": {"id": "pyramids", "type": "wild"},
        }
        self.game.state["investigators"][str(self.players[0].id)]["location_id"] = "cairo"
        self.game.save()
        r = self.post("/api/game/games/API001/local-move",
                      {"to_location": "pyramids"}, 0)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["to"], "pyramids")

    def test_local_move_not_local_path(self):
        r = self.post("/api/game/games/API001/local-move",
                      {"to_location": "tokyo"}, 0)
        self.assertEqual(r.status_code, 400)


class CombatApiTests(ApiTestBase):
    def test_combat(self):
        self.game.state["monsters"] = [{
            "token_id": 1, "name": "Гуль", "location_id": "arkham",
            "toughness": 1, "current_health": 0,
            "horror": None, "damage": {"skill": "Сила", "modifier": 0, "amount": 1},
            "epic": False, "abilities": [],
        }]
        self.game.save()
        r = self.post("/api/game/games/API001/combat", {"token_id": 1}, 0)
        self.assertEqual(r.status_code, 200)
        self.assertIn("monster_defeated", r.json())


class LeadApiTests(ApiTestBase):
    def test_transfer_lead(self):
        r = self.post("/api/game/games/API001/lead",
                      {"to_player_id": self.players[1].id}, 0)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["lead_investigator_id"], self.players[1].id)

    def test_transfer_lead_not_lead(self):
        r = self.post("/api/game/games/API001/lead",
                      {"to_player_id": self.players[0].id}, 1)
        self.assertEqual(r.status_code, 400)
