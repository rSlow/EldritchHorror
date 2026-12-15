"""Тесты личных историй (engine/personal.py, DSL, жетоны)."""

from __future__ import annotations

from django.test import TestCase

from apps.game.engine import effects, personal, state
from apps.game.models import Card, Expansion, Game
from apps.users.models import User


class PersonalBase(TestCase):
    def setUp(self):
        self.host = User.objects.create_user(email="per@test.ru", password="x")
        self.game = Game.objects.create(
            code="PER001", host=self.host, max_players=4)
        self.exp = Expansion.objects.create(
            code="mon", name="Маски Ньярлатхотепа")
        self.game.expansions.add(self.exp)
        self.sheet = Card.objects.create(
            external_id=82001, name="Валентино Ривас",
            card_type="Лист сыщика", expansion=self.exp, data={}, effect={})
        self.reward = Card.objects.create(
            external_id=82002, name="Золотой человек",
            card_type="Награда или последствие", expansion=self.exp,
            data={"sides": [
                {"subtitle": "Награда", "title": "Золотой человек",
                 "text": ["Вы можете хранить ресурсы…"]},
                {"subtitle": "Последствие", "title": "Такой же, как все",
                 "text": ["Взяв эту карту, ухудшите [Общение]."]},
            ]}, effect={})
        self.task = Card.objects.create(
            external_id=82003, name="Благотворительность",
            card_type="Личное задание", expansion=self.exp,
            data={"sides": [
                {"subtitle": "Личное задание",
                 "investigator": "Валентино Ривас",
                 "role": "Богатый меценат",
                 "task": "Задание: Благотворительность",
                 "title": "Благотворительность"},
                {"title": "Благотворительность",
                 "text": ["Всякий раз, когда вы используете действие…"],
                 "outcomes": [
                     {"kind": "good", "label": "Награда",
                      "name": "Золотой человек",
                      "card_id": self.reward.id},
                     {"kind": "bad", "label": "Последствие",
                      "name": "Такой же, как все",
                      "card_id": self.reward.id},
                 ]},
            ]}, effect={})
        self.game.state = {
            "investigators": {"1": {
                "card_id": self.sheet.id, "name": "Валентино Ривас",
                "location_id": "arkham", "health": 5, "max_health": 5,
                "sanity": 5, "max_sanity": 5, "skills": {},
                "skill_modifiers": {}, "inventory": {},
            }},
            "world": {"arkham": {"id": "arkham", "name": "Аркхэм",
                                 "type": "city"}},
        }
        self.game.save(update_fields=["state"])

    def load_state(self):
        return state.load_game_state(self.game)


class PersonalTests(PersonalBase):
    def test_task_info(self):
        info = personal.task_info(self.task)
        self.assertEqual(info["investigator"], "Валентино Ривас")
        self.assertEqual(info["role"], "Богатый меценат")
        self.assertEqual(info["title"], "Благотворительность")
        self.assertEqual(info["reward"]["name"], "Золотой человек")
        self.assertEqual(info["consequence"]["name"], "Такой же, как все")

    def test_find_task_card_uses_expansions(self):
        found = personal.find_task_card(self.game, "Валентино Ривас")
        self.assertEqual(found.id, self.task.id)
        self.game.expansions.clear()
        other = Expansion.objects.create(code="core", name="Базовая игра")
        self.game.expansions.add(other)
        self.assertIsNone(
            personal.find_task_card(self.game, "Валентино Ривас"))

    def test_assign_all_personal_stories(self):
        result = personal.assign_all_personal_stories(self.game)
        self.assertEqual(len(result), 1)
        pid, story = result[0]
        self.assertEqual(pid, 1)
        self.assertEqual(story.card_id, self.task.id)
        self.assertEqual(story.name, "Благотворительность")
        self.assertEqual(story.investigator_name, "Валентино Ривас")
        self.assertEqual(story.outcome_card_id, self.reward.id)
        st = self.load_state()
        self.assertEqual(
            st.investigators[1].personal_story.card_id, self.task.id)
        # повторно не переназначает
        self.assertEqual(
            personal.assign_all_personal_stories(self.game), [])

    def test_resolve_reward_and_consequence(self):
        personal.assign_all_personal_stories(self.game)
        story = personal.resolve_personal_story(self.game, 1, "reward")
        self.assertEqual(story.outcome_kind, "reward")
        self.assertEqual(story.outcome_name, "Золотой человек")
        story = personal.resolve_personal_story(
            self.game, 1, "consequence")
        self.assertEqual(story.outcome_kind, "consequence")
        self.assertEqual(story.outcome_name, "Такой же, как все")
        self.assertIsNone(
            personal.resolve_personal_story(self.game, 99, "reward"))

    def test_personal_tokens(self):
        personal.assign_all_personal_stories(self.game)
        st = self.load_state()
        self.assertEqual(
            personal.add_personal_tokens(st, 1, kind="elder", count=3), 3)
        self.assertEqual(
            personal.count_personal_tokens(st, 1, kind="elder"), 3)
        self.assertEqual(personal.remove_personal_tokens(
            st, 1, kind="elder", count=1), 1)
        self.assertEqual(personal.remove_personal_tokens(
            st, 1, kind="elder", all=True), 2)
        self.assertEqual(
            personal.count_personal_tokens(st, 1, kind="elder"), 0)
        with self.assertRaises(ValueError):
            personal.add_personal_tokens(st, 1, kind="gold")

    def test_dsl_personal_tokens_and_resolve(self):
        effect = {
            "trigger": "on_play",
            "steps": [
                {"op": "place_card_token", "kind": "elder",
                 "scope": "personal"},
                {"op": "if",
                 "condition": {"type": "card_tokens_at_least",
                               "kind": "elder", "scope": "personal",
                               "amount": 1},
                 "then": [
                     {"op": "discard_card_token", "kind": "elder",
                      "scope": "personal", "all": True},
                     {"op": "resolve_personal_story", "outcome": "reward"},
                 ]},
                {"op": "if",
                 "condition": {"type": "personal_story_resolved",
                               "outcome": "reward"},
                 "then": [{"op": "log", "message": "ok"}]},
            ],
        }
        self.assertEqual(effects.validate_effect(effect), [])
        personal.assign_all_personal_stories(self.game)
        effects.apply_steps(self.game, [
            {"op": "place_card_token", "kind": "elder",
             "scope": "personal"},
            {"op": "place_card_token", "kind": "elder",
             "scope": "personal"},
            {"op": "discard_card_token", "kind": "elder",
             "scope": "personal", "count": 1},
        ], {"player_id": 1})
        st = self.load_state()
        self.assertEqual(st.investigators[1].personal_story.tokens.elder, 1)
        logs = effects.apply_steps(self.game, [
            {"op": "resolve_personal_story", "outcome": "consequence"},
        ], {"player_id": 1})
        self.assertTrue(logs[0].applied)
        st = self.load_state()
        self.assertEqual(
            st.investigators[1].personal_story.outcome_kind, "consequence")
        self.assertTrue(effects.evaluate_condition(self.game, {
            "type": "personal_story_resolved", "outcome": "consequence"},
            {"player_id": 1}))
        self.assertTrue(effects.evaluate_condition(self.game, {
            "type": "card_tokens_at_least", "kind": "elder",
            "scope": "personal", "amount": 1}, {"player_id": 1}))

