# Эффекты карт — DSL

Дизайн-документ: как описываются эффекты карт (активы, заклинания,
состояния, контакты, мифы) в структурированном виде и как движок
(`effects.py`) их применяет.

> Статус: **проектирование + реализация движка**. Разметка карт идёт
> постепенно (начинаем с базовой игры).

## Зачем DSL

Текст карт на arkham.town — свободный русский текст («Пройдите проверку
[Знания]. При успехе …»). Парсить его регулярками ненадёжно. Поэтому:

- **Текст остаётся** в `Card.data` (для показа игроку).
- **Эффект** описывается отдельным структурированным полем `effect`
  (список «шагов»), которое движок применяет детерминированно.
- Разметку делаем вручную/полуавтоматически для нужных карт; карты без
  разметки движок просто пропускает (эффект «не автоматизирован»).

## Принципы

- **Сервер авторитетен.** Эффект применяет сервер; клиент лишь выбирает
  цели/варианты (например, какого монстра бить, какую улику сбросить).
- **Данные, а не код.** Эффект — это JSON (dict/list), а не Python.
  Так его можно хранить в `Card.data["effect"]`, редактировать в админке
  и валидировать.
- **Чистый движок.** `effects.py` не знает про HTTP/БД-транзакции; он
  меняет `Game.state` в памяти. Сохранение/рассылка — в сервисах.
- **Идемпотентность шагов.** Каждый шаг — атомарная операция над
  состоянием; результат шага пишется в лог применения.
- **«Может» — строгий `optional`.** Формулировка «может …» на карте —
  это `op=optional`: сервер спрашивает (`pending kind="optional"`), отказ
  возможен; при нехватке цены шаг не предлагается (срабатывает `else`,
  если задан). «Может сделать одно из следующего» — `optional` ВОКРУГ
  `choose_effect` (сам `choose_effect` отказа не даёт — всегда требует
  выбрать вариант; эталон — 1211, 3014). «Может сбросить сколько угодно» —
  `discard_items` с `select=true` (пустой выбор = отказ, 3016/3018).
  Перебросы кубиков — `check_reroll` (строгий optional после броска).

## Модели (pydantic)

Разметка валидируется моделями `apps/game/engine/effect_models.py`:

- `CardEffect` — эффект карты: поля `front`/`back` (`EffectSide`) или
  плоский формат (парсится в `front` через `parse_effect`);
- `Step` — рекурсивный дискриминированный union по `op` (все 35
  операций: `RestoreStep`, `CheckStep`, `IfStep`, `SpawnMonsterStep`, …);
- `Condition` — union условий по `type` (`HasConditionCondition`,
  `InLocationCondition`, `AllCondition`, …);
- `Branch` — ветка `min/max/steps`; `OptionalCost` — цена `optional`;
- `SideMeta` — метаданные стороны (`trigger`/`event`/`targets`/
  `optional`) для хуков/реакций: читаются без валидации шагов
  (`read_side_meta`), чтобы ошибку шагов сообщал `apply_effect`;
- `MonsterCheck` (`state_models`) — `horror`/`damage` монстра.

Движок (`apply_effect`/`apply_steps`) принимает JSON, валидирует его в
модели (`parse_effect`/`parse_step`) и работает с атрибутами шагов;
кривая разметка → `EffectError` (HTTP 400). `validate_effect` = два слоя:
структурный (русские сообщения) + модельный (типы/условия). На
переходный период у моделей `extra="allow"`; после миграции разметки —
`forbid`.

Локации в разметке (`move`, `place_clue`, `in_location`, …) можно
указывать именем или id — движок резолвит их в `location_id` по карте
мира (`WorldLocation`); `$ctx.location` уже содержит id.

## Структура эффекта

Эффект — это **список шагов** (pipeline). Шаги выполняются по порядку.
Каждый шаг — объект с полем `op` (тип операции) и параметрами.

```jsonc
// Card.data["effect"]
{
  "trigger": "on_acquire",     // когда срабатывает (см. «Триггеры»)
  "steps": [
    {"op": "restore", "target": "self", "health": 99, "sanity": 99},
    {"op": "discard_self"}
  ]
}
```

`trigger` определяет, в какой момент движок вызывает эффект. `steps` —
что именно делать.

### Двусторонние карты (front/back)

У большинства карт есть **обратная сторона** с отдельным эффектом
(например, «Благословение» → «Благословение Ноденса», «Иссушение» →
побочный эффект по числу успехов). Поэтому разметка поддерживает две
стороны:

```jsonc
// Card.effect — двусторонняя карта
{
  "front": {"trigger": "on_play", "steps": [ ... ]},
  "back":  {"trigger": "on_play", "steps": [ ... ]}
}
```

- `apply_effect(game, effect, ctx, side=0)` — `side=0` лицевая,
  `side=1` обратная.
- `op=flip_self` переворачивает карту-источник в инвентаре сыщика
  (по полю `ctx.source_card_id`), переключая `side` 0↔1.
- Плоский формат `{"trigger","steps"}` (без front/back) трактуется как
  лицевая сторона; для `side=1` он пуст.

В инвентаре предметы хранятся как `{"card_id", "name", "side"}`, где
`side` — текущая активная сторона.

#### Откат (back side) — `flip_self` с `apply_back`

«Затем переверните эту карту» — это **откат**: карта переворачивается и
**сразу** (без задержек) разыгрывается эффект оборота. Оборот бывает
разный — по числу успехов проверки лица («Иссушение») или просто
фиксированный положительный эффект («Благословение» → «Благословение
Ноденса»).

- `{"op": "flip_self", "apply_back": true}` — перевернуть и **сразу**
  применить `back.steps` в том же контексте.
- `{"op": "flip_self"}` (без `apply_back`) — только перевернуть; эффект
  оборота применится при следующем розыгрыше карты (side=1).

Чтобы оборот использовал успехи **той же** проверки лица (а не бросал
заново), `check` сохраняет успехи в `ctx.successes`, а
`check_by_successes` с `use_ctx_successes: true` берёт их оттуда:

```jsonc
// «Иссушение» (лицо)
{"op": "check", "skill": "Знания",
 "then": [{"op": "damage_monster", "token_id": "$ctx.monster_token_id", "amount": 2}]},
{"op": "flip_self", "apply_back": true}

// «Иссушение» (оборот) — по успехам лица
{"op": "check_by_successes", "skill": "Знания", "use_ctx_successes": true,
 "branches": [
   {"min": 0, "max": 1, "steps": [{"op": "lose", "target": "self", "sanity": 2}]},
   {"min": 2, "max": 2, "steps": []},
   {"min": 3, "steps": [{"op": "damage_monster", "token_id": "$ctx.monster_token_id", "amount": 1}]}
 ]},
{"op": "flip_self"}
```

### Триггеры (`trigger`)

| trigger          | Когда срабатывает                                   |
|------------------|-----------------------------------------------------|
| `on_acquire`     | В момент получения карты («Взяв эту карту, …»)      |
| `on_play`        | При розыгрыше карты «Действие:» (Особое действие)   |
| `on_activate`    | Активная способность имущества «Раз в раунд в фазу Действий …» (`POST /games/{code}/activate`, `actions.do_activate`): НЕ тратит действие, раз в раунд на компонент (`GameState.activated_cards`, сброс в `_reset_round_flags`) |
| `on_rest`        | Когда сыщик отдыхает (пассивка состояния)           |
| `on_check`       | Модификатор проверки (пассивка: переброс, +кубик)   |
| `on_combat`      | В бою: бонусы имущества `bonus_dice` (берётся один максимальный с учётом устойчивости монстра) и прочие эффекты |
| `on_encounter`   | В фазе контактов                                    |
| `on_spawn`       | Монстр выложен на поле («Когда этот монстр выкладывается…»); НЕ при засаде |
| `on_defeat`      | Монстр побеждён в боевом контакте («Победив этого монстра…»); `player_id` — победитель |
| `on_start`       | Старт партии: лист сыщика и лист Древнего (сетап), стороны 0 |
| `on_horror_fail` / `on_horror_success` | Исход проверки ужаса (способность монстра, ДО потери рассудка) |
| `on_damage_fail` / `on_damage_success` | Исход проверки ущерба (до потери здоровья/ран) |
| `on_health_lost` / `on_sanity_lost` | После применения потери здоровья/рассудка в бою |
| `on_mythos`      | В фазе Мифа (текст карты мифа): `player_id` контекста — ведущий сыщик («Ведущий сыщик …» — `target: "self"`), «Каждый сыщик …» — через `for_each_investigator` |
| `on_reckoning`   | Расплата (шаг фазы Мифа): монстры, Древний, слухи/процессы, инвентарь (активы, заклинания/ауры, артефакты, состояния); у источников поля `player_id` контекста — ведущий сыщик («Ведущий сыщик …» — `target: \"self\"`) |
| `on_omen`        | Лист Древнего: жетон знамений передвинулся (`$ctx.omen_index`, `$ctx.omen_symbol`, `$ctx.omen_elder_tokens`, `$ctx.doom`) |
| `on_doom`        | Лист Древнего: безысходность изменилась (`$ctx.doom`, `$ctx.doom_delta`, `$ctx.doom_elder_tokens`, `$ctx.awakened`) |
| `on_awakening`   | Лист Древнего: пробуждение (doom дошёл до 0); `$ctx.awakened` |
| `on_mythos_end`  | Конец фазы Мифа (`phases.advance_phase` → `effect_hooks.apply_mythos_end`): лист Древнего и прелюдия (Сизигия: 2 тайны / 3 жетона Древних на красном) |
| `on_enter`       | Активная карта (слух/процесс или приключение) вошла в игру («Когда эта карта входит в игру, …») |
| `on_gate_open`   | Открылись врата (`mythos.open_gate`); `$ctx.location`, `$ctx.symbol`, `$ctx.doom` |
| `on_gate_close`  | Закрылись врата (`op=close_gate`): «После того, как сыщик закрыл врата …» (3102 «Око бури»); `player_id` — закрывший сыщик, `$ctx.location` |
| `on_encounter_resolved` | Контакт разыгран целиком (`encounters.resolve_encounter`/`resolve_rumor_encounter`, ПОСЛЕ эффекта карты): `$ctx.encounter_kind` — код колоды (3099 «Дальние закоулки планеты») |
| `on_state_check` | Проверка правила активной карты Мифа «если …» (`effect_hooks.apply_ongoing_checks`): при входе карты в игру, после операций с жетонами карт и после прекращения карты. В контексте `ongoing_check_active=True` (защита от рекурсии). Применение: 3093/3099/3101/3102/3103 |
| `on_disaster`    | Карта бедствия разыграна (`disasters.play_disaster`, колода «Разрушенные города») |
| `passive`        | Пассивка листа сыщика (читается действиями: `do_acquire`, `do_trade` и т.п.) и пассивное правило активной карты Мифа (см. ниже) |
| `manual`         | Только по явному запросу (действие «Особое»)        |
| `on_event`       | Реакция на событие (см. «Реактивные триггеры»)      |

В коде триггеры — `triggers.EffectTrigger` (`str`-энум; значения совпадают
со строками из таблицы), а `effects.TRIGGERS` выводится из энума. Новые
триггеры добавляются в `triggers.py`, а не строками по коду.

**Несколько триггеров на одной стороне** — поле `extra` (у монстра на
обороте бывает и «Когда этот монстр выкладывается», и `[Расплата]`):

```jsonc
"back": {
  "trigger": "on_reckoning",
  "steps": [{"op": "roll_die", "branches": [ ... ]}],
  "extra": [
    {"trigger": "on_spawn", "steps": [
      {"op": "move_monster", "token_id": "$ctx.monster_token_id",
       "to_location": "Амазония"}]}
  ]
}
```

`on_spawn` применяется при реальной выкладке (spawn эффектом, врата,
наплыв), но **не при засаде** (правило «Засада»). Для «ведущий сыщик
берёт …» в контексте передаётся `player_id` ведущего.

`on_defeat` («Победив этого монстра…») применяется при победе в боевом
контакте (урон ≥ стойкость), в т.ч. после продолжения боя после реакции;
`player_id` — победивший сыщик. Ответ `/fight` содержит `defeat_effects`,
продолжение боя — `resume.defeat_effects`. Урон эффектом вне боя этот
триггер не вызывает. Важно: эффект применяется ПОСЛЕ сохранения сыщика
(иначе устаревшая копия состояния затрёт его изменения).

**Пассивные правила активных карт Мифа.** Слух/процесс с `trigger: passive`
на стороне 0 (`Card.effect`) читается через
`effect_hooks.ongoing_passive_steps(game, op)` / `ongoing_has_passive_op`:
обход `ongoing.ongoing_entries(state)` и рекурсивный поиск шага `op`
(включая вложенные `steps`). Так работают: 3192 «Земля содрогнётся»
(`replace_doom_increase`), 3024 «Под наблюдением» (`forbid_rest`),
3040 «Таинственное сияние» (`forbid_close_gate`), 3043 (`forbid_expedition`),
3100 (`search_ambush`). Конец фазы Мифа — `effect_hooks.apply_mythos_end`
(триггер `on_mythos_end` листа Древнего и прелюдии).

**Боевые способности монстров.** Триггеры `on_horror_fail`/
`on_horror_success`/`on_damage_fail`/`on_damage_success` — текст на
обороте монстра; применяются сразу после проверки и ДО потери
(`prevent_loss` уменьшает потерю, `skip_damage` пропускает проверку
ущерба → `FightResult.skipped_damage`, `remove_monster` по успеху
завершает бой победой). После применения потери и сохранения сыщика
срабатывают `on_health_lost`/`on_sanity_lost`. Лог способностей —
`FightResult.ability_effects`.

