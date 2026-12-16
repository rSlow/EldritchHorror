"""Тесты разметки карт Мифа «Таинственные руины» (sr) и механик блока 22.

Карты Мифа sr (`data/effects/sr.json`): 3084–3103 (20 карт). Механики
блока: `lose_split` (потеря здоровья/рассудка на выбор), `discard_clues`
(сколько угодно улик), фильтр `magical` + «сбросить ровно N» + `store_as`
в `count`/`discard_items`, `count.multiply`, `discard_reserve.max_cost`,
`shuffle_encounter_deck`, `gain_item.store_as`, пассивки
`artifact_to_weapon` и `acquire_successes` (pre-flight опция),
`start_combat.all_in_location`, `flip_all_spells` (единицы на бросках),
tриггеры `on_gate_close`/`on_encounter_resolved`/`on_state_check`,
авто-жетоны Древних слухов (`data.sides[0].elder_tokens`).
"""

from __future__ import annotations

import io
import json
import random

from apps.game.engine import (
    actions,
    effect_hooks,
    effects,
    encounters,
    mythos,
    ongoing,
    options,
    reactions,
)
from apps.game.engine.state_models import PendingIntent
from apps.game.engine.triggers import EffectTrigger
from apps.game.models import Card, Player
from apps.game.tests.test_mythos import MythosTestBase
from apps.users.models import User


class SrMythosBase(MythosTestBase):
    """База тестов разметки Мифа «Таинственные руины» (sr).

    Наследует `MythosTestBase` (сыщик в Аркхэме, мир из 4 локаций, колода
    состояний) и добавляет хелперы: разметка sr.json, карты Мифа/слухи,
    колоды предметов/контактов, состояния, снятие pending.
    """

    _seq = 0

    def setUp(self):
        super().setUp()
        self.game.lead_investigator = self.player
        self.game.save(update_fields=["lead_investigator", "state"])
        st = self.state()
        for key, value in (
            ("mythos_deck", []), ("mythos_index", 0),
            ("rumors", []), ("processes", []),
            ("pending_choices", []),
            ("asset_deck", {"cards": [], "discard": []}),
            ("asset_reserve", []),
            ("artifact_deck", {"cards": [], "discard": []}),
            ("spell_deck", {"cards": [], "discard": []}),
            ("unique_deck", {"cards": [], "discard": []}),
            ("encounter_decks", {}),
            ("expedition", None), ("ruins", None),
        ):
            st.setdefault(key, value)
        self.game.save(update_fields=["state"])

    def _rng(self, value: int) -> random.Random:
        """Детерминированный rng: `randint` всегда возвращает value."""
        rng = random.Random()
        rng.randint = lambda a, b: value
        return rng

    def _uniq_ext(self) -> int:
        """Уникальный external_id для карт-дублей в одном тесте."""
        type(self)._seq += 1
        return 300000 + type(self)._seq

    def _apply(self, steps, *, player_id=None, **ctx):
        """Применить шаги DSL (короткий хелпер для тестов механик)."""
        return effects.apply_steps(
            self.game, steps,
            {"player_id": player_id or self.player.id, **ctx})

    def _load_effect(self, ext_id: int) -> dict:
        """Разметка карты «Таинственных руин» из data/effects/sr.json."""
        data = json.load(io.open("data/effects/sr.json", encoding="utf-8"))
        return data[str(ext_id)]

    def _inv_of(self, player_id: int) -> dict:
        return self.state()["investigators"][str(player_id)]

    def _set_inv(self, player_id: int, **fields) -> None:
        inv = self._inv_of(player_id)
        inv.update(fields)
        self.game.save(update_fields=["state"])

    def _add_investigator(self, location: str = "arkham") -> Player:
        type(self)._seq += 1
        user = User.objects.create_user(
            email=f"sr{type(self)._seq}@test.ru", password="x")
        player = Player.objects.create(
            game=self.game, user=user, seat_order=type(self)._seq)
        self.state()["investigators"][str(player.id)] = self._inv(location)
        self.game.save(update_fields=["state"])
        return player

    def _card(self, ext_id: int, name: str, card_type: str,
              subtype: str = "", *, data: dict | None = None,
              effect: dict | None = None, cost: int | None = None) -> Card:
        return Card.objects.create(
            external_id=ext_id, name=name, card_type=card_type,
            subtype=subtype, cost=cost,
            data=data if data is not None else {"meta": {}},
            effect=effect or {})

    def _item_card(self, ext_id: int, name: str, card_type: str,
                   subtype: str = "", cost: int | None = None) -> Card:
        return self._card(ext_id, name, card_type, subtype, cost=cost)

    def _give_item(self, player_id: int, bucket: str, card: Card,
                   subtype: str = "", *, side: int = 0) -> None:
        inv = self._inv_of(player_id)
        inv["inventory"].setdefault(bucket, []).append(
            {"card_id": card.id, "name": card.name, "side": side,
             "subtype": subtype})
        self.game.save(update_fields=["state"])

    def _set_deck(self, attr: str, cards: list[Card]) -> None:
        self.state()[attr] = {
            "cards": [card.id for card in cards], "discard": []}
        self.game.save(update_fields=["state"])

    def _condition_card(self, ext_id: int, name: str, code: str,
                        subtype: str = "") -> Card:
        """Состояние в БД + в колоде состояний (для `gain_condition`)."""
        card = self._card(
            ext_id, name, "Состояние", subtype,
            data={"meta": {"code": code}})
        deck = self.state().setdefault(
            "condition_deck", {"cards": [], "discard": []})
        deck.setdefault("cards", []).append(card.id)
        deck.setdefault("discard", [])
        self.game.save(update_fields=["state"])
        return card

    def _mythos_card(self, ext_id: int, name: str, *,
                     kind: str = "Событие", symbols=None) -> Card:
        card = Card.objects.create(
            external_id=self._uniq_ext(), name=name, card_type="Карта Мифа",
            data={"meta": {"Признак": kind},
                  "sides": [{"body_text": "текст"}],
                  "symbols": list(symbols or [])},
            effect=self._load_effect(ext_id))
        self.state()["mythos_deck"].append({"card_id": card.id,
                                             "name": name})
        self.game.save(update_fields=["state"])
        return card

    def _apply_mythos(self, ext_id: int, name: str, *,
                      kind: str = "Событие", rng=None):
        """Кладёт карту в колоду Мифа и разыгрывает её (`resolve_mythos`)."""
        self._mythos_card(ext_id, name, kind=kind)
        return mythos.resolve_mythos(
            self.game, rng=rng or random.Random(1))

    def _register_rumor(self, ext_id: int, name: str, *,
                        body_text: str = "текст", elder_tokens: int = 0,
                        rng=None):
        """Регистрирует слух (`ongoing.register_ongoing`): жетоны Древних,
        `on_enter`, проверки `on_state_check`."""
        card = Card.objects.create(
            external_id=self._uniq_ext(), name=name, card_type="Карта Мифа",
            data={"meta": {"Признак": "Процесс — слух"},
                  "sides": [{"body_text": body_text,
                             "elder_tokens": elder_tokens}]},
            effect=self._load_effect(ext_id))
        entry = ongoing.register_ongoing(
            self.game, card, "Процесс — слух",
            rng=rng or random.Random(1))
        return card, entry

    def _pending(self):
        return reactions.get_pending(self.game)

    def _resolve(self, *, apply: bool = True, choice=None, rng=None):
        pending = self._pending()
        self.assertIsNotNone(pending, "нет ожидающего выбора")
        return reactions.resolve(
            self.game, pending.player_id, pending.id, apply,
            rng=rng or random.Random(1), choice=choice)

    @staticmethod
    def _ops(log_entries) -> list[str]:
        """Собрать op-имена логов применения (рекурсивно по ветвям)."""
        out: list[str] = []
        for entry in log_entries or []:
            if isinstance(entry, dict):
                op = entry.get("op")
                if op:
                    out.append(str(op))
                for attr in ("branch", "back_log", "log", "results"):
                    sub = entry.get(attr)
                    if isinstance(sub, list):
                        out.extend(SrMythosBase._ops(sub))
                continue
            op = getattr(entry, "op", None)
            if op:
                out.append(str(op))
            for attr in ("branch", "back_log", "log", "results"):
                sub = getattr(entry, attr, None)
                if isinstance(sub, list):
                    out.extend(SrMythosBase._ops(sub))
        return out

