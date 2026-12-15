"""Прелюдии (Preludes): сетап партии и правила на всю партию.

Карты «Прелюдия» (41, `preludes.json`) выбираются хостом в лобби
(`Game.prelude`) и применяются при старте партии (`apply_configured_prelude`
→ `apply_prelude`): текст прелюдии разыгрывается как `on_start` («После
подготовки к игре …»), а её правила по триггерам (`on_omen`, `on_doom`,
`on_reckoning`) подключаются к событиям партии (`apply_prelude_trigger`).
`Game.state["prelude"]` — выбранная карта (`CardRef`: card_id/name).
"""

from __future__ import annotations

from apps.game.engine import effect_hooks, effects
from apps.game.engine.state import load_game_state, save_game_state
from apps.game.engine.state_models import CardRef
from apps.game.engine.triggers import EffectTrigger
from apps.game.models import Card, Game


def apply_prelude(game: Game, card: Card, *, rng=None):
    """Ставит прелюдию партии (`state.prelude`) и применяет сетап (`on_start`).

    В контексте `player_id` — ведущий сыщик («Ведущий сыщик …» —
    `target: "self"`). Возвращает `CardEffectRun` (или None, если
    эффекта нет).
    """
    state = load_game_state(game)
    state.prelude = CardRef(card_id=card.id, name=card.name)
    save_game_state(game, state)
    lead_id = getattr(game, "lead_investigator_id", None)
    if lead_id is None and state.investigators:
        lead_id = min(state.investigators)
    ctx = effects.EffectContext(
        player_id=int(lead_id) if lead_id is not None else None, rng=rng)
    return effect_hooks.apply_card_effect(
        game, card, player_id=0, trigger=EffectTrigger.ON_START,
        side=0, ctx=ctx)


def apply_configured_prelude(game: Game, *, rng=None):
    """Применяет выбранную в лобби прелюдию (`Game.prelude`), если она есть."""
    card = getattr(game, "prelude", None)
    if card is None:
        return None
    return apply_prelude(game, card, rng=rng)


def apply_prelude_trigger(game: Game, trigger, *, ctx=None):
    """Применяет эффект прелюдии партии по триггеру (on_omen/on_doom/...).

    Возвращает `CardEffectRun` или None (нет прелюдии/эффекта).
    """
    state = load_game_state(game)
    if state.prelude is None:
        return None
    card = Card.objects.filter(id=state.prelude.card_id).first()
    if card is None or not card.effect:
        return None
    if ctx is None:
        ctx = effects.EffectContext()
    return effect_hooks.apply_card_effect(
        game, card, player_id=0, trigger=trigger, side=0, ctx=ctx)
