"""Бой с монстрами (фаза контактов).

Логика боя над УЖЕ структурированным монстром из Game.state["monsters"].
Откуда берутся характеристики (ужас/ущерб/стойкость) — вопрос наполнения
данных (Этап B); здесь — чистая механика боя.

Структура монстра (state["monsters"][i]):
    {
        "token_id": 7,
        "name": "Глубоководный",
        "location_id": "innsmouth",
        "toughness": 2,          # стойкость
        "current_health": 0,     # накопленные раны
        "horror": {"skill": "Воля", "modifier": 0, "amount": 2} | None,
        "damage": {"skill": "Сила", "modifier": 0, "amount": 2} | None,
        "epic": false,           # эпический монстр
        "abilities": []
    }

Правила боя:
- Сначала все ОБЫЧНЫЕ монстры в локации, затем все ЭПИЧЕСКИЕ.
- Проверка ужаса (horror.skill): недостача успехов → потеря рассудка.
- Проверка ущерба (damage.skill): недостача → потеря здоровья;
  каждый успех → рана монстру.
- Раны монстра >= toughness → монстр побеждён.
- Эпического нельзя убрать эффектом «сбросить/заменить», но урон
  (уменьшение здоровья) работает.
"""

from __future__ import annotations

from typing import Any

from apps.game.models import Card, Game
from apps.game.engine.results import (
    CardEffectRun,
    CombatAftermathResult,
    CombatCheckResult,
    CombatResumeResult,
    DamageCheckResult,
    FightResult,
    HorrorCheckResult,
    MonsterDamageResult,
    MonsterRemoveResult,
)
from apps.game.engine.state_models import (
    CombatResume,
    InvestigatorState,
    Monster,
    PendingChoice,
)
from apps.game.engine.triggers import EffectTrigger


class CombatError(Exception):
    """Ошибка боя (преобразуется в HTTP 400)."""


# ---------------------------------------------------------------------------
# Хелперы
# ---------------------------------------------------------------------------


def _inv(game: Game, player_id: int) -> InvestigatorState:
    from apps.game.engine.state import get_investigator

    inv = get_investigator(game, player_id)
    if inv is None:
        raise CombatError("Сыщик не найден в партии")
    if inv.defeated:
        raise CombatError("Сыщик выбыл из игры")
    return inv


def _save_inv(game: Game, player_id: int, inv: InvestigatorState) -> None:
    from apps.game.engine.state import save_investigator

    save_investigator(game, player_id, inv)

def _monsters(game: Game) -> list[Monster]:
    return [Monster.model_validate(m) for m in (game.state or {}).get("monsters", [])]


def _save_monsters(game: Game, monsters: list[Monster]) -> None:
    state = dict(game.state or {})
    state["monsters"] = [m.model_dump() for m in monsters]
    game.state = state


def monsters_in_location(game: Game, location: str) -> list[Monster]:
    """Монстры в локации в порядке боя: сначала обычные, затем эпические."""
    here = [m for m in _monsters(game) if m.location_id == location]
    normal = [m for m in here if not m.epic]
    epic = [m for m in here if m.epic]
    return normal + epic


def _find_monster(game: Game, token_id: int) -> Monster:
    for m in _monsters(game):
        if m.token_id == token_id:
            return m
    raise CombatError("Монстр не найден")


