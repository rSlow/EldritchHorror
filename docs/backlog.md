# Отложенные задачи (backlog)

> Идеи и рефакторинги, которые решили НЕ делать сейчас. Не забыть вернуться.

## Случайные локации: банк жетонов улик и стопка жетонов врат

**Статус:** отложено (решили делать позже).

По правилу «Случайные локации» локацию определяет **жетон улики** из
банка (сбросить один, посмотреть локацию на лицевой стороне); если жетонов
не осталось — локацию выбирает ведущий. Врата открываются туда, куда
указывает **жетон врат** из стопки.

Сейчас в state этого НЕТ: улики в инвентаре — счётчики, на поле —
`clues_on_board` с известной локацией; для врат есть только флаг
`state.gates_exhausted`. Поэтому `open_gate` с `random_location` —
упрощение: равномерно случайная локация без врат
(`mythos._open_random_gate`), а при отсутствии кандидатов шаг пишет лог и
ничего не делает (выбор ведущего не реализован).

Что нужно: модель банка жетонов улик (лицо → локация) и стопки/сброса
жетонов врат (лицо → локация + знак), парсер компонентов, и
`random_location`/`open_gate` по правилам.

## «Ночной призрак» (3626): выбор соседней локации

**Статус:** ВЫПОЛНЕНО (14.12.2026).

Механизм выбора локации сделан: операция `choose_location` ставит
`pending_choice(kind="location")` с вариантами (соседние локации по карте
мира) и отложенными шагами; ответ — `POST /games/{code}/reaction` с
`location`. Ссылки `$ctx.*` в отложенных шагах привязываются к значениям
в момент постановки (`effects.bind_ctx`), `$choice.location` подставляется
при ответе. Карта 3626 размечена (обе ветки: выбор соседней локации /
движение монстра на 2 к ближайшему сыщику).

Упрощение: если в локации несколько сыщиков, двигается/задерживается
один — с наименьшим `player_id` (по правилам выбирает группа).

## Очередь отложенных выборов (один `pending_choice`)

**Статус:** отложено.

В `Game.state` хранится ровно один `pending_choice` (реакция/optional/
бой/выбор). Если в одной Расплате сразу несколько эффектов требуют
ответа игрока (несколько засад, бой + выбор), второй выбор не ставится —
операции пишут это в лог и пропускают. Нужна очередь `pending_choices`
(список) и последовательное разрешение, иначе часть эффектов теряется.

## Награда за победу над монстром (`on_defeat`)

**Статус:** ВЫПОЛНЕНО (14.12.2026) для выразимых карт.

- Триггер `on_defeat`; хук `effect_hooks.apply_monster_defeat`.
- Срабатывает при победе в боевом контакте (урон ≥ стойкость), в т.ч.
  после продолжения боя после реакции; `player_id` — победитель.
- Результаты: `FightResult.defeat_effects` / `CombatResumeResult.defeat_effects`.
- Размечены: `3613` (Топор), `3619` (+1 рассудок), `3624` (optional:
  сбросить «Проклятие»).

Осталось (нужны новые возможности):
- `3614` «возьмите 1 артефакт» — нужен розыгрыш из колоды артефактов
  (см. ниже «Колоды активов/артефактов»);
- `3610`/`3602`/`3621` — выбор монстра/перемещение/запрет контакта
  (сложные многошаговые эффекты), пока не размечены.
- `3628` Вампир — не `on_defeat`, а реакция в бою (лечение при
  провале проверки и живом монстре) — отдельный хук.

## Боевые способности монстров (проверки ужаса/ущерба)

**Статус:** частично ВЫПОЛНЕНО (14.12.2026): автоматические способности.

Сделано:
- триггеры `on_horror_fail`/`on_horror_success`/`on_damage_fail`/
  `on_damage_success` (до потери; `prevent_loss` уменьшает потерю),
  `on_health_lost`/`on_sanity_lost` (после потери и сохранения);