**Выбор игрока в способности** (`3613` «можете сбросить 1 актива-союзника
вместо того, чтобы терять здоровье»): шаг `optional` внутри способности
ставит `pending_choice(kind="optional")` и **приостанавливает бой**.
Данные продолжения лежат в `pending.resume` (`CombatResume`: `stage`,
`token_id`, `loss`); ответ — `POST /games/{code}/reaction`. При согласии
списывается цена и применяются шаги (обычно `prevent_loss`), при отказе
потеря применяется как обычно (`combat.resume_after_reaction`).
Если цены физически не хватает (нет подходящего предмета) — выбор не
предлагается, потеря применяется сразу.

Движок вызывает `apply_effect(game, effect, ctx)`; `ctx` — модель
`EffectContext` (кто, где, что выбрал, rng); обычный dict тоже
принимается (валидируется в модель).

### Реактивные триггеры (`on_event`)

Реакция срабатывает **не по действию игрока**, а в ответ на событие —
например, «когда вы или другой сыщик теряет здоровье, **вы можете**
пройти проверку Знания и защитить его». Слово «можете» → игрок решает,
применять ли реакцию.

Разметка:
```jsonc
{
  "trigger": "on_event",
  "event": "health_lost",   // или "sanity_lost"
  "optional": true,         // «можете» — спрашиваем игрока
  "targets": "any",         // "self" | "other" | "any" (по умолчанию any)
  "steps": [
    {"op": "check", "skill": "Знания",
     "then": [{"op": "prevent_loss", "amount": 99}]}
  ]
}
```

- `event` — тип события: `health_lost` (потеря здоровья), `sanity_lost`
  (потеря рассудка).
- `optional: true` — реакция необязательная: сервер **спрашивает
  игрока** (pending reaction), а не применяет молча.
- `targets` — кого может защищать реакция: `self` (только владельца
  карты), `other` (только другого сыщика), `any` (любого, по умолчанию).
  Реакция «когда вы **или другой** сыщик теряет здоровье» — это `any`.
- `op=prevent_loss` — уменьшает остаток потери (пишет в `ctx.prevented`);
  итоговая потеря = `amount - prevented`.

**Механика.** Когда сыщик должен потерять здоровье/рассудок, сервер
ищет реакции `on_event` на это событие у **всех** сыщиков партии
(реакция может лежать у другого игрока), применимые к цели по `targets`.
Если реакция есть — потеря **не применяется сразу**: в очередь
`state["pending_choices"]` добавляется модель `PendingChoice` (кто
отвечает = владелец карты, кто теряет = цель, сколько, какая карта), а
применение приостанавливается. Игрок отвечает отдельным запросом
`POST /games/{code}/reaction` (`reaction_id`, `apply`). Сервер применяет
реакцию (если `apply`), затем применяет **остаток** потери. Отвечать
может **только владелец карты-реакции**. Если выборов несколько, они
встают в очередь и разрешаются по одному (голова очереди — текущий).

Два места, где срабатывают реакции:
- **Бой** (`combat.fight_monster`): потеря от ужаса/ущерба монстра;
  продолжение — `combat.resume_after_reaction`.
- **Вне боя** (`effects._op_lose`): потеря от эффекта карты (контакт,
  миф, розыгрыш). Реализовано через «страж потерь» (`loss_guard`):
  `_op_lose` перед применением потери вызывает колбэк
  `guard(event, amount, target_player_id)`; если реакция есть — потеря
  откладывается (шаг пропускается, порядок шагов сохраняется), а
  продолжение применяет остаток к цели (`services._resume_effect_loss`).
  Страж создаётся `reactions.make_loss_guard(game)` и прокидывается в
  `ctx.loss_guard` через `effect_hooks` (в `do_special`, `do_rest`,
  `do_acquire`).

Модуль: `apps/game/engine/reactions.py` (`find_reactions`,
`find_reactions_for_target`, `build_pending`, `resolve`,
`make_loss_guard`). Тесты: `apps/game/tests/test_reactions.py` (31).

## Ожидающий выбор (`pending_choices` — очередь)

Механизм «сервер спрашивает игрока» обобщён: `state["pending_choices"]` —
**очередь** моделей `state_models.PendingChoice` (в JSON пишется через
`model_dump()`; голова, индекс 0, — текущий ожидаемый выбор). Несколько
засад/реакций/«можете…» в одной Расплате больше не теряются: они встают
в очередь и разрешаются по одному. Поле `kind`:

| `kind`     | Что это                                   | Ответ игрока |
|------------|-------------------------------------------|--------------|
| `reaction` | Реакция `on_event` (защита от потери)     | применить/отказаться |
| `optional` | Необязательный шаг `op=optional` («можете …») | согласиться/отказаться |
| `location` | Выбор локации `op=choose_location`        | `location` (id из `options`) |
| `skill`    | Выбор навыка (`improve_skill` без `skill`; `lose_improvement` без `skill` — `skill_action="lose"`) | `choice={"skill": "..."}` |
| `condition` | Выбор состояния сыщика (`discard_condition` с `select=true`, 3013) | `choice={"condition": "<имя состояния>"}` |
| `player`   | Выбор сыщика (`op=choose_player`)         | `choice={"player_id": ...}` |
| `monster`  | Выбор монстра (`op=choose_monster`)       | `choice={"monster_token_id": N}` |
| `combat`   | Немедленный бой из эффекта                | через `POST /fight` |
| `grant`    | Передача действия (Этап 3)                | согласиться/отказаться |
| `confirm`  | Pre-flight выбор опций «можете» (`engine/options.py`) | `choice={"selected": [id, ...]}` |
| `gate_token` | Выбор верхнего жетона врат (`op=choose_gate_token`) | `choice={"gate_token": N}` |
| `gate_tokens` | Перекладка верхних жетонов врат (`op=look_gate_tokens`) | `choice={"gate_tokens_top": [...], "gate_tokens_bottom": [...]}` (индексы среди просмотренных) |
| `check_reroll` | Строгий optional перебросов после броска проверки (`checks.perform_check`) | `apply=false` — оставить результат как есть; `apply=true` + `choice={"option": id}` — применить опцию (`clue` или `card:<card_id>:<n>`); если после переброса остался промах и есть ещё опции — ставится НОВЫЙ вопрос (`check` — модель `PendingCheck`) |
| `choose_effect` | Выбор одного эффекта из вариантов (`op=choose_effect`) | `choice={"variant": N}` |
| `gate` | Выбор открытых врат на поле (`op=choose_gate`) | `choice={"location": "<id>"}` |
| `item`     | Выбор карты из резерва (`gain_item` с `from_reserve`, несколько подходящих) | `choice={"card_id": N}` |
| `items`    | Множественный выбор предметов инвентаря (`discard_items` с `select=true`: «сбросьте сколько угодно своих вещей») | `choice={"card_ids": [...]}` (пустой список допустим) |
| `omen`     | Выбор деления круга знамений (`set_omen` с `choose=true`, 3011): `options` — индексы 0..3, в `choices` номер и знак | `choice={"omen": N}` (индекс деления; «синий» встречается дважды) |
| `ongoing`  | Выбор активной карты Мифа (`discard_ongoing` с `select=true`, 3022): «прекратите 1 слух (на выбор)» | `choice={"ongoing_card_id": N}` — выбранная карта прекращается |

Поля модели:
- `id`, `kind`, `player_id` — обязательные;
- для `kind="reaction"`: `card_id`, `side`, `event`, `amount`,
  `target_player_id`, `monster_token_id`;
- для `kind="optional"`: `steps` (сырой DSL-payload), `else_steps`
  («в противном случае»), `cost` — модель `OptionalCost`
  (`clues`/`focus`/`item_type`/`subtype`), `prompt`;
- для `kind="location"`: `options` (допустимые id локаций), `steps`,
  `prompt`;
- для `kind="skill"`: `options` (имена навыков), `amount` (на сколько
  улучшить), `prompt`;
- для `kind="player"`: `options` (player_id строками), `steps` (шаги с
  `$choice.player_id`), `prompt`;
- для `kind="combat"`: `monster_token_id`, `prompt`;
- для `kind="item"`: `options` (id карт резерва строками), `choices`
  (`PendingOption`: `label` — название, `data` — `card_id`/`name`/`cost`),
  `steps` (тот же `gain_item` с `card_id: "$choice.card_id"` и остаток
  цепочки), `prompt`;
- для `kind="confirm"`: `choices` — список `PendingOption` (`id`,
  `owner_id`, `kind`, `label`, `description`, `data`); `options` дублирует
  id; ответ — `choice={"selected": [id, ...]}` (подмножество);
- для `kind="optional"` у пассивок: `passive_op` (какую пассивку
  отметить использованной только при согласии), `reveal_card_id` (карта,
  оборот которой можно посмотреть — Жаклин), `use_options` (выбранные
  pre-flight опции, доступные в отложенных шагах/оплате);
- `location` — локация события: отложенные шаги (`take_clue`, `move`
  и т.п.) используют её после ответа игрока;
- `check` — модель `PendingCheck` (для `kind="check_reroll"`): кубики
  `dice`, `success_min`, `dice_per_clue`, `offers` (`CheckOffer`: id,
  label, description=цена, mode one/any/match, amount, cost,
  discard_self, once_per_round), `used` (использованные опции карт в
  этой проверке), `reroll_log`, `combat`, `use_options`;
- `resume` — модель продолжения (union по `kind`): `CombatResume`
  (реакция/выбор способности монстра), `EffectLossResume` (потеря вне
  боя), `CheckActionResume` (действие `rest`/`acquire` после паузы
  проверки: `action`, `payload`, `use_options`), `CheckCombatResume`
  (бой после паузы проверки: `stage`, `token_id`, `amount`, `use_options`).
  После ответа: бой продолжается (`combat.resume_after_reaction` /
  `combat.resume_after_check`), действие перезапускается с готовым
  итогом проверки (`preset_check`, без повторной регистрации), для
  эффектов применяются отложенные `pending.steps` с `ctx.successes`.
- `source_card_id`/`ongoing_card_id`/`adventure_card_id` — контекст
  карты-источника для отложенных шагов (например, `flip_self` после
  ответа на пассивку 955).

### Опции «можете» и pre-flight подтверждения (`engine/options.py`)

Способностей «можете …» много, и решать должен игрок. Для событий, которые
уже случились, используется `pending kind="optional"` (Жаклин/Дженни:
`passive_op`, отметка «раз в раунд» только при согласии). Для решений
**до проверки/оплаты** (Лола: «можете бросить доп. кубик»; Норман:
«можете потратить рассудок вместо улики») — общий слой опций:

1. Перед действием/боем/контактом `services` создаёт `PendingIntent`
   (`kind`: `action`/`fight`/`encounter`, actor, payload/токен/контакт) и
   вызывает `options.begin_intent`. Провайдеры собирают доступные опции:
   - `check_bonus` — пассивки `bonus_dice` с `once_per_round` у сыщиков в
     локации актора; опция принадлежит владельцу пассивки (он отвечает);
   - `clue_to_sanity` — пассивка Нормана у актора (только его траты).
   Набор опций зависит от намерения: `acquire` — `check_bonus`; `rest`
   (Мир грёз) — `check_bonus` или `clue_to_sanity` (если `spend_clue`);
   `special`/`encounter` — оба типа; `fight` — `check_bonus`.
2. Если опции есть, создаются `pending kind="confirm"` владельцам опций
   (по одному на владельца), а намерение сохраняется в
   `GameState.pending_intent` (`pending_ids`, `selected`). Сервис
   возвращает `{"awaiting_choices": True, "pending": ..., "pending_choices":
   [...]}` и НЕ выполняет действие/бой/контакт до ответов.
3. Игроки отвечают `/reaction` с `choice={"selected": [id, ...]}` (при
   `apply=False` выбор пустой). Выбор копится в `intent.selected`; когда
   все `pending_ids` разрешены, `services.resolve_reaction` выполняет
   намерение (`_execute_intent`) с `use_options = intent.selected` и
   возвращает результат в `intent_result`.
4. Хуки учитывают только выбранные опции: `investigator_check_bonus(...,
   use_options=...)`, `plan_clue_payment/pay_clues(..., use_options=...)`.
   Идентификаторы: `passive:<owner_id>:bonus_dice`,
   `passive:<owner_id>:clue_to_sanity`. Отметка «раз в раунд» ставится
   только при фактическом применении.

Пока это один вопрос на действие/бой/эффект (чекбоксы опций). Реестр
опций и `use_options` — основа, чтобы позже добавить полноценные паузы
(continuations) перед каждым отдельным броском без переделки разметки.

Найденные карты-реакции — модель `reactions.ReactionOption`
(`card_id`/`side`/`optional`/`owner_id`); из неё `build_pending`
собирает `PendingChoice`. Ответ — `POST /games/{code}/reaction`
(`reaction_id`, `apply`, для выбора локации — `location`, для цены/шагов
с `$choice.*` — `choice`). `reactions.get_pending` возвращает голову
очереди (валидируя dict в модель), `get_pending_queue` — всю очередь;
`resolve` диспетчеризует по `kind` и разрешает **только голову**: если
передан id не первого выбора, ответ — ошибка «сначала разрешите
предыдущий выбор».

