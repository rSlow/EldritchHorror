"""Модели результатов игровых операций (вместо result-словарей).

Раньше результаты боя/реакций/продолжений были `dict[str, Any]`:
ключи — просто имена полей, опечатки ловились только в рантайме.
Теперь это pydantic-модели; на границе API/WebSocket они
сериализуются через `model_dump()`.

Лог применения эффектов — `list[EffectLogEntry]` (см. `log_models`).
"""

from __future__ import annotations

from typing import Any, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field

from apps.game.engine.dice import CheckResult
from apps.game.engine.log_models import EffectLogEntry


class ResultBase(BaseModel):
    """База результатов движка (JSON для сервисов/API).

    `extra="allow"` — переходный период: разметка/тесты/клиенты могут
    передавать дополнительные поля без потери. Все результаты наследуются
    от этой базы, чтобы конфиг задавался в одном месте.
    """

    model_config = ConfigDict(extra="allow")
from apps.game.engine.state_models import PendingChoice

# Тип для аннотации `from_check` (cls → наследник CheckSummary).
T = TypeVar("T", bound="CheckSummary")


class CheckSummary(ResultBase):
    """Итог проверки навыка (единая модель для действий, боя и т.п.).

    Собирается из `dice.CheckResult` через `from_check`. `clues_spent` —
    сколько улик реально потрачено на перебросы кубиков (единственное
    место в результатах, где объявлено это поле; боевые результаты
    наследуются от `CheckSummary`).
    """

    skill: str = ""
    dice_count: int = 0
    successes: int = 0
    rolls: list[int] = Field(default_factory=list)
    passed: bool | None = None
    clues_spent: int = 0

    @classmethod
    def from_check(cls: type[T], check: CheckResult, **extra: Any) -> T:
        """Собирает итог проверки из `dice.CheckResult`.

        `extra` — дополнительные поля результата-наследника (например,
        `sanity_lost` у проверки ужаса).
        """
        return cls(
            skill=check.skill,
            dice_count=check.dice_count,
            successes=check.successes,
            rolls=list(check.rolls),
            passed=check.passed,
            clues_spent=check.clues_spent,
            **extra,
        )


class ReactionResolveResult(ResultBase):
    """Результат разрешения ожидающего выбора (`reactions.resolve`).

    Поля:
    - `pending` — какой выбор разрешали (модель `PendingChoice`);
    - `applied` — применили ли выбор (`apply`);
    - `prevented` / `remaining` — защита и остаток потери (reaction);
    - `paid` — оплачена ли цена (optional);
    - `deferred` — заглушка передачи действия (grant);
    - `log` — лог применённых эффектов.
    """

    pending: PendingChoice
    applied: bool
    prevented: int = 0
    remaining: int = 0
    paid: bool = False
    deferred: bool = False
    log: list[EffectLogEntry] = Field(default_factory=list)
    # kind="check_reroll": итог проверки после завершения (если выбор
    # перебросов завершён; None — поставлен следующий вопрос).
    check: CheckSummary | None = None


class EncounterOption(ResultBase):
    """Доступный контакт в локации сыщика."""

    kind: str
    card_type: str = ""
    source: str = ""


class EncounterCardInfo(ResultBase):
    """Краткая информация о вытянутой карте контакта."""

    id: int
    name: str = ""
    card_type: str = ""


class EncounterResult(ResultBase):
    """Результат розыгрыша контакта (`encounters.resolve_encounter`).

    `card` — вытянутая карта (None — контакт заменён засадой, 3100
    «Тщательно оберегаемые секреты»); `ambushed` — вместо контакта монстр
    напал из засады (контакт разыгрывается после победы).
    """

    card: EncounterCardInfo | None = None
    text: str = ""
    zone: str | None = None
    ambushed: bool = False
    log: list[EffectLogEntry] = Field(default_factory=list)
    effect_errors: list[str] = Field(default_factory=list)