- `skip_damage` — пропуск проверки ущерба (`FightResult.skipped_damage`);
- `remove_monster` по успеху завершает бой победой (с `on_defeat`);
- `FightResult.ability_effects` / `CombatResumeResult.ability_effects`;
- размечены core-монстры: 3608 (Паранойя), 3625 (Проклятие), 3627
  (−1 здоровье), 3628 (пропуск Силы + лечение 2), 3902 (пропуск Силы),
  3904 (сброс актива).

Осталось:
- **выбор игрока** (3613: «можете сбросить актив-союзника вместо потери
  здоровья») — пауза боя с `pending_choice` + `resume` (как реакции);
- **подтип «Союзник»** у актива (`Card.subtype` → `CardItem`), чтобы
  сбрасывать именно союзника, а не любой актив (3904 тоже);
- успех «монстр побеждён» размечен синтетическим тестом; карты вроде
  3687 (fan) — по мере разметки дополнений.


У монстров на обороте есть способности, зависящие от **исхода проверки**
в бою. Они не сводятся к «потере здоровья»: проверка может быть любой
(Воля/Сила/Внимание/… по `MonsterCheck.skill`), а последствия —
произвольные.

Категории (по данным всех дополнений):

1. **«Если вы провалили проверку [Навык], …»** (14 карт): взять
   состояние, сбросить вещь/актив, задержаться, **не проходить проверку
   [Сила]**, потерять здоровье/рассудок, «монстр побеждён» (успех).
   Примеры: 3613, 3625 (Проклятие), 3627 (−1 здоровье), 3628/3902
   (не проходить Силу), 3666 (Затерян во времени), 3641/3669 (сброс вещи).
2. **«Вместо того, чтобы терять …»** (1 карта — 3613): смягчение потери
   выбором игрока (сбросить актив-союзника).
3. **«Если вы потеряли здоровье в результате проверки …»** (11 карт):
   реакция после потери (3628 — монстр восстанавливает 2 здоровья; и др.).

Предлагаемый дизайн:

- триггеры по фазе проверки (навык покрывается самим монстром):
  `on_horror_fail`, `on_horror_success`, `on_damage_fail`,
  `on_damage_success`, плюс после потери — `on_health_lost` /
  `on_sanity_lost`;
- автоматические эффекты (состояние, сброс предмета, `lose`,
  `heal_monster`, `remove_monster`) применяются сразу после проверки
  (для fail — ДО применения потери, чтобы `prevent_loss` мог её снять);
- «не проходить проверку [Сила]» — операция-флаг (`skip_damage`),
  которую `combat` читает из лога и пропускает проверку ущерба
  (`FightResult.skipped_damage`);
- «монстр побеждён» по успеху — `remove_monster`, затем обычный
  `on_defeat` и завершение контакта;
- **выбор игрока** (3613: сбросить союзника) — пауза боя с
  `pending_choice(kind="optional"|"reaction")` и `resume` боя (как
  реакции); нужен подтип «Союзник» у актива (`Card.subtype` сейчас не
  переносится в `CardItem`);
- результат боя — `FightResult.ability_effects` (лог применённых
  способностей).

Пока не реализовано; 3613-смягчение — часть этого дизайна.




**Статус:** отложено.

`gain_item` умеет выдать предмет по `card_id`/`card_external_id`, но не
«вытянуть случайный актив/артефакт из колоды» («возьмите 1 артефакт»,
`3614` Ми-го, награды за победу). В `Game.state` нет колод активов и
артефактов (есть только монстры/состояния/контакты/мифы).

Что нужно: колоды активов/артефактов в state (по дополнениям), натянутые
при старте, и режим `gain_item` без `card_id` — «взять верхнюю из
колоды» (с перемешиванием при исчерпании).

## Монстры: эффект «Когда этот монстр выкладывается на поле…»

**Статус:** ВЫПОЛНЕНО (14.12.2026) для базовой игры; остальные дополнения
— по мере разметки.

- Новый триггер `on_spawn` (`EffectTrigger.ON_SPAWN`).
- **Сторона карты может иметь несколько триггеров**: поле `extra`
  (`EffectSide.extra: list[ExtraEffect]`) — например, у монстра на
  обороте и `on_spawn`, и `on_reckoning` (`effect_models.side_trigger_steps`,
  `effects.apply_effect(..., trigger=...)`).
