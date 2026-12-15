"""Тесты механик Мира грёз: 4528, 4535, 955 и новые DSL-операции.

- choose_effect — выбор одного эффекта из вариантов (pending);
- choose_gate — выбор открытых врат на поле (pending, фильтр по знаку);
- бонусы имущества вне боя (суммируются) и в бою (один наибольший);
- reroll_dice — переброс по выбору игрока после броска (строгий optional);
- on_activate — активная способность имущества «раз в раунд»;
- reveal_other_condition — пассивка 955 «Видения».
"""

from __future__ import annotations

import io
import json

from django.test import SimpleTestCase

from apps.game import services
from apps.game.engine import actions, checks, effects, phases, reactions
from apps.game.models import Card, Game
from apps.game.tests.test_effects import EffectsTestBase
from apps.game.tests.test_tokens import TokenAbilitiesTestBase


class SeqRng:
    """rng, выдающий значения из заданной последовательности."""

    def __init__(self, values):
        self.values = list(values)

    def randint(self, a, b):
        if not self.values:
            raise AssertionError("Последовательность rng исчерпана")
        return self.values.pop(0)


def _dl_markup(ext_id: str) -> dict:
    """Разметка карты Мира грёз из data/effects/dl.json."""
    data = json.load(io.open("data/effects/dl.json", encoding="utf-8"))
    return data[str(ext_id)]


def _add_card(base, idx: int, ext_id: int, name: str, effect: dict, *,
              side: int = 0, bucket: str = "assets"):
    """Кладёт карту в инвентарь сыщика idx. Возвращает Card."""
    card = Card.objects.create(
        external_id=ext_id, name=name, card_type="Актив", effect=effect)
    base.inv(idx)["inventory"][bucket].append(
        {"card_id": card.id, "name": name, "side": side})
    base.game.save(update_fields=["state"])
    return card


class ChooseEffectTests(EffectsTestBase):
    """op=choose_effect: «разыграйте 1 эффект на свой выбор»."""

    def _effect(self):
        return {"steps": [{
            "op": "choose_effect",
            "prompt": "Разыграйте 1 эффект на свой выбор",
            "variants": [
                {"label": "Взять улику",
                 "steps": [{"op": "gain", "target": "self", "clues": 1}]},
                {"label": "Потерять рассудок",
                 "steps": [{"op": "lose", "target": "self", "sanity": 1}]},
            ],
        }]}

    def test_pending_and_branch_by_choice(self):
        res = effects.apply_effect(
            self.game, self._effect(), {"player_id": 1})
        log = res["log"][0]
        self.assertTrue(log.pending)
        self.assertEqual(log.choices, ["Взять улику", "Потерять рассудок"])
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "choose_effect")
        self.assertEqual(pending.options, ["0", "1"])
        # До ответа ничего не применено
        self.assertEqual(self.inv(1)["sanity"], 3)
        out = reactions.resolve(
            self.game, 1, pending.id, apply=True, choice={"variant": 1})
        self.assertTrue(out.applied)
        # Выбрана ветка «Потерять рассудок», улики не тронуты
        self.assertEqual(self.inv(1)["sanity"], 2)
        self.assertEqual(len(self.inv(1)["inventory"]["clues"]), 2)
        self.assertIsNone(reactions.get_pending(self.game))

    def test_single_variant_applied_immediately(self):
        eff = {"steps": [{
            "op": "choose_effect",
            "variants": [
                {"label": "Взять улику",
                 "steps": [{"op": "gain", "target": "self", "clues": 1}]},
            ],
        }]}
        res = effects.apply_effect(self.game, eff, {"player_id": 1})
        log = res["log"][0]
        self.assertFalse(log.pending)
        self.assertEqual(log.chosen, "0")
        self.assertEqual(len(self.inv(1)["inventory"]["clues"]), 3)
        self.assertIsNone(reactions.get_pending(self.game))

    def test_no_variants_skipped(self):
        eff = {"steps": [{"op": "choose_effect", "variants": []}]}
        res = effects.apply_effect(self.game, eff, {"player_id": 1})
        self.assertEqual(res["log"][0].skipped, "нет вариантов")


