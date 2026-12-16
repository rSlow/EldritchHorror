"""Тесты фазы Мифа (mythos.py)."""

from __future__ import annotations

import random

from django.test import TestCase

from apps.game.engine import encounters, effect_hooks, effects, mythos, reactions
from apps.game.engine.results import (
    DoomResult,
    GateResult,
    ResolveMythosResult,
)
from apps.game.models import Card, Game, Player
from apps.game.tests.test_helpers import make_condition_cards, condition_deck
from apps.users.models import User


class MythosTestBase(TestCase):
    def setUp(self):
        self.host = User.objects.create_user(email="myth@test.ru", password="x")
        self.game = Game.objects.create(code="MYT001", host=self.host, max_players=4)
        self.player = Player.objects.create(
            game=self.game, user=self.host, seat_order=0
        )
        self.game.state = {
            "investigators": {str(self.player.id): self._inv("arkham")},
            "doom": 15,
            "omen": 0,
            "gates": [],
            "monsters": [],
            "clues_on_board": [],
            "rumors": [],
            "processes": [],
            "mythos_deck": [],
            "mythos_index": 0,
            "world": {
                "arkham": {"type": "city", "decks": ["america"]},
                "london": {"type": "city", "decks": ["europe"]},
                "space-2": {"type": "sea", "decks": ["general"]},
                "amazon": {"type": "wild", "decks": ["expedition"]},
            },
        }
        self.game.save(update_fields=["state"])
        # Карты состояний + колода (состояния — это карты с card_id)
        self.cond_cards = make_condition_cards()
        self.game.state["condition_deck"] = condition_deck(self.cond_cards)
        self.game.save(update_fields=["state"])

    def _inv(self, location):
        return {
            "card_id": None, "name": "Test", "location_id": location,
            "health": 5, "max_health": 5, "sanity": 5, "max_sanity": 5,
            "skills": {"Знания": 2, "Общение": 2, "Внимание": 2, "Сила": 3, "Воля": 3},
            "skill_modifiers": {"Знания": 0, "Общение": 0, "Внимание": 0, "Сила": 0, "Воля": 0},
            "inventory": {"assets": [], "spells": [], "artifacts": [],
                          "conditions": [], "tickets": [], "clues": [],
                          "focus": []},
            "defeated": False, "delayed": False, "local_actions_used": [],
        }

    def state(self):
        return self.game.state

    def add_gate(self, location, symbol):
        self.state()["gates"].append({"location_id": location, "symbol": symbol})
        self.game.save(update_fields=["state"])

    _ext = 9000

    def make_mythos_card(
        self, name="Тест", kind="Событие", effect=None, symbols=None
    ):
        type(self)._ext += 1
        if symbols is None:
            symbols = ["omen", "rec", "gate", "clue"]
        card = Card.objects.create(
            external_id=type(self)._ext,
            name=name, card_type="Карта Мифа",
            data={
                "meta": {"Признак": kind},
                "sides": [{"body_text": "текст"}],
                "symbols": symbols,
            },
            effect=effect or {},
        )
        self.state()["mythos_deck"].append({"card_id": card.id, "name": name})
        self.game.save(update_fields=["state"])
        return card


class DoomTests(MythosTestBase):
    def test_increase(self):
        res = mythos.modify_doom(self.game, 2)
        self.assertIsInstance(res, DoomResult)
        self.assertEqual(res.doom, 17)
        self.assertFalse(res.awakened)

    def test_decrease(self):
        res = mythos.modify_doom(self.game, -3)
        self.assertEqual(res.doom, 12)

    def test_not_below_zero(self):
        res = mythos.modify_doom(self.game, -100)
        self.assertEqual(res.doom, 0)

    def test_awakening_at_zero(self):
        res = mythos.modify_doom(self.game, -15)
        self.assertEqual(res.doom, 0)
        self.assertTrue(res.awakened)
        self.assertTrue(mythos.is_awakened(self.game))

    def test_no_decrease_after_awakening(self):
        mythos.modify_doom(self.game, -15)  # пробуждение
        res = mythos.modify_doom(self.game, -5)
        self.assertEqual(res.doom, 0)
        self.assertEqual(res.delta, 0)

    def test_increase_after_awakening_allowed(self):
        mythos.modify_doom(self.game, -15)
        res = mythos.modify_doom(self.game, 3)
        self.assertEqual(res.doom, 3)


class OmenTests(MythosTestBase):
    def test_initial_symbol(self):
        self.assertEqual(mythos.omen_symbol(self.game), "зелёный")

    def test_advance_wraps(self):
        for _ in range(len(mythos.OMEN_SYMBOLS)):
            mythos.advance_omen(self.game, 1)
        self.assertEqual(mythos.omen_index(self.game), 0)

    def test_advance_no_gates_no_doom(self):
        res = mythos.advance_omen(self.game, 1)
        self.assertEqual(res.doom, 15)
        self.assertEqual(res.gates, 0)

    def test_advance_matching_gate_raises_doom(self):
        # после сдвига на 1 знак станет "синий"
        self.add_gate("arkham", "синий")
        res = mythos.advance_omen(self.game, 1)
        self.assertEqual(res.symbol, "синий")
        self.assertEqual(res.gates, 1)
        self.assertEqual(res.doom, 16)

    def test_advance_multiple_matching_gates(self):
        self.add_gate("arkham", "синий")
        self.add_gate("london", "синий")
        res = mythos.advance_omen(self.game, 1)
        self.assertEqual(res.doom, 17)

    def test_non_matching_gate_ignored(self):
        self.add_gate("arkham", "красный")
        res = mythos.advance_omen(self.game, 1)
        self.assertEqual(res.doom, 15)


class ScalingTests(MythosTestBase):
    """Количество врат/улик/монстров зависит от числа игроков (памятки)."""

    def test_real_card_symbols_loaded_by_external_id(self):
        """Символы берутся из data/mythos_symbols.json по external_id."""
        card = Card.objects.create(
            external_id=3001,
            name="Древние хранители",
            card_type="Карта Мифа",
            data={},
        )
        self.assertEqual(
            [s.value for s in mythos.card_symbols(card)],
            ["omen", "rec", "gate"],
        )

    def test_scaling_table(self):
        rows = [
            (r.max_players, r.gates, r.clues, r.monsters)
            for r in mythos.MYTHOS_SCALING
        ]
        self.assertEqual(rows, [
            (2, 1, 1, 1),
            (4, 1, 2, 2),
            (6, 2, 3, 2),
            (8, 2, 4, 3),
        ])

    def test_scaling_by_investigator_count(self):
        base = self.state()["investigators"][str(self.player.id)]
        cases = {
            1: (1, 1, 1),
            3: (1, 2, 2),
            5: (2, 3, 2),
            7: (2, 4, 3),
        }
        for count, expected in cases.items():
            self.game.state["investigators"] = {
                str(i): dict(base) for i in range(count)
            }
            row = mythos.mythos_scaling(self.game)
            self.assertEqual(
                (row.gates, row.clues, row.monsters), expected,
                f"для {count} сыщиков",
            )


class GateTests(MythosTestBase):
    def test_open_gate_adds_gate_and_monster(self):
        res = mythos.open_gate(self.game, "arkham", symbol="синий")
        self.assertIsInstance(res, GateResult)
        self.assertEqual(res.symbol, "синий")
        self.assertEqual(len(self.state()["gates"]), 1)
        self.assertEqual(len(self.state()["monsters"]), 1)
        self.assertEqual(self.state()["monsters"][0]["location_id"], "arkham")

    def test_open_gate_uses_omen_symbol(self):
        res = mythos.open_gate(self.game, "arkham")
        self.assertEqual(res.symbol, mythos.omen_symbol(self.game))

    def test_gates_exhausted_raises_doom(self):
        self.state()["gate_deck"] = {"cards": [], "discard": []}
        self.game.save(update_fields=["state"])
        res = mythos.open_gate(self.game)
        self.assertIsNone(res.monster_token_id)
        self.assertEqual(res.location_id, "")
        self.assertEqual(res.doom, 16)
        self.assertEqual(len(self.state()["gates"]), 0)


class SurgeTests(MythosTestBase):
    def test_surge_spawns_at_matching_gates(self):
        self.add_gate("arkham", "зелёный")  # текущий знак — зелёный
        self.add_gate("london", "синий")
        res = mythos.monster_surge(self.game)
        self.assertEqual(res.symbol, "зелёный")
        self.assertEqual(len(res.spawned), 1)
        self.assertEqual(len(self.state()["monsters"]), 1)
        self.assertEqual(self.state()["monsters"][0]["location_id"], "arkham")

    def test_surge_scales_by_investigators(self):
        """5 сыщиков → 2 монстра в каждую локацию с подходящими вратами."""
        base = self.state()["investigators"][str(self.player.id)]
        self.game.state["investigators"] = {
            str(i): dict(base) for i in range(5)
        }
        self.add_gate("arkham", "зелёный")
        res = mythos.monster_surge(self.game)
        self.assertEqual(len(res.spawned), 2)
        self.assertEqual(len(self.state()["monsters"]), 2)
        self.assertTrue(all(
            m["location_id"] == "arkham" for m in self.state()["monsters"]
        ))

    def test_surge_no_gates(self):
        # Нет подходящих врат — открываются 1 врата (с монстром).
        res = mythos.monster_surge(self.game)
        self.assertIsNotNone(res.gate)
        self.assertEqual(len(res.spawned), 1)
        self.assertEqual(len(self.state()["gates"]), 1)
        self.assertEqual(len(self.state()["monsters"]), 1)


class ClueTests(MythosTestBase):
    def test_place_clues(self):
        res = mythos.place_clues(self.game, 2, rng=random.Random(1))
        self.assertEqual(len(res.placed), 2)
        self.assertEqual(len(self.state()["clues_on_board"]), 2)

    def test_place_clues_avoids_occupied(self):
        self.state()["clues_on_board"].append({"location_id": "arkham"})
        self.game.save(update_fields=["state"])
        res = mythos.place_clues(self.game, 10, rng=random.Random(1))
        self.assertNotIn("arkham", res.placed)


class ResolveMythosTests(MythosTestBase):
    def test_empty_deck_raises(self):
        with self.assertRaises(mythos.MythosError):
            mythos.resolve_mythos(self.game)

    def test_full_cycle(self):
        self.make_mythos_card("Событие 1", kind="Событие")
        res = mythos.resolve_mythos(self.game, rng=random.Random(1))
        self.assertIsInstance(res, ResolveMythosResult)
        self.assertEqual(res.card.name, "Событие 1")
        self.assertEqual(res.card.symbols, ["omen", "rec", "gate", "clue"])
        self.assertEqual(res.omen.symbol, "синий")
        self.assertEqual(len(res.gates), 1)
        self.assertEqual(len(self.state()["gates"]), 1)
        self.assertEqual(len(self.state()["clues_on_board"]), 1)
        self.assertEqual(self.state()["mythos_index"], 1)

    def test_card_without_symbols_skips_steps(self):
        """Карта без символов выполняет только текст, не все шаги."""
        self.make_mythos_card("Пустая", symbols=[])
        res = mythos.resolve_mythos(self.game, rng=random.Random(1))
        self.assertEqual(res.card.symbols, [])
        self.assertEqual(res.gates, [])
        self.assertEqual(res.surge.spawned, [])
        self.assertEqual(res.clues.placed, [])
        self.assertEqual(self.state()["gates"], [])
        self.assertEqual(self.state()["clues_on_board"], [])

    def test_event_not_registered(self):
        self.make_mythos_card("Событие", kind="Событие")
        mythos.resolve_mythos(self.game, rng=random.Random(1))
        self.assertEqual(self.state()["rumors"], [])
        self.assertEqual(self.state()["processes"], [])

    def test_rumor_registered(self):
        self.make_mythos_card("Слух", kind="Процесс — слух")
        mythos.resolve_mythos(self.game, rng=random.Random(1))
        self.assertEqual(len(self.state()["rumors"]), 1)

    def test_process_registered(self):
        self.make_mythos_card("Процесс", kind="Процесс")
        mythos.resolve_mythos(self.game, rng=random.Random(1))
        self.assertEqual(len(self.state()["processes"]), 1)

    def test_applies_on_mythos_effect(self):
        effect = {"trigger": "on_mythos", "steps": [
            {"op": "modify_doom", "amount": 2},
        ]}
        self.make_mythos_card("С эффектом", effect=effect)
        res = mythos.resolve_mythos(self.game, rng=random.Random(1))
        # doom: +2 от эффекта (знамение без врат не меняет doom)
        self.assertEqual(self.state()["doom"], 17)
        self.assertEqual(res.effect_errors, [])

    def test_ignores_other_trigger(self):
        effect = {"trigger": "on_rest", "steps": [
            {"op": "modify_doom", "amount": 5},
        ]}
        self.make_mythos_card("Чужой триггер", effect=effect)
        mythos.resolve_mythos(self.game, rng=random.Random(1))
        self.assertEqual(self.state()["doom"], 15)

    def test_gate_opens_in_location_without_gate(self):
        self.add_gate("arkham", "синий")
        self.make_mythos_card("Событие")
        res = mythos.resolve_mythos(self.game, rng=random.Random(1))
        self.assertNotEqual(res.gates[0].location_id, "arkham")


class RealMonsterTests(MythosTestBase):
    """Спавн реальных монстров из колоды (state["monster_deck"])."""

    _mext = 70000

    def make_monster_card(self, name, toughness, card_type="Монстр"):
        type(self)._mext += 1
        return Card.objects.create(
            external_id=type(self)._mext, name=name, card_type=card_type,
            data={"meta": {"Стойкость": str(toughness)}}, effect={},
        )

    def set_deck(self, cards):
        self.state()["monster_deck"] = {
            "cards": [c.id for c in cards],
        }
        self.game.save(update_fields=["state"])

    def test_gate_spawns_real_monster(self):
        card = self.make_monster_card("Глубоководный", 2)
        self.set_deck([card])
        res = mythos.open_gate(self.game, "arkham", rng=random.Random(1))
        m = self.state()["monsters"][0]
        self.assertEqual(m["card_id"], card.id)
        self.assertEqual(m["name"], "Глубоководный")
        self.assertEqual(m["toughness"], 2)
        self.assertFalse(m["epic"])
        self.assertEqual(res.monster_token_id, m["token_id"])

    def test_surge_spawns_real_monsters(self):
        c1 = self.make_monster_card("Гуль", 1)
        c2 = self.make_monster_card("Бьякхи", 2)
        self.set_deck([c1, c2])
        self.add_gate("arkham", "зелёный")
        self.add_gate("london", "зелёный")
        mythos.monster_surge(self.game, rng=random.Random(1))
        names = {m["name"] for m in self.state()["monsters"]}
        self.assertEqual(names, {"Гуль", "Бьякхи"})

    def test_deck_reshuffles_when_exhausted(self):
        card = self.make_monster_card("Гуль", 1)
        self.set_deck([card])
        # Дважды тянем из колоды из одной карты — перетасовка
        mythos.open_gate(self.game, "arkham", rng=random.Random(1))
        mythos.open_gate(self.game, "london", rng=random.Random(2))
        self.assertEqual(len(self.state()["monsters"]), 2)
        self.assertTrue(all(m["card_id"] == card.id
                            for m in self.state()["monsters"]))

    def test_empty_deck_fallback(self):
        self.state()["monster_deck"] = {"cards": []}
        self.game.save(update_fields=["state"])
        mythos.open_gate(self.game, "arkham", rng=random.Random(1))
        m = self.state()["monsters"][0]
        self.assertIsNone(m["card_id"])
        self.assertEqual(m["name"], "Монстр")


