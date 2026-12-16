"""Тесты фазы контактов (encounters.py) и сборки колод (state.py)."""

from __future__ import annotations

import random

from django.test import TestCase

from apps.game.engine import encounters
from apps.game.models import Card, Expansion, Game, Player
from apps.game.engine.state import (
    ANCIENT_FILTERED_DECKS,
    EncounterDeck,
    build_encounter_decks,
    build_initial_state,
    build_monster_deck,
    load_game_state,
)
from apps.users.models import User


class EncounterTestBase(TestCase):
    def setUp(self):
        self.host = User.objects.create_user(email="enc@test.ru", password="x")
        self.game = Game.objects.create(code="ENC001", host=self.host, max_players=4)
        self.player = Player.objects.create(
            game=self.game, user=self.host, seat_order=0
        )
        self.game.state = {
            "investigators": {str(self.player.id): self._inv("arkham")},
            "monsters": [],
            "gates": [],
            "clues_on_board": [],
            "rumors": [],
            "expedition": {},
            "world": {
                "arkham": {"type": "city", "decks": ["america", "expedition"]},
                "london": {"type": "city", "decks": ["europe", "expedition"]},
                "space-2": {"type": "sea", "decks": ["general"]},
                "space-4": {"type": "wild", "decks": ["general"]},
                "amazon": {"type": "wild", "decks": ["expedition"]},
                "plateau-of-leng": {"type": "", "field": "antarctica",
                                    "decks": ["mountains", "antarctica"]},
            },
        }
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

    def inv(self):
        return self.game.state["investigators"][str(self.player.id)]

    def set_location(self, location):
        self.inv()["location_id"] = location
        self.game.save(update_fields=["state"])

    def add_monster(self, token_id=1, location="arkham", epic=False):
        self.game.state["monsters"].append({
            "token_id": token_id, "name": "Гуль", "location_id": location,
            "toughness": 2, "current_health": 0,
            "horror": None, "damage": None, "epic": epic, "abilities": [],
        })
        self.game.save(update_fields=["state"])

    def kinds(self):
        return [e.kind for e in encounters.available_encounters(self.game, self.player.id)]


class PendingCombatTests(EncounterTestBase):
    def test_no_monsters(self):
        self.assertEqual(encounters.pending_combat(self.game, self.player.id), [])

    def test_monsters_in_location(self):
        self.add_monster(token_id=1)
        self.add_monster(token_id=2, epic=True)
        order = encounters.pending_combat(self.game, self.player.id)
        self.assertEqual([m.token_id for m in order], [1, 2])

    def test_monsters_other_location_ignored(self):
        self.add_monster(token_id=1, location="london")
        self.assertEqual(encounters.pending_combat(self.game, self.player.id), [])


