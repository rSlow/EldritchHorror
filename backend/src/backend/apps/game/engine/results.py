"""Модели результатов игровых операций (вместо result-словарей).

Раньше результаты боя/реакций/продолжений были `dict[str, Any]`:
ключи — просто имена полей, опечатки ловились только в рантайме.
Теперь это pydantic-модели; на границе API/WebSocket они
сериализуются через `model_dump()`.

Лог применения эффектов — `list[EffectLogEntry]` (см. `log_models`).
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from apps.game.engine.log_models import EffectLogEntry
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
    log: list[EffectLogEntry] = Field(default_factory=list)


class EncounterOption(BaseModel):
    """Доступный контакт в локации сыщика."""

    model_config = ConfigDict(extra="allow")

    kind: str
    card_type: str = ""
    source: str = ""


class EncounterCardInfo(BaseModel):
    """Краткая информация о вытянутой карте контакта."""

    model_config = ConfigDict(extra="allow")

    id: int
    name: str = ""
    card_type: str = ""


class EncounterResult(BaseModel):
    """Результат розыгрыша контакта (`encounters.resolve_encounter`)."""

    model_config = ConfigDict(extra="allow")

    card: EncounterCardInfo
    text: str = ""
    zone: str | None = None
    log: list[EffectLogEntry] = Field(default_factory=list)
    effect_errors: list[str] = Field(default_factory=list)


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


class CombatAftermathResult(BaseModel):
    """Послебоевые шаги засады («если победили / в противном случае»).

    Поля: `monster_defeated` — исход боя; `applied` — были ли шаги;
    `log` — лог их применения.
    """

    model_config = ConfigDict(extra="allow")

    monster_defeated: bool = False
    applied: bool = False
    log: list[EffectLogEntry] = Field(default_factory=list)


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


class EffectRunError(BaseModel):
    """Ошибка применения эффекта карты (для результатов-агрегатов)."""

    model_config = ConfigDict(extra="allow")

    card_id: int | None = None
    source: str | None = None
    error: str = ""


class CardEffectRun(BaseModel):
    """Результат применения эффекта одной карты (`effect_hooks`)."""

    model_config = ConfigDict(extra="allow")

    applied: bool = False
    log: list[EffectLogEntry] = Field(default_factory=list)
    error: str | None = None


class InventoryTriggerResult(BaseModel):
    """Результат применения триггеров инвентаря (`effect_hooks`)."""

    model_config = ConfigDict(extra="allow")

    applied: list[int] = Field(default_factory=list)
    log: list[EffectLogEntry] = Field(default_factory=list)
    errors: list[EffectRunError] = Field(default_factory=list)


class ReckoningEntry(BaseModel):
    """Источник, чей on_reckoning-эффект применился (Расплата)."""

    model_config = ConfigDict(extra="allow")

    source: str
    card_id: int | None = None
    name: str | None = None
    player_id: int | None = None


class ReckoningResult(BaseModel):
    """Результат Расплаты (`effect_hooks.apply_reckoning`)."""

    model_config = ConfigDict(extra="allow")

    applied: list[ReckoningEntry] = Field(default_factory=list)
    log: list[EffectLogEntry] = Field(default_factory=list)
    errors: list[EffectRunError] = Field(default_factory=list)


class DoomResult(BaseModel):
    """Результат изменения безысходности (`mythos.modify_doom`)."""

    model_config = ConfigDict(extra="allow")

    doom: int
    awakened: bool = False
    delta: int = 0


class OmenResult(BaseModel):
    """Результат сдвига знамения (`mythos.advance_omen`)."""

    model_config = ConfigDict(extra="allow")

    omen: int
    symbol: str
    doom: int
    gates: int = 0


class GateResult(BaseModel):
    """Результат открытия врат (`mythos.open_gate`)."""

    model_config = ConfigDict(extra="allow")

    location_id: str
    symbol: str | None = None
    monster_token_id: int | None = None
    doom: int = 0


class SurgeResult(BaseModel):
    """Результат наплыва монстров (`mythos.monster_surge`)."""

    model_config = ConfigDict(extra="allow")

    symbol: str
    spawned: list[int] = Field(default_factory=list)
    gate: GateResult | None = None


class CluesResult(BaseModel):
    """Результат выкладывания улик (`mythos.place_clues`)."""

    model_config = ConfigDict(extra="allow")

    placed: list[str] = Field(default_factory=list)


class MythosCardInfo(BaseModel):
    """Карта Мифа, которую разыграли (id/имя/признак)."""

    model_config = ConfigDict(extra="allow")

    id: int
    name: str
    kind: str = ""
    symbols: list[str] = Field(default_factory=list)


class ResolveMythosResult(BaseModel):
    """Результат полного розыгрыша карты Мифа (`mythos.resolve_mythos`)."""

    model_config = ConfigDict(extra="allow")

    card: MythosCardInfo
    omen: OmenResult
    reckoning: ReckoningResult
    gates: list[GateResult] = Field(default_factory=list)
    surge: SurgeResult
    clues: CluesResult
    text: str = ""
    log: list[EffectLogEntry] = Field(default_factory=list)
    effect_errors: list[str] = Field(default_factory=list)


class HorrorCheckResult(BaseModel):
    """Результат проверки ужаса в бою."""

    model_config = ConfigDict(extra="allow")

    skill: str
    successes: int
    sanity_lost: int


class DamageCheckResult(BaseModel):
    """Результат проверки ущерба в бою."""

    model_config = ConfigDict(extra="allow")

    skill: str
    successes: int
    health_lost: int
    wounds_dealt: int


class FightResult(BaseModel):
    """Результат боя с одним монстром (`combat.fight_monster`)."""

    model_config = ConfigDict(extra="allow")

    token_id: int
    monster: str = ""
    horror: HorrorCheckResult | None = None
    damage: DamageCheckResult | None = None
    monster_defeated: bool = False
    investigator_defeated: bool = False
    effects: InventoryTriggerResult | None = None
    pending_reaction: PendingChoice | None = None


class MonsterDamageResult(BaseModel):
    """Результат урона монстру (`combat.damage_monster`)."""

    model_config = ConfigDict(extra="allow")

    token_id: int
    damage: int
    defeated: bool = False


class MonsterRemoveResult(BaseModel):
    """Результат удаления монстра эффектом (`remove_monster_by_effect`)."""

    model_config = ConfigDict(extra="allow")

    token_id: int
    removed: bool = True
