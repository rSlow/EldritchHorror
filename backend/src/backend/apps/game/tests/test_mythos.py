"""Тесты фазы Мифа (mythos.py)."""

from __future__ import annotations

import random

from django.test import TestCase

from apps.game.engine import mythos, reactions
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