class ReckoningTests(MythosTestBase):
    """Расплата (on_reckoning): монстры, Древний, слухи, состояния."""

    _rext = 80000

    def make_card(self, name, card_type, effect):
        type(self)._rext += 1
        return Card.objects.create(
            external_id=type(self)._rext, name=name, card_type=card_type,
            data={"meta": {}}, effect=effect,
        )

    def test_monster_reckoning_applies(self):
        # Монстр с расплатой: каждый сыщик в локации теряет 1 рассудок
        effect = {"back": {"trigger": "on_reckoning", "steps": [
            {"op": "for_each_investigator", "steps": [
                {"op": "lose", "target": "self", "sanity": 1}]},
        ]}}
        card = self.make_card("Глубоководный", "Монстр", effect)
        self.state()["monsters"] = [{
            "token_id": 1, "card_id": card.id, "name": "Глубоководный",
            "location_id": "arkham", "toughness": 2, "current_health": 0,
            "horror": None, "damage": None, "epic": False, "abilities": [],
        }]
        self.make_mythos_card("Событие")
        before = self.state()["investigators"][str(self.player.id)]["sanity"]
        res = mythos.resolve_mythos(self.game, rng=random.Random(1))
        after = self.state()["investigators"][str(self.player.id)]["sanity"]
        self.assertEqual(after, before - 1)
        self.assertTrue(any(a.source == "monster"
                            for a in res.reckoning.applied))

    def test_ancient_reckoning_applies(self):
        effect = {"trigger": "on_reckoning", "steps": [
            {"op": "modify_doom", "amount": 1}]}
        ancient = self.make_card("Ктулху", "Лист Древнего", effect)
        self.game.ancient = ancient
        self.game.save(update_fields=["ancient"])
        self.make_mythos_card("Событие")
        before = self.state()["doom"]
        res = mythos.resolve_mythos(self.game, rng=random.Random(1))
        # +1 от расплаты Древнего (знамение без врат doom не меняет)
        self.assertEqual(self.state()["doom"], before + 1)
        self.assertTrue(any(a.source == "ancient"
                            for a in res.reckoning.applied))

    def test_condition_reckoning_applies(self):
        effect = {"trigger": "on_reckoning", "steps": [
            {"op": "lose", "target": "self", "health": 1}]}
        cond = self.make_card("Проклятие", "Состояние", effect)
        inv = self.state()["investigators"][str(self.player.id)]
        inv["inventory"]["conditions"].append({"card_id": cond.id, "side": 0})
        self.make_mythos_card("Событие")
        before = inv["health"]
        mythos.resolve_mythos(self.game, rng=random.Random(1))
        inv = self.state()["investigators"][str(self.player.id)]
        self.assertEqual(inv["health"], before - 1)

    def test_asset_reckoning_applies(self):
        # Расплата на активе в инвентаре (не только состояния)
        effect = {"trigger": "on_reckoning", "steps": [
            {"op": "gain", "target": "self", "clues": 1}]}
        asset = self.make_card("Зачарованный билет", "Актив", effect)
        inv = self.state()["investigators"][str(self.player.id)]
        inv["inventory"]["assets"].append({"card_id": asset.id, "side": 0})
        self.make_mythos_card("Событие")
        before = len(inv["inventory"]["clues"])
        res = mythos.resolve_mythos(self.game, rng=random.Random(1))
        inv = self.state()["investigators"][str(self.player.id)]
        self.assertEqual(len(inv["inventory"]["clues"]), before + 1)
        self.assertTrue(any(a.source == "inventory"
                            for a in res.reckoning.applied))

    def test_no_reckoning_when_no_sources(self):
        self.make_mythos_card("Событие")
        res = mythos.resolve_mythos(self.game, rng=random.Random(1))
        self.assertEqual(res.reckoning.applied, [])
        self.assertEqual(res.reckoning.errors, [])


class ReckoningMarkupTests(MythosTestBase):
    """Разметка 8 простых карт с [Расплата] из data/effects/core.json."""

    _rext = 81000

    def _load_effect(self, card_id):
        import io as _io
        import json as _json
        data = _json.load(_io.open("data/effects/core.json", encoding="utf-8"))
        return data[str(card_id)]

    def make_card(self, name, card_type, effect):
        type(self)._rext += 1
        return Card.objects.create(
            external_id=type(self)._rext, name=name, card_type=card_type,
            data={"meta": {}}, effect=effect,
        )

    def _monster(self, card, location="arkham"):
        self.state()["monsters"] = [{
            "token_id": 1, "card_id": card.id, "name": card.name,
            "location_id": location, "toughness": 5, "current_health": 0,
            "horror": None, "damage": None, "epic": False, "abilities": [],
        }]

    def test_3605_dark_young_doom_on_low_roll(self):
        card = self.make_card("Тёмная молодь", "Монстр", self._load_effect(3605))
        self._monster(card)
        self.make_mythos_card("Событие")
        before = self.state()["doom"]
        # rng, дающий 1 на кубике
        rng = random.Random()
        rng.randint = lambda a, b: 1
        mythos.resolve_mythos(self.game, rng=rng)
        self.assertEqual(self.state()["doom"], before + 1)

    def test_3605_dark_young_no_doom_on_high_roll(self):
        card = self.make_card("Тёмная молодь", "Монстр", self._load_effect(3605))
        self._monster(card)
        self.make_mythos_card("Событие")
        before = self.state()["doom"]
        rng = random.Random()
        rng.randint = lambda a, b: 5
        mythos.resolve_mythos(self.game, rng=rng)
        self.assertEqual(self.state()["doom"], before)

    def test_3606_deep_one_sanity_loss_in_location(self):
        card = self.make_card("Глубоководный", "Монстр", self._load_effect(3606))
        self._monster(card, location="arkham")
        inv = self.state()["investigators"][str(self.player.id)]
        inv["location_id"] = "arkham"
        self.make_mythos_card("Событие")
        before = inv["sanity"]
        mythos.resolve_mythos(self.game, rng=random.Random(1))
        inv = self.state()["investigators"][str(self.player.id)]
        self.assertEqual(inv["sanity"], before - 1)

    def test_3606_deep_one_no_loss_elsewhere(self):
        card = self.make_card("Глубоководный", "Монстр", self._load_effect(3606))
        self._monster(card, location="arkham")
        inv = self.state()["investigators"][str(self.player.id)]
        inv["location_id"] = "london"
        self.make_mythos_card("Событие")
        before = inv["sanity"]
        mythos.resolve_mythos(self.game, rng=random.Random(1))
        self.assertEqual(inv["sanity"], before)

    def test_3609_gnoph_keh_health_loss(self):
        card = self.make_card("Гноф-кех", "Монстр", self._load_effect(3609))
        self._monster(card, location="arkham")
        inv = self.state()["investigators"][str(self.player.id)]
        inv["location_id"] = "arkham"
        self.make_mythos_card("Событие")
        before = inv["health"]
        mythos.resolve_mythos(self.game, rng=random.Random(1))
        inv = self.state()["investigators"][str(self.player.id)]
        self.assertEqual(inv["health"], before - 1)

    def test_3618_shoggoth_heals(self):
        card = self.make_card("Шоггот", "Монстр", self._load_effect(3618))
        self._monster(card)
        self.state()["monsters"][0]["current_health"] = 3
        self.make_mythos_card("Событие")
        mythos.resolve_mythos(self.game, rng=random.Random(1))
        self.assertEqual(self.state()["monsters"][0]["current_health"], 0)

    def test_3625_witch_penalizes_cursed(self):
        card = self.make_card("Ведьма", "Монстр", self._load_effect(3625))
        self._monster(card)
        inv = self.state()["investigators"][str(self.player.id)]
        inv["inventory"]["conditions"].append({"card_id": self.cond_cards["Проклятие"].id, "name": "Проклятие", "side": 0})
        self.make_mythos_card("Событие")
        before = inv["health"]
        mythos.resolve_mythos(self.game, rng=random.Random(1))
        inv = self.state()["investigators"][str(self.player.id)]
        self.assertEqual(inv["health"], before - 1)

    def test_3625_witch_ignores_uncursed(self):
        card = self.make_card("Ведьма", "Монстр", self._load_effect(3625))
        self._monster(card)
        inv = self.state()["investigators"][str(self.player.id)]
        self.make_mythos_card("Событие")
        before = inv["health"]
        mythos.resolve_mythos(self.game, rng=random.Random(1))
        self.assertEqual(inv["health"], before)

    def test_3904_zombie_horde_doom(self):
        card = self.make_card("Орда зомби", "Эпический монстр", self._load_effect(3904))
        self._monster(card)
        self.make_mythos_card("Событие")
        before = self.state()["doom"]
        rng = random.Random()
        rng.randint = lambda a, b: 2
        mythos.resolve_mythos(self.game, rng=rng)
        self.assertEqual(self.state()["doom"], before + 1)

    def make_ext_card(
        self, external_id, name, card_type="Монстр", toughness="2"
    ):
        """Создаёт карту-монстра с нужным external_id (для spawn/ambush)."""
        return Card.objects.create(
            external_id=external_id, name=name, card_type=card_type,
            data={"meta": {"Стойкость": toughness}}, effect={},
        )

    def _resolve_rec(self, rng=None):
        """Разыгрывает карту Мифа только с символом Расплаты."""
        self.make_mythos_card("Событие", symbols=["rec"])
        mythos.resolve_mythos(self.game, rng=rng or random.Random(1))

    def test_3611_hound_moves_to_victim_and_combats(self):
        card = self.make_card("Пёс Тиндалоса", "Монстр", self._load_effect(3611))
        self._monster(card, location="london")
        self._resolve_rec()
        self.assertEqual(self.state()["monsters"][0]["location_id"], "arkham")
        pending = reactions.get_pending(self.game)
        self.assertIsNotNone(pending)
        self.assertEqual(pending.kind, "combat")
        self.assertEqual(pending.player_id, self.player.id)

    def test_3614_migo_moves_to_clue_and_discards_it(self):
        card = self.make_card("Ми-го", "Монстр", self._load_effect(3614))
        self._monster(card, location="london")
        self.state()["clues_on_board"] = [{"location_id": "arkham"}]
        self.game.save(update_fields=["state"])
        self._resolve_rec()
        self.assertEqual(self.state()["monsters"][0]["location_id"], "arkham")
        self.assertEqual(self.state()["clues_on_board"], [])

    def test_3617_serpent_people_moves_victim(self):
        card = self.make_card(
            "Змеиный народ", "Монстр", self._load_effect(3617))
        self._monster(card, location="rome")
        rng = random.Random(1)
        rng.randint = lambda a, b: 1
        self._resolve_rec(rng)
        inv = self.state()["investigators"][str(self.player.id)]
        self.assertEqual(inv["location_id"], "london")

    def test_3627_warlock_curses_victim(self):
        card = self.make_card("Колдун", "Монстр", self._load_effect(3627))
        self._monster(card, location="london")
        rng = random.Random(1)
        rng.randint = lambda a, b: 1
        self._resolve_rec(rng)
        inv = self.state()["investigators"][str(self.player.id)]
        names = [c.get("name") for c in inv["inventory"]["conditions"]]
        self.assertIn("Проклятие", names)

    def test_3903_cthylla_deep_one_ambush(self):
        self.make_ext_card(3606, "Глубоководный")
        card = self.make_card(
            "Ктилла", "Эпический монстр", self._load_effect(3903))
        self._monster(card, location="london")
        self._resolve_rec()
        monsters = self.state()["monsters"]
        self.assertEqual(len(monsters), 2)
        ambusher = monsters[1]
        self.assertEqual(ambusher["name"], "Глубоководный")
        self.assertTrue(ambusher["ambush"])
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "combat")
        self.assertEqual(pending.monster_token_id, ambusher["token_id"])

    def test_3905_dunwich_horror_low_roll_opens_gate(self):
        card = self.make_card(
            "Данвичский ужас", "Эпический монстр", self._load_effect(3905))
        self._monster(card)
        rng = random.Random(1)
        rng.randint = lambda a, b: 1
        self._resolve_rec(rng)
        self.assertEqual(len(self.state()["gates"]), 1)

    def test_3907_nug_spawns_ghoul(self):
        self.make_ext_card(3608, "Упырь", toughness="1")
        card = self.make_card("Нуг", "Эпический монстр", self._load_effect(3907))
        self._monster(card)
        self._resolve_rec()
        names = [m["name"] for m in self.state()["monsters"]]
        self.assertIn("Упырь", names)

    def test_3622_zombie_spawns_horde_and_discards_self(self):
        self.make_ext_card(
            3904, "Орда зомби", card_type="Эпический монстр", toughness="5")
        card = self.make_card("Зомби", "Монстр", self._load_effect(3622))
        self._monster(card)
        self._resolve_rec()
        names = [m["name"] for m in self.state()["monsters"]]
        self.assertEqual(names, ["Орда зомби"])

    def test_3626_night_gaunt_asks_adjacent_location(self):
        card = self.make_card("Ночной призрак", "Монстр", self._load_effect(3626))
        self._monster(card, location="arkham")
        # Два соседних варианта на поле → игрок выбирает
        self.state()["world"]["space-5"] = {
            "id": "space-5", "name": "Клетка 5", "type": "city"}
        self.game.save(update_fields=["state"])
        self._resolve_rec()
        pending = reactions.get_pending(self.game)
        self.assertIsNotNone(pending)
        self.assertEqual(pending.kind, "location")
        self.assertEqual(pending.player_id, self.player.id)
        self.assertEqual(pending.options, ["london", "space-5"])

        reactions.resolve(
            self.game, self.player.id, pending.id, apply=True,
            location="london")
        inv = self.state()["investigators"][str(self.player.id)]
        self.assertEqual(inv["location_id"], "london")
        self.assertTrue(inv["delayed"])
        self.assertEqual(self.state()["monsters"][0]["location_id"], "london")
        self.assertIsNone(reactions.get_pending(self.game))

    def test_3626_single_adjacent_applied_without_question(self):
        card = self.make_card("Ночной призрак", "Монстр", self._load_effect(3626))
        self._monster(card, location="arkham")
        self._resolve_rec()
        # В мире теста у Аркхэма один сосед — спрашивать не о чем
        self.assertIsNone(reactions.get_pending(self.game))
        inv = self.state()["investigators"][str(self.player.id)]
        self.assertEqual(inv["location_id"], "london")
        self.assertTrue(inv["delayed"])
        self.assertEqual(self.state()["monsters"][0]["location_id"], "london")

    def test_3626_night_gaunt_moves_monster_toward_investigator(self):
        card = self.make_card("Ночной призрак", "Монстр", self._load_effect(3626))
        self._monster(card, location="london")
        self._resolve_rec()
        self.assertIsNone(reactions.get_pending(self.game))
        self.assertEqual(self.state()["monsters"][0]["location_id"], "arkham")


