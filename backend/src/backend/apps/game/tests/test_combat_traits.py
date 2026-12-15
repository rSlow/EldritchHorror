"""Тесты устойчивости монстров, боевых бонусов имущества и панели культистов."""

from __future__ import annotations

import random

from django.test import TestCase

from apps.game.engine import (
    combat,
    effect_hooks,
    effects,
    encounters,
    phases,
    state,
)
from apps.game.engine.state_models import (
    Deck,
    Monster,
    MonsterCheck,
    make_card_item,
)
from apps.game.models import Card, Expansion, Game
from apps.users.models import User


class MonsterBase(TestCase):
    _ext = 84000

    def setUp(self):
        self.host = User.objects.create_user(email="cmb@test.ru", password="x")
        self.game = Game.objects.create(
            code="CMB001", host=self.host, max_players=4)
        self.core = Expansion.objects.create(code="core", name="Базовая игра")
        self.game.expansions.add(self.core)
        self.game.state = {
            "investigators": {"1": self.inv("arkham")},
            "monsters": [],
            "doom": 15,
            "omen": 0,
            "gates": [],
            "world": {
                "arkham": {"id": "arkham", "name": "Аркхэм", "type": "city",
                           "decks": ["america"]},
                "london": {"id": "london", "name": "Лондон", "type": "city",
                           "decks": ["europe"]},
                "amazon": {"id": "amazon", "name": "Амазония",
                           "type": "wild", "decks": ["general"]},
            },
            "turn": {"phase": "action", "active_player_id": 1,
                     "actions_done": [], "passed": []},
        }
        self.game.save(update_fields=["state"])

    def inv(self, location="arkham"):
        return {
            "card_id": None, "name": "Test", "location_id": location,
            "health": 5, "max_health": 5, "sanity": 5, "max_sanity": 5,
            "skills": {"Знания": 2, "Общение": 2, "Внимание": 2,
                       "Сила": 2, "Воля": 2},
            "skill_modifiers": {},
            "inventory": {"assets": [], "uniques": [], "spells": [],
                          "artifacts": [], "conditions": [], "tickets": [],
                          "clues": [], "focus": []},
            "defeated": False, "delayed": False,
        }

    def make_card(self, name, *, card_type="Актив", subtype="", effect=None,
                  data=None):
        type(self)._ext += 1
        return Card.objects.create(
            external_id=type(self)._ext, name=name, card_type=card_type,
            subtype=subtype, expansion=self.core,
            data=data or {}, effect=effect or {})

    def add_item(self, card, bucket="assets", *, side=0):
        item_type = {
            "assets": "asset", "spells": "spell", "artifacts": "artifact",
            "uniques": "unique", "conditions": "condition",
        }[bucket]
        st = state.load_game_state(self.game)
        getattr(st.investigators[1].inventory, bucket).append(
            make_card_item(item_type, card_id=card.id, name=card.name,
                           side=side, subtype=card.subtype or ""))
        state.save_game_state(self.game, st)

    def add_monster(self, token_id=1, name="Гуль", *, location="arkham",
                    physical=False, magical=False, toughness=5,
                    horror=None, damage="Сила"):
        monster = Monster(
            token_id=token_id, name=name, location_id=location,
            toughness=toughness,
            horror=(MonsterCheck(skill="Воля", modifier=0, amount=1)
                    if horror is None else horror),
            damage=(MonsterCheck(skill=damage, modifier=0, amount=1)
                    if damage else None),
            physical_resistance=physical, magical_resistance=magical,
        )
        st = state.load_game_state(self.game)
        st.monsters.append(monster)
        state.save_game_state(self.game, st)
        return monster

    def load_state(self):
        return state.load_game_state(self.game)


