"""Тесты разметки карт Мифа Мира грёз (dl) и механик блока 21.

Карты Мифа «Мир грёз» (`data/effects/dl.json`): 3150–3157, 3159, 3160,
3162–3173 (3154 «Вместе мы выстоим» размечена в блоке 23; 3166 «Нет пути
назад» — в блоке 24). Механики блока: `count what=health/sanity/focus`,
`discard_items all=true`, `choose_player condition/most_items`, условия
`alone` и `location_has_item`, операции `discard_portals`/`spawn_portal`/
`shuffle_gates`/`gate_token_location`, `open_gate from_discard` (+`count`,
`from_discard` по памятке), `spawn_monster player_id`, `amount`-ссылки
`$ctx.*` в `ctx_at_least` и `card_tokens_at_least`, контекст `on_enter`
активных карт Мифа (ведущий сыщик + локация слуха).
"""

from __future__ import annotations

import io
import json
import random

from apps.game.engine import (
    effect_hooks,
    effects,
    encounters,
    mythos,
    reactions,
)
from apps.game.engine.triggers import EffectTrigger
from apps.game.models import Card, Player
from apps.game.tests.test_mythos import MythosTestBase
from apps.users.models import User


class DlMythosBase(MythosTestBase):
    """База тестов разметки Мифа «Мир грёз» (dl).

    Наследует `MythosTestBase` (сыщик в Аркхэме, мир из 4 локаций, колода
    состояний) и добавляет хелперы: разметка dl.json, карты Мифа/слухи,
    условия в колоде, колода жетонов врат и порталы.
    """

    _seq = 0

    def setUp(self):
        super().setUp()
        self.game.lead_investigator = self.player
        self.game.save(update_fields=["lead_investigator", "state"])
        st = self.state()
        for key, value in (
            ("mythos_deck", []),
            ("mythos_index", 0),
            ("rumors", []),
            ("processes", []),
            ("portals", []),
        ):
            st.setdefault(key, value)
        self.game.save(update_fields=["state"])

    def _rng(self, value: int) -> random.Random:
        """Детерминированный rng: `randint` всегда возвращает value."""
        rng = random.Random()
        rng.randint = lambda a, b: value
        return rng

    def _load_effect(self, ext_id: int) -> dict:
        """Разметка карты Мира грёз из data/effects/dl.json."""
        data = json.load(io.open("data/effects/dl.json", encoding="utf-8"))
        return data[str(ext_id)]

    def _inv_of(self, player_id: int) -> dict:
        return self.state()["investigators"][str(player_id)]

    def _add_investigator(self, location: str = "arkham") -> Player:
        type(self)._seq += 1
        user = User.objects.create_user(
            email=f"dl{type(self)._seq}@test.ru", password="x")
        player = Player.objects.create(
            game=self.game, user=user, seat_order=type(self)._seq)
        self.state()["investigators"][str(player.id)] = self._inv(location)
        self.game.save(update_fields=["state"])
        return player

    def _add_world_location(self, loc_id: str, expansion: str = "") -> None:
        place: dict = {"type": "wild", "decks": []}
        if expansion:
            place["expansion"] = expansion
        self.state()["world"][loc_id] = place
        self.game.save(update_fields=["state"])

    def _condition_in_deck(self, ext_id: int, name: str, code: str,
                           subtype: str = "") -> Card:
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

    def _set_gate_deck(self, cards, discard=None) -> None:
        self.state()["gate_deck"] = {
            "cards": [
                {"location_id": loc, "symbol": sym} for loc, sym in cards],
            "discard": [
                {"location_id": loc, "symbol": sym}
                for loc, sym in (discard or [])],
        }
        self.game.save(update_fields=["state"])

    def _mythos_card(self, ext_id: int, name: str, *,
                     kind: str = "Событие", symbols=None) -> Card:
        card = Card.objects.create(
            external_id=ext_id, name=name, card_type="Карта Мифа",
            data={"meta": {"Признак": kind},
                  "sides": [{"body_text": "текст"}],
                  "symbols": list(symbols or [])},
            effect=self._load_effect(ext_id))
        self.state()["mythos_deck"].append({"card_id": card.id, "name": name})
        self.game.save(update_fields=["state"])
        return card

    def _resolve(self, ext_id: int, name: str, *, kind: str = "Событие",
                 rng=None):
        """Кладёт карту в колоду Мифа и разыгрывает её (`resolve_mythos`)."""
        self._mythos_card(ext_id, name, kind=kind)
        return mythos.resolve_mythos(self.game, rng=rng or random.Random(1))

    def _rumor(self, ext_id: int, name: str, *, location: str = "") -> Card:
        """Активный слух в `state.rumors` с разметкой карты dl.json."""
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


