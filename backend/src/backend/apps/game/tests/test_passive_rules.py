"""Тесты блока 6: пассивные правила Мифа, Сизигия и связки Ми-го.

Покрытие:
- 3192 «Земля содрогнётся»: `replace_doom_increase` заменяет повышение
  безысходности вложенными шагами (`effects._op_modify_doom`);
- 3024 «Под наблюдением» (`forbid_rest`) — `actions.do_rest` запрещён;
- 3040 «Таинственное сияние» (`forbid_close_gate`) — `close_gate` запрещён;
- 3043 «Тайны прошлого» (`forbid_expedition`) — экспедиционный контакт
  недоступен;
- Сизигия: `awaken_ancient` переворачивает лист (идемпотентно),
  `effect_hooks.apply_mythos_end` без разметки — пустой список.
"""

from __future__ import annotations

import io
import json
import random

from django.test import TestCase

from apps.game.engine import (
    actions,
    effect_hooks,
    effects,
    encounters,
    mysteries,
    mythos,
    ongoing,
    state,
)
from apps.game.engine.state import EncounterDeck
from apps.game.models import Card, Game
from apps.users.models import User


class PassiveRulesBase(TestCase):
    """Общая база: партия, один сыщик в Аркхэме, doom=15."""

    _ext = 95000

    def setUp(self):
        self.host = User.objects.create_user(email="pr@test.ru", password="x")
        self.game = Game.objects.create(
            code="PR001", host=self.host, max_players=4)
        self.game.state = {
            "investigators": {"1": self._inv("arkham")},
            "doom": 15,
            "omen": 0,
            "gates": [],
            "monsters": [],
            "clues_on_board": [],
            "rumors": [],
            "processes": [],
            "expedition": {},
            "ancient_awakened": False,
            "mysteries": {"required": 3, "solved": [], "current": None,
                          "final_active": False},
            "turn": {"phase": "action", "active_player_id": 1,
                     "actions_done": [], "passed": []},
            "world": {
                "arkham": {"id": "arkham", "name": "Аркхэм", "type": "city",
                           "decks": ["america"]},
                "space-4": {"id": "space-4", "name": "Клетка 4",
                            "type": "wild", "decks": ["general"]},
            },
        }
        self.game.save(update_fields=["state"])

    def _inv(self, location):
        return {
            "card_id": None, "name": "Test", "location_id": location,
            "health": 3, "max_health": 5, "sanity": 3, "max_sanity": 5,
            "skills": {"Знания": 2, "Общение": 2, "Внимание": 2,
                       "Сила": 2, "Воля": 2},
            "skill_modifiers": {"Знания": 0, "Общение": 0, "Внимание": 0,
                                "Сила": 0, "Воля": 0},
            "inventory": {"assets": [], "spells": [], "artifacts": [],
                          "conditions": [], "tickets": [],
                          "clues": [{"location_id": ""}] * 2, "focus": []},
            "defeated": False, "delayed": False, "local_actions_used": [],
        }

    def inv(self):
        return self.game.state["investigators"]["1"]

    def make_mythos(self, effect, name="Процесс"):
        """Карта Мифа («Процесс — слух») с заданной разметкой эффекта."""
        type(self)._ext += 1
        return Card.objects.create(
            external_id=type(self)._ext, name=name, card_type="Карта Мифа",
            data={"meta": {"Признак": "Процесс — слух"},
                  "sides": [{"body_text": ""}], "symbols": []},
            effect=effect)

    def activate(self, card):
        """Сделать карту активной картой Мифа (`state.processes`)."""
        ongoing.register_ongoing(self.game, card, ongoing.PROCESS_KIND)
        return card

    def passive_card(self, *steps, **extra):
        """Активная карта Мифа с пассивной стороной из шагов `steps`."""
        effect = {"trigger": "passive", "steps": list(steps)}
        effect.update(extra)
        return self.activate(self.make_mythos(effect))