Когда игрок отвечает, **голова очереди снимается ДО применения шагов** —
так шаги ответа могут поставить новый pending (например, `ambush` в
ветке «В противном случае»), и он не теряется. Пауза внутри активного
боя (реакция/выбор способности) **заменяет** боевой pending на его месте
в очереди, сохраняя шаги «если победили / в противном случае» и не
сдвигая остальные ожидающие выборы.

### `op=optional` — «можете потратить 1 улику / сбросить заклинание, чтобы …»

```jsonc
{"op": "optional",
 "cost": {"clues": 1},           // цена: clues/focus/resources/health/sanity/item_type
 "prompt": "Потратить улику?",
 "steps": [{"op": "restore", "target": "self", "sanity": 1}],
 "else": [{"op": "discard_clue"}]}  // «В противном случае …»
```

- Цена: `clues`, `focus`, `resources` (жетоны ресурсов — «можете
  потратить 1 ресурс, чтобы …», 1242/1248), `health`/`sanity` (потеря
  здоровья/рассудка — при 0 сыщик выбывает; 3154 «Вместе мы выстоим»)
  или `item_type` (сбросить 1 предмет, напр. `spell`). `subtype` уточняет
  признак предмета («Союзник», «оружие», «Ореол»; нормализацию делает
  `traits.parse_traits`). Какой именно предмет — `choice.card_id` из
  `/reaction`, иначе берётся последний подходящий в корзине.
- `joint: true` — «сыщики совместно»: цена считается по общему запасу
  группы и платится группой (улики — сначала отвечающий, затем
  остальные, `pay_group_clues`, 3007/3026; здоровье/рассудок —
  `pay_group_stat`, каждый отдаёт сколько может).
  `joint_exclude_self: true` — отвечающий сыщик в оплате НЕ участвует:
  платят только «остальные» (3154 «Вместе мы выстоим»: ведущий не
  скидывается, потери остальных — `LoseLog`).
- **При отказе** применяются `else`-шаги; если цены физически не хватает
  (нет заклинания/улик/собранности/ресурсов/предмета нужного подтипа) —
  «В противном случае …» срабатывает сразу.
- Если pending уже стоит — не перезаписывается. Исключение — боевой
  `pending(kind="combat")`: его можно заменить (способность приостанавливает
  бой, послебоевые шаги засады при этом сохраняются).
- При согласии: списывается цена, применяются `steps`.
- `optional` в СЕРЕДИНЕ цепочки приостанавливает её (`PAUSING_KINDS`):
  остаток цепочки («а затем …») дописывается и в `pending.steps`, и в
  `pending.else_steps` — выполняется только после ответа игрока.
- Ссылки `$ctx.*` в `steps`/`else` привязываются в момент постановки
  через `bind_continuation`: уже известные значения подставляются, а
  неразрешённые остаются ссылками и заполняются шагами самой ветки
  (3085 `$ctx.health_now`, 3096 `$ctx.task1`); `$choice.*` — при ответе.
- Количества цены (`clues`/`focus`/`resources`/`health`/`sanity`) тоже
  могут быть ссылкой `$ctx.*` (например, «потратить улики в количестве,
  равном половине [число сыщиков]»: «count investigators half → optional
  cost.clues» — контакт слуха 3042/3047/3050). Ссылки разрешаются ДО
  проверки цены и ДО записи pending — в `Game.state` попадают только
  числа.

### `op=choose_location` — выбор локации игроком

```jsonc
{"op": "choose_location",
 "from": "$ctx.location",        // базовая локация (по умолчанию ctx.location)
 "player_id": "$ctx.victim",     // кто выбирает (по умолчанию ctx.player_id)
 "prompt": "Выберите соседнюю локацию",
 "steps": [
   {"op": "move", "target": "$ctx.victim", "to_location": "$choice.location"},
   {"op": "move_monster", "token_id": "$ctx.monster_token_id",
    "to_location": "$choice.location"},
   {"op": "delay", "target": "$ctx.victim"}
 ]}
```

- Варианты — соседние локации от `from` (по карте мира), либо явный
  список `locations` (можно ссылку `$ctx.x` на список, напр. из
  `nearest_location` с `store_ties_as`); `path_type` (`train`/`ship`/
  `path`/`local`) ограничивает соседей типом пути; `any_location: true`
  — любая локация карты мира, кроме `from` (напр. «переместите в любую
  другую локацию»).
- Если вариант ровно один — вопрос не задаётся, шаги применяются сразу
  (по правилу «Ближайший» игрок выбирает только при равенстве; в логе
  `chosen` и вложенный `log`). Иначе ставится
  `pending_choice(kind="location")`; ответ —
  `POST /games/{code}/reaction` с `location`.
- Ссылки `$ctx.*` в отложенных `steps` заменяются значениями **в момент
  постановки** выбора (`effects.bind_ctx`), `$choice.location` —
  подставляется при ответе. Это же касается `op=optional`.
- Если вариантов нет или pending уже стоит — шаг пропускается (лог).

### `op=choose_monster` — выбор монстра игроком

```jsonc
{"op": "choose_monster",
 "location": "$ctx.location",    // где искать (по умолчанию ctx.location)
 "name": "Культист",             // фильтр по имени (необязательно)
 "gate_location": false,         // искать в любой локации с вратами
 "epic": null,                   // true/false — только эпические/обычные
 "prompt": "Какого монстра выбрать?",
 "steps": [
   {"op": "damage_monster", "token_id": "$choice.monster_token_id",
    "amount": 1}
 ]}
```

- Ставит `pending_choice(kind="monster")` (ответ `/reaction` с
  `choice={"monster_token_id": N}`); в отложенных шагах доступны
  `$choice.monster_token_id` и `ctx.monster_token_id`.
- Нет подходящих монстров — шаг пропускается (`skipped`); ровно один —
  шаги применяются сразу (`chosen` в логе).
- Вложенные выборы: `$ctx.*` и уже выбранные значения родительского
  выбора привязываются к значениям (`bind_deferred`), поэтому цепочка
  «выбор монстра → выбор локации → `move_monster`» работает.

### `op=roll_die` — простой бросок кубика

```jsonc
{"op": "roll_die", "branches": [
  {"min": 4, "max": 6, "steps": [{"op": "gain", "target": "self", "clues": 1}]},
  {"min": 1, "max": 3, "steps": []}
]}
```

Это **не проверка** (навык/улики не помогают) — чистый d6. Результат
кладётся в `ctx.die`. Перебросы (`pending check_reroll`) здесь НЕ
работают: они доступны только в проверках (`check`/`check_by_successes`,
действия, бой, контакты — см. `engine/checks.py`).

### Контакты (`on_encounter`) — зоны

Карта контакта — один эффект с `trigger: "on_encounter"`; выбранная зона
лежит в `ctx.zone` (`"Город"`, `"Глушь"`, `"Море"` или имя локации).
Ветвление по зоне — условие `ctx_equals`:

```jsonc
{"trigger": "on_encounter", "steps": [
  {"op": "if",
   "condition": {"type": "ctx_equals", "field": "zone", "value": "Город"},
   "then": [
     {"op": "check", "skill": "Внимание", "modifier": -1,
      "then": [{"op": "gain", "target": "self", "clues": 1}],
      "else": [{"op": "ambush", "card_external_id": 3606}]}
   ]}
]}
```

- «получите эту улику» — `{"op": "take_clue", "target": "self"}`:
  поисковый контакт разыгрывается в локации с уликой, жетон берётся
  **с поля** (в локации всегда не более одной улики). «И ещё 1 улику» —
  дополнительно `{"op": "gain", "target": "self", "clues": 1}`.
- «Ми-го/Культист нападает из засады!» — `ambush` с `card_external_id`
  монстра (без карты — вслепую из колоды обычных монстров). Исходы
  «Если победили его, … В противном случае …» — `victory_steps` /
  `otherwise_steps`:

  ```jsonc
  {"op": "ambush", "card_external_id": 3601,
   "victory_steps": [{"op": "take_clue", "target": "self"}],
   "otherwise_steps": [{"op": "gain_condition", "target": "self",
                        "code": "paranoia"}]}
  ```
- «Переместите эту улику в ближайшее море/глушь»:

  ```jsonc
  {"op": "nearest_location", "target_kind": "sea",
   "from": "$ctx.location", "store_ties_as": "options"},
  {"op": "choose_location", "locations": "$ctx.options",
   "prompt": "Выберите ближайшее море",
   "steps": [{"op": "move_clue", "from": "$ctx.location",
              "to": "$choice.location"}]}
  ```

  Один ближайший вариант — без вопроса; несколько равноудалённых —
  выбирает игрок (правило «Ближайший»). Перемещение в занятую локацию
  допустимо (по справочнику).
- Опечатка в `skill`/`code` состояния — ошибка валидации (enum
  `Skill`/`ConditionCode`), а не молчаливая проверка в 1 кубик.
- **Контакт самого слуха.** У активной карты Мифа («Процесс — слух»)
  может быть эффект `on_encounter` — текст «В качестве контакта сыщик в
  локации N может …». Тогда в локации слуха `available_encounters` даёт
  контакт вида `kind="rumor:<card_id>"` (source `rumor`), а
  `resolve_encounter` применяет `on_encounter` этой карты без
  вытягивания из колоды; в контексте `ongoing_card_id`/`source_card_id`
  — карта слуха, поэтому «прекратите этот слух» — `discard_ongoing`.
  У слуха без разметки контакта — прежний fallback «Особый контакт»
  (колода `SPECIAL`). Пример (3042 «Растущее безумие»):

  ```jsonc
  {"trigger": "on_encounter", "steps": [
    {"op": "check", "target": "self", "skill": "Внимание", "then": [
      {"op": "count", "what": "investigators", "half": true, "store_as": "need"},
      {"op": "optional", "target": "self", "cost": {"clues": "$ctx.need"},
       "steps": [{"op": "discard_ongoing"}]}
    ]}
  ]}
  ```

## Контекст применения (`ctx`)

Контекст — pydantic-модель `effects.EffectContext` (раньше был
«плавающий» `dict[str, Any]`). `EffectContext.from_any()` — удобный
конструктор: dict валидируется в модель (используется тестами/сервисами;
это не совместимость со старыми партиями).

```python
class EffectContext(BaseModel):
    model_config = ConfigDict(extra="allow")

    player_id: int | None = None          # чей сыщик (target="self")
    target_player_id: int | None = None   # другой сыщик (target="other")
    source_card_id: int | None = None     # карта-источник (flip_self/discard_self)
    monster_token_id: int | None = None   # выбранный монстр (бой/урон)
    monster_name: str = ""                # «паспорт» монстра: имя
    monster_epic: bool = False            # паспорт: эпический ли
    monster_toughness: int | None = None  # паспорт: стойкость (3032)
    monster_card_external_id: int | None = None  # паспорт: external_id карты (3041/3049/3051)
    location: str = ""                    # локация контекста
    zone: str | None = None               # выбранная зона контакта
    use_options: list[str] = []           # выбранные pre-flight опции «можете»
    choice: dict | None = None            # выбор игрока
    rng: Any = None                       # источник случайности (для тестов)
    successes: int | None = None          # успехи проверки (для отката карт)
    prevented: int = 0                    # накопленная защита (реакции)
    loss_guard: Any = None                # колбэк реакций вне боя
    resume: dict | None = None            # данные продолжения (optional)
    die: int | None = None                # результат roll_die
    mythos_kind: str | None = None        # тип карты Мифа (traits.MythosKind: Событие/Процесс/Процесс — слух)
    omen_index: int | None = None         # деление знамений после сдвига (on_omen)
    omen_symbol: str | None = None        # символ деления (зелёный/синий/красный)
    omen_elder_tokens: int = 0            # жетонов Древних на новом делении
    doom: int | None = None               # значение безысходности (on_doom)
    doom_delta: int = 0                   # на сколько изменилась (on_doom)
    doom_elder_tokens: int = 0            # жетонов Древних на новом делении шкалы
    awakened: bool = False                # Древний пробудился
    ongoing_card_id: int | None = None    # активная карта Мифа (слух/процесс)
    adventure_card_id: int | None = None  # активное приключение
    revealed_gate_symbol: str | None = None  # символ верхнего перевёрнутого жетона врат
    self: dict | None = None              # карта-источник ($self.x)
```

Ключи `extra="allow"`: `nearest_location` кладёт результат в поле с
именем из `store_as` (по умолчанию `nearest_location`, но разметка
может задать любое). Контекст живёт только в памяти и в `Game.state`
не сериализуется, поэтому `rng`/`loss_guard` могут быть любыми
объектами.

Ссылки в параметрах шагов: `$ctx.x` (поле модели/extra), `$choice.x`,
`$self.x` — например, `"$ctx.monster_token_id"`, `"$ctx.location"`.

## Операции (`op`)

### Ресурсы сыщика