class OnSpawnMarkupTests(MythosTestBase):
    """on_spawn при выкладке из колоды (врата) и «ведущий сыщик»."""

    def _load(self, ext_id):
        import io as _io
        import json as _json
        data = _json.load(
            _io.open("data/effects/core.json", encoding="utf-8"))
        return data[str(ext_id)]

    def _monster_card(self, ext_id, name, toughness="2"):
        return Card.objects.create(
            external_id=ext_id, name=name, card_type="Монстр",
            data={"meta": {"Стойкость": toughness}},
            effect=self._load(ext_id))

    def test_gate_monster_on_spawn_moves(self):
        card = self._monster_card(3617, "Змеиный народ")
        self.state()["monster_deck"] = {"cards": [card.id]}
        self.game.save(update_fields=["state"])
        mythos.open_gate(self.game, "arkham")
        monsters = self.state()["monsters"]
        self.assertEqual(len(monsters), 1)
        self.assertEqual(monsters[0]["location_id"], "amazon")

    def test_spawn_curse_goes_to_lead_investigator(self):
        self.game.lead_investigator = self.player
        self.game.save(update_fields=["lead_investigator"])
        self._monster_card(3624, "Дух", toughness="3")
        from apps.game.engine import effects

        effects.apply_effect(
            self.game,
            {"steps": [{"op": "spawn_monster", "location": "arkham",
                        "card_external_id": 3624}]},
            {"player_id": 0},
        )
        inv = self.state()["investigators"][str(self.player.id)]
        names = [c["name"] for c in inv["inventory"]["conditions"]]
        self.assertIn("Проклятие", names)


