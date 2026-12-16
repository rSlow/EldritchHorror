# HISTORY — архив сессий и подробностей (из HANDOFF)

> Подробная история работы: логи сессий, старые блоки «СДЕЛАНО», хронология коммитов.
> Файл большой — читать ТОЧЕЧНО (`grep -n`, `sed -n`), не целиком. Актуальное состояние — в `docs/HANDOFF.md`.

## Архив: статус и хронология коммитов (бывший раздел HANDOFF)

## Архив: статус на 15.12.2026 (до начала каркаса)

- Ветка `master`, **831 тест OK**, `manage.py check` чистый.
- Блоки «Тайны», «Лист Древнего», «Слухи и Процессы», «Прелюдии/
  Приключения/Личные истории/Бедствия», «Бой/монстры» + парсер текстов —
  см. сессии 15.12.2026 (продолжение-4/5/6/7/8) в конце файла.
- Последний коммит — «Контакты Антарктиды: поисковая колода только при
  улике» (см. сессию 15.12.2026 в конце файла): `antarctica` — поисковая
  колода (не базовая), при улике на антарктическом поле даётся
  `antarctica` вместо общего `search`.
- Последние коммиты:
  - «Жетоны врат и улик: Deck-стопка/банк, случайные локации, действие
    Акачи» (`100b353`) — обобщённый `Deck[T]` (`Deck[GateToken]` —
    стопка врат, `Deck[ClueToken]` — банк улик; `take_at`/`peek_top`/
    `put_top`/`put_bottom`/`ensure_cards`), `engine/tokens.py`,
    `data/tokens.json` + `scripts/parse_token_components.py` (27 жетонов
    врат: локация+знак+дополнение; 55 улик — по одной на локацию),
    `GameState.gate_deck`/`clue_deck`, `Gate.token_location_id`,
    `ClueOnBoard.token_location_id`; `open_gate` по жетону врат
    (сброс→стопка при исчерпании, +1 doom если пусто), `close_gate`
    возвращает жетон в сброс, `place_clues`/`place_clue` из банка
    (лицо→локация; явная локация игнорирует лицо; при пустом банке и
    сбросе — `pending kind="location"` ведущему), `random_location`,
    улики из банка/возврат в сброс при трате/сбросе/взятии, публичный
    state скрывает порядок стопки/банка и лицо улик на поле;
    Акачи: `op=choose_gate_token` + `pending kind="gate_token"`; `test_tokens.py` (19);
  - «Опции «можете»: pre-flight confirm, реестр опций и жетоны улучшений»
    (`40eb903`) — `engine/options.py` (провайдеры `check_bonus`/
    `clue_to_sanity`, `begin_intent`/`record_selected`/`take_ready_intent`),
    `GameState.pending_intent`, `PendingOption`/`PendingIntent`,
    `pending kind="confirm"` (ответ `choice={"selected": [...]}`);
    `services` откладывают действие/бой/контакт до ответов
    (`awaiting_choices`, `intent_result` в `/reaction`); `use_options`
    вместо булевых флагов; жетоны улучшений `improvement_tokens`
    («+2»-жетон тратится целиком); Жаклин/Дженни — `pending optional`
    (`passive_op`, `reveal_card_id`), отказ не тратит «раз в раунд»;
    `discard_condition` возвращает карту в колоду; `test_options.py` (7);
  - «Core-пассивки, часть 3: Лола, Жаклин, Норман, Дженни, Акачи»
    (`1ba2691`) — `GameState.passive_uses` (учёт «раз в раунд»),
    `on_play` Лолы `reallocate_improvements`; пассивки
    `bonus_dice.once_per_round` (Лола), `clue_on_other_condition`
    (Жаклин), `clue_to_sanity` + `plan_clue_payment`/`pay_clues`
    (Норман), `remove_debt_once` + `notify_condition_gained` (Дженни),
    `move_after_close_gate` + `EffectContext.encounter_kind` (Акачи);
    `encounters.resolve_encounter` передаёт код колоды в контекст;
  - «Core-действия сыщиков, часть 2: выбор монстра и новые операции»
    (`eba0e5e`) — операции `choose_monster` (+`pending kind="monster"`),
    `remove_monsters_in_location`, `exchange_health_sanity`;
    `choose_location` (`path_type`/`any_location`); `gain_item`
    (`from_discard` + fallback по `$choice`-ссылке); `trade_anywhere.items`;
    `monsters_in_location` (фильтры `name`/`gate_location`);
    `effects.bind_deferred` (вложенные выборы); размечены действия core
    Дианы/Жаклин/Лео/Лили/Марка/Нормана/Сайласа; `investigator_abilities.json`
    теперь версионируется (исключение в `.gitignore`);
  - «Core-пассивки и хуки проверок» — `bonus_dice`, `monster_check_cap`,
    `prevent_delay`, `double_improve`, условие `location_type`, фильтры
    `for_each_investigator`, хуки `investigator_check_bonus`/`caps`/`ops`,
    бонусы в проверках/бою/действиях; размечены core-сыщики 2/3/5/6/8/
    10/11;
  - «grant_action: временный модификатор навыка и Дженни Барнс» —
    `GrantActionStep.action/skill/modifier`, `GrantedAction` (список
    кредитов), `peek_granted_action`, расход кредита в `register_action`
    (в т.ч. активному сверх лимита), временный модификатор в
    `perform_action` с откатом, `choose_player.location_type`,
    разметка Дженни (34: acquire +2 Общение);
  - «Пассивки: хук passive и Чарли/Боб» — `apply_investigator_passive`,
    `modify_cost`, `acquire_gift`, `trade_anywhere`, реальный
    `grant_action` (`turn.granted_actions`, действие вне очереди),
    `choose_player` (`pending kind="player"`), `do_acquire`
    (`base_cost`/`recipients`/подарки), `do_special` с листа сыщика,
    разметка 12/45 (`data/investigator_abilities.json`);
  - «Стартовые предметы всех сыщиков (`on_start`)» — триггер `on_start`,
    `apply_start_effects` в `start_game`, `gain_ticket`, `improve_skill`
    (+`pending kind="skill"`), ресурсы (`ResourceItem`), именованный актив
    из резерва, разметка 59 листов (`data/effects/investigators.json`,
    скрипт `parse_starting_items.py`), починка стартовых локаций;
  - «Очередь `pending_choices`: несколько выборов подряд» —
    `pending_choices: list[PendingChoice]` в state, `deque`-хелперы,
    `resolve` только головы, замена боевого pending на месте при паузе,
    `adopt_combat_pending`, бои/засады/опции/реакции встают в очередь;
  - «Явный gain_item: строгий забор из колод и индикация владельца» —
    `gain_item` по `card_id`/`card_external_id` ищет резерв → колоду →
    сброс, другую копию по имени; если карты нет в доступе (чужая рука,
    коробка) — не выдаёт; `GainItemLog.owner_player_id/card_name`;
    `discard_item` с явным id не трогает «последний» предмет;
  - «Признаки предметов/состояний: enum’ы и теги» — `ItemCategory`,
    `ConditionCategory`, `SpellKind`, `ItemSubtype`, union `TraitTag`;
    DSL `subtype`/`spell_kind`/`cost.subtype` валидируются (русские
    значения как в картах); `ConditionItem.subtype` + fallback из `Card`;
    «Долг» при ссуде получает тег;
  - «Колоды, фаза 3: Deck, модели предметов, фильтры, 3614» —
    `Deck` = неоткрытые + сброс (без `index`), карты-предметы отдельными
    моделями (`AssetItem`/`UniqueItem`/…), `Inventory.uniques`,
    фильтры `gain_item` (`subtype`/`spell_kind`/`max_cost`/`from_reserve`),
    дубликаты заклинаний/состояний, состояния по категориям, `3614`;
  - «3613: выбор игрока (актив-союзник) + подтип предмета» —
    `optional` в способности монстра приостанавливает бой
    (`resume` = `CombatResume`), `OptionalCost.subtype`,
    `CardItem.subtype`, `traits.matches`/`item_matches`;
  - «Backlog: уточнения по пассивкам и стартовый DSL»;
  - «Колоды и резерв: добор/сброс, do_acquire, публичный state» —
    `Deck.discard`, item-колоды/резерв, `gain_item` из колоды,
    `do_acquire` через резерв;
  - «Таксономия предметов/состояний: traits и дизайн колод» —
    `engine/traits.py`, нормализация подтипов, дизайн колод/резерва;
  - «Боевые способности монстров: исходы проверок» —
    `on_horror_*`/`on_damage_*`/`on_*_lost`, `skip_damage`,
    `ability_effects`;
  - «on_defeat и ResultBase для результатов» —
    хук победы над монстром, `defeat_effects`, база `ResultBase`;
  - «Монстры: on_spawn и несколько триггеров на стороне» —
    `EffectTrigger.ON_SPAWN`, `EffectSide.extra`, хук выкладки;
  - «Контакты: optional с ценой-предметом/иначе, close_gate, выбор» —
    `OptionalCost.item_type`, `optional.else`, `close_gate`, `choice`
    в `/reaction`, контакты `2009/2015/2017/2025`;
  - «Засада: исходы боя (victory/otherwise), контакты 2021/2023/2024» —
    `victory_steps`/`otherwise_steps`, `aftermath` в `/fight`, пауза
    на реакцию;
  - «Улики: move_clue, ближайшие по типу, авто-выбор локации» —
    `nearest_location` по city/wild/sea + `store_ties_as`, `move_clue`,
    один вариант без вопроса, контакты `2020/2029`;
  - «Enum навыков/состояний, засада в контактах и take_clue» —
    `ctx_equals`, `card_external_id` предметов, `take_clue` (улика с поля,
    ≤1 на локацию), контакты `2019/2032`, фикс снятия pending в `/fight`;
  - «Выбор локации: choose_location, pending kind=location, 3626» —
    выбор локации игроком, разметка «Ночного призрака»;
  - «Разметка Расплаты: move_toward, ambush, ближайший сыщик» —
    DSL-операции `move_toward`/`ambush`, ближайший сыщик; 8 карт core;
  - `64fcfe5` — HANDOFF: эстафета для нового чата;
  - `b8ea8cf` — немедленный бой (`pending kind=combat`) + характеристики
    монстров (`data/monster_checks.json`, парсер);
  - `8e9ab49` — фаза Мифа по символам карты + масштаб по числу игроков;
  - `12e301b` — `extra="forbid"` в DSL.
- Pydantic-рефакторинг в `apps/game` в основном завершён:
  состояние, payload действий, DSL эффектов, результаты, лог эффектов,
  фазы/контакты/API. Исключения осознанные: `Card.effect`/`Game.state` —
  JSON-граница; `PendingChoice.steps` — DSL-payload; `EffectContext.from_any`
  принимает dict как удобный конструктор для тестов (убирать пока не
  нужно).
- Новые data-файлы (версионируются): `data/mythos_symbols.json` (217 карт),
  `data/monster_checks.json` (все уникальные монстры).
- Парсеры: `scripts/parse_mythos_symbols.py`,
  `scripts/parse_monster_checks.py`.


## Текущий статус

- Готово: `dice.py`, `phases.py`, `actions.py`, `combat.py`
  (+тесты), `docs/phases.md`, `docs/HANDOFF.md`.
- Готово (Этап B): `docs/effects.md`, `effects.py` (двусторонние карты,
  flip_self), `test_effects.py` (47), `Card.effect` + миграция 0003,
  `mark_effects`, `export_effects`, админка (валидация DSL + превью),
  разметка `backend/data/effects/core.json` (12 карт).
- Готово (интеграция эффектов): `effect_hooks.py` (`apply_card_effect`,
  `apply_inventory_trigger`), подключён к `actions.do_rest` (on_rest),
  `actions.do_acquire` (on_acquire + discard_self услуги),
  `combat.fight_monster` (on_combat), `actions.do_special` (on_play —
  розыгрыш карты «Действие:»); `test_effect_hooks.py` (17).
- Готово (откат): `flip_self` с `apply_back` (перевернуть и сразу
  применить оборот), `check` сохраняет успехи в `ctx["successes"]`,
  `check_by_successes` с `use_ctx_successes` берёт их. Разметка
  «Иссушения» (604/605) обновлена. `test_effects.py` (52).
- Готово (реакции, Этап 1 — бой): `reactions.py` (`find_reactions`,
  `build_pending`, `resolve`), op `prevent_loss`, pending reaction в
  `combat.fight_monster` (пауза перед потерей здоровья/рассудка),
  `combat.resume_after_reaction`, сервис `resolve_reaction`, эндпоинт
  `POST /games/{code}/reaction`. Отвечает только владелец карты.
  `test_reactions.py` (10).
- Снапшот карт разбит по набору и типу: `backend/data/cards/<set>/<group>.json`
  (115 файлов, 2757 карт); маппинг — `backend/scripts/card_layout.py`;
  парсер/импорт/скачивание картинок обновлены; `split_cards.py` — миграция.
- Готово (реакции вне боя): `effects._op_lose` вызывает «страж»
  `ctx["loss_guard"]` перед потерей; `reactions.make_loss_guard` +
  `find_reactions_for_target` (ищет реакции у ВСЕХ сыщиков, фильтр по
  `targets`: self/other/any); `effect_hooks` прокидывает `loss_guard`;
  `actions.do_special/do_rest/do_acquire` создают страж;
  `services._resume_effect_loss` применяет остаток потери к цели.
  `test_reactions.py` (17).
- Готово (Этап 1 DSL): `op=roll_die` (простой d6, ветвление),
  `op=optional` («можете …» через `pending_choice` kind=optional),
  `op=grant_action` (заглушка, Этап 3); новые условия
  (`skill_at_least`, `no_condition`, `has_any_condition`,
  `location_has_gate/clue`, `monsters_in_location`, `doom_at_most`,
  `round_at_least`). `pending_reaction` обобщён до `pending_choice`
  (kind: reaction/optional/grant); старый ключ-зеркало `pending_reaction`
  удалён — state пишет только `pending_choice`.
- Готово (фаза контактов, Шаг 1): `world.py` (карта мира из
  `data/world.json`, фильтр по дополнениям); `state.EncounterDeck(str,Enum)`,
  `build_encounter_decks` (перемешанные колоды, поисковые/особые — по
  Древнему), `build_initial_state` кладёт `world` + `encounter_decks`;
  `encounters.pending_combat` / `available_encounters` /
  `is_encounter_available`; `test_encounters.py` (29).
- Готово (фаза контактов, Шаг 2): `encounters.resolve_encounter`
  (вытягивание карты, перетасовка при исчерпании, `on_encounter`,
  зона/choice), `services.resolve_encounter`, эндпоинты
  `GET /encounters` и `POST /encounter`; `test_encounters.py` (40).
- Тесты: **195 зелёных** (13 tests + 8 api + 64 эффекты + 24 реакции +
  17 effect_hooks + 20 actions + 9 combat + 40 encounters).
- Незакоммичено (git): `effect_hooks.py`, `test_effect_hooks.py`,
  `actions.py`, `combat.py`, `effects.py`, `test_effects.py`,
  `reactions.py`, `test_reactions.py`, `services.py`, `api.py`,
  `data/effects/core.json`, `docs/effects.md`, `docs/HANDOFF.md`,
  `docs/backlog.md` (новый), `world.py` (новый), `encounters.py` (новый),
  `test_encounters.py` (новый), `state.py`, `scripts/parse_world.py`,
  `data/world.json` (новый).

- Готово (фаза Мифа, Этап C): `mythos.py` — `modify_doom` (пробуждение
  при нуле, запрет снижения после), `advance_omen` (сдвиг знамения + doom
  за совпавшие врата), `open_gate` (врата + монстр, +1 doom при
  исчерпании), `monster_surge` (наплыв N монстров к вратам текущего
  знака), `place_clues`, `resolve_mythos` (только шаги по символам
  карты, эффект `on_mythos`, Слух/Процесс остаются). Сервис
  `resolve_mythos`, эндпоинт
  `POST /games/{code}/mythos`. `test_mythos.py` (27). Всего **222 теста**.

- Готово (правило «Особое действие»): уточнён `do_special` — особое
  действие дают любые компоненты (лист/состояния/имущество); ограничение
  «раз в раунд» — на КОМПОНЕНТ, а не на сыщика (учёт в
  `state["special_actions_used"]`, сброс в `phases._reset_round_flags`).
  Повтор после передачи карты другому сыщику в том же раунде запрещён.
  `test_actions.py` (+5, всего 25). Всего **227 тестов**.

- Готово (связи локаций): `data/paths.json` (граф путей базового поля,
  28 рёбер: train/ship/path/local) + `paths.py` (`build_graph`,
  `neighbors`, `path_type`, `are_neighbors`, `local_neighbors`).
  `do_travel` теперь проверяет соседство и тип пути: без билета — только
  тропа/местный путь; билет поезда/корабля — только по пути своего типа.
  `test_paths.py` (10), `TravelTests` переписаны (+6). Всего **241 тест**.

- Готово (местные пути): `actions.do_local_move` — перемещение по пути
  типа `local` (Египет, Антарктида, Мир грёз) БЕЗ траты действия, раз в
  раунд на сыщика (`inv["local_paths_used"]`, сброс в
  `phases._reset_round_flags`); задержанный не может. Сервис
  `services.local_move`, эндпоинт `POST /games/{code}/local-move`.
  `test_actions.LocalMoveTests` (8) + `test_api.LocalMoveApiTests` (2).
  Всего **255 тестов**.

- Готово (сессия «Расплата + [half] + новые операции»):
  - **`[half]` разгадан**: это иконка `half.svg` с alt «числа сыщиков»,
    т.е. **число сыщиков** (НЕ половина!). Парсер `parse_cards.py`:
    `ICON_MAP["half"] = "число сыщиков"`; в данных `[half]` → `[число
    сыщиков]` (58 вхождений, 20 файлов). Стойкость эпических `½ + N` =
    `ceil(сыщиков/2) + N`; «половина [число сыщиков]» = `ceil(сыщиков/2)`.
  - **`state.py`**: `investigator_count(game)`, `half_investigators(game)`
    (=ceil(n/2)), `parse_toughness(raw, game)` (парсит `"5"`, `"½ + 2"`,
    `"[число сыщиков] + 2"`, `"3*"`). Подключено в `mythos._make_monster`
    и `effects._op_spawn_monster` (раньше `int("½ + 2")` падал → toughness=1).
  - **Новые операции DSL** (`effects.py`): `heal_monster` (amount/full),
    `move_monster` (token_id/to_location), `nearest_location`
    (target_kind: investigator/monster/clue/gate/expedition, BFS по
    `paths`), `open_gate`, `start_combat` (заглушка, deferred).
  - **`roll_die`**: вычисляемые границы ветки `"half_investigators"` /
    `"investigators"` (для Данвичского ужаса: ≤ половине числа сыщиков).
  - **Новое условие** `in_neighbor_location` (сыщик в соседней локации);
    `in_location`/`location_has_*`/`monsters_in_location` теперь резолвят
    `$ctx.location`.
  - **Разметка 8 карт** в `data/effects/core.json` (Расплата): 3605, 3606,
    3609, 3612, 3618, 3620, 3625, 3904. Всего в core.json **20 карт**.
  - **Тесты**: +15 в `test_effects.py` (heal/move/nearest/roll_die/parse_
    toughness), +9 в `test_mythos.py` (`ReckoningMarkupTests`). Всего
    **292 теста** зелёные.
  - **Найден баг** (не исправлен полностью, см. backlog): состояния
    хранятся строкой в продакшне, но dict в тестах → `apply_inventory_
    trigger` падал на строках. Временный фикс: `if not isinstance(item,
    dict): continue` в `effect_hooks.apply_inventory_trigger`.

- Готово (enum триггеров): новый `triggers.py` — `EffectTrigger(str, Enum)`
  (10 прежних триггеров + пропущенный в валидации `on_event` — теперь
  разметка реакций проходит `validate_effect`); `effects.TRIGGERS`
  выводится из энума; `effect_hooks`/`actions`/`combat`/`encounters`/
  `mythos`/`reactions` передают константы вместо строк.
  `test_effects.EffectTriggerEnumTests` (+5). Всего **297 тестов**.

- Готово (результаты Мифа/Расплаты): `mythos.modify_doom/advance_omen/
  open_gate/monster_surge/place_clues/resolve_mythos` возвращают модели
  (`DoomResult`, `OmenResult`, `GateResult`, `SurgeResult`, `CluesResult`,
  `ResolveMythosResult` + `MythosCardInfo`); `effect_hooks.apply_reckoning`
  → `ReckoningResult` (`ReckoningEntry`/`EffectRunError`). Сервис
  `resolve_mythos` отдаёт JSON через `model_dump()`. Тесты переведены на
  атрибуты (+проверки типов). Всего **338 тестов**.

- Готово (location_id): локации в state — стабильные id; JSON-ключ —
  только `location_id` (легаси-ключ `location` и нормализация имён
  УДАЛЕНЫ — старых партий нет). `GameState.world` — индекс по id
  (`WorldLocation.name` для UI/логов). `resolve_location_id`/`location_name` (`state.py`) —
  имя↔id на границе; `actions` (travel/local_move/acquire/rest/
  dreamlands/do_local), `encounters`, `effects` (все location-параметры
  шагов/условий), `mythos`, `combat` — на id. Разметка эффектов может
  использовать имена — они резолвятся при применении; `$ctx.location`
  уже id. Тесты переведены на id (legacy-тесты удалены). Всего
  **336 тестов**.

- Готово (GameState-сущности): `world` → `dict[str, WorldLocation]`,
  `expedition` → `Expedition`, `ruins` → `Ruins`, `rumors`/`processes`
  → `list[OngoingCard]`, `mythos_deck` → `list[MythosCardRef]`.
  Билдеры возвращают модели (`build_world`, `build_encounter_decks` →
  `dict[EncounterDeck, Deck]`, `build_monster_deck`/`build_condition_deck`
  → `Deck`, `init_investigator_state` → `InvestigatorState`,
  `build_initial_state` → `GameState`, `build_mythos_deck` →
  `list[MythosCardRef]`); `start_game` сохраняет через
  `save_game_state`; `draw_condition` работает с `Deck`. Читатели
  (`encounters`/`effects`/`effect_hooks`/`actions`) — на атрибутах.
  `test_state_models` (+1). Всего **334 теста**.

- Готово (result-модели и pending): `PendingChoice.cost` →
  `OptionalCost`, `resume` → union `CombatResume`/`EffectLossResume`
  (по `kind`); результаты реакций/продолжения боя — `ReactionResolveResult`,
  `CombatResumeResult`, `CombatCheckResult`, `EffectLossResult`
  (`engine/results.py`) вместо result-словарей; `effect_hooks`/
  `reactions` читают trigger/event/targets/optional через `SideMeta`
  (`read_side_meta`), `effects._side_effect` удалён.
  Всего **333 теста**.

- Готово (DSL → pydantic): новый `effect_models.py` — `CardEffect`/
  `EffectSide`, дискриминированный union `Step` по `op` (35 операций),
  union `Condition` по `type` (18 типов), `Branch`, `OptionalCost`,
  `MonsterCheck` (перенесён также в `state_models.Monster.horror/damage`).
  `validate_effect` = структурный слой + `parse_effect`; движок
  `apply_effect`/`apply_steps` валидирует JSON в модели, все обработчики
  работают с атрибутами; `combat` читает `horror/damage` как модели.
  Разметка `data/effects/core.json` (20 карт) проходит валидацию.
  Тесты: `test_effect_models.py` (10) + движок/`MonsterCheck` (+2).
  Всего **333 теста**.

- Готово (типизированные коллекции state): `GameState.investigators` →
  `dict[int, InvestigatorState]`, `encounter_decks` →
  `dict[EncounterDeck, Deck]` (enum `EncounterDeck` перенесён в
  `state_models.py`). JSON-формат state не изменился: `save_game_state`
  пишет `model_dump(mode="json")` (ключи снова строки). Убраны сырые
  dict-пути: `phases._reset_round_flags` и
  `services._resume_effect_loss` работают через модели;
  `get_investigator_state` (сырой dict) удалён. `test_state_models.py`
  (+3). Всего **321 тест**.

- Готово (payload действий): payload — pydantic-модели в `actions.py`
  (`ActionPayload` с `extra="forbid"`; `RestPayload`/`AcquirePayload`/
  `TradePayload`+`TradeItem`/`TravelPayload`/`SpecialPayload`/
  `LocalPayload`). Граница API — дискриминированный union `ActionIn`
  по `action` (django-ninja сам валидирует JSON; ошибки → 422).
  `perform_action` принимает готовую модель (тип сверяется с
  `ACTION_PAYLOADS`), `do_trade` принимает `TradeItem`; ручной
  `_parse_payload` убран. Тесты: +7 (`PayloadModelTests`,
  trade через `perform_action`, 422 в API). Всего **318 тестов**.

- Готово (PendingChoice): `pending_choice`/`pending_reaction` больше
  не dict — pydantic-модель `state_models.PendingChoice` (`id`, `kind`
  (Literal reaction|optional|grant), `player_id`, поля реакции/optional,
  `resume`). Найденные карты-реакции — `reactions.ReactionOption`
  (`find_reactions` больше не отдаёт dict). `get_pending` валидирует
  dict из state в модель; `_store_pending` пишет `model_dump()` в оба
  ключа; на границе API/WebSocket pending конвертируется в dict.
  `test_reactions` (+4). Всего **311 тестов**.

- Готово (EffectContext): «плавающий» `ctx` (`dict[str, Any]`) заменён
  pydantic-моделью `effects.EffectContext` (поля player_id/…/loss_guard,
  `extra="allow"` для `store_as`); `from_any()` принимает dict как
  удобный конструктор для тестов/сервисов и копирует модель. Движок и все обработчики — через
  атрибуты; `$ctx.x` резолвится `getattr`. Вызывающий код
  (`effect_hooks`/`actions`/`combat`/`reactions`/`encounters`/`mythos`)
  собирает модель; `effect_hooks.apply_reckoning` заодно переведён на
  `GameState`. `test_effects.EffectContextTests` (+8). Всего **307 тестов**.

- Готово (город по карте мира): `actions.do_acquire` больше не полагается
  на зашитый список названий — тип локации берётся из `state["world"]`
  (`type == "city"`), поэтому покупка работает во всех городах всех
  дополнений. Запасной список `_KNOWN_CITIES` УДАЛЁН: если локации нет в
  карте мира — это не город (данные некорректны). `test_actions`
  (`AcquireTests` +2: город из `world`; `wild` в `world`). Всего
  **299 тестов** (на тот момент).

## СДЕЛАНО (сессия «рефакторинг на pydantic-модели») — 292 теста OK

