# HANDOFF — состояние работы

> Файл-эстафета для перехода в новый чат. Обновляется по ходу работы.
> В новом чате достаточно сказать: «прочитай docs/HANDOFF.md и продолжаем».

## Проект

Онлайн-реализация настолки «Древний ужас» (Eldritch Horror).
- **backend**: Django + django-ninja (REST) + Channels (WebSocket),
  PostgreSQL + Redis. Код: `backend/src/backend/apps/game/`.
- **frontend**: React + TS + Vite (в разработке).
- Данные карт спарсены с arkham.town (2757 карт, 12 дополнений).

Структура `apps/game/`:
- `engine/` — игровая логика: `state`, `state_models`, `actions`,
  `combat`, `effects`, `effect_models`, `effect_hooks`, `phases`,
  `encounters`, `mythos`, `reactions`, `dice`, `paths`, `world`,
  `triggers`, `results`, `log_models`;
- корень — Django/HTTP-слой: `models.py`, `admin.py`, `api.py`,
  `services.py`, `consumers.py`;
- `tests/` — все тесты (`test_*.py`, `test_helpers.py`).

## Текущий статус (эстафета, 15.12.2026)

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

## Ключевые решения (не менять без обсуждения)

- **Сервер авторитетен**: кубики бросает сервер, эффекты применяет сервер.
- **Полная автоматизация**: сервер знает эффекты карт (через DSL, Этап B).
- **Состояние в `Game.state` (JSON)** — партию можно ставить на паузу.
- **Порядок ходов из модели**: `Game.turn_order_mode` (join/manual/random),
  `Player.seat_order`, `Game.lead_investigator`. Не дублируем.
- **Бой с гибкими проверками**: у монстра `horror`/`damage` — объекты
  `{skill, modifier, amount}`, навык ЛЮБОЙ (не только Воля/Сила), может
  быть `null`.
- **Прогресс фаз** — в `Game.state["turn"]`:
  `{phase, active_player_id, actions_done, passed}`.
- **Отдых**: +1 здоровье И +1 рассудок (до максимума); опц. Мир грёз.
- **Обмен**: одно действие, любое число предметов; по умолчанию активы,
  билеты, улики; остальное — если свойство разрешает (Этап B).
- **Местное действие**: свойство ЛОКАЦИИ (не сыщика); любой сыщик в
  локации может выполнить; раз в раунд на сыщика (inv["local_actions_used"],
  сброс в next_round).
- **Данные — в pydantic-моделях.** Список моделей — ок
  (`list[AssetItem]`). «Словарь с моделями» — не ок: нужно понять, что
  это за сущность, и описать её моделью (например, `CardEffect` с
  полями `front`/`back` вместо `{"front": ..., "back": ...}`;
  `resume`/`cost` — отдельные модели, а не `dict`).
  **Исключение:** `dict` как *индекс для поиска по ключу* (hash-lookup)
  — ок; ключи типизировать (`dict[int, InvestigatorState]`,
  `dict[EncounterDeck, Deck]`). JSON-формат `Game.state` не меняется.
- **Докстринги** у новых функций/моделей — на русском (назначение,
  параметры, возврат), это хорошая практика проекта.

## Правила игры (ключевые, влияют на код)

Источник: arkham.town/eh/how-to-play и /eh/rules. Полный rulebook —
там же. Здесь — то, что важно для реализации.

### Проверки и кубики
- Кубиков = значение навыка (+ модификаторы от имущества/эффектов),
  **минимум 1**.
- **Успех — 5 или 6.** Хоть один успех — проверка пройдена.
- Улику можно потратить, чтобы перебросить один кубик.
- **Благословение** (Дар): успех на **4, 5, 6** (порог 4).
- **Проклятие** (Напасть): успех **только на 6** (порог 6).
- Благословение и Проклятие **взаимно заменяют** друг друга (взяв одно,
  сбрасываешь другое). Реализовано: `dice.roll_check(success_min=...)`,
  `effects.success_threshold(inv)`, `effects.MUTUALLY_EXCLUSIVE`.
- Бонусы от имущества применяются только при проверках, не меняют
  значение навыка.