- Хук `effect_hooks.apply_monster_spawn` вызывается при реальной выкладке:
  `spawn_monster`, `mythos.open_gate`, `mythos.monster_surge`. **При
  засаде не вызывается** (правило «Засада»).
- Для «ведущий сыщик берёт …» в контексте передаётся `player_id`
  ведущего.
- Размечены core-монстры: 3603, 3604, 3607, 3609, 3615, 3617 (переезды),
  3624 (Проклятие ведущему).




## Рефакторинг: состояние партии → pydantic-модели (типизация)

**Статус:** ВЫПОЛНЕНО (состояние сыщика переведено на pydantic-модели;
`effects/actions/combat/reactions/effect_hooks/encounters` работают через
`InvestigatorState`; временный `isinstance(item, dict)` фикс убран).
Осталось: `Monster`/`TurnState`/`GameState` пока читаются как dict в
`mythos/phases` (не критично — доступ через модели там, где пишем).

**Мотивация (реальный баг).** `Game.state` — сырой JSON-dict, и формат
вложенных объектов задаётся вручную в разных местах. Это уже привело к
багу: состояния (`inventory["conditions"]`) в одних местах хранятся
**строкой** (`"Долг"`, `"Проклятие"` — `actions.py`, `_op_gain_condition`),
а в других — **dict** `{"card_id", "name", "side"}` (тесты
`test_effect_hooks.py`). Из-за этого `apply_inventory_trigger` падал с
`AttributeError: 'str' object has no attribute 'get'` на состояниях-строках
(эффекты состояний — Расплата, on_rest — не работали). Тесты не ловили,
т.к. сами клали состояния в «правильном» dict-формате, а продакшн — в
строковом. Временный фикс: `if not isinstance(item, dict): continue` в
`effect_hooks.apply_inventory_trigger`.

**Решение.** Перевести состояние на **pydantic-модели** (pydantic 2.14
уже есть через django-ninja). Хранение остаётся JSON в БД, но доступ —
через модели: `Model.model_validate(dict)` → работа → `model_dump()`.

Модели (файл `state_models.py`):
- `Inventory` — `assets/spells/artifacts/conditions: list[CardItem]`,
  `tickets: list[TicketItem]`, `clues: list[ClueItem]`,
  `focus: list[FocusItem]` (жетоны — списки, а не счётчики);
- `CardItem` — `card_id: int` (обязателен), `name: str`, `side: int = 0`
  (единый формат для активов/заклинаний/артефактов/СОСТОЯНИЙ);
- `ConditionCode` — enum кодов состояний (`debt`, `blessing`, `curse`, …),
  совпадает с `meta.code` в данных карт; состояния тянутся из колоды
  `state["condition_deck"]` по коду (`draw_condition`);
- `InvestigatorState` — `health/max_health/sanity/max_sanity`,
  `skills: dict[Skill, int]`, `skill_modifiers`, `inventory: Inventory`,
  `location`, `defeated`, `delayed`, флаги `local_actions_used` и т.п.;
- `Monster` — `token_id`, `card_id`, `name`, `location`, `toughness`,
  `current_health`, `horror`, `damage`, `epic`, `abilities`;
- `TurnState` — `phase`, `active_player_id`, `actions_done`, `passed`;
- `GameState` — корневая модель (investigators, monsters, gates, clues,
  doom, world, колоды, turn, ...).

**План (поэтапно, с зелёными тестами на каждом шаге):**
1. `state_models.py` с моделями + `model_config = ConfigDict(extra="allow")`
   (чтобы не терять неизвестные поля при миграции).
2. Хелперы в `state.py`: `get_inventory(inv) -> Inventory`,
   `save_inventory(inv, Inventory)`, `add_condition/remove_condition/
   has_condition` — единая точка записи состояний (dict-формат).