| op                | Параметры                                   | Что делает                          |
|-------------------|---------------------------------------------|-------------------------------------|
| `restore`         | `target`, `health?`, `sanity?`              | Восстановить здоровье/рассудок (до max) |
| `lose`            | `target`, `health?`, `sanity?`, `unpreventable?` | Потерять здоровье/рассудок. ФАКТИЧЕСКИ потерянное (с учётом реакций и запаса) копится в `ctx.lost_health` / `ctx.lost_sanity` (условие `ctx_at_least`, 3018). `unpreventable: true` — «эту потерю нельзя предотвратить»: страж потерь/реакции не предлагаются (3085 «Взор Гатаноа», 3103 «Вне времени») |
| `lose_split`      | `target`, `amount` (число или `$ctx.*`), `prompt?` | Потеря здоровья и/или рассудка В СУММЕ: `pending kind="loss_split"` с `amount`; ответ `choice={"health": X, "sanity": Y}` (X + Y = amount) применяет `lose`. Остаток цепочки откладывается (`PAUSING_KINDS`; 3084 «Мы все умрём!», 3089 «Ужасная правда») |
| `discard_clues`   | `target`, `any?`, `count?` (по умолчанию 1), `prompt?` | Сбросить улики из инвентаря: `any: true` — «может сбросить сколько угодно своих улик» (`pending kind="amount"`, варианты 0..N, ответ `choice={"amount": N}` → `spend`), без `any` — сразу `count` улик (нехватка — пропуск; 3089) |
| `exchange_health_sanity` | `target`, `source?` (health/sanity), `amount?` | Потратить здоровье/рассудок, восстановив столько же другого (Лили); направление/число — из `choice` (`source`/`amount`), если не заданы полями; нехватка — `skipped` |
| `gain`            | `target`, `clues?`, `focus?`, `resources?`  | Получить улики/собранность/ресурсы  |
| `spend`           | `target`, `clues?`, `focus?`, `resources?`, `clamp?` | Потратить (ошибка, если не хватает). `clamp: true` — «сбросить сколько есть, но не больше N»: при нехватке списывается остаток (может быть 0), ошибки нет (3003 «Становится только хуже», 3006 «Буря») |
| `gain_ticket`     | `target`, `transport`, `count?`             | Получить билет (train/ship/airship/caravan) |
| `modify_skill`    | `target`, `skill`, `amount`                 | Изменить навык: `+N` — улучшения, `−N` — ухудшения (жетоны ±1/±2, см. ниже) |
| `improve_skill`   | `target`, `skill?`, `amount?`               | Улучшить навык (жетон +1 за шаг, потолок +2); без `skill` — выбор навыка (`pending kind="skill"`) |
| `lose_improvement` | `target`, `skill?`                         | Сбросить 1 жетон улучшения (1218): без `skill` — выбор навыка среди имеющих жетон улучшения (`pending kind="skill"`, `skill_action="lose"`); смягчённо: «+2» → «+1», «+1» → жетон сброшен |
| `gain_item`       | `target`, `item_type`, `card_id?`/`card_external_id?`, `name?`, `subtype?`, `spell_kind?`, `max_cost?`, `from_reserve?`, `from_discard?`, `store_as?`, `skip_passive?` | Получить предмет: по карте (забирается из колоды/сброса/резерва), либо без id — из колоды/резерва по имени или фильтру; `from_reserve`/`from_discard` ОГРАНИЧИВАЮТ источники (только резерв и/или только сброс); `card_id`-ссылка `$choice.x` без выбора — fallback-поиск по фильтру. `from_reserve` с несколькими подходящими картами — `pending kind="item"` (выбор игрока). `store_as` — id полученной карты в `ctx.<store_as>` (3096); при получении артефакта и пассивке `artifact_to_weapon` (3103) — `optional`: взять артефакт-оружие вместо артефакта (ветви помечаются `skip_passive: true`) |
| `discard_item`    | `target`, `item_type`, `card_id?`/`card_external_id?`, `subtype?` | Сбросить предмет (`card_id` может быть ссылкой `$choice.x`; без id — последний подходящий) — в сброс/колоду по правилам |
| `discard_items`   | `target`, `item_type?`, `subtype?`, `select?`, `card_ids?`, `all?`, `prompt?`, `magical?`, `count?`, `store_as?`, `store_item_type?` | Сбросить НЕСКОЛЬКО предметов: `select: true` — игрок выбирает любое число подходящих карт инвентаря (можно ни одного; `pending kind="items"`, ответ `choice={"card_ids": [...]}`), остаток цепочки выполняется после ответа (3016/3018); без `select` — сбрасываются карты из `card_ids` (список id или `"$choice.card_ids"`); `all: true` — без выбора сбрасываются ВСЕ подходящие предметы («сбрасывает все свои вещи», 3159). Без `item_type` ищем по всем картам-предметам (активы, уникальные активы, заклинания, артефакты). `magical: true` — только волшебное имущество (заклинания + признак «волшебный», 3086); `count` при `select` — выбрать РОВНО столько (`required_count` в pending, кандидатов не больше — сбрасываются сразу); `card_ids` при `select` сужает круг кандидатов (3096: одна из взятых задач); `store_as` (+ `store_item_type`) — положить в `ctx.<store_as>` число сброшенных карт (3086: «повысьте безысходность на 1 за каждый сброшенный артефакт») |
| `gain_condition`  | `target`, `code?`, `subtype?`               | Получить состояние (из колоды по коду/категории или случайное) |
| `discard_condition` | `target`, `name?`, `subtype?`, `select?`   | Сбросить состояние по имени или категории; `select: true` (без `name`/`subtype`) — игрок сам выбирает своё состояние (`pending kind="condition"`, ответ `choice={"condition": "<имя>"}`; 3013) |
| `discard_defeated` | `remove?`                                  | Сбросить всё имущество побеждённых сыщиков (активы/уникальные/заклинания/артефакты/состояния — в колоды/сброс по правилам; билеты/улики/собранность/ресурсы — в коробку/банк); `remove: true` — убрать и самих побеждённых сыщиков из `state.investigators` («фишки и листы в коробку») |
| `discard_tickets` | `transport?`, `target?` (`all` по умолчанию) | Убрать билеты (все или только указанного транспорта) у всех сыщиков или у цели шага (`self`/`other`/`active`/player_id) |
| `move`            | `target`, `to_location?`, `random_location?` | Переместить сыщика; `random_location: true` — в случайную локацию (верхний жетон банка улик; пустой банк — выбор ведущего) (1219) |
| `delay`           | `target`                                    | Задержать (пропуск хода)            |

**Динамические количества.** Числовые поля разметки (`health`/`sanity` в
`restore`/`lose`, `clues`/`focus`/`resources` в `gain`/`spend`, `count` в
`gain_ticket`, `amount` в `modify_skill`/`improve_skill`/уроне монстру)
могут быть ссылками `$ctx.<key>` — например, `lose: {"sanity": "$ctx.count"}`
после шага `count`. Строка в поле типа `Ref` обязана начинаться с `$`
(иначе ошибка валидации, а не тихий ноль).

**Состояния — это карты.** `gain_condition` тянет карту из колоды
состояний (`state["condition_deck"]`), а не создаёт «из воздуха»:

- `{"op": "gain_condition", "code": "debt"}` — случайная карта «Долг»
  (по коду типа `meta.code`; названия дублируются между дополнениями,
  поэтому ищем по коду);
- `{"op": "gain_condition", "subtype": "Безумие"}` — состояние категории
  «Безумие» (`Card.subtype`, нормализуется `traits.parse_traits`);
- `{"op": "gain_condition"}` (без фильтров) — случайное состояние из
  колоды (тянется **снизу**, колода двусторонняя).
- `{"op": "discard_condition", "subtype": "Дар"}` — сбросить состояние
  категории «Дар»; `name` — конкретное состояние.

Дубликат состояния (карта с таким именем уже есть) сбрасывается, и
тянется следующая — «не более одного экземпляра каждого».

Коды состояний — enum `ConditionCode` (`state_models.py`): `debt`,
`blessing`, `curse`, `dark_pact`, … Имя карты (`CardItem.name`) берётся
из вытянутой карты и служит для отображения/проверок (`has_condition`).
| `defeat`          | `target`                                    | Выбывание (смерть/безумие)          |

### Проверки и ветвления

| op                | Параметры                                   | Что делает                          |
|-------------------|---------------------------------------------|-------------------------------------|
| `check`           | `skill`, `modifier?`, `rerolls?`, `then`, `else?` | Проверка навыка; ветвление по успеху |
| `check_by_successes` | `skill`, `modifier?`, `branches`, `use_ctx_successes?` | Ветвление по числу успехов (0 / 1–2 / 3+); `use_ctx_successes` — взять успехи из `ctx.successes` (оборот по успехам лица) |
| `if`              | `condition`, `then`, `else?`                | Условное ветвление (без броска)     |
| `count`           | `what` (`gates`/`monsters`/`clues`/`rumors`/`processes`/`ongoing`/`investigators`/`defeated`/`delayed`/`elder_tokens`/`card_tokens`/`conditions`/`items`/`tickets`/`clues_inventory`/`destroyed_cities`/`adventures`/`health`/`sanity`/`focus`), `location?`, `symbol?`, `kind?`, `card_id?`/`name?`, `subtype?`, `item_type?`, `place?`, `division?`/`doom_value?`, `target?`, `store_as?`, `half?`, `subtract?` | Посчитать объекты и положить число в контекст: `ctx.<store_as>` (по умолчанию `ctx.count`). Дальше число подставляется ссылкой (`lose: {"sanity": "$ctx.count"}`); `location` понимает спец-значения (`expedition`, `ruins`, `gate`, `gate:<знак>`), `symbol` для врат — `"omen"` (текущий знак жетона знамений) или конкретный знак (`красный`/`red`). `what="items"` — карты-предметы инвентаря сыщика (`item_type?` — вид; `subtype?` — признак, напр. «Вещь»: «потеряйте 1 здоровье за каждую оставшуюся вещь», 3016). `half: true` — половина насчитанного (округление вверх: «половина [число сыщиков]», «половина числа врат»); `subtract` — вычесть число или ссылку `$ctx.*` (не меньше 0: «каждый жетон здоровья сокращает нужное число улик на 1», 3045). `what="health"`/`"sanity"` — текущие здоровье/рассудок сыщика (`target`: «теряет всё здоровье, кроме 1» — `count` + `subtract: 1` → `lose`, 3156); `what="focus"` — жетоны собранности сыщика (3151). `magical: true` (для `what="items"`) — только волшебное имущество (3086); `multiply` (число или `$ctx.*`) — умножить результат «по 2 рассудка за каждое соглашение» (3095) |

`then`/`else`/`branches[*].steps` — вложенные списки шагов.

**Единый менеджер проверок (`engine/checks.py`).** ВСЕ проверки навыков
(эффекты `check`/`check_by_successes`, действия, бой, контакты) идут через
`checks.perform_check(game, player_id, skill, *, modifier, rerolls,
combat, monster_token_id, use_options, rng)`. Количество кубиков
формируется ДО броска: навык + бонусы пассивок сыщиков в локации
(`investigator_check_bonus`) + бонусы имущества (`inventory_combat_bonus`
в бою — один наибольший с устойчивостью; `inventory_check_bonus` вне боя
— СУММА по картам) + `modifier`. Порог успеха — с учётом
Благословения/Проклятия.

**Строгий optional перебросов (после броска).** «Можете перебросить» и
улики — НЕ автоматические и НЕ объявляются заранее: после броска, если
есть промах и доступные опции, проверка ПРИОСТАНАВЛИВАЕТСЯ — создаётся
`pending kind="check_reroll"` с моделью `PendingCheck` (кубики, порог,
варианты). Опции (`CheckOffer`): способности имущества `op=reroll_dice`
(`effect_hooks.inventory_reroll_entries`: `on_check`, в бою также
`on_combat`, фильтры `skill`/`scope`, `once_per_round`), правило улик
(`clue` — 1 улика перебрасывает `dice_per_clue` кубиков по пассивке
`clue_reroll`/Триш) и правило собранности (`focus` — 1 жетон собранности
перебрасывает 1 кубик; тратить можно любое число жетонов, максимум 2
жетона у сыщика — `MAX_FOCUS`). Цена опции (`cost`, `discard_self`)
показывается в
`description` и списывается при согласии (`checks.apply_offer`).
Ответ — `/reaction`: `apply=false` — отказ (результат остаётся как есть,
намеренный провал возможен), `apply=true` + `choice={"option": id}` —
переброс. После переброса, если промах остался и есть ещё опции, ставится
НОВЫЙ вопрос (варианты спрашиваются по очереди); опция карты — один раз
за проверку (`used`). Итог — `ReactionResolveResult.check`
(`CheckSummary`), `CheckResult.clues_spent` — единственный источник правды
о потраченных уликах. Пауза возможна в эффектах (ветвление откладывается
в `pending.steps` как `check_by_successes` с `use_ctx_successes`), в
действиях (`CheckActionResume`: действие дозавершается с `preset_check`)
и в бою (`CheckCombatResume`: `combat.resume_after_check` продолжает
стадию ужаса/ущерба).
- Что решается ДО броска: только количество кубиков (`bonus_dice`, «можете
  бросить 1 доп. кубик» — pre-flight опции `engine/options.py`).
- Перебросы — только в проверках: `op=roll_die` (чистый d6) — не проверка.
- Порог успеха (Благословение/Проклятие) применяется и к перебросам.

### Монстры и поле