class DlMythosOpsTests(DlMythosBase):
    """Юнит-тесты новых механик блока 21 (операции и условия)."""

    def _apply(self, steps, *, player_id=None, **ctx):
        return effects.apply_steps(
            self.game, steps,
            {"player_id": player_id or self.player.id, **ctx})

    # --- count: health / sanity / focus ---

    def test_count_health_and_sanity(self):
        inv = self._inv_of(self.player.id)
        inv["health"] = 4
        inv["sanity"] = 2
        self.game.save(update_fields=["state"])
        log = self._apply([
            {"op": "count", "what": "health", "target": "self"},
            {"op": "count", "what": "sanity", "target": "self",
             "store_as": "sanity"},
        ])
        self.assertEqual(log[0].count, 4)
        self.assertEqual(log[1].count, 2)

    def test_count_focus_reads_tokens(self):
        inv = self._inv_of(self.player.id)
        inv["inventory"]["focus"] = [{"location_id": ""}]
        self.game.save(update_fields=["state"])
        log = self._apply([
            {"op": "count", "what": "focus", "target": "self"}])
        self.assertEqual(log[0].count, 1)

    def test_lose_all_health_but_one(self):
        inv = self._inv_of(self.player.id)
        inv["health"] = 5
        self.game.save(update_fields=["state"])
        self._apply([
            {"op": "count", "what": "health", "target": "self",
             "subtract": 1, "store_as": "lose_health"},
            {"op": "lose", "target": "self", "health": "$ctx.lose_health"},
        ])
        self.assertEqual(self._inv_of(self.player.id)["health"], 1)

    # --- discard_items all ---

    def test_discard_items_all_discards_every_item(self):
        item1 = self._item_card(97101, "Книга", "Актив", "Вещь")
        item2 = self._item_card(97102, "Осколок", "Артефакт", "Вещь")
        self._give_item(self.player.id, "assets", item1, "Вещь")
        self._give_item(self.player.id, "artifacts", item2, "Вещь")
        log = self._apply([
            {"op": "discard_items", "target": "self", "all": True}])
        inv = self._inv_of(self.player.id)
        self.assertEqual(inv["inventory"]["assets"], [])
        self.assertEqual(inv["inventory"]["artifacts"], [])
        self.assertEqual(
            sorted(log[0].card_ids), sorted([item1.id, item2.id]))

    # --- choose_player: condition / most_items ---

    def test_choose_player_filters_by_condition(self):
        other = self._add_investigator("london")
        ally = self._item_card(97111, "Помощник", "Актив", "Союзник")
        self._give_item(other.id, "assets", ally, "Союзник")
        log = self._apply([
            {"op": "choose_player", "exclude_self": False,
             "condition": {"type": "has_item", "item_type": "asset",
                           "subtype": "Союзник"},
             "steps": []},
        ])
        self.assertEqual(log[0].options, [str(other.id)])
        self.assertEqual(log[0].chosen, other.id)
        self.assertFalse(log[0].pending)

    def test_choose_player_no_condition_match_skipped(self):
        log = self._apply([
            {"op": "choose_player", "exclude_self": False,
             "condition": {"type": "has_item", "item_type": "asset",
                           "subtype": "Союзник"},
             "steps": []},
        ])
        self.assertEqual(log[0].skipped, "нет вариантов")

    def test_choose_player_most_items_picks_richest(self):
        other = self._add_investigator("london")
        item1 = self._item_card(97121, "Книга", "Актив", "Вещь")
        item2 = self._item_card(97122, "Кинжал", "Актив", "Оружие")
        self._give_item(other.id, "assets", item1, "Вещь")
        self._give_item(other.id, "assets", item2, "Оружие")
        log = self._apply([
            {"op": "choose_player", "exclude_self": False,
             "most_items": True, "steps": []},
        ])
        self.assertEqual(log[0].options, [str(other.id)])
        self.assertEqual(log[0].chosen, other.id)

    def test_choose_player_most_items_tie_gives_pending(self):
        item1 = self._item_card(97123, "Книга", "Актив", "Вещь")
        self._give_item(self.player.id, "assets", item1, "Вещь")
        other = self._add_investigator("london")
        item2 = self._item_card(97124, "Кинжал", "Актив", "Оружие")
        self._give_item(other.id, "assets", item2, "Оружие")
        log = self._apply([
            {"op": "choose_player", "exclude_self": False,
             "most_items": True, "steps": []},
        ])
        self.assertTrue(log[0].pending)
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "player")
        self.assertEqual(
            sorted(pending.options),
            sorted([str(self.player.id), str(other.id)]))

    # --- условия alone / location_has_item ---

    def test_alone_condition(self):
        steps = [{"op": "if",
                  "condition": {"type": "alone"},
                  "then": [{"op": "lose", "target": "self", "sanity": 2}]}]
        other = self._add_investigator("arkham")
        # Второй сыщик в Аркхэме — никто не один.
        self._apply([{"op": "for_each_investigator", "steps": steps}])
        self.assertEqual(self._inv_of(self.player.id)["sanity"], 5)
        self.assertEqual(self._inv_of(other.id)["sanity"], 5)
        # Второй сыщик ушёл в Лондон — оба одни.
        self._inv_of(other.id)["location_id"] = "london"
        self.game.save(update_fields=["state"])
        self._apply([{"op": "for_each_investigator", "steps": steps}])
        self.assertEqual(self._inv_of(self.player.id)["sanity"], 3)
        self.assertEqual(self._inv_of(other.id)["sanity"], 3)

    def test_location_has_item_condition(self):
        other = self._add_investigator("arkham")
        artifact = self._item_card(
            97131, "Пентакль планов", "Артефакт", "Вещь — Волшебная")
        self._give_item(other.id, "artifacts", artifact, "Вещь — Волшебная")
        cond = {"type": "location_has_item", "location": "arkham",
                "item_type": "artifact", "name": "Пентакль планов"}
        steps = [{"op": "if", "condition": cond, "then": []}]
        log = self._apply(steps)
        self.assertTrue(log[0].condition_met)
        # Артефакт у сыщика в другой локации не считается.
        self._inv_of(other.id)["location_id"] = "london"
        self.game.save(update_fields=["state"])
        log = self._apply(steps)
        self.assertFalse(log[0].condition_met)

    # --- amount-ссылки в условиях ---

    def test_ctx_at_least_amount_reference(self):
        inv = self._inv_of(self.player.id)
        inv["inventory"]["clues"] = [
            {"location_id": ""}, {"location_id": ""}]
        self.game.save(update_fields=["state"])
        log = self._apply([
            {"op": "count", "what": "investigators", "store_as": "need"},
            {"op": "count", "what": "clues_inventory", "target": "self",
             "store_as": "have"},
            {"op": "if",
             "condition": {"type": "ctx_at_least", "field": "have",
                           "amount": "$ctx.need"},
             "then": []},
        ])
        # 1 сыщик, 2 улики → хватает.
        self.assertEqual(log[0].count, 1)
        self.assertTrue(log[2].condition_met)

    # --- жетоны врат: location / shuffle / open from discard ---

    def test_gate_token_location_peeks_top_without_change(self):
        self._set_gate_deck(
            [("london", "синий"), ("arkham", "красный")])
        log = self._apply([
            {"op": "gate_token_location", "store_as": "gate_loc"}])
        self.assertEqual(log[0].location, "london")
        cards = self.state()["gate_deck"]["cards"]
        self.assertEqual(
            [c["location_id"] for c in cards], ["london", "arkham"])

    def test_gate_token_location_empty_stack(self):
        self._set_gate_deck([])
        log = self._apply([
            {"op": "gate_token_location", "store_as": "gate_loc"}])
        self.assertEqual(log[0].location, "")

    def test_shuffle_gates_resets_face_up(self):
        self._set_gate_deck([
            ("london", "синий"), ("arkham", "красный"),
            ("amazon", "зелёный")])
        self.state()["gate_deck"]["cards"][0]["face_up"] = True
        self.game.save(update_fields=["state"])
        log = self._apply([{"op": "shuffle_gates"}])
        self.assertTrue(log[0].shuffled)
        cards = self.state()["gate_deck"]["cards"]
        self.assertEqual(len(cards), 3)
        self.assertFalse(any(c.get("face_up") for c in cards))

    def test_open_gate_from_discard_uses_scaling_count(self):
        # 1 сыщик → по памятке 1 врата; верх сброса — последний сброшенный.
        self._set_gate_deck(
            [("amazon", "зелёный")],
            discard=[("london", "красный"), ("arkham", "синий")])
        log = self._apply([{"op": "open_gate", "from_discard": True}])
        self.assertTrue(log[0].from_discard)
        self.assertEqual(log[0].locations, ["arkham"])
        gates = self.state()["gates"]
        self.assertEqual([g["location_id"] for g in gates], ["arkham"])
        self.assertEqual(gates[0]["symbol"], "синий")
        self.assertEqual(
            [c["location_id"] for c in self.state()["gate_deck"]["discard"]],
            ["london"])
        self.assertEqual(len(self.state()["monsters"]), 1)

    def test_open_gate_from_discard_explicit_count(self):
        self._set_gate_deck(
            [], discard=[("london", "красный"), ("arkham", "синий")])
        log = self._apply([
            {"op": "open_gate", "from_discard": True, "count": 2}])
        self.assertEqual(log[0].locations, ["arkham", "london"])
        self.assertEqual(
            sorted(g["location_id"] for g in self.state()["gates"]),
            ["arkham", "london"])
        self.assertEqual(self.state()["gate_deck"]["discard"], [])

    def test_open_gate_from_discard_empty_discard_skips(self):
        self._set_gate_deck([("amazon", "зелёный")], discard=[])
        log = self._apply([{"op": "open_gate", "from_discard": True}])
        self.assertEqual(log[0].locations, [])
        self.assertEqual(self.state()["gates"], [])

    # --- порталы: discard_portals / spawn_portal ---

    def test_discard_and_spawn_portals(self):
        for loc in ("unknown-kadath", "moon", "underworld"):
            self._add_world_location(loc, expansion="dl")
        self.state()["portals"] = [
            {"location_id": "arkham", "dreamlands_location_id": "moon"},
            {"location_id": "london", "dreamlands_location_id": "underworld"},
        ]
        self.game.save(update_fields=["state"])
        self._set_gate_deck([
            ("london", "синий"), ("arkham", "красный"),
            ("amazon", "зелёный")])
        log = self._apply([
            {"op": "discard_portals", "store_as": "portals"},
            {"op": "spawn_portal", "count": "$ctx.portals"},
        ])
        self.assertEqual(log[0].count, 2)
        self.assertEqual(log[1].requested, 2)
        self.assertEqual(len(log[1].portals), 2)
        portals = self.state()["portals"]
        self.assertEqual(len(portals), 2)
        self.assertEqual(
            [p["location_id"] for p in portals], ["london", "arkham"])
        self.assertEqual(
            [p["dreamlands_location_id"] for p in portals],
            ["unknown-kadath", "moon"])

    # --- spawn_monster player_id ---

    def test_spawn_monster_in_player_location(self):
        other = self._add_investigator("london")
        monster_card = Card.objects.create(
            external_id=3916, name="Доппельгангер",
            card_type="Эпический монстр",
            data={"meta": {"Стойкость": "5"}})
        self._apply([
            {"op": "spawn_monster", "card_external_id": 3916,
             "player_id": "$ctx.player_id"},
        ], player_id=other.id)
        monsters = self.state()["monsters"]
        self.assertEqual(len(monsters), 1)
        self.assertEqual(monsters[0]["location_id"], "london")
        self.assertEqual(monsters[0]["card_id"], monster_card.id)
        self.assertTrue(monsters[0]["epic"])