class ReplaceDoomIncreaseTests(PassiveRulesBase):
    """3192 «Земля содрогнётся»: вместо повышения doom — шаги правила."""

    def _rule_card(self):
        return self.passive_card({
            "op": "replace_doom_increase",
            "steps": [{"op": "gain", "target": "self", "clues": 1}],
        })

    def test_increase_replaced_by_nested_steps(self):
        self._rule_card()
        logs = effects.apply_steps(
            self.game, [{"op": "modify_doom", "amount": 1}],
            {"player_id": 1, "location": "arkham"})
        self.assertEqual(self.game.state["doom"], 15)
        self.assertEqual(len(self.inv()["inventory"]["clues"]), 3)
        self.assertTrue(logs[0].replaced)
        self.assertTrue(logs[0].log)

    def test_decrease_not_replaced(self):
        self._rule_card()
        logs = effects.apply_steps(
            self.game, [{"op": "modify_doom", "amount": -1}],
            {"player_id": 1, "location": "arkham"})
        self.assertEqual(self.game.state["doom"], 14)
        self.assertFalse(logs[0].replaced)
        self.assertEqual(len(self.inv()["inventory"]["clues"]), 2)

    def test_without_rule_doom_increases(self):
        logs = effects.apply_steps(
            self.game, [{"op": "modify_doom", "amount": 1}])
        self.assertEqual(self.game.state["doom"], 16)
        self.assertFalse(logs[0].replaced)


class ForbidRestTests(PassiveRulesBase):
    """3024 «Под наблюдением»: сыщики не могут отдыхать."""

    def test_rest_forbidden_by_passive(self):
        self.passive_card({"op": "forbid_rest"})
        with self.assertRaises(actions.ActionError):
            actions.do_rest(self.game, 1)

    def test_rest_allowed_without_passive(self):
        actions.do_rest(self.game, 1)
        self.assertEqual(self.inv()["health"], 4)


class ForbidCloseGateTests(PassiveRulesBase):
    """3040 «Таинственное сияние»: врата не могут быть закрыты."""

    def test_close_gate_forbidden(self):
        self.passive_card({"op": "forbid_close_gate"})
        logs = effects.apply_steps(
            self.game, [{"op": "close_gate", "location": "arkham"}])
        self.assertTrue(logs[0].forbidden)

    def test_close_gate_allowed_without_passive(self):
        logs = effects.apply_steps(
            self.game, [{"op": "close_gate", "location": "arkham"}])
        self.assertFalse(logs[0].forbidden)


class MythosPassiveMarkupTests(PassiveRulesBase):
    """Реальные пассивные карты Мифа из `core.json`: 3024 и 3040."""

    def _load(self, ext_id: int) -> dict:
        """Разметка карты из `data/effects/core.json`."""
        data = json.load(io.open("data/effects/core.json", encoding="utf-8"))
        return data[str(ext_id)]

    def test_3024_real_markup_forbids_rest_and_discards_on_reckoning(self):
        card = self.activate(
            self.make_mythos(self._load(3024), name="Под наблюдением"))
        with self.assertRaises(actions.ActionError):
            actions.do_rest(self.game, 1)
        self.assertEqual(
            [p["card_id"] for p in self.game.state["processes"]], [card.id])
        effect_hooks.apply_reckoning(self.game, rng=random.Random(1))
        self.assertEqual(self.game.state["processes"], [])

    def test_3040_real_markup_forbids_close_gate(self):
        self.activate(
            self.make_mythos(self._load(3040), name="Таинственное сияние"))
        logs = effects.apply_steps(
            self.game, [{"op": "close_gate", "location": "arkham"}])
        self.assertTrue(logs[0].forbidden)

    def test_3043_real_markup_forbids_expedition(self):
        self.activate(
            self.make_mythos(self._load(3043), name="Тайны прошлого"))
        self.assertTrue(
            effect_hooks.ongoing_has_passive_op(self.game, "forbid_expedition"))


class ForbidExpeditionTests(PassiveRulesBase):
    """3043 «Тайны прошлого»: нельзя разыгрывать экспедиционные контакты."""

    def _expedition_location(self):
        self.game.state["expedition"] = {"location_id": "space-4"}
        self.game.state["investigators"]["1"]["location_id"] = "space-4"
        self.game.save(update_fields=["state"])

    def test_expedition_removed_when_forbidden(self):
        self._expedition_location()
        self.passive_card({"op": "forbid_expedition"})
        kinds = [e.kind for e in encounters.available_encounters(self.game, 1)]
        self.assertNotIn("expedition", kinds)

    def test_expedition_available_without_passive(self):
        self._expedition_location()
        kinds = [e.kind for e in encounters.available_encounters(self.game, 1)]
        self.assertIn("expedition", kinds)