| op                | Параметры                                   | Что делает                          |
|-------------------|---------------------------------------------|-------------------------------------|
| `damage_monster`  | `token_id?` (или из ctx), `amount`          | Урон монстру (работает и для эпических) |
| `remove_monster`  | `token_id?`                                 | Убрать монстра эффектом (эпического нельзя) |
| `remove_monsters_in_location` | `location?`                     | Сбросить ВСЕХ монстров локации (по умолчанию ctx.location); эпические пропускаются (`skipped`) |
| `spawn_monster`   | `location?`, `each_location?`, `player_id?`, `card_external_id?`/`card_id?`, `name?`, `count?`, `toughness?`, `epic?`, `horror?`, `damage?` | Выложить монстра(ов); карта по `external_id` — версионируемая разметка; без карты/имени — вслепую из колоды обычных монстров; `each_location` — фильтр локаций (`named_city` — именные города, `city`/`wild`/`sea` — по типу, `gate` — с вратами, `{"monster": "Культист"}` — локации, где лежит такой монстр: 3028): по `count` монстров в КАЖДУЮ (1231); `player_id` — локация указанного сыщика, если `location` не задана («в локацию с ведущим сыщиком»: 3167, `player_id: "$ctx.player_id"`); у каждого `on_spawn` |
| `heal_monster`    | `token_id?`, `amount?`, `full?`, `all?`     | Восстановить здоровье монстра (снять раны; `full` — полностью; `all: true` — ВСЕ монстры поля, 3004) |
| `surge`           | `location?`                                 | Наплыв монстров: в локацию `location` (по умолчанию `ctx.location` — локация сыщика/слуха) выкладывается монстров по памятке фазы Мифа (`mythos.surge_in_location`, 3057 «Призванные в наш мир»); врата не открываются. Без локации — обычный наплыв по вратам знамения (`mythos.monster_surge`) |
| `move_monster`    | `token_id?`, `to_location`                  | Переместить монстра                 |
| `move_toward`     | `target_kind`, `player_id?`/`token_id?`, `toward_player_id?`/`toward_token_id?`/`toward_location?`, `distance?` | Двинуть сыщика/монстра на N локаций к цели по кратчайшему пути (BFS) |
| `nearest_location`| `target_kind`, `from?`, `exclude?`, `store_as?`, `store_player_as?`, `store_ties_as?` | Ближайшая локация: объект (investigator/monster/clue/gate/expedition) или тип (city/wild/sea); BFS по путям, расстояние — число путей; `store_ties_as` — все равноудалённые ближайшие (при равенстве выбирает игрок) |
| `open_gate`       | `location?`, `symbol?`, `random_location?`, `from_discard?`, `count?` | Открыть врата (с монстром). Без локации (в т.ч. `random_location`) тянет верхний жетон стопки врат: локация и знак — с жетона; пустая стопка → сброс в стопку; пусто → +1 doom. Явная локация — берёт совпадающий жетон или открывает без жетона. `from_discard: true` — открыть врата из СБРОСА жетонов врат (`count` — сколько; по умолчанию — врат по памятке фазы Мифа: 3165 «Прорыв врат»). Локация последних открытых врат кладётся в `ctx.gate_location` (3172) |
| `close_gate`      | `location?`                                 | Убрать (сбросить) врата с поля в локации (по умолчанию ctx.location); жетон врат возвращается лицом вверх в сброс |
| `discard_gates`   | `symbol?`, `location?`                      | Снять врата с поля в сброс врат: `symbol` — `"omen"` (текущий знак жетона знамений), конкретный знак (`красный`/`red`) или не задан (все врата); `location` — фильтр по локации врат (id/имя или `$choice.location`); монстры и улики в локациях остаются |
| `advance_omen`    | `steps?` (по умолчанию 1; может быть ссылкой/отрицательным) | Сдвинуть жетон знамений (отрицательный — против часовой стрелки); +1 doom за каждые врата, совпавшие с новым знаком (`mythos.advance_omen`) |
| `draw_mythos`     | —                                           | Вытянуть и разыграть следующую карту Мифа целиком (`mythos.resolve_mythos`: символы + текст); пустая колода — шаг пропускается (в логе `DrawMythosLog.error`, 3054 «Зло никогда не спит») |
| `set_omen`        | `index?`, `choose?`, `advance_doom?` (по умолчанию НЕТ), `prompt?` | Поставить жетон знамений на деление круга (0..3): `choose=true` — вопрос игроку (`pending kind="omen"`, выбирается КОНКРЕТНОЕ положение, а не знак), `index` — сразу; `advance_doom=true` считает doom за врата нового знака (3011 «Доброе предзнаменование» — без повышения безысходности) |
| `reckoning`       | `times?` (по умолчанию 1; может быть ссылкой), `scope?` (`all`/`monsters`/`mythos`/`conditions`), `ones?` | Разыграть Расплату `times` раз (`effect_hooks.apply_reckoning`): `scope` — какие источники (`all` — все; `monsters` — только монстры на поле, 3025; `mythos` — только активные карты Мифа, 3026; `conditions` — только состояния, 3027); `ones: true` — «на всех бросках выпадают единицы» (`dice.OnesRng`, 3027) |
| `remove_encounter_cards` | `deck?` (`expedition` по умолчанию), `location?`, `shuffle?` | Изъять в коробку все карты локации из колоды контактов (и из сброса колоды), затем перемешать; без `location` — локация текущей экспедиции (`expedition`, `ruins` и др. спец-значения) |
| `discard_reserve` | `max_cost?`                                | Сбросить карты резерва активов в сброс колоды активов; резерв НЕ добирается (3030 «Обнищание»). `max_cost` — только активы с ценой не выше указанной (3095 «Коррумпированный бизнес»: «активы стоимостью 2 или меньше») |
| `fill_reserve`   | `count?` (по умолчанию 4)                   | Выложить в резерв до `count` верхних карт колоды активов (при исчерпании — перемешанным сбросом; 3030 Расплата: «выложите в резерв 4 верхние карты из колоды активов») |
| `return_solved_mystery` | `count?` (по умолчанию 1)             | Вернуть последние разгаданные тайны в колоду тайн и перемешать её; число разгаданных тайн уменьшается (3007 «Всё напрасно»: «Замешайте разгаданную тайну обратно в колоду») |
| `set_doom`       | `value?` (по умолчанию 0)                   | Установить безысходность в значение (через `mythos.modify_doom` — с пробуждением и триггерами `on_doom`; 3046: «повысьте безысходность до 0») |
| `remove_assets_by_cost` | `min_cost?` (число или ссылка)        | Убрать в коробку активы с ценой не меньше `min_cost` из колоды активов (неоткрытые и сброс) и резерва; резерв не добирается (3048 «Стёртый из общества») |
| `for_each_investigator` | `steps`, `same_location?`, `location_type?` | Применить шаги к каждому сыщику; в контекст каждого кладутся его `player_id` и `location` (локация ЭТОГО сыщика) — «сбросьте 1 монстра из своей локации» (3021) работает через `choose_monster`/`remove_monsters_in_location` без явной локации |
| `skip_damage`     | —                                           | Способность монстра: пропустить проверку ущерба (combat читает флаг из лога) |
| `start_combat`    | `token_id?`, `player_id?`, `all_in_location?` | Немедленный бой (pending kind=combat); `all_in_location: true` — с КАЖДЫМ монстром в локации сыщика: по pending на монстра в очередь в порядке выкладки (3088 «Несметная орда») |
| `ambush`          | `card_external_id?`/`card_id?`, `name?`, `player_id?`, `victory_steps?`, `otherwise_steps?` | Засада: бой сразу; после контакта применяются `victory_steps` («если победили») или `otherwise_steps` («в противном случае»); монстр сбрасывается |
| `modify_doom`     | `amount`                                    | Сдвинуть безысходность              |
| `advance_mystery` | `amount?`, `solve?`                         | Приоткрыть текущую тайну: прогресс +`amount`; разгадка при достижении `target` (из `mystery_target` карты) или `solve: true`; переход к следующей тайне; при `solved ≥ required` — победа (`state.outcome = "victory"`) |
| `end_game`        | `result` (`victory`/`defeat`), `reason?`    | Завершить партию по правилу карты (`state.outcome`; сервис переводит игру в `finished` и пишет лог) |
| `place_elder_token` | `place` (`omen`/`doom`/`location`/`investigator`/`ongoing`), `count?`, `division?`/`symbol?` (круг знамений), `doom_value?`, `location?` (по умолчанию ctx.location), `player_id?` (по умолчанию ctx.player_id), `card_id?` (для `ongoing` — по умолчанию карта-источник) | Положить жетон(ы) Древних: на деление круга знамений (`division` — индекс или `symbol` — на КАЖДОЕ деление с символом), на деление шкалы безысходности, в локацию, сыщику («ваши жетоны Древних»), на активную карту Мифа (слух/процесс) |
| `discard_elder_token` | те же параметры + `count?`, `all?`, `kind?` (`rumor`/`process`/`any`) | Снять жетон(ы) Древних (по `count` с каждого подходящего места; `all: true` — все). `place="ongoing"` + `kind` — взять активную карту этого вида с жетонами (не подставляя карту-источник): «Сбросьте с карты слухов 1 жетон Древних» (3093) |
| `modify_sheet_tokens` | `kind` (`sanity`), `amount?`                | Изменить жетоны на листе Древнего (рассудок; отрицательное — снять, не ниже 0) |
| `discard_ongoing` | `card_id?` (по умолчанию `$ctx.ongoing_card_id`), `name?`, `kind?` (`rumor`/`process`/`any`), `select?`, `prompt?` | Прекратить слух / сбросить процесс (убрать активную карту Мифа из игры); `select=true` — «прекратите 1 слух на выбор игрока» (3022): одна подходящая карта снимается сразу, несколько — `pending kind="ongoing"`, ни одной — пропуск |
| `place_card_token` | `kind` (enum `CardTokenKind`: `clue`/`elder`/`health`/`sanity`/`monster`/`focus`), `count?`, `card_id?` (по умолчанию `$ctx.ongoing_card_id`), `scope?` (`ongoing`/`personal`), `player_id?` | Положить жетоны на активную карту Мифа (улика/Древние/здоровье/рассудок/побеждённый монстр — 3046/собранность — 4450) или на карту личной истории (`scope="personal"`, `player_id`/ctx). Виды жетонов — единый enum `state_models.CardTokenKind` (он же в `CardTokens`, `ongoing.CARD_TOKEN_KINDS`, `personal.TOKEN_KINDS`, `count`, `card_tokens_at_least`) |
| `discard_card_token` | те же параметры + `all?`               | Снять жетоны с активной карты Мифа / личной истории |
| `play_disaster` | —                                          | Разыграть верхнюю карту бедствия (`disaster_deck`, эффект `on_disaster`, карта в сброс) |
| `destroy_city` | `location?` (по умолчанию ctx.location)     | Разрушить город («Разрушенные города» → `state.destroyed_cities`) |
| `start_adventure` | `series`, `stage?` (`I`)                   | Открыть случайную карту приключений серии/этапа (`on_enter` новой карты) |
| `complete_adventure` | `next_series?`, `next_stage?`           | Завершить активное приключение (`$ctx.adventure_card_id`): следующий этап той же серии или убрать |
| `set_adventure_location` | `location?` (по умолчанию ctx.location) | Положить жетон приключения в локацию (приключение по `$ctx.adventure_card_id`) |
| `set_expedition` | `location?` (id/имя/номер или `$choice.location`; по умолчанию ctx.location), `remove?` | Поставить/переместить жетон экспедиции (`GameState.expedition`); `remove: true` — убрать жетон с поля; неизвестная локация — ошибка |
| `resolve_personal_story` | `outcome` (`reward`/`consequence`), `player_id?` | Разрешить личную историю сыщика: запомнить исход и карту награды/последствия |
| `place_clue`      | `location?`, `count?`, `from_bank?`         | Выложить улику из банка жетонов: без `location` — в локацию с лица жетона; с `location` — в указанную (лицо игнорируется, но помнится в `token_location_id`); `from_bank: false` — не тянуть жетон (шаги после выбора ведущего); пустой банк/сброс → `pending kind="location"` ведущему |
| `discard_clue`    | `location?`                                 | Сбросить улику с поля               |
| `take_clue`       | `target`, `location?`                       | Взять улику с поля в локации (в инвентарь сыщика); нет улики — `taken=False` |
| `move_clue`       | `from?`, `to`                               | Переместить улику с поля (в занятую локацию можно — по справочнику) |

**Лист Древнего (`on_omen`, `on_doom`, `on_awakening`, `on_start`).**
Эффект листа Древнего (`Card.effect` карты `game.ancient`) применяется по
триггерам: `on_start` — сетап партии (после стартовых эффектов сыщиков,
`player_id` — ведущий сыщик), `on_omen` — при сдвиге жетона знамений
(`mythos.advance_omen`), `on_doom` — при изменении безысходности
(`mythos.modify_doom`), `on_awakening` — при пробуждении, `on_reckoning`
— Расплата. Жетоны Древних хранятся в `Game.state["elder_tokens"]`
(`ElderTokensState`: `omen`, `doom`, `locations`, `investigators`,
`sheet_sanity`); операции `place_elder_token`/`discard_elder_token`/
`modify_sheet_tokens` и условия `elder_tokens_at_least`/
`sheet_tokens_at_least` работают с ними. `modify_doom` в шаге понимает
динамическое `amount` (`"$ctx.omen_elder_tokens"`). Пример (Азатот):
`{"trigger": "on_omen", "steps": [{"op": "modify_doom", "amount":
"$ctx.omen_elder_tokens"}]}`.