class ChooseGateTests(TokenAbilitiesTestBase):
    """op=choose_gate: выбор открытых врат на поле."""

    def _set_gates(self, gates):
        self.game.state["gates"] = list(gates)
        self.game.save(update_fields=["state"])

    def _effect(self, symbol=None, **extra):
        step = {
            "op": "choose_gate",
            "prompt": "Какие врата сбросить?",
            "steps": [{"op": "discard_gates",
                       "location": "$choice.location"}],
        }
        if symbol is not None:
            step["symbol"] = symbol
        step.update(extra)
        return {"steps": [step]}

    def test_several_gates_pending_and_discard(self):
        self._set_gates([
            {"location_id": "arkham", "symbol": "синий"},
            {"location_id": "london", "symbol": "красный"},
        ])
        pid = self.players[0].id
        res = effects.apply_effect(
            self.game, self._effect(), {"player_id": pid})
        log = res["log"][0]
        self.assertTrue(log.pending)
        self.assertEqual(log.options, ["arkham", "london"])
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "gate")
        out = reactions.resolve(
            self.game, pid, pending.id, apply=True,
            choice={"location": "london"})
        self.assertTrue(out.applied)
        self.assertEqual(
            [g["location_id"] for g in self.game.state["gates"]],
            ["arkham"])

    def test_single_gate_applied_immediately(self):
        self._set_gates([{"location_id": "arkham", "symbol": "синий"}])
        res = effects.apply_effect(self.game, self._effect(), {"player_id": 1})
        log = res["log"][0]
        self.assertFalse(log.pending)
        self.assertEqual(log.chosen, "arkham")
        self.assertEqual(self.game.state["gates"], [])
        self.assertIsNone(reactions.get_pending(self.game))

    def test_symbol_filter(self):
        self._set_gates([
            {"location_id": "arkham", "symbol": "синий"},
            {"location_id": "london", "symbol": "красный"},
        ])
        res = effects.apply_effect(
            self.game, self._effect(symbol="красный"), {"player_id": 1})
        # Один подходящий вариант — применяется сразу
        self.assertFalse(res["log"][0].pending)
        self.assertEqual(
            [g["location_id"] for g in self.game.state["gates"]],
            ["arkham"])

    def test_no_gates_skipped(self):
        self._set_gates([])
        res = effects.apply_effect(self.game, self._effect(), {"player_id": 1})
        self.assertEqual(res["log"][0].skipped, "нет врат")


class InventoryBonusTests(TokenAbilitiesTestBase):
    """Бонусы имущества: вне боя сумма, в бою один наибольший."""

    def test_4535_bonus_outside_combat(self):
        _add_card(self, 0, 4535, "Рэндольф Картер", _dl_markup("4535"))
        # Знания 2 + 2 (карта) = 4 кубика; rng 6 — без промахов и вопроса
        out = checks.perform_check(
            self.game, self.players[0].id, "Знания", rng=SeqRng([6, 6, 6, 6]))
        self.assertIsNone(out.pending)
        self.assertEqual(out.check.dice_count, 4)
        self.assertEqual(len(out.check.rolls), 4)

    def test_4535_bonus_not_for_other_skill(self):
        _add_card(self, 0, 4535, "Рэндольф Картер", _dl_markup("4535"))
        out = checks.perform_check(
            self.game, self.players[0].id, "Внимание",
            rng=SeqRng([6, 6]))
        self.assertEqual(out.check.dice_count, 2)

    def test_bonuses_of_several_cards_sum(self):
        for i in range(2):
            _add_card(self, 0, 4600 + i, f"Вещь {i}", {
                "trigger": "on_check",
                "steps": [{"op": "bonus_dice", "amount": 1,
                           "skill": "Знания"}],
            })
        out = checks.perform_check(
            self.game, self.players[0].id, "Знания",
            rng=SeqRng([6, 6, 6, 6]))
        self.assertEqual(out.check.dice_count, 4)

    def test_combat_scope_ignored_outside_combat(self):
        _add_card(self, 0, 4610, "Боевая вещь", {
            "trigger": "on_check",
            "steps": [{"op": "bonus_dice", "amount": 2,
                       "skill": "Знания", "scope": "combat"}],
        })
        out = checks.perform_check(
            self.game, self.players[0].id, "Знания",
            rng=SeqRng([6, 6]))
        self.assertEqual(out.check.dice_count, 2)