class SrMythosOpsTests(SrMythosBase):
    """Юнит-тесты новых механик блока 22 (операции и расширения)."""

    def _apply(self, steps, *, player_id=None, **ctx):
        return effects.apply_steps(
            self.game, steps,
            {"player_id": player_id or self.player.id, **ctx})

    def test_lose_split_pending_and_chain(self):
        """lose_split: pending kind=loss_split, остаток цепочки отложен."""
        self._set_inv(self.player.id, health=5, sanity=5)
        self._apply([
            {"op": "lose_split", "target": "self", "amount": 3},
            {"op": "modify_doom", "amount": 1},
        ])
        pending = self._pending()
        self.assertEqual(pending.kind, "loss_split")
        self.assertEqual(pending.amount, 3)
        self.assertEqual(self.state()["doom"], 15)
        self._resolve(choice={"health": 2, "sanity": 1})
        inv = self._inv_of(self.player.id)
        self.assertEqual((inv["health"], inv["sanity"]), (3, 4))
        self.assertEqual(self.state()["doom"], 16)

    def test_lose_split_rejects_wrong_sum(self):
        """Сумма здоровья и рассудка должна равняться потере."""
        self._set_inv(self.player.id, health=5, sanity=5)
        self._apply([{"op": "lose_split", "target": "self", "amount": 2}])
        with self.assertRaises(reactions.ReactionError):
            self._resolve(choice={"health": 1, "sanity": 0})

    def test_unpreventable_loss_skips_guard(self):
        """`unpreventable: true` — страж потерь/реакции не вызываются."""
        self._set_inv(self.player.id, health=5)
        calls = []

        def guard(event, amount, pid):
            calls.append((event, amount, pid))
            return True

        self._apply(
            [{"op": "lose", "target": "self", "health": 3,
              "unpreventable": True}], loss_guard=guard)
        self.assertEqual(calls, [])
        self.assertEqual(self._inv_of(self.player.id)["health"], 2)

    def test_discard_clues_any_and_chain(self):
        """discard_clues any=true: выбор 0..N, затем count и остаток."""
        inv = self._inv_of(self.player.id)
        inv["inventory"]["clues"] = [{"location_id": ""}] * 3
        self.game.save(update_fields=["state"])
        self._apply([
            {"op": "discard_clues", "any": True, "target": "self"},
            {"op": "count", "what": "clues_inventory", "target": "self",
             "store_as": "left"},
        ])
        pending = self._pending()
        self.assertEqual(pending.kind, "amount")
        self.assertEqual(pending.options, ["0", "1", "2", "3"])
        res = self._resolve(choice={"amount": 2})
        inv = self._inv_of(self.player.id)
        self.assertEqual(len(inv["inventory"]["clues"]), 1)
        ops = self._ops(res.log)
        self.assertIn("spend", ops)
        self.assertIn("count", ops)

    def test_count_magical_items_and_multiply(self):
        """count what=items magical — заклинания + волшебные вещи."""
        spell = self._item_card(97001, "Луч", "Заклинание", "Ореол")
        mag = self._item_card(97002, "Амулет", "Актив", "Вещь — Волшебная")
        plain = self._item_card(97003, "Фонарь", "Актив", "Вещь")
        self._give_item(self.player.id, "spells", spell, "Ореол")
        self._give_item(self.player.id, "assets", mag, "Вещь — Волшебная")
        self._give_item(self.player.id, "assets", plain, "Вещь")
        log = self._apply([
            {"op": "count", "what": "items", "magical": True,
             "target": "self"},
        ])
        self.assertEqual(log[0].count, 2)

    def test_count_multiply_conditions(self):
        """count what=conditions multiply: «по 2 за каждое соглашение»."""
        pact = self._item_card(97010, "Договор", "Состояние", "Соглашение")
        dark = self._item_card(
            97011, "Тёмная сделка", "Состояние", "Соглашение")
        gift = self._item_card(97012, "Благословение", "Состояние", "Дар")
        for card in (pact, dark, gift):
            self._give_item(
                self.player.id, "conditions", card, card.subtype)
        log = self._apply([
            {"op": "count", "what": "conditions",
             "subtype": "Соглашение", "multiply": 2,
             "target": "self"},
        ])
        self.assertEqual(log[0].count, 4)

    def test_discard_items_count_and_store_artifact(self):
        """discard_items: ровно N карт, store_as считает сброшенные артефакты."""
        artifact = self._item_card(
            97020, "Амулет", "Артефакт", "Вещь — Волшебное")
        spell = self._item_card(97021, "Луч", "Заклинание", "Ореол")
        self._give_item(
            self.player.id, "artifacts", artifact, "Вещь — Волшебное")
        self._give_item(self.player.id, "spells", spell, "Ореол")
        self._apply([
            {"op": "count", "what": "items", "magical": True,
             "half": True, "target": "self", "store_as": "half_n"},
            {"op": "discard_items", "target": "self", "select": True,
             "magical": True, "count": "$ctx.half_n",
             "store_as": "arts", "store_item_type": "artifact"},
            {"op": "modify_doom", "amount": "$ctx.arts"},
        ])
        pending = self._pending()
        self.assertEqual(pending.kind, "items")
        # половина от 2 волшебных предметов (вверх) = 1
        self.assertEqual(pending.required_count, 1)
        self.assertEqual(
            sorted(pending.options),
            sorted([str(artifact.id), str(spell.id)]))
        self._resolve(choice={"card_ids": [artifact.id]})
        inv = self._inv_of(self.player.id)
        self.assertEqual(inv["inventory"].get("artifacts", []), [])
        self.assertEqual(len(inv["inventory"].get("spells", [])), 1)
        self.assertEqual(self.state()["doom"], 16)

    def test_discard_reserve_max_cost(self):
        cheap = self._item_card(97030, "Спички", "Актив", "Вещь", cost=1)
        mid = self._item_card(97031, "Фонарь", "Актив", "Вещь", cost=2)
        expensive = self._item_card(
            97032, "Ружьё", "Актив", "Вещь", cost=3)
        self.state()["asset_reserve"] = [cheap.id, mid.id, expensive.id]
        self.game.save(update_fields=["state"])
        log = self._apply([{"op": "discard_reserve", "max_cost": 2}])
        self.assertEqual(sorted(log[0].card_ids), sorted([cheap.id, mid.id]))
        self.assertEqual(self.state()["asset_reserve"], [expensive.id])
        self.assertEqual(
            self.state()["asset_deck"]["discard"], [cheap.id, mid.id])

    def test_shuffle_encounter_deck(self):
        """shuffle_encounter_deck: тасует колоду; нет/мало карт — skipped."""
        cards = [
            self._item_card(97040 + i, f"Контакт {i}", "Общий контакт")
            for i in range(3)
        ]
        self.state()["encounter_decks"] = {
            "expedition": {"cards": [c.id for c in cards], "discard": []},
        }
        self.game.save(update_fields=["state"])
        log = self._apply([
            {"op": "shuffle_encounter_deck", "deck": "expedition"},
            {"op": "shuffle_encounter_deck", "deck": "ruins"},
        ])
        self.assertTrue(log[0].shuffled)
        self.assertFalse(log[1].shuffled)
        self.assertTrue(log[1].skipped)
        self.assertEqual(
            sorted(self.state()["encounter_decks"]["expedition"]["cards"]),
            sorted(c.id for c in cards))

    def test_gain_item_store_as_and_limited_discard(self):
        """gain_item store_as + discard_items select/count/card_ids (3096)."""
        task1 = self._item_card(
            97050, "Задача 1", "Уникальный актив", "Задача")
        task2 = self._item_card(
            97051, "Задача 2", "Уникальный актив", "Задача")
        self._set_deck("unique_deck", [task1, task2])
        self._apply([
            {"op": "gain_item", "item_type": "unique",
             "subtype": "Задача", "target": "self",
             "store_as": "task1"},
            {"op": "gain_item", "item_type": "unique",
             "subtype": "Задача", "target": "self",
             "store_as": "task2"},
            {"op": "discard_items", "target": "self", "select": True,
             "count": 1, "card_ids": ["$ctx.task1", "$ctx.task2"]},
        ])
        pending = self._pending()
        self.assertEqual(pending.kind, "items")
        self.assertEqual(pending.required_count, 1)
        self.assertEqual(
            sorted(pending.options),
            sorted([str(task1.id), str(task2.id)]))
        self._resolve(choice={"card_ids": [task1.id]})
        uniques = self._inv_of(self.player.id)["inventory"].get(
            "uniques", [])
        self.assertEqual([u["card_id"] for u in uniques], [task2.id])

    def test_artifact_to_weapon_passive(self):
        """Пассивка artifact_to_weapon: можно взять артефакт-оружие."""
        weapon = self._item_card(
            97060, "Кинжал", "Артефакт", "Вещь — Волшебное, Оружие")
        normal = self._item_card(
            97061, "Амулет", "Артефакт", "Вещь — Волшебное")
        self._set_deck("artifact_deck", [weapon, normal])
        passive = self._card(
            97062, "Вне времени", "Карта Мифа",
            data={"meta": {"Признак": "Процесс — слух"},
                  "sides": [{"body_text": "текст"}]},
            effect={"trigger": "passive",
                    "steps": [{"op": "artifact_to_weapon"}]})
        self.state()["processes"].append({
            "card_id": passive.id, "name": passive.name,
            "kind": "Процесс", "location_id": "", "tokens": {}})
        self.game.save(update_fields=["state"])
        self._apply([{"op": "gain_item", "item_type": "artifact",
                      "target": "self"}])
        pending = self._pending()
        self.assertEqual(pending.kind, "optional")
        self._resolve(apply=True)
        names = [
            item["name"] for item in
            self._inv_of(self.player.id)["inventory"].get("artifacts", [])
        ]
        self.assertEqual(names, ["Кинжал"])

    def test_artifact_to_weapon_without_weapon_gains_plain(self):
        """Нет артефакта-оружия — обычный добор без вопроса."""
        normal = self._item_card(
            97063, "Амулет", "Артефакт", "Вещь — Волшебное")
        self._set_deck("artifact_deck", [normal])
        passive = self._card(
            97064, "Вне времени", "Карта Мифа",
            data={"meta": {"Признак": "Процесс — слух"},
                  "sides": [{"body_text": "текст"}]},
            effect={"trigger": "passive",
                    "steps": [{"op": "artifact_to_weapon"}]})
        self.state()["processes"].append({
            "card_id": passive.id, "name": passive.name,
            "kind": "Процесс", "location_id": "", "tokens": {}})
        self.game.save(update_fields=["state"])
        self._apply([{"op": "gain_item", "item_type": "artifact",
                      "target": "self"}])
        self.assertIsNone(self._pending())
        names = [
            item["name"] for item in
            self._inv_of(self.player.id)["inventory"].get("artifacts", [])
        ]
        self.assertEqual(names, ["Амулет"])

    def test_start_combat_all_in_location(self):
        """start_combat all_in_location: бой с каждым монстром локации."""
        self.state()["monsters"] = [
            {"token_id": 1, "name": "Гуль", "location_id": "arkham",
             "toughness": 1},
            {"token_id": 2, "name": "Гуль", "location_id": "arkham",
             "toughness": 1},
            {"token_id": 3, "name": "Гуль", "location_id": "london",
             "toughness": 1},
        ]
        self.game.save(update_fields=["state"])
        log = self._apply([
            {"op": "start_combat", "player_id": self.player.id,
             "all_in_location": True},
        ])
        queue = reactions.get_pending_queue(self.game)
        self.assertEqual([p.kind for p in queue], ["combat", "combat"])
        self.assertEqual(
            {p.monster_token_id for p in queue}, {1, 2})
        self.assertEqual(log[0].pending_ids, [p.id for p in queue])
        self.assertEqual(log[0].token_id, 1)

    def test_flip_all_spells_ones_rng(self):
        """flip_all_spells: переворот, бросок=1 (0 успехов), flip_self пропущен."""
        front = [{"op": "log", "message": "front"}]
        back = [
            {"op": "check_by_successes", "skill": "Знания",
             "branches": [
                 {"min": 0, "max": 6, "steps": [
                     {"op": "lose", "sanity": 2, "target": "self"}]},
             ]},
            {"op": "flip_self"},
        ]
        spell = self._card(
            97070, "Иссушение", "Заклинание", "Ритуал",
            effect={
                "front": {"trigger": "on_play", "steps": front},
                "back": {"trigger": "on_play", "steps": back},
            })
        self._give_item(self.player.id, "spells", spell, "Ритуал")
        self._set_inv(self.player.id, sanity=5)
        log = self._apply([{"op": "flip_all_spells", "target": "self"}])
        inv = self._inv_of(self.player.id)
        self.assertEqual(inv["inventory"]["spells"][0]["side"], 1)
        self.assertEqual(inv["sanity"], 3)
        self.assertEqual(log[0].card_ids, [spell.id])
        self.assertIn("check_by_successes", self._ops(log[0].log))


