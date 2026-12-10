"""Мост между сервисами/действиями и движком эффектов (effects.py).

Движок `effects.apply_effect` умеет применять DSL-эффект, но не знает,
КОГДА его вызывать и ОТКУДА брать карту. Этот модуль связывает триггеры
(см. docs/effects.md) с реальными событиями партии:

- `apply_card_effect` — применить эффект конкретной карты (по id) с
  учётом её текущей стороны (side) и передать source_card_id в ctx;
- `apply_inventory_trigger` — применить эффекты всех карт в инвентаре
  сыщика, у которых задан нужный триггер (например, on_rest, on_combat).

Модуль меняет Game.state в памяти (как и effects.py); сохранение и
broadcast — на стороне сервисов. Ошибки применения эффекта НЕ роняют
основное действие: они логируются в результат (поле "effect_errors"),
чтобы партия не «застревала» из-за кривой разметки.
"""

from __future__ import annotations

from typing import Any

from apps.game import effects
from apps.game.models import Card, Game
from apps.game.state import get_investigator_state

# Инвентарные «корзины», в которых могут лежать карты с эффектами
INVENTORY_BUCKETS = ("assets", "spells", "artifacts", "conditions")


def _trigger_of(effect: dict[str, Any] | None, side: int) -> str | None:
    """Возвращает trigger эффекта для указанной стороны (или None)."""
    if not effect:
        return None
    side_eff = effects._side_effect(effect, side)
    return side_eff.get("trigger")


def apply_card_effect(
    game: Game,
    card: Card,
    *,
    player_id: int,
    trigger: str | None = None,
    side: int = 0,
    ctx: dict[str, Any] | None = None,
    loss_guard: Any = None,
) -> dict[str, Any]:
    """Применяет эффект конкретной карты.

    - `trigger` — если задан, эффект применяется только когда trigger
      стороны совпадает (защита от случайного вызова не в тот момент).
    - `side` — активная сторона карты (0 лицо, 1 оборот).
    - `ctx` — контекст применения; дополняется player_id и
      source_card_id (нужно для flip_self/discard_self).

    Возвращает {"applied": bool, "log": [...], "error": str|None}.
    """
    effect = card.effect or {}
    if not effect:
        return {"applied": False, "log": [], "error": None}

    if trigger is not None and _trigger_of(effect, side) != trigger:
        return {"applied": False, "log": [], "error": None}

    full_ctx = dict(ctx or {})
    full_ctx.setdefault("player_id", player_id)
    full_ctx["source_card_id"] = card.id
    if loss_guard is not None:
        full_ctx["loss_guard"] = loss_guard

    try:
        result = effects.apply_effect(game, effect, full_ctx, side=side)
    except effects.EffectError as e:
        return {"applied": False, "log": [], "error": str(e)}
    return {"applied": result["applied"], "log": result["log"], "error": None}


def apply_inventory_trigger(
    game: Game,
    player_id: int,
    trigger: str,
    *,
    ctx: dict[str, Any] | None = None,
    loss_guard: Any = None,
) -> dict[str, Any]:
    """Применяет эффекты всех карт инвентаря сыщика с данным триггером.

    Например, `trigger="on_rest"` — пассивные эффекты состояний/активов,
    срабатывающие при отдыхе. Для каждой карты берётся её текущая сторона
    (item["side"], по умолчанию 0).

    Возвращает {"applied": [card_id, ...], "log": [...], "errors": [...]}.
    """
    inv = get_investigator_state(game, player_id)
    if inv is None:
        return {"applied": [], "log": [], "errors": []}

    applied: list[int] = []
    log: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []

    inventory = inv.get("inventory", {})
    for bucket in INVENTORY_BUCKETS:
        for item in list(inventory.get(bucket, [])):
            # Состояния могут храниться строкой (legacy) — пропускаем их,
            # пока формат не унифицирован (см. docs/backlog.md).
            if not isinstance(item, dict):
                continue
            card_id = item.get("card_id")
            if card_id is None:
                continue
            card = Card.objects.filter(id=card_id).first()
            if not card or not card.effect:
                continue
            side = int(item.get("side", 0) or 0)
            if _trigger_of(card.effect, side) != trigger:
                continue
            res = apply_card_effect(
                game, card, player_id=player_id, trigger=trigger,
                side=side, ctx=ctx, loss_guard=loss_guard,
            )
            if res["error"]:
                errors.append({"card_id": card_id, "error": res["error"]})
            elif res["applied"]:
                applied.append(card_id)
                log.extend(res["log"])

    return {"applied": applied, "log": log, "errors": errors}


def apply_reckoning(
    game: Game,
    *,
    rng: Any = None,
) -> dict[str, Any]:
    """Расплата: применяет эффекты on_reckoning всех источников на поле.

    По правилам в фазе Мифа (шаг «Расплата») срабатывает всё с красным
    значком: монстры на поле, Древний, слухи/процессы, а также карты в
    инвентаре сыщиков (активы, уникальные активы, заклинания — включая
    ауры, артефакты, состояния).
    Для каждого источника берётся его карта (Card.effect) и применяется
    сторона с trigger="on_reckoning".

    Возвращает {"applied": [источник...], "log": [...], "errors": [...]}.
    Меняет Game.state в памяти; сохранение/broadcast — в сервисе.
    """
    state = dict(game.state or {})
    applied: list[dict[str, Any]] = []
    log: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []

    def _run(card_id: int | None, *, source: str, ctx: dict[str, Any]) -> None:
        if card_id is None:
            return
        card = Card.objects.filter(id=card_id).first()
        if not card or not card.effect:
            return
        res = apply_card_effect(
            game, card, player_id=0, trigger="on_reckoning", side=0, ctx=ctx,
        )
        if res["error"]:
            errors.append({"source": source, "card_id": card_id,
                           "error": res["error"]})
        elif res["applied"]:
            applied.append({"source": source, "card_id": card_id,
                            "name": card.name})
            log.extend(res["log"])

    # 1) Монстры на поле (по card_id)
    for m in list(state.get("monsters", [])):
        _run(m.get("card_id"), source="monster", ctx={
            "rng": rng,
            "monster_token_id": m.get("token_id"),
            "location": m.get("location", ""),
        })

    # 2) Древний
    if game.ancient is not None:
        _run(game.ancient.id, source="ancient", ctx={"rng": rng})

    # 3) Слухи и процессы
    for key, source in (("rumors", "rumor"), ("processes", "process")):
        for entry in list(state.get(key, [])):
            _run(entry.get("card_id"), source=source, ctx={"rng": rng})

    # 4) Инвентарь сыщиков: активы, уникальные активы, заклинания
    #    (чары/ритуалы/ауры), артефакты, состояния — всё с on_reckoning
    for pid in list(state.get("investigators", {}).keys()):
        res = apply_inventory_trigger(
            game, int(pid), "on_reckoning", ctx={"rng": rng},
        )
        for cid in res["applied"]:
            applied.append({"source": "inventory", "card_id": cid,
                            "player_id": int(pid)})
        log.extend(res["log"])
        errors.extend(res["errors"])

    return {"applied": applied, "log": log, "errors": errors}