class MythosTextMarkupTests(MythosTestBase):
    """Разметка текстов карт Мифа (`on_mythos`) из data/effects/core.json.

    Проверяются core-карты: 3001, 3002, 3004, 3005, 3008, 3009, 3010, 3012,
    3013, 3014, 3015, 3016, 3017, 3018, 3019, 3023, 3028, 3029, 3032, 3033,
    3034, 3035, 3036, 3037, 3038, 3039, 3041, 3043, 3049, 3051; пассивные
    правила активных карт 3024 (`forbid_rest`) и 3040 (`forbid_close_gate`)
    проверяются в `test_passive_rules.py`.
    В контексте текста `player_id` — ведущий сыщик.
    """

    EXT_IDS = (3001, 3002, 3003, 3004, 3005, 3006, 3007, 3008, 3009, 3010,
               3011, 3012, 3013, 3014, 3015, 3016, 3017, 3018, 3019, 3020,
               3021, 3022, 3023, 3025, 3026, 3027, 3028, 3029, 3030, 3031,
               3032, 3033, 3034, 3035, 3036, 3037, 3038, 3039, 3041, 3042,
               3043, 3044, 3045, 3046, 3047, 3048, 3049, 3050, 3051)
    _seq = 0

    def _rng(self, value: int) -> random.Random:
        """Детерминированный rng: `randint` всегда возвращает value."""
        rng = random.Random()
        rng.randint = lambda a, b: value
        return rng

    def setUp(self):
        super().setUp()
        self.game.lead_investigator = self.player
        self.state()["world"]["space-8"] = {"type": "sea", "decks": []}
        self.game.save(update_fields=["lead_investigator", "state"])

    def _load_effect(self, ext_id: int):
        import io as _io
        import json as _json
        data = _json.load(
            _io.open("data/effects/core.json", encoding="utf-8"))
        return data[str(ext_id)]

    def _inv_of(self, player_id: int) -> dict:
        return self.state()["investigators"][str(player_id)]

    def _add_investigator(self, location: str = "arkham") -> Player:
        type(self)._seq += 1
        user = User.objects.create_user(
            email=f"mt{type(self)._seq}@test.ru", password="x")
        player = Player.objects.create(
            game=self.game, user=user, seat_order=type(self)._seq)
        self.state()["investigators"][str(player.id)] = self._inv(location)
        self.game.save(update_fields=["state"])
        return player

    def _add_condition(self, player_id: int, name: str) -> None:
        inv = self._inv_of(player_id)
        card = self.cond_cards[name]
        inv["inventory"]["conditions"].append(
            {"card_id": card.id, "name": name, "side": 0})
        self.game.save(update_fields=["state"])

    def _text_card(self, ext_id: int, name: str) -> Card:
        card = Card.objects.create(
            external_id=ext_id, name=name, card_type="Карта Мифа",
            data={"meta": {"Признак": "Событие"},
                  "sides": [{"body_text": "текст"}], "symbols": []},
            effect=self._load_effect(ext_id),
        )
        self.state()["mythos_deck"].append(
            {"card_id": card.id, "name": name})
        self.game.save(update_fields=["state"])
        return card

    def _resolve(self, ext_id: int, name: str, rng=None):
        self._text_card(ext_id, name)
        return mythos.resolve_mythos(self.game, rng=rng or random.Random(1))

    def _ongoing_card(self, ext_id: int, name: str,
                      kind: str = "Процесс") -> Card:
        """Карта-Процесс/слух с разметкой (без символов) в колоде мифов."""
        card = Card.objects.create(
            external_id=ext_id, name=name, card_type="Карта Мифа",
            data={"meta": {"Признак": kind},
                  "sides": [{"body_text": "текст"}], "symbols": []},
            effect=self._load_effect(ext_id),
        )
        self.state()["mythos_deck"].append({"card_id": card.id, "name": name})
        self.game.save(update_fields=["state"])
        return card

    def _resolve_ongoing(self, ext_id: int, name: str,
                         kind: str = "Процесс", rng=None):
        """Разыгрывает карту Мифа, которая остаётся активной в игре."""
        self._ongoing_card(ext_id, name, kind)
        return mythos.resolve_mythos(self.game, rng=rng or random.Random(1))

    def test_markup_valid(self):
        for ext_id in self.EXT_IDS:
            self.assertEqual(
                effects.validate_effect(self._load_effect(ext_id)), [],
                ext_id)

    # --- 3002 «Пора отчаяния» ---

    def test_3002_lose_without_blessing(self):
        res = self._resolve(3002, "Пора отчаяния")
        self.assertEqual(res.effect_errors, [])
        inv = self._inv_of(self.player.id)
        self.assertEqual(inv["health"], 3)
        self.assertEqual(inv["sanity"], 3)
        self.assertIsNone(reactions.get_pending(self.game))

    def test_3002_optional_discard_blessing(self):
        self._add_condition(self.player.id, "Благословение")
        self._resolve(3002, "Пора отчаяния")
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "optional")
        self.assertEqual(pending.player_id, self.player.id)
        reactions.resolve(
            self.game, pending.player_id, pending.id, apply=True)
        inv = self._inv_of(self.player.id)
        self.assertEqual(inv["health"], 5)
        self.assertEqual(inv["sanity"], 5)
        self.assertEqual(
            [c["name"] for c in inv["inventory"]["conditions"]], [])

    def test_3002_decline_loses_health_and_sanity(self):
        self._add_condition(self.player.id, "Благословение")
        self._resolve(3002, "Пора отчаяния")
        pending = reactions.get_pending(self.game)
        reactions.resolve(
            self.game, pending.player_id, pending.id, apply=False)
        inv = self._inv_of(self.player.id)
        self.assertEqual(inv["health"], 3)
        self.assertEqual(inv["sanity"], 3)
        self.assertEqual(
            [c["name"] for c in inv["inventory"]["conditions"]],
            ["Благословение"])

    # --- 3005 «Бермудский треугольник» ---

    def test_3005_low_roll_moves_and_delays(self):
        rng = random.Random()
        rng.randint = lambda a, b: 1
        self._resolve(3005, "Бермудский треугольник", rng=rng)
        inv = self._inv_of(self.player.id)
        self.assertEqual(inv["location_id"], "space-8")
        self.assertTrue(inv["delayed"])

    def test_3005_high_roll_keeps_place(self):
        rng = random.Random()
        rng.randint = lambda a, b: 4
        self._resolve(3005, "Бермудский треугольник", rng=rng)
        inv = self._inv_of(self.player.id)
        self.assertEqual(inv["location_id"], "arkham")
        self.assertFalse(inv["delayed"])

    # --- 3008 «Отчаянные времена» ---

    def test_3008_optional_dark_pact(self):
        self._resolve(3008, "Отчаянные времена")
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "optional")
        self.assertEqual(pending.player_id, self.player.id)
        reactions.resolve(
            self.game, pending.player_id, pending.id, apply=True)
        inv = self._inv_of(self.player.id)
        self.assertEqual(
            [c["name"] for c in inv["inventory"]["conditions"]],
            ["Тёмная сделка"])
        self.assertEqual(self.state()["doom"], 15)

    def test_3008_decline_raises_doom(self):
        self._resolve(3008, "Отчаянные времена")
        pending = reactions.get_pending(self.game)
        reactions.resolve(
            self.game, pending.player_id, pending.id, apply=False)
        self.assertEqual(self.state()["doom"], 17)
        inv = self._inv_of(self.player.id)
        self.assertEqual(inv["inventory"]["conditions"], [])

    # --- 3012 «Сплотить людей» ---

    def test_3012_lead_gets_random_ally(self):
        ally = Card.objects.create(
            external_id=96301, name="Помощник", card_type="Актив",
            subtype="Союзник — Персонаж", cost=1, data={"meta": {}},
            effect={})
        weapon = Card.objects.create(
            external_id=96302, name="Револьвер", card_type="Актив",
            subtype="Вещь — Оружие", cost=1, data={"meta": {}}, effect={})
        self.state()["asset_deck"] = {
            "cards": [ally.id, weapon.id], "discard": []}
        self.game.save(update_fields=["state"])
        res = self._resolve(3012, "Сплотить людей")
        self.assertEqual(res.effect_errors, [])
        inv = self._inv_of(self.player.id)
        self.assertEqual(
            [a["name"] for a in inv["inventory"]["assets"]], ["Помощник"])

    # --- 3015 «Навязчивые кошмары» ---

    def _add_madness_card(self) -> None:
        card = Card.objects.create(
            external_id=96310, name="Галлюцинации", card_type="Состояние",
            subtype="Безумие", data={"meta": {"code": "hallucinations"}})
        deck = self.state()["condition_deck"]
        deck["cards"].append(card.id)
        self.game.save(update_fields=["state"])

    def test_3015_without_clues_loses_sanity_and_madness(self):
        self._add_madness_card()
        inv = self._inv_of(self.player.id)
        inv["inventory"]["clues"] = []
        self.game.save(update_fields=["state"])
        self._resolve(3015, "Навязчивые кошмары")
        self.assertIsNone(reactions.get_pending(self.game))
        inv = self._inv_of(self.player.id)
        self.assertEqual(inv["sanity"], 3)
        self.assertEqual(
            [c["name"] for c in inv["inventory"]["conditions"]],
            ["Галлюцинации"])

    def test_3015_can_spend_clue(self):
        self._add_madness_card()
        inv = self._inv_of(self.player.id)
        inv["inventory"]["clues"] = [{"location_id": ""}]
        self.game.save(update_fields=["state"])
        self._resolve(3015, "Навязчивые кошмары")
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "optional")
        reactions.resolve(
            self.game, pending.player_id, pending.id, apply=True)
        inv = self._inv_of(self.player.id)
        self.assertEqual(inv["inventory"]["clues"], [])
        self.assertEqual(inv["sanity"], 5)
        self.assertEqual(inv["inventory"]["conditions"], [])

    # --- 3019 «Аномальная жара» ---

    def test_3019_delay_instead_of_health_loss(self):
        self._resolve(3019, "Аномальная жара")
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "optional")
        reactions.resolve(
            self.game, pending.player_id, pending.id, apply=True)
        inv = self._inv_of(self.player.id)
        self.assertTrue(inv["delayed"])
        self.assertEqual(inv["health"], 5)

    def test_3019_decline_loses_health(self):
        self._resolve(3019, "Аномальная жара")
        pending = reactions.get_pending(self.game)
        reactions.resolve(
            self.game, pending.player_id, pending.id, apply=False)
        inv = self._inv_of(self.player.id)
        self.assertFalse(inv["delayed"])
        self.assertEqual(inv["health"], 2)

    def test_3019_each_investigator_gets_choice(self):
        other = self._add_investigator()
        self._resolve(3019, "Аномальная жара")
        queue = reactions.get_pending_queue(self.game)
        self.assertEqual(len(queue), 2)
        self.assertEqual(
            {p.player_id for p in queue}, {self.player.id, other.id})
        self.assertTrue(all(p.kind == "optional" for p in queue))

    # --- 3029 «Банковские услуги» и 3039 «Поддержка церкви» ---

    def test_3029_lead_takes_debt(self):
        self._resolve(3029, "Банковские услуги")
        inv = self._inv_of(self.player.id)
        self.assertEqual(
            [c["name"] for c in inv["inventory"]["conditions"]], ["Долг"])

    def test_3039_lead_gets_blessing(self):
        self._resolve(3039, "Поддержка церкви")
        inv = self._inv_of(self.player.id)
        self.assertEqual(
            [c["name"] for c in inv["inventory"]["conditions"]],
            ["Благословение"])

    # --- 3001 «Древние хранители» ---

    def test_3001_spawns_two_monsters_in_expedition_location(self):
        self.state()["expedition"] = {"location_id": "amazon"}
        self.game.save(update_fields=["state"])
        res = self._resolve(3001, "Древние хранители")
        self.assertEqual(res.effect_errors, [])
        monsters = self.state()["monsters"]
        self.assertEqual(len(monsters), 2)
        self.assertEqual({m["location_id"] for m in monsters}, {"amazon"})

    def test_3001_no_expedition_spawns_nothing(self):
        res = self._resolve(3001, "Древние хранители")
        self.assertEqual(res.effect_errors, [])
        self.assertEqual(self.state()["monsters"], [])

    # --- 3009 «Звёзды сбивают с толку» ---

    def test_3009_moves_omen_back_and_raises_doom_for_matching_gates(self):
        # omen=0 («зелёный»), −1 деление → индекс 3 («синий»)
        self.add_gate("arkham", "синий")
        self.add_gate("london", "синий")
        self.add_gate("amazon", "красный")
        res = self._resolve(3009, "Звёзды сбивают с толку")
        self.assertEqual(res.effect_errors, [])
        self.assertEqual(self.state()["omen"], 3)
        self.assertEqual(self.state()["doom"], 17)

    # --- 3010 «Неусыпная слежка» ---

    def test_3010_low_roll_loses_health_and_sanity(self):
        res = self._resolve(3010, "Неусыпная слежка", rng=self._rng(1))
        self.assertEqual(res.effect_errors, [])
        inv = self._inv_of(self.player.id)
        self.assertEqual((inv["health"], inv["sanity"]), (3, 3))

    def test_3010_mid_roll_ambush(self):
        self._resolve(3010, "Неусыпная слежка", rng=self._rng(3))
        pending = reactions.get_pending(self.game)
        self.assertIsNotNone(pending)
        self.assertEqual(pending.kind, "combat")
        inv = self._inv_of(self.player.id)
        self.assertEqual((inv["health"], inv["sanity"]), (5, 5))

    def test_3010_high_roll_nothing_happens(self):
        self._resolve(3010, "Неусыпная слежка", rng=self._rng(6))
        self.assertIsNone(reactions.get_pending(self.game))
        inv = self._inv_of(self.player.id)
        self.assertEqual((inv["health"], inv["sanity"]), (5, 5))

    # --- 3014 «Помощь Серебряных Сумерек» ---

    def test_3014_each_investigator_may_choose_one_effect(self):
        other = self._add_investigator()
        res = self._resolve(3014, "Помощь Серебряных Сумерек")
        self.assertEqual(res.effect_errors, [])
        queue = reactions.get_pending_queue(self.game)
        self.assertEqual(len(queue), 2)
        self.assertEqual({p.kind for p in queue}, {"optional"})
        # 1-й соглашается → затем выбор эффекта; 2-й отказывается.
        first_pending = reactions.get_pending(self.game)
        first = first_pending.player_id
        reactions.resolve(self.game, first, first_pending.id, apply=True)
        second_pending = reactions.get_pending(self.game)
        self.assertEqual(second_pending.kind, "optional")
        second = second_pending.player_id
        self.assertEqual(second, other.id)
        reactions.resolve(self.game, second, second_pending.id, apply=False)
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "choose_effect")
        self.assertEqual(pending.player_id, first)
        reactions.resolve(
            self.game, pending.player_id, pending.id, apply=True,
            choice={"variant": 0})
        self.assertEqual(len(self._inv_of(first)["inventory"]["clues"]), 1)
        self.assertEqual(self._inv_of(second)["inventory"]["clues"], [])

    def test_3014_can_decline(self):
        res = self._resolve(3014, "Помощь Серебряных Сумерек")
        self.assertEqual(res.effect_errors, [])
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "optional")
        reactions.resolve(
            self.game, pending.player_id, pending.id, apply=False)
        self.assertIsNone(reactions.get_pending(self.game))
        self.assertEqual(
            self._inv_of(self.player.id)["inventory"]["clues"], [])

    # --- 3023 «Разорванный на куски» ---

    def test_3023_loses_health_per_matching_gate(self):
        self.add_gate("arkham", "зелёный")   # omen=0 → «зелёный»
        self.add_gate("london", "зелёный")
        self.add_gate("amazon", "красный")
        other = self._add_investigator()
        res = self._resolve(3023, "Разорванный на куски")
        self.assertEqual(res.effect_errors, [])
        for pid in (self.player.id, other.id):
            self.assertEqual(self._inv_of(pid)["health"], 3)

    # --- 3035 «Пространственная нестабильность» ---

    def test_3035_discards_matching_gates_and_raises_doom(self):
        self.add_gate("arkham", "зелёный")
        self.add_gate("london", "зелёный")
        self.add_gate("amazon", "красный")
        res = self._resolve(3035, "Пространственная нестабильность")
        self.assertEqual(res.effect_errors, [])
        self.assertEqual(self.state()["doom"], 17)
        self.assertEqual(
            [g["location_id"] for g in self.state()["gates"]], ["amazon"])

    # --- 3036 «Нет покоя павшим» ---

    def test_3036_removes_defeated_investigators_and_their_items(self):
        other = self._add_investigator()
        asset = Card.objects.create(
            external_id=96330, name="Тяжёлый крест", card_type="Актив",
            subtype="Вещь", cost=1, data={"meta": {}}, effect={})
        inv = self._inv_of(other.id)
        inv["defeated"] = True
        inv["inventory"]["assets"].append(
            {"card_id": asset.id, "name": "Тяжёлый крест", "side": 0})
        self.game.save(update_fields=["state"])
        res = self._resolve(3036, "Нет покоя павшим")
        self.assertEqual(res.effect_errors, [])
        self.assertNotIn(str(other.id), self.state()["investigators"])
        self.assertIn(str(self.player.id), self.state()["investigators"])

    # --- 3037 «Гнездо порока» ---

    def _artifact_card(self) -> Card:
        card = Card.objects.create(
            external_id=96340, name="Странный камень", card_type="Артефакт",
            data={"meta": {}}, effect={})
        self.state()["artifact_deck"] = {"cards": [card.id], "discard": []}
        self.game.save(update_fields=["state"])
        return card

    def test_3037_artifact_and_low_roll_penalty(self):
        self._artifact_card()
        res = self._resolve(3037, "Гнездо порока", rng=self._rng(1))
        self.assertEqual(res.effect_errors, [])
        inv = self._inv_of(self.player.id)
        self.assertEqual(
            [a["name"] for a in inv["inventory"]["artifacts"]],
            ["Странный камень"])
        self.assertEqual((inv["health"], inv["sanity"]), (3, 3))

    def test_3037_high_roll_keeps_health(self):
        self._artifact_card()
        res = self._resolve(3037, "Гнездо порока", rng=self._rng(6))
        self.assertEqual(res.effect_errors, [])
        inv = self._inv_of(self.player.id)
        self.assertEqual((inv["health"], inv["sanity"]), (5, 5))

    # --- helpers: монстры поля, эпические карты, колода экспедиции ---

    def _add_monster(self, token_id, name="Гуль", location="arkham",
                     toughness=5, current_health=0, epic=False):
        self.state()["monsters"].append({
            "token_id": token_id, "name": name, "location_id": location,
            "toughness": toughness, "current_health": current_health,
            "horror": None, "damage": None, "epic": epic, "abilities": [],
        })
        self.game.save(update_fields=["state"])

    def _epic_card(self, external_id, name, toughness=5):
        """Карта эпического монстра в БД (разметка ссылается по external_id)."""
        return Card.objects.create(
            external_id=external_id, name=name,
            card_type="Эпический монстр",
            data={"meta": {"Стойкость": str(toughness)}, "sides": [{}]},
            effect={})

    def _defeat_monster(self, token_id):
        """Победа над монстром (путь боя: паспорт монстра + on_defeat)."""
        from apps.game.engine import combat
        from apps.game.engine.state import load_game_state

        state = load_game_state(self.game)
        monster = next(m for m in state.monsters if m.token_id == token_id)
        combat._apply_defeat_effects(self.game, monster, self.player.id)

    def _expedition_deck(self, cards):
        self.state()["encounter_decks"] = {
            "expedition": {"cards": list(cards), "discard": []}}
        self.game.save(update_fields=["state"])

    # --- 3004 «Тёмная сила» ---

    def test_3004_heals_all_monsters(self):
        self._add_monster(1, current_health=3)
        self._add_monster(2, location="london", current_health=2)
        res = self._resolve(3004, "Тёмная сила")
        self.assertEqual(res.effect_errors, [])
        self.assertEqual(
            [m["current_health"] for m in self.state()["monsters"]], [0, 0])

    # --- 3013 «У всего есть цена» ---

    def test_3013_without_conditions_no_question(self):
        res = self._resolve(3013, "У всего есть цена")
        self.assertEqual(res.effect_errors, [])
        self.assertIsNone(reactions.get_pending(self.game))

    def test_3013_debt_instead_of_condition(self):
        self._add_condition(self.player.id, "Проклятие")
        res = self._resolve(3013, "У всего есть цена")
        self.assertEqual(res.effect_errors, [])
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "optional")
        reactions.resolve(self.game, pending.player_id, pending.id, apply=True)
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "condition")
        reactions.resolve(
            self.game, pending.player_id, pending.id, apply=True,
            choice={"condition": "Проклятие"})
        inv = self._inv_of(self.player.id)
        self.assertEqual(
            [c["name"] for c in inv["inventory"]["conditions"]], ["Долг"])

    # --- 3016 «Бремя алчности» / 3017 «Мир содрогается» / 3018 ---

    def _item_card(self, ext_id: int, name: str, card_type: str,
                   subtype: str = "") -> Card:
        """Создаёт карту-предмет (актив/артефакт/заклинание) в БД."""
        return Card.objects.create(
            external_id=ext_id, name=name, card_type=card_type,
            subtype=subtype, data={"meta": {}})

    def _give_item(self, player_id: int, bucket: str, card: Card,
                   subtype: str = "") -> None:
        """Кладёт карту в инвентарь сыщика (с признаком для фильтров)."""
        inv = self._inv_of(player_id)
        inv["inventory"].setdefault(bucket, []).append(
            {"card_id": card.id, "name": card.name, "side": 0,
             "subtype": subtype})
        self.game.save(update_fields=["state"])

    def _madness_card(self) -> Card:
        """Добавляет в колоду состояний карту-«Безумие» (для 3018)."""
        card = Card.objects.create(
            external_id=93901, name="Безумие", card_type="Состояние",
            subtype="Безумие", data={"meta": {"code": "amnesia"}})
        self.state()["condition_deck"]["cards"].append(card.id)
        self.game.save(update_fields=["state"])
        return card

    def test_3016_discard_any_items_then_lose_health_per_remaining(self):
        knife = self._item_card(93601, "Нож", "Актив", "Вещь — Оружие")
        idol = self._item_card(93602, "Идол", "Артефакт",
                               "Вещь — Волшебная")
        ally = self._item_card(93603, "Помощник", "Актив",
                               "Союзник — Персонаж")
        self._give_item(self.player.id, "assets", knife, "Вещь — Оружие")
        self._give_item(self.player.id, "artifacts", idol, "Вещь — Волшебная")
        self._give_item(self.player.id, "assets", ally, "Союзник — Персонаж")
        res = self._resolve(3016, "Бремя алчности")
        self.assertEqual(res.effect_errors, [])
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "items")
        self.assertEqual(pending.player_id, self.player.id)
        self.assertEqual(
            sorted(pending.options), sorted([str(knife.id), str(idol.id)]))
        reactions.resolve(
            self.game, pending.player_id, pending.id, apply=True,
            choice={"card_ids": [knife.id]})
        inv = self._inv_of(self.player.id)
        # Осталась одна вещь (идол); союзник — не «вещь».
        self.assertEqual(inv["health"], 4)
        self.assertEqual(
            [a["card_id"] for a in inv["inventory"]["assets"]], [ally.id])
        self.assertEqual(
            [a["card_id"] for a in inv["inventory"]["artifacts"]], [idol.id])

    def test_3017_expedition_and_neighbor_lose_health_and_delayed(self):
        inside = self._add_investigator("london")
        far = self._add_investigator("space-2")
        self.state()["expedition"] = {"location_id": "london"}
        self.state()["world"]["london"]["name"] = "Лондон"
        london_card = Card.objects.create(
            external_id=93701, name="Лондон #1",
            card_type="Экспедиционный контакт",
            data={"sides": [{"side": 0, "title": "Лондон"}]})
        paris_card = Card.objects.create(
            external_id=93702, name="Париж #1",
            card_type="Экспедиционный контакт",
            data={"sides": [{"side": 0, "title": "Париж"}]})
        self.state()["encounter_decks"] = {"expedition": {
            "cards": [london_card.id, paris_card.id], "discard": []}}
        self.game.save(update_fields=["state"])
        res = self._resolve(3017, "Мир содрогается")
        self.assertEqual(res.effect_errors, [])
        # Ведущий (arkham — соседняя с london) и сыщик в самой локации
        # экспедиции теряют 2 здоровья и задержаны; дальний — нет.
        for pid in (self.player.id, inside.id):
            inv = self._inv_of(pid)
            self.assertEqual(inv["health"], 3, pid)
            self.assertTrue(inv["delayed"], pid)
        far_inv = self._inv_of(far.id)
        self.assertEqual(far_inv["health"], 5)
        self.assertFalse(far_inv["delayed"])
        deck = self.state()["encounter_decks"]["expedition"]
        self.assertEqual(deck["cards"], [paris_card.id])

    def test_3018_discard_spells_then_lose_sanity_and_madness(self):
        self._madness_card()
        eye = self._item_card(93801, "Око", "Заклинание", "Ореол")
        sigil = self._item_card(93802, "Печать", "Заклинание", "Ритуал")
        self._give_item(self.player.id, "spells", eye, "Ореол")
        self._give_item(self.player.id, "spells", sigil, "Ритуал")
        res = self._resolve(3018, "Предательская магия")
        self.assertEqual(res.effect_errors, [])
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "items")
        self.assertEqual(
            sorted(pending.options), sorted([str(eye.id), str(sigil.id)]))
        reactions.resolve(
            self.game, pending.player_id, pending.id, apply=True,
            choice={"card_ids": [sigil.id]})
        inv = self._inv_of(self.player.id)
        # Сброшено одно заклинание → осталось одно → 1 рассудок и безумие.
        self.assertEqual(inv["sanity"], 4)
        self.assertEqual(
            [c["name"] for c in inv["inventory"]["conditions"]], ["Безумие"])
        self.assertEqual(
            [s["card_id"] for s in inv["inventory"]["spells"]], [eye.id])

    def test_3018_without_spells_nothing_happens(self):
        self._madness_card()
        res = self._resolve(3018, "Предательская магия")
        self.assertEqual(res.effect_errors, [])
        self.assertIsNone(reactions.get_pending(self.game))
        inv = self._inv_of(self.player.id)
        self.assertEqual(inv["sanity"], 5)
        self.assertEqual(inv["inventory"]["conditions"], [])

    # --- 3028 «Призыв Старцев» ---

    def test_3028_spawns_monster_in_each_cultist_location(self):
        self._add_monster(1, name="Культист", location="arkham")
        self._add_monster(2, name="Культист", location="london")
        self._add_monster(3, name="Гуль", location="amazon")
        res = self._resolve(3028, "Призыв Старцев")
        self.assertEqual(res.effect_errors, [])
        # Колода монстров пуста → заглушка «Монстр» в каждой локации
        # с культистом
        spawned = [
            m for m in self.state()["monsters"] if m["name"] == "Монстр"
        ]
        self.assertEqual(
            sorted(m["location_id"] for m in spawned), ["arkham", "london"])
        self.assertEqual(len(spawned), 2)

    # --- 3032 «Реки крови» ---

    def test_3032_discard_chosen_monster_and_lose_its_toughness(self):
        self._add_monster(1, name="Гуль", location="arkham", toughness=2)
        self._add_monster(2, name="Глубокий", location="london", toughness=4)
        res = self._resolve(3032, "Реки крови")
        self.assertEqual(res.effect_errors, [])
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "monster")
        reactions.resolve(
            self.game, pending.player_id, pending.id, apply=True,
            choice={"monster_token_id": 2})
        inv = self._inv_of(self.player.id)
        self.assertEqual(inv["health"], 1)   # 5 - 4 (стойкость)
        self.assertEqual(
            [m["token_id"] for m in self.state()["monsters"]], [1])

    # --- 3033 «То, что гложет» ---

    def test_3033_doom_if_gate_symbol_differs_from_omen(self):
        self.add_gate("arkham", "зелёный")   # omen=0 → «зелёный»
        self.add_gate("london", "красный")
        res = self._resolve(3033, "То, что гложет")
        self.assertEqual(res.effect_errors, [])
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "gate")
        reactions.resolve(
            self.game, pending.player_id, pending.id, apply=True,
            location="london")
        self.assertEqual(self.state()["doom"], 16)
        self.assertEqual(
            [g["location_id"] for g in self.state()["gates"]], ["arkham"])

    def test_3033_matching_symbol_raises_no_doom(self):
        self.add_gate("arkham", "зелёный")
        self.add_gate("london", "красный")
        res = self._resolve(3033, "То, что гложет")
        self.assertEqual(res.effect_errors, [])
        pending = reactions.get_pending(self.game)
        reactions.resolve(
            self.game, pending.player_id, pending.id, apply=True,
            location="arkham")
        self.assertEqual(self.state()["doom"], 15)
        self.assertEqual(
            [g["location_id"] for g in self.state()["gates"]], ["london"])

    # --- 3038 «Покупка информации» ---

    def test_3038_clues_equal_successes(self):
        res = self._resolve(3038, "Покупка информации", rng=self._rng(6))
        self.assertEqual(res.effect_errors, [])
        inv = self._inv_of(self.player.id)
        self.assertEqual(len(inv["inventory"]["clues"]), 2)

    def test_3038_failed_check_gives_no_clues(self):
        res = self._resolve(3038, "Покупка информации", rng=self._rng(1))
        self.assertEqual(res.effect_errors, [])
        inv = self._inv_of(self.player.id)
        self.assertEqual(inv["inventory"]["clues"], [])

    # --- 3034 «Охрана границ» (Процесс: on_enter + Расплата) ---

    def _imprisonment_card(self) -> None:
        card = Card.objects.create(
            external_id=96334, name="Заключение", card_type="Состояние",
            subtype="Препятствие",
            data={"meta": {"code": "imprisonment"}})
        self.state()["condition_deck"]["cards"].append(card.id)
        self.game.save(update_fields=["state"])

    def test_3034_enter_delays_chosen_investigator(self):
        other = self._add_investigator()
        res = self._resolve_ongoing(3034, "Охрана границ")
        self.assertEqual(res.effect_errors, [])
        self.assertEqual(len(self.state()["processes"]), 1)
        pending = reactions.get_pending(self.game)
        self.assertIsNotNone(pending)
        self.assertEqual(pending.kind, "player")
        reactions.resolve(
            self.game, pending.player_id, pending.id, apply=True,
            choice={"player_id": other.id})
        self.assertTrue(self._inv_of(other.id)["delayed"])
        self.assertFalse(self._inv_of(self.player.id)["delayed"])

    def test_3034_single_investigator_delayed_without_question(self):
        self._resolve_ongoing(3034, "Охрана границ")
        self.assertIsNone(reactions.get_pending(self.game))
        self.assertTrue(self._inv_of(self.player.id)["delayed"])

    def test_3034_reckoning_failed_check_delays_and_imprisons(self):
        self._imprisonment_card()
        self._resolve_ongoing(3034, "Охрана границ")
        # Сбрасываем задержание от входа в игру, чтобы увидеть Расплату
        self.state()["investigators"][str(self.player.id)]["delayed"] = False
        self.game.save(update_fields=["state"])
        effect_hooks.apply_reckoning(self.game, rng=self._rng(1))
        inv = self._inv_of(self.player.id)
        self.assertTrue(inv["delayed"])
        self.assertEqual(
            [c["name"] for c in inv["inventory"]["conditions"]],
            ["Заключение"])
        self.assertEqual(self.state()["processes"], [])

    # --- 3041/3049/3051 слухи: эпический монстр и его победа ---

    def test_3041_enter_spawns_epic_and_its_defeat_ends_rumor(self):
        self._epic_card(3902, "Прядильщик Сетей")
        self.state()["world"]["space-9"] = {"type": "wild", "decks": []}
        self.game.save(update_fields=["state"])
        res = self._resolve_ongoing(
            3041, "Паутина между мирами", kind="Процесс — слух")
        self.assertEqual(res.effect_errors, [])
        self.assertEqual(
            [r["name"] for r in self.state()["rumors"]],
            ["Паутина между мирами"])
        monsters = self.state()["monsters"]
        self.assertEqual(
            [(m["name"], m["location_id"], m["epic"]) for m in monsters],
            [("Прядильщик Сетей", "space-9", True)])
        self._defeat_monster(monsters[0]["token_id"])
        self.assertEqual(self.state()["rumors"], [])

    def test_3041_other_monster_defeat_keeps_rumor(self):
        self._epic_card(3902, "Прядильщик Сетей")
        self.state()["world"]["space-9"] = {"type": "wild", "decks": []}
        self.game.save(update_fields=["state"])
        self._resolve_ongoing(
            3041, "Паутина между мирами", kind="Процесс — слух")
        self._add_monster(99, name="Гуль", location="arkham")
        self._defeat_monster(99)
        self.assertEqual(len(self.state()["rumors"]), 1)

    def test_3049_enter_spawns_tik_taki(self):
        self._epic_card(3906, "Тик-Таки")
        self.state()["world"]["space-21"] = {"type": "wild", "decks": []}
        self.game.save(update_fields=["state"])
        res = self._resolve_ongoing(
            3049, "Утраченное знание", kind="Процесс — слух")
        self.assertEqual(res.effect_errors, [])
        self.assertEqual(
            [(m["name"], m["location_id"])
             for m in self.state()["monsters"]],
            [("Тик-Таки", "space-21")])

    def test_3051_enter_spawns_rider_and_defeat_ends_rumor(self):
        self._epic_card(3908, "Оседлавший Ветер")
        self.state()["world"]["space-4"] = {"type": "wild", "decks": []}
        self.game.save(update_fields=["state"])
        res = self._resolve_ongoing(
            3051, "Оседлавший Ветер", kind="Процесс — слух")
        self.assertEqual(res.effect_errors, [])
        monsters = self.state()["monsters"]
        self.assertEqual(
            [(m["name"], m["location_id"]) for m in monsters],
            [("Оседлавший Ветер", "space-4")])
        self._defeat_monster(monsters[0]["token_id"])
        self.assertEqual(self.state()["rumors"], [])

    # --- 3043 «Тайны прошлого» (пассив + Расплата) ---

    def _expedition_world(self):
        self.state()["world"]["london"] = {
            "id": "london", "name": "Лондон", "type": "city", "decks": []}
        self.state()["expedition"] = {"location_id": "london"}
        self.game.save(update_fields=["state"])

    def test_3043_reckoning_removes_expedition_cards_and_loses(self):
        contact = Card.objects.create(
            external_id=96343, name="Лондон #1",
            card_type="Экспедиционный контакт",
            data={"meta": {}, "sides": [{"title": "Лондон"}]}, effect={})
        self._expedition_world()
        self._expedition_deck([contact.id])
        res = self._resolve_ongoing(
            3043, "Тайны прошлого", kind="Процесс — слух")
        self.assertEqual(res.effect_errors, [])
        effect_hooks.apply_reckoning(self.game, rng=self._rng(1))
        deck = self.state()["encounter_decks"]["expedition"]
        self.assertEqual(deck["cards"], [])
        self.assertEqual(self.state()["outcome"], "defeat")

    def test_3043_reckoning_with_other_location_cards_no_defeat(self):
        other = Card.objects.create(
            external_id=96344, name="Аркхэм #1",
            card_type="Экспедиционный контакт",
            data={"meta": {}, "sides": [{"title": "Аркхэм"}]}, effect={})
        self._expedition_world()
        self._expedition_deck([other.id])
        res = self._resolve_ongoing(
            3043, "Тайны прошлого", kind="Процесс — слух")
        self.assertEqual(res.effect_errors, [])
        effect_hooks.apply_reckoning(self.game, rng=self._rng(1))
        self.assertIsNone(self.state().get("outcome"))
        self.assertEqual(len(self.state()["rumors"]), 1)
        deck = self.state()["encounter_decks"]["expedition"]
        self.assertEqual(deck["cards"], [other.id])


    # --- Механики блока 17: has_item по подтипу, reckoning.scope,
    #     контакт слуха, сброс улик с ограничением ---

    def _condition_card(self, ext_id: int, name: str, subtype: str,
                        code: str = "test") -> Card:
        """Карта состояния с признаком (без добавления в колоду)."""
        return Card.objects.create(
            external_id=ext_id, name=name, card_type="Состояние",
            subtype=subtype, data={"meta": {"code": code}})

    def _condition_in_deck(self, ext_id: int, name: str, subtype: str,
                           code: str = "test") -> Card:
        """Карта состояния + в колоде состояний партии."""
        card = self._condition_card(ext_id, name, subtype, code)
        self.state()["condition_deck"]["cards"].append(card.id)
        self.game.save(update_fields=["state"])
        return card

    def _add_condition_item(self, pid: int, name: str, subtype: str,
                            card: Card) -> None:
        inv = self._inv_of(pid)
        inv["inventory"]["conditions"].append({
            "card_id": card.id, "name": name, "subtype": subtype, "side": 0})
        self.game.save(update_fields=["state"])

    def _add_object(self, ext_id: int, card_type: str, name: str = "Вещь",
                    subtype: str = "", effect=None) -> Card:
        """Карта-объект (актив/состояние/монстр/карта Мифа) в БД."""
        return Card.objects.create(
            external_id=ext_id, name=name, card_type=card_type,
            subtype=subtype, data={"meta": {}}, effect=effect or {})

    # --- 3003 «Становится только хуже» ---

    def test_3003_loses_by_conditions_and_clamped_clues(self):
        other = self._add_investigator()
        injury = self._condition_card(96701, "Травма", "Травма", "injury")
        madness = self._condition_card(96702, "Безумие", "Безумие", "madness")
        agreement = self._condition_card(
            96703, "Соглашение", "Соглашение", "agreement")
        self._add_condition_item(self.player.id, "Травма", "Травма", injury)
        self._add_condition_item(self.player.id, "Безумие", "Безумие", madness)
        self._add_condition_item(
            self.player.id, "Соглашение", "Соглашение", agreement)
        self._inv_of(self.player.id)["inventory"]["clues"] = [
            {"location_id": ""}]
        self._inv_of(other.id)["inventory"]["clues"] = [{"location_id": ""}]
        self.game.save(update_fields=["state"])
        res = self._resolve(3003, "Становится только хуже")
        self.assertEqual(res.effect_errors, [])
        inv = self._inv_of(self.player.id)
        self.assertEqual(inv["health"], 4)
        self.assertEqual(inv["sanity"], 4)
        self.assertEqual(inv["inventory"]["clues"], [])
        other_inv = self._inv_of(other.id)
        self.assertEqual(other_inv["health"], 5)
        self.assertEqual(other_inv["sanity"], 5)
        self.assertEqual(len(other_inv["inventory"]["clues"]), 1)

    # --- 3006 «Буря» ---

    def test_3006_discards_clues_equal_rumors(self):
        other = self._add_investigator()
        self.state()["rumors"] = [
            {"card_id": 1, "location_id": "arkham"},
            {"card_id": 2, "location_id": "london"},
        ]
        self._inv_of(self.player.id)["inventory"]["clues"] = [
            {"location_id": ""}] * 3
        self._inv_of(other.id)["inventory"]["clues"] = [{"location_id": ""}]
        self.game.save(update_fields=["state"])
        res = self._resolve(3006, "Буря")
        self.assertEqual(res.effect_errors, [])
        self.assertEqual(
            len(self._inv_of(self.player.id)["inventory"]["clues"]), 1)
        self.assertEqual(self._inv_of(other.id)["inventory"]["clues"], [])

    # --- 3020 «Аресты по делу об убийствах» ---

    def test_3020_city_with_weapon_fail_discards_weapon_and_imprisons(self):
        self._imprisonment_card()
        other = self._add_investigator()
        weapon = self._add_object(96720, "Актив", "Нож", "Вещь — Оружие")
        self._inv_of(self.player.id)["inventory"]["assets"].append({
            "card_id": weapon.id, "name": "Нож",
            "subtype": "Вещь — Оружие", "side": 0})
        self.game.save(update_fields=["state"])
        res = self._resolve(
            3020, "Аресты по делу об убийствах", rng=self._rng(1))
        self.assertEqual(res.effect_errors, [])
        inv = self._inv_of(self.player.id)
        self.assertEqual(inv["inventory"]["assets"], [])
        self.assertEqual(
            [c["code"] for c in inv["inventory"]["conditions"]],
            ["imprisonment"])
        self.assertEqual(self._inv_of(other.id)["inventory"]["conditions"], [])

    def test_3020_success_keeps_weapon(self):
        self._imprisonment_card()
        weapon = self._add_object(96721, "Актив", "Нож", "Вещь — Оружие")
        self._inv_of(self.player.id)["inventory"]["assets"].append({
            "card_id": weapon.id, "name": "Нож",
            "subtype": "Вещь — Оружие", "side": 0})
        self.game.save(update_fields=["state"])
        res = self._resolve(
            3020, "Аресты по делу об убийствах", rng=self._rng(6))
        self.assertEqual(res.effect_errors, [])
        inv = self._inv_of(self.player.id)
        self.assertEqual(len(inv["inventory"]["assets"]), 1)
        self.assertEqual(inv["inventory"]["conditions"], [])

    # --- 3025 «Нарастающий ужас» ---

    def test_3025_reckoning_monsters_twice(self):
        monster = self._add_object(96725, "Монстр", "Гуль", effect={
            "back": {"trigger": "on_reckoning", "steps": [
                {"op": "modify_doom", "amount": 1}]}})
        self.state()["monsters"] = [{
            "token_id": 1, "card_id": monster.id, "name": "Гуль",
            "location_id": "arkham", "toughness": 2, "current_health": 0,
            "horror": None, "damage": None, "epic": False, "abilities": []}]
        rumor = self._add_object(96726, "Карта Мифа", "Слух", effect={
            "trigger": "on_reckoning", "steps": [
                {"op": "place_card_token", "kind": "clue"}]})
        self.state()["rumors"] = [{
            "card_id": rumor.id, "name": "Слух", "location_id": "arkham"}]
        self.game.save(update_fields=["state"])
        before = self.state()["doom"]
        res = self._resolve(3025, "Нарастающий ужас")
        self.assertEqual(res.effect_errors, [])
        self.assertEqual(self.state()["doom"], before + 2)
        self.assertEqual(
            self.state()["rumors"][0].get("tokens", {}).get("clue", 0), 0)

    # --- 3027 «Связанный тёмной волей» ---

    def test_3027_reckoning_conditions_with_ones(self):
        cond = self._add_object(96727, "Состояние", "Связанный", effect={
            "trigger": "on_reckoning", "steps": [{
                "op": "check", "target": "self", "skill": "Воля",
                "then": [{"op": "gain", "target": "self", "clues": 1}],
                "else": [{"op": "lose", "target": "self", "sanity": 1}],
            }]})
        self._add_condition_item(
            self.player.id, "Связанный", "Напасть", cond)
        monster = self._add_object(96728, "Монстр", "Гуль", effect={
            "back": {"trigger": "on_reckoning", "steps": [
                {"op": "modify_doom", "amount": 1}]}})
        self.state()["monsters"] = [{
            "token_id": 1, "card_id": monster.id, "name": "Гуль",
            "location_id": "arkham", "toughness": 2, "current_health": 0,
            "horror": None, "damage": None, "epic": False, "abilities": []}]
        self.game.save(update_fields=["state"])
        before_doom = self.state()["doom"]
        res = self._resolve(3027, "Связанный тёмной волей", rng=self._rng(6))
        self.assertEqual(res.effect_errors, [])
        inv = self._inv_of(self.player.id)
        self.assertEqual(inv["sanity"], 4)
        self.assertEqual(inv["inventory"]["clues"], [])
        self.assertEqual(self.state()["doom"], before_doom)

    # --- 3031 «Неожиданное предательство» ---

    def test_3031_ally_holder_loses_health_and_ally(self):
        other = self._add_investigator()
        ally = self._add_object(96731, "Актив", "Доктор", "Союзник")
        self._inv_of(self.player.id)["inventory"]["assets"].append({
            "card_id": ally.id, "name": "Доктор",
            "subtype": "Союзник", "side": 0})
        self.game.save(update_fields=["state"])
        res = self._resolve(3031, "Неожиданное предательство")
        self.assertEqual(res.effect_errors, [])
        inv = self._inv_of(self.player.id)
        self.assertEqual(inv["health"], 2)
        self.assertEqual(inv["inventory"]["assets"], [])
        other_inv = self._inv_of(other.id)
        self.assertEqual(other_inv["health"], 5)
        self.assertEqual(other_inv["inventory"]["assets"], [])

    # --- Контакт слуха: 3042 / 3045 / 3047 / 3050 ---

    def _rumor_in_state(self, ext_id: int, name: str, *,
                        location: str = "arkham", tokens=None) -> Card:
        """Карта-слух с разметкой и активная запись в state (с жетонами)."""
        card = Card.objects.create(
            external_id=ext_id, name=name, card_type="Карта Мифа",
            data={"meta": {"Признак": "Процесс — слух"},
                  "sides": [{"body_text": "текст"}]},
            effect=self._load_effect(ext_id))
        self.state()["rumors"].append({
            "card_id": card.id, "name": name, "kind": "Процесс — слух",
            "location_id": location, "tokens": dict(tokens or {})})
        self.game.save(update_fields=["state"])
        return card

    def test_3042_contact_success_spends_half_to_end_rumor(self):
        self._add_investigator()
        card = self._rumor_in_state(3042, "Растущее безумие")
        self._inv_of(self.player.id)["inventory"]["clues"] = [
            {"location_id": ""}]
        self.game.save(update_fields=["state"])
        res = encounters.resolve_encounter(
            self.game, self.player.id, f"rumor:{card.id}",
            rng=self._rng(6))
        self.assertEqual(res.effect_errors, [])
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "optional")
        self.assertEqual(pending.cost.clues, 1)  # половина [2 сыщиков]
        reactions.resolve(self.game, self.player.id, pending.id, apply=True)
        self.assertEqual(self.state()["rumors"], [])
        self.assertEqual(
            self._inv_of(self.player.id)["inventory"]["clues"], [])

    def test_3042_contact_fail_keeps_rumor(self):
        card = self._rumor_in_state(3042, "Растущее безумие")
        res = encounters.resolve_encounter(
            self.game, self.player.id, f"rumor:{card.id}",
            rng=self._rng(1))
        self.assertEqual(res.effect_errors, [])
        self.assertIsNone(reactions.get_pending(self.game))
        self.assertEqual(len(self.state()["rumors"]), 1)

    def test_3042_reckoning_gains_madness_and_discards_elder_tokens(self):
        self._condition_in_deck(96740, "Безумие", "Безумие", "madness")
        self._rumor_in_state(
            3042, "Растущее безумие", tokens={"elder": 2})
        effect_hooks.apply_reckoning(self.game, rng=self._rng(1))
        inv = self._inv_of(self.player.id)
        self.assertEqual(
            [c["name"] for c in inv["inventory"]["conditions"]], ["Безумие"])
        tokens = self.state()["rumors"][0]["tokens"]
        self.assertEqual(tokens["elder"], 1)

    def test_3045_contact_cost_reduced_by_health_tokens(self):
        self._add_investigator()
        card = self._rumor_in_state(
            3045, "Эпидемия", tokens={"health": 1})
        self._inv_of(self.player.id)["inventory"]["clues"] = [
            {"location_id": ""}]
        self.game.save(update_fields=["state"])
        res = encounters.resolve_encounter(
            self.game, self.player.id, f"rumor:{card.id}",
            rng=self._rng(1))
        self.assertEqual(res.effect_errors, [])
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "optional")
        # 2 сыщика - 1 жетон здоровья = 1 улика
        self.assertEqual(pending.cost.clues, 1)
        reactions.resolve(self.game, self.player.id, pending.id, apply=True)
        self.assertEqual(self.state()["rumors"], [])

    def test_3045_reckoning_places_health_token_and_hurts_all(self):
        other = self._add_investigator()
        self._rumor_in_state(3045, "Эпидемия", tokens={"health": 1})
        effect_hooks.apply_reckoning(self.game, rng=self._rng(1))
        self.assertEqual(
            self.state()["rumors"][0]["tokens"]["health"], 2)
        self.assertEqual(self._inv_of(self.player.id)["health"], 3)
        self.assertEqual(self._inv_of(other.id)["health"], 3)

    def test_3047_contact_success_spends_half_to_end_rumor(self):
        self._add_investigator()
        card = self._rumor_in_state(
            3047, "Миры сталкиваются", tokens={"elder": 2})
        self._inv_of(self.player.id)["inventory"]["clues"] = [
            {"location_id": ""}]
        self.game.save(update_fields=["state"])
        res = encounters.resolve_encounter(
            self.game, self.player.id, f"rumor:{card.id}",
            rng=self._rng(6))
        self.assertEqual(res.effect_errors, [])
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "optional")
        self.assertEqual(pending.cost.clues, 1)
        reactions.resolve(self.game, self.player.id, pending.id, apply=True)
        self.assertEqual(self.state()["rumors"], [])

    def test_3047_reckoning_discards_half_of_gates_elder_tokens(self):
        self.add_gate("arkham", "синий")
        self.add_gate("london", "зелёный")
        self.add_gate("arkham", "красный")
        self._rumor_in_state(
            3047, "Миры сталкиваются", tokens={"elder": 3})
        effect_hooks.apply_reckoning(self.game, rng=self._rng(1))
        # половина от 3 врат = 2 (вверх)
        self.assertEqual(
            self.state()["rumors"][0]["tokens"]["elder"], 1)

    def test_3050_contact_success_spends_half_to_end_rumor(self):
        self._add_investigator()
        card = self._rumor_in_state(3050, "Звёзды выстроились")
        self._inv_of(self.player.id)["inventory"]["clues"] = [
            {"location_id": ""}]
        self.game.save(update_fields=["state"])
        res = encounters.resolve_encounter(
            self.game, self.player.id, f"rumor:{card.id}",
            rng=self._rng(6))
        self.assertEqual(res.effect_errors, [])
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "optional")
        reactions.resolve(self.game, self.player.id, pending.id, apply=True)
        self.assertEqual(self.state()["rumors"], [])

    def test_3050_reckoning_advances_omen(self):
        self._rumor_in_state(3050, "Звёзды выстроились")
        before = self.state()["omen"]
        effect_hooks.apply_reckoning(self.game, rng=self._rng(1))
        self.assertEqual(self.state()["omen"], (before + 1) % 4)


    # --- Механики блока 18: 3007, 3011, 3021, 3022, 3026, 3030, 3044,
    #     3046, 3048 ---

    def _solved_mystery_state(self) -> Card:
        """Разгаданная тайна в счётчике + её карта в сбросе колоды тайн."""
        card = Card.objects.create(
            external_id=93401, name="Тайна разгаданная", card_type="Тайна",
            data={})
        self.state()["mysteries"] = {
            "required": 3,
            "current": {"card_id": 93402, "name": "Тайна текущая",
                        "target": 3},
            "solved": [{"card_id": card.id, "name": card.name}],
        }
        self.state()["mystery_deck"] = {
            "cards": [93403], "discard": [card.id]}
        self.game.save(update_fields=["state"])
        return card

    def _process_in_state(self, name: str, effect: dict) -> Card:
        """Активный процесс с заданным эффектом (для наблюдаемых Расплат)."""
        type(self)._seq += 1
        card = Card.objects.create(
            external_id=95000 + type(self)._seq, name=name,
            card_type="Карта Мифа",
            data={"meta": {"Признак": "Процесс"},
                  "sides": [{"body_text": "текст"}]},
            effect=effect)
        self.state()["processes"].append({
            "card_id": card.id, "name": name, "kind": "Процесс",
            "location_id": ""})
        self.game.save(update_fields=["state"])
        return card

    def _monster_in_state(self, token_id: int, location: str,
                          name: str = "Гуль") -> None:
        """Обычный монстр на поле (стойкость 1)."""
        self.state()["monsters"].append({
            "token_id": token_id, "name": name, "location_id": location,
            "toughness": 1})
        self.game.save(update_fields=["state"])

    # --- 3007 «Всё напрасно» ---

    def test_3007_without_clues_returns_solved_mystery(self):
        mystery = self._solved_mystery_state()
        res = self._resolve(3007, "Всё напрасно")
        self.assertEqual(res.effect_errors, [])
        # Улик нет — группа заплатить не может: выбор не предлагается,
        # разгаданная тайна сразу возвращается в колоду.
        self.assertIsNone(reactions.get_pending(self.game))
        self.assertEqual(self.state()["mysteries"]["solved"], [])
        deck = self.state()["mystery_deck"]
        self.assertIn(mystery.id, deck["cards"])
        self.assertEqual(deck["discard"], [])

    def test_3007_group_spends_clues_of_several_investigators(self):
        others = [self._add_investigator() for _ in range(3)]
        self._solved_mystery_state()
        self._inv_of(self.player.id)["inventory"]["clues"] = [
            {"location_id": ""}]
        self._inv_of(others[0].id)["inventory"]["clues"] = [
            {"location_id": ""}]
        self.game.save(update_fields=["state"])
        res = self._resolve(3007, "Всё напрасно")
        self.assertEqual(res.effect_errors, [])
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "optional")
        self.assertTrue(pending.joint)
        self.assertEqual(pending.cost.clues, 2)  # половина [4 сыщиков]
        reactions.resolve(
            self.game, pending.player_id, pending.id, apply=True)
        # 2 улики собраны с двух сыщиков: по 1 с ведущего и со второго
        self.assertEqual(
            self._inv_of(self.player.id)["inventory"]["clues"], [])
        self.assertEqual(
            self._inv_of(others[0].id)["inventory"]["clues"], [])
        self.assertEqual(len(self.state()["mysteries"]["solved"]), 1)

    def test_3007_decline_returns_mystery_to_deck(self):
        mystery = self._solved_mystery_state()
        self._inv_of(self.player.id)["inventory"]["clues"] = [
            {"location_id": ""}]
        self.game.save(update_fields=["state"])
        self._resolve(3007, "Всё напрасно")
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "optional")
        reactions.resolve(
            self.game, pending.player_id, pending.id, apply=False)
        self.assertEqual(self.state()["mysteries"]["solved"], [])
        self.assertIn(mystery.id, self.state()["mystery_deck"]["cards"])

    # --- 3011 «Доброе предзнаменование» ---

    def test_3011_moves_omen_without_doom(self):
        self.add_gate("arkham", "красный")
        self._resolve(3011, "Доброе предзнаменование")
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "optional")
        reactions.resolve(
            self.game, pending.player_id, pending.id, apply=True)
        omen = reactions.get_pending(self.game)
        self.assertEqual(omen.kind, "omen")
        # 4 деления круга; «синий» встречается дважды — выбирается позиция
        self.assertEqual(omen.options, ["0", "1", "2", "3"])
        self.assertEqual(
            [c.label for c in omen.choices],
            ["деление 1: зелёный", "деление 2: синий",
             "деление 3: красный", "деление 4: синий"])
        reactions.resolve(
            self.game, omen.player_id, omen.id, apply=True,
            choice={"omen": 2})
        self.assertEqual(self.state()["omen"], 2)
        self.assertEqual(mythos.omen_symbol(self.game), "красный")
        # «не повышая безысходность»: врата «красный» doom не меняют
        self.assertEqual(self.state()["doom"], 15)

    def test_3011_can_decline(self):
        self._resolve(3011, "Доброе предзнаменование")
        pending = reactions.get_pending(self.game)
        reactions.resolve(
            self.game, pending.player_id, pending.id, apply=False)
        self.assertIsNone(reactions.get_pending(self.game))
        self.assertEqual(self.state()["omen"], 0)

    # --- 3021 «Мир не сдаётся» ---

    def test_3021_removes_monster_from_own_location(self):
        self._monster_in_state(1, "arkham")
        self._monster_in_state(2, "london")
        res = self._resolve(3021, "Мир не сдаётся")
        self.assertEqual(res.effect_errors, [])
        optional = reactions.get_pending(self.game)
        self.assertEqual(optional.kind, "optional")
        reactions.resolve(
            self.game, optional.player_id, optional.id, apply=True)
        choice = reactions.get_pending(self.game)
        self.assertEqual(choice.kind, "choose_effect")
        reactions.resolve(
            self.game, choice.player_id, choice.id, apply=True,
            choice={"variant": 2})
        # сброшен монстр ИМЕННО из локации сыщика (Аркхэм), не из Лондона
        self.assertEqual(
            [m["token_id"] for m in self.state()["monsters"]], [2])

    def test_3021_restores_health(self):
        self._inv_of(self.player.id)["health"] = 1
        self.game.save(update_fields=["state"])
        self._resolve(3021, "Мир не сдаётся")
        optional = reactions.get_pending(self.game)
        reactions.resolve(
            self.game, optional.player_id, optional.id, apply=True)
        choice = reactions.get_pending(self.game)
        reactions.resolve(
            self.game, choice.player_id, choice.id, apply=True,
            choice={"variant": 0})
        self.assertEqual(self._inv_of(self.player.id)["health"], 3)

    # --- 3022 «Предложение» ---

    def test_3022_dark_pact_ends_chosen_rumor(self):
        first = self._rumor_in_state(3042, "Растущее безумие")
        second = self._rumor_in_state(3045, "Эпидемия")
        res = self._resolve(3022, "Предложение")
        self.assertEqual(res.effect_errors, [])
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "optional")
        reactions.resolve(
            self.game, pending.player_id, pending.id, apply=True)
        pick = reactions.get_pending(self.game)
        self.assertEqual(pick.kind, "ongoing")
        self.assertEqual(set(pick.options), {str(first.id), str(second.id)})
        reactions.resolve(
            self.game, pick.player_id, pick.id, apply=True,
            choice={"ongoing_card_id": second.id})
        self.assertEqual(
            [r["card_id"] for r in self.state()["rumors"]], [first.id])
        inv = self._inv_of(self.player.id)
        self.assertEqual(
            [c["name"] for c in inv["inventory"]["conditions"]],
            ["Тёмная сделка"])

    def test_3022_without_rumors_nothing_happens(self):
        res = self._resolve(3022, "Предложение")
        self.assertEqual(res.effect_errors, [])
        self.assertIsNone(reactions.get_pending(self.game))

    # --- 3026 «Извне» ---

    def _reckoning_counter(self) -> Card:
        """Процесс-счётчик: на Расплату кладёт жетон Древних на себя."""
        return self._process_in_state("Счётчик Расплат", {
            "trigger": "on_reckoning",
            "steps": [{"op": "place_card_token", "kind": "elder",
                       "count": 1}],
        })

    def test_3026_decline_runs_mythos_reckoning_twice(self):
        self._reckoning_counter()
        self._inv_of(self.player.id)["inventory"]["clues"] = [
            {"location_id": ""}]
        self.game.save(update_fields=["state"])
        res = self._resolve(3026, "Извне")
        self.assertEqual(res.effect_errors, [])
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "optional")
        self.assertTrue(pending.joint)
        reactions.resolve(
            self.game, pending.player_id, pending.id, apply=False)
        self.assertEqual(
            self.state()["processes"][0]["tokens"]["elder"], 2)
        self.assertEqual(
            len(self._inv_of(self.player.id)["inventory"]["clues"]), 1)

    def test_3026_group_pays_clues_no_reckoning(self):
        self._reckoning_counter()
        self._inv_of(self.player.id)["inventory"]["clues"] = [
            {"location_id": ""}]
        self.game.save(update_fields=["state"])
        self._resolve(3026, "Извне")
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.cost.clues, 1)  # половина [1 сыщик] — вверх
        reactions.resolve(
            self.game, pending.player_id, pending.id, apply=True)
        self.assertEqual(
            self.state()["processes"][0]["tokens"]["elder"], 0)
        self.assertEqual(
            self._inv_of(self.player.id)["inventory"]["clues"], [])

    # --- 3030 «Обнищание» ---

    def test_3030_enter_discards_reserve(self):
        a = Card.objects.create(
            external_id=93301, name="Актив A", card_type="Актив", cost=1,
            data={"meta": {}}, effect={})
        b = Card.objects.create(
            external_id=93302, name="Актив B", card_type="Актив", cost=2,
            data={"meta": {}}, effect={})
        self.state()["asset_reserve"] = [a.id, b.id]
        self.state()["asset_deck"] = {"cards": [], "discard": []}
        self.game.save(update_fields=["state"])
        res = self._resolve_ongoing(3030, "Обнищание", "Процесс")
        self.assertEqual(res.effect_errors, [])
        self.assertEqual(self.state()["asset_reserve"], [])
        self.assertEqual(
            self.state()["asset_deck"]["discard"], [a.id, b.id])

    def test_3030_reckoning_discards_self_and_fills_reserve(self):
        cards = [
            Card.objects.create(
                external_id=93310 + i, name=f"Актив {i}", card_type="Актив",
                cost=1, data={"meta": {}}, effect={})
            for i in range(6)
        ]
        self.state()["asset_deck"] = {
            "cards": [c.id for c in cards], "discard": []}
        self.state()["asset_reserve"] = []
        self.game.save(update_fields=["state"])
        self._resolve_ongoing(3030, "Обнищание", "Процесс")
        effect_hooks.apply_reckoning(self.game, rng=self._rng(1))
        self.assertEqual(self.state()["processes"], [])
        self.assertEqual(
            self.state()["asset_reserve"], [c.id for c in cards[:4]])

    # --- 3044 «Расколотая реальность» ---

    def test_3044_contact_plays_otherworld_encounter(self):
        rumor = self._rumor_in_state(3044, "Расколотая реальность")
        other = Card.objects.create(
            external_id=93441, name="Контакт Иного мира",
            card_type="Контакт в Ином мире", data={"meta": {}}, effect={})
        self.state()["encounter_decks"] = {
            "otherworld": {"cards": [other.id], "discard": []}}
        self.game.save(update_fields=["state"])
        # В локации слуха врат нет — контакт Иного мира всё равно играется
        res = encounters.resolve_encounter(
            self.game, self.player.id, f"rumor:{rumor.id}",
            rng=self._rng(1))
        self.assertEqual(res.effect_errors, [])
        entry = next(
            e for e in res.log if e.op == "resolve_encounter")
        self.assertEqual(entry.kind, "otherworld")
        self.assertEqual(entry.card_id, other.id)

    def test_3044_close_gate_in_contact_ends_rumor(self):
        rumor = self._rumor_in_state(3044, "Расколотая реальность")
        self.add_gate("arkham", "зелёный")
        other = Card.objects.create(
            external_id=93442, name="Контакт Иного мира",
            card_type="Контакт в Ином мире", data={"meta": {}},
            effect={"trigger": "on_encounter", "steps": [
                {"op": "optional", "prompt": "Закрыть врата?",
                 "steps": [{"op": "close_gate"}]}]})
        self.state()["encounter_decks"] = {
            "otherworld": {"cards": [other.id], "discard": []}}
        self.game.save(update_fields=["state"])
        res = encounters.resolve_encounter(
            self.game, self.player.id, f"rumor:{rumor.id}",
            rng=self._rng(1))
        self.assertEqual(res.effect_errors, [])
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "optional")
        reactions.resolve(
            self.game, pending.player_id, pending.id, apply=True)
        # вместо закрытия врат слух прекращён; врата на месте
        self.assertEqual(len(self.state()["gates"]), 1)
        self.assertEqual(self.state()["rumors"], [])

    # --- 3046 «Возвращение Древних» ---

    def _world_19(self) -> None:
        self.state()["world"]["space-19"] = {"type": "wild", "decks": []}
        self.game.save(update_fields=["state"])

    def test_3046_defeat_in_19_spends_clue_to_place_monster(self):
        self._world_19()
        self._rumor_in_state(
            3046, "Возвращение Древних", location="space-19")
        inv = self._inv_of(self.player.id)
        inv["location_id"] = "space-19"
        inv["inventory"]["clues"] = [{"location_id": ""}]
        self.game.save(update_fields=["state"])
        effect_hooks.apply_ongoing_trigger(
            self.game, "on_defeat",
            ctx=effects.EffectContext(
                player_id=self.player.id, location="space-19"))
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "optional")
        self.assertEqual(pending.cost.clues, 1)
        reactions.resolve(
            self.game, pending.player_id, pending.id, apply=True)
        self.assertEqual(
            self.state()["rumors"][0]["tokens"]["monster"], 1)

    def test_3046_defeat_elsewhere_does_not_offer(self):
        self._world_19()
        self._rumor_in_state(
            3046, "Возвращение Древних", location="space-19")
        effect_hooks.apply_ongoing_trigger(
            self.game, "on_defeat",
            ctx=effects.EffectContext(
                player_id=self.player.id, location="arkham"))
        self.assertIsNone(reactions.get_pending(self.game))
        self.assertEqual(
            self.state()["rumors"][0]["tokens"].get("monster", 0), 0)

    def test_3046_reckoning_awakens_at_four_monsters(self):
        self._world_19()
        monster = Card.objects.create(
            external_id=93461, name="Глубоководный", card_type="Монстр",
            data={"meta": {"Стойкость": "2"}}, effect={})
        self.state()["monster_deck"] = {"cards": [monster.id]}
        self._rumor_in_state(
            3046, "Возвращение Древних", location="space-19")
        for i in range(3):
            self._monster_in_state(10 + i, "space-19")
        effect_hooks.apply_reckoning(self.game, rng=self._rng(1))
        in_19 = [
            m for m in self.state()["monsters"]
            if m["location_id"] == "space-19"]
        self.assertEqual(len(in_19), 4)
        # «повысьте безысходность до 0» — Древний пробудился, слух снят
        self.assertEqual(self.state()["doom"], 0)
        self.assertTrue(self.state()["ancient_awakened"])
        self.assertEqual(self.state()["rumors"], [])

    # --- 3048 «Стёртый из общества» ---

    def test_3048_contact_success_spends_half_to_end_rumor(self):
        self._add_investigator()
        rumor = self._rumor_in_state(3048, "Стёртый из общества")
        self._inv_of(self.player.id)["inventory"]["clues"] = [
            {"location_id": ""}]
        self.game.save(update_fields=["state"])
        res = encounters.resolve_encounter(
            self.game, self.player.id, f"rumor:{rumor.id}",
            rng=self._rng(6))
        self.assertEqual(res.effect_errors, [])
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "optional")
        self.assertEqual(pending.cost.clues, 1)  # половина [2 сыщиков]
        reactions.resolve(
            self.game, pending.player_id, pending.id, apply=True)
        self.assertEqual(self.state()["rumors"], [])

    def test_3048_reckoning_removes_assets_by_cost(self):
        cheap = Card.objects.create(
            external_id=93481, name="Дешёвый актив", card_type="Актив",
            cost=1, data={"meta": {}}, effect={})
        pricey = Card.objects.create(
            external_id=93482, name="Дорогой актив", card_type="Актив",
            cost=4, data={"meta": {}}, effect={})
        in_reserve = Card.objects.create(
            external_id=93483, name="Резервный актив", card_type="Актив",
            cost=3, data={"meta": {}}, effect={})
        self.state()["asset_deck"] = {
            "cards": [cheap.id], "discard": [pricey.id]}
        self.state()["asset_reserve"] = [in_reserve.id]
        self.game.save(update_fields=["state"])
        self._rumor_in_state(
            3048, "Стёртый из общества", tokens={"elder": 3})
        effect_hooks.apply_reckoning(self.game, rng=self._rng(1))
        # цена >= 3 — «Дорогой» (4) и «Резервный» (3) убраны в коробку
        self.assertEqual(self.state()["asset_deck"]["cards"], [cheap.id])
        self.assertEqual(self.state()["asset_deck"]["discard"], [])
        self.assertEqual(self.state()["asset_reserve"], [])
        # снят 1 жетон Древних (3 → 2); слух остался
        self.assertEqual(
            self.state()["rumors"][0]["tokens"]["elder"], 2)
        self.assertEqual(len(self.state()["rumors"]), 1)

    def test_3048_reckoning_ends_rumor_without_elder_tokens(self):
        self._rumor_in_state(
            3048, "Стёртый из общества", tokens={"elder": 1})
        effect_hooks.apply_reckoning(self.game, rng=self._rng(1))
        # после снятия последнего жетона Древних слух прекращается
        self.assertEqual(self.state()["rumors"], [])