class CombatCheckResult(CheckSummary):
    """Результат проверки ущерба после реакции (ужас → ущерб)."""

    health_lost: int = 0
    wounds_dealt: int = 0


class CombatResumeResult(ResultBase):
    """Результат продолжения боя после ответа на реакцию.

    Поля:
    - `token_id` — монстр; `stage` — где остановились;
    - `remaining_loss` — применённый остаток потери;
    - `sanity_lost` / `health_lost` — что именно потеряно на этом шаге;
    - `damage` — результат проверки ущерба (если продолжали после ужаса);
    - `monster_defeated` / `investigator_defeated` — итоги боя.
    """

    token_id: int
    resumed: bool = True
    stage: Literal["horror", "damage"]
    remaining_loss: int
    monster_defeated: bool = False
    investigator_defeated: bool = False
    sanity_lost: int | None = None
    health_lost: int | None = None
    damage: CombatCheckResult | None = None
    defeat_effects: "CardEffectRun | None" = None
    ability_effects: list["CardEffectRun"] = Field(default_factory=list)
    # Бой снова приостановлен (выбор способности монстра), контакт не завершён
    pending_reaction: "PendingChoice | None" = None


class CombatAftermathResult(ResultBase):
    """Послебоевые шаги засады («если победили / в противном случае»).

    Поля: `monster_defeated` — исход боя; `applied` — были ли шаги;
    `log` — лог их применения.
    """

    monster_defeated: bool = False
    applied: bool = False
    log: list[EffectLogEntry] = Field(default_factory=list)


class EffectLossResult(ResultBase):
    """Результат применения остатка потери вне боя после реакции.

    `target_player_id` — кто терял; `event` — health_lost/sanity_lost;
    `remaining_loss` — сколько применили; `defeated` — выбыл ли сыщик.
    """

    kind: Literal["effect_loss"] = "effect_loss"
    target_player_id: int
    event: str
    remaining_loss: int
    defeated: bool = False


class EffectRunError(ResultBase):
    """Ошибка применения эффекта карты (для результатов-агрегатов)."""

    card_id: int | None = None
    source: str | None = None
    error: str = ""


class CardEffectRun(ResultBase):
    """Результат применения эффекта одной карты (`effect_hooks`)."""

    applied: bool = False
    log: list[EffectLogEntry] = Field(default_factory=list)
    error: str | None = None


class InventoryTriggerResult(ResultBase):
    """Результат применения триггеров инвентаря (`effect_hooks`)."""

    applied: list[int] = Field(default_factory=list)
    log: list[EffectLogEntry] = Field(default_factory=list)
    errors: list[EffectRunError] = Field(default_factory=list)


class ReckoningEntry(ResultBase):
    """Источник, чей on_reckoning-эффект применился (Расплата)."""

    source: str
    card_id: int | None = None
    name: str | None = None
    player_id: int | None = None


class ReckoningResult(ResultBase):
    """Результат Расплаты (`effect_hooks.apply_reckoning`)."""

    applied: list[ReckoningEntry] = Field(default_factory=list)
    log: list[EffectLogEntry] = Field(default_factory=list)
    errors: list[EffectRunError] = Field(default_factory=list)


class DoomResult(ResultBase):
    """Результат изменения безысходности (`mythos.modify_doom`)."""

    doom: int
    awakened: bool = False
    delta: int = 0


class OmenResult(ResultBase):
    """Результат сдвига знамения (`mythos.advance_omen`)."""

    omen: int
    symbol: str
    doom: int
    gates: int = 0


class GateResult(ResultBase):
    """Результат открытия врат (`mythos.open_gate`)."""

    location_id: str
    symbol: str | None = None
    monster_token_id: int | None = None
    doom: int = 0


class SurgeResult(ResultBase):
    """Результат наплыва монстров (`mythos.monster_surge`)."""

    symbol: str
    spawned: list[int] = Field(default_factory=list)
    gate: GateResult | None = None