def _maybe_pause_for_reaction(
    game: Game,
    player_id: int,
    event: str,
    amount: int,
    *,
    monster_token_id: int,
    resume: dict[str, Any],
) -> PendingChoice | None:
    """Если у сыщика есть реакция на событие — ставит pending и возвращает его.

    Реакция «когда вы или другой сыщик теряет здоровье/рассудок, можете…»
    срабатывает ДО применения потери. Если реакция есть — бой
    приостанавливается (потеря НЕ применяется), игрок отвечает отдельным
    запросом. Возвращает PendingChoice или None (нет реакции).
    """
    from apps.game.engine import reactions

    found = reactions.find_reactions(game, player_id, event)
    if not found:
        return None
    # Послебоевые шаги засады должны пережить паузу на реакцию: переносим
    # их из боевого pending в pending реакции (иначе «если победили/
    # иначе» потеряются после продолжения боя).
    current = reactions.get_pending(game)
    victory_steps: list[Any] = []
    otherwise_steps: list[Any] = []
    replace_id: str | None = None
    if current is not None and current.kind == "combat":
        victory_steps = list(current.victory_steps)
        otherwise_steps = list(current.otherwise_steps)
        replace_id = current.id
    # Берём первую доступную реакцию (одна реакция за раз; остальные — в
    # очередь при следующих потерях)
    reaction = found[0]
    return reactions.build_pending(
        game,
        player_id=player_id,
        reaction=reaction,
        event=event,
        amount=amount,
        target_player_id=player_id,
        monster_token_id=monster_token_id,
        resume=resume,
        victory_steps=victory_steps,
        otherwise_steps=otherwise_steps,
        replace_id=replace_id,
    )


# ---------------------------------------------------------------------------
# Бой с одним монстром
# ---------------------------------------------------------------------------


def fight_monster(
    game: Game,
    player_id: int,
    token_id: int,
    *,
    rng=None,
    use_options: list[str] | None = None,
) -> FightResult:
    """Проводит бой сыщика с одним монстром.

    Порядок:
    1. Проверка ужаса (если задана): недостача → потеря рассудка.
    2. Проверка ущерба (если задана): недостача → потеря здоровья;
       каждый успех → рана монстру.
    3. Раны >= toughness → монстр побеждён (убирается с поля).

    Перебросы кубиков в проверках боя — строгий optional: после броска
    проверка приостанавливается (`pending kind="check_reroll"` в
    `result.pending_reaction`), игрок выбирает перебросы; продолжение —
    `resume_after_check`.

    Возвращает подробный результат боя.
    """
    inv = _inv(game, player_id)
    monster = _find_monster(game, token_id)

    if monster.location_id != inv.location_id:
        raise CombatError("Монстр не в вашей локации")

    # Культист: «*»-статы (Сизигия/Ньярлатхотеп) пересчитываются на
    # момент боя — с учётом жетонов Древних у сражающегося сыщика.
    from apps.game.engine import ancients

    if ancients.is_cultist_name(monster.name):
        monster = ancients.apply_cultist_panel(
            monster, game, player_id=player_id)
        _update_monster(game, monster)

    result = FightResult(token_id=token_id, monster=monster.name)

    # 0. Пассивные эффекты инвентаря в бою (on_combat): модификаторы
    # ужаса/ущерба, доп. урон и т.п. Применяются до проверок.
    from apps.game.engine import effect_hooks
    from apps.game.engine.effects import EffectContext

    combat_effects = effect_hooks.apply_inventory_trigger(
        game, player_id, EffectTrigger.ON_COMBAT,
        ctx=EffectContext(monster_token_id=token_id, location=inv.location_id),
    )
    if combat_effects.applied or combat_effects.errors:
        result.effects = combat_effects
    # Эффект мог победить монстра, нанести ему урон или выбить сыщика —
    # перечитываем состояние (модель monster — копия, а не ссылка).
    inv = _inv(game, player_id)
    if not any(m.token_id == token_id for m in _monsters(game)):
        result.monster_defeated = True
        _finalize_ambush(game, token_id)
        _save_inv(game, player_id, inv)
        result.defeat_effects = _apply_defeat_effects(
            game, monster, player_id, rng)
        return result
    monster = _find_monster(game, token_id)

    return _fight_stage(
        game, player_id, token_id, result, stage="horror",
        rng=rng, use_options=use_options,
    )


def resume_after_check(
    game: Game,
    player_id: int,
    check,
    resume,
) -> FightResult:
    """Продолжает бой после завершения приостановленной проверки.

    Вызывается сервисом после ответа на `pending kind="check_reroll"`
    (итог проверки — `check`, данные продолжения — `CheckCombatResume`).
    """
    from apps.game.engine.state_models import CheckCombatResume

    if not isinstance(resume, CheckCombatResume):
        raise CombatError("Некорректные данные продолжения проверки")
    token_id = int(resume.token_id)
    monster = _find_monster(game, token_id)
    result = FightResult(token_id=token_id, monster=monster.name)
    return _fight_stage(
        game, player_id, token_id, result, stage=resume.stage,
        preset_check=check, use_options=list(resume.use_options or ()),
    )


