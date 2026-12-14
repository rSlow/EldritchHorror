"""Тесты боя с монстрами (combat.py)."""

from __future__ import annotations

import random
from unittest import mock

from django.test import TestCase

from apps.game.engine import combat, dice, reactions
from apps.game import services
from apps.game.models import Card, Game, Player
from apps.users.models import User


class CombatTestBase(TestCase):
    def setUp(self):
        self.host = User.objects.create_user(email="ch@test.ru", password="x")
        self.game = Game.objects.create(code="CMB001", host=self.host, max_players=4)
        self.players = []
        for i in range(2):
            u = User.objects.create_user(email=f"c{i}@test.ru", password="x")
            p = Player.objects.create(game=self.game, user=u, seat_order=i)
            self.players.append(p)
        self.game.state = {
            "investigators": {
                str(self.players[0].id): self._inv("arkham"),
                str(self.players[1].id): self._inv("arkham"),
            },
            "monsters": [],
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

    def inv(self, idx):
        return self.game.state["investigators"][str(self.players[idx].id)]

    def add_monster(self, location="arkham", **kw):
        m = {
            "token_id": 1, "name": "Гуль", "location_id": location,
            "toughness": 2, "current_health": 0,
            "horror": {"skill": "Воля", "modifier": 0, "amount": 1},
            "damage": {"skill": "Сила", "modifier": 0, "amount": 1},
            "epic": False, "abilities": [],
        }
        m.update(kw)
        self.game.state["monsters"].append(m)
        return m


class ServiceFightTests(CombatTestBase):
    def test_fight_rejected_when_other_choice_pending_head(self):
        self.game.status = Game.Status.IN_PROGRESS
        self.game.save(update_fields=["status"])
        self.add_monster(token_id=7, horror=None, damage=None, toughness=99)
        reactions.build_optional_pending(
            self.game, player_id=self.players[0].id, steps=[], prompt="выбор")
        with self.assertRaises(services.LobbyError):
            services.fight(self.players[0].user, self.game, 7)

    def test_two_combat_pendings_sequential(self):
        self.game.status = Game.Status.IN_PROGRESS
        self.game.save(update_fields=["status"])
        self.add_monster(token_id=7, horror=None, damage=None, toughness=99)
        self.add_monster(token_id=8, horror=None, damage=None, toughness=99)
        reactions.build_combat_pending(
            self.game, player_id=self.players[0].id, monster_token_id=7)
        second = reactions.build_combat_pending(
            self.game, player_id=self.players[0].id, monster_token_id=8)
        services.fight(self.players[0].user, self.game, 7)
        queue = reactions.get_pending_queue(self.game)
        self.assertEqual([p.id for p in queue], [second.id])
        services.fight(self.players[0].user, self.game, 8)
        self.assertIsNone(reactions.get_pending(self.game))

    def test_fight_clears_combat_pending(self):
        """Сервис /fight снимает pending kind=combat после боя."""
        self.game.status = Game.Status.IN_PROGRESS
        self.game.save(update_fields=["status"])
        self.add_monster(token_id=7, horror=None, damage=None, toughness=99)
        reactions.build_combat_pending(
            self.game, player_id=self.players[0].id, monster_token_id=7)
        services.fight(self.players[0].user, self.game, 7)
        self.assertIsNone(reactions.get_pending(self.game))

    def test_fight_keeps_reaction_pending(self):
        """Бой приостановлен на реакцию — сервис НЕ снимает reaction-pending."""
        self.game.status = Game.Status.IN_PROGRESS
        self.game.save(update_fields=["status"])
        card = Card.objects.create(
            external_id=987001, name="Успокоение", card_type="Актив",
            effect={"trigger": "on_event", "event": "sanity_lost",
                    "steps": [{"op": "prevent_loss", "amount": 5}]})
        inv = self.inv(0)
        inv["inventory"]["assets"].append(
            {"card_id": card.id, "name": card.name, "side": 0})
        self.game.save(update_fields=["state"])
        # Ужас 9 при Воле 3 — потеря рассудка гарантирована → пауза
        self.add_monster(
            token_id=7, damage=None, toughness=99,
            horror={"skill": "Воля", "modifier": 0, "amount": 9})
        combat_pending = reactions.build_combat_pending(
            self.game, player_id=self.players[0].id, monster_token_id=7)

        services.fight(self.players[0].user, self.game, 7)

        pending = reactions.get_pending(self.game)
        self.assertIsNotNone(pending)
        self.assertEqual(pending.kind, "reaction")
        self.assertNotEqual(pending.id, combat_pending.id)


class AmbushCombatTests(CombatTestBase):
    """Засада (Monster.ambush): сброс монстра после боевого контакта."""

    def test_ambusher_discarded_even_if_not_defeated(self):
        self.add_monster(
            token_id=7, horror=None, damage=None, toughness=99, ambush=True)
        res = combat.fight_monster(self.game, self.players[0].id, 7)
        self.assertFalse(res.monster_defeated)
        self.assertEqual(self.game.state["monsters"], [])

    def test_regular_monster_stays_after_fight(self):
        self.add_monster(token_id=7, horror=None, damage=None, toughness=99)
        combat.fight_monster(self.game, self.players[0].id, 7)
        self.assertEqual(len(self.game.state["monsters"]), 1)


class AftermathTests(CombatTestBase):
    """Послебоевые шаги засады: «если победили / в противном случае»."""

    def _in_progress(self):
        self.game.status = Game.Status.IN_PROGRESS
        self.game.save(update_fields=["status"])

    def _pending(self, victory=None, otherwise=None):
        return reactions.build_combat_pending(
            self.game, player_id=self.players[0].id, monster_token_id=7,
            victory_steps=victory or [], otherwise_steps=otherwise or [])

    def test_victory_steps_applied_after_fight(self):
        self._in_progress()
        self.add_monster(
            token_id=7, horror=None, damage=None,
            toughness=1, current_health=1)
        self._pending(victory=[
            {"op": "gain", "target": "self", "clues": 1}])
        data = services.fight(self.players[0].user, self.game, 7)
        self.assertTrue(data["aftermath"]["applied"])
        self.assertTrue(data["aftermath"]["monster_defeated"])
        self.assertEqual(len(self.inv(0)["inventory"]["clues"]), 1)

    def test_otherwise_steps_applied_when_monster_survives(self):
        self._in_progress()
        self.add_monster(token_id=7, horror=None, damage=None, toughness=5)
        self._pending(otherwise=[
            {"op": "lose", "target": "self", "sanity": 1}])
        data = services.fight(self.players[0].user, self.game, 7)
        self.assertFalse(data["aftermath"]["monster_defeated"])
        self.assertEqual(self.inv(0)["sanity"], 4)

    def test_no_aftermath_without_pending(self):
        self._in_progress()
        self.add_monster(
            token_id=7, horror=None, damage=None,
            toughness=1, current_health=1)
        data = services.fight(self.players[0].user, self.game, 7)
        self.assertNotIn("aftermath", data)

    def test_aftermath_survives_reaction_pause(self):
        self._in_progress()
        card = Card.objects.create(
            external_id=987002, name="Успокоение", card_type="Актив",
            effect={"trigger": "on_event", "event": "sanity_lost",
                    "steps": [{"op": "prevent_loss", "amount": 10}]})
        self.inv(0)["inventory"]["assets"].append(
            {"card_id": card.id, "name": card.name, "side": 0})
        self.game.save(update_fields=["state"])
        # Ужас 4 при Воле 3 — потеря гарантирована, сыщик выживает
        self.add_monster(
            token_id=7, damage=None, toughness=1, current_health=1,
            horror={"skill": "Воля", "modifier": 0, "amount": 4})
        self._pending(
            victory=[{"op": "gain", "target": "self", "clues": 1}],
            otherwise=[{"op": "gain", "target": "self", "focus": 1}])

        data = services.fight(self.players[0].user, self.game, 7)
        self.assertNotIn("aftermath", data)
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "reaction")
        self.assertEqual(len(pending.victory_steps), 1)

        payload = services.resolve_reaction(
            self.players[0].user, self.game, pending.id, apply=False)
        self.assertTrue(payload["aftermath"]["applied"])
        self.assertTrue(payload["aftermath"]["monster_defeated"])
        self.assertEqual(len(self.inv(0)["inventory"]["clues"]), 1)


