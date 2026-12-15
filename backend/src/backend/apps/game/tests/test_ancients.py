"""Тесты листа Древнего (engine/ancients.py, триггеры, жетоны Древних)."""

from __future__ import annotations

import random

from django.test import TestCase

from apps.game.engine import ancients, effect_hooks, effects, mythos, state
from apps.game.engine.state_models import Monster, MonsterCheck
from apps.game.models import Card, Game
from apps.users.models import User


class AncientBase(TestCase):
    """Партия с минимальным state и помощники карт."""

    _ext = 78000

    def setUp(self):
        self.host = User.objects.create_user(email="anc@test.ru", password="x")
        self.game = Game.objects.create(
            code="ANC001", host=self.host, max_players=4)
        self.game.state = {
            "investigators": {},
            "doom": 15,
            "omen": 0,
            "gates": [],
            "monsters": [],
            "world": {"arkham": {"type": "city", "decks": []}},
            "monster_deck": {"cards": [], "discard": []},
        }

    def make_ancient(self, *, name="Древний", doom=15, abilities=None,
                     setup="", cultists=None, awakening=None, effect=None):
        data: dict = {"ancient": {
            "doom": doom,
            "abilities": abilities or [],
            "panels": {"setup": setup},
        }}
        if cultists is not None:
            data["ancient"]["panels"]["cultists"] = cultists
        if awakening is not None:
            data["ancient"]["awakening"] = awakening
        type(self)._ext += 1
        card = Card.objects.create(
            external_id=type(self)._ext, name=name, card_type="Лист Древнего",
            data=data, effect=effect or {})
        self.game.ancient = card
        return card

    def update_state(self, **updates):
        self.game.state.update(updates)
        self.game.save(update_fields=["state"])

    def load_state(self):
        return state.load_game_state(self.game)


class AncientSheetTests(AncientBase):
    def test_parse_sheet(self):
        card = self.make_ancient(
            name="Азатот", doom=15,
            abilities=["Если разгаданы 3 тайны, сыщики побеждают."],
            setup="Положите 1 жетон Древних на зелёное деление.",
            cultists={
                "toughness": "1",
                "checks": [
                    {"check": "[Воля]", "value": "1"},
                    {"check": "—", "value": "—"},
                ],
                "text": "После проверки [Воля] потеряйте 1 здоровье.",
            },
            awakening={"title": "Мир уничтожен!", "text": "Текст", "defeat": ""},
        )
        sheet = ancients.ancient_sheet(self.game)
        self.assertIsNotNone(sheet)
        self.assertEqual(sheet.card_id, card.id)
        self.assertEqual(sheet.name, "Азатот")
        self.assertEqual(sheet.doom, 15)
        self.assertEqual(sheet.abilities,
                         ["Если разгаданы 3 тайны, сыщики побеждают."])
        self.assertEqual(sheet.setup,
                         "Положите 1 жетон Древних на зелёное деление.")
        self.assertIsNotNone(sheet.cultists)
        self.assertEqual(sheet.cultists.toughness, "1")
        self.assertEqual(sheet.cultists.checks[0].check, "[Воля]")
        self.assertIsNotNone(sheet.awakening)
        self.assertEqual(sheet.awakening.title, "Мир уничтожен!")
        self.assertEqual(ancients.awakening_info(self.game).title,
                         "Мир уничтожен!")

    def test_no_ancient_or_no_data(self):
        self.assertIsNone(ancients.parse_sheet(None))
        self.assertIsNone(ancients.ancient_sheet(self.game))
        card = Card.objects.create(
            external_id=78100, name="Пусто", card_type="Лист Древнего",
            data={}, effect={})
        self.assertIsNone(ancients.parse_sheet(card))

    def test_defeat_on_zero_doom_phrase(self):
        card = self.make_ancient(abilities=[
            "Если в конце фазы Мифа разгаданы 2 тайны.",
            "Если безысходность снижается до 0, сыщики проиграли.",
        ])
        sheet = ancients.parse_sheet(card)
        self.assertTrue(ancients.defeat_on_zero_doom(sheet))

    def test_defeat_on_zero_doom_false_without_phrase(self):
        card = self.make_ancient(abilities=[
            "Если разгаданы 3 тайны, сыщики побеждают.",
        ])
        sheet = ancients.parse_sheet(card)
        self.assertFalse(ancients.defeat_on_zero_doom(sheet))
        self.assertFalse(ancients.defeat_on_zero_doom(None))