class InventoryRerollTests(TokenAbilitiesTestBase):
    """reroll_dice имущества — строгий optional после броска."""

    def test_955_reroll_offer_and_choice(self):
        card = _add_card(self, 0, 955, "Видения", _dl_markup("955"))
        # Знания 2: [1, 1] → вопрос с опцией карты и уликой
        out = checks.perform_check(
            self.game, self.players[0].id, "Знания", rng=SeqRng([1, 1]))
        pending = out.pending
        self.assertIsNotNone(pending)
        card_offer = next(
            o for o in pending.check.offers if o.card_id == card.id)
        self.assertEqual(card_offer.mode, "one")
        self.assertEqual(card_offer.amount, 1)
        choice = next(
            c for c in pending.choices if c.id == card_offer.id)
        self.assertIn("Видения", choice.label)
        # Принимаем переброс карты (1 худший кубик: 1 → 6)
        res = reactions.resolve(
            self.game, self.players[0].id, pending.id, apply=True,
            choice={"option": card_offer.id}, rng=SeqRng([6]))
        # [6, 1]: промах ещё есть, улика есть → новый вопрос
        self.assertIsNone(res.check)
        pending2 = reactions.get_pending(self.game)
        self.assertEqual(pending2.kind, "check_reroll")
        self.assertEqual(pending2.check.dice, [6, 1])
        # Опция карты уже использована в этой проверке — осталась улика
        self.assertEqual(pending2.options, ["clue"])
        res2 = reactions.resolve(
            self.game, self.players[0].id, pending2.id, apply=False)
        self.assertEqual(res2.check.successes, 1)
        self.assertEqual(res2.check.clues_spent, 0)
        # Улики не тратились
        self.assertEqual(len(self.inv(0)["inventory"]["clues"]), 2)

    def test_no_offer_without_miss(self):
        _add_card(self, 0, 955, "Видения", _dl_markup("955"))
        self.inv(0)["inventory"]["clues"] = []
        self.game.save(update_fields=["state"])
        out = checks.perform_check(
            self.game, self.players[0].id, "Знания", rng=SeqRng([6, 6]))
        self.assertIsNone(out.pending)
        self.assertEqual(out.check.successes, 2)

    def test_no_offer_for_other_skill(self):
        _add_card(self, 0, 955, "Видения", _dl_markup("955"))
        self.inv(0)["inventory"]["clues"] = []
        self.game.save(update_fields=["state"])
        out = checks.perform_check(
            self.game, self.players[0].id, "Воля", rng=SeqRng([1, 1]))
        self.assertIsNone(out.pending)
        self.assertEqual(out.check.successes, 0)

    def test_reroll_any_mode(self):
        _add_card(self, 0, 4620, "Счастливые кубики", {
            "trigger": "on_check",
            "steps": [{"op": "reroll_dice", "amount": "any",
                       "skill": "Знания"}],
        })
        self.inv(0)["inventory"]["clues"] = []
        self.game.save(update_fields=["state"])
        out = checks.perform_check(
            self.game, self.players[0].id, "Знания", rng=SeqRng([1, 2]))
        pending = out.pending
        self.assertEqual(pending.check.offers[0].mode, "any")
        res = reactions.resolve(
            self.game, self.players[0].id, pending.id, apply=True,
            choice={"option": pending.check.offers[0].id},
            rng=SeqRng([6, 6]))
        self.assertEqual(res.check.rolls, [6, 6])
        self.assertEqual(res.check.successes, 2)

    def test_reroll_match_requires_pair(self):
        _add_card(self, 0, 4621, "Счастливые кубики", {
            "trigger": "on_check",
            "steps": [{"op": "reroll_dice", "amount": "match",
                       "skill": "Знания"}],
        })
        self.inv(0)["inventory"]["clues"] = []
        self.game.save(update_fields=["state"])
        # Разные промахи — пары нет, опция не предлагается
        out = checks.perform_check(
            self.game, self.players[0].id, "Знания", rng=SeqRng([1, 2]))
        self.assertIsNone(out.pending)
        # Одинаковые промахи — пара есть, предлагается переброс 2 кубиков
        out2 = checks.perform_check(
            self.game, self.players[0].id, "Знания", rng=SeqRng([1, 1]))
        pending = out2.pending
        self.assertEqual(pending.check.offers[0].mode, "match")
        res = reactions.resolve(
            self.game, self.players[0].id, pending.id, apply=True,
            choice={"option": pending.check.offers[0].id},
            rng=SeqRng([6, 6]))
        self.assertEqual(res.check.rolls, [6, 6])

    def test_discard_self_cost(self):
        card = _add_card(self, 0, 4622, "Обещание могущества", {
            "trigger": "on_check",
            "steps": [{"op": "reroll_dice", "amount": 1,
                       "skill": "Знания", "discard_self": True}],
        })
        self.inv(0)["inventory"]["clues"] = []
        self.game.save(update_fields=["state"])
        out = checks.perform_check(
            self.game, self.players[0].id, "Знания", rng=SeqRng([1, 1]))
        pending = out.pending
        offer = pending.check.offers[0]
        self.assertTrue(offer.discard_self)
        self.assertIn("сбросить эту карту", offer.description)
        res = reactions.resolve(
            self.game, self.players[0].id, pending.id, apply=True,
            choice={"option": offer.id}, rng=SeqRng([6]))
        self.assertEqual(res.check.successes, 1)
        self.assertEqual(self.inv(0)["inventory"]["assets"], [])

    def test_once_per_round_marks_passive_use(self):
        card = _add_card(self, 0, 4623, "Видения", {
            "trigger": "on_check",
            "steps": [{"op": "reroll_dice", "amount": 1,
                       "skill": "Знания", "once_per_round": True}],
        })
        self.inv(0)["inventory"]["clues"] = []
        self.game.save(update_fields=["state"])
        out = checks.perform_check(
            self.game, self.players[0].id, "Знания", rng=SeqRng([1, 1]))
        pending = out.pending
        reactions.resolve(
            self.game, self.players[0].id, pending.id, apply=True,
            choice={"option": pending.check.offers[0].id}, rng=SeqRng([6]))
        self.assertTrue(effects.passive_was_used(
            self.game, self.players[0].id, f"reroll_dice:{card.id}"))
        # В следующей проверке способность уже не предлагается
        out2 = checks.perform_check(
            self.game, self.players[0].id, "Знания", rng=SeqRng([1, 1]))
        self.assertIsNone(out2.pending)