3. Заменить все места записи/чтения `conditions` на хелперы
   (`actions.py` Долг, `effects._op_gain_condition/_op_discard_condition`,
   условия `has_condition/no_condition/has_any_condition`).
4. Постепенно перевести `InvestigatorState`, `Monster`, `TurnState`,
   `GameState`; на каждом шаге — прогон тестов.
5. ~~Миграция старых партий~~ — не нужна: старых партий нет, формат
   строгий (строки-состояния без `card_id` отбрасываются).
6. Убрать временный `isinstance(item, dict)` фикс — СДЕЛАНО.

**Плюсы:** статическая проверка типов, единый формат, ловля таких багов
на входе, автодополнение, безопасная сериализация.

**Риски:** объёмный рефакторинг; делать поэтапно, тесты после каждого
шага; `extra="allow"` на переходный период.

## Рефакторинг: контекст эффектов `ctx` → класс `EffectContext`

**Статус:** ВЫПОЛНЕНО (13.12.2026) — см. «Итог реализации» в конце раздела.

**Проблема.** Контекст применения эффектов (`ctx`) сейчас — это
`dict[str, Any]`, который «гуляет» по всему коду: `effects.py`,
`effect_hooks.py`, `actions.py`, `combat.py`, `reactions.py`. Это
источник ошибок: опечатки в ключах (`"monster_token_id"` vs
`"monster_token"`), нет автодополнения, неявные контракты, легко
забыть ключ.

**Что содержит `ctx` сейчас:**
- `player_id`, `target_player_id` — кто действует / цель;
- `source_card_id` — карта-источник (для `flip_self`/`discard_self`);
- `monster_token_id`, `location`, `choice` — контекст события;
- `rng` — генератор случайных чисел (для тестов);
- `successes` — успехи проверки (для отката карт);
- `prevented` — накопленная защита (реакции);
- `loss_guard` — колбэк (гибрид реакций вне боя);
- `self` — ссылка на карту.

Важно: `ctx` **мутируется** по ходу (`ctx["successes"] = ...`,
`ctx["prevented"] += ...`), а `apply_effect` делает `ctx = dict(ctx or {})`
(копию) — мутации внутри эффекта не видны снаружи (кроме читаемых из лога).

**Предлагаемое решение.** Ввести `@dataclass EffectContext` в `effects.py`:

```python
@dataclass
class EffectContext:
    player_id: int
    target_player_id: int | None = None
    source_card_id: int | None = None
    monster_token_id: int | None = None
    location: str = ""
    choice: dict | None = None
    rng: Any = None
    successes: int | None = None
    prevented: int = 0
    loss_guard: Callable | None = None
    self: dict | None = None
```

**Плюсы:** автодополнение, проверка типов, опечатки ловятся статически,
явный контракт, `_resolve("$ctx.x")` через `getattr`.

**Риски/нюансы:**
- `ctx` НЕ сериализуется в `Game.state` (живёт только в памяти во время
  применения эффекта) → dataclass безопасен, в JSON не пишется.
- `rng` и `loss_guard` — несериализуемые объекты, но и не сериализуются.
- Объём правок: `effects.py` (~30 мест), `effect_hooks.py`, `actions.py`,
  `combat.py`, `reactions.py`, тесты.
- `_resolve` работает с `$ctx.x` — переписать на `getattr`.
- Обратная совместимость: `apply_effect(game, effect, ctx)` принимает dict
  из тестов/сервисов.

**Рекомендованный безопасный путь (когда возьмёмся):**
1. Ввести `EffectContext` (dataclass) в `effects.py`.
2. `apply_effect`/`apply_steps` принимают `EffectContext | dict | None`;
   внутри — `ctx = EffectContext.from_any(ctx)` (dict конвертируется).
   Так все существующие вызовы и тесты работают без изменений.
3. Внутри движка — обращаться через атрибуты (`ctx.player_id`),
   `_resolve` — через `getattr`.
4. Постепенно перевести `effect_hooks`/`actions`/`combat`/`reactions`
   на передачу `EffectContext` (или оставить dict — конвертация авто).

