"""Тесты активных карт Мифа (engine/ongoing.py, жетоны, хуки триггеров)."""

from __future__ import annotations

import random

from django.test import TestCase

from apps.game.engine import (
    actions,
    ancients,
    effect_hooks,
    effects,
    mythos,
    ongoing,
    state,
)
from apps.game.engine.state_models import OngoingCard
from apps.game.models import Card, Game
from apps.users.models import User


class OngoingBase(TestCase):
    """Партия с минимальным state (мир, колоды) и помощники карт Мифа."""

    _ext = 79000

    def setUp(self):
        self.host = User.objects.create_user(email="ong@test.ru", password="x")
        self.game = Game.objects.create(
            code="ONG001", host=self.host, max_players=4)
        self.game.state = {
            "investigators": {},
            "doom": 15,
            "omen": 0,
            "gates": [],
            "monsters": [],
            "clues_on_board": [],
            "rumors": [],
            "processes": [],
            "world": {
                "arkham": {"id": "arkham", "name": "Аркхэм", "type": "city",
                           "decks": ["america"]},
                "tunguska": {"id": "tunguska", "name": "Тунгуска",
                             "type": "wild"},
                "heart-of-africa": {"id": "heart-of-africa",
                                    "name": "Сердце Африки", "type": "wild"},
                "space-8": {"id": "space-8", "name": "Клетка 8",
                            "type": "sea"},
                "space-17": {"id": "space-17", "name": "Клетка 17",
                             "type": "city"},
            },
        }
        self.game.save(update_fields=["state"])

    def make_mythos(self, name="Слух", *, kind="Процесс — слух", text="",
                    effect=None):
        type(self)._ext += 1
        data = {
            "meta": {"Признак": kind},
            "sides": [{"body_text": text}],
            "symbols": [],
        }
        return Card.objects.create(
            external_id=type(self)._ext, name=name, card_type="Карта Мифа",
            data=data, effect=effect or {})

    def update_state(self, **updates):
        self.game.state.update(updates)
        self.game.save(update_fields=["state"])

    def load_state(self):
        return state.load_game_state(self.game)

    def add_active(self, card, *, kind="Процесс — слух", location=""):
        st = self.load_state()
        entry = OngoingCard(
            card_id=card.id, name=card.name, kind=kind,
            location_id=location)
        if kind == "Процесс — слух":
            st.rumors.append(entry)
        else:
            st.processes.append(entry)
        state.save_game_state(self.game, st)
        return entry


class RumorLocationTests(OngoingBase):
    def _world(self):
        return self.load_state().world

    def test_number_location_to_space_id(self):
        card = self.make_mythos(
            text="В качестве контакта сыщик в локации 8 может поискать "
                 "загадочный остров ([Внимание]).")
        self.assertEqual(
            ongoing.parse_rumor_location(card, self._world()), "space-8")

    def test_named_location_tunguska(self):
        card = self.make_mythos(
            text="В качестве контакта сыщик в Тунгуске может поискать "
                 "образцы метеорита ([Внимание]).")
        self.assertEqual(
            ongoing.parse_rumor_location(card, self._world()), "tunguska")

    def test_named_location_two_words(self):
        card = self.make_mythos(
            text="В качестве контакта сыщик в Сердце Африки может поискать "
                 "символ ([Внимание]).")
        self.assertEqual(
            ongoing.parse_rumor_location(card, self._world()),
            "heart-of-africa")

    def test_dynamic_location_left_empty(self):
        card = self.make_mythos(
            text="В качестве контакта в локации с вратами сыщик может "
                 "изгнать тьму с ночного неба.")
        self.assertEqual(
            ongoing.parse_rumor_location(card, self._world()), "")

    def test_epic_monster_location_ignored(self):
        card = self.make_mythos(
            text="Когда эта карта входит в игру, выложите эпического "
                 "монстра в локацию 17.")
        self.assertEqual(
            ongoing.parse_rumor_location(card, self._world()), "")

    def test_no_contact_returns_empty(self):
        card = self.make_mythos(text="Сыщики не могут отдыхать.")
        self.assertEqual(
            ongoing.parse_rumor_location(card, self._world()), "")