class MythosKindTests(MythosTestBase):
    """Тип карты Мифа: enum `MythosKind`, неизвестный признак → «Событие»."""

    def test_unknown_kind_defaults_to_event(self):
        from apps.game.engine.traits import MythosKind

        self.make_mythos_card("Без признака", kind="")
        res = mythos.resolve_mythos(self.game, rng=random.Random(1))
        self.assertEqual(res.card.kind, MythosKind.EVENT.value)
        self.assertEqual(self.state()["rumors"], [])
        self.assertEqual(self.state()["processes"], [])

    def test_ongoing_constants_from_enum(self):
        from apps.game.engine import ongoing
        from apps.game.engine.traits import MythosKind

        self.assertEqual(ongoing.RUMOR_KIND, MythosKind.RUMOR.value)
        self.assertEqual(ongoing.PROCESS_KIND, MythosKind.PROCESS.value)


class FlMythosMarkupTests(MythosTestBase):
    """Разметка карт Мифа дополнения «Забытые тайны» (`data/effects/fl.json`).

    Карты: 3052 «Жажда странствий», 3053 «Доведённый до безумия»,
    3054 «Зло никогда не спит», 3055 «Испорченное продовольствие»,
    3056 «Белый корабль» (слух), 3057 «Призванные в наш мир» (слух).
    """

    _seq = 0

    def _rng(self, value: int) -> random.Random:
        """Детерминированный rng: `randint` всегда возвращает value."""
        rng = random.Random()
        rng.randint = lambda a, b: value
        return rng

    def setUp(self):
        super().setUp()
        self.game.lead_investigator = self.player
        self.game.save(update_fields=["lead_investigator", "state"])

    def _load_effect(self, ext_id: int):
        import io as _io
        import json as _json

        data = _json.load(
            _io.open("data/effects/fl.json", encoding="utf-8"))
        return data[str(ext_id)]

    def _inv_of(self, player_id: int) -> dict:
        return self.state()["investigators"][str(player_id)]

    def _add_investigator(self, location: str = "arkham") -> Player:
        type(self)._seq += 1
        user = User.objects.create_user(
            email=f"fl{type(self)._seq}@test.ru", password="x")
        player = Player.objects.create(
            game=self.game, user=user, seat_order=type(self)._seq)
        self.state()["investigators"][str(player.id)] = self._inv(location)
        self.game.save(update_fields=["state"])
        return player

    def _add_world_location(self, loc_id: str) -> None:
        self.state()["world"][loc_id] = {"type": "wild", "decks": []}
        self.game.save(update_fields=["state"])

    def _condition_in_deck(self, ext_id: int, name: str, subtype: str,
                           code: str) -> Card:
        card = Card.objects.create(
            external_id=ext_id, name=name, card_type="Состояние",
            subtype=subtype, data={"meta": {"code": code}})
        self.state()["condition_deck"]["cards"].append(card.id)
        self.game.save(update_fields=["state"])
        return card

    def _item_card(self, ext_id: int, name: str, card_type: str,
                   subtype: str = "") -> Card:
        return Card.objects.create(
            external_id=ext_id, name=name, card_type=card_type,
            subtype=subtype, data={"meta": {}})

    def _give_item(self, player_id: int, bucket: str, card: Card,
                   subtype: str = "") -> None:
        inv = self._inv_of(player_id)
        inv["inventory"].setdefault(bucket, []).append(
            {"card_id": card.id, "name": card.name, "side": 0,
             "subtype": subtype})
        self.game.save(update_fields=["state"])

    def _rumor_in_state(self, ext_id: int, name: str, *,
                        location: str = "arkham") -> Card:
        card = Card.objects.create(
            external_id=ext_id, name=name, card_type="Карта Мифа",
            data={"meta": {"Признак": "Процесс — слух"},
                  "sides": [{"body_text": "текст"}]},
            effect=self._load_effect(ext_id))
        self.state()["rumors"].append({
            "card_id": card.id, "name": name, "kind": "Процесс — слух",
            "location_id": location, "tokens": {}})
        self.game.save(update_fields=["state"])
        return card

    def _resolve(self, ext_id: int, name: str, rng=None):
        card = Card.objects.create(
            external_id=ext_id, name=name, card_type="Карта Мифа",
            data={"meta": {"Признак": "Событие"},
                  "sides": [{"body_text": "текст"}], "symbols": []},
            effect=self._load_effect(ext_id))
        self.state()["mythos_deck"].append(
            {"card_id": card.id, "name": name})
        self.game.save(update_fields=["state"])
        return mythos.resolve_mythos(self.game, rng=rng or random.Random(1))

    # --- 3052 «Жажда странствий» ---

    def test_3052_fail_in_location_with_gate_gains_lost_in_time(self):
        self.add_gate("arkham", "зелёный")
        self._condition_in_deck(
            96521, "Затерян во времени и пространстве", "Состояние",
            "lost_in_time")
        res = self._resolve(3052, "Жажда странствий", rng=self._rng(1))
        self.assertEqual(res.effect_errors, [])
        inv = self._inv_of(self.player.id)
        self.assertEqual(
            [c["name"] for c in inv["inventory"]["conditions"]],
            ["Затерян во времени и пространстве"])

    def test_3052_success_gives_nothing(self):
        self.add_gate("arkham", "зелёный")
        self._condition_in_deck(
            96522, "Затерян во времени и пространстве", "Состояние",
            "lost_in_time")
        res = self._resolve(3052, "Жажда странствий", rng=self._rng(6))
        self.assertEqual(res.effect_errors, [])
        inv = self._inv_of(self.player.id)
        self.assertEqual(inv["inventory"]["conditions"], [])

    def test_3052_location_without_gate_is_skipped(self):
        self._condition_in_deck(
            96523, "Затерян во времени и пространстве", "Состояние",
            "lost_in_time")
        res = self._resolve(3052, "Жажда странствий", rng=self._rng(1))
        self.assertEqual(res.effect_errors, [])
        inv = self._inv_of(self.player.id)
        self.assertEqual(inv["inventory"]["conditions"], [])

    # --- 3053 «Доведённый до безумия» ---

    def test_3053_discards_allies_then_loses_per_remaining(self):
        ally1 = self._item_card(96531, "Помощник", "Актив", "Союзник")
        ally2 = self._item_card(96532, "Друг", "Актив", "Союзник")
        self._give_item(self.player.id, "assets", ally1,
                        "Союзник — Персонаж")
        self._give_item(self.player.id, "assets", ally2,
                        "Союзник — Персонаж")
        self._condition_in_deck(96533, "Безумие", "Безумие", "amnesia")
        res = self._resolve(
            3053, "Доведённый до безумия", rng=random.Random(1))
        self.assertEqual(res.effect_errors, [])
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "items")
        reactions.resolve(
            self.game, pending.player_id, pending.id, apply=True,
            choice={"card_ids": [ally1.id]})
        inv = self._inv_of(self.player.id)
        self.assertEqual(inv["sanity"], 4)  # 1 оставшийся союзник
        self.assertEqual(
            [a["card_id"] for a in inv["inventory"]["assets"]], [ally2.id])
        self.assertEqual(
            [c["name"] for c in inv["inventory"]["conditions"]], ["Безумие"])

    def test_3053_refusing_loses_sanity_per_all_allies(self):
        ally1 = self._item_card(96534, "Помощник", "Актив", "Союзник")
        ally2 = self._item_card(96535, "Друг", "Актив", "Союзник")
        self._give_item(self.player.id, "assets", ally1,
                        "Союзник — Персонаж")
        self._give_item(self.player.id, "assets", ally2,
                        "Союзник — Персонаж")
        self._condition_in_deck(96536, "Безумие", "Безумие", "amnesia")
        res = self._resolve(
            3053, "Доведённый до безумия", rng=random.Random(1))
        self.assertEqual(res.effect_errors, [])
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "items")
        reactions.resolve(
            self.game, pending.player_id, pending.id, apply=True,
            choice={"card_ids": []})
        inv = self._inv_of(self.player.id)
        self.assertEqual(inv["sanity"], 3)  # 2 оставшихся союзника
        self.assertEqual(len(inv["inventory"]["assets"]), 2)
        self.assertEqual(
            [c["name"] for c in inv["inventory"]["conditions"]], ["Безумие"])

    # --- 3054 «Зло никогда не спит» ---

    def test_3054_resolves_next_mythos_card(self):
        first = Card.objects.create(
            external_id=96540, name="Зло никогда не спит",
            card_type="Карта Мифа",
            data={"meta": {"Признак": "Событие"},
                  "sides": [{"body_text": "текст"}], "symbols": []},
            effect=self._load_effect(3054))
        second = Card.objects.create(
            external_id=96541, name="Следующая карта", card_type="Карта Мифа",
            data={"meta": {"Признак": "Событие"},
                  "sides": [{"body_text": "текст"}], "symbols": []},
            effect={"trigger": "on_mythos", "steps": [
                {"op": "lose", "target": "self", "health": 1}]})
        self.state()["mythos_deck"] += [
            {"card_id": first.id, "name": first.name},
            {"card_id": second.id, "name": second.name}]
        self.game.save(update_fields=["state"])
        res = mythos.resolve_mythos(self.game, rng=self._rng(1))
        self.assertEqual(res.effect_errors, [])
        self.assertEqual(self.state()["mythos_index"], 2)
        self.assertEqual(self._inv_of(self.player.id)["health"], 4)
        entry = next(e for e in res.log if e.op == "draw_mythos")
        self.assertEqual(entry.card_id, second.id)

    def test_3054_empty_deck_is_skipped(self):
        res = self._resolve(3054, "Зло никогда не спит", rng=self._rng(1))
        self.assertEqual(res.effect_errors, [])
        entry = next(e for e in res.log if e.op == "draw_mythos")
        self.assertIsNone(entry.card_id)
        self.assertIn("исчерпана", entry.error)

    # --- 3055 «Испорченное продовольствие» ---

    def test_3055_take_poison_or_lose_health(self):
        self._condition_in_deck(96551, "Отравление", "Состояние", "poisoning")
        res = self._resolve(
            3055, "Испорченное продовольствие", rng=self._rng(1))
        self.assertEqual(res.effect_errors, [])
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "optional")
        reactions.resolve(
            self.game, pending.player_id, pending.id, apply=True)
        inv = self._inv_of(self.player.id)
        self.assertEqual(inv["health"], 5)
        self.assertEqual(
            [c["name"] for c in inv["inventory"]["conditions"]],
            ["Отравление"])

    def test_3055_refuse_loses_three_health(self):
        self._condition_in_deck(96552, "Отравление", "Состояние", "poisoning")
        res = self._resolve(
            3055, "Испорченное продовольствие", rng=self._rng(1))
        self.assertEqual(res.effect_errors, [])
        pending = reactions.get_pending(self.game)
        reactions.resolve(
            self.game, pending.player_id, pending.id, apply=False)
        inv = self._inv_of(self.player.id)
        self.assertEqual(inv["health"], 2)
        self.assertEqual(inv["inventory"]["conditions"], [])

    # --- 3056 «Белый корабль» (слух, локация 18) ---

    def test_3056_contact_success_spends_half_to_end_rumor(self):
        self._add_investigator()
        self._add_world_location("space-18")
        card = self._rumor_in_state(
            3056, "Белый корабль", location="space-18")
        inv = self._inv_of(self.player.id)
        inv["location_id"] = "space-18"
        inv["inventory"]["clues"] = [{"location_id": ""}]
        self.game.save(update_fields=["state"])
        res = encounters.resolve_encounter(
            self.game, self.player.id, f"rumor:{card.id}",
            rng=self._rng(6))
        self.assertEqual(res.effect_errors, [])
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "optional")
        self.assertEqual(pending.cost.clues, 1)  # половина [2 сыщиков]
        reactions.resolve(
            self.game, pending.player_id, pending.id, apply=True)
        self.assertEqual(self.state()["rumors"], [])

    def test_3056_contact_fail_keeps_rumor(self):
        self._add_world_location("space-18")
        card = self._rumor_in_state(
            3056, "Белый корабль", location="space-18")
        inv = self._inv_of(self.player.id)
        inv["location_id"] = "space-18"
        self.game.save(update_fields=["state"])
        res = encounters.resolve_encounter(
            self.game, self.player.id, f"rumor:{card.id}",
            rng=self._rng(1))
        self.assertEqual(res.effect_errors, [])
        self.assertIsNone(reactions.get_pending(self.game))
        self.assertEqual(len(self.state()["rumors"]), 1)

    # --- 3057 «Призванные в наш мир» (слух, локация 10) ---

    def test_3057_contact_fail_surges_monsters_here(self):
        self._add_world_location("space-10")
        card = self._rumor_in_state(
            3057, "Призванные в наш мир", location="space-10")
        inv = self._inv_of(self.player.id)
        inv["location_id"] = "space-10"
        self.game.save(update_fields=["state"])
        res = encounters.resolve_encounter(
            self.game, self.player.id, f"rumor:{card.id}",
            rng=self._rng(1))
        self.assertEqual(res.effect_errors, [])
        at_10 = [
            m for m in self.state()["monsters"]
            if m["location_id"] == "space-10"]
        self.assertEqual(len(at_10), 1)  # 1 сыщик → 1 монстр
        self.assertEqual(len(self.state()["monsters"]), 1)
        self.assertEqual(len(self.state()["rumors"]), 1)

    def test_3057_contact_success_spends_half_to_end_rumor(self):
        self._add_investigator()
        self._add_world_location("space-10")
        card = self._rumor_in_state(
            3057, "Призванные в наш мир", location="space-10")
        inv = self._inv_of(self.player.id)
        inv["location_id"] = "space-10"
        inv["inventory"]["clues"] = [{"location_id": ""}]
        self.game.save(update_fields=["state"])
        res = encounters.resolve_encounter(
            self.game, self.player.id, f"rumor:{card.id}",
            rng=self._rng(6))
        self.assertEqual(res.effect_errors, [])
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "optional")
        self.assertEqual(pending.cost.clues, 1)  # половина [2 сыщиков]
        reactions.resolve(
            self.game, pending.player_id, pending.id, apply=True)
        self.assertEqual(self.state()["rumors"], [])
        self.assertEqual(self.state()["monsters"], [])