class CultistPanelTests(AncientBase):
    def test_azathoth_cultist(self):
        self.make_ancient(name="Азатот", cultists={
            "toughness": "1",
            "checks": [
                {"check": "[Воля]", "value": "1"},
                {"check": "—", "value": "—"},
            ],
            "text": "",
        })
        self.assertEqual(ancients.cultist_toughness(self.game), 1)
        horror, damage = ancients.cultist_checks(self.game)
        self.assertEqual(horror, MonsterCheck(skill="Воля", modifier=0,
                                              amount=1))
        self.assertIsNone(damage)

    def test_skill_with_modifier_and_damage(self):
        self.make_ancient(cultists={
            "toughness": "2",
            "checks": [
                {"check": "—", "value": "—"},
                {"check": "[Воля] −1", "value": "2"},
            ],
            "text": "",
        })
        self.assertEqual(ancients.cultist_toughness(self.game), 2)
        horror, damage = ancients.cultist_checks(self.game)
        self.assertIsNone(horror)
        self.assertEqual(damage.skill, "Воля")
        self.assertEqual(damage.modifier, -1)
        self.assertEqual(damage.amount, 2)

    def test_dynamic_star_is_not_numeric(self):
        self.make_ancient(cultists={
            "toughness": "*",
            "checks": [
                {"check": "[Воля]", "value": "*"},
                {"check": "[Сила]", "value": "2"},
            ],
            "text": "",
        })
        horror, damage = ancients.cultist_checks(self.game)
        self.assertIsNone(horror)
        self.assertEqual(damage.amount, 2)

    def test_apply_cultist_panel_only_for_cultist(self):
        self.make_ancient(cultists={
            "toughness": "2",
            "checks": [
                {"check": "[Воля] −1", "value": "1"},
                {"check": "—", "value": "—"},
            ],
            "text": "",
        })
        cultist = Monster(token_id=1, name="Культист", toughness=1)
        ancients.apply_cultist_panel(cultist, self.game)
        self.assertEqual(cultist.toughness, 2)
        self.assertEqual(cultist.horror.skill, "Воля")
        self.assertEqual(cultist.horror.modifier, -1)
        self.assertIsNone(cultist.damage)

        other = Monster(token_id=2, name="Глубоководный", toughness=3)
        ancients.apply_cultist_panel(other, self.game)
        self.assertEqual(other.toughness, 3)
        self.assertIsNone(other.horror)

    def test_make_monster_uses_cultist_panel(self):
        self.make_ancient(cultists={
            "toughness": "2",
            "checks": [
                {"check": "[Воля] −1", "value": "1"},
                {"check": "[Сила]", "value": "2"},
            ],
            "text": "",
        })
        card = Card.objects.create(
            external_id=78110, name="Культист", card_type="Монстр",
            data={"meta": {"Стойкость": "1"}}, effect={})
        self.update_state(monster_deck={
            "cards": [card.id], "discard": []})
        monster = mythos._make_monster(self.game, 1, "arkham")
        self.assertEqual(monster.name, "Культист")
        self.assertEqual(monster.toughness, 2)
        self.assertEqual(monster.horror.skill, "Воля")
        self.assertEqual(monster.horror.modifier, -1)
        self.assertEqual(monster.damage.skill, "Сила")
        self.assertEqual(monster.damage.amount, 2)

    def test_spawn_monster_op_uses_cultist_panel(self):
        self.make_ancient(cultists={
            "toughness": "3",
            "checks": [
                {"check": "[Воля]", "value": "1"},
                {"check": "—", "value": "—"},
            ],
            "text": "",
        })
        effects.apply_steps(self.game, [{
            "op": "spawn_monster", "location": "arkham",
            "name": "Культист",
        }], {})
        monsters = self.load_state().monsters
        self.assertEqual(len(monsters), 1)
        self.assertEqual(monsters[0].toughness, 3)
        self.assertEqual(monsters[0].horror.amount, 1)