class OngoingRegistrationTests(OngoingBase):
    def test_register_rumor_sets_location_and_enter_effect(self):
        card = self.make_mythos(
            name="Слух-1",
            text="В качестве контакта сыщик в локации 8 может искать остров.",
            effect={"trigger": "on_enter", "steps": [
                {"op": "place_card_token", "kind": "clue", "count": 2}]})
        entry = ongoing.register_ongoing(
            self.game, card, ongoing.RUMOR_KIND)
        self.assertEqual(entry.location_id, "space-8")
        self.assertEqual(entry.kind, ongoing.RUMOR_KIND)
        st = self.load_state()
        self.assertEqual(len(st.rumors), 1)
        self.assertEqual(st.rumors[0].tokens.clue, 2)
        self.assertEqual(st.processes, [])

    def test_register_process_and_multiple_active(self):
        r1 = self.make_mythos(
            name="Слух-1",
            text="В качестве контакта сыщик в Тунгуске может искать.")
        r2 = self.make_mythos(name="Слух-2")
        p1 = self.make_mythos(name="Процесс-1", kind="Процесс", effect={
            "trigger": "on_enter",
            "steps": [{"op": "modify_doom", "amount": 2}]})
        ongoing.register_ongoing(self.game, r1, ongoing.RUMOR_KIND)
        ongoing.register_ongoing(self.game, r2, ongoing.RUMOR_KIND)
        ongoing.register_ongoing(self.game, p1, ongoing.PROCESS_KIND)
        st = self.load_state()
        self.assertEqual([e.name for e in st.rumors],
                         ["Слух-1", "Слух-2"])
        self.assertEqual([e.name for e in st.processes], ["Процесс-1"])
        self.assertEqual(st.rumors[0].location_id, "tunguska")
        self.assertEqual(st.doom, 17)
        self.assertEqual(ongoing.count_ongoing(st, kind="rumor"), 2)
        self.assertEqual(ongoing.count_ongoing(st, kind="process"), 1)
        self.assertEqual(ongoing.count_ongoing(st), 3)

    def test_discard_ongoing_by_id_and_name(self):
        c1 = self.make_mythos(name="Слух-1")
        c2 = self.make_mythos(name="Слух-2")
        p1 = self.make_mythos(name="Процесс-1", kind="Процесс")
        ongoing.register_ongoing(self.game, c1, ongoing.RUMOR_KIND)
        ongoing.register_ongoing(self.game, c2, ongoing.RUMOR_KIND)
        ongoing.register_ongoing(self.game, p1, ongoing.PROCESS_KIND)
        removed = ongoing.discard_ongoing(self.game, card_id=c1.id)
        self.assertEqual(removed.card_id, c1.id)
        self.assertEqual(
            [e.card_id for e in self.load_state().rumors], [c2.id])
        removed = ongoing.discard_ongoing(self.game, name="Процесс-1")
        self.assertEqual(removed.card_id, p1.id)
        st = self.load_state()
        self.assertEqual(st.processes, [])
        self.assertIsNone(ongoing.discard_ongoing(self.game, card_id=99999))


class CardTokensTests(OngoingBase):
    def test_add_remove_count_tokens(self):
        card = self.make_mythos("Слух")
        self.add_active(card)
        st = self.load_state()
        self.assertEqual(ongoing.add_card_tokens(
            st, kind="clue", count=2, card_id=card.id), 2)
        ongoing.add_card_tokens(st, kind="health", count=1, card_id=card.id)
        ongoing.add_card_tokens(st, kind="sanity", count=2, card_id=card.id)
        self.assertEqual(ongoing.count_card_tokens(
            st, kind="clue", card_id=card.id), 2)
        self.assertEqual(ongoing.count_card_tokens(
            st, kind="health", card_id=card.id), 1)
        self.assertEqual(ongoing.remove_card_tokens(
            st, kind="clue", count=1, card_id=card.id), 1)
        self.assertEqual(ongoing.remove_card_tokens(
            st, kind="clue", all=True, card_id=card.id), 1)
        self.assertEqual(ongoing.count_card_tokens(
            st, kind="clue", card_id=card.id), 0)
        self.assertEqual(ongoing.add_card_tokens(
            st, kind="clue", card_id=99999), 0)

    def test_unknown_token_kind_raises(self):
        st = self.load_state()
        with self.assertRaises(ValueError):
            ongoing.add_card_tokens(st, kind="gold", card_id=1)

    def test_elder_tokens_on_rumors(self):
        c1 = self.make_mythos("Слух-1")
        c2 = self.make_mythos("Слух-2")
        self.add_active(c1)
        self.add_active(c2)
        st = self.load_state()
        ancients.add_elder_tokens(
            st, place="ongoing", card_id=c1.id, count=2)
        ancients.add_elder_tokens(
            st, place="ongoing", card_id=c2.id, count=1)
        self.assertEqual(ancients.count_elder_tokens(
            st, place="ongoing", card_id=c1.id), 2)
        self.assertEqual(ancients.count_elder_tokens(
            st, place="ongoing"), 3)
        self.assertEqual(ancients.remove_elder_tokens(
            st, place="ongoing", card_id=c1.id, count=1), 1)
        self.assertEqual(ancients.count_elder_tokens(
            st, place="ongoing"), 2)