class AvailableEncounterTests(EncounterTestBase):
    def test_city_base_decks(self):
        # Аркхэм: america + expedition
        self.assertEqual(self.kinds(), ["america", "expedition"])

    def test_sea_uses_general(self):
        self.set_location("space-2")
        self.assertEqual(self.kinds(), ["general"])

    def test_wild_uses_general(self):
        self.set_location("space-4")
        self.assertEqual(self.kinds(), ["general"])

    def test_antarctica_base_decks_without_clue(self):
        # Поисковая колода Антарктиды — не базовая (нужна улика).
        self.set_location("plateau-of-leng")
        self.assertEqual(self.kinds(), ["mountains"])

    def test_antarctica_clue_adds_antarctica_search(self):
        # Улика на антарктическом поле → «Поисковый контакт в Антарктиде».
        self.set_location("plateau-of-leng")
        self.game.state["clues_on_board"].append(
            {"location_id": "plateau-of-leng"})
        self.game.save(update_fields=["state"])
        options = encounters.available_encounters(self.game, self.player.id)
        self.assertEqual(
            [(o.kind, o.source) for o in options],
            [("mountains", "location"), ("antarctica", "clue")])

    def test_monsters_block_noncombat(self):
        self.add_monster()
        self.assertEqual(self.kinds(), [])

    def test_gate_adds_otherworld(self):
        self.game.state["gates"].append({"location_id": "arkham"})
        self.game.save(update_fields=["state"])
        self.assertIn("otherworld", self.kinds())

    def test_clue_adds_search(self):
        self.game.state["clues_on_board"].append({"location_id": "arkham"})
        self.game.save(update_fields=["state"])
        self.assertIn("search", self.kinds())

    def test_expedition_adds_expedition(self):
        # В Аркхэме expedition уже базовая; проверим на глуши без неё
        self.set_location("space-4")
        self.game.state["expedition"] = {"location_id": "space-4"}
        self.game.save(update_fields=["state"])
        self.assertIn("expedition", self.kinds())

    def test_expedition_other_location_not_added(self):
        self.set_location("space-4")
        self.game.state["expedition"] = {"location_id": "amazon"}
        self.game.save(update_fields=["state"])
        self.assertNotIn("expedition", self.kinds())

    def test_ruins_adds_ruins(self):
        self.game.state["ruins"] = {"location_id": "arkham"}
        self.game.save(update_fields=["state"])
        self.assertIn("ruins", self.kinds())

    def test_rumor_adds_special(self):
        self.game.state["rumors"] = [{"card_id": 1, "location_id": "arkham"}]
        self.game.save(update_fields=["state"])
        self.assertIn("special", self.kinds())

    def test_multiple_sources_all_listed(self):
        # Город + врата + улика + экспедиция + руины + слух
        self.game.state["gates"].append({"location_id": "arkham"})
        self.game.state["clues_on_board"].append({"location_id": "arkham"})
        self.game.state["expedition"] = {"location_id": "arkham"}
        self.game.state["ruins"] = {"location_id": "arkham"}
        self.game.state["rumors"] = [{"card_id": 1, "location_id": "arkham"}]
        self.game.save(update_fields=["state"])
        kinds = self.kinds()
        for expected in ("america", "expedition", "otherworld", "search",
                         "ruins", "special"):
            self.assertIn(expected, kinds)

    def test_no_duplicates(self):
        # expedition и как базовая, и как жетон — не дублируется
        self.game.state["expedition"] = {"location_id": "arkham"}
        self.game.save(update_fields=["state"])
        kinds = self.kinds()
        self.assertEqual(kinds.count("expedition"), 1)

    def test_unknown_location_empty(self):
        self.set_location("Неизвестная локация")
        self.assertEqual(self.kinds(), [])

    def test_is_encounter_available(self):
        self.assertTrue(
            encounters.is_encounter_available(self.game, self.player.id, "america")
        )
        self.assertFalse(
            encounters.is_encounter_available(self.game, self.player.id, "otherworld")
        )

    def test_source_labels(self):
        self.game.state["gates"].append({"location_id": "arkham"})
        self.game.save(update_fields=["state"])
        by_kind = {e.kind: e for e in encounters.available_encounters(
            self.game, self.player.id)}
        self.assertEqual(by_kind["america"].source, "location")
        self.assertEqual(by_kind["otherworld"].source, "gate")