class SrMythosMarkupTests(SrMythosBase):
    """Тесты разметки карт Мифа «Таинственные руины» (3084–3103)."""

    def test_3084_each_investigator_rolls_and_splits_loss(self):
        self._set_inv(self.player.id, health=5, sanity=5)
        other = self._add_investigator("london")
        self._apply_mythos(3084, "Мы все умрём!", rng=self._rng(3))
        queue = reactions.get_pending_queue(self.game)
        self.assertEqual(
            [p.kind for p in queue], ["loss_split", "loss_split"])
        self.assertEqual([p.amount for p in queue], [3, 3])
        self._resolve(choice={"health": 3, "sanity": 0})
        self._resolve(choice={"health": 0, "sanity": 3})
        self.assertEqual(self._inv_of(self.player.id)["health"], 2)
        self.assertEqual(self._inv_of(other.id)["sanity"], 2)

    def test_3085_joint_clues_or_unpreventable_all_health(self):
        other = self._add_investigator("london")
        inv2 = self._inv_of(other.id)
        inv2["inventory"]["clues"] = [
            {"location_id": ""}, {"location_id": ""}]
        self.game.save(update_fields=["state"])
        self._apply_mythos(3085, "Взор Гатаноа", rng=self._rng(1))
        pending = self._pending()
        self.assertEqual(pending.kind, "optional")
        self.assertTrue(pending.joint)
        self._resolve(apply=True)
        self.assertEqual(
            len(self._inv_of(other.id)["inventory"]["clues"]), 0)
        self.assertEqual(self._inv_of(self.player.id)["health"], 5)
        # улик больше нет — ведущий теряет всё здоровье сразу (без выбора),
        # потерю нельзя предотвратить
        self._apply_mythos(3085, "Взор Гатаноа", rng=self._rng(1))
        self.assertIsNone(self._pending())
        inv = self._inv_of(self.player.id)
        self.assertEqual(inv["health"], 0)
        self.assertTrue(inv["defeated"])

    def test_3086_discards_half_magical_and_doom_per_artifact(self):
        artifact = self._item_card(
            97100, "Амулет", "Артефакт", "Вещь — Волшебное")
        spell = self._item_card(97101, "Луч", "Заклинание", "Ореол")
        plain = self._item_card(97102, "Фонарь", "Актив", "Вещь")
        self._give_item(
            self.player.id, "artifacts", artifact, "Вещь — Волшебное")
        self._give_item(self.player.id, "spells", spell, "Ореол")
        self._give_item(self.player.id, "assets", plain, "Вещь")
        self._apply_mythos(3086, "Разрушительная магия", rng=self._rng(1))
        pending = self._pending()
        self.assertEqual(pending.kind, "items")
        self.assertEqual(pending.required_count, 1)
        self._resolve(choice={"card_ids": [artifact.id]})
        inv = self._inv_of(self.player.id)
        self.assertEqual(inv["inventory"].get("artifacts", []), [])
        self.assertEqual(len(inv["inventory"].get("spells", [])), 1)
        self.assertEqual(len(inv["inventory"].get("assets", [])), 1)
        self.assertEqual(self.state()["doom"], 16)

    def test_3086_single_magical_auto_discard_without_doom(self):
        spell = self._item_card(97103, "Луч", "Заклинание", "Ореол")
        self._give_item(self.player.id, "spells", spell, "Ореол")
        self._apply_mythos(3086, "Разрушительная магия", rng=self._rng(1))
        self.assertIsNone(self._pending())
        inv = self._inv_of(self.player.id)
        self.assertEqual(inv["inventory"].get("spells", []), [])
        self.assertEqual(self.state()["doom"], 15)

    def test_3087_relic_and_shuffle_optional(self):
        relic = self._item_card(
            97110, "Чаша", "Уникальный актив", "Реликвия")
        self._set_deck("unique_deck", [relic])
        contacts = [
            self._item_card(97111 + i, f"Контакт {i}",
                            "Экспедиционный контакт")
            for i in range(3)
        ]
        ruins_cards = [
            self._item_card(97120 + i, f"Руины {i}",
                            "Контакт в таинственных руинах")
            for i in range(3)
        ]
        self.state()["encounter_decks"] = {
            "expedition": {"cards": [c.id for c in contacts],
                           "discard": []},
            "ruins": {"cards": [c.id for c in ruins_cards],
                      "discard": []},
        }
        self.game.save(update_fields=["state"])
        self._apply_mythos(3087, "Чудеса света", rng=self._rng(1))
        uniques = self._inv_of(self.player.id)["inventory"].get(
            "uniques", [])
        self.assertEqual([u["name"] for u in uniques], ["Чаша"])
        self.assertEqual(self._pending().kind, "optional")
        self._resolve(apply=True)
        self.assertEqual(self._pending().kind, "choose_effect")
        res = self._resolve(choice={"variant": 2})
        self.assertEqual(
            self._ops(res.log).count("shuffle_encounter_deck"), 2)

    def test_3088_spawns_and_fights_all_in_location(self):
        gouls = [
            self._item_card(97130 + i, f"Гуль {i}", "Монстр")
            for i in range(3)
        ]
        self._set_deck("monster_deck", gouls)
        self.state()["gates"] = [{"location_id": "arkham",
                                  "symbol": "синий"}]
        self.state()["expedition"] = {"location_id": "amazon"}
        self.state()["ruins"] = {"location_id": "london"}
        self.game.save(update_fields=["state"])
        self._apply_mythos(3088, "Несметная орда", rng=self._rng(1))
        monsters = self.state()["monsters"]
        self.assertEqual(
            sorted(m["location_id"] for m in monsters),
            ["amazon", "arkham", "london"])
        pending = self._pending()
        self.assertEqual(pending.kind, "combat")
        self.assertEqual(pending.player_id, self.player.id)
        in_arkham = next(
            m for m in monsters if m["location_id"] == "arkham")
        self.assertEqual(pending.monster_token_id, in_arkham["token_id"])

    def test_3089_discard_any_clues_then_split_loss(self):
        inv = self._inv_of(self.player.id)
        inv["inventory"]["clues"] = [
            {"location_id": ""}, {"location_id": ""}]
        inv["health"] = 5
        inv["sanity"] = 5
        self.game.save(update_fields=["state"])
        self._apply_mythos(3089, "Ужасная правда", rng=self._rng(1))
        pending = self._pending()
        self.assertEqual(pending.kind, "amount")
        self.assertEqual(pending.options, ["0", "1", "2"])
        self._resolve(choice={"amount": 1})
        pending = self._pending()
        self.assertEqual(pending.kind, "loss_split")
        self.assertEqual(pending.amount, 1)
        self._resolve(choice={"health": 0, "sanity": 1})
        inv = self._inv_of(self.player.id)
        self.assertEqual(len(inv["inventory"]["clues"]), 1)
        self.assertEqual(inv["sanity"], 4)

    def test_3090_pact_or_doom(self):
        self._condition_card(97140, "Договор", "pact", "Соглашение")
        self._apply_mythos(3090, "Во зло или во благо", rng=self._rng(1))
        self.assertEqual(self._pending().kind, "optional")
        self._resolve(apply=False)
        self.assertEqual(self.state()["doom"], 16)
        self._apply_mythos(3090, "Во зло или во благо", rng=self._rng(1))
        self._resolve(apply=True)
        conds = self._inv_of(self.player.id)["inventory"].get(
            "conditions", [])
        self.assertEqual([c["name"] for c in conds], ["Договор"])
        self.assertEqual(conds[0]["code"], "pact")

    def test_3091_pact_advances_mystery(self):
        self._condition_card(97150, "Договор", "pact", "Соглашение")
        self._apply_mythos(3091, "Цена успеха", rng=self._rng(1))
        res = self._resolve(apply=True)
        conds = self._inv_of(self.player.id)["inventory"].get(
            "conditions", [])
        self.assertEqual([c["name"] for c in conds], ["Договор"])
        self.assertIn("advance_mystery", self._ops(res.log))

    def test_3092_flip_all_spells_markup(self):
        spell = self._card(
            97155, "Иссушение", "Заклинание", "Ритуал",
            effect={
                "front": {"trigger": "on_play", "steps": [
                    {"op": "log", "message": "front"}]},
                "back": {"trigger": "on_play", "steps": [
                    {"op": "check_by_successes", "skill": "Знания",
                     "branches": [
                         {"min": 0, "max": 6, "steps": [
                             {"op": "lose", "sanity": 2,
                              "target": "self"}]},
                     ]},
                    {"op": "flip_self"},
                ]},
            })
        self._give_item(self.player.id, "spells", spell, "Ритуал")
        self._set_inv(self.player.id, sanity=5)
        self._apply_mythos(3092, "Необузданная магия", rng=self._rng(1))
        inv = self._inv_of(self.player.id)
        self.assertEqual(inv["inventory"]["spells"][0]["side"], 1)
        self.assertEqual(inv["sanity"], 3)

    def test_3093_process_ends_without_rumors(self):
        card = self._card(
            3093, "Начало конца", "Карта Мифа",
            data={"meta": {"Признак": "Процесс"},
                  "sides": [{"body_text": "текст"}]},
            effect=self._load_effect(3093))
        self._set_inv(self.player.id, sanity=5)
        ongoing.register_ongoing(
            self.game, card, "Процесс", rng=self._rng(1))
        self.assertEqual(self._inv_of(self.player.id)["sanity"], 3)
        self.assertEqual(self.state()["processes"], [])

    def test_3093_reckoning_discards_rumor_elder_token(self):
        rumor = Card.objects.create(
            external_id=self._uniq_ext(), name="Слух", card_type="Карта Мифа",
            data={"meta": {"Признак": "Процесс — слух"},
                  "sides": [{"body_text": "текст",
                             "elder_tokens": 1}]})
        ongoing.register_ongoing(
            self.game, rumor, "Процесс — слух", rng=self._rng(1))
        process = self._card(
            3093, "Начало конца", "Карта Мифа",
            data={"meta": {"Признак": "Процесс"},
                  "sides": [{"body_text": "текст"}]},
            effect=self._load_effect(3093))
        ongoing.register_ongoing(
            self.game, process, "Процесс", rng=self._rng(1))
        self.assertEqual(len(self.state()["processes"]), 1)
        self._set_inv(self.player.id, sanity=5)
        effect_hooks.apply_ongoing_trigger(
            self.game, EffectTrigger.ON_RECKONING,
            ctx=effects.EffectContext(rng=self._rng(1)), card_id=process.id)
        st = self.state()
        self.assertEqual(st["rumors"][0]["tokens"]["elder"], 0)
        self.assertEqual(st["processes"], [])
        self.assertEqual(self._inv_of(self.player.id)["sanity"], 3)

    def test_3094_expedition_and_ruins_losses(self):
        self._set_inv(self.player.id, location_id="rk-1",
                      health=5, sanity=5)
        other = self._add_investigator("rk-2")
        third = self._add_investigator("nowhere")
        self.state()["expedition"] = {"location_id": "rk-1"}
        self.state()["ruins"] = {"location_id": "rk-2"}
        self.game.save(update_fields=["state"])
        self._apply_mythos(3094, "Таинственная энергия", rng=self._rng(1))
        self.assertEqual(self._inv_of(self.player.id)["health"], 4)
        self.assertEqual(self._inv_of(self.player.id)["sanity"], 4)
        self.assertEqual(self._inv_of(other.id)["health"], 4)
        self.assertEqual(self._inv_of(third.id)["health"], 5)

    def test_3095_acquire_option_and_reserve_filter(self):
        self._condition_card(97160, "Договор", "pact", "Соглашение")
        asset = self._item_card(97161, "Ружьё", "Актив", "Вещь", cost=3)
        self.state()["asset_reserve"] = [asset.id]
        self.state()["asset_deck"] = {"cards": [], "discard": []}
        self.game.save(update_fields=["state"])
        process = self._mythos_card(
            3095, "Коррумпированный бизнес", kind="Процесс")
        ongoing.register_ongoing(
            self.game, process, "Процесс", rng=self._rng(1))
        # on_enter: сброшены только активы стоимостью <= 2 — Ружьё осталось
        self.assertEqual(self.state()["asset_reserve"], [asset.id])
        intent = PendingIntent(
            kind="action", actor_id=self.player.id, action="acquire",
            payload={})
        opt_id = f"passive:ongoing:{process.id}:acquire_successes"
        opts = options.collect_options(self.game, self.player.id, intent)
        self.assertIn(opt_id, [o.id for o in opts])
        # без опции 2 успеха (2 кубика по 6) меньше цены 3
        with self.assertRaises(actions.ActionError):
            actions.do_acquire(
                self.game, self.player.id, buy_card_ids=[asset.id],
                rng=self._rng(6))
        actions.do_acquire(
            self.game, self.player.id, buy_card_ids=[asset.id],
            use_options=[opt_id], rng=self._rng(6))
        inv = self._inv_of(self.player.id)
        self.assertIn(
            asset.id, [a["card_id"] for a in inv["inventory"]["assets"]])
        codes = [c.get("code") for c in inv["inventory"].get(
            "conditions", [])]
        self.assertIn("pact", codes)

    def test_3095_reckoning_sanity_per_agreement(self):
        pact1 = self._item_card(97170, "Договор", "Состояние", "Соглашение")
        pact2 = self._item_card(
            97171, "Тёмная сделка", "Состояние", "Соглашение")
        gift = self._item_card(97172, "Благословение", "Состояние", "Дар")
        for card in (pact1, pact2, gift):
            self._give_item(
                self.player.id, "conditions", card, card.subtype)
        self._set_inv(self.player.id, sanity=5, health=5)
        process = self._mythos_card(
            3095, "Коррумпированный бизнес", kind="Процесс")
        self.state()["processes"].append({
            "card_id": process.id, "name": process.name,
            "kind": "Процесс", "location_id": "", "tokens": {}})
        self.game.save(update_fields=["state"])
        effect_hooks.apply_ongoing_trigger(
            self.game, EffectTrigger.ON_RECKONING,
            ctx=effects.EffectContext(rng=self._rng(1)),
            card_id=process.id)
        self.assertEqual(self._inv_of(self.player.id)["sanity"], 1)
        self.assertEqual(self.state()["processes"], [])

    def test_3096_on_enter_losses(self):
        process = self._mythos_card(
            3096, "Всё против вас", kind="Процесс")
        inv = self._inv_of(self.player.id)
        inv["inventory"]["focus"] = [{"location_id": ""}]
        inv["inventory"]["clues"] = [{"location_id": ""}]
        inv["health"] = 5
        inv["sanity"] = 5
        self.game.save(update_fields=["state"])
        ongoing.register_ongoing(
            self.game, process, "Процесс", rng=self._rng(1))
        # 1) собранность — отказ: -2 здоровья
        self.assertEqual(self._pending().kind, "optional")
        self._resolve(apply=False)
        # 2) улика — согласие: потрачена, рассудок цел
        self.assertEqual(self._pending().kind, "optional")
        self._resolve(apply=True)
        inv = self._inv_of(self.player.id)
        self.assertEqual(inv["health"], 3)
        self.assertEqual(inv["sanity"], 5)
        self.assertEqual(len(inv["inventory"]["clues"]), 0)

    def test_3096_reckoning_takes_two_tasks_and_discards_one(self):
        task1 = self._item_card(
            97180, "Задача 1", "Уникальный актив", "Задача")
        task2 = self._item_card(
            97181, "Задача 2", "Уникальный актив", "Задача")
        self._set_deck("unique_deck", [task1, task2])
        inv = self._inv_of(self.player.id)
        inv["inventory"]["focus"] = [{"location_id": ""}]
        inv["inventory"]["clues"] = [{"location_id": ""}]
        self.game.save(update_fields=["state"])
        process = self._mythos_card(
            3096, "Всё против вас", kind="Процесс")
        self.state()["processes"].append({
            "card_id": process.id, "name": process.name,
            "kind": "Процесс", "location_id": "", "tokens": {}})
        self.game.save(update_fields=["state"])
        effect_hooks.apply_ongoing_trigger(
            self.game, EffectTrigger.ON_RECKONING,
            ctx=effects.EffectContext(rng=self._rng(1)),
            card_id=process.id)
        self.assertEqual(self._pending().kind, "optional")
        self._resolve(apply=True)
        pending = self._pending()
        self.assertEqual(pending.kind, "items")
        self.assertEqual(pending.required_count, 1)
        self._resolve(choice={"card_ids": [task1.id]})
        inv = self._inv_of(self.player.id)
        uniques = inv["inventory"].get("uniques", [])
        self.assertEqual([u["card_id"] for u in uniques], [task2.id])
        self.assertEqual(len(inv["inventory"]["clues"]), 0)
        self.assertEqual(len(inv["inventory"]["focus"]), 0)
        self.assertEqual(self.state()["processes"], [])

    def test_3097_clue_for_gift_condition(self):
        self._condition_card(97190, "Благословение", "blessing", "Дар")
        inv = self._inv_of(self.player.id)
        inv["inventory"]["clues"] = [{"location_id": ""}]
        self.game.save(update_fields=["state"])
        self._apply_mythos(3097, "Путь праведности", rng=self._rng(1))
        self.assertEqual(self._pending().kind, "optional")
        self._resolve(apply=True)
        inv = self._inv_of(self.player.id)
        self.assertEqual(len(inv["inventory"]["clues"]), 0)
        names = [c["name"] for c in inv["inventory"].get("conditions", [])]
        self.assertEqual(names, ["Благословение"])

    def test_3098_variants_focus_clue_halo(self):
        halo = self._item_card(97200, "Око разума", "Заклинание", "Ореол")
        self._set_deck("spell_deck", [halo])
        inv = self._inv_of(self.player.id)
        inv["inventory"]["clues"] = [{"location_id": ""}]
        self.game.save(update_fields=["state"])
        self._apply_mythos(3098, "Проблеск надежды", rng=self._rng(1))
        self.assertEqual(self._pending().kind, "optional")
        self._resolve(apply=True)
        self.assertEqual(self._pending().kind, "choose_effect")
        self._resolve(choice={"variant": 2})
        inv = self._inv_of(self.player.id)
        self.assertEqual(len(inv["inventory"]["clues"]), 0)
        self.assertEqual(
            [s["name"] for s in inv["inventory"].get("spells", [])],
            ["Око разума"])

    def test_3099_encounter_resolved_clue_and_defeat(self):
        card, entry = self._register_rumor(
            3099, "Дальние закоулки планеты", elder_tokens=4)
        inv = self._inv_of(self.player.id)
        inv["inventory"]["clues"] = [{"location_id": ""}]
        enc = self._item_card(
            97210, "Экспедиционный контакт", "Экспедиционный контакт")
        self.state()["encounter_decks"] = {
            "expedition": {"cards": [enc.id], "discard": []}}
        self.game.save(update_fields=["state"])
        encounters.resolve_encounter(
            self.game, self.player.id, "expedition", force=True,
            rng=self._rng(1))
        self.assertEqual(self._pending().kind, "optional")
        self._resolve(apply=True)
        self.assertEqual(self.state()["rumors"], [])
        # потеря всех жетонов Древних — поражение
        card2, entry2 = self._register_rumor(
            3099, "Дальние закоулки планеты 2", elder_tokens=1)
        self._apply([{
            "op": "discard_card_token", "kind": "elder", "count": 1,
            "card_id": entry2.card_id,
        }])
        self.assertEqual(self.state().get("outcome"), "defeat")

    def test_3100_location_21_encounter(self):
        card, entry = self._register_rumor(
            3100, "Тщательно оберегаемые секреты",
            body_text=(
                "Если сыщик должен разыграть поисковый контакт, вместо "
                "этого Монстр нападает из засады! В качестве контакта "
                "сыщик в локации 21 может исследовать подземную "
                "библиотеку ([Внимание] − 1)."))
        self.assertEqual(entry.location_id, "space-21")
        self._set_inv(self.player.id, location_id="space-21")
        avail = [
            option.kind for option in
            encounters.available_encounters(self.game, self.player.id)
        ]
        kind = encounters.rumor_kind(card.id)
        self.assertIn(kind, avail)
        encounters.resolve_rumor_encounter(
            self.game, self.player.id, kind, rng=self._rng(6))
        self.assertEqual(self.state()["rumors"], [])

    def test_3100_search_ambush_passive(self):
        self._register_rumor(3100, "Тщательно оберегаемые секреты")
        self.assertTrue(
            effect_hooks.ongoing_has_passive_op(self.game, "search_ambush"))
        goul = self._item_card(97220, "Гуль", "Монстр")
        self._set_deck("monster_deck", [goul])
        res = encounters.resolve_encounter(
            self.game, self.player.id, "search", force=True,
            rng=self._rng(1))
        self.assertTrue(res.ambushed)
        self.assertEqual(self._pending().kind, "combat")

    def test_3101_areas_encounter_and_reckoning(self):
        card, entry = self._register_rumor(
            3101, "Старинные реликвии", elder_tokens=3)
        kind = encounters.rumor_kind(card.id)
        self.state()["expedition"] = {"location_id": "amazon"}
        self.state()["ruins"] = {"location_id": "london"}
        self.game.save(update_fields=["state"])
        self._set_inv(self.player.id, location_id="amazon")
        avail = [
            option.kind for option in
            encounters.available_encounters(self.game, self.player.id)
        ]
        self.assertIn(kind, avail)
        self._set_inv(self.player.id, location_id="arkham")
        avail_arkham = [
            option.kind for option in
            encounters.available_encounters(self.game, self.player.id)
        ]
        self.assertNotIn(kind, avail_arkham)
        # контакт слуха: успех проверки Внимания прекращает слух
        self._set_inv(self.player.id, location_id="amazon")
        encounters.resolve_rumor_encounter(
            self.game, self.player.id, kind, rng=self._rng(6))
        self.assertEqual(self.state()["rumors"], [])

    def test_3101_reckoning_empty_tokens_doom(self):
        self._register_rumor(3101, "Старинная реликвия", elder_tokens=1)
        self._add_investigator("london")
        effect_hooks.apply_ongoing_trigger(
            self.game, EffectTrigger.ON_RECKONING,
            ctx=effects.EffectContext(
                rng=self._rng(1), player_id=self.player.id))
        st = self.state()
        self.assertEqual(st["rumors"], [])
        self.assertEqual(st["doom"], 15 + 2 + 1)

    def test_3101_reckoning_joint_clue_prevents_shuffle(self):
        card, entry = self._register_rumor(
            3101, "Старинная реликвия", elder_tokens=2)
        inv = self._inv_of(self.player.id)
        inv["inventory"]["clues"] = [{"location_id": ""}]
        self.game.save(update_fields=["state"])
        effect_hooks.apply_ongoing_trigger(
            self.game, EffectTrigger.ON_RECKONING,
            ctx=effects.EffectContext(
                rng=self._rng(1), player_id=self.player.id))
        self.assertEqual(self._pending().kind, "optional")
        res = self._resolve(apply=True)
        ops = self._ops(res.log)
        self.assertNotIn("shuffle_encounter_deck", ops)
        st = self.state()
        self.assertEqual(st["rumors"][0]["tokens"]["elder"], 1)
        self.assertEqual(len(self._inv_of(self.player.id)["inventory"]["clues"]), 0)

    def test_3102_gate_close_and_defeat(self):
        self.state()["world"]["london"]["name"] = "Лондон"
        self.game.save(update_fields=["state"])
        card, entry = self._register_rumor(
            3102, "Око бури",
            body_text="В качестве контакта сыщик в Лондоне может ...",
            elder_tokens=4)
        self.assertEqual(entry.location_id, "london")
        self.assertEqual(entry.tokens.elder, 4)
        self.state()["gates"] = [{"location_id": "london",
                                  "symbol": "синий"}]
        self.game.save(update_fields=["state"])
        self._set_inv(self.player.id, location_id="london")
        inv = self._inv_of(self.player.id)
        inv["inventory"]["clues"] = [{"location_id": ""}]
        self.game.save(update_fields=["state"])
        self._apply([{"op": "close_gate", "location": "london"}],
                    location="london")
        self.assertEqual(self._pending().kind, "optional")
        self._resolve(apply=True)
        tokens = self.state()["rumors"][0]["tokens"]["elder"]
        self.assertEqual(tokens, 5)
        # потеря всех жетонов Древних — поражение
        self._apply([{
            "op": "discard_card_token", "kind": "elder", "count": 5,
            "card_id": card.id,
        }])
        self.assertEqual(self.state().get("outcome"), "defeat")

    def test_3103_enter_spawns_epic_and_defeat_ends_rumor(self):
        self._card(3925, "Гатаноа", "Эпический монстр", "",
                   data={"meta": {"Стойкость": "3"}})
        card, entry = self._register_rumor(
            3103, "Вне времени", elder_tokens=4)
        monsters = self.state()["monsters"]
        self.assertEqual(len(monsters), 1)
        self.assertEqual(monsters[0]["name"], "Гатаноа")
        self.assertEqual(monsters[0]["location_id"], "space-2")
        self.assertTrue(monsters[0]["epic"])
        effect_hooks.apply_ongoing_trigger(
            self.game, EffectTrigger.ON_DEFEAT,
            ctx=effects.EffectContext(
                rng=self._rng(1), monster_card_external_id=3925))
        self.assertEqual(self.state()["rumors"], [])

    def test_3103_empty_tokens_lose_all_health(self):
        self._card(3925, "Гатаноа", "Эпический монстр", "",
                   data={"meta": {"Стойкость": "3"}})
        card, entry = self._register_rumor(
            3103, "Вне времени", elder_tokens=1)
        self._set_inv(self.player.id, health=5, sanity=5)
        self._apply([{
            "op": "discard_card_token", "kind": "elder", "count": 1,
            "card_id": card.id,
        }])
        inv = self._inv_of(self.player.id)
        self.assertEqual(inv["health"], 0)
        self.assertTrue(inv["defeated"])
        self.assertEqual(self.state()["rumors"], [])

    def test_3103_artifact_to_weapon_passive_markup(self):
        self._card(3925, "Гатаноа", "Эпический монстр", "",
                   data={"meta": {"Стойкость": "3"}})
        weapon = self._item_card(
            97230, "Кинжал", "Артефакт", "Вещь — Волшебное, Оружие")
        normal = self._item_card(
            97231, "Амулет", "Артефакт", "Вещь — Волшебное")
        self._set_deck("artifact_deck", [weapon, normal])
        card, entry = self._register_rumor(
            3103, "Вне времени", elder_tokens=4)
        self._apply([{"op": "gain_item", "item_type": "artifact",
                      "target": "self"}])
        self.assertEqual(self._pending().kind, "optional")
        self._resolve(apply=True)
        names = [
            item["name"] for item in
            self._inv_of(self.player.id)["inventory"].get("artifacts", [])
        ]
        self.assertEqual(names, ["Кинжал"])