**Рефакторинг состояния на pydantic-модели ВЫПОЛНЕН** (см. `docs/backlog.md`).

### Модели — `apps/game/engine/state_models.py`
- `CardItem` (`card_id: int` ОБЯЗАТЕЛЕН, `name`, `side`), `TicketItem`,
  `ClueItem`, `FocusItem`.
- `Inventory`: `assets/spells/artifacts/conditions: list[CardItem]`,
  `tickets: list[TicketItem]`, `clues: list[ClueItem]`, `focus: list[FocusItem]`
  (жетоны — СПИСКИ, не счётчики). Методы: `add_clues/spend_clues/add_focus/
  spend_focus`, `has_condition/add_condition/remove_condition/condition_names`,
  `clue_count/focus_count/ticket_transports`.
- `InvestigatorState`, `Monster` (current_health = НАКОПЛЕННЫЙ урон),
  `TurnState` (**passed: list[int]**, НЕ bool), `GameState` (extra="allow",
  объявлена, но пока не единая точка).
- `ConditionCode(str, Enum)` — коды состояний (debt/blessing/curse/dark_pact/…),
  совпадают с `meta.code` карт. Обратного маппинга НЕТ (разметка по `code`).

### Хелперы — `apps/game/engine/state.py`
- `get_investigator(game, pid) -> InvestigatorState | None`, `save_investigator`.
- `draw_condition(game, *, code=None, rng=None)` — тянет карту из
  `state["condition_deck"]` по `meta.code`; `build_condition_deck`.

### Переведено на модели (dict-доступ к inv/monster/turn убран)
- `effects.py` (все операции, `success_threshold`, `evaluate_condition` —
  совместимы с dict и моделью), `actions.py`, `combat.py` (монстры через
  `Monster`: `_monsters/_save_monsters/_find_monster`), `reactions.py`,
  `effect_hooks.py`, `encounters.py`, `mythos.py` (монстры через
  `_load_monsters/_dump_monsters`), `phases.py` (`TurnState`),
  `services.py` (turn в ответах через `.model_dump()`).

### Состояния — карты из колоды
- `gain_condition` принимает **`code`** (не `name`):
  `{"op":"gain_condition","code":"debt"}`; без `code` — любое состояние.
- `do_acquire` (ссуда) тянет «Долг» из колоды по `code="debt"`.
- В данные карт добавлен `meta.code` во все **231** карту состояний (49 имён).

### Тесты и доки
- `test_helpers.py`: `make_condition_cards()` + `condition_deck()`.
- Фикстуры обновлены (clues/focus — списки, tickets — dict, conditions — CardItem).
- `docs/effects.md`, `docs/data.md`, `docs/backlog.md` обновлены.
- **292 теста OK.**

### Грабли (важно!)
- `Monster`/`InvestigatorState` — КОПИИ при чтении. После изменения через
  эффект ПЕРЕЧИТЫВАТЬ из state (был баг в `fight_monster`: старый `monster`
  перезаписывал урон — исправлено перечитыванием после `apply_inventory_trigger`).
- Тесты, держащие `inv = state["investigators"][...]`, должны перечитывать
  `inv` после операций с `save_investigator` (заменяет dict).

### Осталось (не критично)
1. `GameState` объявлена, но не применяется как единая точка чтения/записи.
2. ~~`mythos.py`: `gates`, `clues_on_board`, `doom` — пока dict~~ — СДЕЛАНО:
   добавлены модели `Gate`, `ClueOnBoard` (state_models.py), хелперы
   `load_gates/save_gates/load_clues/save_clues` (state.py); `mythos.py`
   (open_gate, spawn_monsters, place_clues) и `effects.py`
   (place_clue/discard_clue) переведены на модели. `doom` — остаётся int
   (это счётчик, модель не нужна).
3. `phases._reset_round_flags` работает с сырым dict (сброс флагов) — ок.
4. Линтер (`ruff`) в окружении не установлен; компиляция + ast — OK.

## Следующий шаг

**Договорённость (15.12.2026): сначала делаем ВЕСЬ КАРКАС (механики),
разметка контента — потом, в автоматическом/полуавтоматическом режиме.**
Каркас по порядку (подробнее — backlog «Каркас: оставшиеся механики»):
1. ~~**Тайны + победа/поражение + пробуждение Древнего**~~ — СДЕЛАНО
   (15.12.2026, см. сессию «продолжение-4» ниже): `engine/mysteries.py`,
   `GameState.mystery_deck/mysteries/outcome`, `advance_mystery` /
   `end_game` + условия, победа по числу тайн из листа Древнего (2/3/4),
   пробуждение → `is_final`, `services._apply_outcome` → `finished`.
2. ~~**Лист Древнего**~~ — СДЕЛАНО базово (15.12.2026, см. сессию
   «продолжение-5»): `engine/ancients.py`, панель культистов, жетоны
   Древних (`elder_tokens`), триггеры листа `on_start`/`on_omen`/
   `on_doom`/`on_awakening`, DSL-операции/условия, Сизигия (поражение
   при doom=0). Осталось: разметка 17 листов, «*»-статы культистов,
   пробуждение Сизигии по 2 тайнам/3 жетонам (условие в разметке).
3. ~~**Слухи и Процессы**~~ — СДЕЛАНО базово (15.12.2026, см. сессию
   «продолжение-6»): `engine/ongoing.py`, локация слуха из текста,
   жетоны на карте (`CardTokens`) и жетоны Древних на слухах,
   триггеры активных карт (`on_enter`/`on_rest`/`on_acquire`/
   `on_gate_open`/`on_defeat`), `discard_ongoing`, условия
   `ongoing_at_least`/`card_tokens_at_least`. Осталось: разметка 69
   карт, пассивные правила («не могут отдыхать»/«врата не закрыть»),
   реакция на повышение безысходности (3192), динамические локации.
4. ~~**Прелюдии / Приключения / Личные истории / Бедствия**~~ — СДЕЛАНО
   базово (15.12.2026, см. сессию «продолжение-7»): `engine/preludes.py`
   (`Game.prelude` + миграция 0004), `engine/adventures.py` (`state.
   adventures` — список, можно несколько), `engine/personal.py`,
   `engine/disasters.py` (`disaster_deck`, `destroyed_cities`,
   `EncounterDeck.DESTROYED`), DSL-операции/условия, парсер текстов
   (231 карта). Осталось: разметка 231 карты, связки Ми-го/Сизигии,
   «уберите билеты/контакты в коробку», пассивные правила историй.
5. ~~**Бой/монстры**~~ — СДЕЛАНО базово (15.12.2026, см. сессию
   «продолжение-8»): устойчивость монстров (`Monster.physical/magical_
   resistance` из оборота), бонусы имущества в бою (`inventory_combat_
   bonus`: один максимальный бонус + фильтр устойчивости), панель
   культистов из эффекта листа Древнего, `choose_monster.any_location`,
   `choose_location.max_distance`, `forbid_encounter`; размечены
   3602/3610/3621. Осталось: разметка способностей всех монстров/панелей
   Древних, «*»-статы, динамические количества.
6. **Операции DSL под разметку** (динамические количества, знамение
   против часовой, «дважды расплата», «сбросьте все врата с символом X»,
   «сбросьте всё имущество побеждённых», «монстры в локацию экспедиции»,
   «прекратить слух» и т.п. — см. backlog «Тексты карт Мифа»).
7. **Мелочи**: `LocationType`/`Phase` enum, переворот жетонов врат (Мир
   грёз), «посмотреть N верхних жетонов».

Статус на 15.12.2026: перебросы уликами, пассивка Триш, колоды (фаза 4),
поисковые контакты Антарктиды и блок «Тайны» (каркас) закрыты; начаты
тексты карт Мифа (8 core-карт размечено). Всё сделанное — в коммитах до
15.12.2026 включительно, **831 тест OK**, дерево чистое.
Жетоны врат/улик (стопка/банк, случайные локации, действие Акачи)
сделаны на обобщённом `Deck[T]`; слой опций «можете» — вариант C (при
необходимости дорастить до B поверх того же реестра опций).
Все проверки навыков идут через `engine/checks.py` (`checks.perform_check`) —
новые проверки добавлять только через него.

**Дальнейшая разметка эффектов** (см. `docs/backlog.md`):
`extra="forbid"` уже включён, разметка `data/effects/core.json` проходит.

Сделано 14.12.2026 (см. «Сессия 14.12.2026» ниже): размечены
`3611/3614/3617/3622/3626/3627/3903/3905/3907` + контакты
`2009/2015/2017/2019/2020/2021/2023/2024/2025/2029/2032`; добавлены
`move_toward`, `ambush` (+`victory_steps`/`otherwise_steps`),
`choose_location` (+`pending kind=location`), `store_player_as`,
`ctx_set`, `ctx_equals`, `random_location`, `card_external_id`,
`take_clue`, `move_clue`, `close_gate`, `optional` с ценой-предметом и
веткой `else`, `choice` в `/reaction`, `on_spawn` (+`EffectSide.extra`),
`on_defeat`; база `ResultBase` для результатов; боевые способности
монстров (`on_horror_*`/`on_damage_*`/`on_*_lost`, `skip_damage`);
`engine/traits.py` (таксономия), предметные колоды/резерв и публичный
`/state`; `nearest_location` по типу локации; `Skill`/`ConditionCode` — enum в
DSL; **567 тест OK**.

Сделано 14.12.2026 (продолжение): **3613 «выбор игрока»** — `optional`
монстра приостанавливает бой (`pending.resume` = `CombatResume`), при
согласии платится цена (`OptionalCost.subtype` — «актив-союзник») и
применяется `prevent_loss`; `CardItem.subtype` (сырой признак карты),
`traits.ItemTraits.matches`/`traits.item_matches`; `optional` может
заменить боевой `pending(kind="combat")`, сохраняя «если победили /
иначе»; `CombatResumeResult.pending_reaction`.

Сделано 14.12.2026 (продолжение): **колоды, фаза 3** — `Deck` теперь
«неоткрытые + сброс» (`{"cards", "discard"}`, без `index`), карты-предметы
отдельными моделями (`CardItem` → `AssetItem`/`UniqueItem`/`SpellItem`/
`ArtifactItem`/`ConditionItem`, фабрика `make_card_item`), корзина
`Inventory.uniques`; фильтры `gain_item` (`subtype`/`spell_kind`/
`max_cost`/`from_reserve`), поиск «колода → сброс» с тасовкой, явная карта
забирается из колод/резерва; дубликаты заклинаний/состояний; состояния по
категориям; размечен `3614` (артефакт за победу).

Сделано следом: **enum’ы признаков** — `ItemCategory`/`ConditionCategory`/
`SpellKind`/`ItemSubtype` + union `TraitTag`; DSL-поля `subtype`,
`spell_kind`, `optional.cost.subtype` валидируются (значения русские, как
в данных карт; опечатка/регистр — ошибка). При получении состояния тег
копируется в `ConditionItem.subtype`; если тега нет — фильтр берёт его из
`Card` (fallback). «Долг» при банковской ссуде тоже получает тег.

Сделано следом-2: **строгий явный `gain_item`** — карта ищется в
резерве → колоде → сбросе (а не «спавнится»); если конкретный экземпляр
у другого сыщика, берётся другая копия по имени; если карты нет в
доступе (чужая рука/побеждённый/коробка) — не выдаётся, в
`GainItemLog` пишутся `skipped`, `card_name`, `card_id`,
`owner_player_id` (индикация для UI). `discard_item` с фиксированным id
больше не сбрасывает «последний» предмет; ссылка `$choice.*` без выбора
сохраняет запасной вариант.

Сделано следом-3: **очередь `pending_choices`** — в state список
выборов (голова — текущий), хелперы на `deque`; `resolve` разрешает
только голову (иначе ошибка), снимает её до шагов; `ambush`,
`start_combat`, `optional`, `choose_location` и реакции `loss_guard`
встают в очередь (не теряются); пауза внутри боя (реакция/выбор
способности) заменяет боевой pending на его месте (`replace_id`) с
переносом «если победили / иначе»; после возобновления боя новый выбор
становится головой и наследует исходы боя (`adopt_combat_pending`);
`/fight` проверяет голову очереди.

Сделано следом-4: **стартовые предметы всех 59 сыщиков** — триггер
`on_start` + `effect_hooks.apply_start_effects` (в `start_game`, после
сборки колод); операции `gain_ticket` (train/ship/airship/caravan),
`improve_skill` (+`pending kind="skill"`, ответ `/reaction` с
`choice={"skill": ...}`, потолок +2), `gain`/`spend` с `resources`
(`ResourceItem`); именованный актив сначала берётся из резерва;
`scripts/parse_starting_items.py` → `data/effects/investigators.json`
(59 карт, 13 паттернов, без ошибок); стартовые локации
(`Токио, Япония`→`tokyo`, `(локация 8)`→`space-8`, Люк — пусто, backlog).
Пассивки/действия сыщиков (118 текстов) — следующий этап.

Сделано следом-5: **хук `passive` и Чарли/Боб** — `apply_investigator_passive`
(лист сыщика, сторона 0); `modify_cost` (скидка Боба, `PurchasedItem`
`base_cost`/`cost`), `acquire_gift` (Чарли: `AcquirePayload.recipients`,
`on_acquire` у получателя), `trade_anywhere` (Боб: обмен в любой локации),
`grant_action` (реальное доп. действие вне очереди через
`turn.granted_actions` + `phases.register_action`), `choose_player`
(`pending kind="player"`), `do_special(card_id=None)` — особое действие с
листа (`on_play`). Разметка Чарли/Боба — `data/investigator_abilities.json`
(генератор подмешивает в `extra`). Остальные 57 сыщиков — backlog.

Сделано следом-6: **временный модификатор выданного действия и Дженни** —
`grant_action` получил `action` (ограничение вида действия), `skill` и
`modifier`; `TurnState.granted_actions` — `dict[int, list[GrantedAction]]`
(count/action/skill/modifier); `phases.peek_granted_action` +
`register_action` расходуют подходящий кредит (в т.ч. активному сыщику
сверх лимита); `perform_action` добавляет временный модификатор навыка на
время действия и откатывает его в `finally`; `choose_player.location_type`
фильтрует варианты по типу локации. Размечено действие Дженни Барнс (34):
выбор сыщика в городе → `grant_action(action="acquire", skill="Общение",
modifier=2)`.

Сделано следом-7: **core-пассивки и хуки проверок** — операции
`bonus_dice`/`monster_check_cap`/`prevent_delay`/`double_improve`,
условие `location_type`, фильтры `for_each_investigator`
(`same_location`/`location_type`); `effect_hooks.investigator_check_bonus`
(суммирует пассивки сыщиков в локации), `investigator_monster_caps`,
`investigator_has_passive_op`; бонусы применены в `_op_check`,
`do_acquire`, `do_rest`, бою (`combat=True`); `CheckLog.dice_count`;
размечены 2 Джим, 3 Диана, 5 Лео, 6 Лили, 8 Марк, 10 Сайлас, 11 Триш.

Что дальше (по убыванию приоритета):
1. **Колоды, фаза 4** (см. backlog): UI/API — корзина `uniques`, выбор
   карт при приобретении, выбор предмета из резерва (`from_reserve`),
   выдача «Задач» по Древнему/локации.
2. **Тексты карт Мифа** (`on_mythos`, 217 карт) — большой объём.
3. **Пассивки/действия сыщиков** — стартовые предметы (все 59), хук
   `passive`, Чарли/Боб, действия/пассивки core сделаны (2–12, включая
   Акачи). Осталось по core: пассивка Триш (перебросы уликами); остальные
   46 сыщиков — порциями.
4. ~~Банк жетонов улик/врат (случайные локации)~~ — СДЕЛАНО (`100b353`):
   `Deck[GateToken]`/`Deck[ClueToken]`, `data/tokens.json`, парсер,
   открытие/закрытие врат и выкладывание улик по правилам, действие
   Акачи (`choose_gate_token`); осталось «переворачивание» жетонов врат
   (Мир грёз/порталы) — по мере разметки.

Сделано (13.12.2026): результаты боя (`FightResult`,
`HorrorCheckResult`/`DamageCheckResult`, `MonsterDamageResult`,
`MonsterRemoveResult`) и действий (`RestResult`, `AcquireResult`,
`TradeResult`, `TravelResult`, `LocalMoveResult`, `SpecialResult`,
`LocalActionResult`, `CheckSummary`, `PurchasedItem`), а также
`CardEffectRun`/`InventoryTriggerResult` из `effect_hooks`.
`choice` обёрнут в модель `Choice(extra="allow")` (ключи задаёт
разметка); `zone` оставлен строкой — это ключ зоны карты
(Город/Глушь/Море или имя локации), не структура.

Сделаны записи лога эффектов: `log_models.EffectLogEntry` — union по
`op` (35 моделей, вложенные `branch`/`back_log`/`results`), `log` в
результатах/хуках/реакциях — `list[EffectLogEntry]`; единый адаптер
`EffectLogEntryAdapter`.

Сделаны фазы/контакты/API: `phases.*` возвращают `TurnState`;
`encounters` — `EncounterOption`/`EncounterCardInfo`/`EncounterResult`
(`pending_combat` — `list[Monster]`); API — `MythosConfig` (вход),
`MythosRequirements` (RootModel, этап → цвета), `GameStateOut.turn:
TurnState` (`state` остаётся JSON-границей).

`start_combat` теперь ставит `pending_choice(kind="combat")`; `/fight`
проверяет ожидание и снимает его после боя. Характеристики монстров
(ужас/ущерб, навык и модификатор) берутся из
`data/monster_checks.json` (парсер `scripts/parse_monster_checks.py`).
Данные символов Мифа — `data/mythos_symbols.json` (217 карт).

Включён `extra="forbid"` в `StepBase`/`EffectSide`/`CardEffect`/
`ConditionBase`/`Branch`; `SideMeta` оставлен ленивым (`allow`).
Разметка `data/effects/core.json` (20 карт) проходит валидацию.

Дальше — разметка сложных карт и текстов Мифа.

### 1) Сложные карты core с `[Расплата]`

`3611` Пёс Тиндалоса, `3614` Ми-го, `3617` Змеиный народ, `3622` Зомби,
`3626` Ночной призрак, `3627` Колдун, `3903` Ктилла, `3905` Данвичский
ужас, `3907` Нуг.

Важно: у монстров иконка `[Расплата]` на лице, но **текст эффекта — на
обороте**; `apply_reckoning` уже применяет эффекты монстров с `side=1`,
а существующие 8 записей в `data/effects/core.json` переведены в `back`.

Чего не хватает в DSL:
- **`nearest_investigator` / player_id ближайшего сыщика** — сейчас
  `nearest_location` возвращает только локацию. Нужно для `3611`
  (монстр к ближайшему сыщику + `start_combat` с этим сыщиком) и `3627`
  (ближайший сыщик берёт «Проклятие»). Вариант: расширить
  `NearestLocationStep` (`store_player_as`) или новая операция.
- **Движение сыщика/монстра «в сторону»** — для `3617` (ближайший
  сыщик на 1 локацию к монстру) и `3626` (на 2 локации к ближайшему
  сыщику / в соседнюю + задержание).
- Для `3622`/`3907` нужны `card_id` карт «Орда зомби» / «Упырь» из
  `data/cards`; `spawn_monster` с `card_id` уже работает.
- `3614` можно сделать уже сейчас: `nearest_location(target_kind="clue")`
  → `move_monster` → `discard_clue`.
- `3905` можно сделать через `roll_die` с `max="half_investigators"` →
  `open_gate`.

`start_combat` уже ставит `pending_choice(kind="combat")`; `/fight`
проверяет ожидание и снимает его после боя. Если после `start_combat`
в эффекте есть ещё шаги — движок их выполнит сразу, паузы между шагами
пока нет; для текущих карт `start_combat` — последний шаг.

### 2) `on_spawn` монстров

У части монстров есть зелёная иконка «Когда этот монстр выкладывается
на поле, …» (обычно перемещение). В HTML иконка не выделена — искать по
тексту карты («Когда этот монстр выкладывается на поле»). Запись в
`docs/backlog.md`, пока не реализовано.

### 3) Тексты карт Мифа

Символы (`omen/rec/gate/clue/surge`) уже управляют общими шагами
`resolve_mythos`. Осталось разметить **тексты** карт (`on_mythos`) —
217 карт; это следующий большой объём после core `[Расплата]`.

Отложено (см. `docs/backlog.md`): Enum для магических строк,
уникальные активы отдельной колодой, `on_spawn`.

## Сессия 14.12.2026 — разметка сложных карт `[Расплата]`

Закрыты недостающие возможности DSL и размечены 9 карт монстров core
(`data/effects/core.json` теперь **31 карта**): 8 карт с `[Расплата]`,
`3626` (выбор соседней локации) и 2 контакта (`2019`, `2032`).

### Новое в DSL / движке

