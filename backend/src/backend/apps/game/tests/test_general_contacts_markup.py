"""Тесты разметки общих контактов (core.json: 1201–1248).

Пилот (19 карт) + оставшиеся 28 карт «Общий контакт» (1218 — отдельно,
через `lose_improvement`). Проверяется, что размеченные эффекты реально
применяются через движок: проверки, выбор ветки (`choose_effect`), взят
из резерва/колоды, перемещение по ближайшему (город/врата), задержание,
состояния по коду/категории, optional (в т.ч. цена уликами/собранностью/
ресурсами), случайная локация, монстры в именных городах, засада.
Простые карты дополнительно покрыты авто-smoke (`test_markup_smoke.py`).
"""

from __future__ import annotations

import io
import json
import random

from apps.game.engine import effects, reactions
from apps.game.models import Card
from apps.game.tests.test_effects import EffectsTestBase
from apps.game.tests.test_helpers import decline_check_reroll


class GeneralContactsMarkupTests(EffectsTestBase):
    """Разметка общих контактов (core.json)."""

    _ext_seq = 97000
    _cond_seq = 96400

    def _rng(self, value):
        rng = random.Random()
        rng.randint = lambda a, b: value
        return rng

    def _load(self, ext_id):
        data = json.load(
            io.open("data/effects/core.json", encoding="utf-8"))
        return data[str(ext_id)]

    def _run(self, ext_id, zone, rng_value=6, location="arkham",
             choice=None):
        eff = self._load(ext_id)
        res = effects.apply_effect(
            self.game, eff,
            {"player_id": 1, "zone": zone, "location": location,
             "choice": choice or {}, "rng": self._rng(rng_value)})
        decline_check_reroll(self.game)
        return res

    def _deck_card(self, card_type, name, subtype=""):
        """Карта в предметной колоде (Актив/Артефакт/Заклинание/Уникальный)."""
        type(self)._ext_seq += 1
        card = Card.objects.create(
            external_id=type(self)._ext_seq, name=name,
            card_type=card_type, subtype=subtype, data={"meta": {}},
            effect={})
        attr = {
            "Актив": "asset_deck",
            "Артефакт": "artifact_deck",
            "Заклинание": "spell_deck",
            "Уникальный актив": "unique_deck",
        }[card_type]
        deck = self.game.state.setdefault(
            attr, {"cards": [], "discard": []})
        deck.setdefault("cards", []).append(card.id)
        deck.setdefault("discard", [])
        self.game.save(update_fields=["state"])
        return card

    def _cond(self, code, name, subtype=""):
        """Карта состояния в колоде с кодом типа (`meta.code`)."""
        type(self)._cond_seq += 1
        card = Card.objects.create(
            external_id=type(self)._cond_seq, name=name,
            card_type="Состояние", subtype=subtype,
            data={"meta": {"code": code}}, effect={})
        self.game.state["condition_deck"]["cards"].append(card.id)
        self.game.save(update_fields=["state"])
        return card

    def _clue_deck(self, locations=("arkham", "london", "rome")):
        self.game.state["clue_deck"] = {
            "cards": [{"location_id": loc} for loc in locations],
            "discard": [],
        }
        self.game.save(update_fields=["state"])

    def _set_world(self):
        self.game.state["world"] = {
            "arkham": {"id": "arkham", "name": "Аркхэм", "kind": "city",
                       "type": "city"},
            "london": {"id": "london", "name": "Лондон", "kind": "city",
                       "type": "city"},
            "space-8": {"id": "space-8", "name": "Клетка 8", "kind": "space",
                        "type": "sea"},
            "space-9": {"id": "space-9", "name": "Клетка 9", "kind": "space",
                        "type": "wild"},
        }
        self.game.save(update_fields=["state"])

    def _asset(self, name, subtype="Вещь — Оружие"):
        return self._deck_card("Актив", name, subtype)

    def _reserve_card(self, name, subtype="Вещь — Оружие"):
        """Карта только в резерве активов (без колоды)."""
        type(self)._ext_seq += 1
        card = Card.objects.create(
            external_id=type(self)._ext_seq, name=name,
            card_type="Актив", subtype=subtype, data={"meta": {}},
            effect={})
        self.game.state.setdefault(
            "asset_deck", {"cards": [], "discard": []})
        self.game.state["asset_reserve"] = [card.id]
        self.game.save(update_fields=["state"])
        return card

    def _add_item(self, card, bucket="assets"):
        self.inv(1)["inventory"][bucket].append(
            {"card_id": card.id, "name": card.name, "subtype": card.subtype})
        self.game.save(update_fields=["state"])

    # --- 1201: выбор вещи из резерва или колоды ---

    def test_1201_city_choose_thing_from_reserve(self):
        card = self._reserve_card("Нож")
        self._run(1201, "Город", rng_value=6)
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "choose_effect")
        self.assertEqual(pending.options, ["0", "1"])
        reactions.resolve(
            self.game, 1, pending.id, apply=True, choice={"variant": 0})
        self.assertEqual(
            [a["card_id"] for a in self.inv(1)["inventory"]["assets"]],
            [card.id])
        self.assertEqual(self.game.state["asset_reserve"], [])

    def test_1201_city_choose_thing_from_deck(self):
        card = self._asset("Нож")
        self.game.state["asset_reserve"] = []
        self.game.save(update_fields=["state"])
        self._run(1201, "Город", rng_value=6)
        pending = reactions.get_pending(self.game)
        reactions.resolve(
            self.game, 1, pending.id, apply=True, choice={"variant": 1})
        self.assertEqual(
            [a["card_id"] for a in self.inv(1)["inventory"]["assets"]],
            [card.id])

    def test_1201_city_fail_imprisonment(self):
        self._cond("imprisonment", "Заключение", "Препятствие")
        self._run(1201, "Город", rng_value=1)
        conds = self.inv(1)["inventory"]["conditions"]
        self.assertEqual([c["code"] for c in conds], ["imprisonment"])

    def test_1201_wild_thing_and_sanity_loss(self):
        card = self._asset("Нож")
        self._run(1201, "Глушь")
        self.assertEqual(
            [a["card_id"] for a in self.inv(1)["inventory"]["assets"]],
            [card.id])
        self.assertEqual(self.inv(1)["sanity"], 2)

    # --- 1202: перемещение к соседней локации, выбор улика/навык ---

    def test_1202_sea_moves_adjacent_and_loses_sanity(self):
        self._set_world()
        self._run(1202, "Море")
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "location")
        self.assertIn("london", pending.options)
        reactions.resolve(
            self.game, 1, pending.id, apply=True, location="london")
        self.assertEqual(self.inv(1)["location_id"], "london")
        self.assertEqual(self.inv(1)["sanity"], 2)

    def test_1202_wild_choose_clue_or_improve(self):
        self._run(1202, "Глушь", rng_value=6)
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "choose_effect")
        reactions.resolve(
            self.game, 1, pending.id, apply=True, choice={"variant": 1})
        self.assertEqual(self.inv(1)["skill_modifiers"]["Знания"], 1)

    def test_1202_city_success_places_clue(self):
        self._clue_deck()
        self._run(1202, "Город", rng_value=6)
        self.assertEqual(len(self.game.state["clues_on_board"]), 1)

    # --- 1203: заклинание как вариант выбора ---

    def test_1203_wild_choose_clue_or_spell(self):
        card = self._deck_card("Заклинание", "Туманы", "Чары")
        self._run(1203, "Глушь", rng_value=6)
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "choose_effect")
        reactions.resolve(
            self.game, 1, pending.id, apply=True, choice={"variant": 1})
        self.assertEqual(
            [s["card_id"] for s in self.inv(1)["inventory"]["spells"]],
            [card.id])

    # --- 1214: билеты и выбор комбинации сброса ---

    def test_1214_city_success_two_tickets(self):
        self._run(1214, "Город", rng_value=6)
        transports = sorted(
            t["transport"] for t in self.inv(1)["inventory"]["tickets"])
        self.assertEqual(transports, ["ship", "train"])

    def test_1214_sea_fail_discard_two_combination(self):
        thing1 = self._asset("Нож", "Вещь — Оружие")
        thing2 = self._asset("Верёвка", "Вещь — Предмет")
        trinket = self._asset("Амулет", "Безделушка — Волшебное")
        for c in (thing1, thing2, trinket):
            self._add_item(c)
        self._run(1214, "Море", rng_value=1)
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "choose_effect")
        self.assertEqual(len(pending.options), 3)
        # Вариант 1: вещь + безделушка
        reactions.resolve(
            self.game, 1, pending.id, apply=True, choice={"variant": 1})
        left = self.inv(1)["inventory"]["assets"]
        self.assertEqual(len(left), 1)
        self.assertEqual(left[0]["name"], "Нож")

    # --- 1216: optional «провести ночь» ---

    def test_1216_sea_optional_places_two_clues(self):
        self._clue_deck()
        self._run(1216, "Море")
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "optional")
        reactions.resolve(self.game, 1, pending.id, apply=True)
        self.assertEqual(len(self.game.state["clues_on_board"]), 2)

    # --- 1217: optional «взять Долг» -> задача ---

    def test_1217_city_optional_debt_for_task(self):
        card = self._deck_card(
            "Уникальный актив", "Старый дневник", "Задача")
        self._run(1217, "Город")
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "optional")
        reactions.resolve(self.game, 1, pending.id, apply=True)
        conds = self.inv(1)["inventory"]["conditions"]
        self.assertEqual([c["name"] for c in conds], ["Долг"])
        uniques = self.inv(1)["inventory"]["uniques"]
        self.assertEqual(uniques[0]["card_id"], card.id)

    # --- 1220: перемещение к ближайшим вратам ---

    def test_1220_wild_fail_moves_to_nearest_gate(self):
        self._set_world()
        self.game.state["gates"] = [
            {"location_id": "london", "symbol": "синий"}]
        self.game.save(update_fields=["state"])
        self._run(1220, "Глушь", rng_value=1)
        self.assertEqual(self.inv(1)["sanity"], 2)
        self.assertEqual(self.inv(1)["location_id"], "london")
        self.assertIsNone(reactions.get_pending(self.game))

    # --- 1228: ухудшение навыка ---

    def test_1228_wild_fail_worsens_attention(self):
        self._run(1228, "Глушь", rng_value=1)
        self.assertEqual(self.inv(1)["skill_modifiers"]["Внимание"], -1)

    # --- 1235: optional за собранность и «Галлюцинации» ---

    def test_1235_wild_optional_focus_improves_skill(self):
        self.inv(1)["inventory"]["focus"] = [{}]
        self.game.save(update_fields=["state"])
        self._run(1235, "Глушь")
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "optional")
        reactions.resolve(self.game, 1, pending.id, apply=True)
        self.assertEqual(self.inv(1)["inventory"]["focus"], [])
        skill_pending = reactions.get_pending(self.game)
        self.assertEqual(skill_pending.kind, "skill")
        reactions.resolve(
            self.game, 1, skill_pending.id, apply=True,
            choice={"skill": "Воля"})
        self.assertEqual(self.inv(1)["skill_modifiers"]["Воля"], 1)

    def test_1235_sea_fail_decline_loses_sanity(self):
        self._cond("hallucinations", "Галлюцинации", "Безумие")
        self._run(1235, "Море", rng_value=1)
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "optional")
        reactions.resolve(self.game, 1, pending.id, apply=False)
        self.assertEqual(self.inv(1)["sanity"], 1)
        self.assertEqual(self.inv(1)["inventory"]["conditions"], [])

    def test_1235_sea_fail_accept_hallucinations(self):
        self._cond("hallucinations", "Галлюцинации", "Безумие")
        self._run(1235, "Море", rng_value=1)
        pending = reactions.get_pending(self.game)
        reactions.resolve(self.game, 1, pending.id, apply=True)
        self.assertEqual(self.inv(1)["sanity"], 3)
        conds = self.inv(1)["inventory"]["conditions"]
        self.assertEqual([c["code"] for c in conds], ["hallucinations"])

    # --- 1238: именованный уникальный актив ---

    def test_1238_city_success_gains_agent_callahan(self):
        card = self._deck_card(
            "Уникальный актив", "Агент Каллахан", "Союзник — Персонаж")
        self._run(1238, "Город", rng_value=6)
        uniques = self.inv(1)["inventory"]["uniques"]
        self.assertEqual(uniques[0]["card_id"], card.id)

    # --- 1243: засада из разметки ---

    def test_1243_wild_fail_ambush(self):
        self._run(1243, "Глушь", rng_value=1)
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "combat")

    # --- 1207: состояние по категории + задержание ---

    def test_1207_wild_fail_madness_and_delayed(self):
        self._cond("amnesia", "Амнезия", "Безумие")
        self._run(1207, "Глушь", rng_value=1)
        conds = self.inv(1)["inventory"]["conditions"]
        self.assertEqual([c["code"] for c in conds], ["amnesia"])
        self.assertTrue(self.inv(1)["delayed"])

    # --- 1218: сброс жетона улучшения (lose_improvement) ---

    def test_1218_sea_fail_loses_improvement(self):
        self.inv(1)["skill_tokens"] = {"Воля": 2}
        self.inv(1)["skill_modifiers"]["Воля"] = 2
        self.game.save(update_fields=["state"])
        self._run(1218, "Море", rng_value=1)
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "skill")
        self.assertEqual(pending.skill_action, "lose")
        self.assertEqual(pending.options, ["Воля"])
        reactions.resolve(
            self.game, 1, pending.id, apply=True,
            choice={"skill": "Воля"})
        # Смягчённо: «+2» → «+1»
        self.assertEqual(self.inv(1)["skill_tokens"]["Воля"], 1)
        self.assertEqual(self.inv(1)["skill_modifiers"]["Воля"], 1)

    def test_1218_city_success_clue_and_diary(self):
        card = self._deck_card(
            "Уникальный актив", "Старый дневник", "Задача")
        self._run(1218, "Город", rng_value=6)
        self.assertEqual(len(self.inv(1)["inventory"]["clues"]), 3)
        uniques = self.inv(1)["inventory"]["uniques"]
        self.assertEqual(uniques[0]["card_id"], card.id)

    # --- 1211: задержаться -> восстановить рассудок или сбросить безумие ---

    def test_1211_wild_optional_restore_sanity(self):
        self.inv(1)["sanity"] = 1
        self.game.save(update_fields=["state"])
        self._run(1211, "Глушь")
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "optional")
        reactions.resolve(self.game, 1, pending.id, apply=True)
        self.assertTrue(self.inv(1)["delayed"])
        choose = reactions.get_pending(self.game)
        self.assertEqual(choose.kind, "choose_effect")
        reactions.resolve(self.game, 1, choose.id, apply=True,
                          choice={"variant": 0})
        self.assertEqual(self.inv(1)["sanity"], 4)

    def test_1211_wild_optional_discard_madness(self):
        cond = self._cond("paranoia", "Паранойя", "Безумие")
        self.inv(1)["inventory"]["conditions"].append({
            "card_id": cond.id, "name": cond.name, "side": 0,
            "subtype": cond.subtype, "code": "paranoia"})
        self.game.save(update_fields=["state"])
        self._run(1211, "Глушь")
        pending = reactions.get_pending(self.game)
        reactions.resolve(self.game, 1, pending.id, apply=True)
        choose = reactions.get_pending(self.game)
        reactions.resolve(self.game, 1, choose.id, apply=True,
                          choice={"variant": 1})
        self.assertEqual(self.inv(1)["inventory"]["conditions"], [])

    # --- 1212: услуга из резерва или из колоды активов ---

    def test_1212_city_choose_service_from_reserve(self):
        card = self._reserve_card("Наёмник", subtype="Услуга")
        self._run(1212, "Город", rng_value=6)
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "choose_effect")
        reactions.resolve(self.game, 1, pending.id, apply=True,
                          choice={"variant": 0})
        self.assertEqual(
            [a["card_id"] for a in self.inv(1)["inventory"]["assets"]],
            [card.id])

    def test_1212_city_choose_service_from_deck(self):
        card = self._deck_card("Актив", "Переводчик", "Услуга")
        self._run(1212, "Город", rng_value=6)
        pending = reactions.get_pending(self.game)
        reactions.resolve(self.game, 1, pending.id, apply=True,
                          choice={"variant": 1})
        self.assertEqual(
            [a["card_id"] for a in self.inv(1)["inventory"]["assets"]],
            [card.id])

    # --- 1219: случайная локация (по жетону банка улик) ---

    def test_1219_city_fail_moves_to_random_location(self):
        self._clue_deck(("london", "rome"))
        self._run(1219, "Город", rng_value=1)
        self.assertEqual(self.inv(1)["location_id"], "london")

    # --- 1226: травма или ухудшение Силы ---

    def test_1226_wild_fail_optional_worsen_strength(self):
        self._run(1226, "Глушь", rng_value=1)
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "optional")
        reactions.resolve(self.game, 1, pending.id, apply=True)
        self.assertEqual(self.inv(1)["skill_modifiers"]["Сила"], -1)
        self.assertEqual(self.inv(1)["inventory"]["conditions"], [])

    def test_1226_wild_fail_decline_takes_trauma(self):
        self._cond("back_injury", "Травма спины", "Травма")
        self._run(1226, "Глушь", rng_value=1)
        pending = reactions.get_pending(self.game)
        reactions.resolve(self.game, 1, pending.id, apply=False)
        conds = self.inv(1)["inventory"]["conditions"]
        self.assertEqual([c["code"] for c in conds], ["back_injury"])

    # --- 1232: открыть врата за «Обещание могущества» ---

    def test_1232_sea_optional_opens_gate_for_promise(self):
        self.game.state["gate_deck"] = {
            "cards": [{"location_id": "arkham", "symbol": "синий"}],
            "discard": [],
        }
        self.game.save(update_fields=["state"])
        self._cond("promise_of_power", "Обещание могущества", "Сделка")
        self._run(1232, "Море")
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "optional")
        reactions.resolve(self.game, 1, pending.id, apply=True)
        gates = self.game.state.get("gates", [])
        self.assertEqual([g["location_id"] for g in gates], ["arkham"])
        conds = self.inv(1)["inventory"]["conditions"]
        self.assertEqual([c["code"] for c in conds], ["promise_of_power"])

    # --- 1233: собранность вместо потери рассудка ---

    def test_1233_sea_optional_focus_avoids_sanity_loss(self):
        self._cond("composure", "Хладнокровие", "Талант")
        self.inv(1)["inventory"]["focus"] = [{}]
        self.game.save(update_fields=["state"])
        self._run(1233, "Море")
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "optional")
        reactions.resolve(self.game, 1, pending.id, apply=True)
        self.assertEqual(self.inv(1)["sanity"], 3)
        self.assertEqual(self.inv(1)["inventory"]["focus"], [])

    def test_1233_sea_no_focus_loses_sanity_at_once(self):
        self._cond("composure", "Хладнокровие", "Талант")
        self._run(1233, "Море")
        self.assertIsNone(reactions.get_pending(self.game))
        self.assertEqual(self.inv(1)["sanity"], 1)

    # --- 1231: монстры в каждую именную городскую локацию ---

    def test_1231_wild_optional_spawns_monsters_in_named_cities(self):
        self._set_world()
        self._cond("promise_of_power", "Обещание могущества", "Сделка")
        self._run(1231, "Глушь")
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "optional")
        reactions.resolve(self.game, 1, pending.id, apply=True)
        monsters = self.game.state["monsters"]
        # «Клетки» (kind=space) — не именные города
        self.assertEqual(
            sorted(m["location_id"] for m in monsters),
            ["arkham", "london"])
        conds = self.inv(1)["inventory"]["conditions"]
        self.assertEqual([c["code"] for c in conds], ["promise_of_power"])

    def test_1231_wild_optional_decline_spawns_nothing(self):
        self._set_world()
        self._cond("promise_of_power", "Обещание могущества", "Сделка")
        self._run(1231, "Глушь")
        pending = reactions.get_pending(self.game)
        reactions.resolve(self.game, 1, pending.id, apply=False)
        self.assertEqual(self.game.state["monsters"], [])
        self.assertEqual(self.inv(1)["inventory"]["conditions"], [])

    # --- 1234: перемещение к вратам / ближайший город и билеты ---

    def test_1234_city_choose_gate_moves_to_gate(self):
        self._set_world()
        self.game.state["gates"] = [
            {"location_id": "arkham", "symbol": "синий"},
            {"location_id": "london", "symbol": "красный"},
        ]
        self.game.save(update_fields=["state"])
        self._run(1234, "Город", rng_value=6)
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "gate")
        reactions.resolve(self.game, 1, pending.id, apply=True,
                          choice={"location": "london"})
        self.assertEqual(self.inv(1)["location_id"], "london")

    def test_1234_sea_fail_nearest_city_and_discard_ship_tickets(self):
        self._set_world()
        self.inv(1)["location_id"] = "space-9"  # не город
        self.inv(1)["inventory"]["tickets"] = [
            {"transport": "ship"}, {"transport": "train"}]
        self.game.save(update_fields=["state"])
        self._run(1234, "Море", rng_value=1)
        self.assertEqual(self.inv(1)["location_id"], "arkham")
        tickets = self.inv(1)["inventory"]["tickets"]
        self.assertEqual([t["transport"] for t in tickets], ["train"])

    # --- 1236: знамение за «Луну XVIII» ---

    def test_1236_city_optional_advances_omen_for_moon(self):
        card = self._deck_card(
            "Уникальный актив", "Луна XVIII", "Безделушка — Таро")
        self._run(1236, "Город")
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "optional")
        reactions.resolve(self.game, 1, pending.id, apply=True)
        self.assertEqual(self.game.state.get("omen", 0), 1)
        uniques = self.inv(1)["inventory"]["uniques"]
        self.assertEqual(uniques[0]["card_id"], card.id)

    # --- 1242 / 1248: цена-ресурс в optional ---

    def test_1242_sea_optional_spends_resource_for_clue(self):
        self.inv(1)["inventory"]["resources"] = [{}]
        self.game.save(update_fields=["state"])
        self._run(1242, "Море")
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "optional")
        reactions.resolve(self.game, 1, pending.id, apply=True)
        self.assertEqual(self.inv(1)["inventory"]["resources"], [])
        self.assertEqual(len(self.inv(1)["inventory"]["clues"]), 3)

    def test_1242_sea_optional_decline_keeps_resource(self):
        self.inv(1)["inventory"]["resources"] = [{}]
        self.game.save(update_fields=["state"])
        self._run(1242, "Море")
        pending = reactions.get_pending(self.game)
        reactions.resolve(self.game, 1, pending.id, apply=False)
        self.assertEqual(len(self.inv(1)["inventory"]["resources"]), 1)
        self.assertEqual(len(self.inv(1)["inventory"]["clues"]), 2)

    def test_1242_sea_no_resource_skips_optional(self):
        self.inv(1)["inventory"]["resources"] = []
        self.game.save(update_fields=["state"])
        self._run(1242, "Море")
        self.assertIsNone(reactions.get_pending(self.game))
        self.assertEqual(len(self.inv(1)["inventory"]["clues"]), 2)

    def test_1248_wild_optional_spends_resource_for_artifact(self):
        card = self._deck_card("Артефакт", "Странный предмет", "Вещь")
        self.inv(1)["inventory"]["resources"] = [{}]
        self.game.save(update_fields=["state"])
        self._run(1248, "Глушь")
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "optional")
        reactions.resolve(self.game, 1, pending.id, apply=True)
        self.assertEqual(self.inv(1)["inventory"]["resources"], [])
        artifacts = self.inv(1)["inventory"]["artifacts"]
        self.assertEqual(artifacts[0]["card_id"], card.id)