class ElderTokenModelTests(AncientBase):
    def test_omen_symbol_places_on_each_division(self):
        st = self.load_state()
        placed = ancients.add_elder_tokens(
            st, place="omen", symbol="синий", count=1)
        self.assertEqual(placed, 2)
        self.assertEqual(st.elder_tokens.omen, {1: 1, 3: 1})

    def test_omen_division_single(self):
        st = self.load_state()
        ancients.add_elder_tokens(st, place="omen", division=0, count=2)
        self.assertEqual(st.elder_tokens.omen, {0: 2})

    def test_doom_location_investigator(self):
        st = self.load_state()
        self.assertEqual(ancients.add_elder_tokens(
            st, place="doom", doom_value=5, count=1), 1)
        ancients.add_elder_tokens(st, place="location", location="arkham")
        ancients.add_elder_tokens(
            st, place="investigator", player_id=7, count=2)
        self.assertEqual(st.elder_tokens.doom, {5: 1})
        self.assertEqual(st.elder_tokens.locations, {"arkham": 1})
        self.assertEqual(st.elder_tokens.investigators, {7: 2})

    def test_count_and_remove(self):
        st = self.load_state()
        ancients.add_elder_tokens(
            st, place="omen", symbol="красный", count=3)
        self.assertEqual(ancients.count_elder_tokens(
            st, place="omen", symbol="красный"), 3)
        self.assertEqual(ancients.count_elder_tokens(
            st, place="omen", division=2), 3)
        removed = ancients.remove_elder_tokens(
            st, place="omen", symbol="красный", count=2)
        self.assertEqual(removed, 2)
        self.assertEqual(st.elder_tokens.omen, {2: 1})
        removed = ancients.remove_elder_tokens(st, place="omen", all=True)
        self.assertEqual(removed, 1)
        self.assertEqual(st.elder_tokens.omen, {})

    def test_remove_returns_zero_when_nothing(self):
        st = self.load_state()
        self.assertEqual(ancients.remove_elder_tokens(
            st, place="location", location="arkham"), 0)

    def test_sheet_tokens(self):
        st = self.load_state()
        self.assertEqual(ancients.modify_sheet_tokens(st, amount=3), 3)
        self.assertEqual(ancients.count_sheet_tokens(st), 3)
        self.assertEqual(ancients.modify_sheet_tokens(st, amount=-1), 2)
        self.assertEqual(ancients.modify_sheet_tokens(st, amount=-99), 0)

    def test_unknown_place_raises(self):
        st = self.load_state()
        with self.assertRaises(ValueError):
            ancients.add_elder_tokens(st, place="nowhere")
        with self.assertRaises(ValueError):
            ancients.modify_sheet_tokens(st, kind="unknown")


