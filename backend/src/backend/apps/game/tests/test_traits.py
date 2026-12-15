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


class TraitMatchesTests(TestCase):
    """Сопоставление подтипов для фильтров разметки (`matches`/`item_matches`)."""

    def test_matches_category(self):
        self.assertTrue(parse_traits("Союзник — Персонаж").matches("Союзник"))
        self.assertFalse(parse_traits("Вещь — Оружие").matches("Союзник"))

    def test_matches_subtype_variants(self):
        traits = parse_traits("Вещь — Волшебная, Реликвия, Оружие")
        self.assertTrue(traits.matches("Оружие"))
        self.assertTrue(traits.matches("оружие"))
        self.assertTrue(traits.matches("Волшебное"))
        self.assertTrue(traits.matches("Реликвия"))

    def test_matches_spell_kind(self):
        self.assertTrue(parse_traits("Ореол").matches("Ореол"))
        self.assertFalse(parse_traits("Ритуал").matches("Ореол"))

    def test_empty_query_matches_any(self):
        self.assertTrue(parse_traits("").matches(None))
        self.assertTrue(parse_traits("Вещь — Оружие").matches(""))

    def test_item_matches_model_and_dict(self):
        from apps.game.engine.state_models import CardItem
        from apps.game.engine.traits import item_matches

        ally = CardItem(card_id=1, name="Помощник",
                        subtype="Союзник — Персонаж")
        plain = CardItem(card_id=2, name="Камень")
        self.assertTrue(item_matches(ally, "Союзник"))
        self.assertFalse(item_matches(plain, "Союзник"))
        self.assertTrue(item_matches({"subtype": "Вещь — Оружие"}, "оружие"))
        self.assertFalse(item_matches({"name": "Без подтипа"}, "Союзник"))

class MythosKindTests(TestCase):
    """Тип карты Мифа — enum `MythosKind` (meta["Признак"])."""

    def test_mythos_kind_values(self):
        from apps.game.engine.traits import MYTHOS_KINDS, MythosKind

        self.assertEqual(
            set(MYTHOS_KINDS), {"Событие", "Процесс — слух", "Процесс"})
        self.assertEqual(MythosKind.EVENT.value, "Событие")
        self.assertEqual(MythosKind.RUMOR.value, "Процесс — слух")
        self.assertEqual(MythosKind.PROCESS.value, "Процесс")