class ActivateTests(TokenAbilitiesTestBase):
    """trigger=on_activate: «раз в раунд в фазу Действий» (4535)."""

    def _card(self, ext_id=4630, effect=None):
        effect = effect or {
            "trigger": "on_activate",
            "steps": [{"op": "gain", "target": "self", "clues": 1}],
        }
        return _add_card(self, 0, ext_id, "Активная вещь", effect)

    def test_activate_applies_and_marks_used(self):
        card = self._card()
        res = actions.do_activate(
            self.game, self.players[0].id, card_id=card.id)
        self.assertEqual(res.action, "activate")
        self.assertTrue(res.applied)
        self.assertEqual(len(self.inv(0)["inventory"]["clues"]), 3)
        from apps.game.engine.state import load_game_state
        state = load_game_state(self.game)
        self.assertEqual(state.activated_cards, [card.id])
        # Повторно в этом же раунде — нельзя
        with self.assertRaises(actions.ActionError):
            actions.do_activate(
                self.game, self.players[0].id, card_id=card.id)

    def test_activate_does_not_spend_action(self):
        card = self._card()
        actions.do_activate(self.game, self.players[0].id, card_id=card.id)
        turn = phases.get_turn_state(self.game)
        self.assertEqual(turn.actions_done, [])

    def test_activate_card_without_on_activate_rejected(self):
        card = _add_card(self, 0, 4631, "Обычная вещь", {
            "trigger": "on_play",
            "steps": [{"op": "gain", "target": "self", "clues": 1}],
        })
        with self.assertRaises(actions.ActionError):
            actions.do_activate(
                self.game, self.players[0].id, card_id=card.id)

    def test_activate_resets_next_round(self):
        card = self._card()
        actions.do_activate(self.game, self.players[0].id, card_id=card.id)
        phases.next_round(self.game)
        from apps.game.engine.state import load_game_state
        self.assertEqual(load_game_state(self.game).activated_cards, [])
        res = actions.do_activate(
            self.game, self.players[0].id, card_id=card.id)
        self.assertTrue(res.applied)

    def test_service_activate_requires_action_phase_and_active_player(self):
        card = self._card()
        self.game.status = Game.Status.IN_PROGRESS
        self.game.save(update_fields=["status"])
        data = services.activate_card(
            self.players[0].user, self.game, card.id)
        self.assertEqual(data["action"], "activate")
        # Не активный сыщик — ошибка
        card2 = self._card(4632)
        from apps.game.services import LobbyError
        with self.assertRaises(LobbyError):
            services.activate_card(
                self.players[1].user, self.game, card2.id)

    def test_4535_markup_activate_creates_optional(self):
        card = _add_card(
            self, 0, 4535, "Рэндольф Картер", _dl_markup("4535"))
        res = actions.do_activate(
            self.game, self.players[0].id, card_id=card.id)
        log = res.log
        pending = reactions.get_pending(self.game)
        self.assertIsNotNone(pending)
        self.assertEqual(pending.kind, "optional")
        self.assertIn("Переложить", pending.prompt)