class DefeatEffectsTests(CombatTestBase):
    """«Победив этого монстра…» (on_defeat) в боевом контакте."""

    def _effect(self, ext_id):
        import io as _io
        import json as _json
        data = _json.load(
            _io.open("data/effects/core.json", encoding="utf-8"))
        return data[str(ext_id)]

    def _monster_card(self, ext_id, name):
        return Card.objects.create(
            external_id=ext_id, name=name, card_type="Монстр",
            data={"meta": {"Стойкость": "1"}},
            effect=self._effect(ext_id))

    def _add_monster_with_card(self, token_id, card, location="arkham"):
        self.game.state["monsters"].append({
            "token_id": token_id, "card_id": card.id, "name": card.name,
            "location_id": location, "toughness": 1, "current_health": 1,
            "horror": None, "damage": None, "epic": False, "abilities": [],
        })
        self.game.save(update_fields=["state"])

    def test_defeat_effect_restores_sanity(self):
        card = self._monster_card(3619, "Скелет")
        self._add_monster_with_card(7, card)
        self.inv(0)["sanity"] = 3
        self.game.save(update_fields=["state"])
        res = combat.fight_monster(self.game, self.players[0].id, 7)
        self.assertTrue(res.monster_defeated)
        self.assertIsNotNone(res.defeat_effects)
        self.assertTrue(res.defeat_effects.applied)
        self.assertEqual(self.inv(0)["sanity"], 4)

    def test_defeat_effect_gains_asset(self):
        card = self._monster_card(3613, "Маньяк")
        axe = Card.objects.create(
            external_id=225, name="Топор", card_type="Актив", effect={})
        self.game.state["asset_deck"] = {
            "cards": [axe.id], "discard": []}
        self._add_monster_with_card(7, card)
        res = combat.fight_monster(self.game, self.players[0].id, 7)
        self.assertTrue(res.defeat_effects.applied)
        assets = self.inv(0)["inventory"]["assets"]
        self.assertEqual(assets[0]["card_id"], axe.id)

    def test_defeat_3614_gains_artifact_from_deck(self):
        card = self._monster_card(3614, "Ми-го")
        artifact = Card.objects.create(
            external_id=99301, name="Статуя", card_type="Артефакт", effect={})
        self.game.state["artifact_deck"] = {
            "cards": [artifact.id], "discard": []}
        self._add_monster_with_card(7, card)
        res = combat.fight_monster(self.game, self.players[0].id, 7)
        self.assertTrue(res.monster_defeated)
        self.assertTrue(res.defeat_effects.applied)
        artifacts = self.inv(0)["inventory"]["artifacts"]
        self.assertEqual(artifacts[0]["card_id"], artifact.id)
        self.assertEqual(artifacts[0]["kind"], "artifact")

    def test_defeat_optional_discard_curse(self):
        card = self._monster_card(3624, "Дух")
        curse = Card.objects.create(
            external_id=945, name="Проклятие", card_type="Состояние",
            data={"meta": {"code": "curse"}}, effect={})
        self.inv(0)["inventory"]["conditions"].append(
            {"card_id": curse.id, "name": "Проклятие", "side": 0})
        self._add_monster_with_card(7, card)
        res = combat.fight_monster(self.game, self.players[0].id, 7)
        self.assertTrue(res.monster_defeated)
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "optional")
        reactions.resolve(
            self.game, self.players[0].id, pending.id, apply=True)
        names = [c["name"] for c in self.inv(0)["inventory"]["conditions"]]
        self.assertNotIn("Проклятие", names)

    def test_defeat_effect_after_reaction_resume(self):
        card = self._monster_card(3619, "Скелет")
        self._add_monster_with_card(7, card)
        reaction_card = Card.objects.create(
            external_id=987003, name="Успокоение", card_type="Актив",
            effect={"trigger": "on_event", "event": "sanity_lost",
                    "steps": [{"op": "prevent_loss", "amount": 10}]})
        self.inv(0)["inventory"]["assets"].append(
            {"card_id": reaction_card.id, "name": reaction_card.name,
             "side": 0})
        # Ужас гарантирует потерю, но не выбывание
        self.game.state["monsters"][0]["horror"] = {
            "skill": "Воля", "modifier": 0, "amount": 4}
        self.game.status = Game.Status.IN_PROGRESS
        self.game.save(update_fields=["state", "status"])
        reactions.build_combat_pending(
            self.game, player_id=self.players[0].id, monster_token_id=7)
        services.fight(self.players[0].user, self.game, 7)
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "reaction")
        payload = services.resolve_reaction(
            self.players[0].user, self.game, pending.id, apply=False)
        self.assertTrue(payload["resume"]["defeat_effects"]["applied"])