def _fight_stage(
    game: Game,
    player_id: int,
    token_id: int,
    result: FightResult,
    *,
    stage: str,
    preset_check=None,
    rng=None,
    use_options: list[str] | None = None,
) -> FightResult:
    """Стадия боя: проверки ужаса/ущерба и завершение.

    `stage` — с какой проверки начать: "horror" (обычный бой) или
    "damage" (продолжение после паузы на проверке ужаса/реакции);
    `preset_check` — готовый результат приостановленной проверки текущей
    стадии.
    """
    inv = _inv(game, player_id)
    monster = _find_monster(game, token_id)

    # 1. Проверка ужаса
    horror = monster.horror if stage == "horror" else None
    if horror:
        from apps.game.engine import checks, effect_hooks
        from apps.game.engine.state_models import CheckCombatResume

        horror_cap, _ = effect_hooks.investigator_monster_caps(
            game, player_id)
        horror_amount = (
            horror.amount if horror_cap is None
            else min(int(horror.amount), int(horror_cap)))
        outcome = checks.perform_check(
            game, player_id, horror.skill,
            modifier=horror.modifier,
            combat=True,
            monster_token_id=token_id,
            use_options=use_options or [],
            rng=rng,
            resume=CheckCombatResume(
                stage="horror", token_id=int(token_id),
                amount=int(horror_amount),
                use_options=list(use_options or []),
            ),
            preset=preset_check,
            location=inv.location_id,
        )
        if outcome.pending is not None:
            result.pending_reaction = outcome.pending
            return result
        check = outcome.check
        inv = outcome.inv
        loss = check.shortfall(horror_amount)
        result.horror = HorrorCheckResult.from_check(
            check, sanity_lost=loss)
        # Способность монстра по исходу проверки (ДО потери)
        horror_trigger = (
            EffectTrigger.ON_HORROR_SUCCESS if check.successes
            else EffectTrigger.ON_HORROR_FAIL
        )
        run, outcome_log, choice_pending = _apply_monster_outcome(
            game, monster, horror_trigger, player_id, rng,
            resume=_resume_payload(
                "horror", token_id, loss,
                skip_damage=result.skipped_damage))
        if run is not None:
            result.ability_effects.append(run)
        prevented = _sum_prevented(outcome_log)
        if prevented:
            loss = max(0, loss - prevented)
            result.horror.sanity_lost = loss
        if "skip_damage" in _flatten_ops(outcome_log):
            result.skipped_damage = True
        # Способность могла снять монстра («монстр побеждён» по успеху)
        if not any(m.token_id == token_id for m in _monsters(game)):
            result.monster_defeated = True
            _finalize_ambush(game, token_id)
            _save_inv(game, player_id, inv)
            result.defeat_effects = _apply_defeat_effects(
                game, monster, player_id, rng)
            return result
        # Способность могла изменить сыщика/монстра — перечитываем
        inv = _inv(game, player_id)
        monster = _find_monster(game, token_id)

        if choice_pending is not None:
            # Способность предложила выбор («сбросить союзника вместо
            # потери») — пауза: потерю применим после ответа игрока.
            result.horror.sanity_lost = loss
            _save_inv(game, player_id, inv)
            result.pending_reaction = _pause_for_ability_choice(
                game, choice_pending, loss=loss,
                skip_damage=result.skipped_damage)
            return result

        if loss:
            # Реакция «защитить от потери рассудка»? Тогда пауза.
            pending = _maybe_pause_for_reaction(
                game, player_id, "sanity_lost", loss,
                monster_token_id=token_id,
                resume={"kind": "combat", "stage": "horror",
                        "token_id": token_id, "loss": loss,
                        "skip_damage": result.skipped_damage},
            )
            if pending is not None:
                _save_inv(game, player_id, inv)
                result.pending_reaction = pending
                return result
            inv.sanity = max(0, inv.sanity - loss)
            # Сохраняем потерю ДО способности «если потеряли рассудок»
            _save_inv(game, player_id, inv)
            run2, _, _ = _apply_monster_outcome(
                game, monster, EffectTrigger.ON_SANITY_LOST,
                player_id, rng)
            if run2 is not None:
                result.ability_effects.append(run2)
                if not any(m.token_id == token_id for m in _monsters(game)):
                    result.monster_defeated = True
                    _finalize_ambush(game, token_id)
                    result.defeat_effects = _apply_defeat_effects(
                        game, monster, player_id, rng)
                    return result
                inv = _inv(game, player_id)
                monster = _find_monster(game, token_id)
        if inv.sanity <= 0:
            inv.defeated = True
            result.investigator_defeated = True
            _finalize_ambush(game, token_id)
            _save_inv(game, player_id, inv)
            return result

    # 2. Проверка ущерба (если способность не запретила)
    damage = monster.damage
    if damage and not result.skipped_damage:
        from apps.game.engine import checks, effect_hooks
        from apps.game.engine.state_models import CheckCombatResume

        _, damage_cap = effect_hooks.investigator_monster_caps(
            game, player_id)
        damage_amount = (
            damage.amount if damage_cap is None
            else min(int(damage.amount), int(damage_cap)))
        outcome = checks.perform_check(
            game, player_id, damage.skill,
            modifier=damage.modifier,
            combat=True,
            monster_token_id=token_id,
            use_options=use_options or [],
            rng=rng,
            resume=CheckCombatResume(
                stage="damage", token_id=int(token_id),
                amount=int(damage_amount),
                use_options=list(use_options or []),
            ),
            preset=preset_check if stage == "damage" else None,
            location=inv.location_id,
        )
        if outcome.pending is not None:
            result.pending_reaction = outcome.pending
            return result
        check = outcome.check
        inv = outcome.inv
        loss = check.shortfall(damage_amount)
        result.damage = DamageCheckResult.from_check(
            check, health_lost=loss, wounds_dealt=check.successes)
        damage_trigger = (
            EffectTrigger.ON_DAMAGE_SUCCESS if check.successes
            else EffectTrigger.ON_DAMAGE_FAIL
        )
        run, outcome_log, choice_pending = _apply_monster_outcome(
            game, monster, damage_trigger, player_id, rng,
            resume=_resume_payload("damage", token_id, loss))
        if run is not None:
            result.ability_effects.append(run)
        prevented = _sum_prevented(outcome_log)
        if prevented:
            loss = max(0, loss - prevented)
            result.damage.health_lost = loss
        if not any(m.token_id == token_id for m in _monsters(game)):
            result.monster_defeated = True
            _finalize_ambush(game, token_id)
            _save_inv(game, player_id, inv)
            result.defeat_effects = _apply_defeat_effects(
                game, monster, player_id, rng)
            return result
        # Способность могла изменить сыщика/монстра — перечитываем
        inv = _inv(game, player_id)
        monster = _find_monster(game, token_id)

        # Каждый успех — рана монстру
        monster.current_health = (
            int(monster.current_health) + check.successes)
        if choice_pending is not None:
            # Способность предложила выбор («сбросить союзника вместо
            # потери») — пауза: раны сохраняем, потерю применим после ответа.
            result.damage.health_lost = loss
            _update_monster(game, monster)
            _save_inv(game, player_id, inv)
            result.pending_reaction = _pause_for_ability_choice(
                game, choice_pending, loss=loss)
            return result
        if loss:
            # Реакция «защитить от потери здоровья»? Тогда пауза.
            pending = _maybe_pause_for_reaction(
                game, player_id, "health_lost", loss,
                monster_token_id=token_id,
                resume={"kind": "combat", "stage": "damage",
                        "token_id": token_id, "loss": loss},
            )
            if pending is not None:
                _update_monster(game, monster)
                _save_inv(game, player_id, inv)
                result.pending_reaction = pending
                return result
            inv.health = max(0, inv.health - loss)
            # Сохраняем потерю ДО способности «если потеряли здоровье»
            _save_inv(game, player_id, inv)
            if int(monster.current_health) < int(monster.toughness):
                run2, _, _ = _apply_monster_outcome(
                    game, monster, EffectTrigger.ON_HEALTH_LOST,
                    player_id, rng)
                if run2 is not None:
                    result.ability_effects.append(run2)
                    inv = _inv(game, player_id)
                    monster = _find_monster(game, token_id)

        if inv.health <= 0:
            inv.defeated = True
            result.investigator_defeated = True

    # 3. Победа над монстром
    if int(monster.current_health) >= int(monster.toughness):
        result.monster_defeated = True
        _remove_monster(game, token_id)
    else:
        _update_monster(game, monster)
    _finalize_ambush(game, token_id)

    _save_inv(game, player_id, inv)
    if result.monster_defeated:
        # «Победив этого монстра…» — ПОСЛЕ сохранения сыщика, иначе
        # устаревшая копия inv затрёт изменения эффекта.
        result.defeat_effects = _apply_defeat_effects(
            game, monster, player_id, rng)
    return result