### Раунд
- Три фазы по порядку: **Действия → Контакты → Миф**.
- Ходят от ведущего по часовой стрелке (по seat_order).
- В конце фазы Мифа ведущий может передать жетон ведущего.

### Фаза действий
- До **двух РАЗНЫХ** действий за ход; каждое действие — раз в раунд.
- Действие доводится до конца, прежде чем начать следующее.
- Задержанный сыщик не может действовать; в свою фазу действий вместо
  действий он «встаёт» (снимает задержание).
- **Приобретение активов**: только в городе без монстров; проверка
  Общения → успехи = «деньги»; «Долг» даёт +2 успеха (если его нет).
- **Отдых**: +1 здоровье И +1 рассудок (до максимума). Вход в Мир грёз:
  потратить 1 улику ИЛИ проверка Воли −1 → «Зачарованный лес».
- **Местное действие**: свойство ЛОКАЦИИ; любой сыщик в ней; раз в
  раунд на сыщика.
- **Местные пути**: перемещение без действия, раз в раунд на сыщика
  (задержанные — не могут).

### Фаза контактов
- Сначала бой со ВСЕМИ обычными монстрами в локации, затем со ВСЕМИ
  эпическими (в любом порядке на выбор).
- Бой с монстром: (1) свойства; (2) проверка ужаса (Воля) — недостача
  → потеря рассудка; (3) проверка ущерба (Сила) — недостача → потеря
  здоровья, каждый успех → рана монстру. Раны ≥ стойкость → побеждён.
- **Альтернативные проверки**: на жетоне монстра может быть другой
  навык вместо Воли/Силы — проходится он. Если проверка не указана —
  не проходится.
- **Оружие не складывается**: работает только самый сильный бонус.
- Победив всех монстров, можно вступить в другой контакт в локации.
- **Культисты Ми-го**: проверка Внимания; успех — побеждён, провал —
  бой кончается без проверки силы; стойкость 1.

### Фаза Мифа
- Ведущий тянет карту Мифа и выполняет **только шаги, символы которых
  есть на карте**: знамение / расплата / врата / наплыв / улики / текст.
- **Знамение**: сдвиг жетона; за каждые врата с тем же знаком +1 doom.
  Знаки по часовой стрелке: зелёный → синий → красный → синий.
- **Врата**: открыть (сколько на памятке); с каждыми приходит монстр.
  Если стопка и сброс врат пусты — вместо этого +1 doom.
- **Наплыв**: по символу карты Мифа — в каждой локации с вратами
  текущего знамения появляется N монстров; если подходящих врат нет —
  открыть 1 врата.
- **Улики**: выложить (сколько на памятке).
- Памятка (число игроков → врата / улики / наплыв):
  1–2 → 1/1/1; 3–4 → 1/2/2; 5–6 → 2/3/2; 7–8 → 2/4/3.
- **Текст**: Событие (разово, в сброс) / Слух / Процесс (остаётся).

### Безысходность (doom)
- Повышение → жетон к нулю; понижение → от нуля.
- Достиг нуля → **Древний пробуждается** (переворот листа, последняя
  тайна, новые правила поражения).
- После пробуждения doom **не может снижаться**.
- Побеждённые после пробуждения сыщики выбывают совсем.

### Прочее
- **Вне времени и пространства**: сыщик вне поля, не действует, на него
  не действуют эффекты; передаёт жетон ведущего; нельзя переместить.
- **Жетоны улучшений/ухудшений** навыка нейтрализуют друг друга; навык
  нельзя ухудшить ниже 1 и сильнее чем на −2.
- **Заклинания**: не более одного экземпляра каждого; дубликат
  сбрасывается; обратную сторону не смотрят, пока эффект не позволит.

## Документация

- `docs/README.md` — обзор, архитектура, быстрый старт.
- `docs/api.md` — эндпоинты, JWT, WebSocket.
- `docs/data.md` — парсер карт, модели, импорт.
- `docs/game-logic.md` — лобби, колода мифов, пауза, порядок хода.
- `docs/phases.md` — **дизайн фаз** (раунд, действия, контакты, миф).

## План реализации фаз