class ElderTokenDslTests(AncientBase):
    def test_validate_markup(self):
        effect = {
            "trigger": "on_omen",
            "steps": [
                {"op": "place_elder_token", "place": "omen",
                 "symbol": "красный"},
                {"op": "if",
                 "condition": {"type": "elder_tokens_at_least",
                               "place": "omen", "symbol": "красный",
                               "amount": 1},
                 "then": [{"op": "discard_elder_token", "place": "omen",
                           "symbol": "красный", "count": 1}]},
                {"op": "modify_sheet_tokens", "kind": "sanity", "amount": 1},
                {"op": "if",
                 "condition": {"type": "sheet_tokens_at_least",
                               "amount": 1},
                 "then": [{"op": "place_elder_token", "place": "location",
                           "location": "arkham"}]},
            ],
        }
        self.assertEqual(effects.validate_effect(effect), [])

    def test_place_elder_token_ops(self):
        logs = effects.apply_steps(self.game, [
            {"op": "place_elder_token", "place": "omen",
             "symbol": "синий"},
            {"op": "place_elder_token", "place": "doom", "doom_value": 4},
            {"op": "place_elder_token", "place": "location",
             "location": "arkham"},
            {"op": "place_elder_token", "place": "investigator",
             "player_id": 5},
        ], {})
        self.assertEqual([entry.op for entry in logs],
                         ["place_elder_token"] * 4)
        self.assertEqual(logs[0].placed, 2)
        tokens = self.load_state().elder_tokens
        self.assertEqual(tokens.omen, {1: 1, 3: 1})
        self.assertEqual(tokens.doom, {4: 1})
        self.assertEqual(tokens.locations, {"arkham": 1})
        self.assertEqual(tokens.investigators, {5: 1})

    def test_place_elder_token_location_from_ctx(self):
        ctx = {"location": "arkham", "player_id": 9}
        effects.apply_steps(self.game, [
            {"op": "place_elder_token", "place": "location"},
            {"op": "place_elder_token", "place": "investigator"},
        ], ctx)
        tokens = self.load_state().elder_tokens
        self.assertEqual(tokens.locations, {"arkham": 1})
        self.assertEqual(tokens.investigators, {9: 1})

    def test_discard_elder_token_ops(self):
        st = self.load_state()
        st.elder_tokens.omen = {2: 3}
        st.elder_tokens.doom = {5: 1}
        state.save_game_state(self.game, st)
        logs = effects.apply_steps(self.game, [
            {"op": "discard_elder_token", "place": "omen",
             "symbol": "красный", "count": 2},
            {"op": "discard_elder_token", "place": "doom",
             "doom_value": 5, "all": True},
        ], {})
        self.assertEqual(logs[0].removed, 2)
        self.assertEqual(logs[1].removed, 1)
        tokens = self.load_state().elder_tokens
        self.assertEqual(tokens.omen, {2: 1})
        self.assertEqual(tokens.doom, {})

    def test_modify_sheet_tokens_op(self):
        logs = effects.apply_steps(self.game, [
            {"op": "modify_sheet_tokens", "amount": 2},
            {"op": "modify_sheet_tokens", "amount": -1},
            {"op": "modify_sheet_tokens", "amount": -99},
        ], {})
        self.assertEqual([entry.total for entry in logs], [2, 1, 0])
        self.assertEqual(self.load_state().elder_tokens.sheet_sanity, 0)

    def test_conditions(self):
        st = self.load_state()
        st.elder_tokens.omen = {2: 2}
        st.elder_tokens.doom = {4: 1}
        st.elder_tokens.locations = {"arkham": 1}
        st.elder_tokens.investigators = {5: 3}
        st.elder_tokens.sheet_sanity = 2
        state.save_game_state(self.game, st)
        ctx = {"location": "arkham", "player_id": 5}
        self.assertTrue(effects.evaluate_condition(self.game, {
            "type": "elder_tokens_at_least", "place": "omen",
            "symbol": "красный", "amount": 2}, ctx))
        self.assertFalse(effects.evaluate_condition(self.game, {
            "type": "elder_tokens_at_least", "place": "omen",
            "division": 1, "amount": 1}, ctx))
        self.assertTrue(effects.evaluate_condition(self.game, {
            "type": "elder_tokens_at_least", "place": "doom",
            "doom_value": "$ctx.doom", "amount": 1}, {"doom": 4}))
        self.assertTrue(effects.evaluate_condition(self.game, {
            "type": "elder_tokens_at_least", "place": "location",
            "amount": 1}, ctx))
        self.assertTrue(effects.evaluate_condition(self.game, {
            "type": "elder_tokens_at_least", "place": "investigator",
            "amount": 3}, ctx))
        self.assertTrue(effects.evaluate_condition(self.game, {
            "type": "sheet_tokens_at_least", "amount": 2}, ctx))
        self.assertFalse(effects.evaluate_condition(self.game, {
            "type": "sheet_tokens_at_least", "amount": 3}, ctx))

    def test_modify_doom_dynamic_amount(self):
        effects.apply_steps(self.game, [
            {"op": "modify_doom", "amount": "$ctx.omen_elder_tokens"},
        ], {"omen_elder_tokens": 3})
        self.assertEqual(self.load_state().doom, 18)

    def test_if_branch_with_elder_tokens(self):
        st = self.load_state()
        st.elder_tokens.omen = {2: 1}
        state.save_game_state(self.game, st)
        effects.apply_steps(self.game, [{
            "op": "if",
            "condition": {"type": "elder_tokens_at_least", "place": "omen",
                          "symbol": "красный", "amount": 1},
            "then": [{"op": "discard_elder_token", "place": "omen",
                      "symbol": "красный"}],
        }], {})
        self.assertEqual(self.load_state().elder_tokens.omen, {})


