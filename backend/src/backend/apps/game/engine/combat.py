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

from apps.game.engine.dice import roll_check
from apps.game.models import Game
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
from apps.game.engine.state import effective_skill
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
    if current is not None and current.kind == "combat":
        victory_steps = list(current.victory_steps)
        otherwise_steps = list(current.otherwise_steps)
    # Берём первую доступную реакцию (Этап 1: одна реакция за раз)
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
) -> FightResult:
    """Проводит бой сыщика с одним монстром.

    Порядок:
    1. Проверка ужаса (если задана): недостача → потеря рассудка.
    2. Проверка ущерба (если задана): недостача → потеря здоровья;
       каждый успех → рана монстру.
    3. Раны >= toughness → монстр побеждён (убирается с поля).

    Возвращает подробный результат боя.
    """
    inv = _inv(game, player_id)
    monster = _find_monster(game, token_id)

    if monster.location_id != inv.location_id:
        raise CombatError("Монстр не в вашей локации")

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

    # 1. Проверка ужаса
    horror = monster.horror
    if horror:
        check = roll_check(
            effective_skill(inv, horror.skill),
            modifier=horror.modifier,
            skill=horror.skill,
            rng=rng,
        )
        loss = check.shortfall(horror.amount)
        result.horror = HorrorCheckResult(
            skill=horror.skill,
            successes=check.successes,
            sanity_lost=loss,
        )
        if loss:
            # Реакция «защитить от потери рассудка»? Тогда пауза.
            pending = _maybe_pause_for_reaction(
                game, player_id, "sanity_lost", loss,
                monster_token_id=token_id,
                resume={"kind": "combat", "stage": "horror",
                        "token_id": token_id, "loss": loss},
            )
            if pending is not None:
                _save_inv(game, player_id, inv)
                result.pending_reaction = pending
                return result
            inv.sanity = max(0, inv.sanity - loss)
        if inv.sanity <= 0:
            inv.defeated = True
            result.investigator_defeated = True
            _finalize_ambush(game, token_id)
            _save_inv(game, player_id, inv)
            return result

    # 2. Проверка ущерба
    damage = monster.damage
    if damage:
        check = roll_check(
            effective_skill(inv, damage.skill),
            modifier=damage.modifier,
            skill=damage.skill,
            rng=rng,
        )
        loss = check.shortfall(damage.amount)
        result.damage = DamageCheckResult(
            skill=damage.skill,
            successes=check.successes,
            health_lost=loss,
            wounds_dealt=check.successes,
        )
        if loss:
            # Реакция «защитить от потери здоровья»? Тогда пауза.
            # Раны монстру уже начислены (успехи), но потерю здоровья
            # применяем после ответа игрока.
            monster.current_health = int(monster.current_health) + check.successes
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
        else:
            # Каждый успех — рана монстру
            monster.current_health = int(monster.current_health) + check.successes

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
        result.sanity_lost = remaining_loss
        if inv.sanity <= 0:
            inv.defeated = True
            result.investigator_defeated = True
            _finalize_ambush(game, token_id)
            _save_inv(game, player_id, inv)
            return result
        # После ужаса — проверка ущерба (если у монстра есть damage)
        monster = _find_monster(game, token_id)
        damage = monster.damage
        if damage:
            # Продолжаем с проверки ущерба (без повторного ужаса)
            return _continue_damage_phase(game, player_id, inv, monster, result)

    elif stage == "damage":
        if remaining_loss:
            inv.health = max(0, inv.health - remaining_loss)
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
    """Проверка ущерба после реакции на ужас (без повторного ужаса)."""
    damage = monster.damage
    check = roll_check(
        effective_skill(inv, damage.skill),
        modifier=damage.modifier,
        skill=damage.skill,
    )
    loss = check.shortfall(damage.amount)
    monster.current_health = int(monster.current_health) + check.successes
    result.damage = CombatCheckResult(
        skill=damage.skill,
        successes=check.successes,
        health_lost=loss,
        wounds_dealt=check.successes,
    )
    if loss:
        inv.health = max(0, inv.health - loss)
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
    """Применяет `on_defeat` монстра («Победив этого монстра…»).

    Возвращает `CardEffectRun`, если эффект размечен (применён или с
    ошибкой), иначе None.
    """
    from apps.game.engine import effect_hooks

    res = effect_hooks.apply_monster_defeat(
        game, monster, player_id=player_id, rng=rng)
    if res.applied or res.error:
        return res
    return None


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