class MonsterResistanceTests(MonsterBase):
    def test_parse_resistances_from_card_text(self):
        phys = self.make_card(
            "Тварь", card_type="Монстр",
            data={"sides": [{"side": 0}, {
                "side": 1, "text": ["Физическое сопротивление."]}]})
        mag = self.make_card(
            "Тварь-2", card_type="Монстр",
            data={"sides": [{"side": 0}, {
                "side": 1, "text": ["Магическое сопротивление.",
                                    "[Расплата]: что-то"]}]})
        sust = self.make_card(
            "Тварь-3", card_type="Монстр",
            data={"sides": [{"side": 0}, {
                "side": 1, "text": ["Физическая устойчивость"]}]})
        none = self.make_card("Тварь-4", card_type="Монстр", data={})
        self.assertEqual(state.monster_resistances(phys), (True, False))
        self.assertEqual(state.monster_resistances(mag), (False, True))
        self.assertEqual(state.monster_resistances(sust), (True, False))
        self.assertEqual(state.monster_resistances(none), (False, False))

    def test_make_monster_sets_resistances(self):
        card = self.make_card(
            "Оборотень", card_type="Монстр",
            data={"meta": {"Стойкость": "2"},
                  "sides": [{"side": 0},
                            {"side": 1,
                             "text": ["Физическое сопротивление."]}]})
        st = self.load_state()
        st.monster_deck = Deck(cards=[card.id])
        state.save_game_state(self.game, st)
        from apps.game.engine import mythos
        monster = mythos._make_monster(self.game, 1, "arkham")
        self.assertTrue(monster.physical_resistance)
        self.assertFalse(monster.magical_resistance)

    def test_spawn_monster_op_sets_resistances(self):
        card = self.make_card(
            "Итакуа", card_type="Эпический монстр",
            data={"meta": {"Стойкость": "3"},
                  "sides": [{"side": 0},
                            {"side": 1,
                             "text": ["Физическое сопротивление."]}]})
        effects.apply_steps(self.game, [{
            "op": "spawn_monster", "location": "arkham",
            "card_id": card.id}], {})
        monster = self.load_state().monsters[0]
        self.assertTrue(monster.physical_resistance)