class AncientTriggerTests(AncientBase):
    def test_omen_trigger_places_token_on_red(self):
        # Сизигия: жетон знамений встал на красное деление → жетон Древних
        self.make_ancient(effect={
            "trigger": "on_omen",
            "steps": [{
                "op": "if",
                "condition": {"type": "ctx_equals", "field": "omen_symbol",
                              "value": "красный"},
                "then": [{"op": "place_elder_token", "place": "omen",
                          "symbol": "красный"}],
            }],
        })
        self.update_state(omen=1)  # синий
        res = mythos.advance_omen(self.game, 1)  # → красный (индекс 2)
        self.assertEqual(res.symbol, "красный")
        self.assertEqual(self.load_state().elder_tokens.omen, {2: 1})

    def test_omen_trigger_dynamic_doom_per_token(self):
        # Азатот: зелёное деление → +1 doom за каждый жетон Древних там
        self.make_ancient(effect={
            "trigger": "on_omen",
            "steps": [{"op": "modify_doom",
                       "amount": "$ctx.omen_elder_tokens"}],
        })
        self.update_state(omen=3, elder_tokens={"omen": {0: 2}})
        res = mythos.advance_omen(self.game, 1)  # 3 → 0 (зелёный)
        self.assertEqual(res.doom, 17)
        self.assertEqual(self.load_state().doom, 17)

    def test_doom_trigger_with_elder_token_division(self):
        # Шудде-Мьелл: безысходность встала на деление с жетоном Древних
        self.make_ancient(effect={
            "trigger": "on_doom",
            "steps": [{
                "op": "if",
                "condition": {"type": "elder_tokens_at_least",
                              "place": "doom", "doom_value": "$ctx.doom",
                              "amount": 1},
                "then": [
                    {"op": "discard_elder_token", "place": "doom",
                     "doom_value": "$ctx.doom"},
                    {"op": "place_elder_token", "place": "location",
                     "location": "arkham"},
                ],
            }],
        })
        self.update_state(doom=5, elder_tokens={"doom": {3: 1}})
        mythos.modify_doom(self.game, -2)  # 5 → 3
        tokens = self.load_state().elder_tokens
        self.assertEqual(tokens.doom, {})
        self.assertEqual(tokens.locations, {"arkham": 1})

    def test_doom_trigger_ctx_equals_doom_number(self):
        self.make_ancient(effect={
            "trigger": "on_doom",
            "steps": [{
                "op": "if",
                "condition": {"type": "ctx_equals", "field": "doom",
                              "value": "2"},
                "then": [{"op": "place_elder_token", "place": "omen",
                          "symbol": "зелёный"}],
            }],
        })
        self.update_state(doom=4)
        mythos.modify_doom(self.game, -2)  # → 2
        self.assertEqual(self.load_state().elder_tokens.omen, {0: 1})

    def test_awakening_trigger(self):
        self.make_ancient(effect={
            "trigger": "on_awakening",
            "steps": [{"op": "place_elder_token", "place": "omen",
                       "symbol": "зелёный"}],
        })
        self.update_state(doom=1)
        res = mythos.modify_doom(self.game, -1)
        self.assertTrue(res.awakened)
        self.assertEqual(self.load_state().elder_tokens.omen, {0: 1})

    def test_defeat_on_zero_doom_sizigiya(self):
        self.make_ancient(name="Сизигия", abilities=[
            "Если в конце фазы Мифа разгаданы 2 тайны или на красном "
            "делении круга знамений 3 жетона Древних, переверните лист.",
            "Если безысходность снижается до 0, сыщики проиграли.",
        ])
        self.update_state(doom=3)
        res = mythos.modify_doom(self.game, -3)
        self.assertFalse(res.awakened)
        st = self.load_state()
        self.assertEqual(st.outcome, "defeat")
        self.assertFalse(st.ancient_awakened)

    def test_ancient_start_setup(self):
        self.make_ancient(setup="Положите 1 жетон Древних...", effect={
            "trigger": "on_start",
            "steps": [{"op": "place_elder_token", "place": "omen",
                       "symbol": "зелёный"}],
        })
        effect_hooks.apply_ancient_start(self.game)
        self.assertEqual(self.load_state().elder_tokens.omen, {0: 1})

    def test_ancient_start_uses_lead_for_investigator(self):
        self.make_ancient(effect={
            "trigger": "on_start",
            "steps": [{"op": "place_elder_token", "place": "investigator"}],
        })
        self.update_state(investigators={"4": {"card_id": None, "name": "T"}})
        effect_hooks.apply_ancient_start(self.game)
        self.assertEqual(
            self.load_state().elder_tokens.investigators, {4: 1})

    def test_trigger_without_effect_no_error(self):
        self.make_ancient(effect={})
        self.assertIsNone(effect_hooks.apply_ancient_trigger(
            self.game, "on_omen"))
        res = mythos.modify_doom(self.game, -1)
        self.assertEqual(res.doom, 14)