class BuildEncounterDecksTests(TestCase):
    def setUp(self):
        self.host = User.objects.create_user(email="deck@test.ru", password="x")
        self.game = Game.objects.create(code="DECK01", host=self.host, max_players=4)
        self.core = Expansion.objects.create(code="core", name="Базовая игра")
        self.utp = Expansion.objects.create(code="utp", name="Под пирамидами")
        self.game.expansions.add(self.core)

    def _card(self, ext_id, card_type, expansion, ancient=""):
        return Card.objects.create(
            external_id=ext_id, name=f"{card_type} {ext_id}",
            card_type=card_type, expansion=expansion, ancient=ancient,
        )

    def test_decks_built_from_expansion(self):
        general = self._card(1, "Общий контакт", self.core)
        self._card(2, "Контакт в Америке", self.core)
        decks = build_encounter_decks(self.game, rng=random.Random(1))
        self.assertIn(EncounterDeck.GENERAL, decks)
        self.assertIn(EncounterDeck.AMERICA, decks)
        self.assertEqual(decks[EncounterDeck.GENERAL].cards, [general.id])

    def test_excluded_expansion_not_included(self):
        self._card(1, "Общий контакт", self.core)
        self._card(2, "Контакт в Египте", self.utp)  # utp не включён
        decks = build_encounter_decks(self.game, rng=random.Random(1))
        self.assertIn(EncounterDeck.GENERAL, decks)
        self.assertNotIn(EncounterDeck.EGYPT, decks)

    def test_empty_decks_omitted(self):
        self._card(1, "Общий контакт", self.core)
        decks = build_encounter_decks(self.game, rng=random.Random(1))
        self.assertNotIn(EncounterDeck.AMERICA, decks)

    def test_search_filtered_by_ancient(self):
        ancient = Card.objects.create(
            external_id=100, name="Ктулху", card_type="Лист Древнего",
            expansion=self.core,
        )
        self.game.ancient = ancient
        self.game.save(update_fields=["ancient"])
        ktulhu = self._card(1, "Поисковый контакт", self.core, ancient="Ктулху")
        self._card(2, "Поисковый контакт", self.core, ancient="Хастур")
        decks = build_encounter_decks(self.game, rng=random.Random(1))
        self.assertEqual(decks[EncounterDeck.SEARCH].cards, [ktulhu.id])

    def test_special_filtered_by_ancient(self):
        ancient = Card.objects.create(
            external_id=100, name="Хастур", card_type="Лист Древнего",
            expansion=self.core,
        )
        self.game.ancient = ancient
        self.game.save(update_fields=["ancient"])
        hastur = self._card(1, "Особый контакт", self.core, ancient="Хастур")
        self._card(2, "Особый контакт", self.core, ancient="Ктулху")
        decks = build_encounter_decks(self.game, rng=random.Random(1))
        self.assertEqual(decks[EncounterDeck.SPECIAL].cards, [hastur.id])

    def test_deck_shuffled(self):
        ids = [self._card(i, "Общий контакт", self.core).id for i in range(1, 21)]
        decks = build_encounter_decks(self.game, rng=random.Random(42))
        self.assertEqual(sorted(decks[EncounterDeck.GENERAL].cards), sorted(ids))
        # Перемешано (с вероятностью ~1 порядок не совпадёт с исходным)
        self.assertNotEqual(decks[EncounterDeck.GENERAL].cards, ids)

    def test_ancient_filtered_decks_constant(self):
        self.assertEqual(
            ANCIENT_FILTERED_DECKS,
            frozenset({EncounterDeck.SEARCH, EncounterDeck.SPECIAL}),
        )

    def test_monster_deck_only_regular(self):
        # В колоду монстров входят только обычные, эпические — нет
        regular = self._card(1, "Монстр", self.core)
        self._card(2, "Эпический монстр", self.core)
        deck = build_monster_deck(self.game, rng=random.Random(1))
        self.assertEqual(deck.cards, [regular.id])

    def test_monster_deck_excludes_disabled_expansion(self):
        self._card(1, "Монстр", self.core)
        self._card(2, "Монстр", self.utp)  # utp не включён
        deck = build_monster_deck(self.game, rng=random.Random(1))
        self.assertEqual(len(deck.cards), 1)

    def test_monster_deck_filtered_by_ancient(self):
        ancient = Card.objects.create(
            external_id=100, name="Ктулху", card_type="Лист Древнего",
            expansion=self.core,
        )
        self.game.ancient = ancient
        self.game.save(update_fields=["ancient"])
        own = self._card(1, "Монстр", self.core, ancient="Ктулху")
        self._card(2, "Монстр", self.core, ancient="Хастур")
        common = self._card(3, "Монстр", self.core, ancient="")
        deck = build_monster_deck(self.game, rng=random.Random(1))
        self.assertEqual(sorted(deck.cards), sorted([own.id, common.id]))


class BuildInitialStateTests(TestCase):
    def setUp(self):
        self.host = User.objects.create_user(email="init@test.ru", password="x")
        self.game = Game.objects.create(code="INIT01", host=self.host, max_players=4)
        self.core = Expansion.objects.create(code="core", name="Базовая игра")
        self.game.expansions.add(self.core)
        self.player = Player.objects.create(
            game=self.game, user=self.host, seat_order=0
        )

    def test_state_has_world_and_decks(self):
        state = build_initial_state(self.game, [], rng=random.Random(1))
        # Базовая игра: основное поле содержит Аркхэм
        self.assertIn("arkham", state.world)
        self.assertEqual(state.world["arkham"].type, "city")
        self.assertIsInstance(state.encounter_decks, dict)

    def test_world_excludes_disabled_expansions(self):
        state = build_initial_state(self.game, [], rng=random.Random(1))
        # Египет (utp) не включён — его локаций нет
        self.assertNotIn("alexandria", state.world)
        # Антарктида (mom) не включена
        self.assertNotIn("plateau-of-leng", state.world)

    def test_world_includes_enabled_expansion(self):
        self.game.expansions.add(Expansion.objects.create(code="utp", name="Под пирамидами"))
        state = build_initial_state(self.game, [], rng=random.Random(1))
        self.assertIn("alexandria", state.world)