class DlMythosMarkupTests(DlMythosBase):
    """Разметка карт Мифа Мира грёз (`data/effects/dl.json`)."""

    # --- 3150 «Вниз по кроличьей норе» ---

    def test_3150_accept_gains_lost_in_time_and_closes_gate(self):
        self.add_gate("arkham", "зелёный")
        self._condition_in_deck(
            97301, "Затерян во времени и пространстве", "lost_in_time")
        res = self._resolve(3150, "Вниз по кроличьей норе")
        self.assertEqual(res.effect_errors, [])
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "optional")
        reactions.resolve(self.game, pending.player_id, pending.id, apply=True)
        inv = self._inv_of(self.player.id)
        self.assertEqual(
            [c["name"] for c in inv["inventory"]["conditions"]],
            ["Затерян во времени и пространстве"])
        self.assertEqual(self.state()["gates"], [])

    def test_3150_refuse_keeps_gate(self):
        self.add_gate("arkham", "зелёный")
        self._condition_in_deck(
            97302, "Затерян во времени и пространстве", "lost_in_time")
        res = self._resolve(3150, "Вниз по кроличьей норе")
        self.assertEqual(res.effect_errors, [])
        pending = reactions.get_pending(self.game)
        reactions.resolve(self.game, pending.player_id, pending.id, apply=False)
        inv = self._inv_of(self.player.id)
        self.assertEqual(inv["inventory"]["conditions"], [])
        self.assertEqual(len(self.state()["gates"]), 1)

    def test_3150_without_gate_no_question(self):
        res = self._resolve(3150, "Вниз по кроличьей норе")
        self.assertEqual(res.effect_errors, [])
        self.assertIsNone(reactions.get_pending(self.game))

    # --- 3151 «Напряжённые тренировки» ---

    def _accept_3151_and_choose(self, variant: int):
        """Согласиться на optional 3151 и выбрать вариант."""
        res = self._resolve(3151, "Напряжённые тренировки")
        self.assertEqual(res.effect_errors, [])
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "optional")
        reactions.resolve(self.game, pending.player_id, pending.id, apply=True)
        choice = reactions.get_pending(self.game)
        self.assertEqual(choice.kind, "choose_effect")
        reactions.resolve(
            self.game, choice.player_id, choice.id, apply=True,
            choice={"variant": variant})

    def test_3151_gain_focus(self):
        self._accept_3151_and_choose(0)
        inv = self._inv_of(self.player.id)
        self.assertEqual(len(inv["inventory"]["focus"]), 1)

    def test_3151_spend_focus_for_clue(self):
        inv = self._inv_of(self.player.id)
        inv["inventory"]["focus"] = [{"location_id": ""}]
        self.game.save(update_fields=["state"])
        self._accept_3151_and_choose(1)
        inv = self._inv_of(self.player.id)
        self.assertEqual(inv["inventory"]["focus"], [])
        self.assertEqual(len(inv["inventory"]["clues"]), 1)

    def test_3151_spend_focus_without_focus_gives_nothing(self):
        self._accept_3151_and_choose(1)
        inv = self._inv_of(self.player.id)
        self.assertEqual(inv["inventory"]["clues"], [])

    def test_3151_spend_clue_for_talent(self):
        self._condition_in_deck(97311, "Отвага", "valor", subtype="Талант")
        inv = self._inv_of(self.player.id)
        inv["inventory"]["clues"] = [{"location_id": ""}]
        self.game.save(update_fields=["state"])
        self._accept_3151_and_choose(2)
        inv = self._inv_of(self.player.id)
        self.assertEqual(inv["inventory"]["clues"], [])
        self.assertEqual(
            [c["name"] for c in inv["inventory"]["conditions"]], ["Отвага"])

    # --- 3152 «Самый подходящий для этой работы» ---

    def test_3152_talent_may_take_curse(self):
        talent = self._item_card(97321, "Отвага", "Состояние", "Талант")
        self._give_item(self.player.id, "conditions", talent, "Талант")
        self._condition_in_deck(97322, "Проклятие", "curse", subtype="Напасть")
        res = self._resolve(3152, "Самый подходящий для этой работы")
        self.assertEqual(res.effect_errors, [])
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "optional")
        reactions.resolve(self.game, pending.player_id, pending.id, apply=True)
        names = [
            c["name"]
            for c in self._inv_of(self.player.id)["inventory"]["conditions"]]
        self.assertIn("Проклятие", names)

    def test_3152_without_talent_no_question(self):
        self._condition_in_deck(97323, "Проклятие", "curse", subtype="Напасть")
        res = self._resolve(3152, "Самый подходящий для этой работы")
        self.assertEqual(res.effect_errors, [])
        self.assertIsNone(reactions.get_pending(self.game))

    # --- 3153 «Ложные обвинения» ---

    def test_3153_chosen_investigator_loses_ally_and_gets_imprisonment(self):
        other = self._add_investigator("london")
        ally = self._item_card(97331, "Помощник", "Актив", "Союзник")
        self._give_item(other.id, "assets", ally, "Союзник")
        self._condition_in_deck(97332, "Заключение", "imprisonment",
                                subtype="Препятствие")
        res = self._resolve(3153, "Ложные обвинения")
        self.assertEqual(res.effect_errors, [])
        # Кандидат один (только у него есть союзник) — без вопроса.
        self.assertIsNone(reactions.get_pending(self.game))
        inv = self._inv_of(other.id)
        self.assertEqual(inv["inventory"]["assets"], [])
        self.assertEqual(
            [c["name"] for c in inv["inventory"]["conditions"]],
            ["Заключение"])
        self.assertEqual(
            self._inv_of(self.player.id)["inventory"]["conditions"], [])

    def test_3153_no_allies_nothing_happens(self):
        res = self._resolve(3153, "Ложные обвинения")
        self.assertEqual(res.effect_errors, [])
        self.assertIsNone(reactions.get_pending(self.game))
        self.assertEqual(
            self._inv_of(self.player.id)["inventory"]["conditions"], [])

    # --- 3155 «Кошмар наяву» ---

    def test_3155_talent_holder_loses_sanity_and_talent(self):
        talent = self._item_card(97351, "Отвага", "Состояние", "Талант")
        self._give_item(self.player.id, "conditions", talent, "Талант")
        other = self._add_investigator("london")
        res = self._resolve(3155, "Кошмар наяву")
        self.assertEqual(res.effect_errors, [])
        inv = self._inv_of(self.player.id)
        self.assertEqual(inv["sanity"], 2)
        self.assertEqual(inv["inventory"]["conditions"], [])
        self.assertEqual(self._inv_of(other.id)["sanity"], 5)

    # --- 3156 «Работа на грани» ---

    def test_3156_lead_loses_all_health_but_one(self):
        res = self._resolve(3156, "Работа на грани")
        self.assertEqual(res.effect_errors, [])
        self.assertEqual(self._inv_of(self.player.id)["health"], 1)

    # --- 3157 «Ловец снов» ---

    def test_3157_devours_lost_in_time_holders(self):
        lost = self._item_card(
            97371, "Затерян во времени и пространстве", "Состояние",
            "Ограничение")
        self._give_item(self.player.id, "conditions", lost, "Ограничение")
        other = self._add_investigator("london")
        res = self._resolve(3157, "Ловец снов")
        self.assertEqual(res.effect_errors, [])
        self.assertTrue(self._inv_of(self.player.id)["defeated"])
        self.assertFalse(self._inv_of(other.id)["defeated"])

    # --- 3159 «Переменчивая фортуна» ---

    def test_3159_richest_investigator_discards_all_items(self):
        other = self._add_investigator("london")
        book = self._item_card(97391, "Книга", "Актив", "Вещь")
        knife = self._item_card(97392, "Кинжал", "Актив", "Оружие")
        self._give_item(self.player.id, "assets", book, "Вещь")
        self._give_item(other.id, "assets", book, "Вещь")
        self._give_item(other.id, "assets", knife, "Оружие")
        res = self._resolve(3159, "Переменчивая фортуна")
        self.assertEqual(res.effect_errors, [])
        # Богатейший один — без вопроса; у него сбрасываются ВСЕ вещи.
        self.assertIsNone(reactions.get_pending(self.game))
        self.assertEqual(self._inv_of(other.id)["inventory"]["assets"], [])
        self.assertEqual(
            len(self._inv_of(self.player.id)["inventory"]["assets"]), 1)

    # --- 3160 «Прыжок веры» ---

    def test_3160_optional_gains_lost_in_time_and_advances_mystery(self):
        self._condition_in_deck(
            97401, "Затерян во времени и пространстве", "lost_in_time")
        self.state()["mysteries"] = {
            "required": 3,
            "current": {"card_id": 1, "name": "Тайна", "progress": 0,
                        "target": 3},
        }
        self.game.save(update_fields=["state"])
        res = self._resolve(3160, "Прыжок веры")
        self.assertEqual(res.effect_errors, [])
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "optional")
        reactions.resolve(self.game, pending.player_id, pending.id, apply=True)
        inv = self._inv_of(self.player.id)
        self.assertEqual(
            [c["name"] for c in inv["inventory"]["conditions"]],
            ["Затерян во времени и пространстве"])
        self.assertEqual(
            self.state()["mysteries"]["current"]["progress"], 1)

    def test_3160_refuse_keeps_mystery(self):
        self._condition_in_deck(
            97402, "Затерян во времени и пространстве", "lost_in_time")
        self.state()["mysteries"] = {
            "required": 3,
            "current": {"card_id": 1, "name": "Тайна", "progress": 0,
                        "target": 3},
        }
        self.game.save(update_fields=["state"])
        self._resolve(3160, "Прыжок веры")
        pending = reactions.get_pending(self.game)
        reactions.resolve(self.game, pending.player_id, pending.id, apply=False)
        self.assertEqual(
            self.state()["mysteries"]["current"]["progress"], 0)
        self.assertEqual(
            self._inv_of(self.player.id)["inventory"]["conditions"], [])

    # --- 3162 «Сдвиг измерений» ---

    def test_3162_discards_all_portals_and_reopens_same_count(self):
        for loc in ("unknown-kadath", "moon", "underworld"):
            self._add_world_location(loc, expansion="dl")
        self.state()["portals"] = [
            {"location_id": "arkham", "dreamlands_location_id": "moon"},
            {"location_id": "london", "dreamlands_location_id": "underworld"},
        ]
        self.game.save(update_fields=["state"])
        self._set_gate_deck([
            ("london", "синий"), ("arkham", "красный"),
            ("amazon", "зелёный")])
        res = self._resolve(3162, "Сдвиг измерений")
        self.assertEqual(res.effect_errors, [])
        portals = self.state()["portals"]
        self.assertEqual(len(portals), 2)
        self.assertEqual(
            [p["dreamlands_location_id"] for p in portals],
            ["unknown-kadath", "moon"])
        self.assertEqual(
            [p["location_id"] for p in portals], ["london", "arkham"])

    # --- 3163 «Всё могло быть и хуже» (Процесс) ---

    def test_3163_process_enters_lead_loses_sanity_to_one(self):
        res = self._resolve(3163, "Всё могло быть и хуже", kind="Процесс")
        self.assertEqual(res.effect_errors, [])
        self.assertEqual(len(self.state()["processes"]), 1)
        self.assertEqual(self._inv_of(self.player.id)["sanity"], 1)

    def test_3163_reckoning_loses_sanity_and_discards(self):
        self._resolve(3163, "Всё могло быть и хуже", kind="Процесс")
        effect_hooks.apply_reckoning(
            self.game, scope="mythos", rng=random.Random(1))
        self.assertEqual(self._inv_of(self.player.id)["sanity"], 0)
        self.assertEqual(self.state()["processes"], [])

    # --- 3164 «Не доверяй никому» (Процесс) ---

    def test_3164_process_delays_lead(self):
        res = self._resolve(3164, "Не доверяй никому", kind="Процесс")
        self.assertEqual(res.effect_errors, [])
        self.assertEqual(len(self.state()["processes"]), 1)
        self.assertTrue(self._inv_of(self.player.id)["delayed"])

    def test_3164_reckoning_loners_lose_sanity_and_discards(self):
        other = self._add_investigator("london")
        self._resolve(3164, "Не доверяй никому", kind="Процесс")
        effect_hooks.apply_reckoning(
            self.game, scope="mythos", rng=random.Random(1))
        self.assertEqual(self._inv_of(self.player.id)["sanity"], 3)
        self.assertEqual(self._inv_of(other.id)["sanity"], 3)
        self.assertEqual(self.state()["processes"], [])

    def test_3164_reckoning_with_company_no_loss(self):
        self._add_investigator("arkham")
        self._resolve(3164, "Не доверяй никому", kind="Процесс")
        effect_hooks.apply_reckoning(
            self.game, scope="mythos", rng=random.Random(1))
        self.assertEqual(self._inv_of(self.player.id)["sanity"], 5)
        self.assertEqual(self.state()["processes"], [])

    # --- 3165 «Прорыв врат» ---

    def test_3165_opens_gates_from_discard_by_scaling(self):
        self._set_gate_deck(
            [("amazon", "зелёный")],
            discard=[("london", "красный"), ("arkham", "синий")])
        res = self._resolve(3165, "Прорыв врат")
        self.assertEqual(res.effect_errors, [])
        gates = self.state()["gates"]
        self.assertEqual([g["location_id"] for g in gates], ["arkham"])
        self.assertEqual(gates[0]["symbol"], "синий")

    # --- 3167 «Подменён другим» ---

    def test_3167_spawns_doppelganger_at_lead_location(self):
        Card.objects.create(
            external_id=3916, name="Доппельгангер",
            card_type="Эпический монстр",
            data={"meta": {"Стойкость": "5"}})
        other = self._add_investigator("london")
        res = self._resolve(3167, "Подменён другим")
        self.assertEqual(res.effect_errors, [])
        monsters = self.state()["monsters"]
        self.assertEqual(len(monsters), 1)
        self.assertEqual(monsters[0]["name"], "Доппельгангер")
        self.assertEqual(monsters[0]["location_id"], "arkham")
        self.assertTrue(monsters[0]["epic"])
        self.assertEqual(self._inv_of(other.id)["location_id"], "london")

    # --- 3168 «Затянут во врата» (слух) ---

    def test_3168_rumor_gives_lost_in_time_on_gate_open_here(self):
        self._rumor(3168, "Затянут во врата", location="arkham")
        self._condition_in_deck(
            97681, "Затерян во времени и пространстве", "lost_in_time")
        other = self._add_investigator("london")
        self._set_gate_deck([("arkham", "синий")])
        mythos.open_gate(
            self.game, "arkham", symbol="синий", rng=random.Random(1))
        inv = self._inv_of(self.player.id)
        self.assertEqual(
            [c["name"] for c in inv["inventory"]["conditions"]],
            ["Затерян во времени и пространстве"])
        self.assertEqual(
            self._inv_of(other.id)["inventory"]["conditions"], [])

    # --- 3169 «Стервятники» (слух, локация 15) ---

    def test_3169_contact_success_pays_clues_to_end_rumor(self):
        self._add_world_location("space-15")
        card = self._rumor(3169, "Стервятники", location="space-15")
        self._add_investigator("arkham")  # [число сыщиков] = 2
        inv = self._inv_of(self.player.id)
        inv["location_id"] = "space-15"
        inv["inventory"]["clues"] = [
            {"location_id": ""}, {"location_id": ""}]
        self.game.save(update_fields=["state"])
        res = encounters.resolve_rumor_encounter(
            self.game, self.player.id, f"rumor:{card.id}",
            rng=self._rng(6))
        self.assertEqual(res.effect_errors, [])
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "optional")
        self.assertEqual(pending.cost.clues, 2)  # [число сыщиков]
        reactions.resolve(
            self.game, pending.player_id, pending.id, apply=True)
        self.assertEqual(self.state()["rumors"], [])

    def test_3169_contact_fail_keeps_rumor(self):
        self._add_world_location("space-15")
        card = self._rumor(3169, "Стервятники", location="space-15")
        inv = self._inv_of(self.player.id)
        inv["location_id"] = "space-15"
        self.game.save(update_fields=["state"])
        res = encounters.resolve_rumor_encounter(
            self.game, self.player.id, f"rumor:{card.id}",
            rng=self._rng(1))
        self.assertEqual(res.effect_errors, [])
        self.assertIsNone(reactions.get_pending(self.game))
        self.assertEqual(len(self.state()["rumors"]), 1)

    # --- 3170 «Дверь в Туонелу» (слух, локация 14) ---

    def test_3170_contact_success_pays_clues_to_end_rumor(self):
        self._add_world_location("space-14")
        card = self._rumor(3170, "Дверь в Туонелу", location="space-14")
        inv = self._inv_of(self.player.id)
        inv["location_id"] = "space-14"
        inv["inventory"]["clues"] = [{"location_id": ""}]
        self.game.save(update_fields=["state"])
        res = encounters.resolve_rumor_encounter(
            self.game, self.player.id, f"rumor:{card.id}",
            rng=self._rng(6))
        self.assertEqual(res.effect_errors, [])
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "optional")
        self.assertEqual(pending.cost.clues, 1)  # [число сыщиков] = 1
        reactions.resolve(self.game, pending.player_id, pending.id, apply=True)
        self.assertEqual(self.state()["rumors"], [])

    def test_3170_reckoning_shuffles_gates_and_drops_elder_token(self):
        self._rumor(3170, "Дверь в Туонелу", location="space-14")
        self.state()["rumors"][0]["tokens"] = {"elder": 2}
        self.game.save(update_fields=["state"])
        self._set_gate_deck([("london", "синий")])
        self.state()["gate_deck"]["cards"][0]["face_up"] = True
        self.game.save(update_fields=["state"])
        effect_hooks.apply_reckoning(
            self.game, scope="mythos", rng=random.Random(1))
        cards = self.state()["gate_deck"]["cards"]
        self.assertFalse(any(c.get("face_up") for c in cards))
        self.assertEqual(self.state()["rumors"][0]["tokens"]["elder"], 1)

    # --- 3171 «Кошмарные сны» (слух) ---

    def _rest_trigger(self):
        effect_hooks.apply_ongoing_trigger(
            self.game, EffectTrigger.ON_REST,
            ctx=effects.EffectContext(
                player_id=self.player.id, location="arkham"))

    def test_3171_rest_places_clue_and_ends_rumor_at_half(self):
        self._rumor(3171, "Кошмарные сны")
        inv = self._inv_of(self.player.id)
        inv["inventory"]["clues"] = [{"location_id": ""}]
        self.game.save(update_fields=["state"])
        self._rest_trigger()
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "optional")
        self.assertEqual(pending.cost.clues, 1)
        reactions.resolve(self.game, pending.player_id, pending.id, apply=True)
        # 1 сыщик → половина [1] = 1 улика на карте → слух прекращён.
        self.assertEqual(self.state()["rumors"], [])

    def test_3171_needs_half_of_investigators(self):
        self._add_investigator("london")
        self._add_investigator("london")  # 3 сыщика → нужно 2 улики
        self._rumor(3171, "Кошмарные сны")
        inv = self._inv_of(self.player.id)
        inv["inventory"]["clues"] = [
            {"location_id": ""}, {"location_id": ""}]
        self.game.save(update_fields=["state"])
        self._rest_trigger()
        pending = reactions.get_pending(self.game)
        reactions.resolve(self.game, pending.player_id, pending.id, apply=True)
        self.assertEqual(len(self.state()["rumors"]), 1)
        self.assertEqual(self.state()["rumors"][0]["tokens"]["clue"], 1)
        self._rest_trigger()
        pending = reactions.get_pending(self.game)
        reactions.resolve(self.game, pending.player_id, pending.id, apply=True)
        self.assertEqual(self.state()["rumors"], [])

    def test_3171_refuse_keeps_rumor(self):
        self._rumor(3171, "Кошмарные сны")
        inv = self._inv_of(self.player.id)
        inv["inventory"]["clues"] = [{"location_id": ""}]
        self.game.save(update_fields=["state"])
        self._rest_trigger()
        pending = reactions.get_pending(self.game)
        reactions.resolve(self.game, pending.player_id, pending.id, apply=False)
        self.assertEqual(len(self.state()["rumors"]), 1)
        self.assertEqual(
            len(self._inv_of(self.player.id)["inventory"]["clues"]), 1)

    # --- 3172 «Рвущий завесу» (слух, эпический монстр) ---

    def _epic_veil_render(self) -> Card:
        return Card.objects.create(
            external_id=3935, name="Рвущий завесу",
            card_type="Эпический монстр",
            data={"meta": {"Стойкость": "½ + 2"}})

    def test_3172_enters_opens_gate_and_spawns_epic_monster_there(self):
        self._epic_veil_render()
        self._set_gate_deck([("london", "синий"), ("arkham", "красный")])
        res = self._resolve(3172, "Рвущий завесу", kind="Процесс — слух")
        self.assertEqual(res.effect_errors, [])
        self.assertEqual(len(self.state()["rumors"]), 1)
        self.assertEqual(
            [g["location_id"] for g in self.state()["gates"]], ["london"])
        monsters = self.state()["monsters"]
        # Монстр с врат + эпический «Рвущий завесу» в локации врат.
        epic = [m for m in monsters if m["name"] == "Рвущий завесу"]
        self.assertEqual(len(epic), 1)
        self.assertEqual(epic[0]["location_id"], "london")
        self.assertTrue(epic[0]["epic"])
        self.assertEqual(
            sorted(m["location_id"] for m in monsters),
            ["london", "london"])

    def test_3172_defeating_monster_ends_rumor(self):
        self._epic_veil_render()
        self._set_gate_deck([("london", "синий")])
        self._resolve(3172, "Рвущий завесу", kind="Процесс — слух")
        effect_hooks.apply_ongoing_trigger(
            self.game, EffectTrigger.ON_DEFEAT,
            ctx=effects.EffectContext(monster_card_external_id=3935))
        self.assertEqual(self.state()["rumors"], [])

    def test_3172_reckoning_moves_monster_to_top_gate_token_location(self):
        self._epic_veil_render()
        self._set_gate_deck([("london", "синий"), ("arkham", "красный")])
        self._resolve(3172, "Рвущий завесу", kind="Процесс — слух")
        effect_hooks.apply_reckoning(
            self.game, scope="mythos", rng=random.Random(1))
        monster = next(
            m for m in self.state()["monsters"]
            if m["name"] == "Рвущий завесу")
        self.assertEqual(monster["location_id"], "arkham")
        # Пентакля планов ни у кого нет → врата в Аркхэме открываются.
        self.assertIn(
            "arkham", [g["location_id"] for g in self.state()["gates"]])

    def test_3172_reckoning_no_gate_with_pentacle(self):
        self._epic_veil_render()
        artifact = self._item_card(
            97721, "Пентакль планов", "Артефакт", "Вещь — Волшебная")
        self._give_item(
            self.player.id, "artifacts", artifact, "Вещь — Волшебная")
        self._set_gate_deck([("london", "синий"), ("arkham", "красный")])
        self._resolve(3172, "Рвущий завесу", kind="Процесс — слух")
        effect_hooks.apply_reckoning(
            self.game, scope="mythos", rng=random.Random(1))
        monster = next(
            m for m in self.state()["monsters"]
            if m["name"] == "Рвущий завесу")
        self.assertEqual(monster["location_id"], "arkham")
        self.assertEqual(
            [g["location_id"] for g in self.state()["gates"]], ["london"])

    # --- 3173 «Песнь сфер» (слух, Аркхэм) ---

    def test_3173_rumor_location_parsed_and_contact_ends_rumor(self):
        card = Card.objects.create(
            external_id=3173, name="Песнь сфер", card_type="Карта Мифа",
            data={"meta": {"Признак": "Процесс — слух"},
                  "sides": [{"body_text": (
                      "В качестве контакта сыщик в Аркхэме может "
                      "попытаться прервать ужасающий ритуал "
                      "([Знания] − 1). При успехе он может потратить "
                      "улики в количестве, равном [число сыщиков], чтобы "
                      "прекратить этот слух.")}]},
            effect=self._load_effect(3173))
        self.state()["world"]["arkham"]["name"] = "Аркхэм"
        self.state()["mythos_deck"].append(
            {"card_id": card.id, "name": card.name})
        self.game.save(update_fields=["state"])
        res = mythos.resolve_mythos(self.game, rng=random.Random(1))
        self.assertEqual(res.effect_errors, [])
        self.assertEqual(len(self.state()["rumors"]), 1)
        self.assertEqual(self.state()["rumors"][0]["location_id"], "arkham")
        inv = self._inv_of(self.player.id)
        inv["inventory"]["clues"] = [{"location_id": ""}]
        self.game.save(update_fields=["state"])
        res = encounters.resolve_rumor_encounter(
            self.game, self.player.id, f"rumor:{card.id}",
            rng=self._rng(6))
        self.assertEqual(res.effect_errors, [])
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "optional")
        self.assertEqual(pending.cost.clues, 1)
        reactions.resolve(self.game, pending.player_id, pending.id, apply=True)
        self.assertEqual(self.state()["rumors"], [])