**Открытый вопрос:** `loss_guard` и `rng` — оставить полями контекста
(проще) или вынести в отдельные параметры функций (чище, но больше
правок сигнатур).

**Итог реализации (13.12.2026).** Введена pydantic-модель
`effects.EffectContext` (не dataclass: в проекте «модели» — pydantic,
плюс валидация dict на входе). Поля: `player_id`, `target_player_id`,
`source_card_id`, `monster_token_id`, `location`, `zone`, `choice`,
`rng`, `successes`, `prevented`, `loss_guard`, `resume`, `die`,
`mythos_kind`, `self`; `extra="allow"` — для динамических ключей
(`nearest_location` с `store_as`). `EffectContext.from_any()` валидирует
dict и копирует модель (изоляция мутаций, как раньше `dict(ctx)`).
- Движок: `apply_effect`/`apply_steps`/`evaluate_condition` принимают
  `EffectContext | dict | None`; все обработчики работают через
  атрибуты (`ctx.player_id`, `ctx.loss_guard`, …); `_resolve("$ctx.x")`
  читает поля через `getattr` (включая extra).
- Вызывающий код собирает модель: `effect_hooks` (заодно
  `apply_reckoning` переведён с `state["monsters"]` на `GameState`),
  `actions` (do_rest/do_acquire/do_special), `combat`, `reactions`,
  `encounters`, `mythos`.
- Тесты: `test_effects.EffectContextTests` (+8); старые тесты с
  dict-контекстом работают без изменений. Всего **307 тестов**.
- Сделано следом (13.12.2026): `pending_choice`/`pending_reaction` →
  `state_models.PendingChoice` + `reactions.ReactionOption`; payload
  действий → модели (`actions.py` + дискриминированный union `ActionIn`
  в API); коллекции state — типизированные ключи
  (`dict[int, InvestigatorState]`, `dict[EncounterDeck, Deck]`).
  Осталось: `choice` и `result`-словари, а главное — DSL
  эффектов (см. раздел ниже).

## Улика на карте контакта и «после боя» для засады

**Статус:** ВЫПОЛНЕНО (14.12.2026). Все core-контакты с поисковой
уликой и засадой размечены.

Сделано:
- `op=take_clue` — «получите эту улику» берёт жетон **с поля** в локации
  сыщика (не из банка);
- `op=move_clue` — «переместите эту улику в ближайшее море/глушь»:
  `nearest_location` умеет искать по **типу локации** (city/wild/sea) и
  отдаёт список равноудалённых (`store_ties_as`), `choose_location`
  спрашивает игрока только при равенстве;
- `place_clue` может положить несколько улик в локацию (по справочнику
  лицо жетона при выкладывании в конкретную локацию игнорируется);
- **исходы боя**: у `ambush` есть `victory_steps`/`otherwise_steps`;
  они хранятся в `pending(kind="combat")`, переживают паузу на реакцию
  и применяются, когда контакт завершён (`aftermath` в ответе `/fight`);
- **`optional`**: цена-предмет (`cost.item_type`), ветка отказа `else`
  («В противном случае …»), при нехватке цены else срабатывает сразу;
  выбор игрока (какой предмет сбросить и т.п.) — `choice` в `/reaction`;
- **`close_gate`** — сброс врат с поля (в т.ч. «на свой выбор» через
  `$choice.gate_location`);
- ожидание снимается ДО применения шагов ответа — новые pending
  (например, `ambush` в ветке «иначе») не теряются;
- размечены контакты `2009`, `2015`, `2017`, `2019`, `2020`, `2021`,
  `2023`, `2024`, `2025`, `2029`, `2032` — все зоны полностью.

Нюанс для UI: выбор предмета/врат/монстра передаётся клиентом в
`choice` (`card_id`, `gate_location`, `monster_token_id`); без него
работают детерминированные запасные варианты (последний предмет,
локация события).

## Рефакторинг: строковые «магические» значения → Enum