def resume_after_reaction(
    game: Game,
    player_id: int,
    *,
    remaining_loss: int,
    resume: CombatResume,
) -> CombatResumeResult:
    """Продолжает бой после ответа на реакцию.

    Применяет ОСТАТОК потери (remaining_loss) к сыщику и завершает бой:
    проверяет выбывание сыщика и победу над монстром. Вызывается из
    сервиса после reactions.resolve.

    `resume` — данные продолжения (stage/token_id/loss) моделью.
    """
    if not isinstance(resume, CombatResume):
        raise CombatError("Некорректные данные продолжения боя")
    stage = resume.stage
    token_id = resume.token_id

    inv = _inv(game, player_id)
    result = CombatResumeResult(
        token_id=token_id,
        stage=stage,
        remaining_loss=remaining_loss,
    )

    if stage == "horror":
        if remaining_loss:
            inv.sanity = max(0, inv.sanity - remaining_loss)
            # Сохраняем потерю ДО способности «если потеряли рассудок»
            _save_inv(game, player_id, inv)
            monster = _find_monster(game, token_id)
            run, _, _ = _apply_monster_outcome(
                game, monster, EffectTrigger.ON_SANITY_LOST,
                player_id, None)
            if run is not None:
                result.ability_effects.append(run)
                if not any(m.token_id == token_id for m in _monsters(game)):
                    result.monster_defeated = True
                    _finalize_ambush(game, token_id)
                    result.defeat_effects = _apply_defeat_effects(
                        game, monster, player_id)
                    return result
                inv = _inv(game, player_id)
        result.sanity_lost = remaining_loss
        if inv.sanity <= 0:
            inv.defeated = True
            result.investigator_defeated = True
            _finalize_ambush(game, token_id)
            _save_inv(game, player_id, inv)
            return result
        # После ужаса — проверка ущерба (если способность не запретила)
        if not resume.skip_damage:
            monster = _find_monster(game, token_id)
            if monster.damage:
                # Продолжаем с проверки ущерба (без повторного ужаса)
                return _continue_damage_phase(
                    game, player_id, inv, monster, result)

    elif stage == "damage":
        if remaining_loss:
            inv.health = max(0, inv.health - remaining_loss)
            # Сохраняем потерю ДО способности «если потеряли здоровье»
            _save_inv(game, player_id, inv)
            monster = _find_monster(game, token_id)
            if int(monster.current_health) < int(monster.toughness):
                run, _, _ = _apply_monster_outcome(
                    game, monster, EffectTrigger.ON_HEALTH_LOST,
                    player_id, None)
                if run is not None:
                    result.ability_effects.append(run)
                    inv = _inv(game, player_id)
        result.health_lost = remaining_loss
        if inv.health <= 0:
            inv.defeated = True
            result.investigator_defeated = True

    # Победа над монстром
    monster = _find_monster(game, token_id)
    if int(monster.current_health) >= int(monster.toughness):
        result.monster_defeated = True
        _remove_monster(game, token_id)
    else:
        _update_monster(game, monster)
    _finalize_ambush(game, token_id)

    _save_inv(game, player_id, inv)
    if result.monster_defeated:
        result.defeat_effects = _apply_defeat_effects(
            game, monster, player_id)
    return result