class SurgeLocationTests(MythosTestBase):
    """Механика наплыва в одну локацию (`mythos.surge_in_location`, op=surge)."""

    def test_surge_in_location_spawns_by_scaling(self):
        res = mythos.surge_in_location(self.game, "arkham")
        self.assertEqual(len(res.spawned), 1)  # 1 сыщик → 1 монстр
        monsters = self.state()["monsters"]
        self.assertEqual(len(monsters), 1)
        self.assertEqual(monsters[0]["location_id"], "arkham")
        self.assertEqual(self.state()["gates"], [])  # врата не открываются

    def test_surge_in_location_scales_by_investigators(self):
        base = self.state()["investigators"][str(self.player.id)]
        self.game.state["investigators"] = {
            str(i): dict(base) for i in range(5)
        }
        res = mythos.surge_in_location(self.game, "london")
        self.assertEqual(len(res.spawned), 2)  # 3–6 сыщиков → 2 монстра
        self.assertTrue(all(
            m["location_id"] == "london" for m in self.state()["monsters"]))

    def test_surge_op_uses_ctx_location(self):
        effects.apply_steps(
            self.game, [{"op": "surge"}],
            {"player_id": self.player.id, "location": "arkham"})
        monsters = self.state()["monsters"]
        self.assertEqual(len(monsters), 1)
        self.assertEqual(monsters[0]["location_id"], "arkham")
        self.assertEqual(self.state()["gates"], [])

    def test_surge_op_without_location_is_regular_surge(self):
        # Без локации — обычный наплыв по вратам знамения.
        self.add_gate("arkham", "зелёный")
        self.add_gate("london", "синий")
        effects.apply_steps(
            self.game, [{"op": "surge"}],
            {"player_id": self.player.id, "location": ""})
        monsters = self.state()["monsters"]
        self.assertEqual(len(monsters), 1)
        self.assertEqual(monsters[0]["location_id"], "arkham")