class MitigationChoiceTests(CombatTestBase):
    """3613 «Маньяк»: сбросить актива-союзника вместо потери здоровья.

    Способность `on_damage_fail` ставит `optional` и приостанавливает бой
    (`pending.resume` = CombatResume); согласие сбрасывает союзника и
    снимает потерю, отказ — применяет её.
    """

    def _effect(self, ext_id):
        import io as _io
        import json as _json
        data = _json.load(
            _io.open("data/effects/core.json", encoding="utf-8"))
        return data[str(ext_id)]

    def _monster_card(self, ext_id, name):
        return Card.objects.create(
            external_id=ext_id, name=name, card_type="Монстр",
            data={"meta": {"Стойкость": "5"}}, effect=self._effect(ext_id))

    def _add_monster_with_card(self, token_id, card):
        self.game.state["monsters"].append({
            "token_id": token_id, "card_id": card.id, "name": card.name,
            "location_id": "arkham", "toughness": 5, "current_health": 0,
            "horror": None,
            "damage": {"skill": "Сила", "modifier": 0, "amount": 3},
            "epic": False, "abilities": [],
        })

    def _rng(self, value):
        rng = random.Random()
        rng.randint = lambda a, b: value
        return rng

    def _assets(self):
        return self.inv(0)["inventory"]["assets"]

    def _add_assets(self):
        ally = Card.objects.create(
            external_id=99201, name="Помощник", card_type="Актив",
            subtype="Союзник — Персонаж", effect={})
        weapon = Card.objects.create(
            external_id=99202, name="Револьвер", card_type="Актив",
            subtype="Вещь — Оружие", effect={})
        self._assets().extend([
            {"card_id": weapon.id, "name": weapon.name, "side": 0,
             "subtype": weapon.subtype},
            {"card_id": ally.id, "name": ally.name, "side": 0,
             "subtype": ally.subtype},
        ])
        self.game.save(update_fields=["state"])
        return ally, weapon

    def _fight_fail(self):
        card = self._monster_card(3613, "Маньяк")
        self._add_monster_with_card(7, card)
        return combat.fight_monster(
            self.game, self.players[0].id, 7, rng=self._rng(1))

    def test_choice_pauses_combat_without_loss(self):
        self._add_assets()
        res = self._fight_fail()
        pending = res.pending_reaction
        self.assertIsNotNone(pending)
        self.assertEqual(pending.kind, "optional")
        self.assertEqual(pending.player_id, self.players[0].id)
        self.assertEqual(pending.monster_token_id, 7)
        self.assertEqual(pending.cost.subtype, "Союзник")
        self.assertEqual(pending.resume.kind, "combat")
        self.assertEqual(pending.resume.stage, "damage")
        self.assertEqual(pending.resume.loss, 3)
        # Потеря НЕ применена, раны монстру не нанесены (провал)
        self.assertEqual(self.inv(0)["health"], 5)
        self.assertEqual(self.game.state["monsters"][0]["current_health"], 0)

    def test_accept_discards_ally_and_prevents_loss(self):
        ally, weapon = self._add_assets()
        res = self._fight_fail()
        pending = res.pending_reaction
        resolved = reactions.resolve(
            self.game, self.players[0].id, pending.id, apply=True,
            choice={"card_id": ally.id})
        self.assertTrue(resolved.paid)
        self.assertEqual(resolved.remaining, 0)
        names = [a["name"] for a in self._assets()]
        self.assertNotIn("Помощник", names)
        self.assertIn("Револьвер", names)
        resumed = combat.resume_after_reaction(
            self.game, self.players[0].id,
            remaining_loss=resolved.remaining, resume=resolved.pending.resume)
        self.assertEqual(self.inv(0)["health"], 5)
        self.assertEqual(resumed.health_lost, 0)
        self.assertIsNone(reactions.get_pending(self.game))

    def test_choice_replaces_combat_pending_in_queue(self):
        self._add_assets()
        card = self._monster_card(3613, "Маньяк")
        self._add_monster_with_card(7, card)
        combat_pending = reactions.build_combat_pending(
            self.game, player_id=self.players[0].id, monster_token_id=7,
            victory_steps=[{"op": "restore", "sanity": 1}])
        extra = reactions.build_optional_pending(
            self.game, player_id=self.players[0].id, steps=[], prompt="после")
        res = combat.fight_monster(
            self.game, self.players[0].id, 7, rng=self._rng(1))
        queue = reactions.get_pending_queue(self.game)
        self.assertEqual(len(queue), 2)
        self.assertEqual(queue[0].id, res.pending_reaction.id)
        self.assertEqual(queue[1].id, extra.id)
        self.assertNotIn(combat_pending.id, [p.id for p in queue])
        self.assertEqual(
            queue[0].victory_steps, combat_pending.victory_steps)

    def test_decline_applies_loss(self):
        self._add_assets()
        res = self._fight_fail()
        pending = res.pending_reaction
        resolved = reactions.resolve(
            self.game, self.players[0].id, pending.id, apply=False)
        self.assertEqual(resolved.remaining, 3)
        combat.resume_after_reaction(
            self.game, self.players[0].id,
            remaining_loss=resolved.remaining, resume=resolved.pending.resume)
        self.assertEqual(self.inv(0)["health"], 2)

    def test_without_ally_no_choice_and_loss_applies(self):
        card = Card.objects.create(
            external_id=99202, name="Револьвер", card_type="Актив",
            subtype="Вещь — Оружие", effect={})
        self._assets().append(
            {"card_id": card.id, "name": card.name, "side": 0,
             "subtype": card.subtype})
        self.game.save(update_fields=["state"])
        res = self._fight_fail()
        self.assertIsNone(res.pending_reaction)
        self.assertIsNone(reactions.get_pending(self.game))
        self.assertEqual(self.inv(0)["health"], 2)

    def test_ambush_aftermath_survives_choice_pause(self):
        self._add_assets()
        card = self._monster_card(3613, "Маньяк")
        self._add_monster_with_card(7, card)
        reactions.build_combat_pending(
            self.game, player_id=self.players[0].id, monster_token_id=7,
            victory_steps=[{"op": "restore", "sanity": 1}],
            otherwise_steps=[{"op": "lose", "health": 1}])
        res = combat.fight_monster(
            self.game, self.players[0].id, 7, rng=self._rng(1))
        pending = res.pending_reaction
        self.assertEqual(pending.kind, "optional")
        self.assertTrue(pending.victory_steps)
        self.assertTrue(pending.otherwise_steps)
        resolved = reactions.resolve(
            self.game, self.players[0].id, pending.id, apply=False)
        resumed = combat.resume_after_reaction(
            self.game, self.players[0].id,
            remaining_loss=resolved.remaining, resume=resolved.pending.resume)
        aftermath = combat.apply_combat_aftermath(
            self.game, resolved.pending,
            monster_defeated=resumed.monster_defeated)
        self.assertTrue(aftermath.applied)
        self.assertEqual(self.inv(0)["health"], 1)

    def test_service_resume_after_accept(self):
        self._add_assets()
        ally = self._assets()[-1]
        self.game.status = Game.Status.IN_PROGRESS
        self.game.save(update_fields=["status"])
        card = self._monster_card(3613, "Маньяк")
        self._add_monster_with_card(7, card)
        self.game.save(update_fields=["state"])
        # Сервис не принимает rng — подавляем бросок, чтобы провал был
        # детерминированным (успех не включил бы on_damage_fail).
        fail = dice.CheckResult(
            skill="Сила", dice_count=3, rolls=[1, 1, 1], successes=0)
        with mock.patch(
                "apps.game.engine.checks.roll_check", return_value=fail):
            services.fight(self.players[0].user, self.game, 7)
        pending = reactions.get_pending(self.game)
        self.assertEqual(pending.kind, "optional")
        payload = services.resolve_reaction(
            self.players[0].user, self.game, pending.id, apply=True,
            choice={"card_id": ally["card_id"]})
        self.assertEqual(payload["resume"]["health_lost"], 0)
        self.assertEqual(self.inv(0)["health"], 5)
        self.assertIsNone(reactions.get_pending(self.game))