def _continue_damage_phase(
    game: Game,
    player_id: int,
    inv: InvestigatorState,
    monster: Monster,
    result: CombatResumeResult,
) -> CombatResumeResult:
    """Проверка ущерба после реакции на ужас (без повторного ужаса).

    Перебросы кубиков — строгий optional (`pending kind="check_reroll"`);
    при паузе проверка приостанавливается: pending кладётся в
    `result.pending_reaction`, продолжение — `resume_after_check`
    (`CheckCombatResume(stage="damage")`).
    """
    damage = monster.damage
    from apps.game.engine import checks, effect_hooks
    from apps.game.engine.state_models import CheckCombatResume

    _, damage_cap = effect_hooks.investigator_monster_caps(game, player_id)
    damage_amount = (
        damage.amount if damage_cap is None
        else min(int(damage.amount), int(damage_cap)))
    outcome = checks.perform_check(
        game, player_id, damage.skill,
        modifier=damage.modifier,
        combat=True,
        monster_token_id=int(monster.token_id),
        resume=CheckCombatResume(
            stage="damage", token_id=int(monster.token_id),
            amount=int(damage_amount), from_damage_phase=True,
        ),
        location=inv.location_id,
    )
    if outcome.pending is not None:
        result.pending_reaction = outcome.pending
        return result
    check = outcome.check
    inv = outcome.inv
    loss = check.shortfall(damage_amount)
    result.damage = CombatCheckResult.from_check(
        check, health_lost=loss, wounds_dealt=check.successes)
    # Способность монстра по исходу проверки ущерба (ДО потери)
    trigger = (
        EffectTrigger.ON_DAMAGE_SUCCESS if check.successes
        else EffectTrigger.ON_DAMAGE_FAIL
    )
    run, outcome_log, choice_pending = _apply_monster_outcome(
        game, monster, trigger, player_id, None,
        resume=_resume_payload("damage", monster.token_id, loss))
    if run is not None:
        result.ability_effects.append(run)
    prevented = _sum_prevented(outcome_log)
    if prevented:
        loss = max(0, loss - prevented)
        result.damage.health_lost = loss
    if not any(m.token_id == monster.token_id for m in _monsters(game)):
        result.monster_defeated = True
        _finalize_ambush(game, monster.token_id)
        _save_inv(game, player_id, inv)
        result.defeat_effects = _apply_defeat_effects(
            game, monster, player_id)
        return result
    # Способность могла изменить сыщика/монстра — перечитываем
    inv = _inv(game, player_id)
    monster = _find_monster(game, monster.token_id)

    monster.current_health = int(monster.current_health) + check.successes
    if choice_pending is not None:
        # Способность предложила выбор («сбросить союзника вместо потери») —
        # пауза: раны сохраняем, потерю применим после ответа игрока.
        result.damage.health_lost = loss
        _update_monster(game, monster)
        _save_inv(game, player_id, inv)
        result.pending_reaction = _pause_for_ability_choice(
            game, choice_pending, loss=loss)
        return result
    if loss:
        inv.health = max(0, inv.health - loss)
        # Сохраняем потерю ДО способности «если потеряли здоровье»
        _save_inv(game, player_id, inv)
        if int(monster.current_health) < int(monster.toughness):
            run2, _, _ = _apply_monster_outcome(
                game, monster, EffectTrigger.ON_HEALTH_LOST,
                player_id, None)
            if run2 is not None:
                result.ability_effects.append(run2)
                inv = _inv(game, player_id)
                monster = _find_monster(game, monster.token_id)
    if inv.health <= 0:
        inv.defeated = True
        result.investigator_defeated = True

    if int(monster.current_health) >= int(monster.toughness):
        result.monster_defeated = True
        _remove_monster(game, monster.token_id)
    else:
        _update_monster(game, monster)
    _finalize_ambush(game, monster.token_id)

    _save_inv(game, player_id, inv)
    if result.monster_defeated:
        result.defeat_effects = _apply_defeat_effects(
            game, monster, player_id)
    return result