class DrawMythosStepTests(MythosTestBase):
    """«Вытяните и разыграйте следующую карту Мифов» (op=draw_mythos)."""

    def setUp(self):
        super().setUp()
        self.game.lead_investigator = self.player
        self.game.save(update_fields=["lead_investigator", "state"])

    def test_draw_mythos_resolves_next_card(self):
        first = self.make_mythos_card(
            "Зло никогда не спит", symbols=[],
            effect={"trigger": "on_mythos", "steps": [{"op": "draw_mythos"}]})
        second = Card.objects.create(
            external_id=96901, name="Следующая карта", card_type="Карта Мифа",
            data={"meta": {"Признак": "Событие"},
                  "sides": [{"body_text": "текст"}], "symbols": []},
            effect={"trigger": "on_mythos", "steps": [
                {"op": "lose", "target": "self", "health": 1}]})
        self.state()["mythos_deck"].append(
            {"card_id": second.id, "name": second.name})
        self.game.save(update_fields=["state"])
        res = mythos.resolve_mythos(self.game, rng=random.Random(1))
        self.assertEqual(res.effect_errors, [])
        self.assertEqual(res.card.id, first.id)
        self.assertEqual(self.state()["mythos_index"], 2)
        self.assertEqual(
            self.state()["investigators"][str(self.player.id)]["health"], 4)
        entry = next(e for e in res.log if e.op == "draw_mythos")
        self.assertEqual(entry.card_id, second.id)
        self.assertEqual(entry.name, second.name)

    def test_draw_mythos_empty_deck_skips(self):
        self.make_mythos_card(
            "Зло никогда не спит", symbols=[],
            effect={"trigger": "on_mythos", "steps": [{"op": "draw_mythos"}]})
        res = mythos.resolve_mythos(self.game, rng=random.Random(1))
        self.assertEqual(res.effect_errors, [])
        entry = next(e for e in res.log if e.op == "draw_mythos")
        self.assertIsNone(entry.card_id)
        self.assertIn("исчерпана", entry.error)
