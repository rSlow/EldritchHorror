"""Тесты таксономии предметов (`engine/traits.py`)."""

from __future__ import annotations

from django.test import TestCase

from apps.game.engine.traits import parse_traits


class TraitsTests(TestCase):
    """Разбор «Признака» карт в категорию/подтипы/флаги."""

    def test_empty(self):
        traits = parse_traits(None)
        self.assertEqual(traits.category, "")
        self.assertEqual(traits.subtypes, [])
        self.assertIsNone(traits.spell_kind)

    def test_asset_magical_relic_weapon(self):
        traits = parse_traits("Вещь — Волшебная, Реликвия, Оружие")
        self.assertEqual(traits.category, "Вещь")
        self.assertEqual(
            sorted(traits.subtypes), ["волшебный", "оружие", "реликвия"])
        self.assertTrue(traits.magical)
        self.assertTrue(traits.relic)
        self.assertTrue(traits.weapon)

    def test_magical_spelling_variants(self):
        for raw in (
            "Вещь — Волшебная",
            "Безделушка — Волшебное",
            "Вещь — Оружие, Волшебный",
        ):
            self.assertTrue(parse_traits(raw).magical, raw)

    def test_ally_and_character(self):
        traits = parse_traits("Союзник — Персонаж")
        self.assertTrue(traits.ally)
        self.assertTrue(traits.character)
        self.assertFalse(traits.magical)

    def test_team_spellings(self):
        self.assertTrue(parse_traits("Услуга — Командная").team)
        spell = parse_traits("Чары — Командные")
        self.assertTrue(spell.team)
        self.assertEqual(spell.spell_kind, "Чары")

    def test_spell_kinds(self):
        for kind in ("Ореол", "Ритуал", "Чары"):
            traits = parse_traits(kind)
            self.assertEqual(traits.spell_kind, kind)
            self.assertEqual(traits.category, kind)

    def test_task_is_not_spell(self):
        traits = parse_traits("Задача")
        self.assertEqual(traits.category, "Задача")
        self.assertIsNone(traits.spell_kind)

    def test_condition_categories(self):
        self.assertEqual(parse_traits("Безумие").category, "Безумие")
        deal = parse_traits("Соглашение — Обычное")
        self.assertEqual(deal.category, "Соглашение")
        self.assertEqual(deal.subtypes, ["обычный"])
        talent = parse_traits("Талант — Дар")
        self.assertEqual(talent.category, "Талант")
        self.assertEqual(talent.subtypes, ["дар"])

    def test_book_elixir_tarot(self):
        self.assertTrue(parse_traits("Вещь — Книга").book)
        self.assertTrue(parse_traits("Вещь — Эликсир").elixir)
        self.assertTrue(parse_traits("Безделушка — Таро").tarot)

    def test_raw_text_is_kept(self):
        raw = "Вещь — Волшебная, Реликвия"
        self.assertEqual(parse_traits(raw).raw, raw)