- **Этап A — фундамент (без эффектов карт):**
  - [x] `dice.py` — движок кубиков/проверок.
  - [x] `phases.py` — машина фаз/ходов (13 тестов).
  - [x] `actions.py` — фаза действий: Отдых, Приобретение активов,
        Обмен, Путешествие, Особое/Местное (20 тестов).
  - [x] `combat.py` — бой с монстрами: порядок обычные→эпические,
        гибкие проверки ужаса/ущерба, раны, победа при toughness;
        эпических нельзя убрать эффектом (только уроном) (9 тестов).
- **Этап B — эффекты карт:**
  - [x] `docs/effects.md` — дизайн DSL (триггеры, операции, условия).
  - [x] `effects.py` — движок: `apply_effect`, `apply_steps`,
        `validate_effect`, резолв `$ctx/$choice`, ~25 операций,
        условия, Благословение/Проклятие (порог успеха) (38 тестов).
  - [x] Поле `Card.effect` (JSON, отдельно от `data`) + миграция 0003.
  - [x] Двусторонние карты (front/back), `flip_self` переключает сторону.
  - [x] `mark_effects` — наложение разметки из `backend/data/effects/*.json`.
  - [x] `export_effects` — выгрузка разметки из БД в файлы.
  - [x] Админка: редактирование `Card.effect` с валидацией DSL,
        превью текста карты, фильтр «размечено/не размечено».
  - [x] Разметка 12 карт базовой игры (услуги, Иссушение, Благословение/
        Проклятие с оборотами).
  - [x] `effect_hooks.py` — мост «событие → эффект»; подключено к
        действиям/бою: отдых (on_rest), приобретение (on_acquire),
        бой (on_combat), Особое действие (on_play) (17 тестов).
  - [x] Откат карты: `flip_self(apply_back)` + `check_by_successes(
        use_ctx_successes)` — оборот по успехам лица («Иссушение»).
  - [x] Реактивные триггеры (`on_event`) в бою: pending reaction,
        `prevent_loss`, эндпоинт `/reaction` (10 тестов).
  - [x] Реакции вне боя: `loss_guard` в `effects._op_lose` (гибрид),
        `reactions.make_loss_guard` / `find_reactions_for_target`,
        `targets` (self/other/any), `services._resume_effect_loss`
        (7 тестов, всего 17 в test_reactions).
  - [x] Правила фазы контактов изучены (arkham.town `/eh/rules`),
        спецификация записана в `docs/phases.md` (боевые/небоевые
        контакты, типы по `meta.Вид`, условия доступа, составные).
  - [x] Этап 1 DSL: `roll_die`, `optional` (pending_choice),
        `grant_action` (заглушка), новые условия (см. docs/effects.md).
  - [x] Парсер контактов: разбор `div.tc` (городские `div.loc` → `zones`,
        составные `.pt/.ok/.bad` и `.tag/.tag.first/.tag.bad` → `parts`
        с метками Вступление/Успех/Провал). Перепарсены все 1184 контакта,
        БД обновлена. Текст теперь в `Card.data.sides[0]` (`zones`/`parts`).
  - [x] Парсер карты мира: `scripts/parse_world.py` -> `data/world.json`.
        4 поля (base/core, egypt/utp, dreamlands/dl, antarctica/mom),
        55 локаций с типом (city/wild/sea) и базовыми колодами контактов.
        Поля привязаны к дополнениям — при старте берём только включённые.
  - [x] Шаг 1 фазы контактов:
        - `world.py` — загрузка `data/world.json` с фильтром по дополнениям;
        - `state.py`: `EncounterDeck(str, Enum)` (код колоды + card_type),
          `build_encounter_decks` (перемешанные колоды, поисковые/особые —
          по Древнему), `build_initial_state` кладёт `world` и
          `encounter_decks` в state;
        - `encounters.py`: `pending_combat` (монстры в локации, обычные→
          эпические), `available_encounters` (базовые колоды локации +
          врата/улика/экспедиция/руины/слух; монстры блокируют небоевые),
          `is_encounter_available`;
        - тесты `test_encounters.py` (29 шт.).
  - [x] Шаг 2 фазы контактов:
        - `encounters.resolve_encounter` — вытягивание карты из колоды
          (при исчерпании — перетасовка), применение `on_encounter`
          (лицевая сторона), передача `location`/`zone`/`choice` в ctx;
          `_draw_card`, `_card_text` (текст по зоне);
        - `services.resolve_encounter` — проверка фазы контактов и хода,
          сохранение state, лог, broadcast;
        - эндпоинты `GET /games/{code}/encounters` (доступные + бой) и
          `POST /games/{code}/encounter` (розыгрыш);
        - тесты `ResolveEncounterTests` (11 шт., всего 40 в файле).
  - [x] `on_mythos` (фаза Мифа).