class SearchAmbushTests(PassiveRulesBase):
    """3100 «Тщательно оберегаемые секреты»: засада вместо поиска."""

    def _setup(self):
        card = Card.objects.create(
            external_id=99701, name="Поисковый контакт",
            card_type="Поисковый контакт", effect={},
            data={"sides": [{"side": 0, "zones": []}]})
        self.game.state["encounter_decks"] = {
            "search": {"cards": [card.id], "discard": []}}
        self.game.state["clues_on_board"] = [{"location_id": "arkham"}]
        self.game.save(update_fields=["state"])
        return card

    def test_ambush_instead_of_search_contact(self):
        card = self._setup()
        self.passive_card({"op": "search_ambush"})
        res = encounters.resolve_encounter(self.game, 1, "search")
        self.assertTrue(res.ambushed)
        self.assertIsNone(res.card)
        self.assertTrue(res.log)
        st = state.load_game_state(self.game)
        self.assertEqual(st.encounter_decks[EncounterDeck.SEARCH].cards,
                         [card.id])

    def test_search_contact_without_passive(self):
        card = self._setup()
        res = encounters.resolve_encounter(self.game, 1, "search")
        self.assertFalse(res.ambushed)
        self.assertEqual(res.card.id, card.id)


class AwakenAncientStepTests(PassiveRulesBase):
    """Сизигия: `awaken_ancient` переворачивает лист Древнего."""

    def test_awaken_ancient_sets_flag(self):
        logs = effects.apply_steps(self.game, [{"op": "awaken_ancient"}])
        self.assertTrue(logs[0].awakened)
        self.assertTrue(self.game.state["ancient_awakened"])

    def test_awaken_is_idempotent(self):
        self.assertTrue(mythos.awaken(self.game))
        self.assertFalse(mythos.awaken(self.game))
        logs = effects.apply_steps(self.game, [{"op": "awaken_ancient"}])
        self.assertFalse(logs[0].awakened)


class MythosEndTriggerTests(PassiveRulesBase):
    """`effect_hooks.apply_mythos_end` без разметки — пустой список."""

    def test_apply_mythos_end_without_effects(self):
        self.assertEqual(effect_hooks.apply_mythos_end(self.game), [])


class AdventureInsteadMysteryTests(PassiveRulesBase):
    """Ми-го: приключение вместо новой тайны (`adventure_instead_of_mystery`)."""

    SERIES = "Дыра во вселенной"

    def _setup_ancient(self):
        type(self)._ext += 1
        ancient = Card.objects.create(
            external_id=type(self)._ext, name="Ми-го",
            card_type="Лист Древнего", data={},
            effect={"front": {"adventure_instead_of_mystery": {
                "series": self.SERIES, "stage": "I", "after_solved": 2}}})
        self.game.ancient = ancient
        self.game.save(update_fields=["ancient"])
        return ancient

    def _make_adventure(self):
        type(self)._ext += 1
        name = f"{self.SERIES} — I"
        return Card.objects.create(
            external_id=type(self)._ext, name=name,
            card_type="Приключение",
            data={"sides": [{"title": name, "deck": name, "stage": "I",
                             "text": ["текст"]}]},
            effect={})

    def _set_solved(self, solved):
        self.game.state["mysteries"]["solved"] = [
            {"card_id": cid, "name": f"Тайна {cid}"} for cid in solved]
        self.game.save(update_fields=["state"])

    def test_rule_read_from_ancient_sheet(self):
        self._setup_ancient()
        rule = mysteries.adventure_instead_rule(self.game)
        self.assertIsNotNone(rule)
        self.assertEqual(rule.series, self.SERIES)
        self.assertEqual(rule.after_solved, 2)

    def test_no_rule_without_ancient(self):
        self.assertIsNone(mysteries.adventure_instead_rule(self.game))

    def test_adventure_opened_instead_of_mystery(self):
        self._setup_ancient()
        card = self._make_adventure()
        self._set_solved([1, 2])
        logs = effects.apply_steps(
            self.game, [{"op": "advance_mystery", "amount": 1}])
        self.assertIsNone(logs[0].card_id)
        self.assertEqual(logs[0].adventure_card_id, card.id)
        self.assertEqual(logs[0].adventure_name, card.name)

    def test_advance_mystery_adds_elder_tokens_to_adventure(self):
        self._setup_ancient()
        card = self._make_adventure()
        self._set_solved([1, 2])
        self.game.state["adventures"] = [{
            "card_id": card.id, "name": card.name, "series": self.SERIES,
            "stage": "I", "tokens": {"elder": 0}}]
        self.game.save(update_fields=["state"])
        logs = effects.apply_steps(
            self.game, [{"op": "advance_mystery", "amount": 1}])
        self.assertEqual(logs[0].adventure_elder_tokens, 1)
        st = state.load_game_state(self.game)
        self.assertEqual(st.adventures[0].tokens.elder, 1)