**Статус:** частично ВЫПОЛНЕНО (14.12.2026):
- `EffectTrigger` — enum, все вызовы через него (`triggers.py`);
- `Skill(str, Enum)` — навыки в `state_models`; DSL (`check`,
  `modify_skill`, условие `skill_at_least`) и `MonsterCheck.skill`
  типизированы, опечатка — ошибка валидации (`use_enum_values` оставляет
  строки в JSON); `state.SKILL_NAMES` выводится из enum;
- `ConditionCode` — enum уже был; DSL `gain_condition.code` теперь
  `ConditionCode | None` (49 кодов, совпадает с данными);
- `Card.CardType` — расширен до реальных значений (добавлены `Монстр`,
  `Эпический монстр`, `Артефакт`, `Уникальный актив`); сравнения
  «эпический монстр» и фильтр `card_type="Монстр"` — через enum.

Осталось: `LocationType` (city/wild/sea — одно сравнение в `actions`),
`Phase` (константы-строки в `phases.py`), централизовать типы предметов
(`ItemType` уже Literal в DSL, но словари bucket'ов дублируются в
`effects`/`effect_hooks`/`reactions`). Зоны контактов (`Город/Глушь/Море`)
валидировать нельзя — это данные карты (могут быть именами локаций).

**Проблема.** В коде много «магических» строк, которые легко опечатать
и которые не проверяются статически. Примеры:
- коды колод контактов (`"america"`, `"general"`, `"otherworld"`, ...) —
  уже вынесены в `EncounterDeck(str, Enum)` в `state.py`, но в других
  местах могут остаться строки;
- типы локаций (`"city"`, `"wild"`, `"sea"`) — в `world.py` и `encounters.py`;
- `card_type` карт (`"Контакт в Америке"`, `"Лист Древнего"`, ...);
- триггеры эффектов (`"on_rest"`, `"on_combat"`, `"on_encounter"`, ...);
- фазы (`"action"`, `"encounter"`, `"mythos"`, ...);
- навыки (`"Знания"`, `"Воля"`, ...) — есть `SKILL_NAMES`, но не Enum.

**Что сделать.** Пройтись по коду и заменить повторяющиеся строковые
константы на `str, Enum` (или `TextChoices`, где это поле модели):
- `LocationType(str, Enum)` — city/wild/sea;
- `CardType` — уже есть в модели, использовать его значения;
- `EffectTrigger(str, Enum)` — триггеры из `docs/effects.md`; ✅ сделано (`triggers.py`);
- `Phase(str, Enum)` — фазы партии;
- `Skill(str, Enum)` — навыки.

**Плюсы:** автодополнение, ловля опечаток, единый источник истины,
проще рефакторить.

**Риски:** значения должны оставаться строками (JSON/БД), поэтому
наследоваться от `str`; не ломать существующие сравнения со строками.

## Связи локаций (соседство и пути)

**Статус:** отложено (обсуждено при работе над фазой контактов).

**Проблема.** Для перемещения сыщиков нужно знать, какие локации
соседние и какими путями соединены (местный путь, поезд, корабль).
На arkham.town/eh/world этих связей в данных НЕТ — только координаты
локаций (`data-x`/`data-y`) и текст правил. Соседство — статичная
информация с карты мира.

**Решение.** Статический справочник связей (например,
`backend/data/world_links.json` или прямо в `world.py`):
для каждой локации — список соседей с типом пути:
```jsonc
{
  "Аркхэм": [
    {"to": "Кингспорт", "path": "local"},
    {"to": "Нью-Йорк", "path": "train"}
  ],
  ...
}
```
Типы путей: `local` (местный), `train` (поезд), `ship` (корабль).

**Интеграция:**
- при старте класть связи в `state` (как `world`);
- `move` проверяет соседство (по местному пути — без билета);
- билеты (поезд/корабль) — знать, куда ведут пути;
- «Антарктида основного поля ↔ база Мискатоникской экспедиции» —
  местный путь (см. правила).

**Нюансы:**
- Данные задаются вручную по карте мира → нужна сверка.
- Боковые поля (Египет, Мир грёз, Антарктида) — свои связи внутри поля
  + точки входа с основного поля (порталы в Мир грёз, путь в Антарктиду).