class RevealOtherConditionTests(EffectsTestBase):
    """955 «Видения»: пассивка «когда другой сыщик берёт состояние»."""

    def _attach_955(self, pid=2):
        card = Card.objects.create(
            external_id=955, name="Видения", card_type="Артефакт",
            effect=_dl_markup("955"))
        self.inv(pid)["inventory"]["assets"].append(
            {"card_id": card.id, "name": "Видения", "side": 0})
        self.game.save(update_fields=["state"])
        return card

    def test_other_condition_offers_reveal_and_flips(self):
        card = self._attach_955(2)
        eff = {"steps": [{"op": "gain_condition", "target": "self",
                          "code": "curse"}]}
        res = effects.apply_effect(self.game, eff, {"player_id": 1})
        log = res["log"][0]
        self.assertEqual(log.reveal_offers, [2])
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "optional")
        self.assertEqual(pending.passive_op, "reveal_other_condition")
        self.assertIsNotNone(pending.reveal_card_id)
        self.assertEqual(pending.source_card_id, card.id)
        out = reactions.resolve(
            self.game, 2, pending.id, apply=True)
        self.assertTrue(out.paid is not None or out.applied)
        # Карта перевернута на оборотную сторону
        self.assertEqual(
            self.inv(2)["inventory"]["assets"][0]["side"], 1)
        self.assertTrue(effects.passive_was_used(
            self.game, 2, "reveal_other_condition"))

    def test_decline_keeps_card_and_passive(self):
        self._attach_955(2)
        eff = {"steps": [{"op": "gain_condition", "target": "self",
                          "code": "curse"}]}
        effects.apply_effect(self.game, eff, {"player_id": 1})
        pending = reactions.get_pending(self.game)
        reactions.resolve(self.game, 2, pending.id, apply=False)
        self.assertEqual(
            self.inv(2)["inventory"]["assets"][0]["side"], 0)
        self.assertFalse(effects.passive_was_used(
            self.game, 2, "reveal_other_condition"))

    def test_own_condition_does_not_trigger(self):
        self._attach_955(2)
        eff = {"steps": [{"op": "gain_condition", "target": "self",
                          "code": "curse"}]}
        res = effects.apply_effect(self.game, eff, {"player_id": 2})
        self.assertEqual(res["log"][0].reveal_offers, [])
        self.assertIsNone(reactions.get_pending(self.game))


class DlMarkupTests(SimpleTestCase):
    """Разметка Мира грёз (data/effects/dl.json) валидна."""

    def test_dl_markup_all_valid(self):
        data = json.load(io.open("data/effects/dl.json", encoding="utf-8"))
        bad = {k: effects.validate_effect(v) for k, v in data.items()}
        self.assertEqual({k: v for k, v in bad.items() if v}, {})

    def test_dl_markup_has_new_cards(self):
        data = json.load(io.open("data/effects/dl.json", encoding="utf-8"))
        for ext_id in ("4528", "4535", "955"):
            self.assertIn(ext_id, data)