class OngoingDslTests(OngoingBase):
    def test_validate_markup(self):
        effect = {
            "trigger": "on_rest",
            "steps": [
                {"op": "place_card_token", "kind": "clue"},
                {"op": "if",
                 "condition": {"type": "card_tokens_at_least",
                               "kind": "clue", "amount": 2,
                               "card_id": "$ctx.ongoing_card_id"},
                 "then": [
                     {"op": "discard_card_token", "kind": "clue", "count": 2},
                     {"op": "discard_ongoing"},
                 ]},
                {"op": "if",
                 "condition": {"type": "ongoing_at_least", "kind": "rumor",
                               "amount": 1},
                 "then": [{"op": "log", "message": "ok"}]},
            ],
        }
        self.assertEqual(effects.validate_effect(effect), [])

    def test_dsl_ops_on_active_card(self):
        card = self.make_mythos("Слух")
        self.add_active(card)
        ctx = {"ongoing_card_id": card.id}
        logs = effects.apply_steps(self.game, [
            {"op": "place_card_token", "kind": "clue", "count": 2},
            {"op": "place_card_token", "kind": "elder"},
            {"op": "discard_card_token", "kind": "clue", "count": 1},
        ], ctx)
        self.assertEqual(
            [entry.op for entry in logs],
            ["place_card_token", "place_card_token", "discard_card_token"])
        self.assertEqual(logs[0].placed, 2)
        self.assertEqual(logs[2].removed, 1)
        st = self.load_state()
        self.assertEqual(st.rumors[0].tokens.clue, 1)
        self.assertEqual(st.rumors[0].tokens.elder, 1)

    def test_dsl_elder_token_ongoing_place_and_discard(self):
        card = self.make_mythos("Слух")
        self.add_active(card)
        effects.apply_steps(self.game, [
            {"op": "place_elder_token", "place": "ongoing"},
            {"op": "place_elder_token", "place": "ongoing"},
            {"op": "discard_elder_token", "place": "ongoing", "count": 1},
        ], {"ongoing_card_id": card.id})
        st = self.load_state()
        self.assertEqual(st.rumors[0].tokens.elder, 1)

    def test_dsl_discard_ongoing_by_name_and_default(self):
        c1 = self.make_mythos("Слух-1")
        c2 = self.make_mythos("Слух-2")
        self.add_active(c1)
        self.add_active(c2)
        logs = effects.apply_steps(self.game, [
            {"op": "discard_ongoing", "name": "Слух-1"},
        ], {})
        self.assertTrue(logs[0].removed)
        self.assertEqual(
            [e.card_id for e in self.load_state().rumors], [c2.id])
        logs = effects.apply_steps(
            self.game, [{"op": "discard_ongoing"}],
            {"ongoing_card_id": c2.id})
        self.assertTrue(logs[0].removed)
        self.assertEqual(self.load_state().rumors, [])

    def test_conditions(self):
        c1 = self.make_mythos("Слух-1")
        c2 = self.make_mythos("Слух-2")
        self.add_active(c1)
        self.add_active(c2)
        st = self.load_state()
        st.rumors[0].tokens.clue = 2
        st.rumors[1].tokens.elder = 1
        state.save_game_state(self.game, st)
        ctx = {"ongoing_card_id": c1.id}
        self.assertTrue(effects.evaluate_condition(self.game, {
            "type": "ongoing_at_least", "kind": "rumor", "amount": 2}, ctx))
        self.assertFalse(effects.evaluate_condition(self.game, {
            "type": "ongoing_at_least", "kind": "process", "amount": 1},
            ctx))
        self.assertTrue(effects.evaluate_condition(self.game, {
            "type": "card_tokens_at_least", "kind": "clue", "amount": 2,
            "card_id": "$ctx.ongoing_card_id"}, ctx))
        self.assertFalse(effects.evaluate_condition(self.game, {
            "type": "card_tokens_at_least", "kind": "clue", "amount": 2,
            "card_id": c2.id}, ctx))
        # Без card_id — сумма по всем активным картам
        self.assertTrue(effects.evaluate_condition(self.game, {
            "type": "card_tokens_at_least", "kind": "elder",
            "amount": 1}, {}))
        self.assertTrue(effects.evaluate_condition(self.game, {
            "type": "elder_tokens_at_least", "place": "ongoing",
            "amount": 1}, {}))
        self.assertFalse(effects.evaluate_condition(self.game, {
            "type": "elder_tokens_at_least", "place": "ongoing",
            "amount": 1, "card_id": c1.id}, {}))