class DlJointHealth3154Tests(DlMythosBase):
    """Совместная трата здоровья/рассудка + разметка 3154.

    Механики блока 23: `OptionalCost.health`/`sanity`,
    `OptionalStep.joint_exclude_self` (при `joint` отвечающий в оплате не
    участвует — платят «остальные»), `effects._joint_stat_pool`,
    `effects.pay_group_stat`; цена `optional` может быть и личной
    (без `joint` — платит сам сыщик).
    """

    def _apply(self, steps, *, player_id=None, **ctx):
        return effects.apply_steps(
            self.game, steps,
            {"player_id": player_id or self.player.id, **ctx})

    def _set_stats(self, player_id: int, **fields) -> None:
        inv = self._inv_of(player_id)
        inv.update(fields)
        self.game.save(update_fields=["state"])

    def _other(self, *, health: int, sanity: int) -> Player:
        player = self._add_investigator("london")
        self._set_stats(player.id, health=health, sanity=sanity)
        return player

    def test_joint_health_paid_by_others_excluding_responder(self):
        self._set_stats(self.player.id, health=5, sanity=5)
        other = self._other(health=4, sanity=4)
        self._apply([
            {"op": "optional", "target": "self", "joint": True,
             "joint_exclude_self": True, "cost": {"health": 2},
             "prompt": "Остальные скидываются здоровьем?",
             "steps": [{"op": "log", "message": "paid"}]},
        ])
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "optional")
        self.assertTrue(pending.joint)
        self.assertTrue(pending.joint_exclude_self)
        self.assertEqual(pending.cost.health, 2)
        res = reactions.resolve(
            self.game, pending.player_id, pending.id, apply=True,
            rng=self._rng(1))
        self.assertTrue(res.paid)
        self.assertEqual(self._inv_of(self.player.id)["health"], 5)
        self.assertEqual(self._inv_of(other.id)["health"], 2)
        self.assertTrue(any(e.op == "lose" for e in res.log))

    def test_joint_health_distributed_across_others(self):
        self._set_stats(self.player.id, health=5, sanity=5)
        other1 = self._other(health=1, sanity=4)
        other2 = self._other(health=4, sanity=4)
        self._apply([
            {"op": "optional", "target": "self", "joint": True,
             "joint_exclude_self": True, "cost": {"health": 3},
             "prompt": "?"},
        ])
        pending = reactions.get_pending(self.game)
        reactions.resolve(
            self.game, pending.player_id, pending.id, apply=True,
            rng=self._rng(1))
        self.assertEqual(self._inv_of(self.player.id)["health"], 5)
        self.assertEqual(self._inv_of(other1.id)["health"], 0)
        self.assertTrue(self._inv_of(other1.id)["defeated"])
        self.assertEqual(self._inv_of(other2.id)["health"], 2)

    def test_joint_health_insufficient_applies_else(self):
        self._set_stats(self.player.id, health=5, sanity=5)
        self._other(health=1, sanity=4)
        self._apply([
            {"op": "optional", "target": "self", "joint": True,
             "joint_exclude_self": True, "cost": {"health": 3},
             "prompt": "?",
             "else": [
                 {"op": "count", "what": "health", "target": "self",
                  "store_as": "lead_health"},
                 {"op": "lose", "target": "self",
                  "health": "$ctx.lead_health"},
             ]},
        ])
        self.assertIsNone(reactions.get_pending(self.game))
        inv = self._inv_of(self.player.id)
        self.assertEqual(inv["health"], 0)
        self.assertTrue(inv["defeated"])

    def test_joint_sanity_paid_by_others(self):
        self._set_stats(self.player.id, health=5, sanity=5)
        other = self._other(health=4, sanity=4)
        self._apply([
            {"op": "optional", "target": "self", "joint": True,
             "joint_exclude_self": True, "cost": {"sanity": 2},
             "prompt": "?"},
        ])
        pending = reactions.get_pending(self.game)
        reactions.resolve(
            self.game, pending.player_id, pending.id, apply=True,
            rng=self._rng(1))
        self.assertEqual(self._inv_of(self.player.id)["sanity"], 5)
        self.assertEqual(self._inv_of(other.id)["sanity"], 2)

    def test_self_health_cost_in_optional(self):
        """Без `joint` цену здоровьем платит сам сыщик."""
        self._set_stats(self.player.id, health=5, sanity=5)
        self._apply([
            {"op": "optional", "target": "self",
             "cost": {"health": 1}, "prompt": "Потратить здоровье?"},
        ])
        pending = reactions.get_pending(self.game)
        self.assertFalse(pending.joint)
        reactions.resolve(
            self.game, pending.player_id, pending.id, apply=True,
            rng=self._rng(1))
        self.assertEqual(self._inv_of(self.player.id)["health"], 4)

    def test_3154_markup_paid_by_others(self):
        """3154: ведущий не платит; здоровье и рассудок — отдельные выборы."""
        self._set_stats(self.player.id, health=5, sanity=5)
        other1 = self._other(health=4, sanity=4)
        other2 = self._other(health=4, sanity=4)
        self._resolve(3154, "Вместе мы выстоим", rng=self._rng(1))
        # [число сыщиков] = 3 (все сыщики в партии)
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "optional")
        self.assertEqual(pending.cost.health, 3)
        self.assertTrue(pending.joint)
        self.assertTrue(pending.joint_exclude_self)
        reactions.resolve(
            self.game, pending.player_id, pending.id, apply=True,
            rng=self._rng(1))
        self.assertEqual(self._inv_of(self.player.id)["health"], 5)
        self.assertEqual(self._inv_of(other1.id)["health"], 1)
        self.assertEqual(self._inv_of(other2.id)["health"], 4)
        # второй выбор — рассудок; отказ: ведущий теряет весь рассудок
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "optional")
        self.assertEqual(pending.cost.sanity, 3)
        reactions.resolve(
            self.game, pending.player_id, pending.id, apply=False,
            rng=self._rng(1))
        inv = self._inv_of(self.player.id)
        self.assertEqual(inv["sanity"], 0)
        self.assertTrue(inv["defeated"])

    def test_3154_markup_refuse_health_loses_all_health(self):
        self._set_stats(self.player.id, health=5, sanity=5)
        other1 = self._other(health=4, sanity=4)
        other2 = self._other(health=4, sanity=4)
        self._resolve(3154, "Вместе мы выстоим", rng=self._rng(1))
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.cost.health, 3)
        reactions.resolve(
            self.game, pending.player_id, pending.id, apply=False,
            rng=self._rng(1))
        # отказ от оплаты здоровьем: ведущий теряет всё здоровье
        self.assertEqual(self._inv_of(self.player.id)["health"], 0)
        self.assertTrue(self._inv_of(self.player.id)["defeated"])
        # затем рассудок: остальные соглашаются оплатить
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "optional")
        self.assertEqual(pending.cost.sanity, 3)
        reactions.resolve(
            self.game, pending.player_id, pending.id, apply=True,
            rng=self._rng(1))
        self.assertEqual(self._inv_of(self.player.id)["sanity"], 5)
        self.assertEqual(self._inv_of(other1.id)["sanity"], 1)
        self.assertEqual(self._inv_of(other2.id)["sanity"], 4)