- `nearest_location` + `store_player_as` — вместе с `store_as` кладёт в
  контекст **id сыщика** из найденной локации (если в ней несколько —
  наименьший player_id). Найдено по правилу «Засада»
  (arkham.town/eh/rules#zasada).
- `Target` в шагах/условиях теперь принимает ссылки `$ctx.x` /
  `$choice.x` (`_target_player_id` резолвит их) — например,
  `gain_condition` с `"target": "$ctx.victim"`.
- Новое условие `ctx_set` (`{"type":"ctx_set","field":"victim"}`) —
  «в контексте есть непустое поле»; нужно, т.к. ближайшего сыщика может
  не быть (шаг не должен падать).
- Новая операция `move_toward` — двигает сыщика/монстра на N локаций к
  цели по кратчайшему пути. Путь — `paths.shortest_path` (новый BFS).
  Цель: `toward_player_id` / `toward_token_id` / `toward_location`.
  Если цели нет — шаг не падает (`moved=False` в логе).
- Новая операция `ambush` — монстр нападает из засады: создаётся «для
  боя» (`Monster.ambush=True`), ставит `pending_choice(kind="combat")`,
  а после боевого контакта сбрасывается, даже если не побеждён
  (`combat._finalize_ambush` на всех путях завершения боя; пауза на
  реакцию контакт не завершает). Монстр — по `card_external_id`/
  `card_id` или вслепую из колоды обычных монстров.
- `open_gate.random_location` — врата в случайной локации без врат
  (`mythos._open_random_gate`). Точное правило про жетон улики — в
  `docs/backlog.md` (банк жетонов не смоделирован).
- `spawn_monster.card_external_id` / `ambush.card_external_id` —
  версионируемая разметка ссылается на карту по `external_id`, а не по
  id БД (`card_id` оставлен для тестов).
- `Monster.ambush: bool` (state_models); лог-модели `MoveTowardLog`,
  `AmbushLog`, у `NearestLocationLog` появился `player_id`.
- **Выбор локации игроком**: `PendingChoice.kind` получил `"location"` +
  поле `options`; `reactions.build_location_pending`/`_resolve_location`
  (ответ — `/reaction` с `location`); операция `choose_location`
  (варианты — соседние локации по карте мира или явный `locations`);
  лог-модель `ChooseLocationLog`.
- **`effects.bind_ctx`** — ссылки `$ctx.*` в отложенных шагах
  (`optional`/`choose_location`) заменяются значениями в момент
  постановки выбора; `$choice.*` резолвится при ответе.
- `services.resolve_reaction`/`api.ReactionIn` получили поле `location`.

### Размеченные карты (`data/effects/core.json`)

- `3611` Пёс Тиндалоса — к ближайшему сыщику + немедленный бой;
- `3614` Ми-го — к ближайшей улике + сброс улики;
- `3617` Змеиный народ — кубик 1–2: ближайший сыщик на 1 локацию к
  монстру (`move_toward`);
- `3622` Зомби — выложить «Орду зомби» (external 3904) и сбросить себя;
- `3627` Колдун — кубик 1–2: ближайший сыщик берёт «Проклятие»;
- `3903` Ктилла — «Глубоководный» (external 3606) нападает из засады на
  ближайшего сыщика (`ambush`);
- `3905` Данвичский ужас — кубик ≤ половины сыщиков: открыть врата
  (`random_location`);
- `3907` Нуг — выложить «Упыря» (external 3608) в локацию монстра.
- `3626` Ночной призрак — если сыщик в локации: выбор соседней локации
  (`choose_location`), сыщик и монстр уходят туда, сыщик задержан; иначе
  монстр идёт на 2 к ближайшему сыщику. Упрощение: при нескольких
  сыщиках в локации берётся один (наименьший `player_id`).
- `3614` награда «возьмите артефакт» при победе — СДЕЛАНО (on_defeat +
  `gain_item` артефакта, колода `artifact_deck`).

### Часть 3: enum-типизация и засада в контактах

- `Skill(str, Enum)` в `state_models` (+`SKILL_NAMES` из него);
  DSL-поля `skill` (`check`, `check_by_successes`, `modify_skill`,
  `skill_at_least`) и `MonsterCheck.skill` типизированы, `use_enum_values`
  оставляет строки в JSON. Опечатка навыка теперь ошибка валидации.
- `gain_condition.code` → `ConditionCode | None` (enum уже был, 49 кодов
  совпадают с данными).
- `Card.CardType` расширен (Монстр/Эпический монстр/Артефакт/Уникальный
  актив); сравнения «эпический» и фильтр `card_type="Монстр"` — через enum.
- Новое условие `ctx_equals` (поле контекста == значение) — ветвление
  контактов по `$ctx.zone`.
- `gain_item`/`discard_item`: `card_external_id` (версионируемая разметка)
  и `card_id` как ссылка `$choice.x`; имя предмета берётся из карты.
- **Исправлен баг** `services.fight`: сервис снимал `pending_choice`
  после боя даже если бой приостановился на реакцию (удалял reaction-
  pending). Теперь снимается только тот бой, который ждали.
- **Размечены контакты** `2019`, `2020`, `2029`, `2032` — полностью (все
  зоны): проверки с модификатором, артефакты, состояния, `ambush`
  (named/вслепую), `take_clue`, перемещение улики в ближайшее
  море/глушь. В `core.json` теперь **33 карты**.
  Остальные контакты с засадой упираются только в «если победили/
  иначе» — см. `docs/backlog.md`.
- **`op=take_clue`** — «получите эту улику» в поисковом контакте берёт
  жетон **с поля** в локации сыщика (а не из банка).
- **`op=move_clue`** — «переместите эту улику в ближайшее море/глушь»:
  `nearest_location` теперь умеет искать по **типу локации**
  (`city`/`wild`/`sea`) и кладёт все равноудалённые в `store_ties_as`;
  `choose_location` при одном варианте применяет шаги сразу (по правилу
  «Ближайший» выбор нужен только при равенстве), а `locations` может
  быть ссылкой `$ctx.x` на список. `place_clue` снова может класть
  несколько улик в локацию (по справочнику лицо жетона игнорируется).
- `PendingChoice.location` — локация события для отложенных шагов;
  `optional`/`choose_location` прокидывают её в контекст при ответе.

### Часть 4: исходы боя засады

- `ambush` получил `victory_steps` / `otherwise_steps` («если победили /
  в противном случае»). Они хранятся в `pending(kind="combat")`
  (`PendingChoice.victory_steps/otherwise_steps`), переживают паузу на
  реакцию (переносятся в pending реакции) и применяются сервисом, когда
  контакт завершён: `combat.apply_combat_aftermath`; ответ `/fight`
  содержит `aftermath` (`applied`, `monster_defeated`, `log`), а ответ
  на реакцию — `aftermath` в payload.
- Исходы НЕ привязываются к внешнему ctx заранее: внутри доступны
  `$ctx.player_id`, `$ctx.location`, `$ctx.monster_token_id`; шаги могут
  строить свой контекст (`nearest_location` → `choose_location` →
  `move_clue`).
- Размечены контакты `2021`, `2023`, `2024` — полностью; в `core.json`
  **36 карт**. Без новых возможностей остались `2009`, `2015`, `2017`,
  `2025` (см. backlog: `optional` с ценой-предметом/«иначе»,
  `close_gate`, выбор монстра).

### Часть 5: optional с предметом/«иначе», close_gate

- `OptionalCost.item_type` — цена «сбросить 1 предмет» (напр. заклинание);
  выбор конкретного предмета — `choice.card_id` из `/reaction`
  (иначе последний в корзине).
- `optional.else` (`OptionalStep.else_steps`) — «В противном случае …»:
  применяется при отказе игрока И сразу, если цены физически не хватает.
- **`close_gate`** — сброс врат с поля (`location` или
  `$choice.gate_location`).
- `/reaction` принимает `choice` (произвольные ключи разметки), который
  прокидывается в отложенные шаги (`$choice.*`).
- Исправлено: ожидание снимается **до** применения шагов ответа — иначе
  новый pending (например, `ambush` в ветке «иначе») затирался.
- Размечены контакты `2009`, `2015`, `2017`, `2025` — полностью; в
  `core.json` **40 карт**, все core-контакты с засадой/поисковой уликой
  закрыты.

### Часть 6: on_spawn монстров

- Новый триггер `on_spawn`; сторона карты теперь может иметь несколько
  триггеров (`EffectSide.extra`, `ExtraEffect`), а
  `apply_effect(..., trigger=...)` выбирает шаги основного или
  дополнительного триггера (`effect_models.side_trigger_steps`).
- Хук `effect_hooks.apply_monster_spawn` — при РЕАЛЬНОЙ выкладке
  (`spawn_monster`, врата, наплыв); при засаде не вызывается; для
  «ведущего сыщика» в контексте `player_id` ведущего.
- `SpawnMonsterLog.log` — вложенный лог `on_spawn`.
- Размечены core-монстры: 3603/3604/3607/3609/3615/3617 (переезды) и
  3624 (Проклятие ведущему); в `core.json` **47 карт**.

### Часть 7: on_defeat и ResultBase

- Новый триггер `on_defeat` («Победив этого монстра…»), хук
  `effect_hooks.apply_monster_defeat`. Срабатывает при победе в боевом
  контакте (в т.ч. после продолжения после реакции); `player_id` —
  победитель; урон эффектом вне боя его не вызывает.
- `FightResult.defeat_effects` / `CombatResumeResult.defeat_effects`
  (`CardEffectRun`).
- Исправлены «грабли»: финальный `_save_inv` сохранял устаревшую копию
  сыщика и затирал изменения `on_defeat` — эффект теперь применяется
  ПОСЛЕ сохранения.
- Рефакторинг результатов: `ResultBase(BaseModel)` с единым конфигом
  (`extra="allow"`); все 25 result-моделей наследуются от него
  (дублирующие `model_config` убраны).
- Размечены `3613` (Топор), `3619` (+1 рассудок), `3624` (optional:
  сбросить «Проклятие»); в `core.json` **47 карт**. Смягчение 3613
  («сбросить союзника вместо потери здоровья») — часть будущего класса
  «Боевые способности монстров» (исходы проверок ужаса/ущерба; см. backlog).

### Часть 8: боевые способности монстров

- Новые триггеры по исходу проверок: `on_horror_fail`/`on_horror_success`,
  `on_damage_fail`/`on_damage_success` (применяются ДО потери;
  `prevent_loss` уменьшает потерю), и после потери — `on_health_lost`/
  `on_sanity_lost`.
- Новая операция `skip_damage` («не проходите проверку [Сила]») —
  `combat` читает флаг из лога способности → `FightResult.skipped_damage`.
- `remove_monster` по успеху проверки завершает бой победой (с `on_defeat`).
- Результаты: `FightResult.ability_effects` и
  `CombatResumeResult.ability_effects`; хук обобщён —
  `effect_hooks.apply_monster_trigger` (spawn/defeat — обёртки).
- Размечены core-монстры: 3608 (Паранойя), 3625 (Проклятие), 3627
  (−1 здоровье), 3628 (пропуск Силы + лечение 2), 3902 (пропуск Силы),
  3904 (сброс актива); в `core.json` **50 карт**.
- Осталось: выбор игрока (3613 «сбросить союзника вместо потери») и
  подтип «Союзник» — backlog.

### Часть 9: таксономия предметов/состояний

- `engine/traits.py`: `parse_traits` нормализует `Card.subtype`
  (`"Вещь — Волшебная, Реликвия, Оружие"`, `"Союзник — Персонаж"`,
  `"Ореол"`, `"Соглашение — Обычное"`) в `ItemTraits`: категория,
  подтипы, флаги (`magical/team/relic/weapon/book/elixir/tarot/ally/
  character`), `spell_kind`; константы `CONDITION_CATEGORIES`.
- Факты из данных: цена активов 1–4, копии заклинаний `#1/#2`,
  состояния — 231 двусторонняя карта, 49 кодов;
  «Соглашение — Обычное» = Долг, «Соглашение» = pact/dark_pact/funding;
  «редкий» в данных отсутствует.
- Дизайн колод/резерва/правил получения и сброса — в backlog
  («Колоды активов/артефактов/заклинаний/состояний и резерв»).
- Тесты: `test_traits` (10).

### Часть 10: колоды и резерв (фаза 2)

- `Deck.discard`; хелперы `draw_deck_card` (верх/низ),
  `draw_deck_by_name` (колода → сброс), `return_card_to_deck`
  (двусторонние замешиваются, остальные в сброс), `draw_item`,
  `refill_asset_reserve`.
- `GameState`: `asset_deck`, `artifact_deck`, `spell_deck`,
  `unique_deck`, `asset_reserve` (4); сборка в `build_initial_state`
  по включённым дополнениям.
- `gain_item` без id — из колоды (заклинания/состояния снизу; `name` —
  поиск по имени); `discard_item`/`discard_self` возвращают карту по
  правилам сброса.
- `do_acquire`: покупка только из резерва (цена ≤ успехов), сброс карты
  резерва (`discard_reserve_id`), добор резерва в конце; в результате
  `reserve`/`discarded_reserve_id`.
- **Публичный `/state`**: порядок колод скрыт (`remaining`), сброс и
  резерв открыты (лицом вверх), мифы — `mythos_remaining`; исходный
  `Game.state` не мутируется.
- Тесты: `test_decks` (8), `test_public_state` (3),
  `ItemDeckGainTests` (19), acquire-резерв (5).

### Тесты

- `test_effects`: `NearestVictimTests` (2), `MoveTowardTests` (5),
  `AmbushTests` (5), `ChooseLocationTests` (8), `TakeClueTests` (3),
  `MoveClueTests` (3), `NearestTypeTests` (4), `EnumValidationTests` (11),
  `ContactMarkupTests` (18), `CloseGateTests` (2),
  `OnSpawnTests` (4), `MonsterAbilitiesTests` (7), `test_ctx_set` (1).
- `test_traits` (10): таксономия предметов/состояний; `TraitMatchesTests`
  (5): `matches`/`item_matches` для фильтров по подтипу.
- `test_decks` (22): `BuildDeckTests` (8), `DeckModelTests` (4: верх/низ/
  тасовка сброса/забор по id), `FilteredDrawTests` (10: подтип, цена,
  резерв, уникальные без «Задач», состояния, забор карты из колод,
  именованный актив из резерва, `from_reserve` только для актива);
  `test_public_state` (3): колоды/резерв/сброс и публичный вид состояния.
- `test_starting_items` (12): `on_start` (билеты/ресурсы/`improve_skill`/
  выбор навыка), стартовые локации, разметка 59 сыщиков,
  `apply_start_effects`.
- `test_investigator_abilities` (20): пассивки и действия Чарли/Боба,
  Дженни (acquire +2 Общение), core-пассивки/действия (Лео/Силиас/Джим/
  Диана/Марк/Лили/Триш) и хуки проверок.
- `test_actions`: `AcquireTests` (+1: тег «Долга» при ссуде и сброс по
  категории «Соглашение»).
- `test_combat`: `AmbushCombatTests` (2) + сохранение reaction-pending
  в `/fight` (1) + `AftermathTests` (4) + `DefeatEffectsTests` (5, вкл.
  3614 → артефакт) + `MitigationChoiceTests` (7) + очередь (3: два боя
  подряд, отказ `/fight` при чужом выборе, замена боевого pending в
  очереди): пауза боя на выбор способности (3613), сброс союзника/
  отказ/нет цены/через сервис/послебоевые шаги засады.
- `test_reactions`: `LocationChoiceTests` (4) + очередь (3: sequential
  optional/не-голова, две реакции на потери, `adopt_combat_pending`).
- `test_mythos`: `ReckoningMarkupTests` (20), `OnSpawnMarkupTests` (2).
- Итого **637 тестов OK**.

### Сессия 14.12.2026 — жетоны врат и улик (Deck-стопка/банк)

Коммит `100b353`:

- **Обобщённый `Deck[T]`**: `cards`/`discard` теперь любого типа;
  для карт — `Deck[int]`, для жетонов — `Deck[GateToken]` (стопка врат) и
  `Deck[ClueToken]` (банк улик); добавлены `take_at`, `peek_top`,
  `put_top`, `put_bottom`, `ensure_cards(count, rng)` (сброс
  перемешивается и кладётся под низ — правило «не хватает врат/жетонов»).
- **Данные**: `scripts/parse_token_components.py` → `data/tokens.json`:
  27 жетонов врат (локация + знак + дополнение; 9 core, 6 mom, 6 utp,
  3 mon, 3 dl) и 55 жетонов улик (по одному на локацию мира; 36 core,
  7 dl, 6 utp, 6 mom). `.gitignore`: `tokens.json` версионируется.
- **Состояние**: `GameState.gate_deck` / `clue_deck` (None — legacy без
  модели жетонов, старые тесты работают по-прежнему); `Gate.token_location_id`
  (какой жетон открыл врата) и `ClueOnBoard.token_location_id` (лицо
  жетона улики); `build_initial_state` собирает и перемешивает стопку и
  банк.
- **Врата**: `mythos.open_gate(game, location=None, symbol=None)` без
  локации тянет верхний жетон стопки (локация и знак — с жетона; при
  пустой стопке сброс перемешивается в стопку; если пусты оба — +1 doom).
  Явная локация (вызовы/тесты) берёт совпадающий жетон, если он есть, иначе
  открывает врата без жетона. `close_gate` возвращает жетон в сброс
  (`gate_deck.discard`). `_op_open_gate random_location` → по жетону.
- **Улики**: `place_clues` выкладывает по жетону из банка (лицо → локация),
  `place_clue` — из банка (в явную локацию — лицо игнорируется, но
  запоминается; без локации — по лицу; при пустом банке и сбросе —
  `pending kind="location"` ведущему, `CluesResult.pending_ids`),
  `mythos.random_location` (сбросить жетон банка → локация с лица; сброс
  в `clue_deck.discard`), `discard_clue` возвращает жетон в сброс,
  `take_clue` переносит лицо в `ClueItem.location_id`, `gain` улик тянет
  жетоны из банка, `pay_clues` возвращает потраченные жетоны в сброс.
- **Акачи (1)**: действие размечено — `choose_gate_token` (`count=2`):
  показывает 2 верхних жетона (при нехватке — сброс под низ стопки),
  `pending kind="gate_token"` (ответ `/reaction`:
  `choice={"gate_token": N}`), выбранный — наверх, остальные — под низ;
  лог `ChooseGateTokenLog`.
- **Публичный state**: `gate_deck`/`clue_deck` в `HIDDEN_DECK_KEYS`
  (`remaining` + открытый `discard`), лицо улик на поле скрыто.
- **Тесты**: `test_tokens.py` (19). Всего **637 тестов OK**.

### Сессия 14.12.2026 — опции «можете» (pre-flight, вариант C) и жетоны

Коммит `40eb903`. Сняты оба упрощения предыдущей сессии:

- **Реестр опций «можете»** (`engine/options.py`): провайдеры `check_bonus`
  (пассивки `bonus_dice` с `once_per_round` у сыщиков в локации актора;
  опция принадлежит владельцу пассивки) и `clue_to_sanity` (Норман, только
  его траты); `option_id(owner, op)` → `passive:<owner>:<op>`.
- **Pre-flight подтверждения**: `PendingOption`/`PendingIntent`,
  `GameState.pending_intent`, `pending kind="confirm"` (`choices`,
  ответ `/reaction` с `choice={"selected": [...]}`); `options.begin_intent`
  собирает опции по намерению (`action`/`fight`/`encounter`), создаёт
  confirm-pending владельцам (по одному на владельца); `services.perform_action`
  / `fight` / `resolve_encounter` при наличии опций возвращают
  `{"awaiting_choices": True, "pending": ..., "pending_choices": [...]}`
  и НЕ выполняют действие; после ответов на все confirm `services.resolve_reaction`
  выполняет намерение (`_execute_intent`) с `use_options` и возвращает
  `intent_result`. Для боя боевой pending (засада) переносится в намерение.
- **`use_options` вместо булевых флагов**: `EffectContext.use_options`,
  `investigator_check_bonus(..., use_options=...)`,
  `plan_clue_payment/pay_clues(..., use_options=...)`, параметры
  `actions/combat/encounters`; `optional` pending запоминает `use_options`
  для отложенной оплаты. Из API/payload убраны `use_passive_bonus`/`use_sanity`.
  `phases.validate_action` — проверка допустимости действия до pre-flight;
  действие/контакт при незакрытом pending отклоняются.
- **Жетоны улучшений**: `InvestigatorState.improvement_tokens` (значения
  1/2); `improve_skill` ведёт ведомость, `modify_skill` гасит/добавляет
  жетоны; `reallocate_improvements` (Лола) тратит только целые жетоны —
  «+2»-жетон нельзя разменять на один пункт. Обратная совместимость:
  положительный `skill_modifiers` без ведомости = жетоны «+1».
- **Реактивные «можете»**: Жаклин (`clue_on_other_condition`) и Дженни
  (`remove_debt_once`) ставят `pending kind="optional"` (`passive_op`,
  у Жаклин ещё `reveal_card_id` оборота взятой карты); отказ не тратит
  «раз в раунд»; лог `GainConditionLog.clue_offers`/`debt_offers`.
  `discard_condition` теперь возвращает карту состояния в колоду.
- **Тесты**: `test_options.py` (7: pre-flight действия/отказа/нескольких
  владельцев/Нормана/боя/недопустимой опции/сбора опций), обновлены
  `CorePassivesPart3Tests` (+ тесты жетонов и `use_options`). Всего
  **618 тестов OK**.
- **Осталось по core**: действие Акачи (стопка жетонов врат — backlog
  «Случайные локации»), пассивка Триш (переброс 2 кубиков за улику —
  нужна общая механика перебросов уликами).

### Сессия 14.12.2026 — core-пассивки, часть 3

Коммит `1ba2691`. Закрыты оставшиеся core-пассивки и действие Лолы:

- **Учёт «раз в раунд»**: `GameState.passive_uses` (список ключей
  `<player_id>:<op>`, сброс в `phases._reset_round_flags`); хелперы
  `effects.passive_was_used`/`mark_passive_use`.
- **7 Лола**: действие `reallocate_improvements` (обмен жетонов
  улучшений через `skill_modifiers`; `choice.spend`/`choice.improve`,
  суммы совпадают, кап +2, ошибки → `skipped`); пассивка `bonus_dice`
  с `once_per_round` — +1 кубик сыщику в её локации (учёт в
  `investigator_check_bonus`, ключ `<owner>:bonus_dice`).
- **4 Жаклин**: пассивка `clue_on_other_condition` — раз в раунд +1
  улика, когда ДРУГОЙ сыщик берёт состояние, кроме обычных (признак
  не «обычный»); вызывается из `notify_condition_gained` при
  `gain_condition`.
- **9 Норман**: пассивка `clue_to_sanity`; оплата улик через
  `effects.plan_clue_payment`/`pay_clues` — если не хватает ровно
  одной улики и пассивка не использована, заменяет её 1 рассудком
  (`spend`, цена `optional`, `do_rest` в Мир грёз).
- **34 Дженни**: пассивка `remove_debt_once` — раз в раунд сбросить
  только что взятый «Долг» (свой или чужой); в `do_acquire` (ссуда) и
  `gain_condition` через `notify_condition_gained`, карта возвращается
  в колоду состояний.
- **1 Акачи**: пассивка `move_after_close_gate` — при закрытии врат в
  контакте в Иных мирах (`EffectContext.encounter_kind == "otherworld"`,
  передаётся `encounters.resolve_encounter`) ставит `optional` с
  выбором локации с вратами или уликами (`choose_location` → `move`).
- **Логи**: `ReallocateImprovementsLog`, `ClueOnOtherConditionLog`,
  `ClueToSanityLog`, `RemoveDebtOnceLog`, `MoveAfterCloseGateLog`,
  `BonusDiceLog.once_per_round`, `GainConditionLog.clue_watchers`/
  `removed_by`, `CloseGateLog.log`.
- **Тесты**: `test_investigator_abilities.CorePassivesPart3Tests` (16
  тестов). Всего **607 тестов OK**.
- Упрощения (сняты в `40eb903`, см. сессию выше): «можете» у пассивок
  Лолы/Жаклин/Нормана/Дженни сервер применял автоматически; у Лолы
  `+2`-жетон считался за 2 пункта модификатора.
- **Осталось по core**: действие Акачи (стопка жетонов врат — backlog
  «Случайные локации»), пассивка Триш (переброс 2 кубиков за улику —
  нужна общая механика перебросов уликами).

### Сессия 14.12.2026 — core-действия сыщиков, часть 2

Коммит `eba0e5e`. Закрыты действия core-сыщиков (кроме Акачи/Лолы):

- **Диана (3)**: «если в локации есть культист — либо сбросьте всех
  монстров, либо переместите этого культиста в любую другую локацию».
  Разметка: `if monsters_in_location(name="Культист")` → `optional`
  (`steps`: `remove_monsters_in_location`, `else`: `choose_monster` →
  `choose_location(any_location)` → `move_monster`). «Либо…либо…»
  выражено через `optional` (ветка отказа = перемещение культиста).
- **Марк (8)**: `lose health 1` + `choose_monster` → `damage_monster`
  (один монстр — сразу, несколько — `kind="monster"`).
- **Лили (6)**: `exchange_health_sanity` — направление/количество в
  `choice={"source": "health"|"sanity", "amount": N}`.
- **Жаклин (4)**: действие «обмен уликами в любой локации» — пассивка
  `trade_anywhere.items=["clue"]` (обычное действие «Обмен»; как у Боба).
- **Лео (5)**: `check Общение` → `gain_item asset subtype="Союзник"
  from_reserve+from_discard` (колоду не трогает; `choice.card_id` —
  явный выбор).
- **Норман (9)**: `if monsters_in_location(gate_location)` → `optional
  cost.clues=2` → `choose_monster(gate_location)` → `remove_monster`.
- **Сайлас (10)**: `choose_location(path_type="ship")` → `move` +
  `grant_action(target="self")`.
- **Новое в DSL/движке**: `choose_monster` (`pending kind="monster"`,
  ответ `/reaction` с `choice={"monster_token_id": N}`, оба ключа
  `monster_token_id`/`token_id`); `remove_monsters_in_location` (эпические
  пропускаются); `exchange_health_sanity`; `choose_location.path_type`/
  `any_location`; `gain_item.from_discard` (+`state.draw_from_discard`,
  `state.take_card_from_sources`, fallback для `$choice`-ссылки карты);
  `trade_anywhere.items` (фильтр видов в `do_trade`); `monsters_in_location`
  — фильтры `name`/`gate_location`; `effects.bind_deferred` (привязка
  выбранных значений родительского выбора для вложенных pending).
- **Логи**: `ChooseMonsterLog`, `RemoveMonstersInLocationLog`,
  `ExchangeHealthSanityLog`, `TradeAnywhereLog.items`.
- **Тесты**: `test_investigator_abilities.CoreAbilitiesPart2Tests` (24
  теста: все действия выше, pending/ошибки выбора, резерв/сброс/колода
  Лео, эпический монстр у Дианы, нехватка улик у Нормана и т.п.).
- **`.gitignore`**: добавлено исключение `!backend/data/investigator_abilities.json`
  (файл ручной разметки раньше был в игноре — теперь версионируется).
- **Осталось по core**: действие Акачи (стопка жетонов врат), действие
  Лолы (нужна модель жетонов улучшений `+1/+2`, сейчас навык — единый
  `skill_modifiers`), пассивки Акачи/Жаклин/Лолы/Нормана/Триш и Дженни
  («Долг») — им нужен учёт «раз в раунд» у пассивок и/или модель
  перебросов уликами.

### Сессия 15.12.2026 — перебросы уликами и пассивка Триш

Закрыта общая механика «потратить улику — перебросить кубики» и последняя
core-пассивка (Триш). **665 тестов OK.**

- **Единый менеджер проверок `engine/checks.py`**: все проверки навыков
  (эффекты `op=check`/`check_by_successes`, действия, бой, контакты) идут
  через `checks.perform_check(game, player_id, skill, *, modifier=0,
  rerolls=0, clue_rerolls=0, combat=False, use_options=(),
  rng=None) -> CheckOutcome(check=CheckResult, inv=InvestigatorState)`.
  Он суммирует бонусы пассивок (`investigator_check_bonus`), считает
  перебросы уликами, бросает `dice.roll_check` (порог успеха —
  `effects.success_threshold`: Благословение 4 / Проклятие 6), списывает
  потраченные улики (`spend_reroll_clues`: жетоны — в сброс банка улик
  через `tokens.return_clue_token_to_game`) и сохраняет сыщика.
  `CheckOutcome.inv` — актуальная копия сыщика (вызывающему работать с
  ней, а не со старой копией).
- **`dice.roll_check`**: `clue_rerolls` (максимум улик), `dice_per_clue`
  (сколько кубиков за улику, по умолчанию 1; Триш — 2), `CheckResult.clues_spent`.
  Перебросы уликами идут ПОСЛЕ бесплатных `rerolls`, перебрасывают худшие
  промахи и останавливаются, когда все кубики стали успехами (лишние
  улики не тратятся). Порог успеха (`success_min`) применяется и к ним.
- **Правило**: улики перебрасывают кубики ТОЛЬКО в проверках навыков.
  `op=roll_die` (чистый d6, напр. `[Расплата]` «Благословения») — не
  проверка, `perform_check` не используется, улики не тратятся.
- **`clue_rerolls` у игрока** (объявленный максимум; ограничивается
  числом улик в руке): общий `ActionPayload.clue_rerolls` (все действия),
  `FightIn`/`EncounterIn` (API), `services.fight`/`resolve_encounter`,
  `PendingIntent.clue_rerolls` (pre-flight), `EffectContext.clue_rerolls`
  (эффекты, контакты, `do_special`), `CombatResume.clue_rerolls`
  (продолжение боя после реакции/выбора способности).
- **Модели результатов**: `CheckSummary` переехала из `actions.py` в
  `results.py` и стала единой моделью итога проверки
  (`skill`/`dice_count`/`successes`/`rolls`/`passed`/`clues_spent`,
  `CheckSummary.from_check(check, **extra)`); боевые результаты
  `HorrorCheckResult`, `DamageCheckResult`, `CombatCheckResult` наследуются
  от неё (`sanity_lost`/`health_lost`/`wounds_dealt`) — `clues_spent`
  объявлено ровно один раз. У логов `CheckLog`/`CheckBySuccessesLog` тоже
  `clues_spent`.
- **Пассивка `clue_reroll`** (Триш Скарборо, 11): модель
  `effect_models.ClueRerollStep` (`dice_per_clue: int = 2`), лог
  `log_models.ClueRerollLog`, обработчик `effects._op_clue_reroll`; хук
  `effect_hooks.investigator_clue_reroll_dice(game, actor_id)` — максимум
  по пассивкам сыщиков в ТОЙ ЖЕ локации, что и актор (включая саму Триш),
  по умолчанию 1. Разметка в `data/investigator_abilities.json` (ключ
  `"11"`), `data/effects/investigators.json` перегенерирован скриптом
  `scripts/parse_starting_items.py` (59 карт, валидно).
- **Что переведено на `perform_check`**: `effects._op_check`,
  `effects._op_check_by_successes` (свежий бросок; `use_ctx_successes` —
  без броска и без улик), `actions.do_rest` (проверка Воли − 1 в Мир
  грёз; проверка теперь ДО восстановления — при отказе оплаты уликой
  состояние не меняется), `actions.do_acquire` (Общение),
  `combat.fight_monster` (ужас и ущерб), `combat._continue_damage_phase`
  (после реакции на ужас; `clue_rerolls` из `CombatResume`).
- **`EffectContext.clue_rerolls`** прокидывается также в способности
  монстра (`apply_monster_trigger(..., clue_rerolls=...)`) и `do_special`.
- **Тесты**: `tests/test_clue_rerolls.py` (28): движок кубиков (в т.ч.
  остановка на успехах, `dice_per_clue`, Благословение/Проклятие),
  `perform_check` (списание, возврат жетонов в сброс банка, ограничение по
  руке), `op=check` vs `op=roll_die`, Триш (разметка, рядом/далеко, 2
  кубика за улику), `do_acquire`/`do_rest`, бой (ужас/ущерб), сервис
  `services.fight`, наследование `CheckSummary`, API-схемы.

### Сессия 15.12.2026 (продолжение) — колоды, фаза 4

Закрыт хвост колод (backlog «Колоды активов/... — фаза 4»). **673 теста OK.**

- **Выбор карты из резерва** (правило справочника «Получение карты из
  резерва»: сыщик берёт из резерва одну подходящую карту **на свой
  выбор**). `gain_item` с `from_reserve`:
  - несколько подходящих карт резерва → `pending kind="item"`
    (`options` — id карт строками; `choices` — `PendingOption` с
    `label`=название, `description`=подтип, `data`={card_id,name,cost,
    subtype}); `steps` — тот же `gain_item` с `card_id: "$choice.card_id"`;
    ответ `/reaction` с `choice={"card_id": N}`;
  - одна карта → берётся сразу (`take_card_from_sources(reserve=True)`);
  - ни одной → `from_discard` (если задан) или `skipped` как раньше.
  Код: `state.reserve_candidates(game, name=, subtype=, max_cost=)`;
  `reactions.build_item_pending` / `_resolve_item` / `append_pending_steps`;
  `effects._reserve_item_pending`; `GainItemLog.pending/pending_id/options`;
  `PendingChoice.kind` += `"item"`; метка в `services.resolve_reaction`.
- **Продолжение цепочки после выбора**: `effects.apply_steps` после шага
  сравнивает очередь pending; если шаг поставил выбор из
  `CONTINUATION_KINDS` (`"item"`) и в цепочке есть шаги после него —
  остаток дописывается в `pending.steps` (ссылки `$ctx.*` привязаны через
  `bind_ctx`, `$choice.*` разрешит ответ) и текущий список шагов
  прерывается (`_attach_continuation`). Для optional/reaction (ветвление
  согласие/отказ) не применяется.
- **«Задачи»** (`Card.subtype` = «Задача»): это обычный подтип (личное
  задание; по данным — 90 в уникальных активах + 7 в обычных активах,
  только дополнения; в базовой игре нет). Проверено: в справочнике
  arkham.town (база + все дополнения) и в текстах карт отдельного
  правила/выдачи «Задач» нет — старая запись backlog «выдача по
  Древнему/локации» была домыслом. Убрано исключение `exclude_tasks`
  (`state._card_matches` / `_draw_filtered` / `draw_item`) — «Задача»
  выпадает как обычная карта своей колоды.
- **Публичный state**: корзина `uniques` у сыщика отдаётся как есть,
  `unique_deck` скрыт по порядку (`remaining` + открытый `discard`) —
  закреплено тестом `test_public_state.test_uniques_bucket_visible_and_
  unique_deck_hidden`.
- **Тесты**: `tests/test_reserve_choice.py` (7: pending при нескольких
  кандидатах, выбор/добор резерва, неверная карта, одна карта сразу,
  фильтр по имени, откат на сброс, отложенное продолжение цепочки);
  обновлены `test_decks.test_unique_random_includes_tasks`,
  `test_public_state`.

### Сессия 15.12.2026 (продолжение-2) — тексты Мифа (core, 8 карт) и `plainback`

**689 тестов OK.**

- **`mythos.resolve_mythos`**: в контексте `on_mythos` теперь
  `player_id` = ведущий сыщик (`game.lead_investigator_id`; None, если не
  задан). «Ведущий сыщик …» размечивается `target: "self"`, «Каждый
  сыщик …» — `for_each_investigator` (выборы `optional` встают в очередь
  по одному на сыщика; отвечают через `/reaction`).
- **Размечено 8 карт Мифа core** в `data/effects/core.json` (было 50,
  стало 58; `mark_effects --validate`: 117 карт, 0 ошибок):
  - `3002` «Пора отчаяния» — `for_each_investigator` → `if
    has_condition(«Благословение»)` → `optional` (сбросить состояние |
    иначе `lose` 2 здоровья/2 рассудка), без Благословения — сразу
    потеря;
  - `3005` «Бермудский треугольник» — `for_each` → `roll_die` 1–2 →
    `move` в `space-8` + `delay`;
  - `3008` «Отчаянные времена» — `optional` ведущему (взять «Тёмную
    сделку» | иначе `modify_doom` +2);
  - `3012` «Сплотить людей» — `gain_item` asset `subtype: "Союзник"`
    ведущему (из колоды активов);
  - `3015` «Навязчивые кошмары» — `for_each` → `optional` cost clues=1 |
    иначе `lose` 2 рассудка + `gain_condition subtype="Безумие"` (при
    нехватке улик `else` применяется сразу);
  - `3019` «Аномальная жара» — `for_each` → `optional` (стать
    задержанным | иначе `lose` 3 здоровья);
  - `3029` «Банковские услуги» — `gain_condition code="debt"` ведущему;
  - `3039` «Поддержка церкви» — `gain_condition code="blessing"` ведущему.
- **`.plainback` — не сторона карты**: `scripts/parse_cards.py`
  (`_parse_sides`) пропускает секции `.plainback` («Общая рубашка колоды
  …, текста на обороте нет»). Раньше они попадали в `data.sides` и
  `is_two_sided_card` (`len(sides) > 1`) считал односторонние карты
  (карты Мифа, контакты, обычные активы) двусторонними — например, сброс
  актива замешивался бы в колоду вместо сброса. Локальные файлы
  `backend/data/cards` очищены (1857 «сторон-рубашек» убрано; данные не в
  git — при необходимости перегенерировать парсером и
  `manage.py import_cards`).
- **Тесты**: `test_mythos.MythosTextMarkupTests` (16): валидность
  разметки, все 8 карт (согласие/отказ `optional`, нехватка улик,
  броски, ведущий сыщик, очередь выборов на двух сыщиков).
- Незакрытые потребности для остальной разметки Мифа — в backlog
  («Тексты карт Мифа»).

### Сессия 15.12.2026 (продолжение-3) — поисковые контакты Антарктиды

**690 тестов OK.**

- **Проверено про улики Антарктиды**: в `data/tokens.json` они есть — 6 в
  конце `clue_tokens` (`"expansion": "mom"`): `plateau-of-leng`,
  `city-of-elder-things`, `snowy-mountains`, `frozen-waste`, `lake-camp`,
  `miskatonic-outpost` (по одному на локацию антарктического поля; id —
  это id локации, а не слово «Антарктида»). Врата mom: 3 на локациях
  поля + 3 на локациях базового поля (`amazon`, `pyramids`, `tunguska`).
- **Починен поисковый контакт Антарктиды**: в `world.json` у антарктических
  локаций в `decks` перечислены и базовая колода (`mountains`/`outpost`),
  и поисковая (`antarctica`, «Поисковый контакт в Антарктиде»). Движок
  раньше показывал `antarctica` как базовый контакт (всегда), а при улике
  добавлял общую колоду `search`. Теперь (`encounters.py`):
  - `SEARCH_DECKS = {SEARCH, ANTARCTICA}` — поисковые колоды из `decks`
    не считаются базовыми (доступны только при улике в локации);
  - `FIELD_SEARCH_DECKS = {"antarctica": EncounterDeck.ANTARCTICA}` — при
    улике на локации поля `antarctica` даётся `antarctica` (source="clue"),
    в остальных локациях — общий `search`. По правилам: «Улика на
    антарктическом поле — поисковый контакт в Антарктиде (он считается
    поисковым контактом)».
- **Тесты** (`test_encounters`): `test_antarctica_base_decks_without_clue`
  (без улики — только `mountains`), `test_antarctica_clue_adds_antarctica_
  search` (с уликой — `mountains` + `antarctica` с source="clue"); в
  тестовом world у `plateau-of-leng` добавлено `field: "antarctica"`.
- Доки: `docs/phases.md` (таблица контактов + «поисковые колоды не
  базовые»), `docs/effects.md` (состав `clue_tokens` по дополнениям).

### Сессия 15.12.2026 (продолжение-4) — тайны (Mysteries), победа/поражение

Блок 1 каркаса («Тайны + победа/поражение + пробуждение Древнего»).
**720 тестов OK** (+30: `tests/test_mysteries.py`), `manage.py check` чист.

- **Модели** (`state_models.py`): `ActiveMystery` (`card_id`, `name`,
  `progress`, `target`, `is_final`, `location_id`,
  `epic_monster_token_id`), `SolvedMysteryRef`, `MysteriesState`
  (`required`, `solved`, `current`, `final_active`); в `GameState`:
  `mystery_deck: Deck[int] | None`, `mysteries: MysteriesState | None`,
  `outcome` (`GameOutcome = Literal["victory","defeat"]`).
  `results.py`: `MysteryResult`.
- **Число тайн для победы — из листа Древнего, НЕ константа**:
  `mysteries.mysteries_required(ancient)` парсит `ancient.abilities`
  фразой «Если разгаданы N тайн, сыщики побеждают» → 3 по умолчанию,
  **4 — «Возрождение Старцев» (107)**, **2 — Ньярлатхотеп (116) и
  Хастур (111)**. Фразы пробуждения («разгаданы 2 тайны или …»,
  Сизигия 108) не считаются. Особые Древние (Сизигия, Ми-го 117) —
  блок «Лист Древнего».
- **Модуль `engine/mysteries.py`**: `mysteries_required`,
  `init_mysteries(game, deck)` (первая тайна из колоды + required),
  `mystery_target(card)` (порог из `Card.effect["mystery_target"]` —
  плоский или `front`; в `EffectSide` добавлено поле `mystery_target`),
  `advance_mystery(game, amount=1, *, solve=False)` (прогресс; разгадка
  по `target`/`solve`; сброс карты в `mystery_deck.discard`; следующая
  тайна; при `solved >= required` → `outcome="victory"`; `skipped`
  `no_mystery`/`game_over`), `on_awakening(game)` (`final_active`,
  `is_final`).
- **`state.py`**: `build_mystery_deck(game)` («Тайна» + дополнения +
  `ancient=game.ancient.name`), в `build_initial_state` — колода тайн,
  `mysteries=init_mysteries(...)`.
- **`mythos.modify_doom`**: при doom→0 (переход в пробуждение) вызывает
  `mysteries.on_awakening` — текущая/следующие тайны становятся
  последними (`is_final`).
- **DSL** (`effects.py`, `effect_models.py`, `log_models.py`):
  операции `advance_mystery` (`amount: Ref`, `solve`) и `end_game`
  (`result`: victory/defeat, `reason`); условия `mystery_at_least`,
  `mystery_progress_at_least`, `ancient_awakened` (не требуют сыщика);
  логи `AdvanceMysteryLog`, `EndGameLog`.
- **Завершение партии по правилам** (`services._apply_outcome(game)`):
  видит `state["outcome"]` → `Game.Status.FINISHED`, `finished_at`, лог
  «Сыщики победили!/проиграли», broadcast; вызывается после действий
  (`_execute_action`), боя (`_execute_fight`), контакта
  (`_execute_encounter`), `local_move`, `pass_turn`, `resolve_mythos`,
  `resolve_reaction`. Ручной `finish_game` (хост) оставлен как есть.
- **Публичный state**: `mystery_deck` добавлена в `HIDDEN_DECK_KEYS`
  (порядок скрыт, `remaining` + открытый сброс); `mysteries` и `outcome`
  видны.
- **Тесты** (`test_mysteries.py`, 30): `mysteries_required` (3/4/2,
  Сизигия), сборка колоды по Древнему/дополнениям, `init_mysteries`,
  `advance_mystery` (прогресс, `target`, `solve`, следующая тайна,
  клэмп 0, победа при 2/3/4, `skipped`), DSL-валидация/применение
  (`advance_mystery`, `end_game`, `if` + условия, `mystery_target`),
  пробуждение (`is_final`), публичный state, `_apply_outcome`
  (victory/defeat/идемпотентность).
- **Данные (парсер тайн)**: `parse_cards._parse_sides` теперь разбирает
  `div.tc.tc--mystery` (путь
  `/html/body/main/div/div[2]/div[2]/section[1]/div[2]`, пример
  `/eh/card/3401`): `title` (`.t`), `subtitle` (`.anc-tag` — «Тайна ·
  Древний»), `flavor` (`.fl`), `text` (`.pt p` — абзацы правил, иконки в
  квадратных скобках `[Внимание]`, `[число сыщиков]`). `_parse_tc`
  пропускает `.tc--mystery` (это не контакт). Перепарсены все 105 карт
  тайн (`data/cards/*/mysteries.json`), импортированы в БД.
- Доки: `docs/phases.md` (раздел «Тайны»), `docs/effects.md`
  (`advance_mystery`, `end_game`, условия, `mystery_target`),
  `docs/data.md` (формат стороны тайны), `docs/backlog.md` (п. 1 каркаса
  закрыт).

### Сессия 15.12.2026 (продолжение-5) — лист Древнего (Ancient Sheet)

Блок 2 каркаса («Лист Древнего», базово). **754 теста OK** (+34:
`tests/test_ancients.py`), `manage.py check` чист, `mark_effects
--validate` 117/0.

- **`engine/ancients.py`**: `AncientSheet` (`parse_sheet`,
  `ancient_sheet(game)`, `awakening_info`): `doom`, `epithet`, `lore`,
  `abilities`, `setup` (`panels.setup`), `cultists` (`CultistPanel`),
  `awakening` (`AwakeningInfo`: title/text/defeat).
- **Панель «Культисты»**: у всех Древних в колоде монстров только
  «Культист» (карта 3601: «Используйте информацию в графе «Культисты»
  на листе Древнего»); `apply_cultist_panel(monster, game)` подменяет
  стойкость/ужас/ущерб из `panels.cultists` — в
  `mythos._make_monster`, `op=spawn_monster`, `op=ambush`.
  `_parse_cultist_check`: «[Навык] ±N» + значение; «—» → нет проверки;
  «*» (Сизигия/Ньярлатхотеп) → None (динамические, разметка позже). У
  Азатота на обороте просто «Мир уничтожен!».
- **Жетоны Древних**: `ElderTokensState` в `GameState.elder_tokens`
  (`omen` — индекс деления круга знамений 0..3, `doom` — значение шкалы
  безысходности, `locations`, `investigators` — «ваши жетоны Древних»,
  `sheet_sanity` — жетоны рассудка на листе); функции `add_elder_tokens`
  / `remove_elder_tokens` / `count_elder_tokens` / `modify_sheet_tokens`
  / `count_sheet_tokens` (`symbol="синий"` кладёт на оба синих деления).
- **Триггеры листа** (`triggers.py`: `on_omen`, `on_doom`,
  `on_awakening`; `effect_hooks.apply_ancient_trigger` /
  `apply_ancient_start`):
  - `on_start` — сетап (`services.start_game` → `apply_ancient_start`,
    `player_id` — ведущий сыщик);
  - `on_omen` — `mythos.advance_omen` (`$ctx.omen_index`, `omen_symbol`,
    `omen_elder_tokens`, `doom`; `OmenResult.doom` — после триггера);
  - `on_doom` — `mythos.modify_doom` (`$ctx.doom`, `doom_delta`,
    `doom_elder_tokens`, `awakened`);
  - `on_awakening` — при пробуждении (`$ctx.awakened`);
  - `on_reckoning` — Расплата (был).
- **Сизигия**: `defeat_on_zero_doom` (фраза «Если безысходность
  снижается до 0, сыщики проиграли») → `modify_doom` при нуле ставит
  `state.outcome="defeat"` и не переворачивает лист (пробуждение по 2
  тайнам / 3 жетонам — условие в разметке).
- **DSL**: операции `place_elder_token`, `discard_elder_token`,
  `modify_sheet_tokens` (+ логи `PlaceElderTokenLog`,
  `DiscardElderTokenLog`, `ModifySheetTokensLog`), условия
  `elder_tokens_at_least`, `sheet_tokens_at_least`; `ModifyDoomStep.
  amount` стал `Ref` (динамическое `$ctx.omen_elder_tokens`);
  `ctx_equals` сравнивает числа и со строками; поля `EffectContext`:
  `omen_index/omen_symbol/omen_elder_tokens`/`doom/doom_delta/
  doom_elder_tokens/awakened`.
- **Тесты** (`test_ancients.py`, 34): модель листа, культисты (панель,
  `_make_monster`, `spawn_monster`), жетоны Древних (add/remove/count,
  лист), DSL (валидация/операции/условия/`if`/динамический doom),
  триггеры `on_omen`/`on_doom`/`on_awakening`/`on_start`, Сизигия.
- Доки: `docs/phases.md` (раздел «Лист Древнего»), `docs/effects.md`
  (триггеры, ctx, операции/условия), `docs/backlog.md` (п. 2 каркаса).

### Сессия 15.12.2026 (продолжение-6) — слухи и процессы (активные карты Мифа)

Блок 3 каркаса («Слухи и Процессы» + жетоны Древних на слухах).
**777 тестов OK** (+23: `tests/test_ongoing.py`), `manage.py check` чист,
`mark_effects --validate` 117/0.

- **`engine/ongoing.py`** (новый): `RUMOR_KIND`/`PROCESS_KIND`,
  `parse_rumor_location` (локация слуха из текста «В качестве контакта
  сыщик в …»: «локация N» → `space-N`; названия — по корням имён
  локаций карты мира: Тунгуска/Аркхэм/Сердце Африки/…; динамические
  «локация с вратами»/«экспедиционная» → пусто), `register_ongoing`
  (слух → `rumors` с локацией, процесс → `processes`, затем `on_enter`),
  `discard_ongoing` (по card_id/имени, kind rumor/process/any),
  `count_ongoing`, `find_ongoing`, `ongoing_entries`; жетоны на карте
  `add_card_tokens`/`remove_card_tokens`/`count_card_tokens`.
- **Модели** (`state_models.py`): `CardTokens` (`clue`/`elder`/`health`/
  `sanity`), `OngoingCard.tokens: CardTokens`. Активных карт может быть
  **несколько одновременно** (`rumors`/`processes` — списки).
- **Триггеры** (`triggers.py`): `on_enter` (вход активной карты в игру),
  `on_gate_open` (открытие врат). `effect_hooks.apply_ongoing_trigger
  (game, trigger, ctx=None, card_id=None)` — обходит все активные карты,
  каждой свой ctx `ongoing_card_id`/`source_card_id`
  (`EffectContext.ongoing_card_id`). Подключено: `on_enter` (в
  `register_ongoing`), `on_rest` (`actions.do_rest`), `on_acquire`
  (`actions.do_acquire`), `on_gate_open` (`mythos.open_gate`), `on_defeat`
  (`combat._apply_defeat_effects`; применяется всегда, даже если у
  монстра нет своего on_defeat), `on_reckoning` (был).
- **`mythos._register_ongoing`** делегирует в `ongoing.register_ongoing`
  (`rng` передаётся). `resolve_mythos` по-прежнему применяет `on_mythos`
  (для Событий), затем регистрирует слух/процесс.
- **Жетоны Древних на слухах**: `ancients.add_elder_tokens`/
  `remove_elder_tokens`/`count_elder_tokens` — `place="ongoing"` +
  `card_id` (в DSL `place_elder_token`/`discard_elder_token`/
  `elder_tokens_at_least` тоже); без `card_id` в count — сумма по всем
  активным картам («на всех картах слухов»).
- **DSL**: операции `discard_ongoing` (`card_id?`/`name?`/`kind?`),
  `place_card_token`/`discard_card_token` (`kind`: clue/elder/health/
  sanity, `count?`, `all?`, `card_id?` по умолчанию `$ctx.ongoing_card_id`);
  условия `ongoing_at_least` (`kind`: rumor/process/any) и
  `card_tokens_at_least` (с `card_id` — конкретная карта, без — сумма по
  всем активным картам); логи `DiscardOngoingLog`, `PlaceCardTokenLog`,
  `DiscardCardTokenLog` (в `PlaceElderTokenLog`/`DiscardElderTokenLog`
  добавлено `card_id`).
- **Данные**: 69 активных карт (47 слухов + 22 процесса); фразы
  триггеров — вход в игру, отдых, приобретение активов, открытие врат,
  победа над монстром; «фаз» в текстах нет. Парсер локаций проверен на
  всех 69 (space-8/17/…, tunguska, shanghai, heart-of-africa, london,
  istanbul, pyramids, himalayas, antarctica, arkham, san-francisco).
  Осталось: разметка 69 карт, пассивные правила («Сыщики не могут
  отдыхать» 3024, «Врата не могут быть закрыты» 3040, «не могут
  разыгрывать экспедиционные контакты» 3043), «Когда должна повыситься
  безысходность…» (3192), прерывание поискового контакта засадой (3100),
  динамические локации слухов (3101/3080).
- Доки: `docs/phases.md` (раздел «Слухи и Процессы»), `docs/effects.md`
  (триггеры, ctx, операции/условия), `docs/backlog.md` (п. 3 каркаса).

### Сессия 15.12.2026 (продолжение-7) — прелюдии, приключения, личные истории, бедствия

Блок 4 каркаса. **809 тестов OK** (+32: `test_preludes/adventures/
personal/disasters`), `manage.py check` чист, `mark_effects --validate`
117/0.

- **Парсер** (`parse_cards.py`): новые блоки `tc--prelude`,
  `tc--adventure` (`deck`/`stage`/`.cols p`), `tc--dossier` (личные
  истории: `investigator`, `role`, `task`, `outcomes` со ссылками
  `a.oc.good`/`a.oc.bad`; награда/последствие — стороны 0/1),
  `tc--disaster` (`flash`), общий хелпер `_parse_flavor_and_text`;
  `NON_CONTACT_TC` — все не-контактные `.tc` исключены из `_parse_tc`.
  Перепарсены и импортированы **231 карта** (preludes 41, adventures 56,
  personal 118, disasters 16).
- **Прелюдии** (`engine/preludes.py`): `Game.prelude` (FK, миграция
  `0004_game_prelude`), лобби `prelude_id` (`services.update_settings`,
  `UpdateSettingsIn`, `GameOut.prelude`); `apply_prelude` ставит
  `state.prelude` (`CardRef`) и применяет `on_start` (сетап, player_id —
  ведущий); `apply_configured_prelude` — в `services.start_game`;
  `apply_prelude_trigger` — в `mythos.advance_omen`/`modify_doom`
  (`on_omen`/`on_doom`/`on_awakening`) и `apply_reckoning` (`on_reckoning`).
- **Приключения** (`engine/adventures.py`): `GameState.adventures:
  list[AdventureState]` — **несколько одновременно**; `AdventureState`
  (card_id/name/series/stage/location_id/tokens). `card_series_stage`
  («Сны об Ином мире — I», «Антарктика II»), этапы I–IV;
  `start_adventure` (случайная карта серии/этапа + `on_enter`),
  `complete_adventure` (следующий этап или убрать), `set_adventure_location`,
  `find_adventure`, `adventure_at_location`. `effect_hooks.
  apply_adventure_trigger` (по всем/по card_id, `$ctx.adventure_card_id`);
  «Особый контакт» (source="adventure") в локации жетона.
- **Личные истории** (`engine/personal.py`): `PersonalStoryState` у
  `InvestigatorState.personal_story` (card_id/name/investigator_name/
  outcome_card_id/outcome_name/outcome_kind/tokens). `task_info`,
  `find_task_card` (по `sides[0].investigator`, только включённые
  дополнения: journey/mon), `assign_all_personal_stories` (в
  `services.start_game`), `resolve_personal_story` (`reward`/
  `consequence`), жетоны `add/remove/count_personal_tokens`.
- **Бедствия и разрушенные города** (`engine/disasters.py`):
  `GameState.disaster_deck` (16 карт cir; собирается в
  `build_initial_state`), `destroyed_cities`; `play_disaster` (эффект
  `on_disaster`, карта в сброс), `destroy_city` (только `type="city"`),
  `EncounterDeck.DESTROYED` («Контакт в разрушенном городе») вместо
  базовых контактов; разрушенный город не считается городом
  (`actions._is_city`).
- **DSL** (`effects.py`, `effect_models.py`, `log_models.py`): операции
  `play_disaster`, `destroy_city`, `start_adventure`,
  `complete_adventure`, `set_adventure_location`, `resolve_personal_story`
  (+ логи), условия `city_destroyed`, `adventure_active`,
  `personal_story_resolved`; `scope="personal"` у `place_card_token`/
  `discard_card_token`/`card_tokens_at_least`; `EffectContext.
  adventure_card_id`; триггер `on_disaster`. (Поле названо `scope`, а не
  `target`: `target` у условий уже занят целью self/other/active.)
- Доки: `docs/data.md` (форматы новых карт), `docs/effects.md` (триггеры,
  ctx, операции/условия, абзац о механиках), `docs/phases.md` (раздел
  «Прелюдии, приключения, личные истории, бедствия»), `docs/backlog.md`
  (п. 4 каркаса).

### Сессия 15.12.2026 (продолжение-8) — бой и монстры

Блок 5 каркаса. **831 тест OK** (+22: `test_combat_traits.py`),
`manage.py check` чист, `mark_effects --validate` 120/0.

- **Устойчивость монстров**: `state.monster_resistances(card)` читает
  текст оборота (`sides[*].text`): «Физическое/Магическое сопротивление»
  или «Физическая/Магическая устойчивость» → `(physical, magical)`;
  `apply_monster_resistances(monster, card)` в `mythos._make_monster`,
  `op=spawn_monster`, `op=ambush`; поля `Monster.physical_resistance` /
  `magical_resistance`. По правилам устойчивость не режет урон, а
  ограничивает бонусы в бою.
- **Бонусы имущества в бою**: `effect_hooks.inventory_combat_bonus(game,
  player_id, skill, monster_token_id=...)` — читает `bonus_dice`
  (`scope` any/combat, `skill`, `if`) из стороны/extra с триггером
  `on_combat` карт инвентаря; применяется ТОЛЬКО один, наибольший бонус
  (FAQ arkham.town: бонусы оружия не складываются; перебросы и не-бонусные
  эффекты работают как обычно); фильтр устойчивости: `magical_resistance`
  — нельзя заклинания (`inventory.spells`) и волшебное имущество
  (`traits.magical`), `physical_resistance` — только они.
  `checks.perform_check(..., monster_token_id=...)` добавляет бонус к
  броску; `combat.py` передаёт `monster_token_id` во всех проверках
  (включая продолжение боя после реакции).
- **Панель «Культисты»**: `effect_hooks.apply_monster_trigger` для монстра
  «Культист» берёт эффект карты Древнего (`game.ancient`, сторона 0)
  вместо карты «Культист» (она одна на всех Древних) — разметка
  способностей культистов (`on_horror_*`/`on_damage_*`/`on_defeat`…)
  кладётся в эффект листа Древнего.
- **Механики 3602/3610/3621**: `choose_monster.any_location` («сбросьте
  монстра из любой локации», 3610); `choose_location.max_distance` (BFS
  по графу путей, Бьякхи 3602); `forbid_encounter` → `InvestigatorState.
  encounters_locked` (Гуг 3621, Бьякхи): `encounters.available_encounters`
  возвращает [], сброс при входе в фазу контактов (`phases.advance_phase`)
  и в новом раунде (`_reset_round_flags`). Размечены `3610`, `3602`,
  `3621` в `data/effects/core.json` (было 58 → 61 карта).
- **Тесты** (`test_combat_traits.py`, 22): парсинг устойчивости,
  `_make_monster`/`spawn_monster`, бонусы имущества (максимальный, скилл,
  устойчивость, заклинания, `if`, бой с `dice_count`), панель культиста
  vs своя карта монстра, `choose_monster.any_location` (один/несколько/
  skipped), `choose_location.max_distance` (1/2/0), `forbid_encounter`
  + сброс в фазах.
- Доки: `docs/effects.md` (триггер `on_combat`, операции
  `choose_location`/`choose_monster`/`forbid_encounter`, абзац о бое и
  устойчивости), `docs/phases.md` (раздел «Бой: устойчивость монстров и
  бонусы имущества»), `docs/backlog.md` (п. 5 каркаса).

**Следующий шаг:** блок 6 каркаса — **операции DSL под разметку**
(динамические количества «сколько слухов/врат/травм…», знамение против
часовой стрелки, «дважды расплата», «сбросьте все врата с символом X»,
«сбросьте всё имущество побеждённых», «монстры в локацию экспедиции»,
«прекратить слух», «уберите билеты/контакты в коробку», реакции на
повышение безысходности и т.п. — см. backlog «Тексты карт Мифа»); затем
блок 7 (мелочи: enum'ы LocationType/Phase, переворот жетонов врат,
«посмотреть N верхних жетонов»). После каркаса — разметка контента.

### Сессия 15.12.2026 (продолжение-9) — блок 6 каркаса, часть 1: операции DSL

Блок 6 (операции DSL под разметку), часть 1. **850 тестов OK** (+19:
`test_effects.py`), `manage.py check` чист, `mark_effects --validate`
120/0. Коммиты: `cda3533` (код + доки), `c0778f6` (хеш в HANDOFF).

- **Динамические количества**:
  - `count` (op) — считает объекты и кладёт число в `ctx.<store_as>`
    (`CountStep`: `what` — `gates`/`monsters`/`clues`/`rumors`/`processes`/
    `ongoing`/`investigators`/`defeated`/`delayed`/`elder_tokens`/
    `card_tokens`/`conditions`/`tickets`/`clues_inventory`/
    `destroyed_cities`/`adventures`; фильтры `location`/`symbol`/`kind`/
    `card_id`/`name`/`subtype`/`place`/`division`/`doom_value`/`target`;
    `symbol` для врат: `"omen"` — текущий знак или конкретный знак);
    лог `CountLog`;
  - числовые поля `restore`/`lose` (`health`/`sanity`), `gain`/`spend`
    (`clues`/`focus`/`resources`), `gain_ticket.count`,
    `modify_skill.amount`, `improve_skill.amount` и др. типизированы
    `int | Ref` — принимают ссылки `$ctx.count`;
  - `Ref = int | Annotated[str, Field(pattern=r"^\$")]` — строка-ссылка
    обязана начинаться с `$` (произвольный текст «много» — ошибка
    валидации); это вернуло зелёными старые тесты валидации
    (`test_field_type_error`, `test_apply_effect_rejects_invalid_step`).
- **`advance_omen`** (`AdvanceOmenStep`: `steps`, может быть ссылкой и
  отрицательным) — `mythos.advance_omen`; `mythos.normalize_symbol`
  (`green`/`blue`/`red`/«зеленый», `omen`, `any`) + `AdvanceOmenLog`.
- **`reckoning`** (`times?`, ссылка допустима) — `effect_hooks.
  apply_reckoning`, записи собираются в `ReckoningLog.log`.
- **`discard_gates`** (`symbol?`) — врата с поля в сброс врат
  (`tokens.return_gate_token`), `DiscardGatesLog`.
- **`discard_defeated`** (`remove?`) — имущество побеждённых сыщиков:
  карты возвращаются `state.return_card_to_deck`, жетоны (билеты/улики/
  собранность/ресурсы) обнуляются (`_INVENTORY_BUCKETS`); `remove: true`
  — удалить самих побеждённых из `state.investigators`.
- **`discard_tickets`** (`transport?`, `target?`=`all`) — билеты в коробку.
- **`remove_encounter_cards`** (`deck?`=`expedition`, `location?`,
  `shuffle?`) — изъять карты локации из колоды контактов (и из сброса),
  затем перемешать; `_card_matches_location` сравнивает имя карты
  («Лондон #1») и заголовок стороны («Лондон») с именем/id локации.
- **Спец-локации** `expedition`/`ruins`/`gate`/`gate:<знак>` — через
  `_board_location` работают в `place_clue`, `spawn_monster`, `count`,
  `nearest_location` и др.
- **Тесты** (+19 в `test_effects.py`): `CountDynamicTests` (count gates /
  `symbol: "omen"` / монстры в экспедиции / улики в руинах / `place_clue`
  в экспедиции / defeated / tickets по транспорту), `AdvanceOmenStepTests`
  (в т.ч. отрицательный шаг), `ReckoningStepTests`, `DiscardGatesTests`,
  `DiscardDefeatedTests`, `DiscardTicketsTests`,
  `RemoveEncounterCardsTests`.
- Доки: `docs/effects.md` (описания операций, абзац «Динамические
  количества»), `docs/backlog.md` (п. 6 каркаса, «Тексты карт Мифа»),
  `docs/HANDOFF.md` (статус, следующий шаг).

**Следующий шаг:** остаток блока 6 — реакции на повышение безысходности
(3192), пассивные правила активных карт (3024/3040/3043/3100), связки
Ми-го и Сизигии; затем блок 7 (мелочи) и разметка контента.

### Сессия 15.12.2026 (продолжение-10) — Блок 6 (часть 2): пассивные правила, засада, Ми-го/Сизигия

- **`replace_doom_increase`** (3192 «Земля содрогнётся», шаг-маркер +
  `steps`): `_op_modify_doom` при `amount > 0` ищет активный маркер через
  `effect_hooks.ongoing_passive_steps(game, "replace_doom_increase")` и
  выполняет вложенные `steps` с `ongoing_card_id` вместо сдвига doom;
  `ModifyDoomLog.replaced=True`, вложенный лог — в `.log`.
- **`forbid_rest`** (3024) — `actions.do_rest` бросает `ActionError`;
  **`forbid_close_gate`** (3040) — `_op_close_gate` возвращает
  `CloseGateLog(forbidden=True)`; **`forbid_expedition`** (3043) —
  `encounters.available_encounters` пропускает экспедиционный контакт;
  **`search_ambush`** (3100) — `resolve_encounter` вместо поисковой карты
  запускает засаду (`AmbushStep`, `EncounterResult.ambushed=True`,
  `card=None`), после победы `ResolveEncounterStep(ignore_ambush=True)`
  разыгрывает поисковый контакт как обычно.
- **`awaken_ancient`** — `mythos.awaken` (идемпотентно, `AwakenAncientLog`);
  `effect_hooks.apply_mythos_end` (триггер `on_mythos_end` листа Древнего
  и прелюдии) вызывается из `phases.advance_phase`.
- **Ми-го (108)**: `EffectSide.adventure_instead_of_mystery`
  (`AdventureInsteadRule`: `series`, `stage`, `after_solved`);
  `mysteries.adventure_instead_rule` + `_advance_adventure` — после
  `after_solved` разгаданных тайн `advance_mystery` открывает/двигает
  приключение (`AdvanceMysteryLog.adventure_*`).
- **Тесты** (+18, новый `tests/test_passive_rules.py`): замена doom,
  запреты отдыха/закрытия врат/экспедиции, засада вместо поиска,
  `awaken_ancient`, `apply_mythos_end`, правило Ми-го. Всего 868 OK.
- Доки: `docs/effects.md` (`trigger: passive` активных карт Мифа,
  `on_mythos_end`, новые операции), `docs/backlog.md` (блок 6 закрыт),
  `docs/HANDOFF.md`.

**Следующий шаг:** блок 7 (мелочи), затем разметка контента.


### Сессия 15.12.2026 (продолжение-11) — Блок 7 (мелочи): enum'ы, порталы Мира грёз, look_gate_tokens, «*»-статы культистов

- **Slice A — `LocationType`/`Phase` (str-enum)** в `state_models.py`
  (`LocationType`: city/wild/sea; `Phase`: action/encounter/mythos).
  Типизированы: `LocationTypeCondition.value`, `ForEachInvestigatorStep.
  location_type`, `ChoosePlayerStep.location_type` (`effect_models.py`),
  `TurnState.phase` (`Phase | Literal[""]`, `use_enum_values=True`),
  `WorldLocation.type` (`LocationType | Literal[""]`). В JSON остаются
  прежние строки; константы `PHASE_*` в `phases.py`; сравнения в
  `actions.py`/`disasters.py` переведены на enum.
- **Slice B — переворот жетонов врат и порталы Мира грёз**.
  `GateToken.face_up` (`exclude_if` — в JSON только при True);
  `DreamPortal(location_id, dreamlands_location_id)` и `GameState.
  portals`; `tokens.reveal_gate_tokens` / `shuffle_gate_stack` /
  `rearrange_gate_tokens`; новый `engine/portals.py`: `spawn_portal`,
  `setup_portals`, `portal_edges`, `neighbors`, `path_type`,
  `portal_target`, `has_portal`, `is_dreamlands_location`. Порталы
  учитываются в `mythos.open_gate` (врата с локации портала — в Мире
  грёз), `state.build_initial_state`, `actions.do_move`/
  `do_local_move`, `effects.nearest_location`/`choose_location`/
  `in_neighbor_location`. Публичный state (`services._public_deck`)
  отдаёт перевёрнутые жетоны ключом `revealed`.
- **Slice C — «посмотреть N верхних жетонов» кроме Акачи**:
  `_op_look_gate_tokens` (`LookGateTokensStep`: `count` по умолчанию 3,
  `prompt`, `steps`; `LookGateTokensLog`: `tokens`, `pending`,
  `pending_id`, `skipped`, `log`). Создаёт `PendingOption` на каждый
  просмотренный жетон (`kind="gate_tokens"`), ответ `/reaction`:
  `choice={"gate_tokens_top": [...], "gate_tokens_bottom": [...]}`
  (индексы среди верхних жетонов; только один список может быть неполным —
  остальные возвращаются наверх в исходном порядке; валидация через
  `tokens.rearrange_gate_tokens`). `reactions.build_gate_tokens_pending`
  + `_resolve_gate_tokens`; отложенные `steps` видят
  `$choice.gate_tokens_top`/`gate_tokens_bottom` (id локаций).
  Акачи по-прежнему использует свой `choose_gate_token`.
- **Slice D — динамические «*»-статы культистов** (`ancients.py`):
  `_parse_cultist_skill`, `_cultist_panel_text`, `red_omen_elder_tokens`,
  `investigator_elder_tokens`, `syzygy_bonus`, `horror_from_own_elder_
  tokens`, `_dynamic_cultist_amount`, `_cultist_check_at`, `cultist_checks
  (game, player_id=None)`, `cultist_toughness` (раскрывает `*`),
  `apply_cultist_panel(monster, game, *, player_id=None)`. Сизигия:
  ужас и стойкость = жетоны Древних на красном делении круга знамений
  + 1. Ньярлатхотеп: ужас = «ваши жетоны Древних» сражающегося сыщика
  (нужен `player_id`; без него ужас не меняется). `combat.fight_monster`
  пересчитывает панель культиста перед проверкой ужаса.
- **DSL-операция `reveal_gate_tokens`** (`RevealGateTokensStep`: `count`
  по умолчанию 1, `shuffle` по умолчанию False; `RevealGateTokensLog`:
  `tokens`, `shuffled`, `skipped`) — переворот верхних жетонов врат лицом
  вверх (`tokens.reveal_gate_tokens`); `shuffle=true` — сначала
  `tokens.shuffle_gate_stack` (все жетоны снова лицом вниз), как 3158.
  Закрывает разметку карт Мира грёз про «перевёрнутый верхний жетон врат»
  (3158, 3161, 4528, 4535, 955, 717–720, 335, 4122).
- **Тесты**: новый `tests/test_portals.py` (24: `GateRevealTests`,
  `PortalTests`, `LookGateTokensTests`, `RevealGateTokensOpTests`),
  `DynamicCultistStatsTests` и `CultistCombatDynamicTests` в
  `test_ancients.py`, обновлён `test_public_state.py` (`revealed`). Всего
  **897 OK**, `manage.py check` чистый, `mark_effects --validate` ок.
- Доки: `docs/effects.md` (`look_gate_tokens`, `reveal_gate_tokens`,
  `pending kind="gate_tokens"`),
  `docs/backlog.md` (блок 7 закрыт, порталы/`look_gate_tokens`/«*»-статы),
  `docs/HANDOFF.md`.

**Следующий шаг:** разметка контента (см. HANDOFF, «Следующий шаг»).

### Сессия 15.12.2026 (продолжение-12) — Закрытие бэклога: bucket'ы инвентаря, актуализация статусов

- **Централизация bucket'ов инвентаря** (последний кодовый хвост блока 7):
  в `state_models.py` рядом с `ITEM_CLASSES` добавлены единые константы:
  `ITEM_BUCKETS` (`asset→assets`, `unique→uniques`, `spell→spells`,
  `artifact→artifacts`, `condition→conditions`), `INVENTORY_BUCKETS`
  (кортеж значений, порядок сохраняется) и `INVENTORY_ALL_BUCKETS`
  (карты + жетоны: `tickets`, `clues`, `focus`, `resources`).
  Убраны дубли: `effects._item_bucket` (теперь читает `ITEM_BUCKETS`,
  ошибка — по-прежнему `EffectError`), `effects._INVENTORY_BUCKETS`,
  `effect_hooks.INVENTORY_BUCKETS`, `reactions.INVENTORY_BUCKETS`,
  `state.INVENTORY_CARD_BUCKETS` (алиас на `INVENTORY_BUCKETS`),
  литеральные кортежи в `actions.py` (снятие карты, `_find_inventory_item`,
  обмен — `ITEM_BUCKETS[itype]`) и `effects.py` (переворот своей карты).
- **Тесты:** `InventoryBucketTests` в `test_state_models.py` (3: ключи
  `ITEM_BUCKETS` = `ItemType` = `ITEM_CLASSES`; все корзины — поля
  `Inventory`; `_item_bucket` маппит и кидает `EffectError`). Всего
  **900 OK** (было 897), `manage.py check` чистый, `mark_effects
  --validate` ок.
- **Актуализация `docs/backlog.md`** (закрыты устаревшие статусы):
  - «Каркас, п.7 Мелочи» — блок 7 закрыт полностью (bucket'ы);
  - «Рефакторинг строк → Enum» — ВЫПОЛНЕНО (`LocationType`/`Phase` — блок 7,
    bucket'ы — эта сессия);
  - «Связи локаций» — ВЫПОЛНЕНО (`data/paths.json` 80 рёбер,
    `engine/paths.py`, `portals.py` поверх графа);
  - «Тексты карт Мифа» — убран устаревший блокер про слухи/процессы
    (`ongoing.register_ongoing` + `apply_ongoing_trigger` +
    `ongoing_passive_steps` + `on_mythos_end` уже смоделированы);
  - «Боевые способности монстров» / «Пассивные свойства» — механики
    ВЫПОЛНЕНЫ, осталась разметка по мере контента.

**Следующий шаг:** разметка контента (Мир грёз: 328, 955, 3158, 3161,
4528, 4535).

### Сессия 15.12.2026 (продолжение-13) — Разметка Мира грёз (dl), часть 1

- **Разметка** (`backend/data/effects/dl.json` — новый файл; стиль
  `core.json`: UTF-8, `indent=2`, `sort_keys=True`):
  - **328 «Предсказание будущего»** — актив-услуга: `on_acquire` →
    `look_gate_tokens` (`count=3`) + `discard_self`; prompt — «посмотреть
    3 верхних жетона врат, любое число под низ, остальные вернуть наверх».
    `discard_self` после `look_gate_tokens` срабатывает сразу (верхний
    уровень цепочки не откладывается, `CONTINUATION_KINDS = ("item",)`):
    услуга сбрасывается, pending остаётся игроку.
  - **3158 «Предвестие катастрофы»** — карта Мифа: `on_mythos` →
    `reveal_gate_tokens` (`count=1`, `shuffle=True` — перемешать стопку
    жетонов и перевернуть верхний).
  - **3161 «Миг просветления»** — карта Мифа: `on_mythos` →
    `reveal_gate_tokens` (`count=3`).
- **Тесты:** `DreamlandsMarkupTests` (`test_portals.py`, 4): валидация
  разметки всех трёх; 328 — в логе есть `look_gate_tokens` и
  `discard_self`, pending `kind="gate_tokens"` с 3 вариантами; 3161 —
  перевёрнуты 3 верхних жетона; 3158 — стопка перемешана (все жетоны на
  месте), лицом вверх ровно верхний. Всего **904 OK** (было 900),
  `manage.py check` чистый, `mark_effects --validate` ок (dl.json: 3 карт).
- **Отложено до механик** (записано в `docs/backlog.md`, раздел «Разметка
  Мира грёз (dl): отложено до механик»):
  - 4528 «Кодекс мифов» — нужен выбор ветки эффектов (`choose_effect`) и
    выбор/сброс одних врат с символом (`choose_gate` / `discard_gates` по
    локации);
  - 4535 «Рэндольф Картер» — нужны бонусы имущества к не-боевым проверкам
    (`inventory_combat_bonus`/`item_bonus` работают только в бою) и
    активная способность имущества раз в раунд в фазу Действий;
  - 955 «Видения» — нужны бесплатный переброс кубика при проверке Знания и
    «посмотреть оборот взятой карты» другого сыщика (аналог
    `clue_on_other_condition` Жаклин без улики);
  - техдолг: `reactions._resolve_gate_tokens` восстанавливает
    `EffectContext` без `source_card_id` → `flip_self` в отложенных шагах
    `look_gate_tokens` не находит карту (`FlipSelfLog(flipped=False)`).

**Следующий шаг:** механики из backlog под 4528/4535/955 или другой блок
разметки (карты Мифа 217 / листы Древнего 17); см. `docs/HANDOFF.md`.

### Сессия 16.12.2026 (продолжение-14) — Строгий optional перебросов + механики и разметка Мира грёз (4528/4535/955)

**Главное решение (по требованию пользователя):** ЛЮБОЕ «можете
перебросить» (способности карт и улики) — вопрос игроку ПОСЛЕ броска,
отказ возможен (намеренный провал — валидная тактика). «Можете бросить
1 доп. кубик» и прочие решения о КОЛИЧЕСТВЕ кубиков остались до броска
(pre-flight опции). Несколько источников перебросов спрашиваются по
очереди после каждого переброса; цена показывается в том же вопросе и
списывается при согласии.

**Архитектура «паузы проверки» (`pending kind="check_reroll"`):**
- `state_models`: `CheckOffer` (id, label, description, kind card/clue,
  card_id, amount, mode one/any/match, cost, discard_self, once_per_round),
  `PendingCheck` (player_id, skill, dice, dice_count, success_min,
  dice_per_clue, rerolls_used, clues_spent, reroll_log, offers, used,
  combat, use_options), `PendingChoice.check`; `PendingChoice.kind` +
  `"check_reroll"`; новые `resume`-модели `CheckActionResume` (action,
  payload, use_options) и `CheckCombatResume` (stage, token_id, amount,
  use_options, from_damage_phase) в `PendingResume`.
- `dice.py`: примитивы `roll_dice`, `count_successes`, `has_miss`,
  `worst_miss_index`, `reroll_worst`, `reroll_all`, `reroll_matching`,
  `matching_miss_indices`; `roll_check` остался авто-помощником
  (перебросы сразу; для тестов/утилит), `reroll_any`/`reroll_match` из
  него убраны.
- `checks.py`: `perform_check(..., resume=None, preset=None, location=...,
  source_card_id/ongoing_card_id/adventure_card_id)` — бросок кубиков
  (навык + бонусы пассивок + бонусы имущества + modifier), затем при
  промахе и наличии опций (`build_offers`: `inventory_reroll_entries` +
  опция `clue`) — pending. `apply_offer` (цена/улика/discard_self,
  `once_per_round` → `passive_uses`, переброс по mode), `finalize_check`,
  `CheckOutcome(check=None, inv, pending=...)`. `clue_rerolls` из движка и
  API удалён (в т.ч. из `EffectContext`, `CombatResume`, `PendingIntent`,
  `FightIn`, `EncounterIn`, payload действий); `dice.roll_check` не
  используется `perform_check`.
- `reactions`: `build_check_reroll_pending` (replace_id для боевого
  pending), `_resolve_check_reroll` (apply + `choice={"option": id}`;
  отказ — финализация; новый вопрос, пока есть промах и опции;
  эффектные шаги — `pending.steps` с `ctx.successes`), `ReactionResolveResult.check`.
- `effects`: паузы (`PAUSING_KINDS = ("check_reroll",)`),
  `_stop_for_pending` (остаток цепочки в `pending.steps`), `_op_check` /
  `_op_check_by_successes` откладывают ветвление как `check_by_successes`
  (`use_ctx_successes`), `CheckLog/CheckBySuccessesLog.pending/pending_id`.
- `actions`: `do_rest`/`do_acquire` → `preset_check` + `CheckActionResume`
  (RestResult/AcquireResult.pending); `perform_action(..., preset_check,
  skip_register)`; `_dispatch_action` пробрасывает `preset_check`.
- `combat`: `_fight_stage` (стадии horror/damage, `preset_check`),
  `resume_after_check`; `_continue_damage_phase` — пауза кладётся в
  `result.pending_reaction`; `_apply_monster_outcome` ловит и `check_reroll`.
- `services`: `resolve_reaction` → `_resume_action_check` (действие
  перезапускается с `preset_check`, `skip_register=True`) и
  `_resume_combat_check` (бой продолжается + aftermath/adopt).

**Новые механики/операции DSL:**
- `choose_effect` (`ChooseEffectStep`/`EffectVariant`, pending
  `choose_effect`, ответ `choice={"variant": N}`; один вариант — сразу);
- `choose_gate` (`ChooseGateStep`, pending `gate`, фильтр `symbol`
  включая `$ctx.revealed_gate_symbol`, ответ `choice={"location": ...}`);
- `discard_gates.location`; `look_gate_tokens.allow_single`;
  `reveal_gate_tokens` → `ctx.revealed_gate_symbol`;
- `reroll_dice` (`RerollDiceStep`: amount int/any/match, skill, scope,
  once_per_round, cost, discard_self; лог `RerollDiceLog`); опции читает
  `effect_hooks.inventory_reroll_entries` (on_check, в бою on_combat);
- `reveal_other_condition` (пассивка 955): `notify_condition_gained`
  теперь возвращает тройку (clue/debt/reveal) и ставит optional с
  `source_card_id`; лог `RevealOtherConditionLog`, `GainConditionLog.
  reveal_offers`;
- `inventory_check_bonus` (бонусы имущества вне боя СУММИРУЮТСЯ,
  `once_per_round` через pre-flight опцию `bonus_dice`);
  `inventory_passive_ops`/`inventory_passive_steps`;
- `trigger="on_activate"` (`triggers.py`), `actions.do_activate` /
  `ActivateResult`, `services.activate_card`, `POST /games/{code}/activate`,
  `GameState.activated_cards` (сброс в `phases._reset_round_flags`);
- техдолг `source_card_id` закрыт: `effects._deferred_ids(ctx)` пишется во
  все отложенные pending (optional, item, gate_token(s), location,
  monster, player), `_resolve_*` восстанавливают id в контекст.

**Разметка `data/effects/dl.json`:** 4528 «Кодекс мифов» (front: check
Воля → flip_self apply_back; back: choose_effect с двумя вариантами —
reveal_gate_tokens 2 + look_gate_tokens 2 / reveal_gate_tokens 1 +
choose_gate($ctx.revealed_gate_symbol) + discard_self), 4535 «Рэндольф
Картер» (on_check + on_combat bonus_dice Знания/Воля +2; on_activate:
reveal_gate_tokens 1 + optional → look_gate_tokens 1 allow_single),
955 «Видения» (on_check reroll_dice Знания 1; passive
reveal_other_condition; back: look_gate_tokens 2 + flip_self).
`mark_effects --validate`: 126 карт, ошибок 0.

**Тесты:** новые `tests/test_dreamlands_mechanics.py` (29 шт.:
choose_effect/choose_gate/бонусы имущества/reroll_dice (строгий optional,
any/match, discard_self, once_per_round)/activate (4535 markup, сервис,
сброс раунда)/reveal_other_condition/валидность dl.json).
`tests/test_clue_rerolls.py` переписан под интерактивный flow (27 шт.).
Хелперы `tests/test_helpers.py`: `decline_check_reroll`, `finish_action`,
`finish_perform_action`, `finish_combat`. Адаптированы тесты, где улики в
инвентаре давали паузу (actions/options/effects/reactions/бои).
Всего **932 OK** (было 904), `manage.py check` чистый.

**Следующий шаг:** разметка контента (остальные карты Мира грёз, карты
Мифа 217, листы Древнего 17); см. `docs/HANDOFF.md`.

### Сессия 16.12.2026 (продолжение-15) — Переброс за собранность; «Долг» по коду состояния

**Вопросы пользователя после блока «строгий optional + Мир грёз».**

1. **Переброс за жетоны собранности (Focus).** Не был учтён — исправлено.
   Правило (arkham.town/eh/rules, «Собранность»): «Сыщик может потратить
   один жетон собранности, чтобы перебросить один кубик в ходе проверки.
   На переброс кубиков можно тратить любое число жетонов собранности. У
   сыщика не может быть более двух жетонов собранности одновременно».
   - `checks._focus_offer` + `CheckOffer.kind="focus"` (id `focus`, label
     «Потратить собранность: перебросить 1 кубик», description «1 жетон
     собранности»); `build_offers` добавляет опцию после `clue`, пока
     жетоны есть (в `used` не пишется — тратить можно любое число).
   - `_offer_affordable`: `focus_count() > 0`; `apply_offer`: `spend_focus(1)`
     + переброс 1 худшего промаха (`reroll_worst`), `save_investigator`.
   - `state_models.MAX_FOCUS = 2`, `Inventory.add_focus` обрезает до 2.
   - Тесты `FocusRerollTests` (`test_clue_rerolls.py`, 4 шт.) +
     `FocusTokensTests` (`test_state_models.py`).
   - ВНИМАНИЕ: действие «Получение собранности» («любой сыщик в любой
     локации получает 1 жетон собранности») как действие фазы действий
     НЕ реализовано — записано в `docs/backlog.md` (раздел «Собранность
     (Focus)»).
2. **`inv.inventory.has_condition("Долг")` в `do_acquire`.** Искало по
   ИМЕНИ карты (хардкод «Долг») — исправлено на код типа состояния:
   - `state.condition_code(card)` (`Card.data.meta.code`) и
     `state.has_condition_code(game, player_id, code)`;
   - `actions.do_acquire`: запрет ссуды — `has_condition_code(game,
     player_id, "debt")`; добавление состояния — с именем взятой карты
     (`debt.name or "Долг"`) вместо хардкода;
   - `effects._is_debt_card` переведён на `condition_code` (fallback — имя);
   - тесты `test_actions.AcquireTests`: `test_acquire_loan_blocked_by_debt_code`
     (карта «Bank Debt» с `meta.code=debt` блокирует ссуду),
     `test_acquire_loan_adds_card_name_from_deck` (имя состояния с карты).

Всего **939 тестов OK** (было 932), `manage.py check` чистый. Документы:
`docs/effects.md` (опция `focus`), `docs/api.md`, `docs/backlog.md`,
`docs/HANDOFF.md`.

### Сессия 16.12.2026 (продолжение-16) — Аудит: типы карт и состояния по коду (не по имени)

**Вопрос пользователя:** где ещё тип карты/состояние определяются русским
именем/строкой вместо кода (активы/артефакты/уникальные активы/состояния/
заклинания) — как «Долг» в `do_acquire`.

**Исправлено:**
- `models.py`: `Card.CardType` расширен недостающими типами (`PRELUDE`
  «Прелюдия», `MYSTERY` «Тайна», `ADVENTURE` «Приключение», `DISASTER`
  «Бедствие», `TASK` «Личное задание», `OUTCOME` «Награда или последствие»).
- Русские литералы `card_type="..."` заменены на `Card.CardType.*.value`:
  `state.CARD_TYPE_ITEMS` (тип карты → item_type), `build_condition_deck`,
  `actions.do_acquire` (покупка актива из резерва), `services.py`
  (Лист сыщика/Лист Древнего/Прелюдия/Карта Мифа), `api.py` (списки
  Древних/сыщиков), `mysteries.MYSTERY_CARD_TYPE`,
  `adventures.ADVENTURE_TYPE`, `disasters.DISASTER_TYPE`,
  `personal.TASK_TYPE`/`OUTCOME_TYPE`.
- Состояния по КОДУ типа (`meta.code`): `ConditionItem.code` (новое поле),
  `Inventory.add_condition(..., code=)`; `effects.success_threshold` —
  `blessing`/`curse` по коду (`_condition_keys`, имена — fallback для
  старых состояний без кода); взаимная замена «Благословение» ↔
  «Проклятие» — `MUTUALLY_EXCLUSIVE_CODES` + `_find_condition` (по коду,
  имя — fallback); дубликат состояния в `_op_gain_condition` — по коду
  (`_find_condition`); `_op_gain_item` — `_is_duplicate_item`: состояния
  по коду (`state.has_condition_code`), заклинания по имени;
  `state.has_condition_code` сначала смотрит `ConditionItem.code`, затем
  карту в БД; `do_acquire`/`_op_gain_condition` пишут `code` при
  добавлении состояния.
- Тесты `ConditionCodeTests` (`test_effects.py`, 3 шт.): порог и замена
  blessing/curse при именах «Curse»/«Blessing» по коду; дубликат
  состояния с тем же кодом и другим именем (`gain_condition` и
  `gain_item`). Всего **942 OK**.

**Осталось по имени/тексту (осознанно, отмечено для аудита):**
- `ancients.is_cultist_name`: монстр «Культист» — по имени карты (у
  культистов всех Древних одно имя «Культист», кода в данных нет);
- `mythos.py`: тип карты Мифа по `meta["Признак"]` («Событие»/«Слух»/
  «Процесс»/«Процесс — слух») — значения данных парсера (можно вынести в
  enum `MythosKind`);
- `state.py` (`monster_checks`): устойчивость монстра (физическая/
  магическая) — разбор русского текста `data` карты;
- DSL: `has_condition` и `discard_condition` — по `name`/`subtype` (ключи
  разметки под конкретные карты; можно добавить `code`);
- заклинания: дубликат по имени (`_has_item_named`, копии одной карты —
  одно имя); `take_card_copy_by_name`/`draw_deck_by_name` — поиск копии
  по имени (правило «возьмите карту X»);
- `traits.py`: категории/подтипы предметов и состояний — русские значения,
  но это канонические значения данных (`meta.Признак`) в enum'ах
  (`ItemCategory`/`ConditionCategory`/`SpellKind`/`ItemSubtype`) — ок.

### Сессия 16.12.2026 (продолжение-17) — `MythosKind`: тип карты Мифа в enum

По просьбе пользователя вынес тип карты Мифа (`meta["Признак"]`) в enum
(остальные пункты аудита «по имени/тексту» оставлены как есть):
- `traits.MythosKind` (`EVENT` «Событие», `RUMOR` «Процесс — слух»,
  `PROCESS` «Процесс») + `MYTHOS_KINDS` (значения из данных: 148 событий,
  47 слухов, 22 процесса — сверено запросом к БД);
- `ongoing.RUMOR_KIND`/`PROCESS_KIND`/`ONGOING_KINDS` — из `MythosKind`;
- `mythos._card_kind`: неизвестное/пустое значение → `MythosKind.EVENT`
  (раньше `meta.get("Признак", "Событие")`; незнакомое значение больше
  не считается «слухом/процессом»);
- `mythos.resolve_mythos`: регистрация активной карты — по
  `MythosKind.PROCESS/RUMOR`;
- тесты: `MythosKindTests` в `test_traits.py` (значения enum) и
  `test_mythos.py` (неизвестный признак → «Событие»; константы `ongoing`
  из enum). Всего **945 тестов OK** (было 942).

### Сессия 16.12.2026 (продолжение-18) — Пилот разметки общих контактов (19 из 48)

**Задача:** взять пилотом «Общие контакты» (~20 случайных карт), разметить
по DSL всё, что выразимо; что не выразимо — в бэклог с причиной.

**Выборка:** `random.Random(42).sample` из 48 карт «Общий контакт» →
1201, 1202, 1203, 1206, 1207, 1208, 1209, 1214, 1215, 1216, 1217, 1220,
1228, 1235, 1238, 1239, 1241, 1243, 1246 (19 размечено) + 1218 (не
размечен). Формат контакта: `data.sides[0].zones` (Город/Глушь/Море) →
`core.json`, `trigger: on_encounter`, ветвление `if` по `ctx_equals zone`.

**Размечено 19 карт (`core.json`, +19; всего 80 карт в файле):**
- проверки: `check` с `modifier` (−1, −2), `then`/`else`; провал без
  последствий — пустой `else`;
- выбор ветки: `choose_effect` — «получите 1 улику или улучшите [навык]»,
  «получите 1 улику или возьмите 1 заклинание», «актив-вещь из резерва или
  случайная вещь из колоды активов», «сбросьте 2 вещи/безделушки в любой
  комбинации» (3 варианта);
- предметы: `gain_item` (`asset` + подтипы «Вещь»/«Союзник»/«волшебный»;
  `artifact` + «книга»/«эликсир»; `spell`; `unique` + «Задача»/«персонаж»/
  «книга»/«реликвия», именованные «Старый дневник», «Карта сокровищ»,
  «Агент Каллахан»; `from_reserve`);
- состояния: коды (`imprisonment`, `debt`, `curse`, `blessing`,
  `back_injury`, `leg_injury`, `poisoning`, `infection`, `paranoia`,
  `internal_injury`, `hallucinations`, `hunted`, `illness`, `possession`) и
  категории (`subtype`: «Безумие», «Болезнь», «Погоня», «Талант», «Травма»);
- перемещения: `choose_location` (соседняя) + `move($choice.location)`;
  `nearest_location` (city/gate) + `choose_location(locations:
  $ctx.target_options)`;
- прочее: `place_clue` (1–2), `gain_ticket` (train+ship), `delay`,
  `gain` (clues/focus/resources), `lose`/`restore`, `discard_item` по
  подтипу, `improve_skill` (с навыком и без — pending kind=skill),
  `modify_skill` (−1), `ambush` (без карты — из колоды монстров),
  `optional` (без цены; с ценой `focus: 1`; с `else` — «Галлюцинации или
  −2 рассудка»).

**Тесты:** `tests/test_general_contacts_markup.py` — 20 шт.
(`GeneralContactsMarkupTests(EffectsTestBase)`): разметка применяется через
движок — резерв/колода через `choose_effect`, коды/категории состояний,
переход к соседней и к ближайшим вратам/городу, засада, optional
(согласие/отказ), `place_clue`, билеты, комбинации сброса,
`improve_skill` без навыка → pending kind=skill. Всего **965 тестов OK**
(было 945), `manage.py check` чистый, `mark_effects --validate`: 145 карт,
ошибок 0.

**Не размечено (1): 1218 «Общий контакт #18»** — «Море», провал:
«сбросьте 1 жетон улучшения». Нет операции снятия жетона улучшения на
выбор игрока (`modify_skill` требует навык и без жетона уводит в минус).
Записано в `docs/backlog.md` («Общие контакты: пилот разметки») вместе с
замечаниями: «из резерва или из колоды» смоделировано через
`choose_effect`; `discard_item subtype` сбрасывает последний подходящий
предмет (не выбор игрока); продолжение после `choose_location` — в его
`steps`; `$ctx.*`-ссылки в остатке цепочки после паузной проверки
связываются в момент паузы (шаги с `store_ties_as` — внутрь `then`/`else`).

### Сессия 16.12.2026 (продолжение-19) — Жетоны навыков `skill_tokens` (±1/±2) + `op=lose_improvement` + разметка 1218

**Задача:** разблокировать 1218 («сбросьте 1 жетон улучшения») и
переработать хранилище жетонов улучшений/ухудшений по правилам.

**Проблема старого хранилища:** `improvement_tokens: list[int]` — только
улучшения (два улучшения → `[1, 1]`, а не жетон «+2»); ухудшения как
жетоны не хранились; `skill_modifiers` смешивал жетоны и временные
модификаторы (`grant_action`); `modify_skill` уводил навык ниже значения 1
и сильнее −2.

**Правила (справочник):** один двусторонний жетон на навык: улучшение
«+1» → «+2» (потолок +2, вариант «Пирамид Каркоза»), ухудшение «−1» →
«−2» (нельзя ниже значения 1 и сильнее −2); жетоны улучшения и ухудшения
одного навыка нейтрализуют друг друга («+2» = два «+1», «−2» = два «−1»).

**Сделано:**
- `engine/skill_tokens.py` — единое хранилище и операции: `token_of`,
  `improve` (+1 за шаг), `worsen` (−1 за шаг с лимитами), `lose_improvement`,
  `improvement_skills`, `sync_modifiers`, `ensure_tokens` (одноразовая
  миграция легаси: `improvement_tokens` списком и/или `skill_modifiers`).
- `InvestigatorState`: `skill_tokens: {навык: +1/+2/−1/−2}` (источник
  правды), `temp_skill_modifiers` (временные модификаторы — не жетоны),
  `skill_modifiers` — зеркало нетто (читает `effective_skill`),
  `skill_tokens_migrated: bool`; `improvement_tokens` удалено.
- Новая операция `lose_improvement` (`LoseImprovementStep`,
  `LoseImprovementLog`, OPS/`_HANDLERS`): без `skill` — pending
  `kind="skill"` + `skill_action="lose"`, options — только навыки с
  жетоном улучшения; смягчённо: «+2» → «+1», «+1» → жетон сброшен.
- `improve_skill`, `modify_skill`, `reallocate_improvements` (Лола:
  тратится ровно величина жетона улучшения — «+2» целиком) переведены на
  `skill_tokens`; `actions.perform_action` хранит временный модификатор в
  `temp_skill_modifiers`; `reactions._resolve_skill` понимает
  `skill_action="lose"`.
- Размечена 1218 (все три зоны, «Море» — провал `lose_improvement`).
- Тесты: `tests/test_skill_tokens.py` (15 шт.), +2 в
  `test_general_contacts_markup.py`; обновлены тесты Лолы, `modify_skill`,
  жетонов. Всего **982 теста OK** (было 965), `manage.py check` чистый,
  `mark_effects --validate`: 146 карт, 0 ошибок; разметка применена к БД.

**Решение по тестам разметки (обсуждение в той же сессии):** детальный
тест на каждую карту не пишем; гибрид — механика юнит-тестами, сложные
карты детально через движок, простые — авто-smoke на все размеченные
карты (`tests/test_markup_smoke.py` / `mark_effects --validate --smoke`,
сделать), соответствие тексту — вычиткой. Записано в `docs/backlog.md`
(«Тесты разметки контента: гибрид + авто-smoke») и `docs/HANDOFF.md`
(«Следующий шаг»).

### Сессия 16.12.2026 (продолжение-20) — Авто-smoke разметки (`test_markup_smoke.py`)

**Сделано:** `tests/test_markup_smoke.py` — авто-smoke ВСЕХ размеченных карт
из `data/effects/{core,dl,investigators}.json` (146 карт; 3 тест-метода:
`test_core_smoke`, `test_dl_smoke`, `test_investigators_smoke`).

- Песочница (`setUpTestData`, один раз на класс): партия с двумя сыщиками,
  в БД загружены ВСЕ карты `data/cards` (2757, с наложенной разметкой) —
  реальные типы/данные карт; Древний (Азатот) и листы сыщиков (1, 2);
  `build_initial_state` (поле/жетоны/колоды) + компактные колоды
  (предметы/состояния/монстры/общий контакт), врата и улики на поле,
  монстры-токены для каждой размеченной карты монстра + «тренировочный»
  монстр (стойкость 99, `card_id=None`) как цель `ctx.monster_token_id`;
  инвентарь сыщиков (по предмету каждого вида, «Проклятие»/«Долг»,
  билет/улики/собранность/ресурс). Снимок `Game.state` (JSON) —
  восстановление перед каждым прогоном.
- Прогон: все стороны и триггеры (основной + `extra`), контакты — по всем
  зонам карты (`data/cards`: Город/Глушь/Море), rng детерминированный — 1
  и 6. Стороны карт монстров — контекст монстра-токена; `on_mythos` —
  контекст ведущего (`player_id` хука 0) + `mythos_kind`; листы сыщиков —
  лист активного сыщика; имущество/состояния — карта в инвентаре. Для
  legacy-ссылок `$choice.*` (204, 218, 2019, 2025 и др.) передаётся
  «выбор игрока» (`location`, `card_id`, `asset_id`, `monster_token_id`,
  `gate_location`, `condition`, `player_id`).
- Pending-выборы разрешаются автоматически (`_resolve_pending`): отказ
  (`reaction`/`optional`/`confirm`/`check_reroll`/`grant`), первый вариант
  (`location`/`gate`/`choose_effect`/`item`/`monster`/`player`/`skill`/
  `gate_token`/`gate_tokens`), `combat` — снятие ожидания; лимит 25 шагов.
- Проверки: нет исключений/`EffectError` (`CardEffectRun.error`), после
  прогона `Game.state` валиден (`state_models.GameState`).
- Ускорение (~31с → ~15с): компактная колода состояний (только коды/
  категории из разметки), без объектов `Card` в `TestData` (дорогой
  deepcopy), `state.draw_condition` читает карты колоды одним запросом
  `Card.objects.in_bulk` вместо запроса на каждую просмотренную карту.
- Тесты: **985 тестов OK** (было 982), `manage.py check` чистый,
  `mark_effects --validate`: 146 карт, ошибок 0.

### Сессия 16.12.2026 (продолжение-21) — Разметка оставшихся 28 «Общих контактов» (48/48) + механики

**Механики (DSL/движок):**
- `spawn_monster` обобщён фильтром локаций `each_location` (`SpawnLocationFilter`:
  `named_city` — именные города (kind=city; `world.named_cities`),
  `city`/`wild`/`sea` — по типу локации, `gate` — локации с открытыми
  вратами): выкладывает по `count` монстров в КАЖДУЮ подходящую локацию
  (1231 «Знамения Каркозы»). Монстр берётся по карте (`card_id`/
  `card_external_id`), по имени `name` (`toughness`/`epic`) или — если
  карта/имя не заданы — **вслепую из колоды обычных монстров**
  (`mythos._make_monster`; пустая колода → заглушка с параметрами шага).
  Выкладка вынесена в `effects._spawn_single_monster` (+ `_spawn_locations`);
  в `SpawnMonsterLog` добавлено `locations` (пишется, когда локаций > 1).
- `move.random_location: true` — «переместитесь в случайную локацию»
  (1219): локация по правилу «Случайные локации» (`mythos.random_location`
  — верхний жетон банка улик, в сброс); пустой банк → pending-выбор
  ведущего (`lead_location_pending`). `MoveStep.to_location` стал
  необязательным (валидатор: нужна `to_location` или `random_location`).
- `OptionalCost.resources` — цена необязательного шага жетонами ресурсов
  («можете потратить 1 ресурс, чтобы …»: 1242, 1248): проверка в
  `effects._op_optional` (не хватает — `else`/пропуск), оплата в
  `reactions._resolve_optional` (`spend_resources`, `paid`).
- `docs/effects.md`: `optional` (цена-ресурсы), `spawn_monster`
  (`each_location`), `move` (`random_location`).

**Разметка (core.json — 109 карт; все 48 «Общих контактов»):** добавлены
1204, 1205, 1210, 1211, 1212, 1213, 1219, 1221, 1222, 1223, 1224, 1225,
1226, 1227, 1229, 1230, 1231, 1232, 1233, 1234, 1236, 1237, 1240, 1242,
1244, 1245, 1247, 1248 (все три зоны). Использованы: `check` с
`modifier`, `optional` (цена улики/собранность/ресурсы, `else`),
`choose_effect`, `choose_location` (соседняя), `nearest_location`
(ближайший город) + `move`, `move.random_location`, `choose_gate` +
`move`, `spawn_monster.each_location="named_city"`, `advance_omen`,
`open_gate`, `discard_tickets` (`transport="ship"`), `ambush`, `delay`,
`improve_skill`/`modify_skill`, состояния по коду (`leg_injury`,
`back_injury`, `head_injury`, `paranoia`, `imprisonment`, `curse`,
`blessing`, `hallucinations`, `amnesia`, `hypothermia`, `illness`,
`wanted`, `possession`, `obsession_utp`, `despair`, `debt`, `pact`,
`promise_of_power`, `dark_pact`) и по категории (Талант, Безумие,
Напасть, Травма, Дар), предметы по подтипу/имени («Этьен-Лоран»,
«Холпин Чалмерс», «Карта сокровищ», «Старый дневник», «Луна XVIII»,
«Секреты Агентства»).

**Тесты:** +26 (всего **1011 тестов OK**): 19 в
`test_general_contacts_markup.py` (1211 optional+выбор, 1212
резерв/колода, 1219 случайная локация, 1226 травма/ухудшение, 1231
монстры в именных городах, 1232 врата за «Обещание могущества», 1233
собранность vs рассудок, 1234 врата/ближайший город + билеты, 1236
знамение+Луна, 1242/1248 цена-ресурс: согласие/отказ/нехватка) и 7 в
`test_effects.py` (`move.random_location`, `spawn_monster.each_location`
для `named_city`/`city`/`gate`, слепая выкладка из колоды, валидация
`move`/`each_location`). `mark_effects --validate`: 174 карты, 0
ошибок; разметка применена к БД (`mark_effects`). Простые карты
покрыты авто-smoke (`test_markup_smoke.py`).

### Сессия 16.12.2026 (продолжение-22) — Разметка карт Мифа (core): 12 карт, пассивные правила, отложенные 31

**Задача:** «делаем разметку карт Мифа (core)» — размечиваем всё, что
выражается ТЕКУЩИМ DSL (без новых механик), остальное откладываем.

**Разметка (`backend/data/effects/core.json` — 121 карта, было 109):**

- 3001 «Древние хранители» — `spawn_monster` `location="expedition"`,
  `count=2` (2 монстра в локацию текущей экспедиции).
- 3009 «Звёзды сбивают с толку» — `advance_omen` `steps=-1`
  (doom за врата с новым знаком считает сам `mythos.advance_omen`).
- 3010 «Неусыпная слежка» — `for_each_investigator` + `roll_die`:
  1–2 → `lose` 2 здоровья и 2 рассудка; 3–5 → `ambush`; 6 → ничего.
- 3014 «Помощь Серебряных Сумерек» — `for_each_investigator` +
  `choose_effect` (3 варианта: улика / актив / заклинание).
- 3023 «Разорванный на куски» — `for_each_investigator`: `count`
  `what="gates"`, `symbol="omen"` → `lose health="$ctx.count"`.
- 3024 «Под наблюдением» — впервые пассивное правило активной карты:
  `trigger="passive"`, `steps=[{"op": "forbid_rest"}]`; `extra`
  `on_reckoning` → `discard_ongoing` («Сбросьте эту карту»).
- 3034 «Охрана границ» — `trigger="on_enter"`: `choose_player`
  (`exclude_self=false`, умолчание `true` не даёт выбрать себя) → `delay
  target="$choice.player_id"`; `extra` `on_reckoning`:
  `for_each_investigator` → `if location_type="city"` → `check` Внимание
  (провал: `delay` + `gain_condition code="imprisonment"`), затем
  `discard_ongoing`.
- 3035 «Пространственная нестабильность» — `count` врат с `symbol="omen"`
  → `modify_doom amount="$ctx.count"` → `discard_gates symbol="omen"`.
- 3036 «Нет покоя павшим» — `discard_defeated` `remove=true`.
- 3037 «Гнездо порока» — `gain_item` артефакт (ведущему) + `roll_die`
  (1–2 → `lose` 2 здоровья и 2 рассудка).
- 3038 «Покупка информации» — `check` Общение → `gain`
  `clues="$ctx.successes"` (успехи передаются и в паузе перебросов:
  `_op_check` пишет `ctx.successes`, Reactions-продолжение — тоже).
- 3040 «Таинственное сияние» — `trigger="passive"`,
  `steps=[{"op": "forbid_close_gate"}]`.

Итого по core-Мифу размечено **20 из 51** карты (8 были в продолжении-21).

**Отложено — 31 карта** (нужны новые механики; полный список с причинами —
`docs/backlog.md`, «Разметка Мифа (core): отложено до механик»):
3003, 3004, 3006, 3007, 3011, 3013, 3016, 3017, 3018, 3020, 3021, 3022,
3025, 3026, 3027, 3028, 3030, 3031, 3032, 3033, 3041, 3042, 3043, 3044,
3045, 3046, 3047, 3048, 3049, 3050, 3051. Основные группы причин:
сброс улик «с ограничением» (3003/3006), `heal_monster` «все монстры»
(3004), `reckoning` без scope/фиксированного rng (3025/3026/3027), выбор
состояния/предметов (3013/3016/3018), `has_item` по подтипу
(3020/3031), локация сыщика в `for_each_investigator` (3021),
«прекратить любой слух» (3022), фильтр `each_location="cultist"` (3028),
резерв активов (3030), стойкость монстра в ctx (3032), сравнение знака
врат со знамением (3033), контакт самого слуха (7 слухов 3042/3044–3048/
3050), связка «победа над этим эпическим монстром → прекратить слух»
(3041/3049/3051), пустая колода экспедиции → поражение (3043).

**Тесты (+19, всего 1030 OK):**

- `test_mythos.py`, `MythosTextMarkupTests` (+17): EXT_IDS расширены
  (3001, 3009, 3010, 3014, 3023, 3034, 3035, 3036, 3037, 3038); хелперы
  `_rng`, `_ongoing_card`/`_resolve_ongoing` (Процесс остаётся в игре).
  Проверено: 3001 — 2 монстра в локации экспедиции / без экспедиции
  ничего; 3009 — знамение назад + doom за синие врата; 3010 — 1/3/6;
  3014 — по выбору на сыщика (очередь `choose_effect`); 3023 — потеря
  здоровья по вратам знамения; 3035 — сброс врат + doom; 3036 — снятие
  побеждённых с имуществом; 3037 — артефакт + штраф на 1–2; 3038 —
  улики = успехи / 0 при провале; 3034 — выбор сыщика при входе и
  Расплата (Внимание, задержание, «Заключение», сброс процесса).
- `test_passive_rules.py`, новый `MythosPassiveMarkupTests` (+2):
  реальная разметка 3024 (rest запрещён; Расплата сбрасывает процесс) и
  3040 (close_gate `forbidden`).

**Проверки:** `mark_effects --validate` — 186 карт, 0 ошибок
(`core.json` 121, `dl.json` 6, `investigators.json` 59); `manage.py check`
чистый; полный прогон `apps.game` — 1030 тестов OK (включая авто-smoke
всех карт `test_markup_smoke.py`); разметка применена к БД
(`manage.py mark_effects`).

### Сессия 16.12.2026 (продолжение-23) — Карты Мифа (core), часть 2: 9 карт + механики под них

**Задача:** продолжить разметку карт Мифа (core) по замечаниям пользователя
к отложенному списку: механики, которые нужны, — делать; остальное —
отложить.

**Новые механики:**

- `heal_monster.all=true` (3004): лечатся ВСЕ монстры поля; `HealMonsterLog`
  получил `token_ids`/`healed_total` (`token_id` стал опциональным).
- `spawn_monster.each_location={"monster": "…"}` (3028): модель
  `EachLocationMonster` (`effect_models`), `_spawn_locations` отдаёт
  локации, где лежит монстр с таким именем (без учёта регистра).
- `discard_condition.select=true` (3013): без `name`/`subtype` — `pending
  kind="condition"` (`reactions.build_condition_pending`, `_resolve_condition`,
  ответ `choice={"condition": "<имя>"}`), шаг-продолжение `discard_condition`
  с `name="$choice.condition"`; `_op_discard_condition` теперь резолвит
  `name` через `_resolve`; в `DiscardConditionLog` — `pending`/`pending_id`.
  `PendingChoice.kind` Literal расширен `"condition"` (+ докстринг).
- Условия: `conditions_at_least` (amount, subtype?; 3013);
  `omen_symbol_matches` (symbol — строка или ссылка; знамение берётся из
  состояния, поэтому живёт через паузу pending; 3033);
  `encounter_deck_empty` (модель была в `CONDITION_MODELS`, а ветки в
  `evaluate_condition` не было — добавлена: нет ни карт, ни сброса; 3043);
  `ctx_equals.value` может быть ссылкой (`$choice.symbol`).
- «Паспорт» монстра в `EffectContext`: `monster_name`, `monster_epic`,
  `monster_toughness`, `monster_card_external_id`; заполняется в
  `_op_choose_monster` (один вариант) и `reactions._resolve_monster`; при
  победе в бою — в `combat._apply_defeat_effects` (там же `on_defeat`
  активных карт). `bind_deferred` теперь сохраняет `$ctx.<key>` из `keep`
  (иначе `$ctx.monster_toughness` в pending-ветке превращался в None).
- В контексте `on_mythos` появились `omen_symbol`/`omen_index`
  (`mythos.resolve_mythos`). Авто-smoke `_resolve_pending` научился
  отвечать на `kind="condition"`.

**Разметка (`core.json` — 130 карт, по core-Мифу 29/51):**

- 3004 «Тёмная сила» — `heal_monster` `all=true`, `full=true`.
- 3013 «У всего есть цена» — `for_each_investigator` → `if
  conditions_at_least(1)` → `optional` («Взять «Долг», чтобы сбросить 1
  состояние?») → `discard_condition select` + `gain_condition debt`
  (сначала сброс, потом Долг — чтобы нельзя было «заплатить» самим Долгом).
- 3028 «Призыв Старцев» — `spawn_monster each_location={"monster":
  "Культист"}`.
- 3032 «Реки крови» — `choose_monster any_location` → `remove_monster
  $choice.monster_token_id` + `lose health="$ctx.monster_toughness"`.
- 3033 «То, что гложет» — `choose_gate` → `discard_gates
  location="$choice.location"` + `if not omen_symbol_matches
  symbol="$choice.symbol"` → `modify_doom 1`.
- 3041/3049/3051 «Паутина между мирами» / «Утраченное знание» /
  «Оседлавший Ветер» — `on_enter`: `spawn_monster` эпического монстра
  (`card_external_id` 3902/3906/3908) в локацию `space-9`/`space-21`/
  `space-4`; `extra on_defeat`: `if ctx_equals monster_card_external_id
  == 3902/3906/3908` → `discard_ongoing`.
- 3043 «Тайны прошлого» — `passive` `forbid_expedition`; `extra
  on_reckoning`: `remove_encounter_cards` (deck=expedition, shuffle) →
  `if encounter_deck_empty(expedition)` → `end_game defeat`.

**Отложено — 22 карты** (backlog «Разметка Мифа (core): отложено до
механик»): 3003, 3006, 3007, 3011, 3016, 3017, 3018, 3020, 3021, 3022,
3025, 3026, 3027, 3030, 3031, 3042, 3044, 3045, 3046, 3047, 3048, 3050.
Плюс в backlog появился раздел «Экспедиции: что есть и чего не хватает»:
состояние жетона/колода/контакты/спец-локации есть, но нет операции
постановки жетона и условий «в локации экспедиции» (нужно для 3017).

**Тесты (+30, всего 1060 OK):** `test_effects.py` (+16: heals all ×2,
each_location monster ×3, условия ×8, discard_condition select ×3);
`test_mythos.py` (+13: 3004, 3013 ×2, 3028, 3032, 3033 ×2, 3041 ×2, 3049,
3051, 3043 ×2); `test_passive_rules.py` (+1: 3043 forbid_expedition).
`mark_effects --validate`: 195 карт, 0 ошибок; `manage.py check` чистый;
разметка применена к БД.

### Сессия 16.12.2026 (продолжение-24) — Мультивыбор предметов (pending kind="items") + 3016/3017/3018

**Задача:** закрыть механики, блокировавшие 3016/3018 и 3017: множественный
выбор предметов (`pending kind="items"`), подсчёт предметов инвентаря,
«потерял рассудок из-за этого эффекта» → безумие, условия «в локации
экспедиции / соседней с ней».

**Новые механики:**

- `op=discard_items` (`DiscardItemsStep`, `DiscardItemsLog`, OPS + `_HANDLERS`):
  `select=true` — игрок выбирает ЛЮБОЕ число подходящих карт инвентаря
  (можно ни одного): `pending kind="items"` (`reactions.build_items_pending`,
  `_resolve_items`, ответ `/reaction` с `choice={"card_ids": [...]}`),
  отложенный шаг — `discard_items` с `card_ids="$choice.card_ids"`.
  Без `select` — сбрасываются карты из `card_ids` (список id или ссылка на
  список). Фильтры: `item_type?` (вид предмета), `subtype?` (признак,
  напр. «Вещь»); без `item_type` поиск по всем картам-предметам инвентаря —
  `state_models.ITEM_CARD_BUCKETS` (активы, уникальные активы, заклинания,
  артефакты). Сброшенные карты возвращаются `return_card_to_deck`.
- `PendingChoice.kind` расширен `"items"` (+ докстринг); `kind="items"`
  добавлен в `CONTINUATION_KINDS` — остаток цепочки выполняется после ответа
  игрока; в `services.resolve_reaction`/`test_markup_smoke` — подписи и
  авто-ответ (`choice={"card_ids": [первый]}`).
- `count what="items"` + поле `count.item_type` (`CountStep`): считаются
  карты-предметы инвентаря сыщика (фильтры `item_type`/`subtype`).
- `lose` копит ФАКТИЧЕСКИ потерянные здоровье/рассудок в контексте
  (`ctx.lost_health`/`ctx.lost_sanity`; реакции/недостаток запаса
  учитываются) + новое условие `ctx_at_least` (`field`, `amount`,
  `CtxAtLeastCondition` + ветка в `evaluate_condition`).
- `in_location`/`in_neighbor_location` понимают «специальные» жетоны
  (`expedition`, `ruins`, `gate`): локация резолвится `_board_location`.
- `bind_continuation` (в `_stop_for_pending` вместо `bind_ctx`):
  неразрешившиеся ссылки `$ctx.*` в остатке цепочки остаются строками —
  иначе `lose: {"health": "$ctx.remaining"}` после `count` превращался в
  None ещё до ответа игрока.

**Разметка (`core.json` — 133 карты, по core-Мифу 32/51):**

- 3016 «Бремя алчности» — `for_each_investigator`: `discard_items`
  `subtype="Вещь"` `select` → `count what="items" subtype="Вещь"` →
  `lose health="$ctx.remaining"`.
- 3017 «Мир содрогается» — `for_each_investigator` → `if any(in_location
  expedition, in_neighbor_location expedition)` → `lose health=2` +
  `delay`; затем `remove_encounter_cards` (колода `expedition`, `shuffle`).
- 3018 «Предательская магия» — `for_each_investigator`: `discard_items`
  `item_type="spell"` `select` → `count what="items" item_type="spell"` →
  `lose sanity="$ctx.remaining"` → `if ctx_at_least(lost_sanity, 1)` →
  `gain_condition subtype="Безумие"`.

**Тесты (+14, всего 1074 OK):** `test_effects.py` — `DiscardItemsTests`
(10: pending/сброс выбранного, пустой выбор, отказ при чужом id, нет
подходящих, цепочка `count` → `lose`, `count items` по `item_type`,
`ctx_at_least` ×3, спец-локация `expedition` в условиях); `test_mythos.py`
(+4: 3016, 3017, 3018 ×2, EXT_IDS дополнены). `mark_effects --validate`:
198 карт, 0 ошибок; `manage.py check` чистый; разметка применена к БД.

### Сессия 16.12.2026 (продолжение-25) — механики блока 17 + разметка Мифа (часть 4)

Механики отложенного списка Мифа (5 штук) и разметка 10 карт core-Мифа
(42/51). Подробности операций — `docs/effects.md`.

**Механики:**

- **`has_item` по подтипу** (`HasItemCondition.subtype: TraitTag`):
  `evaluate_condition` проверяет предметы корзины `item_type` через
  `_item_matches` (приоритет: `card_id` → `subtype` → любой предмет).
  «Имеющий оружие» (3020, `subtype="оружие"` — каноническое значение
  `ItemSubtype`), «актив-союзник» (3031, `subtype="Союзник"`).
- **`reckoning.scope` + `ones`** (`ReckoningStep`): `scope` = `all` (по
  умолчанию) / `monsters` / `mythos` (слухи+процессы) / `conditions`
  (только состояния); `apply_reckoning(game, scope=...)`,
  `apply_inventory_trigger(..., buckets=("conditions",))`. `ones: true` —
  `dice.OnesRng` (randint → 1, остальные методы делегируются) — «на всех
  бросках выпадают единицы» (3027). В `apply_reckoning` контекст источников
  поля (монстры, Древний, прелюдия, приключения, слухи/процессы) получает
  `player_id` ведущего сыщика — «Ведущий сыщик …» в Расплате (3042).
- **`count.half` / `count.subtract`** (`CountStep`): `half: true` — половина
  насчитанного с округлением вверх («половина [число сыщиков]», «половина
  числа врат»); `subtract` — вычесть число или ссылку `$ctx.*` (не меньше
  нуля, 3045 «жетон здоровья сокращает нужное число улик на 1»).
- **`spend.clamp`** (`SpendStep`): «сбросить сколько есть, но не больше N» —
  при нехватке списывается остаток (в т.ч. 0), `EffectError` не кидается
  (3003/3006). `SpendLog` теперь хранит фактические `clues`/`focus`/
  `resources`.
- **Ссылки `$ctx.*` в цене `optional`**: `CostAmount = int | "$..."` в
  `OptionalCost` (`state_models`); `effects._resolve_cost` разрешает ссылки
  (`clues`/`focus`/`resources`) ДО проверки цены и ДО записи pending — в
  `Game.state` попадают только числа. Так выражается «потратить улики в
  количестве, равном половине [число сыщиков]» (контакт слуха).
- **Контакт самого слуха**: `encounters.available_encounters` для слуха в
  локации с разметкой `on_encounter` отдаёт вариант `kind="rumor:<card_id>"`
  (source `rumor`, `card_type` карты; helper `effect_has_encounter` —
  проверка триггера в плоском/front/back/extra). `resolve_encounter` для
  такого kind вызывает `resolve_rumor_encounter` (без вытягивания карты из
  колоды): применяет `on_encounter` карты слуха, в контексте
  `ongoing_card_id`/`source_card_id` = карта слуха (работает
  `discard_ongoing`), локация сыщика, зона, выбор. У слуха без разметки —
  прежний fallback «Особый контакт» (`SPECIAL`). `_card_text` для карт Мифа
  берёт `body_text`/`parts`.
- **`set_expedition`** (`SetExpeditionStep`/`SetExpeditionLog`, OPS/
  `_HANDLERS`/`STEP_MODELS`/`LOG_MODELS`): `location` — id/имя/номер или
  `$choice.location` (пусто — `ctx.location`), `remove: true` — убрать
  жетон; неизвестная локация или пусто — `EffectError`. Пишет
  `GameState.expedition` (`Expedition.location_id`).

**Разметка (`core.json` — 143 карты, по core-Мифу 42/51):**

- 3003 «Становится только хуже» — `for_each_investigator`: `count
  conditions` (Травма/Безумие/Соглашение) → `lose health/sanity` +
  `spend clues clamp`.
- 3006 «Буря» — `for_each_investigator`: `count rumors` → `spend clues
  clamp`.
- 3020 «Аресты по делу об убийствах» — `for_each_investigator
  location_type="city"` → `if has_item asset "оружие"` → `check Общение`
  (провал: `discard_item asset "оружие"` + `gain_condition imprisonment`).
- 3025 «Нарастающий ужас» — `reckoning scope="monsters" times=2`.
- 3027 «Связанный тёмной волей» — `reckoning scope="conditions" ones=true`.
- 3031 «Неожиданное предательство» — `for_each_investigator` → `if
  has_item asset "Союзник"` → `lose health=3` + `discard_item asset
  "Союзник"`.
- 3042 «Растущее безумие» — контакт (`on_encounter`): `check Внимание` →
  `count investigators half` → `optional cost.clues="$ctx.need"` →
  `discard_ongoing`; Расплата (`extra` `on_reckoning`): `gain_condition
  subtype="Безумие"` → `count conditions subtype="Безумие"` →
  `discard_card_token elder count="$ctx.madness"`.
- 3045 «Эпидемия» — контакт: `count card_tokens health` → `count
  investigators subtract="$ctx.tokens"` → `optional cost.clues` →
  `discard_ongoing`; Расплата: `place_card_token health` → каждый сыщик
  теряет здоровье за каждый жетон здоровья на карте.
- 3047 «Миры сталкиваются» — контакт как 3042; Расплата: `count gates
  half` → `discard_card_token elder count="$ctx.half_gates"`.
- 3050 «Звёзды выстроились» — контакт как 3042; Расплата: `advance_omen 1`.

**Тесты (+42, всего 1116 OK):**

- `test_effects.py` (+22): `HasItemSubtypeTests` (2), `SpendClampTests` (4),
  `CountHalfSubtractTests` (3), `ReckoningScopeTests` (5),
  `SetExpeditionTests` (4), `OptionalCostRefTests` (2).
- `test_encounters.py` (+7): `RumorEncounterTests` — контакт слуха
  (`rumor:<id>`), fallback `SPECIAL`, розыгрыш + текст, `discard_ongoing`,
  недоступность в другой локации, несколько слухов.
- `test_mythos.py` (+13): `MythosTextMarkupTests.EXT_IDS` дополнены (10
  карт); тесты 3003, 3006, 3020 ×2, 3025, 3027, 3031, 3042 ×3, 3045 ×2,
  3047 ×2, 3050 ×2.

`mark_effects --validate`: 208 карт, 0 ошибок; разметка применена к БД;
`manage.py check` чистый; авто-smoke разметки зелёный.

**Отложено — 9 карт** (список с причинами — `docs/backlog.md`): 3007,
3011, 3021, 3022, 3026, 3030, 3044, 3046, 3048.

### Сессия 16.12.2026 (продолжение-26) — аудит «может» → строгий optional (3014, 218, 828, 830)

Продолжение блока 17. Вопрос: учитываем ли отказ для формулировки «может».
Правило: «может …» — строгий `optional` (pending, отказ возможен; нехватка
цены → шаг не предлагается). `choose_effect` сам отказа НЕ даёт (всегда
требует выбрать вариант) — для «может сделать одно из следующего» нужен
`optional` ВОКРУГ `choose_effect` (эталон — 1211). `discard_items` с
`select=true` допускает пустой выбор = отказ (3016/3018). Перебросы —
`check_reroll` (строгий optional, блок 9).

Проверено: у всех карт блока 17 с «может» (3042/3045/3047/3050) `optional`
уже стоит. Аудит разметки (core/dl/investigators, тексты вкл. зоны и
списки) нашёл 4 реальных пробела — исправлены:

- **3014** «Помощь Серебряных Сумерек» — «Каждый сыщик может сделать одно
  из следующего»: `choose_effect` был без `optional` (отказ невозможен).
  Теперь `for_each_investigator` → `optional` (prompt «Сделать одно из
  следующего? (можно отказаться)») → `choose_effect`. Тест обновлён:
  очередь `optional` на сыщика; согласие → `choose_effect`, отказ → ничего;
  + отдельный тест отказа.
- **218** «Святилище» — «вы можете немедленно сбросить 1 состояние. Затем
  сбросьте эту карту»: было `discard_condition name="$choice.condition"`
  (legacy, без `optional` и без вопроса). Теперь `optional` →
  `discard_condition select=true` (`pending kind="condition"`) →
  `discard_self` (сброс карты — безусловный). Тесты: отказ сохраняет
  состояние; согласие — выбор состояния через pending.
- **828** «Благословение Ноденса» (оборот) — «можете сбросить 1 монстра на
  свой выбор»: было `remove_monster token_id="$choice.monster_token_id"`
  без `optional`. Теперь `optional` → `choose_monster any_location=true
  epic=false` → `remove_monster`, затем `flip_self`.
- **830** «Возлюбленный Баст» (оборот) — «вы можете спокойно отдохнуть:
  восстановите 2 здоровья и 2 рассудка. Затем переверните эту карту»:
  разметка оборота ошибочно повторяла 828 (`remove_monster`). Теперь
  `optional` → `restore health=2 sanity=2` → `flip_self`.

Замечания без изменений: 4528 («Вы можете переложить одни или двое врат
под низ стопки») — внутри `look_gate_tokens`, выбор возврата всех жетонов
наверх = «ничего не перекладывать»; 955 («вы можете посмотреть оборот
взятой карты») — информативный пассив `reveal_other_condition` (состояние
не меняет); 3016/3018 — `discard_items select` (пустой выбор допустим).

Правило «может → optional» записано в `docs/effects.md` («Принципы»),
в бэклоге 3021 отмечено «optional вокруг choose_effect».

**Тесты (+7, всего 1123 OK):** `test_effects.py` — `MaybeOptionalMarkupTests`
(6: 218 ×2, 828 ×2, 830 ×2); `test_mythos.py` — 3014 обновлён + отказ (+1).
`mark_effects --validate`: 208 карт, 0 ошибок; разметка применена к БД.

### Сессия 16.12.2026 (продолжение-27) — механики блока 18 + Миф core закрыт (51/51)

Последние 9 отложенных карт Мифа core размечены (`core.json` — 152 карты,
Миф core **51/51**): 3007, 3011, 3021, 3022, 3026, 3030, 3044, 3046, 3048.

**Движок (что и зачем):**

- **Совместная трата улик (3007/3026).** `OptionalStep.joint: bool` +
  `PendingChoice.joint`; `effects.group_clue_count(game)` (улики всех
  невыбывших сыщиков) и `effects.pay_group_clues(game, amount,
  first_player_id=...)` (платит сначала ведущий, затем остальные в
  порядке партии; каждый — сколько может). В `_op_optional` при `joint`
  цена в уликах проверяется по группе; в `reactions._resolve_optional`
  при согласии вызывается `pay_group_clues`, `inv` перечитывается перед
  `save_investigator` (иначе потерялись бы потраченные улики). Цена не по
  карману → шаг не предлагается, сразу `else` («если не потратят»).
- **Откат разгаданной тайны (3007).** `mysteries.return_solved_mystery(
  game, count=1, rng)` — последние `SolvedMysteryRef` уходят из `solved`,
  их карты возвращаются из `mystery_deck.discard` в `mystery_deck.cards`,
  колода перемешивается; если активной тайны нет и партия не завершена —
  `_draw_next`. Операция `return_solved_mystery` (`ReturnSolvedMysteryStep`
  / `ReturnSolvedMysteryLog`).
- **Выбор деления круга знамений (3011).** `mythos.set_omen(game, index,
  advance_doom=True)`; `advance_omen` теперь делегирует в `set_omen`.
  Операция `set_omen` (`SetOmenStep`/`SetOmenLog`): `choose=true` → `pending
  kind="omen"` (`reactions.build_omen_pending`/`_resolve_omen`, ответ
  `choice={"omen": N}`; `choices` — `label="деление N: знак"`; выбирается
  КОНКРЕТНОЕ положение 0..3, «синий» встречается дважды); `advance_doom`
  по умолчанию `false` («не повышая безысходность»). Триггеры `on_omen`
  срабатывают (жетон переместился).
- **Локация сыщика в `for_each_investigator` (3021).** В `sub_ctx` теперь
  `{"player_id": pid, "location": inv.location_id}` — `choose_monster`/
  `remove_monsters_in_location` работают по локации этого сыщика. Побочный
  эффект: `count what="gates/monsters/clues"` внутри цикла без `location`
  считает по локации сыщика; у 3023 счёт врат («каждый сыщик теряет
  здоровье за каждые врата со знаком знамения») вынесен из цикла
  (`count` → `for_each_investigator` с `$ctx.count`) — регрессию поймал
  существующий тест `test_3023_loses_health_per_matching_gate`.
- **«Прекратить любой слух» (3022).** `DiscardOngoingStep.select` +
  `prompt`; `_op_discard_ongoing`: подходящие по `kind` активные карты —
  одна снимается сразу, несколько → `pending kind="ongoing"`
  (`build_ongoing_pending`/`_resolve_ongoing`, ответ
  `choice={"ongoing_card_id": N}` — `ongoing.discard_ongoing`), ни одной →
  `skipped`. `DiscardOngoingLog` получил `skipped/options/chosen/pending/
  pending_id`.
- **Резерв активов (3030).** `state.discard_asset_reserve(game)` (все
  карты резерва — в `asset_deck.discard`, резерв не добирается) и
  `state.refill_asset_reserve(size=4)`; операции `discard_reserve`
  (`DiscardReserveStep`/`Log`) и `fill_reserve` (`FillReserveStep`/`Log`).
- **«Закрыть врата → прекратить слух» (3044).** Пассивный маркер
  `close_gate_ends_rumor` (`CloseGateEndsRumorStep`/`Log`).
  `encounters.resolve_encounter(force=False, ongoing_card_id=None)`: `force`
  отключает проверку доступности (контакт в Ином мире из локации без врат),
  `ongoing_card_id` кладётся в ctx контакта; `_op_resolve_encounter`
  пробрасывает `ctx.ongoing_card_id or ctx.source_card_id` и `step.force`
  (`ResolveEncounterStep.force`). `_op_close_gate`: если у активной карты
  `ctx.ongoing_card_id` есть пассивка `close_gate_ends_rumor` и врата в
  локации есть — врата остаются, слух прекращается (`CloseGateLog.
  ended_rumor/ended_card_id`). `effect_hooks.ongoing_passive_steps` теперь
  читает пассивные шаги и из `extra` с `trigger=passive` (раньше — только
  если основной триггер стороны `passive`).
- **Монстр на карте (3046).** `CardTokens.monster: int`, `CARD_TOKEN_KINDS
  += "monster"`, `kind="monster"` в `PlaceCardTokenStep`/
  `DiscardCardTokenStep`/`CountStep`/`CardTokensAtLeastCondition`.
  Операция `set_doom` (`SetDoomStep`/`SetDoomLog`) — «повысьте
  безысходность до 0»: дельта до значения через `mythos.modify_doom`
  (пробуждение + триггеры `on_doom`).
- **Удаление активов по цене (3048).** `state.remove_assets_by_cost(game,
  min_cost)` — ищет в `asset_deck.cards`, `asset_deck.discard` и
  `asset_reserve` карты с `Card.cost >= min_cost`, убирает (резерв не
  добирается); операция `remove_assets_by_cost` (`RemoveAssetsByCostStep`
  / `Log`, `min_cost` может быть ссылкой `$ctx.elders`).

**Разметка (`core.json`):**

- 3007 — `if mystery_at_least 1` → `count investigators half` →
  `optional joint cost.clues=$ctx.need else return_solved_mystery`.
- 3011 — `optional` → `set_omen choose=true`.
- 3021 — `for_each_investigator` → `optional` → `choose_effect` (3 варианта:
  восстановить 2 здоровья / 2 рассудка / `choose_monster epic=false` →
  `remove_monster`).
- 3022 — `if ongoing_at_least rumor 1` → `optional` → `gain_condition
  code=dark_pact` + `discard_ongoing kind=rumor select=true`.
- 3026 — `count investigators half` → `optional joint cost.clues else
  reckoning scope=mythos times=2`.
- 3030 — `trigger=on_enter`: `discard_reserve`; `extra on_reckoning`:
  `discard_ongoing` + `fill_reserve count=4`.
- 3044 — `on_encounter`: `resolve_encounter kind=otherworld force=true`;
  `extra passive`: `close_gate_ends_rumor`; `extra on_reckoning`:
  `discard_elder_token place=ongoing`.
- 3046 — `on_defeat`: `if in_location space-19` → `optional cost.clues 1` →
  `place_card_token kind=monster`; `extra on_reckoning`: `spawn_monster
  location=space-19` → `count monsters space-19` → `if ctx_at_least
  monsters>=4` → `set_doom 0` + `discard_ongoing`.
- 3048 — `on_encounter`: `check Внимание` → `half investigators` →
  `optional cost.clues` → `discard_ongoing`; `extra on_reckoning`: `count
  card_tokens elder` → `remove_assets_by_cost min_cost=$ctx.elders` →
  `discard_card_token elder` → `count` → `if ctx_equals left "0"` →
  `discard_ongoing`.
- 3023 (правка) — `count what=gates symbol=omen` вынесен из
  `for_each_investigator` (см. выше).

**Тесты (+39, всего 1162 OK):** `test_effects.py` — `MythosRemainingOpsTests`
(18: set_omen ×3, discard_ongoing select ×3, резерв ×2,
return_solved_mystery, set_doom ×2, remove_assets_by_cost, joint ×2,
for_each_investigator ×2, close_gate_ends_rumor ×2); `test_mythos.py` —
`MythosTextMarkupTests` (21: 3007 ×3, 3011 ×2, 3021 ×2, 3022 ×2, 3026 ×2,
3030 ×2, 3044 ×2, 3046 ×3, 3048 ×3) + `EXT_IDS` дополнены 9 картами;
`test_markup_smoke.py` — обработка `pending kind="omen"/"ongoing"`.
`mark_effects --validate`: 217 карт, 0 ошибок; разметка применена к БД;
`manage.py check` чистый; авто-smoke зелёный.

Документация: `docs/effects.md` (новые операции, `optional.joint`,
`pending kind="omen"/"ongoing"`, пассивка `close_gate_ends_rumor`,
`resolve_encounter.force`, `for_each_investigator` + локация сыщика),
`docs/backlog.md` («Разметка Мифа (core): отложенное закрыто» — Миф core
51/51), `docs/HANDOFF.md` (блок 18, следующий шаг — Миф других дополнений
или листы Древнего/тайны/слухи и т.д.).

### Сессия 16.12.2026 (продолжение-28) — enum `CardTokenKind` (виды жетонов на карте)

Виды жетонов на активной карте Мифа / личной истории дублировались: кортеж
`ongoing.CARD_TOKEN_KINDS = ("clue", "elder", "health", "sanity", "monster")`,
кортеж `personal.TOKEN_KINDS = ("clue", "elder", "health", "sanity")` и
четыре `Literal["clue", "elder", "health", "sanity", "monster"]` в
`effect_models.py` (`PlaceCardTokenStep`, `DiscardCardTokenStep`,
`CountStep`, `CardTokensAtLeastCondition`). Любое расширение (монстр — 3046,
собранность — 4450) требовало правок в 6 местах.

Сделано:

- `state_models.CardTokenKind(str, Enum)` — единый источник: `clue`,
  `elder`, `health`, `sanity`, `monster`, `focus`; рядом
  `state_models.CARD_TOKEN_KINDS = tuple(k.value for k in CardTokenKind)`.
- В `CardTokens` добавлено поле `focus: int = 0` (жетоны собранности на
  карте — 4450–4452 «Исследовать руины»: «положите 1 жетон собранности на
  эту карту»; раньше поле отсутствовало — `extra="allow"` молча принимал
  его, но `getattr` в `ongoing.add_card_tokens` падал бы). Тест
  `CardTokenKindTests.test_enum_values_are_card_tokens_fields` сверяет
  значения enum с полями `CardTokens`.
- `ongoing.CARD_TOKEN_KINDS` — импорт из `state_models` (без своего
  кортежа); `ongoing._token_field` нормализует вид через
  `CardTokenKind(kind).value` (неизвестный — `ValueError`);
  `personal.TOKEN_KINDS = state_models.CARD_TOKEN_KINDS`, `personal._check_kind`
  так же нормализует (личные истории теперь принимают и `monster`/`focus` —
  модель жетонов та же `CardTokens`).
- В `effect_models.py` четыре `Literal[...]` заменены на
  `kind: CardTokenKind = CardTokenKind.CLUE` / `.ELDER` (конфиг `StepBase`/
  `ConditionBase` — `use_enum_values=True`, так что в разметке/логах
  остаются строки; JSON-формат `Game.state` и `Card.effect` не меняется).
- `docs/effects.md`: строка `place_card_token` — список видов жетонов
  ссылается на enum `CardTokenKind` (+ `focus`).

**Тесты (+5, всего 1167 OK):** `test_state_models.py` —
`CardTokenKindTests` (значения enum = поля `CardTokens`, `ongoing`/`personal`
используют тот же список, `focus` — жетон карты, неизвестный вид —
`ValueError`, DSL принимает `focus` и отвергает мусор).
`manage.py check` чистый, `mark_effects --validate`: 217 карт, 0 ошибок.

### Сессия 16.12.2026 (продолжение-29) — разметка Мифа других дополнений: fl (6/6) + `surge`/`draw_mythos`

**Сделано:** начата разметка Мифа других дополнений. Первым закрыт
малый набор «Забытые тайны» (fl) — все 6 карт Мифа (`data/effects/fl.json`):
- 3052 «Жажда странствий» — `for_each_investigator` → `location_has_gate`
  → проверка Воли −2; провал → `gain_condition code="lost_in_time"`.
- 3053 «Доведённый до безумия» — `for_each_investigator` → `discard_items
  select` (активы, subtype «Союзник») → `count items` → `lose sanity` →
  `if ctx_at_least(lost_sanity, 1)` → состояние «Безумие» (как 3016/3018;
  пустой выбор = отказ).
- 3054 «Зло никогда не спит» — `op=draw_mythos`.
- 3055 «Испорченное продовольствие» — `optional` (цена-выбор: взять
  «Отравление» `code="poisoning"`, `else` → потеря 3 здоровья).
- 3056 «Белый корабль» (слух, локация 18 — парсится из текста) —
  `on_encounter`: проверка Внимания → `count investigators half` →
  `optional` (цена в уликах) → `discard_ongoing` (по образцу 3047).
- 3057 «Призванные в наш мир» (слух, локация 10) — то же с проверкой
  Внимания −1; провал (`else`) → `op=surge` (наплыв в эту локацию).

**Новые механики:**
- `mythos.surge_in_location(game, location, rng=None)` — наплыв монстров
  по памятке фазы Мифа (`mythos_scaling`) в ОДНУ локацию; врата не
  открываются; у каждого монстра `on_spawn`. `op=surge` (`SurgeStep`,
  `SurgeLog`): с `location` — `surge_in_location`, без локации — обычный
  `monster_surge` по вратам знамения; локация по умолчанию — `ctx.location`.
- `op=draw_mythos` (`DrawMythosStep`, `DrawMythosLog`): «вытяните и
  разыграйте следующую карту Мифов» — `mythos.resolve_mythos` целиком
  (символы + текст); пустая колода — шаг пропускается, причина в
  `DrawMythosLog.error`; ошибки вложенного эффекта тоже пишутся в `error`.
- `docs/effects.md`: строки `surge` (таблица «Монстры и поле») и
  `draw_mythos` (рядом с `advance_omen`).
- Авто-smoke: `fl` добавлен в `MARKUP_FILES` + `test_fl_smoke`.

**Замечание (техдолг, в backlog):** `optional` в СЕРЕДИНЕ цепочки шагов —
остаток цепочки выполняется СРАЗУ, до ответа игрока (`_stop_for_pending`
откладывает только `item`/`items`/`check_reroll`). Такие места есть в
core: 218 (`discard_self`), 828/830 (`flip_self`) после `optional`.
Поэтому 3053 размечена через `discard_items select`, а не `optional`.

**Тесты (+20, всего 1187 OK):** `test_mythos.py` —
`FlMythosMarkupTests` (13: 3052 ×3, 3053 ×2, 3054 ×2, 3055 ×2, 3056 ×2,
3057 ×2), `SurgeLocationTests` (4: масштаб по числу сыщиков, врата не
открываются, `op=surge` с локацией и без), `DrawMythosStepTests` (2:
розыгрыш следующей карты, пустая колода) + 1 smoke
(`test_fl_smoke`). Изменены тесты 3053 в процессе (сначала размечено
через `optional` — выяснилось ограничение движка).
`manage.py check` чистый, `mark_effects --validate`: 223 карты, 0 ошибок;
разметка применена к БД (`mark_effects --file fl.json`).

**Прогресс Мифа:** размечено 57 из 217 (core 51/51, fl 6/6). Осталось 160:
dl 22 (2 из 24), sr 20, soc 24, cir 24, utp 22, mom 26, mon 20.

### Сессия 16.12.2026 (продолжение-30) — механики блока 21 + разметка Мифа dl (22 из 24)

**Разметка (`data/effects/dl.json` — 26 карт).** Размечены 22 карты Мифа
«Мира грёз»: 3150–3157, 3159, 3160, 3162–3173 (3158 и 3161 были
размечены ранее). Отложены 2 карты (см. `docs/backlog.md`): 3154 «Вместе мы
выстоим» (нужна совместная трата здоровья) и 3166 «Нет пути назад» (в
данных парсера нет блоков эффектов по числу разгаданных тайн).

**Новые операции (`effects.py` OPS + `_op_*` + `_HANDLERS`, модели в
`effect_models.py`/`log_models.py`):**
- `discard_portals` (`DiscardPortalsStep`/`DiscardPortalsLog`): сбросить
  все порталы снов, число — в `ctx.<store_as>` (3162);
- `spawn_portal` (`SpawnPortalStep`/`SpawnPortalLog`): открыть `count`
  порталов (`portals.spawn_portal`, цели — свободные локации из
  `PORTAL_TARGETS`, 3162);
- `shuffle_gates` (`ShuffleGatesStep`/`ShuffleGatesLog`): перемешать
  стопку жетонов врат (`tokens.shuffle_gate_stack`, 3170);
- `gate_token_location` (`GateTokenLocationStep`/`GateTokenLocationLog`):
  локация верхнего жетона стопки врат → `ctx.<store_as>` (3172).

**Новые параметры существующих операций:**
- `count what="health"/"sanity"/"focus"` (текущее здоровье/рассудок,
  жетоны собранности; 3156/3163/3151);
- `discard_items all=true` — сбросить все подходящие предметы (3159);
- `choose_player condition` (фильтр кандидатов условием, 3153) и
  `most_items` (сыщик(и) с наибольшим числом карт-предметов; равенство —
  выбор игрока, 3159);
- `open_gate from_discard` + `count` (по умолчанию — врат по памятке
  фазы Мифа, `mythos.mythos_scaling`), жетоны берутся с верха сброса
  (`tokens.draw_gate_token_from_discard`, 3165); локация открытых врат —
  в `ctx.gate_location`; `OpenGateLog` дополнен `from_discard` и
  списками `locations`/`symbols`/`monster_token_ids`;
- `spawn_monster player_id` — локация сыщика, если `location` не задана
  (3167, `player_id: "$ctx.player_id"`).

**Новые условия:** `alone` (сыщик один в своей локации, 3164) и
`location_has_item` (у любого сыщика в локации есть предмет:
`location`/`item_type`/`card_id`/`name`/`subtype`, 3172 «Пентакль
планов»). `amount` в `ctx_at_least` и `card_tokens_at_least` теперь может
быть ссылкой `$ctx.*` (сравнение двух полей контекста, 3171).

**Контекст on_enter активных карт Мифа** (`ongoing.register_ongoing`):
`player_id` — ведущий сыщик (target `self` в 3163/3164), `location` —
локация слуха (3172 «в эту локацию»). В `EffectContext` добавлено поле
`gate_location`.

**Откаченная попытка:** сначала локацию ведущего клали в контекст
`on_mythos` (`resolve_mythos`) — это сломало `count what="gates"` без
локации (3023/3035: счёт пошёл только по локации ведущего). Откатано,
вместо этого — `spawn_monster player_id`.

**Тесты (+57, всего 1244 OK):** новый файл `tests/test_dl_mythos_markup.py`:
`DlMythosOpsTests` (18: count health/sanity/focus, lose-all-but-one,
`discard_items all`, `choose_player` condition ×2 и most_items ×2, `alone`,
`location_has_item`, `ctx_at_least`-ссылка, `gate_token_location` ×2,
`shuffle_gates`, `open_gate from_discard` ×3, `discard_portals` +
`spawn_portal`, `spawn_monster player_id`) и `DlMythosMarkupTests` (39:
3150 ×3, 3151 ×5, 3152 ×2, 3153 ×2, 3155, 3156, 3157, 3159, 3160 ×2,
3162, 3163 ×2, 3164 ×3, 3165, 3167, 3168, 3169 ×2, 3170 ×2, 3171 ×3,
3172 ×4, 3173). В авто-smoke `dl.json` проверяется целиком (26 карт).
`manage.py check` чистый, `mark_effects --validate`: 243 карты, 0 ошибок;
разметка применена к БД (`mark_effects --file dl.json`).

**Документация:** `docs/effects.md` — новые операции/параметры/условия;
`docs/backlog.md` — статус Мифа (79 из 217) и раздел про dl + отложенные
3154/3166.

**Прогресс Мифа:** размечено 79 из 217 (core 51/51, fl 6/6, dl 22/24).
Осталось 138: dl 2 (отложены), sr 20, soc 24, cir 24, utp 22, mom 26,
mon 20.

### Сессия 16.12.2026 (продолжение-31) — Миф «Таинственных руин» (sr,
20 карт) + механики блока 22

**Разметка sr:** `backend/data/effects/sr.json` — все 20 карт Мифа
«Таинственных руин» (3084–3103): 3084 «Мы все умрём!», 3085 «Взор
Гатаноа», 3086 «Разрушительная магия», 3087 «Чудеса света», 3088
«Несметная орда», 3089 «Ужасная правда», 3090 «Во зло или во благо»,
3091 «Цена успеха», 3092 «Необузданная магия», 3093 «Начало конца»
(процесс), 3094 «Таинственная энергия», 3095 «Коррумпированный бизнес»
(процесс), 3096 «Всё против вас» (процесс), 3097 «Путь праведности»,
3098 «Проблеск надежды», 3099 «Дальние закоулки планеты» (слух, 4 жетона
Древних), 3100 «Тщательно оберегаемые секреты» (слух, локация 21),
3101 «Старинные реликвии» (слух, 3 жетона), 3102 «Око бури» (слух,
Лондон, 4 жетона), 3103 «Вне времени» (слух, 4 жетона).

**Механики блока:**

- `lose_split` (`LoseSplitStep`/`LoseSplitLog`,
  `reactions.build_loss_split_pending`/`_resolve_loss_split`): потеря
  здоровья/рассудка В СУММЕ на выбор — `pending kind="loss_split"`,
  `amount`, ответ `choice={"health": X, "sanity": Y}` (X+Y=amount);
  в `PAUSING_KINDS` (3084 «Мы все умрём!», 3089 «Ужасная правда»).
- `lose.unpreventable` — «эту потерю здоровья нельзя предотвратить»:
  страж потерь/реакции не предлагаются (3085, 3103).
- `discard_clues` (`DiscardCluesStep`/`DiscardCluesLog`) + `pending
  kind="amount"` (`build_amount_pending`/`_resolve_amount`): «может
  сбросить сколько угодно своих улик» — выбор 0..N (3089).
- `count`: `magical` (только волшебное имущество: заклинания + признак
  «волшебный», 3086), `multiply` (3095: «по 2 рассудка за каждое
  соглашение»).
- `discard_items`: `magical`, `count` (выбрать РОВНО N —
  `PendingChoice.required_count`; кандидатов не больше нужного — сброс
  сразу), `card_ids` при `select` сужает кандидатов (3096), `store_as` +
  `store_item_type` (число сброшенных карт вида в ctx — 3086: doom за
  каждый сброшенный артефакт).
- `discard_reserve.max_cost` (3095: активы стоимостью ≤ 2).
- `shuffle_encounter_deck` (`ShuffleEncounterDeckStep`/Log): тасует
  неоткрытые карты колоды контактов, сброс не трогает (3087/3094/3101).
- `gain_item.store_as` (id полученной карты в ctx — 3096) + пассивка
  `artifact_to_weapon` (3103: `optional` — взять артефакт-оружие вместо
  артефакта; ветви помечаются `skip_passive`).
- Пассивка `acquire_successes` + pre-flight опция
  `passive:ongoing:<card_id>:acquire_successes`
  (`options._collect_acquire_successes`, `actions.do_acquire`): взять
  состояние «Договор» (`code="pact"`) ради +4 успехов к проверке
  приобретения (3095).
- `start_combat.all_in_location` (3088): бой с каждым монстром локации
  сыщика (по pending в очередь, `StartCombatLog.pending_ids`).
- `flip_all_spells` (`FlipAllSpellsStep`/Log, 3092): переворот всех
  заклинаний сыщика и розыгрыш эффектов НОВЫХ сторон (`on_play`) с
  `dice.OnesRng`; `flip_self` внутри стороны пропускается, `choose_player`
  выбирает себя (`EffectContext.spell_self_choice`).
- Триггеры: `on_gate_close` (3102), `on_encounter_resolved` (3099 — хук
  в `resolve_encounter`/`resolve_rumor_encounter`), `on_state_check`
  (`effect_hooks.apply_ongoing_checks`; 3093/3099/3101/3102/3103 —
  «если на этой карте нет жетонов Древних …» / «если на всех картах
  слухов нет жетонов …»); защита от рекурсии —
  `EffectContext.ongoing_check_active`, вызовы после операций с жетонами
  карт и `discard_ongoing`, при входе карты в игру и в `_resolve_ongoing`.
- `discard_elder_token place="ongoing" kind` (3093: «с карты слухов»).
- `EffectSide.encounter_areas` (3101: контакт слуха доступен в локациях
  экспедиции/руин — `encounters._rumor_available_at`).
- **Стартовые жетоны Древних слухов:** парсер (`parse_cards._parse_sides`)
  читает «Слух · жетонов Древних: N» → `data.sides[0].elder_tokens`;
  `ongoing.register_ongoing` кладёт их на карту до `on_enter`. Фикс
  парсера: `body_text` — из ВСЕХ абзацев `.body` (раньше только первый
  `<p>`; терялись абзацы 3094/3099/3100/3102/3103 и др.); sr/mythos.json
  перепарсен из сохранённых страниц, БД обновлена (`import_cards`).
- Техдолг блока 20 («`optional` в середине цепочки») ЗАКРЫТ: `optional`
  в `PAUSING_KINDS`, остаток цепочки дописывается в `pending.steps` и
  `pending.else_steps`; `_op_optional` привязывает шаги и `else` через
  `bind_continuation` (неразрешённые `$ctx.*` остаются ссылками — 3085
  `$ctx.health_now`, 3096 `$ctx.task1`). `_card_id_list` резолвит ссылки
  в списках (`card_ids: ["$ctx.task1", "$ctx.task2"]`).

**Ограничения (в `docs/backlog.md`):** 3088 — порядок боёв = порядок
выкладки (выбор порядка — открытый вопрос); 3092 — «ближайший» для
жетона/локации не автоматизирован (choose_* спрашивают игрока);
3093 — при нескольких слухах жетон снимается с первого с жетонами;
стартовые жетоны Древних — только у карт с `elder_tokens` в данных
(для core/dl/fl нужен перепарс); 3086 «половина» — вверх.

**Тесты (+44, всего 1288 OK):** новый файл `tests/test_sr_mythos_markup.py`
— `SrMythosOpsTests` (14: lose_split ×2, unpreventable, discard_clues,
count magical/multiply ×2, discard_items count/store ×2, discard_reserve
max_cost, shuffle_encounter_deck, gain_item store_as + ограниченный
discard, artifact_to_weapon ×2, start_combat all_in_location,
flip_all_spells) и `SrMythosMarkupTests` (29: 3084–3103); в авто-smoke
(`test_markup_smoke.py`) добавлен `sr.json` (+1 тест `test_sr_smoke`,
`MAX_PENDING_STEPS` поднят с 25 до 80 — 3088 в песочнице ставит бой с
каждым размеченным монстром в Аркхэме). `manage.py check` чистый,
`mark_effects --validate`: 263 карты, 0 ошибок; разметка применена к БД.

**Документация:** `docs/effects.md` — новые триггеры/операции/поля;
`docs/backlog.md` — статус Мифа (99 из 217), раздел sr и закрытый
техдолг; `docs/HANDOFF.md` — блок 22 и следующий шаг.

**Прогресс Мифа:** размечено 99 из 217 (core 51/51, fl 6/6, dl 22/24,
sr 20/20). Осталось 118: dl 2 (отложены), soc 24, cir 24, utp 22,
mom 26, mon 20.

### Сессия 16.12.2026 (продолжение-32) — dl 3154 «Вместе мы выстоим» +
совместная трата здоровья/рассудка (блок 23)

**Разметка 3154:** `dl.json` — 27 карт (добавлена 3154); по Мифу dl
**23 из 24**, отложена только 3166 «Нет пути назад». Текст карты перепарсен
(`data/cards/dl/mythos.json` — только 3154, из сохранённой страницы):
раньше в данных был лишь первый абзац (про здоровье), второй (про рассудок)
терялся — парсер блока 22 уже читает все абзацы `.body`; БД обновлена
(`import_cards`).

**Механика блока — совместная трата личных ресурсов:**

- `OptionalCost.health` / `OptionalCost.sanity` (`CostAmount`): цена
  `optional` здоровьем/рассудком. Без `joint` платит сам сыщик (0 →
  `defeated`); при `joint` — группа. Ссылки `$ctx.*` в этих полях
  разрешаются в `effects._resolve_cost` до проверки цены/записи pending.
- `OptionalStep.joint_exclude_self` + `PendingChoice.joint_exclude_self`:
  при `joint` отвечающий сыщик в оплате НЕ участвует — платят только
  «остальные» (3154: ведущий не скидывается; ответ даёт ведущий, т.к.
  `target: self`).
- `effects._joint_stat_pool(game, kind, exclude_player_id=...)` — общий
  запас здоровья/рассудка группы (выбывшие не платят); проверка цены в
  `_op_optional`: не хватает — сразу `else` («В противном случае»).
- `effects.pay_group_stat(game, kind, amount, first_player_id?,
  exclude_player_id?)` — оплата: первым `first_player_id` (если не
  исключён), затем остальные в порядке партии; каждый отдаёт сколько
  может до остатка долга; 0 → `defeated`; возвращает `LoseLog`-и,
  которые `_resolve_optional` дописывает в лог разрешения (логи оплаты
  теперь `list(log) + apply_steps(...)`, не перезаписываются).
- Разметка 3154: `count investigators` (N = [число сыщиков]) → `optional`
  (joint, `joint_exclude_self`, `cost.health: "$ctx.n_inv"`), отказ →
  `count health` → `lose` всего здоровья; затем отдельный `optional` для
  рассудка (отказ → `count sanity` → `lose` всего рассудка). Второй блок
  откладывается остатком цепочки (`optional` в `PAUSING_KINDS`),
  `$ctx.n_inv` подставляется `bind_continuation`.

**Ограничения (в `docs/backlog.md`):** распределение оплаты между
«остальными» детерминированное (порядок партии, «сколько может»), а не
выбор игроками, кто сколько тратит; потеря от оплаты — цена `optional`,
реакции `on_event` на неё не предлагаются (как и для улик/фокусов).

**Попутно:** в дев-БД при диагностике (`make_condition_cards` вне тестовой
БД) случайно появились 4 тестовые карты состояний 90000–90003 — удалены
точечным SQL (ORM-удаление упало из-за устаревшей схемы дев-БД:
`prelude_id`); в БД снова 2757 карт данных.

**Тесты (+7, всего 1295 OK):** `DlJointHealth3154Tests` в
`tests/test_dl_mythos_markup.py` — совместная оплата здоровья «остальными»
(исключение отвечающего), распределение между несколькими (0 → defeated),
нехватка → `else`, оплата рассудка, личная цена здоровьем, разметка 3154
(оплата остальными; отказ от здоровья → ведущий теряет всё здоровье,
затем рассудок оплачивают остальные). Авто-smoke покрывает 3154 через
`dl.json` (`test_dl_smoke`). `manage.py check` чистый,
`mark_effects --validate`: 264 карты, 0 ошибок; разметка применена к БД.

**Документация:** `docs/effects.md` (`optional`: цена `health`/`sanity`,
`joint`/`joint_exclude_self`, `bind_continuation`, пауза `optional` в
цепочке); `docs/backlog.md` — блок 23, статус Мифа 100 из 217 (dl 23/24);
`docs/HANDOFF.md` — блок 23 и следующий шаг.

**Прогресс Мифа:** размечено 100 из 217 (core 51/51, fl 6/6, dl 23/24,
sr 20/20). Осталось 117: dl 1 (отложена 3166), soc 24, cir 24, utp 22,
mom 26, mon 20.

### Сессия 16.12.2026 (продолжение-33) — приоритизация долга: реакции
на потерю в Мифе/контактах и трактовка 3154 (lose vs spend)

По вопросу после блока 23 (что будет, если у сыщика есть карта,
предотвращающая потерю рассудка, а он платит рассудком по 3154):
проверено — в коде конфликта нет (оплата в `pay_group_stat`/`_resolve_optional`
мимо `_op_lose`/`loss_guard`, реакции просто не предлагаются, двойного
срабатывания/рекурсии нет), но есть расхождение с правилами и общий
пробел движка:

- `loss_guard` прокидывается только в действиях (`do_special`/`do_rest`/
  `do_acquire` и др.) и в бою; в фазе Мифа и в фазе контактов реакции
  `on_event` на потерю не предлагаются вообще (не только у 3154).
- Справочник различает «теряет» и «тратит»: предотвращение не работает
  для «траты», «тратить» последнее нельзя; FAQ про «если не …» +
  предотвращение (актив «Виски»). 3154 — «потеряют» (потеря), значит
  предотвращение должно применяться; текущая реализация — упрощение
  «как цена». Обратно: `OptionalCost.health/sanity` без `joint` сейчас
  разрешает уйти в 0, а для «траты» это запрещено.
- Решили пока оставить, зафиксировать в бэклоге с приоритетом **P1**
  (высокий): `docs/backlog.md` — раздел «Реакции на потерю (`on_event`) в
  фазах Мифа и контактов + трактовка 3154 (lose vs spend)» (набросок
  решения: разделить spend/lose, `joint_lose` через `_op_lose`, прокинуть
  `loss_guard` в Миф и контакты, цепочка реакций на несколько целей,
  исключить «вне времени и пространства», тесты). Аналогичная пометка —
  в `docs/HANDOFF.md` («Следующий шаг») и в разделе 3154.

### Сессия 17.12.2026 (продолжение-34) — dl 3166 «Нет пути назад» (блок 24)
+ долг: неполная разметка 15 карт Мифа dl

**Разметка 3166:** `dl.json` — 28 карт (добавлена 3166), Миф dl **24 из
24**. Текст карты по числу разгаданных Тайн раньше не парсился (в данных
был только вводный абзац). Страница arkham.town перепарсена парсером
проекта (`scripts/parse_cards.parse_card`) — в `.body` три абзаца
`0+:/1+:/2+:`:

- 0+ — «Повысьте безысходность на 1» (`modify_doom` 1);
- 1+ — «Ведущий сыщик берёт состояние «Проклятие»» (`if
  mystery_at_least 1` → `gain_condition code="curse"`, в `on_mythos`
  `self` — ведущий сыщик);
- 2+ — «Каждый сыщик берёт состояние «Проклятие»» (`if
  mystery_at_least 2` → `for_each_investigator` → `gain_condition`).

Новых механик не потребовалось (`mystery_at_least` + `modify_doom` уже
были; `mystery_at_least` не требует сыщика — см. `evaluate_condition`).

**Найдено попутно (важно):** `backend/data/cards/dl/mythos.json` парсился
до фикса парсера блока 22 (все абзацы `.body`), поэтому у **16 из 24**
карт Мифа dl в данных хранился только первый абзац. Перепарсил все 24
карты (изменились 16: 3152, 3156–3159, 3161, 3162, 3165–3173), обновил
БД (`import_cards`; сам файл вне git — `backend/data/*` в `.gitignore`).
Разметка 15 из них (все, кроме 3166) описывает только первую часть
текста — заведён долг **P1** в `docs/backlog.md` («Долг: неполная
разметка 15 карт Мифа dl») со списком недостающих фрагментов и нужных
механик (совместный флаг «принял ли кто-то optional» для 3152,
`most_items` для заклинаний/улик 3159, условие «сброс врат пуст» 3165,
контакт слуха 3168, «жетонов Древних на карте нет» 3169–3173, пассивка
«вместо артефакта…» 3172, триггер движения знамения 3173 и др.).

**Тесты (+3, всего 1298 OK):** `DlNoWayBack3166Tests` в
`tests/test_dl_mythos_markup.py` — 0 тайн (только +1 безысходность),
1 тайна («Проклятие» только ведущему), 2 тайны («Проклятие» каждому; в
тестовой колоде состояний «Проклятие» одно — добавлен второй экземпляр
через `_condition_in_deck`). Авто-smoke (`test_dl_smoke`) покрывает 3166.
`manage.py check` чистый, `mark_effects --validate`: 265 карт, 0 ошибок;
разметка применена к БД.

**Документация:** `docs/backlog.md` — блок 24, статус Мифа 101 из 217
(dl 24/24), долг по 15 картам dl; `docs/HANDOFF.md` — блок 24 и
следующий шаг (доразметка 15 карт dl либо soc 24).

**Прогресс Мифа:** размечено 101 из 217 (core 51/51, fl 6/6, dl 24/24 с
долгом, sr 20/20). Осталось 116: soc 24, cir 24, utp 22, mom 26, mon 20.