**Активные карты Мифа (слухи/процессы).** Слух (`Процесс — слух`) и
процесс лежат в `Game.state["rumors"]`/`["processes"]` (`list[OngoingCard]`
— можно несколько одновременно); `OngoingCard.location_id` — локация
слуха (парсится при постановке: «локация N» → `space-N`, названия — по
карте мира), `OngoingCard.tokens` — жетоны на карте (`CardTokens`:
`clue`/`elder`/`health`/`sanity`). При постановке применяется `on_enter`
(«Когда эта карта входит в игру, …»); **стартовые жетоны Древних** слуха
(«Слух · жетонов Древних: N» — `data.sides[0].elder_tokens`) кладутся на
карту до `on_enter`, затем проверяются правила `on_state_check`
(`effect_hooks.apply_ongoing_checks` — 3093/3099/3101/3102/3103; также
после операций с жетонами и прекращения карты). Слух без фиксированной
локации может перечислять области контакта `encounter_areas`
(`expedition`/`ruins` — 3101 «Старинные реликвии»;
`encounters._rumor_available_at`). Жетон слуха в локации по-прежнему
парсится из текста (`parse_rumor_location`); активные карты также получают
триггеры `on_rest`/`on_acquire`/`on_gate_open`/`on_defeat`/`on_reckoning`
через `effect_hooks.apply_ongoing_trigger` (контекст
`$ctx.ongoing_card_id`/`source_card_id` — своя карта для каждой).
Операции `discard_ongoing` («прекратите этот слух» / «сбросьте эту
карту»), `place_card_token`/`discard_card_token`; жетоны Древних на
слухах — `place="ongoing"` (`place_elder_token` или `place_card_token
kind="elder"`); условия `ongoing_at_least`, `card_tokens_at_least`
(без `card_id` — сумма по всем активным картам).

**Бой: устойчивость монстров, бонусы имущества, панель культистов.**
- Устойчивость монстра читается из текста оборота карты
  (`state.monster_resistances`: «Физическое/Магическое сопротивление» или
  «... устойчивость») и хранится в `Monster.physical_resistance` /
  `magical_resistance`.
- Бонусы имущества к боевой проверке считает
  `effect_hooks.inventory_combat_bonus` (вызывается из
  `checks.perform_check(combat=True, monster_token_id=...)`): берутся
  шаги `bonus_dice` (`scope` any/combat, `skill` — любой или нужный;
  `if` раскрывается) со стороны/extra с триггером `on_combat`; по правилу
  применяется **только один, наибольший** бонус (числовые бонусы карт не
  складываются), а свойства без бонуса (перебросы, эффекты `on_combat`)
  работают как обычно. Устойчивость фильтрует источники: магическая —
  нельзя бонусы от заклинаний (`spells`) и волшебного имущества
  (`traits.magical`); физическая — только они.
- **Панель «Культисты»**: боевые способности монстра «Культист» (проверки
  `on_horror_*`/`on_damage_*`, `on_defeat` и т.п.) берутся из эффекта
  карты Древнего (`game.ancient`, сторона 0), а не с карты «Культист»
  (она одна для всех Древних) — см. `effect_hooks.apply_monster_trigger`.

**Прелюдии, приключения, личные истории, бедствия.**
- Прелюдия партии (`Game.prelude`, лобби `prelude_id`, `state.prelude`):
  `on_start` — сетап («После подготовки к игре …»), а также `on_omen`/
  `on_doom`/`on_awakening`/`on_reckoning` — правила на всю партию
  (`preludes.apply_prelude_trigger`).
- Приключения (`state.adventures: list[AdventureState]` — можно несколько
  одновременно): `start_adventure`/`complete_adventure` (следующий этап
  серии I→II→…; `on_enter` новой карты, `$ctx.adventure_card_id`),
  `set_adventure_location` (жетон приключения), условие
  `adventure_active`. В локации с жетоном приключения доступен «Особый
  контакт» (source="adventure").
- Личные истории (`InvestigatorState.personal_story`): при старте
  выдаётся карта «Личное задание» сыщика (если включено дополнение);
  `resolve_personal_story` (`reward`/`consequence`), жетоны на карте
  задания — `place_card_token`/`discard_card_token`/`card_tokens_at_least`
  с `scope="personal"`, условие `personal_story_resolved`.
- Бедствия и разрушенные города (`state.disaster_deck`,
  `state.destroyed_cities`): `play_disaster` (эффект `on_disaster`),
  `destroy_city`, условие `city_destroyed`; разрушенный город теряет
  базовые контакты (вместо них `EncounterDeck.DESTROYED` — «Контакт в
  разрушенном городе») и не считается городом (нельзя приобретать
  активы).

**Тайны (`advance_mystery`, `end_game`).** Активная тайна лежит в
`Game.state["mysteries"]` (`mysteries.MysteriesState`): `required` —
сколько тайн нужно разгадать для победы (из листа Древнего: 3 по
умолчанию, 4 — «Возрождение Старцев», 2 — Ньярлатхотеп/Хастур),
`solved`, `current` (`ActiveMystery`: `progress`, `target`, `is_final`).
`advance_mystery` двигает прогресс, разгадывает тайну при достижении
порога (`Card.effect["mystery_target"]`, см. `mysteries.mystery_target`)
или `solve: true`, открывает следующую тайну из `mystery_deck`; при
`len(solved) >= required` ставит `state.outcome = "victory"`. После
пробуждения Древнего (`mythos.modify_doom`, doom → 0) тайны получают
`is_final`/`final_active`. Правило листа Древнего «приключение вместо
новой тайны» (Ми-го) — поле стороны `adventure_instead_of_mystery`
(`series`, `stage`, `after_solved`): после `after_solved` разгаданных
тайн вместо новой тайны открывается приключение серии, а `advance_mystery`
продвигает приключение (`mysteries.adventure_instead_rule`). `end_game`
ставит `state.outcome`
(`"victory"`/`"defeat"`) для разметки правил поражения. Партию в
`Game.Status.FINISHED` переводит сервис (`services._apply_outcome`)
после сохранения state.

**Засада (`ambush`).** По правилу «Засада» нападающий монстр НЕ
выкладывается на поле обычным образом: его `on_spawn` не разыгрывается,
бой начинается сразу (`pending kind=combat`), а по окончании боевого
контакта монстр сбрасывается, даже если не побеждён (`Monster.ambush`,
сброс — в `combat._finalize_ambush`). Монстр берётся по карте
(`card_external_id`) или вслепую из колоды обычных монстров. Несколько
засад подряд (в одной Расплате) не теряются: каждая создаёт монстра и
ставит свой бой в очередь `pending_choices`; бои разрешаются по одному
через `/fight` (голова очереди).

Исходы боя: `victory_steps` («если победили») и `otherwise_steps`
(«в противном случае») хранятся в `pending(kind="combat")` и
применяются сервисами, когда контакт ЗАВЕРШЁН: ответ `/fight`
содержит ключ `aftermath` (`applied`, `monster_defeated`, `log`).
Если бой приостановился на реакцию, шаги переносятся в pending реакции
и применяются после её разрешения. В шагах исходов доступны
`$ctx.player_id`, `$ctx.location`, `$ctx.monster_token_id` (контекст
боя); значения внешнего контекста эффекта не переносятся.

**Случайная локация и жетоны.** В `Game.state`:
`gate_deck: Deck[GateToken] | None` — стопка жетонов врат (`cards` лицом
вниз, `cards[0]` — верх; `discard` лицом вверх) и
`clue_deck: Deck[ClueToken] | None` — банк жетонов улик (та же модель
`Deck`, что у карт). Данные — `data/tokens.json` (парсер
`scripts/parse_token_components.py`): 27 жетонов врат (локация + знак +
дополнение) и 55 улик (по одной на локацию карты мира: 36 core, 6 utp,
7 dl и 6 mom — локации антарктического поля: `plateau-of-leng`,
`city-of-elder-things`, `snowy-mountains`, `frozen-waste`, `lake-camp`,
`miskatonic-outpost`). `None` — партия
без модели жетонов (legacy-состояния): тогда `open_gate`/`place_clues`
работают по упрощённым правилам.

- **Открытие врат** (`open_gate` без локации, `random_location` у
  `open_gate`): верхний жетон стопки → врата в локацию с его лица, знак —
  с жетона; пустая стопка → сброс перемешивается в стопку; пусты оба →
  +1 безысходность. Закрытие врат (`close_gate`) кладёт жетон в сброс.
- **Случайная локация**: `mythos.random_location(game)` сбрасывает
  верхний жетон банка улик (лицом вверх в сброс) и возвращает локацию с
  его лица; банк при исчерпании перемешивается из сброса; если пусты оба —
  `None` (локацию выбирает ведущий, см. `mythos.lead_location_pending`).
- **Улики**: `place_clues`/`place_clue` тянут жетон из банка (лицо →
  локация; явная локация лицо игнорирует, но запоминает в
  `ClueOnBoard.token_location_id`); `discard_clue` возвращает жетон в
  сброс, `take_clue` переносит лицо в `ClueItem.location_id`, `gain` улик
  тянет жетоны из банка, `pay_clues` возвращает потраченные жетоны в
  сброс. Если для случайной улики жетонов нет — `pending kind="location"`
  ведущему (`CluesResult.pending_ids`).
- **Публичный state**: `gate_deck`/`clue_deck` — в `HIDDEN_DECK_KEYS`
  (`remaining` + открытый `discard`); лицо улик на поле скрыто.

### Служебные