class DlNoWayBack3166Tests(DlMythosBase):
    """Разметка 3166 «Нет пути назад»: эффекты по числу разгаданных Тайн.

    Текст карты: «0+: Повысьте безысходность на 1. 1+: Ведущий сыщик берёт
    состояние «Проклятие». 2+: Каждый сыщик берёт состояние «Проклятие»».
    """

    def _set_solved(self, count: int) -> None:
        """Отмечает `count` разгаданных тайн в состоянии партии."""
        self.state()["mysteries"] = {
            "required": 3,
            "solved": [
                {"card_id": 3200 + i, "name": f"Тайна {i + 1}"}
                for i in range(count)
            ],
            "current": None,
        }
        self.game.save(update_fields=["state"])

    def _condition_names(self, player_id: int) -> list[str]:
        """Имена состояний сыщика."""
        inv = self._inv_of(player_id)
        return [c["name"] for c in inv["inventory"].get("conditions", [])]

    def test_3166_no_mysteries_only_doom(self):
        """0 разгаданных тайн: только +1 безысходность."""
        res = self._resolve(3166, "Нет пути назад")
        self.assertEqual(res.effect_errors, [])
        self.assertEqual(self.state()["doom"], 16)
        self.assertEqual(self._condition_names(self.player.id), [])
        self.assertIsNone(reactions.get_pending(self.game))

    def test_3166_one_mystery_lead_gets_curse(self):
        """1 тайна: «Проклятие» берёт только ведущий сыщик."""
        self._set_solved(1)
        other = self._add_investigator("london")
        res = self._resolve(3166, "Нет пути назад")
        self.assertEqual(res.effect_errors, [])
        self.assertEqual(self.state()["doom"], 16)
        self.assertEqual(self._condition_names(self.player.id), ["Проклятие"])
        self.assertEqual(self._condition_names(other.id), [])

    def test_3166_two_mysteries_everyone_gets_curse(self):
        """2+ тайны: «Проклятие» берёт каждый сыщик."""
        self._set_solved(2)
        # Второй экземпляр «Проклятия» в колоде — по одному на сыщика.
        self._condition_in_deck(97316, "Проклятие", "curse")
        other = self._add_investigator("london")
        res = self._resolve(3166, "Нет пути назад")
        self.assertEqual(res.effect_errors, [])
        self.assertEqual(self.state()["doom"], 16)
        self.assertEqual(self._condition_names(self.player.id), ["Проклятие"])
        self.assertEqual(self._condition_names(other.id), ["Проклятие"])