class CluesResult(ResultBase):
    """Результат выкладывания улик (`mythos.place_clues`).

    `pending_ids` — id `pending kind="location"` для ведущего, если
    жетонов улик не осталось и локацию выбирает ведущий.
    """

    placed: list[str] = Field(default_factory=list)
    pending_ids: list[str] = Field(default_factory=list)


class MythosCardInfo(ResultBase):
    """Карта Мифа, которую разыграли (id/имя/признак)."""

    id: int
    name: str
    kind: str = ""
    symbols: list[str] = Field(default_factory=list)


class ResolveMythosResult(ResultBase):
    """Результат полного розыгрыша карты Мифа (`mythos.resolve_mythos`)."""

    card: MythosCardInfo
    omen: OmenResult
    reckoning: ReckoningResult
    gates: list[GateResult] = Field(default_factory=list)
    surge: SurgeResult
    clues: CluesResult
    text: str = ""
    log: list[EffectLogEntry] = Field(default_factory=list)
    effect_errors: list[str] = Field(default_factory=list)


class HorrorCheckResult(CheckSummary):
    """Результат проверки ужаса в бою (итог проверки + потеря рассудка)."""

    sanity_lost: int = 0


class DamageCheckResult(CheckSummary):
    """Результат проверки ущерба в бою (итог проверки + потеря/раны)."""

    health_lost: int = 0
    wounds_dealt: int = 0


class FightResult(ResultBase):
    """Результат боя с одним монстром (`combat.fight_monster`)."""

    token_id: int
    monster: str = ""
    horror: HorrorCheckResult | None = None
    damage: DamageCheckResult | None = None
    monster_defeated: bool = False
    investigator_defeated: bool = False
    effects: InventoryTriggerResult | None = None
    pending_reaction: PendingChoice | None = None
    defeat_effects: CardEffectRun | None = None
    ability_effects: list[CardEffectRun] = Field(default_factory=list)
    skipped_damage: bool = False


class MonsterDamageResult(ResultBase):
    """Результат урона монстру (`combat.damage_monster`)."""

    token_id: int
    damage: int
    defeated: bool = False


class MonsterRemoveResult(ResultBase):
    """Результат удаления монстра эффектом (`remove_monster_by_effect`)."""

    token_id: int
    removed: bool = True


# CombatResumeResult.defeat_effects ссылается на CardEffectRun, определённый
# ниже в файле (прямая ссылка до объявления не резолвится).
CombatResumeResult.model_rebuild()


class MysteryResult(ResultBase):
    """Результат продвижения тайны (`mysteries.advance_mystery`).

    `progress`/`target` — прогресс активной тайны и её порог (если
    задан); `solved` — тайна разгадана этим шагом; `solved_count` /
    `required` — разгадано всего и нужно для победы (из листа Древнего);
    `victory` — сыщики победили (разгадано `required` тайн);
    `is_final` — это последняя тайна (после пробуждения Древнего);
    `skipped` — причина, по которой шаг ничего не сделал.
    """

    card_id: int | None = None
    name: str = ""
    progress: int = 0
    target: int | None = None
    solved: bool = False
    solved_count: int = 0
    required: int = 3
    victory: bool = False
    is_final: bool = False
    # Приключение вместо тайны (Ми-го 117: «Вместо того чтобы открыть новую
    # тайну, откройте и разыграйте карту приключений «Дыра во вселенной — I»).
    adventure_card_id: int | None = None
    adventure_name: str = ""
    adventure_stage: str = ""
    adventure_elder_tokens: int = 0
    skipped: str | None = None


class DisasterResult(ResultBase):
    """Результат розыгрыша карты бедствия (`disasters.play_disaster`).

    `card_id`/`name` — вытянутая карта бедствия; `log`/`errors` — лог и
    ошибки применения её эффекта; `skipped` — причина, по которой карта
    не разыграна (нет колоды/пуста колода).
    """

    card_id: int | None = None
    name: str = ""
    log: list[EffectLogEntry] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    skipped: str | None = None