class DynamicCultistStatsTests(AncientBase):
    """Динамические «*»-статы культистов (Сизигия / Ньярлатхотеп)."""

    SYZYGY = {
        "toughness": "*",
        "checks": [
            {"check": "[Воля]", "value": "*"},
            {"check": "[Сила]", "value": "2"},
        ],
        "text": "∗ Ужас и стойкость равны количеству жетонов Древних на "
                "красном делении круга знамений + 1.",
    }
    NYARLATHOTEP = {
        "toughness": "1",
        "checks": [
            {"check": "[Воля] −1", "value": "*"},
            {"check": "[Сила]", "value": "2"},
        ],
        "text": "Ужас равен числу имеющихся у вас жетонов Древних.",
    }

    def test_syzygy_dynamic_toughness_and_horror(self):
        self.make_ancient(name="Сизигия", cultists=self.SYZYGY)
        # Красное деление круга знамений — индекс 2 (OMEN_SYMBOLS)
        self.update_state(elder_tokens={"omen": {"2": 2}})
        self.assertEqual(ancients.syzygy_bonus(self.game), 1)
        self.assertEqual(ancients.red_omen_elder_tokens(self.game), 2)
        self.assertEqual(ancients.cultist_toughness(self.game), 3)
        horror, damage = ancients.cultist_checks(self.game)
        self.assertEqual(horror, MonsterCheck(skill="Воля", modifier=0,
                                              amount=3))
        self.assertEqual(damage.amount, 2)
        cultist = Monster(token_id=1, name="Культист", toughness=1)
        ancients.apply_cultist_panel(cultist, self.game)
        self.assertEqual(cultist.toughness, 3)
        self.assertEqual(cultist.horror.amount, 3)

    def test_syzygy_without_red_tokens(self):
        self.make_ancient(name="Сизигия", cultists=self.SYZYGY)
        # Жетоны на синем делении (индекс 1) не считаются
        self.update_state(elder_tokens={"omen": {"1": 3}})
        self.assertEqual(ancients.cultist_toughness(self.game), 1)
        horror, _ = ancients.cultist_checks(self.game)
        self.assertEqual(horror.amount, 1)

    def test_nyarlathotep_horror_uses_investigator_tokens(self):
        self.make_ancient(name="Ньярлатхотеп", cultists=self.NYARLATHOTEP)
        self.assertTrue(ancients.horror_from_own_elder_tokens(self.game))
        self.assertIsNone(ancients.syzygy_bonus(self.game))
        self.update_state(elder_tokens={"investigators": {"7": 3}})
        # Без сыщика «*»-ужас не раскрывается
        horror, damage = ancients.cultist_checks(self.game)
        self.assertIsNone(horror)
        self.assertEqual(damage.amount, 2)
        horror, _ = ancients.cultist_checks(self.game, player_id=7)
        self.assertEqual(horror, MonsterCheck(skill="Воля", modifier=-1,
                                              amount=3))
        horror_0, _ = ancients.cultist_checks(self.game, player_id=8)
        self.assertEqual(horror_0.amount, 0)
        cultist = Monster(token_id=1, name="Культист", toughness=1)
        ancients.apply_cultist_panel(cultist, self.game, player_id=7)
        self.assertEqual(cultist.horror.amount, 3)
        self.assertEqual(cultist.horror.modifier, -1)
        self.assertEqual(cultist.toughness, 1)