## Локации: хранить по id, а не по имени

**Статус:** ВЫПОЛНЕНО (13.12.2026).

**Итог.** В state везде `location_id` (стабильный id): поля
`InvestigatorState`/`Monster`/`Gate`/`ClueOnBoard`/`ClueItem`/
`Expedition`/`Ruins`/`OngoingCard`. `GameState.world` — индекс по id
(`WorldLocation.name` для UI). Хелперы `resolve_location_id`/
`location_name` (`state.py`) — перевод имя↔id на границе
(API/разметка/логи). JSON-ключ в state — только `location_id`:
легаси-ключ `location`, алиасы и нормализация имён удалены (старых
партий нет). `actions`/`encounters`/`effects`/`mythos`/`combat`
— на id; разметка эффектов может использовать имена (резолвятся).

**Проблема.** В `state` локации хранятся по ИМЕНИ (`"Аркхэм"`), а граф
путей (`paths`) и `world` — по `id`. Поэтому в `actions.py` идёт
постоянный перевод имя↔id:
```python
world = load_game_state(game).world
old_id = (world.get(old) or {}).get("id")   # имя -> id
```
Это хрупко: переименование локации, дубли имён между дополнениями,
локализация — всё ломается. Сравнения `location == "..."` по строке
разбросаны по коду (effects, encounters, mythos, actions).

**Решение.** Хранить в `state` стабильный `location_id` (int/str-slug),
а имя — только для отображения. Затронет:
- `InvestigatorState.location`, `Monster.location`, `Gate.location`,
  `ClueOnBoard.location`, `expedition`, `world`;
- все сравнения по имени → по id;
- миграция существующих партий (имя → id через `world`).

**Нюансы:**
- Сначала нужен стабильный справочник id локаций (см. `world.py`).
- Делать ПОСЛЕ перевода state на модели (сейчас `location: str`).

## Уникальные активы — отдельная колода

**Статус:** отложено (обсуждено при работе над Расплатой).

**Проблема.** В данных уникальные активы уже помечены отдельным типом
(`Card.card_type` = `"Уникальный актив"` vs `"Актив"`), но в инвентаре
сыщика лежат в общей корзине `assets` (`state["investigators"][id]
["inventory"]["assets"]`). Это разные колоды с разными правилами:
- обычные активы покупаются в городе (проверка Общения);
- уникальные активы привязаны к локациям/Древнему, не покупаются
  обычным способом, у них свои условия появления.

**Решение.** Разделить хранение и логику:
- отдельная корзина `unique_assets` в инвентаре (или флаг подтипа в
  элементе `assets`);
- отдельная колода уникальных активов в `state` (по аналогии с
  `monster_deck`), фильтр по Древнему/локациям;
- `do_acquire` не должен предлагать уникальные активы как обычные;
- отображение в UI — отдельный раздел.

**Нюансы:**
- Расплата (`apply_reckoning`) уже проходит по всей корзине `assets`,
  так что `on_reckoning` у уникальных активов работает и сейчас —
  разделение нужно для правил приобретения/лимитов, не для расплаты.
- Миграция существующего `state` (если партии в проде) — учесть.

## Рефакторинг: DSL эффектов → pydantic-модели (op-операции)

**Статус:** ВЫПОЛНЕНО (основная часть, 13.12.2026).