def _update_monster(game: Game, monster: Monster) -> None:
    monsters = _monsters(game)
    for i, m in enumerate(monsters):
        if m.token_id == monster.token_id:
            monsters[i] = monster
            break
    _save_monsters(game, monsters)


def _remove_monster(game: Game, token_id: int) -> None:
    monsters = [m for m in _monsters(game) if m.token_id != token_id]
    _save_monsters(game, monsters)


def _finalize_ambush(game: Game, token_id: int) -> None:
    """Сбрасывает монстра, напавшего из засады, по окончании боя.

    По правилу «Засада» такой монстр не остаётся на поле, даже если
    сыщик его не победил (см. `Monster.ambush`, `effects._op_ambush`).
    Вызывается на всех путях ЗАВЕРШЕНИЯ боевого контакта (кроме паузы
    на реакцию — там контакт ещё не закончен).
    """
    monsters = _monsters(game)
    if any(m.token_id == token_id and m.ambush for m in monsters):
        _save_monsters(game, [m for m in monsters if m.token_id != token_id])


def _apply_defeat_effects(
    game: Game, monster: Monster, player_id: int, rng=None
) -> CardEffectRun | None:
    """Применяет `on_defeat` монстра и триггеры активных карт Мифа.

    Возвращает `CardEffectRun`, если эффект монстра размечен (применён
    или с ошибкой), иначе None. Триггер `on_defeat` активных карт
    применяется всегда (например, слух «Когда сыщик побеждает монстра…»).
    """
    from apps.game.engine import effect_hooks, effects
    from apps.game.engine.triggers import EffectTrigger

    res = effect_hooks.apply_monster_defeat(
        game, monster, player_id=player_id, rng=rng)
    external_id = None
    if monster.card_id:
        card = Card.objects.filter(id=monster.card_id).first()
        if card is not None:
            external_id = card.external_id
    effect_hooks.apply_ongoing_trigger(
        game, EffectTrigger.ON_DEFEAT,
        ctx=effects.EffectContext(
            player_id=player_id, location=monster.location_id,
            monster_token_id=monster.token_id,
            # Паспорт побеждённого монстра — слухам вида «если этот монстр
            # побеждён, прекратите этот слух» (3041/3049/3051)
            monster_name=monster.name or "",
            monster_epic=bool(monster.epic),
            monster_toughness=int(monster.toughness or 0),
            monster_card_external_id=external_id),
    )
    if res.applied or res.error:
        return res
    return None