class InventoryCombatBonusTests(MonsterBase):
    def _weapon(self, name, amount, *, subtype="Вещь — Оружие",
                bucket="assets", skill="Сила"):
        card = self.make_card(name, subtype=subtype, effect={
            "trigger": "on_combat",
            "steps": [{"op": "bonus_dice", "amount": amount,
                       "skill": skill, "scope": "combat"}]})
        self.add_item(card, bucket)
        return card

    def test_single_highest_bonus_only(self):
        self.add_monster(1)
        self._weapon("Нож", 3)
        self._weapon("Пистолет", 5)
        bonus = effect_hooks.inventory_combat_bonus(
            self.game, 1, "Сила", monster_token_id=1)
        self.assertEqual(bonus, 5)  # не 8: бонусы не складываются

    def test_bonus_skill_filter(self):
        self.add_monster(1)
        self._weapon("Нож", 3, skill="Сила")
        self.assertEqual(effect_hooks.inventory_combat_bonus(
            self.game, 1, "Воля", monster_token_id=1), 0)

    def test_physical_resistance_allows_only_magical(self):
        self.add_monster(1, physical=True)
        self._weapon("Нож", 3, subtype="Вещь — Оружие")
        self.assertEqual(effect_hooks.inventory_combat_bonus(
            self.game, 1, "Сила", monster_token_id=1), 0)
        self._weapon("Магический клинок", 4,
                     subtype="Вещь — Волшебная, Реликвия, Оружие")
        self.assertEqual(effect_hooks.inventory_combat_bonus(
            self.game, 1, "Сила", monster_token_id=1), 4)

    def test_magical_resistance_blocks_magical(self):
        self.add_monster(1, magical=True)
        self._weapon("Нож", 3, subtype="Вещь — Оружие")
        self._weapon("Магический клинок", 4,
                     subtype="Вещь — Волшебная, Реликвия, Оружие")
        self.assertEqual(effect_hooks.inventory_combat_bonus(
            self.game, 1, "Сила", monster_token_id=1), 3)

    def test_spell_is_magical_source(self):
        self.add_monster(1, magical=True)
        spell = self.make_card(
            "Заклятие силы", card_type="Заклинание",
            subtype="Чары", effect={
                "trigger": "on_combat",
                "steps": [{"op": "bonus_dice", "amount": 2,
                           "skill": "Сила", "scope": "combat"}]})
        self.add_item(spell, "spells")
        self.assertEqual(effect_hooks.inventory_combat_bonus(
            self.game, 1, "Сила", monster_token_id=1), 0)
        self.add_monster(2, name="Оборотень", physical=True)
        self.assertEqual(effect_hooks.inventory_combat_bonus(
            self.game, 1, "Сила", monster_token_id=2), 2)

    def test_conditional_bonus_in_if(self):
        self.add_monster(1)
        card = self.make_card("Меч", subtype="Вещь — Оружие", effect={
            "trigger": "on_combat",
            "steps": [{
                "op": "if",
                "condition": {"type": "skill_at_least", "skill": "Сила",
                              "amount": 1},
                "then": [{"op": "bonus_dice", "amount": 2,
                          "skill": "Сила", "scope": "combat"}],
            }]})
        self.add_item(card)
        self.assertEqual(effect_hooks.inventory_combat_bonus(
            self.game, 1, "Сила", monster_token_id=1), 2)

    def test_combat_uses_item_bonus_and_resistance(self):
        self._weapon("Пистолет", 3)
        self.add_monster(1, damage="Сила")
        res = combat.fight_monster(self.game, 1, 1, rng=random.Random(1))
        self.assertEqual(res.damage.dice_count, 5)  # 2 Сила + 3 оружие
        self.add_monster(2, name="Тварь", physical=True, damage="Сила")
        res2 = combat.fight_monster(self.game, 1, 2, rng=random.Random(1))
        self.assertEqual(res2.damage.dice_count, 2)  # устойчивость режет бонус


class CultistPanelAbilityTests(MonsterBase):
    def _cultist_card(self):
        return self.make_card(
            "Культист", card_type="Монстр",
            data={"meta": {"Стойкость": "1"}},
            effect={"trigger": "on_horror_fail",
                    "steps": [{"op": "place_elder_token", "place": "omen",
                               "symbol": "зелёный"}]})

    def test_cultist_uses_ancient_effect(self):
        cultist_card = self._cultist_card()
        ancient = self.make_card(
            "Азатот", card_type="Лист Древнего",
            effect={"trigger": "on_horror_fail",
                    "steps": [{"op": "place_elder_token", "place": "location",
                               "location": "arkham"}]})
        self.game.ancient = ancient
        self.game.save(update_fields=["ancient"])
        monster = Monster(token_id=5, name="Культист", location_id="arkham",
                          card_id=cultist_card.id)
        run = effect_hooks.apply_monster_trigger(
            self.game, monster, "on_horror_fail", player_id=1)
        self.assertTrue(run.applied)
        tokens = self.load_state().elder_tokens
        self.assertEqual(tokens.locations, {"arkham": 1})  # эффект Древнего
        self.assertEqual(tokens.omen, {})  # не карта «Культист»

    def test_non_cultist_uses_own_card(self):
        card = self.make_card("Гуль", card_type="Монстр", effect={
            "back": {"trigger": "on_horror_fail",
                     "steps": [{"op": "place_elder_token", "place": "omen",
                                "symbol": "зелёный"}]}})
        monster = Monster(token_id=6, name="Гуль", location_id="arkham",
                          card_id=card.id)
        run = effect_hooks.apply_monster_trigger(
            self.game, monster, "on_horror_fail", player_id=1)
        self.assertTrue(run.applied)
        self.assertEqual(self.load_state().elder_tokens.omen, {0: 1})