class ResolveEncounterTests(EncounterTestBase):
    """Розыгрыш контакта: вытягивание карты, эффект on_encounter, зона."""

    def _make_contact(self, ext_id, card_type="Контакт в Америке",
                      effect=None, zones=None):
        card = Card.objects.create(
            external_id=ext_id, name=f"Контакт {ext_id}",
            card_type=card_type, effect=effect or {},
            data={"sides": [{"side": 0, "zones": zones or []}]},
        )
        return card

    def _set_deck(self, kind, card_ids, discard_ids=()):
        self.game.state.setdefault("encounter_decks", {})[kind] = {
            "cards": list(card_ids), "discard": list(discard_ids),
        }
        self.game.save(update_fields=["state"])

    def test_draw_advances_deck(self):
        c1 = self._make_contact(9001)
        c2 = self._make_contact(9002)
        self._set_deck("america", [c1.id, c2.id])
        res = encounters.resolve_encounter(self.game, self.player.id, "america")
        self.assertEqual(res.card.id, c1.id)
        deck = load_game_state(self.game).encounter_decks[EncounterDeck.AMERICA]
        self.assertEqual(deck.cards, [c2.id])

    def test_draw_second_card(self):
        c1 = self._make_contact(9001)
        c2 = self._make_contact(9002)
        self._set_deck("america", [c1.id, c2.id])
        encounters.resolve_encounter(self.game, self.player.id, "america")
        res = encounters.resolve_encounter(self.game, self.player.id, "america")
        self.assertEqual(res.card.id, c2.id)

    def test_deck_reshuffles_when_exhausted(self):
        c1 = self._make_contact(9001)
        self._set_deck("america", [], discard_ids=[c1.id])  # уже исчерпана
        res = encounters.resolve_encounter(
            self.game, self.player.id, "america", rng=random.Random(1))
        self.assertEqual(res.card.id, c1.id)
        deck = self.game.state["encounter_decks"]["america"]
        self.assertEqual(deck["cards"], [])
        self.assertEqual(deck["discard"], [])

    def test_unavailable_raises(self):
        # otherworld недоступен (нет врат)
        with self.assertRaises(encounters.EncounterError):
            encounters.resolve_encounter(self.game, self.player.id, "otherworld")

    def test_empty_deck_raises(self):
        # america доступен (Аркхэм), но колода не собрана
        with self.assertRaises(encounters.EncounterError):
            encounters.resolve_encounter(self.game, self.player.id, "america")

    def test_applies_on_encounter_effect(self):
        effect = {"trigger": "on_encounter", "steps": [
            {"op": "gain", "target": "self", "clues": 1}]}
        card = self._make_contact(9001, effect=effect)
        self._set_deck("america", [card.id])
        encounters.resolve_encounter(self.game, self.player.id, "america")
        self.assertEqual(len(self.inv()["inventory"]["clues"]), 1)

    def test_ignores_other_trigger(self):
        # Эффект с другим триггером не применяется
        effect = {"trigger": "on_rest", "steps": [
            {"op": "gain", "target": "self", "clues": 1}]}
        card = self._make_contact(9001, effect=effect)
        self._set_deck("america", [card.id])
        encounters.resolve_encounter(self.game, self.player.id, "america")
        self.assertEqual(len(self.inv()["inventory"]["clues"]), 0)

    def test_zone_text_selected(self):
        zones = [
            {"name": "Город", "text": "Городской текст"},
            {"name": "Глушь", "text": "Текст глуши"},
        ]
        card = self._make_contact(9001, zones=zones)
        self._set_deck("america", [card.id])
        res = encounters.resolve_encounter(
            self.game, self.player.id, "america", zone="Глушь")
        self.assertEqual(res.text, "Текст глуши")
        self.assertEqual(res.zone, "Глушь")

    def test_zone_text_all_when_no_zone(self):
        zones = [
            {"name": "Город", "text": "Городской текст"},
            {"name": "Глушь", "text": "Текст глуши"},
        ]
        card = self._make_contact(9001, zones=zones)
        self._set_deck("america", [card.id])
        res = encounters.resolve_encounter(self.game, self.player.id, "america")
        self.assertIn("Городской текст", res.text)
        self.assertIn("Текст глуши", res.text)

    def test_choice_passed_to_effect(self):
        effect = {"trigger": "on_encounter", "steps": [
            {"op": "move", "target": "self", "to_location": "$choice.location"}]}
        card = self._make_contact(9001, effect=effect)
        self._set_deck("america", [card.id])
        encounters.resolve_encounter(
            self.game, self.player.id, "america",
            choice={"location": "london"})
        self.assertEqual(self.inv()["location_id"], "london")

    def test_effect_error_reported(self):
        # Кривой эффект не роняет розыгрыш, а попадает в effect_errors
        effect = {"trigger": "on_encounter", "steps": [{"op": "explode"}]}
        card = self._make_contact(9001, effect=effect)
        self._set_deck("america", [card.id])
        res = encounters.resolve_encounter(self.game, self.player.id, "america")
        self.assertTrue(res.effect_errors)