def _flatten_ops(log: list) -> list[str]:
    """Все op из лога, включая вложенные ветки (branch/log/back_log)."""
    ops: list[str] = []
    for entry in log:
        ops.append(entry.op)
        for attr in ("branch", "back_log", "log"):
            sub = getattr(entry, attr, None)
            if isinstance(sub, list):
                ops.extend(_flatten_ops(sub))
    return ops


def _sum_prevented(log: list) -> int:
    """Сумма prevent_loss по логу (включая вложенные ветки)."""
    total = 0
    for entry in log:
        if entry.op == "prevent_loss":
            total += int(getattr(entry, "amount", 0) or 0)
        for attr in ("branch", "back_log", "log"):
            sub = getattr(entry, attr, None)
            if isinstance(sub, list):
                total += _sum_prevented(sub)
    return total


def _resume_payload(
    stage: str,
    token_id: int,
    loss: int,
    *,
    skip_damage: bool = False,
) -> dict[str, Any]:
    """Данные продолжения боя для выбора способности монстра.

    Кладётся в контекст (`ctx.resume`) → в `PendingChoice.resume`; после
    ответа игрока сервис применит остаток потери и завершит контакт.
    """
    return {
        "kind": "combat",
        "stage": stage,
        "token_id": token_id,
        "loss": loss,
        "skip_damage": skip_damage,
    }