class OngoingTriggerTests(OngoingBase):
    def _make_inv(self, location="arkham"):
        return {
            "card_id": None, "name": "Test", "location_id": location,
            "health": 3, "max_health": 5, "sanity": 3, "max_sanity": 5,
            "skills": {"Знания": 2, "Общение": 3, "Внимание": 2,
                       "Сила": 2, "Воля": 2},
            "skill_modifiers": {"Знания": 0, "Общение": 0, "Внимание": 0,
                                "Сила": 0, "Воля": 0},
            "inventory": {"assets": [], "spells": [], "artifacts": [],
                          "conditions": [], "tickets": [], "clues": [],
                          "focus": []},
            "defeated": False, "delayed": False,
        }

    def test_apply_ongoing_trigger_each_card_own_tokens(self):
        c1 = self.make_mythos("Слух-1", effect={
            "trigger": "on_rest",
            "steps": [{"op": "place_card_token", "kind": "clue"}]})
        c2 = self.make_mythos("Слух-2", effect={
            "trigger": "on_rest",
            "steps": [{"op": "place_card_token", "kind": "clue"}]})
        self.add_active(c1)
        self.add_active(c2)
        runs = effect_hooks.apply_ongoing_trigger(
            self.game, "on_rest", ctx=effects.EffectContext(player_id=1))
        self.assertEqual(len(runs), 2)
        st = self.load_state()
        self.assertEqual(st.rumors[0].tokens.clue, 1)
        self.assertEqual(st.rumors[1].tokens.clue, 1)

    def test_apply_ongoing_trigger_card_filter(self):
        c1 = self.make_mythos("Слух-1", effect={
            "trigger": "on_rest",
            "steps": [{"op": "place_card_token", "kind": "clue"}]})
        c2 = self.make_mythos("Слух-2", effect={
            "trigger": "on_rest",
            "steps": [{"op": "place_card_token", "kind": "clue"}]})
        self.add_active(c1)
        self.add_active(c2)
        effect_hooks.apply_ongoing_trigger(
            self.game, "on_rest", card_id=c1.id)
        st = self.load_state()
        self.assertEqual(st.rumors[0].tokens.clue, 1)
        self.assertEqual(st.rumors[1].tokens.clue, 0)

    def test_resolve_mythos_registers_rumor_and_enters(self):
        card = self.make_mythos(
            name="Растущее безумие",
            text="В качестве контакта сыщик в локации 8 может искать "
                 "загадочный остров ([Внимание]).",
            effect={"trigger": "on_enter", "steps": [
                {"op": "place_card_token", "kind": "clue", "count": 2}]})
        self.update_state(
            mythos_deck=[{"card_id": card.id, "name": card.name}],
            mythos_index=0)
        res = mythos.resolve_mythos(self.game, rng=random.Random(1))
        self.assertEqual(res.card.name, "Растущее безумие")
        st = self.load_state()
        self.assertEqual(len(st.rumors), 1)
        self.assertEqual(st.rumors[0].location_id, "space-8")
        self.assertEqual(st.rumors[0].tokens.clue, 2)

    def test_open_gate_triggers_ongoing(self):
        card = self.make_mythos("Процесс", kind="Процесс", effect={
            "trigger": "on_gate_open",
            "steps": [{"op": "place_card_token", "kind": "sanity"}]})
        self.add_active(card, kind="Процесс")
        mythos.open_gate(self.game, "arkham", rng=random.Random(1))
        st = self.load_state()
        self.assertEqual(len(st.gates), 1)
        self.assertEqual(st.processes[0].tokens.sanity, 1)

    def test_do_rest_triggers_ongoing(self):
        card = self.make_mythos("Кошмарные сны", effect={
            "trigger": "on_rest",
            "steps": [{"op": "place_card_token", "kind": "clue"}]})
        self.add_active(card)
        pid = 1
        self.update_state(investigators={str(pid): self._make_inv()})
        actions.do_rest(self.game, pid)
        st = self.load_state()
        self.assertEqual(st.rumors[0].tokens.clue, 1)
        self.assertEqual(st.investigators[pid].health, 4)

    def test_do_acquire_triggers_ongoing(self):
        card = self.make_mythos("Отвратительная удача", kind="Процесс",
                                effect={
            "trigger": "on_acquire",
            "steps": [{"op": "place_card_token", "kind": "clue"}]})
        self.add_active(card, kind="Процесс")
        pid = 1
        self.update_state(
            investigators={str(pid): self._make_inv()},
            asset_reserve=[], asset_deck={"cards": [], "discard": []})
        actions.do_acquire(self.game, pid, rng=random.Random(1))
        st = self.load_state()
        self.assertEqual(st.processes[0].tokens.clue, 1)