| op                | Параметры                                   | Что делает                          |
|-------------------|---------------------------------------------|-------------------------------------|
| `discard_self`    | —                                           | Сбросить карту-источник             |
| `flip_self`       | `apply_back?`                               | Перевернуть карту (лицо/оборот); `apply_back` — сразу применить оборот (откат) |
| `prevent_loss`    | `amount`                                    | Защита от потери (реакция): уменьшить остаток потери |
| `bonus_dice`      | `amount?`, `skill?`, `scope?`, `once_per_round?` | Пассивка: доп. кубики на проверку (любой навык/указанный; `scope`: any/combat) — читает `investigator_check_bonus`; `once_per_round` — опция «можете» раз в раунд (Лола): срабатывает только если выбрана в pre-flight (`use_options` содержит `passive:<owner_id>:bonus_dice`) |
| `reallocate_improvements` | `spend?`, `improve?` ({навык: сколько}; можно в `choice`) | Перераспределить жетоны улучшений (Лола): тратится ровно величина жетона улучшения (`skill_tokens`), «+2»-жетон нельзя разменять на один пункт; суммы совпадают, улучшить — не выше +2; ошибки — `skipped` |
| `clue_on_other_condition` | — | Пассивка Жаклин: когда ДРУГОЙ сыщик берёт состояние (кроме обычных, не «обычный» признак), ставится `pending optional` (`passive_op`, `reveal_card_id`); +1 улика и «раз в раунд» — только при согласии; лог `GainConditionLog.clue_offers` |
| `clue_to_sanity`  | —                                           | Пассивка Нормана: раз в раунд 1 рассудок вместо недостающей 1 улики — только если выбрана pre-flight опция (`use_options` содержит `passive:<id>:clue_to_sanity`); читают `plan_clue_payment`/`pay_clues` |
| `remove_debt_once` | —                                          | Пассивка Дженни: при взятии «Долга» (своего или чужого) ставится `pending optional` (`passive_op`); при согласии состояние сбрасывается и карта возвращается в колоду; лог `GainConditionLog.debt_offers` |
| `move_after_close_gate` | —                                     | Пассивка Акачи: закрыв врата в контакте в Иных мирах (`ctx.encounter_kind == "otherworld"`), предложить перемещение в локацию с вратами/уликой (`optional` → `choose_location`) |
| `close_gate_ends_rumor` | —                                   | Пассивка слуха (3044): если в ходе контакта, разыгранного этой картой (`resolve_encounter` пробрасывает `ongoing_card_id`), сыщик закрывает врата — вместо этого слух прекращается (`CloseGateLog.ended_rumor`); читается и из `extra` с `trigger=passive` |
| `monster_check_cap` | `horror?`, `damage?`                      | Пассивка: ограничить ужас/ущерб монстра (Диана: ужас до 1) — читает `combat` |
| `prevent_delay`   | —                                           | Пассивка: сыщика нельзя задержать (Марк) — читает `_op_delay` |
| `double_improve`  | —                                           | Пассивка: улучшение навыка срабатывает дважды (Лили) — читает `improve_skill` |
| `clue_reroll`     | `dice_per_clue?` (по умолчанию 2)           | Пассивка Триш: улика, потраченная на переброс кубика, перебрасывает `dice_per_clue` кубиков — читает `effect_hooks.investigator_clue_reroll_dice` (улики тратятся только в проверках, см. `engine/checks.py`) |
| `reroll_dice`     | `amount?` (int / `"any"` / `"match"`), `skill?`, `scope?` (any/combat), `once_per_round?`, `cost?`, `discard_self?` | Пассивка имущества «можете перебросить …» (955 «Видения»; 268 «Счастливые кубики»): строгий optional ПОСЛЕ броска — опция в `pending check_reroll` (`check`), игрок выбирает сам; `amount`: N худших промахов / `any` — все промахи / `match` — 2 промаха с одинаковым значением (только если пара есть); `once_per_round` — раз в раунд на карту (`passive_uses`), `cost`/`discard_self` — цена переброса (в `description` опции, списывается при согласии) |
| `reveal_other_condition` | — | Пассивка 955 «Видения»: когда ДРУГОЙ сыщик берёт состояние (кроме обычных), ставится `pending optional` (`passive_op`, `reveal_card_id`, `source_card_id`); при согласии — `flip_self(apply_back=true)` карты-источника (оборот — `look_gate_tokens`); лог `GainConditionLog.reveal_offers` |
| `roll_die`        | `branches`                                  | Простой бросок d6 (НЕ проверка): ветвление по результату (`min`/`max`; границы могут быть `"half_investigators"` / `"investigators"`) |
| `optional`        | `cost?`, `steps`, `else?`, `prompt?`, `joint?` | Необязательный шаг «можете …»: ставит `pending_choice` (kind=optional); цена — улики/собранность/ресурсы/предмет (`item_type`+`subtype`); `else` — «В противном случае»; `joint=true` — «сыщики совместно тратят улики»: цена считается по ОБЩЕМУ числу улик всех сыщиков и платится группой (сначала ведущий, затем остальные; 3007/3026) |
| `choose_location` | `from?`, `adjacent?`, `path_type?`, `any_location?`, `max_distance?`, `locations?`, `player_id?`, `steps`, `prompt?` | Выбор локации игроком: `pending_choice` (kind=location), шаги с `$choice.location`; `path_type` — соседи только этого типа пути, `any_location` — любая другая локация карты мира, `max_distance` — локации не дальше N шагов от `from` (BFS по графу путей; Бьякхи) |
| `choose_monster`  | `location?`, `name?`, `gate_location?`, `any_location?`, `epic?`, `player_id?`, `steps`, `prompt?` | Выбор монстра игроком: `pending_choice` (kind=monster), шаги с `$choice.monster_token_id`; `any_location: true` — искать монстров в любой локации поля (Козлиное отродье); нет монстров — skipped, один — сразу |
| `forbid_encounter` | `player_id?` (по умолчанию ctx.player_id) | Запретить сыщику контакты в этой фазе контактов (`encounters_locked`; Гуг: «вы не можете вступить в другой контакт»); сбрасывается при входе в фазу контактов/новый раунд |
| `forbid_rest`     | —                                           | Пассивка активной карты Мифа (3024 «Под наблюдением»): `actions.do_rest` бросает `ActionError` — сыщики не могут отдыхать |
| `forbid_close_gate` | —                                         | Пассивка (3040 «Таинственное сияние»): `close_gate` возвращает `CloseGateLog(forbidden=True)`, врата остаются на поле |
| `forbid_expedition` | —                                         | Пассивка (3043 «Тайны прошлого»): `encounters.available_encounters` не предлагает экспедиционный контакт |
| `artifact_to_weapon` | —                                        | Пассивка (3103 «Вне времени»): при получении артефакта (`gain_item item_type="artifact"`) — `optional`: можно взять артефакт-оружие вместо артефакта |
| `acquire_successes` | `code?` (`pact`), `successes?` (4), `prompt?` | Пассивка (3095 «Коррумпированный бизнес»): при приобретении активов — pre-flight опция `passive:ongoing:<card_id>:acquire_successes` (`options._collect_acquire_successes`): взять состояние `code` ради +`successes` к результату проверки Общения (`actions.do_acquire`) |
| `flip_all_spells` | `target`                                   | Перевернуть все заклинания сыщика и разыграть эффекты НОВЫХ сторон (`on_play`) с rng «все единицы» (`dice.OnesRng`); `flip_self` внутри стороны пропускается, `choose_player` выбирает себя (`spell_self_choice`; 3092 «Необузданная магия») |
| `search_ambush`   | `player_id?`, `prompt?`                     | Пассивка (3100): вместо поискового контакта — засада (`AmbushStep` без карты, монстр вслепую из колоды); после победы — `resolve_encounter(ignore_ambush=True)` |
| `replace_doom_increase` | `steps`                               | Пассивка (3192 «Земля содрогнётся»): при `modify_doom` с `amount > 0` вместо сдвига безысходности выполняются вложенные `steps` (`ModifyDoomLog.replaced=True`, вложенный лог — в `.log`) |
| `awaken_ancient`  | —                                           | Перевернуть лист Древнего (`mythos.awaken`: `ancient_awakened`, последняя тайна, триггеры `on_awakening`); идемпотентно, `AwakenAncientLog.awakened` |
| `resolve_encounter` | `kind?`, `ignore_ambush?`, `force?`, `player_id?` | Разыграть контакт (`encounters.resolve_encounter`) — возобновление после засады 3100 (`ignore_ambush` отключает повторную засаду); `force=true` — без проверки доступности (3044: контакт в Ином мире из локации без врат); активная карта Мифа из контекста пробрасывается (`ongoing_card_id`) |
| `choose_gate_token` | `count?` (по умолчанию 2), `prompt?`, `steps` | Посмотреть верхние жетоны врат и выбрать один: выбранный — наверх стопки, остальные — под низ; при нехватке сброс кладётся под низ; `pending_choice` (kind=gate_token), ответ `choice={"gate_token": N}` |
| `choose_effect`  | `variants` (`[{label?, steps}]`), `prompt?` | Выбор одного эффекта из вариантов («Разыграйте 1 эффект на свой выбор», 4528): `pending_choice` (kind=choose_effect), ответ `choice={"variant": N}`; один вариант — применён сразу; вариантов нет — `skipped`; шаги вариантов не биндятся заранее (контекст восстанавливается при ответе — работают `$ctx.*`, заполняемые шагами варианта) |
| `choose_gate`    | `symbol?`, `player_id?`, `prompt?`, `steps` | Выбор одних открытых врат на поле: `pending_choice` (kind=gate), ответ `choice={"location": "<id>"}`; `symbol` — фильтр (`"omen"`, знак или `$ctx.revealed_gate_symbol`); одни врата — применены сразу; врат нет — `skipped`; в `steps` доступны `$choice.location`/`$choice.symbol` |
| `look_gate_tokens` | `count?` (по умолчанию 3), `allow_single?`, `prompt?`, `steps` | Посмотреть `count` верхних жетонов врат и разложить заново (328 «Предсказание будущего», 955 «Видения»): любые — под низ стопки, остальные — наверх в любом порядке; `pending_choice` (kind=gate_tokens), ответ `choice={"gate_tokens_top": [...], "gate_tokens_bottom": [...]}` (индексы среди просмотренных; только один список — остальные возвращаются наверх в исходном порядке); в отложенных `steps` — `$choice.gate_tokens_top`/`$choice.gate_tokens_bottom` (id локаций); при <2 жетонах — `skipped`, стопка не меняется; `allow_single=true` — спрашивать и про 1 жетон (переложить под низ, 4535) |
| `reveal_gate_tokens` | `count?` (по умолчанию 1), `shuffle?` | Перевернуть верхние `count` жетонов врат лицом вверх в стопке (Мир грёз: `GateToken.face_up`; лежит так, пока жетон не возьмут или стопку не перемешают); `shuffle=true` — сначала перемешать стопку (все жетоны снова лицом вниз), как 3158 «Перемешайте стопку врат и переверните верхний жетон врат»; при нехватке жетонов сброс кладётся под низ (`RevealGateTokensLog`: `tokens`, `shuffled`, `skipped`) |
| `shuffle_gates`   | — | Перемешать стопку жетонов врат (`tokens.shuffle_gate_stack`: перевёрнутые лицом вверх снова лицом вниз, пустая стопка — из сброса; 3170 «Дверь в Туонелу») |
| `shuffle_encounter_deck` | `deck` (код колоды: `expedition`, `ruins`, …) | Перетасовать неоткрытые карты колоды контактов (сброс не трогает); нет/меньше 2 карт — `skipped` (3087 «Чудеса света», 3094 «Таинственная энергия», 3101 «Старинной реликвии») |
| `gate_token_location` | `store_as?` (по умолчанию `gate_location`) | Локация верхнего жетона стопки врат в `ctx.<store_as>` (стопка не меняется; пусто — пустая строка): «переместите монстра в локацию, указанную на верхнем жетоне врат» (3172) |
| `discard_portals` | `store_as?` (по умолчанию `portals`) | Сбросить ВСЕ порталы снов с поля; число сброшенных — в `ctx.<store_as>` (3162 «Сдвиг измерений») |
| `spawn_portal`    | `count?` (по умолчанию 1; может быть ссылкой) | Открыть `count` порталов снов (`portals.spawn_portal`): цели — локации Мира грёз из `portals.PORTAL_TARGETS`, ещё не занятые порталом; портал ложится в первую подходящую локацию по стопке врат (3162) |
| `choose_player`   | `player_id?`, `exclude_self?`, `location_type?`, `condition?`, `most_items?`, `steps`, `prompt?` | Выбор сыщика игроком: `pending_choice` (kind=player), шаги с `$choice.player_id`; один вариант — сразу; фильтры: `location_type` (city/wild/sea), `condition` (условие для кандидата как цели: 3153 «у которого есть хотя бы 1 актив-союзник»), `most_items: true` (только сыщик(и) с наибольшим числом карт-предметов: 3159; при равенстве выбирает игрок) |
| `grant_action`    | `target`, `action?`, `skill?`, `modifier?`  | Выдать сыщику доп. действие (вне очереди, `turn.granted_actions`); `action` ограничивает вид действия; `skill`+`modifier` — временный модификатор навыка на это действие |
| `modify_cost`     | `amount?`, `min?`                           | Пассивка: изменить цену карт резерва (читает `do_acquire`; Боб: −1, min 1) |
| `acquire_gift`    | —                                           | Пассивка: разрешить дарить купленные активы (Чарли; `AcquirePayload.recipients`) |
| `trade_anywhere`  | `items?`                                    | Свойство: обмен в любой локации (читает `do_trade`; Боб); `items` — какие виды предметов разрешены на расстоянии (None — любые; Жаклин: `["clue"]`) |
| `log`             | `message`                                   | Записать в лог применения           |

**Пассивки «раз в раунд».** Использованные пассивки хранятся в
`GameState.passive_uses` — список ключей `<player_id>:<op>` (сбрасывается
в `phases._reset_round_flags`); хелперы — `effects.passive_was_used`,
`effects.mark_passive_use`. «Можете»-пассивки не применяются сервером
сами: реактивные (Жаклин/Дженни) ставят `pending optional` и отмечаются
только при согласии; решения до проверки/оплаты (Лола/Норман) идут через
pre-flight опции (`engine/options.py`, `pending kind="confirm"`,
`use_options`) — см. раздел «Опции «можете» и pre-flight подтверждения».

**Оплата улик с пассивкой Нормана.** `effects.plan_clue_payment` /
`effects.pay_clues` списывают улики с учётом `clue_to_sanity`: если игрок
выбрал опцию `passive:<id>:clue_to_sanity` в pre-flight (`use_options`),
улик не хватает ровно на одну и пассивка ещё не использована в этом
раунде — недостающая улика заменяется 1 рассудком. Используется в
`spend`, цене `optional` (выбранные `use_options` сохраняются в pending),
`do_rest` (вход в Мир грёз).

**Жетоны навыков (улучшения/ухудшения) — `engine/skill_tokens.py`.**
Правила: у навыка один двусторонний жетон улучшения («+1» → «+2»,
потолок +2) и один жетон ухудшения («−1» → «−2»; нельзя ниже значения 1
и сильнее −2); жетоны улучшения и ухудшения одного навыка
нейтрализуют друг друга («+2» = два «+1», «−2» = два «−1»).
Хранилище: `InvestigatorState.skill_tokens` — `{навык: +1/+2/−1/−2}`
(один знаковый жетон на навык, нет ключа — жетона нет);
`temp_skill_modifiers` — временные модификаторы (выданное действие
`grant_action`), НЕ жетоны; `skill_modifiers` — зеркало нетто
(жетон + временный), его пересчитывает `skill_tokens.sync_modifiers`
(читает `state.effective_skill`). Операции: `skill_tokens.improve`,
`worsen`, `lose_improvement`, `improvement_skills`; `improve_skill`/
`modify_skill`/`reallocate_improvements` работают через них. Старые
партии мигрируют один раз (`skill_tokens_migrated`): из легаси
`improvement_tokens` (списки) и/или `skill_modifiers` (нетто).
`reallocate_improvements` (Лола): тратить с навыка можно ровно величину
его жетона улучшения («+2» целиком, не разменивается).

Лог применения шага — модель из `log_models` (union `EffectLogEntry` по
`op`), а не произвольный dict. Вложенные ветки (`branch`, `back_log`,
`results`) — тоже лог-модели. На границе API/WebSocket лог
сериализуется через `model_dump(by_alias=True)` (ключи `from`/`to`).

### Предметные колоды и резерв

В `Game.state`: `asset_deck`, `artifact_deck`, `spell_deck`, `unique_deck`,
`condition_deck`, `monster_deck`, колоды контактов, а также `gate_deck` и
`clue_deck` (жетоны); `asset_reserve` (4 карты активов лицом вверх).
**`Deck[T]` = неоткрытые + сброс**: `{"cards": [...], "discard": [...]}`;
`cards[0]` — верх, `cards[-1]` — низ. Пустая колода сразу
перетасовывается из сброса (`Deck.take_top/…`); у дженерик-`Deck` есть
`take_at`/`peek_top`/`put_top`/`put_bottom`/`ensure_cards` — для жетонов
врат/улик и эффектов вроде «посмотреть верхние жетоны».

- **Модели карт-предметов** — отдельные классы от общей базы `CardItem`:
  `AssetItem`, `UniqueItem`, `SpellItem`, `ArtifactItem`, `ConditionItem`
  (поле `kind`); корзины инвентаря типизированы
  (`Inventory.assets/uniques/spells/artifacts/conditions`). Уникальные
  активы НЕ смешиваются с обычными активами.