**Итог (13.12.2026).** Создан `effect_models.py`: `CardEffect`/`EffectSide`,
union `Step` по `op` (35 операций), union `Condition` по `type` (18 типов),
`Branch`, `OptionalCost`, `MonsterCheck` (также в `Monster.horror/damage`).
`validate_effect` = структурный слой + `parse_effect`; движок
(`apply_effect`/`apply_steps`) валидирует JSON в модели, все обработчики
работают с атрибутами; `combat` читает `horror/damage` как модели.
Разметка `data/effects/core.json` (20 карт) проходит валидацию.
**Осталось:** продолжить разметку эффектов (`extra="forbid"` уже включён).
Сделано следом (13.12.2026): результаты Мифа/Расплаты — модели
(`DoomResult`/`OmenResult`/`GateResult`/`SurgeResult`/`CluesResult`/
`ResolveMythosResult`, `ReckoningResult`); `PendingChoice.cost` →
`OptionalCost`, `resume` → union `CombatResume`/`EffectLossResume` по
`kind`; результаты реакций/продолжения боя — `ReactionResolveResult`,
`CombatResumeResult`, `CombatCheckResult`, `EffectLossResult`
(`engine/results.py`); хуки/реакции читают метаданные через `SideMeta`
(`read_side_meta`), `effects._side_effect` удалён.
Также сделаны результаты боя (`FightResult`, `HorrorCheckResult`/
`DamageCheckResult`, `MonsterDamageResult`, `MonsterRemoveResult`) и
действий (`RestResult`, `AcquireResult`, `TradeResult`, `TravelResult`,
`LocalMoveResult`, `SpecialResult`, `LocalActionResult`), результаты
`effect_hooks` (`CardEffectRun`/`InventoryTriggerResult`), модель
`Choice` (произвольные ключи выбора; `zone` остаётся строковым ключом
зоны карты). Записи лога эффектов — `log_models.EffectLogEntry` (union
по `op`, вложенные `branch`/`back_log`/`results`); `log` в результатах
и хуках — `list[EffectLogEntry]`. Фазы возвращают `TurnState`, контакты
— `EncounterOption`/`EncounterCardInfo`/`EncounterResult`, API-схемы
мифов и `GameStateOut.turn` — модели. В `StepBase`/`EffectSide`/
`CardEffect`/`ConditionBase`/`Branch` включён `extra="forbid"`.

**Проблема.** Эффекты карт (`Card.effect`) и шаги `steps` — произвольные
dict: `{"op": "restore", ...}`. Нет статической проверки полей, опечатки
в `op`/ключах ловятся только при применении; одна и та же структура
описывается по-разному в разметке, тестах и движке.

**Решение.** `Effect` и рекурсивный дискриминированный union `Step` по
полю `op` (pydantic):
- базовый `BaseStep` (`extra="forbid"` после миграции разметки), по
  модели на операцию: `RestoreStep`, `LoseStep`, `GainStep`, `CheckStep`,
  `IfStep`, `DamageMonsterStep`, … (полный список — `effects.OPS`);
- общие типы: `Target = Literal["self", "other", "active"] | int`;
  ссылки `$ctx.*`/`$choice.*` — `str` в полях, где они допустимы;
- вложенные ветки: `then`/`else`, `branches[].steps`,
  `for_each_investigator.steps` — `list[Step]` (рекурсия);
- `Effect` — двусторонний (`front`/`back`) или плоский (`trigger+steps`);
- `validate_effect(effect)` → `Effect.model_validate` + список ошибок
  (сохранить интерфейс для админки/`mark_effects`);
- движок (`effects.apply_steps`) принимает `list[Step]`; обработчики —
  типизированные шаги; `_HANDLERS` — по классу/enum.

**Порядок (поэтапно, зелёные тесты после каждого шага):**
1. Модели простых операций (restore/lose/gain/spend/modify_skill/
   gain_item/discard_item/gain_condition/discard_condition/…), вход в
   `apply_steps` — `Step.model_validate` для dict (старые данные/тесты).
2. Ветвления и рекурсия (if/check/check_by_successes/roll_die/optional).
3. Монстры и поле (damage_monster(s)/spawn/remove/heal/move_monster/
   nearest_location/open_gate/start_combat).
4. Остальные операции (for_each_investigator/discard_self/flip_self/
   prevent_loss/grant_action/log); убрать dict-конвертацию, перевести
   разметку и тесты на модели.
5. `validate_effect` — на моделях; админка/`mark_effects` показывают
   ошибки валидации моделей.

**Нюансы:** разметка карт уже в JSON — модели должны принимать её как
есть; `$ctx.x`-ссылки не ломать; `EffectTrigger` уже enum; после
миграции включить `extra="forbid"` в `BaseStep` и `Effect`.