def _pause_for_ability_choice(
    game: Game,
    pending: PendingChoice,
    *,
    loss: int,
    skip_damage: bool = False,
) -> PendingChoice:
    """Готовит выбор способности монстра к возврату, уточняя остаток потери.

    Способность могла синхронно снять часть потери (`prevent_loss`).
    В `resume.loss` пишем уже уменьшенную потерю — именно её применит
    сервис, если игрок откажется от выбора.
    """
    from apps.game.engine import reactions

    resume = pending.resume
    if isinstance(resume, CombatResume):
        resume.loss = max(0, int(loss))
        resume.skip_damage = skip_damage
        pending.resume = resume
        reactions.store_pending(game, pending)
    return pending


def _apply_monster_outcome(
    game: Game,
    monster: Monster,
    trigger: EffectTrigger,
    player_id: int,
    rng=None,
    *,
    resume: dict[str, Any] | None = None,
) -> tuple[CardEffectRun | None, list, PendingChoice | None]:
    """Применяет способность монстра по исходу проверки.

    Возвращает (результат-модель | None, лог, новый pending). Способность
    применяется ДО потери, поэтому `prevent_loss` может снять часть/всю
    потерю. Если способность поставила выбор игрока (`optional` — «можете
    сбросить актива-союзника…»), бой должен приостановиться: возвращаем
    этот pending третьим значением.
    """
    from apps.game.engine import effect_hooks, reactions

    before_ids = {item.id for item in reactions.get_pending_queue(game)}
    run = effect_hooks.apply_monster_trigger(
        game, monster, trigger, player_id=player_id, rng=rng,
        resume=resume)
    after = reactions.get_pending_queue(game)
    new_pending = next(
        (item for item in after
         if item.id not in before_ids
         and item.kind in (
             "optional", "reaction", "location", "check_reroll")),
        None,
    )
    if not (run.applied or run.error):
        return None, [], new_pending
    return run, list(run.log), new_pending


def apply_combat_aftermath(
    game: Game,
    pending: PendingChoice,
    *,
    monster_defeated: bool,
    rng=None,
) -> CombatAftermathResult:
    """Применяет послебоевые шаги засады по итогу контакта.

    Сервисы вызывают это, когда боевой контакт ЗАВЕРШЁН (в т.ч. после
    продолжения боя после реакции). Если монстр побеждён — берутся
    `victory_steps`, иначе `otherwise_steps`. Шаги применяются с
    контекстом боя: `player_id`, `location`, `monster_token_id`
    (ссылки `$ctx.*` внутри резолвятся здесь).
    """
    from apps.game.engine import effects as effects_mod

    result = CombatAftermathResult(monster_defeated=monster_defeated)
    steps = (
        pending.victory_steps if monster_defeated
        else pending.otherwise_steps
    )
    if not steps:
        return result
    ctx = effects_mod.EffectContext(
        player_id=pending.player_id,
        location=pending.location,
        monster_token_id=pending.monster_token_id,
        rng=rng,
    )
    result.log = effects_mod.apply_steps(game, steps, ctx)
    result.applied = True
    return result


# ---------------------------------------------------------------------------
# Удаление монстра эффектом (с учётом эпических)
# ---------------------------------------------------------------------------


def remove_monster_by_effect(
    game: Game, token_id: int
) -> MonsterRemoveResult:
    """Убирает монстра с поля эффектом («сбросьте/замените монстра»).

    Эпического монстра так убрать НЕЛЬЗЯ (только уроном). Урон
    (уменьшение здоровья) — отдельная механика, работает и для эпических.
    """
    monster = _find_monster(game, token_id)
    if monster.epic:
        raise CombatError("Эпического монстра нельзя убрать эффектом (только уроном)")
    _remove_monster(game, token_id)
    return MonsterRemoveResult(token_id=token_id)


def damage_monster(
    game: Game, token_id: int, amount: int
) -> MonsterDamageResult:
    """Наносит монстру урон (уменьшение здоровья). Работает и для эпических."""
    if amount <= 0:
        raise CombatError("Урон должен быть положительным")
    monster = _find_monster(game, token_id)
    monster.current_health = int(monster.current_health) + amount
    defeated = monster.current_health >= int(monster.toughness)
    if defeated:
        _remove_monster(game, token_id)
    else:
        _update_monster(game, monster)
    return MonsterDamageResult(
        token_id=token_id, damage=amount, defeated=defeated)