class MonsterChoiceAnyLocationTests(MonsterBase):
    def test_choose_monster_any_location_single(self):
        self.add_monster(1, name="Козлиное отродье", location="london")
        logs = effects.apply_steps(self.game, [{
            "op": "choose_monster", "any_location": True,
            "steps": [{"op": "remove_monster",
                       "token_id": "$choice.monster_token_id"}],
        }], {"player_id": 1, "location": "arkham"})
        self.assertEqual(logs[0].op, "choose_monster")
        self.assertFalse(logs[0].pending)
        self.assertEqual(self.load_state().monsters, [])

    def test_without_any_location_monster_elsewhere_skipped(self):
        self.add_monster(1, name="Гуль", location="london")
        logs = effects.apply_steps(self.game, [{
            "op": "choose_monster",
            "steps": [{"op": "remove_monster",
                       "token_id": "$choice.monster_token_id"}],
        }], {"player_id": 1, "location": "arkham"})
        self.assertTrue(logs[0].skipped)
        self.assertEqual(len(self.load_state().monsters), 1)

    def test_choose_monster_any_location_pending(self):
        self.add_monster(1, name="А", location="london")
        self.add_monster(2, name="Б", location="amazon")
        logs = effects.apply_steps(self.game, [{
            "op": "choose_monster", "any_location": True,
            "steps": [{"op": "remove_monster",
                       "token_id": "$choice.monster_token_id"}],
        }], {"player_id": 1, "location": "arkham"})
        self.assertTrue(logs[0].pending)
        self.assertEqual(set(logs[0].options), {"1", "2"})


class ChooseLocationMaxDistanceTests(MonsterBase):
    def test_max_distance_one_equals_neighbors(self):
        from apps.game.engine import paths
        world = self.load_state().world
        expected = {
            e["to"] for e in paths.neighbors("arkham")} & set(world)
        logs = effects.apply_steps(self.game, [{
            "op": "choose_location", "from": "arkham", "max_distance": 1,
        }], {"player_id": 1, "location": "arkham"})
        self.assertEqual(set(logs[0].options), expected)

    def test_max_distance_two_superset_without_base(self):
        from apps.game.engine import paths
        world = self.load_state().world
        expected = {
            e["to"] for e in paths.neighbors("arkham")} & set(world)
        logs = effects.apply_steps(self.game, [{
            "op": "choose_location", "from": "arkham", "max_distance": 2,
        }], {"player_id": 1, "location": "arkham"})
        self.assertTrue(expected <= set(logs[0].options))
        self.assertNotIn("arkham", logs[0].options)

    def test_max_distance_zero_skipped(self):
        logs = effects.apply_steps(self.game, [{
            "op": "choose_location", "from": "arkham", "max_distance": 0,
        }], {"player_id": 1, "location": "arkham"})
        self.assertTrue(logs[0].skipped)


class ForbidEncounterTests(MonsterBase):
    def test_forbid_encounter_blocks_encounters(self):
        effects.apply_steps(
            self.game, [{"op": "forbid_encounter"}], {"player_id": 1})
        self.assertTrue(
            self.load_state().investigators[1].encounters_locked)
        self.assertEqual(encounters.available_encounters(self.game, 1), [])

    def test_encounters_available_without_lock(self):
        options = encounters.available_encounters(self.game, 1)
        self.assertTrue(any(o.source == "location" for o in options))

    def test_phase_change_to_encounter_clears_lock(self):
        effects.apply_steps(
            self.game, [{"op": "forbid_encounter"}], {"player_id": 1})
        phases.advance_phase(self.game)  # action -> encounter
        self.assertFalse(
            self.load_state().investigators[1].encounters_locked)
        self.assertTrue(encounters.available_encounters(self.game, 1))

    def test_next_round_clears_lock(self):
        effects.apply_steps(
            self.game, [{"op": "forbid_encounter"}], {"player_id": 1})
        phases.next_round(self.game)
        self.assertFalse(
            self.load_state().investigators[1].encounters_locked)