- `gain_item` без `card_id` — случайная карта из колоды: актив/артефакт —
  сверху, заклинание/состояние/**уникальный актив** — снизу
  (двусторонние колоды).
- `gain_item` по карте (`card_id`/`card_external_id`) — **строгий забор**:
  резерв → колода → сброс. Если конкретный экземпляр недоступен (у другого
  сыщика), ищется другая копия по имени в тех же местах; если карты нет в
  доступе (чужая рука, побеждённый сыщик, коробка) — не выдаётся.
  В логе `GainItemLog`: `skipped` (причина), `card_id`, `card_name`,
  `owner_player_id` (у кого карта) — индикация для UI. После поиска
  конкретной карты колода тасуется.
- Именованная карта (`gain_item name=...`): для активов сначала ищется в
  резерве (правило «если нужная карта лежит в резерве — берём оттуда»),
  затем в колоде/сбросе.
- `discard_item` с фиксированным `card_id`/`card_external_id`, которого нет
  у сыщика, ничего не сбрасывает; ссылка `$choice.*` без переданного
  выбора сохраняет детерминированный запасной вариант (последний предмет).
- **`from_reserve` — только для `item_type: "asset"`**: резерв содержит
  только обычные активы. Для артефактов/заклинаний/уникальных/состояний
  это ошибка валидации DSL (и `EffectError` в движке при вызове мимо
  валидации). Не-активы из резерва не берутся даже при некорректном state.
- Фильтры: `subtype` (признак/категория), `spell_kind`
  (Ореол/Чары/Ритуал), `max_cost` (цена актива), `from_reserve`
  (взять из резерва лицом вверх). Поиск: колода (сверху вниз) → сброс;
  после найденной карты **колода тасуется** (правило «Получение
  имущества»).
- **Дубликаты**: заклинание/состояние, копия которого уже есть, сбрасывается
  и тянется снова; если у сыщика уже все копии — карту он не получает
  (`GainItemLog.skipped`, без ошибки).
- **Выбор карты из резерва** (правило «Получение карты из резерва»):
  сыщик берёт из резерва одну подходящую карту **на свой выбор**.
  `gain_item` с `from_reserve`: несколько подходящих карт → `pending
  kind="item"` (`options` — id карт, `choices` — названия/цены,
  `GainItemLog.pending/pending_id/options`); одна — берётся сразу; ни
  одной — добор из сброса (`from_discard`) или пропуск. Ответ —
  `/reaction` с `choice={"card_id": N}`. Остаток цепочки эффекта после
  `gain_item` откладывается до ответа (`effects._attach_continuation`,
  `reactions.append_pending_steps`).
- «Задача» (`Card.subtype` = «Задача») — обычный подтип (личное задание;
  бывает и у уникальных, и у обычных активов): отдельного исключения из
  случайных выдач нет. «Возьмите случайный актив» берёт только обычные
  активы: уникальный — лишь по прямому указанию.
- `discard_item` возвращает карту по правилам: двусторонние
  (заклинания/состояния/уникальные активы) сразу замешиваются в колоду,
  остальные — в сброс.
- **Значения фильтров — enum’ы** (`traits.py`): `ItemCategory`,
  `ConditionCategory`, `SpellKind`, `ItemSubtype`, union `TraitTag`.
  В DSL поля `gain_item.subtype`/`discard_item.subtype`,
  `gain_condition.subtype`/`discard_condition.subtype`, `spell_kind` и
  `optional.cost.subtype` типизированы: значения русские (как в картах),
  опечатка/неверный регистр — ошибка валидации разметки.
- `ConditionItem.subtype` хранит признак карты; если у предмета тега нет,
  фильтр по категории берёт его из `Card` (fallback), поэтому старые/
  тестовые состояния тоже сбрасываются по категории.
- «Приобретение активов» покупает **только из резерва** (сумма цен ≤
  успехов Общения); вместо покупки можно сбросить 1 карту резерва; после
  действия резерв добирается до 4 (в ответе — `reserve`).

## Условия (`condition`)

Для `if` и как фильтр целей. Условие — объект:

```jsonc
{"type": "has_condition", "name": "Благословение"}
{"type": "no_condition", "name": "Благословение"}      // НЕТ состояния
{"type": "has_any_condition", "names": ["A", "B"]}     // любое из
{"type": "has_item", "item_type": "asset", "card_id": 123}
{"type": "has_item", "item_type": "asset", "subtype": "оружие"}      // по признаку: «имеющий оружие» (3020), «актив-союзник» (3031)
{"type": "clues_at_least", "amount": 2}
{"type": "conditions_at_least", "amount": 1, "subtype": "Безумие"}  // состояния сыщика (subtype? — категория)
{"type": "skill_at_least", "skill": "Общение", "amount": 3}
{"type": "location_type", "value": "wild"}   // city | wild | sea
{"type": "in_location", "location": "Аркхэм"}   // понимает спец-жетоны: expedition/ruins/gate
{"type": "in_neighbor_location", "location": "Аркхэм"}  // в СОСЕДНЕЙ локации (спец-жетоны тоже; 3017)
{"type": "health_below", "amount": 3}
{"type": "sanity_below", "amount": 3}
{"type": "location_has_gate", "location?": "Аркхэм"}   // врата в локации
{"type": "location_has_clue", "location?": "Аркхэм"}   // улика в локации
{"type": "monsters_in_location", "location?": "Аркхэм"}
{"type": "doom_at_most", "amount": 5}
{"type": "round_at_least", "amount": 3}
{"type": "mystery_at_least", "amount": 1}          // разгадано ≥ N тайн
{"type": "mystery_progress_at_least", "amount": 2} // прогресс активной тайны ≥ N
{"type": "ancient_awakened"}                       // Древний пробудился
{"type": "elder_tokens_at_least", "place": "omen", "symbol": "красный", "amount": 3}
{"type": "elder_tokens_at_least", "place": "doom", "doom_value": "$ctx.doom", "amount": 1}
{"type": "elder_tokens_at_least", "place": "location", "amount": 1}
{"type": "elder_tokens_at_least", "place": "investigator", "amount": 2}  // target/player_id
{"type": "sheet_tokens_at_least", "kind": "sanity", "amount": 1}         // жетоны на листе
{"type": "elder_tokens_at_least", "place": "ongoing", "amount": 1}       // сумма по слухам/процессам
{"type": "ongoing_at_least", "kind": "rumor", "amount": 1}              // слухов/процессов/всех
{"type": "card_tokens_at_least", "kind": "clue", "amount": 2, "card_id": "$ctx.ongoing_card_id"}  // amount — число или ссылка `$ctx.*` (3171)
{"type": "card_tokens_at_least", "kind": "elder", "amount": 12, "scope": "personal"}  // жетоны на личной истории
{"type": "city_destroyed", "location": "arkham"}       // город разрушен (Разрушенные города)
{"type": "adventure_active", "series": "Сны об Ином мире"}  // есть активное приключение
{"type": "personal_story_resolved", "outcome": "reward"}    // личная история разрешена
{"type": "alone"}                              // сыщик один в своей локации (3164)
{"type": "location_has_item", "location": "arkham", "item_type": "artifact", "name": "Пентакль планов"}  // у любого сыщика в локации есть предмет (3172)
{"type": "ctx_set", "field": "victim"}  // в контексте есть непустое поле
{"type": "ctx_equals", "field": "zone", "value": "Море"}  // поле == значение (value может быть ссылкой: "$choice.symbol")
{"type": "ctx_at_least", "field": "lost_sanity", "amount": 1}  // числовое поле контекста ≥ N (3018: «потерял рассудок из-за этого эффекта»); `amount` может быть ссылкой `$ctx.*` (3171)
{"type": "omen_symbol_matches", "symbol": "$choice.symbol"}  // знак == текущее знамение (из состояния; 3033)
{"type": "encounter_deck_empty", "deck": "expedition"}       // колода контактов пуста (нет карт и сброса; 3043)
{"type": "all", "of": [ ... ]}   // И
{"type": "any", "of": [ ... ]}   // ИЛИ
{"type": "not", "of": { ... }}   // НЕ
```

`target` в шагах/условиях — `self` / `other` / `active`, явный `player_id`
или ссылка `$ctx.x` / `$choice.x` (например, `"$ctx.victim"` — ближайший
сыщик, найденный `nearest_location` с `store_player_as`).

## Примеры разметки

### «Медицинская помощь» (актив, услуга)

Текст: «Взяв эту карту, немедленно восстановите до предела здоровье и
рассудок. Затем сбросьте эту карту.»

```jsonc
{
  "trigger": "on_acquire",
  "steps": [
    {"op": "restore", "target": "self", "health": 99, "sanity": 99},
    {"op": "discard_self"}
  ]
}
```

### «Спецоперация» (актив, услуга)

Текст: «Взяв эту карту, немедленно выберите локацию. Каждый монстр в
этой локации теряет 4 здоровья. Затем сбросьте эту карту.»

```jsonc
{
  "trigger": "on_acquire",
  "steps": [
    {"op": "damage_monsters_in_location",
     "location": "$choice.location", "amount": 4},
    {"op": "discard_self"}
  ]
}
```

### «Иссушение» (заклинание, ритуал)

Текст: «Действие: Пройдите проверку [Знания]. При успехе выбранный вами
монстр в вашей локации теряет 2 здоровья. Затем переверните эту карту.»

```jsonc
{
  "trigger": "on_play",
  "steps": [
    {"op": "check", "skill": "Знания",
     "then": [
       {"op": "damage_monster", "token_id": "$ctx.monster_token_id", "amount": 2}
     ]},
    {"op": "flip_self"}
  ]
}
```

### «Пора отчаяния» (карта мифа)

Текст: «Каждый сыщик теряет 2 здоровья и 2 рассудка, если не сбросит
состояние «Благословение».»

```jsonc
{
  "trigger": "on_mythos",
  "steps": [
    {"op": "for_each_investigator", "steps": [
      {"op": "if",
       "condition": {"type": "has_condition", "name": "Благословение"},
       "then": [{"op": "discard_condition", "target": "self", "name": "Благословение"}],
       "else": [{"op": "lose", "target": "self", "health": 2, "sanity": 2}]}
    ]}
  ]
}
```

## Ссылки на контекст (`$...`)

Строковые параметры могут ссылаться на контекст:

- `$ctx.monster_token_id` — выбранный монстр;
- `$ctx.location` — локация контекста;
- `$choice.location` — выбор игрока (payload);
- `$self.location` — локация сыщика-источника.

Движок резолвит их перед применением шага.

## Валидация

`validate_effect(effect)` проверяет структуру (известные `op`, корректные
`trigger`, наличие обязательных параметров) и возвращает список ошибок.
Используется при разметке и в админке.

## Что НЕ входит в DSL (пока)

- Сложные «процессы»/«слухи» с состоянием между раундами (Этап C).
- Полный граф путей для `move` (пока — прямая локация).
- Автоматический парсинг текста в DSL (разметка ручная).

## Реализация

- `apps/game/engine/effects.py` — движок: `apply_effect` (с `side`),
  `apply_steps`, `validate_effect`, резолв `$...`, операции,
  двусторонние карты, Благословение/Проклятие (порог успеха).
- `apps/game/engine/effect_hooks.py` — мост «событие → эффект»:
  `apply_card_effect` (эффект конкретной карты с учётом стороны и
  `source_card_id`) и `apply_inventory_trigger` (эффекты всех карт
  инвентаря с данным триггером). Подключён к действиям/бою:
  - `actions.do_rest` → `on_rest` (пассивки инвентаря при отдыхе);
  - `actions.do_acquire` → `on_acquire` для каждого купленного актива
    (карта-услуга с `discard_self` убирается из инвентаря);
  - `combat.fight_monster` → `on_combat` (модификаторы/урон в бою,
    до проверок ужаса/ущерба);
  - `actions.do_special` → `on_play` (розыгрыш карты «Действие:» —
    заклинание/артефакт — в рамках Особого действия; игрок передаёт
    `card_id` и цель `monster_token_id`/`choice`).
- `apps/game/models.py` — поле `Card.effect` (JSON, отдельно от `data`).
- `apps/game/management/commands/mark_effects.py` — наложение разметки
  из `backend/data/effects/*.json` на `Card.effect`.
- `apps/game/management/commands/export_effects.py` — выгрузка разметки
  из БД обратно в `backend/data/effects/*.json` (для фиксации в git).
- `apps/game/admin.py` — редактирование `Card.effect` в админке с
  валидацией DSL и превью текста карты.
- Тесты: `apps/game/tests/test_effects.py` (52 теста, включая откат
  `flip_self(apply_back)` + `check_by_successes(use_ctx_successes)`),
  `apps/game/tests/test_effect_hooks.py` (17 тестов — интеграция с
  действиями/боем, включая Особое действие/on_play).

## Редактирование разметки

Разметку можно вести двумя способами, они синхронизируются командами:

1. **В файлах** (`backend/data/effects/*.json`) → `mark_effects`
   накладывает на БД.
2. **В админке** (Django admin, карточка `Card`, поле «Эффект (DSL)») →
   `export_effects` выгружает обратно в файлы для коммита.

В админке:
- поле `effect` — JSON с валидацией DSL при сохранении (ошибки не дают
  сохранить);
- рядом — превью текста сторон карты (лицо/оборот) для справки;
- фильтр «разметка эффекта» (размечено / не размечено) и колонка
  «Эффект» в списке карт.

Цикл: `data/effects/*.json` ⇄ `Card.effect` (БД) → `apply_effect` →
`Game.state`.