class RumorEncounterTests(EncounterTestBase):
    """Контакт самого слуха: kind «rumor:<card_id>», триггер on_encounter."""

    _ext = 92000

    def _make_rumor(self, *, effect=None, text="Текст контакта слуха",
                    name="Слух"):
        type(self)._ext += 1
        return Card.objects.create(
            external_id=type(self)._ext, name=name, card_type="Карта Мифа",
            effect=effect or {},
            data={"meta": {"Признак": "Процесс — слух"},
                  "sides": [{"side": 0, "body_text": text}]})

    def _add_rumor(self, card, location="arkham"):
        self.game.state["rumors"].append({
            "card_id": card.id, "name": card.name,
            "kind": "Процесс — слух", "location_id": location})
        self.game.save(update_fields=["state"])

    def test_marked_rumor_gives_own_contact(self):
        card = self._make_rumor(effect={
            "trigger": "on_encounter",
            "steps": [{"op": "gain", "target": "self", "clues": 1}]})
        self._add_rumor(card)
        options = encounters.available_encounters(self.game, self.player.id)
        kinds = [o.kind for o in options]
        self.assertIn(f"rumor:{card.id}", kinds)
        self.assertNotIn("special", kinds)
        opt = next(o for o in options if o.kind == f"rumor:{card.id}")
        self.assertEqual(opt.source, "rumor")
        self.assertEqual(opt.card_type, "Карта Мифа")

    def test_unmarked_rumor_keeps_special_fallback(self):
        card = self._make_rumor()
        self._add_rumor(card)
        kinds = self.kinds()
        self.assertIn("special", kinds)
        self.assertNotIn(f"rumor:{card.id}", kinds)

    def test_resolve_rumor_encounter_applies_effect_and_text(self):
        card = self._make_rumor(
            text="Текст контакта слуха",
            effect={"trigger": "on_encounter",
                    "steps": [{"op": "gain", "target": "self",
                               "clues": 1}]})
        self._add_rumor(card)
        res = encounters.resolve_encounter(
            self.game, self.player.id, f"rumor:{card.id}",
            rng=random.Random(1))
        self.assertEqual(res.card.id, card.id)
        self.assertEqual(res.card.name, card.name)
        self.assertEqual(res.text, "Текст контакта слуха")
        self.assertEqual(res.effect_errors, [])
        self.assertEqual(len(self.inv()["inventory"]["clues"]), 1)
        # Колоду контактов не трогали (карта из колоды не тянулась).
        self.assertNotIn(
            "special", self.game.state.get("encounter_decks", {}))

    def test_resolve_rumor_encounter_can_discard_itself(self):
        card = self._make_rumor(effect={
            "trigger": "on_encounter",
            "steps": [{"op": "discard_ongoing"}]})
        self._add_rumor(card)
        res = encounters.resolve_encounter(
            self.game, self.player.id, f"rumor:{card.id}",
            rng=random.Random(1))
        self.assertEqual(res.effect_errors, [])
        self.assertEqual(self.game.state["rumors"], [])

    def test_rumor_contact_unavailable_other_location(self):
        card = self._make_rumor(effect={
            "trigger": "on_encounter",
            "steps": [{"op": "discard_ongoing"}]})
        self._add_rumor(card, location="london")
        with self.assertRaises(encounters.EncounterError):
            encounters.resolve_encounter(
                self.game, self.player.id, f"rumor:{card.id}")

    def test_multiple_marked_rumors_listed(self):
        c1 = self._make_rumor(effect={
            "trigger": "on_encounter", "steps": []})
        c2 = self._make_rumor(effect={
            "trigger": "on_encounter", "steps": []})
        self._add_rumor(c1)
        self._add_rumor(c2)
        kinds = self.kinds()
        self.assertIn(f"rumor:{c1.id}", kinds)
        self.assertIn(f"rumor:{c2.id}", kinds)