class OrderTests(CombatTestBase):
    def test_normal_before_epic(self):
        self.add_monster(token_id=1, epic=True)
        self.add_monster(token_id=2, epic=False)
        order = combat.monsters_in_location(self.game, "arkham")
        self.assertEqual([m.token_id for m in order], [2, 1])

    def test_only_location(self):
        self.add_monster(token_id=1, location="london")
        self.assertEqual(combat.monsters_in_location(self.game, "arkham"), [])


class FightTests(CombatTestBase):
    def test_fight_wrong_location(self):
        self.add_monster(token_id=1, location="london")
        with self.assertRaises(combat.CombatError):
            combat.fight_monster(self.game, self.players[0].id, 1)

    def test_fight_defeats_monster(self):
        # Без ужаса, Сила 3, стойкость 1 — с сидом 1 есть успех
        self.add_monster(token_id=1, toughness=1, horror=None)
        res = combat.fight_monster(self.game, self.players[0].id, 1, rng=random.Random(1))
        self.assertTrue(res.monster_defeated)
        self.assertEqual(combat.monsters_in_location(self.game, "arkham"), [])

    def test_fight_horror_loss(self):
        # Воля 3, ужас 5 — недостача почти гарантирована
        self.add_monster(token_id=1, horror={"skill": "Воля", "modifier": 0, "amount": 5},
                         damage=None, toughness=99)
        res = combat.fight_monster(self.game, self.players[0].id, 1, rng=random.Random(2))
        self.assertGreater(res.horror.sanity_lost, 0)
        self.assertLess(self.inv(0)["sanity"], 5)

    def test_fight_no_checks(self):
        # Без ужаса и ущерба — ничего не происходит
        self.add_monster(token_id=1, horror=None, damage=None, toughness=99)
        res = combat.fight_monster(self.game, self.players[0].id, 1, rng=random.Random(3))
        self.assertIsNone(res.horror)
        self.assertIsNone(res.damage)
        self.assertFalse(res.monster_defeated)


class EffectTests(CombatTestBase):
    def test_remove_normal_by_effect(self):
        self.add_monster(token_id=1, epic=False)
        combat.remove_monster_by_effect(self.game, 1)
        self.assertEqual(combat.monsters_in_location(self.game, "arkham"), [])

    def test_remove_epic_by_effect_blocked(self):
        self.add_monster(token_id=1, epic=True)
        with self.assertRaises(combat.CombatError):
            combat.remove_monster_by_effect(self.game, 1)

    def test_damage_epic_works(self):
        self.add_monster(token_id=1, epic=True, toughness=3)
        res = combat.damage_monster(self.game, 1, 2)
        self.assertFalse(res.defeated)
        res = combat.damage_monster(self.game, 1, 1)
        self.assertTrue(res.defeated)