- **Этап C — фаза Мифа** (`mythos.py`): знамение, doom, врата, наплыв,
  улики, текст карты. [x] Готово.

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

## ВАЖНО (окружение)

> **ОПИСАНИЕ КОМАНД (правило общения).** Перед КАЖДОЙ командой в
> инструменте — короткая фраза по-русски: что делаем и зачем (например,
> «посмотрю строки X–Y, чтобы понять формат»). Не запускать команды
> «молча» пачкой без пояснения — пользователю непонятно, зачем они.

> ✅ **ПРОВЕРЕНО 13.12.2026 (Cline): инструмент `editor` ПИШЕТ НА ДИСК.**
> Создание и правка файлов (replace/insert) применяются к диску сразу —
> проверено на `/tmp/eh_write_test*.txt` и на `docs/backlog.md`
> (`git diff` показывает изменение). Старое правило «не пишет на диск»
> относилось к плагину Continue и здесь НЕ действует.
> Резервный способ (если editor недоступен) — heredoc ниже.

- **Резервный способ правки** (если editor недоступен или пишет в буфер):
  ```bash
  cd backend && python3 - <<'PYEOF'
  import io
  p = "src/backend/apps/game/engine/actions.py"
  s = io.open(p, encoding="utf-8").read()
  old = "..."   # точный фрагмент
  new = "..."   # замена
  assert old in s, "NOT FOUND"
  s = s.replace(old, new, 1)
  io.open(p, "w", encoding="utf-8").write(s)
  print("OK")
  PYEOF
  ```
  - heredoc `python3 - <<'PYEOF'` РАБОТАЕТ (в этом чате проверено).
  - `create_new_file` для НОВЫХ файлов пишет на диск нормально.
  - После ЛЮБОЙ правки проверяй: `grep -n "фрагмент" путь` — если пусто,
    правка не записалась.
  - Делай `assert old in s` перед replace: иначе молчаливая замена не
    сработает и файл запишется без изменений.
- **Переход в новый чат.** Примерно каждые ~100 сообщений (или когда
  контекст раздувается) переходим в новый чат: сначала обновить этот
  HANDOFF (статус, следующий шаг, незакоммиченное), затем в новом чате
  сказать «прочитай docs/HANDOFF.md и продолжаем».
- **БЫСТРЫЙ ПРОГОН КОНТЕКСТА (важно!).** В начале чата НЕ делать много
  мелких запросов (read_file/ls/grep по одному) — это раздувает чат
  (в прошлом чате ушло ~40 сообщений только на контекст). Вместо этого:
  - читать HANDOFF одним `read_file`;
  - остальное собирать ОДНИМ-ДВУМЯ bash-скриптами: `git status`,
    `ls`, `grep -n`, `sed -n` по нужным файлам, прогон тестов — всё в
    одной команде с `echo "=== ... ==="` разделителями;
  - крупные файлы смотреть точечно (`grep -n` + `sed -n 'A,Bp'`), а не
    целиком;
  - параллельные независимые read-only вызовы — в одном блоке.
- **ЯЗЫК ОБЩЕНИЯ — РУССКИЙ.** Новый чат ВСЕГДА начинается на английском
  (это дефолт модели) — это НЕ ошибка пользователя. С первой же реплики
  отвечай по-русски, даже если первое сообщение пользователя короткое
  или на английском. Весь диалог, комментарии в коде и документация —
  на русском.
- БД/Redis поднимаются через docker compose (db redis).
- Тесты: cd backend && uv run python src/backend/manage.py test apps.game.
  - **Ускорено**: `manage.py test` автоматически использует
    `config.settings.test` (быстрый MD5-хешер паролей). Прогон
    **~3с вместо ~90с** (было: PBKDF2 на каждого `create_user` в setUp).
    Переопределить можно через `DJANGO_SETTINGS_MODULE`.