class CultistCombatDynamicTests(AncientBase):
    """Бой с культистом: «*»-статы пересчитываются с учётом сыщика."""

    def setUp(self):
        super().setUp()
        from apps.game.models import Player

        self.users = []
        self.players = []
        for i in range(2):
            u = User.objects.create_user(
                email=f"dyn{i}@test.ru", password="x")
            self.users.append(u)
            self.players.append(Player.objects.create(
                game=self.game, user=u, seat_order=i))
        inv = {
            "card_id": None, "name": "Test", "location_id": "arkham",
            "health": 5, "max_health": 5, "sanity": 5, "max_sanity": 5,
            "skills": {"Знания": 2, "Общение": 2, "Внимание": 2,
                       "Сила": 3, "Воля": 3},
            "skill_modifiers": {"Знания": 0, "Общение": 0, "Внимание": 0,
                                "Сила": 0, "Воля": 0},
            "inventory": {"assets": [], "spells": [], "artifacts": [],
                          "conditions": [], "tickets": [], "clues": [],
                          "focus": []},
            "defeated": False, "delayed": False, "local_actions_used": [],
        }
        self.update_state(
            investigators={
                str(self.players[0].id): dict(inv),
                str(self.players[1].id): dict(inv),
            },
            elder_tokens={"investigators": {str(self.players[0].id): 2}},
        )

    def test_combat_recomputes_nyarlathotep_horror_for_fighter(self):
        from apps.game.engine import combat

        self.make_ancient(name="Ньярлатхотеп", cultists={
            "toughness": "1",
            "checks": [
                {"check": "[Воля] −1", "value": "*"},
                {"check": "—", "value": "—"},
            ],
            "text": "Ужас равен числу имеющихся у вас жетонов Древних.",
        })
        self.update_state(monsters=[{
            "token_id": 1, "name": "Культист", "location_id": "arkham",
            "toughness": 1, "current_health": 0,
            "horror": {"skill": "Воля", "modifier": -1, "amount": 0},
            "damage": {"skill": "Сила", "modifier": 0, "amount": 2},
            "epic": False, "abilities": [],
        }])
        res = combat.fight_monster(
            self.game, self.players[0].id, 1, rng=random.Random(4))
        # У сыщика 2 жетона Древних → ужас 2 (а не 0 из панели)
        self.assertIsNotNone(res.horror)
        self.assertEqual(
            res.horror.sanity_lost, max(0, 2 - res.horror.successes))
        monster = self.load_state().monsters[0]
        self.assertEqual(monster.horror.amount, 2)



