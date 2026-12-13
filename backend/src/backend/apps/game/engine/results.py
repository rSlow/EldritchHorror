"""Модели результатов игровых операций (вместо result-словарей).

Раньше результаты боя/реакций/продолжений были `dict[str, Any]`:
ключи — просто имена полей, опечатки ловились только в рантайме.
Теперь это pydantic-модели; на границе API/WebSocket они
сериализуются через `model_dump()`.

Лог применения эффектов (`log`) пока остаётся `list[dict]` — записи
лога будут отдельным этапом.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from apps.game.engine.state_models import PendingChoice


class ReactionResolveResult(BaseModel):
    """Результат разрешения ожидающего выбора (`reactions.resolve`).

    Поля:
    - `pending` — какой выбор разрешали (модель `PendingChoice`);
    - `applied` — применили ли выбор (`apply`);
    - `prevented` / `remaining` — защита и остаток потери (reaction);
    - `paid` — оплачена ли цена (optional);
    - `deferred` — заглушка передачи действия (grant);
    - `log` — лог применённых эффектов.
    """

    model_config = ConfigDict(extra="allow")

    pending: PendingChoice
    applied: bool
    prevented: int = 0
    remaining: int = 0
    paid: bool = False
    deferred: bool = False
    log: list[dict[str, Any]] = Field(default_factory=list)


class CombatCheckResult(BaseModel):
    """Результат проверки ущерба после реакции (ужас → ущерб)."""

    model_config = ConfigDict(extra="allow")

    skill: str
    successes: int
    health_lost: int
    wounds_dealt: int


class CombatResumeResult(BaseModel):
    """Результат продолжения боя после ответа на реакцию.

    Поля:
    - `token_id` — монстр; `stage` — где остановились;
    - `remaining_loss` — применённый остаток потери;
    - `sanity_lost` / `health_lost` — что именно потеряно на этом шаге;
    - `damage` — результат проверки ущерба (если продолжали после ужаса);
    - `monster_defeated` / `investigator_defeated` — итоги боя.
    """

    model_config = ConfigDict(extra="allow")

    token_id: int
    resumed: bool = True
    stage: Literal["horror", "damage"]
    remaining_loss: int
    monster_defeated: bool = False
    investigator_defeated: bool = False
    sanity_lost: int | None = None
    health_lost: int | None = None
    damage: CombatCheckResult | None = None


class EffectLossResult(BaseModel):
    """Результат применения остатка потери вне боя после реакции.

    `target_player_id` — кто терял; `event` — health_lost/sanity_lost;
    `remaining_loss` — сколько применили; `defeated` — выбыл ли сыщик.
    """

    model_config = ConfigDict(extra="allow")

    kind: Literal["effect_loss"] = "effect_loss"
    target_player_id: int
    event: str
    remaining_loss: int
    defeated: bool = False
