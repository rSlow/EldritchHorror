# HANDOFF — состояние работы

> Файл-эстафета для перехода в новый чат. Обновляется по ходу работы.
> В новом чате достаточно сказать: «прочитай docs/HANDOFF.md и продолжаем».
>
> **Важно:** подробные логи всех сессий, старые блоки «СДЕЛАНО» и
> хронология коммитов вынесены в `docs/HISTORY.md` (он большой — читать
> ТОЧЕЧНО). Здесь — только актуальное состояние, ключевые решения,
> правила игры, план и следующий шаг.

## Проект

Онлайн-реализация настолки «Древний ужас» (Eldritch Horror).
- **backend**: Django + django-ninja (REST) + Channels (WebSocket),
  PostgreSQL + Redis. Код: `backend/src/backend/apps/game/`.
- **frontend**: React + TS + Vite (в разработке).
- Данные карт спарсены с arkham.town (2757 карт, 12 дополнений).

Структура `apps/game/`:
- `engine/` — игровая логика: `state`, `state_models`, `actions`,
  `combat`, `effects`, `effect_models`, `effect_hooks`, `phases`,
  `encounters`, `mythos`, `mysteries`, `ancients`, `ongoing`,
  `adventures`, `personal`, `disasters`, `preludes`, `reactions`,
  `checks`, `options`, `dice`, `paths`, `world`, `tokens`, `traits`,
  `triggers`, `results`, `log_models`;
- корень — Django/HTTP-слой: `models.py`, `admin.py`, `api.py`,
  `services.py`, `consumers.py`;
- `tests/` — все тесты (`test_*.py`, `test_helpers.py`).

## Текущий статус (эстафета, 16.12.2026)

- Ветка `master`, **1298 тестов OK**, `manage.py check` чистый.
- Миф (core) **закрыт** (51/51 — блок 18); fl **6/6** (блок 20);
  dl **24 из 24** (блок 21 + 3154 в блоке 23 + 3166 в блоке 24; но у
  **15 карт dl разметка неполная** — данные парсера были усечены, долг в
  `docs/backlog.md`); sr **20/20** (блок 22 ниже). Размечено
  101 из 217 карт Мифа; осталось 116 (soc 24, cir 24, utp 22, mom 26,
  mon 20).
- Последний коммит `420e555` — dl 3166 «Нет пути назад» + блок 24 (долг: неполная
  разметка 15 карт dl); до него `3957441` — HANDOFF-хэш, `f30a734` —
  BACKLOG: P1 (реакции на потерю в
  Мифе/контактах + трактовка 3154 lose vs spend); перед ним `703d353` —
  разметка 3154 «Вместе мы выстоим» + механика совместной траты
  здоровья/рассудка (блок 23 ниже); перед ним
  `94f2750` — разметка Мифа sr + механики блока 22 (блок 22 ниже). До него `5ce8226`
  (правило фонового прогона тестов) и `04c8650`
  (HANDOFF-хэш). До них `63c18bd` — разметка Мифа dl + механики блока 21
  (блок 21 ниже). До него `f0c4cdc` — разметка Мифа fl +
  `surge`/`draw_mythos` (блок 20).
  До него `3ccf32e` — HANDOFF-хэш, `0ae8ad9` — enum `CardTokenKind`
  (виды жетонов на карте; блок 19 ниже). До него `79842d8` (16.12.2026) — механики и разметка
  последних 9 карт Мифа (блок 18, Миф core 51/51). До него: `9087003` — аудит
  «может» → строгий `optional` (3014/218/828/830); 
  `2928987` — механики блока 17 (`has_item` по
  подтипу, `reckoning.scope`/`ones`, `count.half`/`subtract`, `spend.clamp`,
  ссылки `$ctx.*` в цене `optional`, контакт слуха `kind="rumor:<id>"`,
  `set_expedition`, ведущий сыщик в контексте Расплаты) + разметка 10 карт
  Мифа (`core.json` — 143 карты, по core-Мифу 42/51). Отложенные 9 карт —
  `docs/backlog.md` (там же раздел «Экспедиции» — `set_expedition` есть).
  Предыдущие: `83e54bb` — мультивыбор предметов (32/51), разметка Мифа
  (части 1–2), `a98e16c` — 28 «Общих контактов» (48/48), `60643e6` —
  авто-smoke разметки, `6067e59` — MythosKind.
- Каркас (механики): блоки 1–8 сделаны (см. ниже); дальше — разметка
  контента. Мир грёз (dl): разметка завершена — 6 карт механик (блок 9)
  + 22 карты Мифа (блок 21) + 3154 (блок 23) + 3166 (блок 24), но у 15
  карт Мифа разметка неполная (долг в `docs/backlog.md`); перебросы кубиков
  переведены на СТРОГИЙ optional после броска (см. блок 9).

### Что сделано по блокам каркаса

1. **Тайны (Mysteries)** — `engine/mysteries.py`, `GameState.mystery_deck/
   mysteries/outcome`, DSL `advance_mystery`/`end_game` + условия, победа
   по числу тайн из листа Древнего (2/3/4), пробуждение → `is_final`,
   `services._apply_outcome` → `finished`; парсер текстов тайн
   (`tc--mystery`, 105 карт).
2. **Лист Древнего** — `engine/ancients.py` (`AncientSheet`, панель
   «Культисты» → статы монстра «Культист», `apply_cultist_panel`), жетоны
   Древних (`ElderTokensState`, `place_elder_token` и др.), триггеры
   `on_omen`/`on_doom`/`on_awakening`/`on_start`, Сизигия (поражение при
   doom=0).
3. **Слухи и Процессы** — `engine/ongoing.py` (локация слуха из текста,
   `on_enter`/`on_rest`/`on_acquire`/`on_gate_open`/`on_defeat`,
   `discard_ongoing`, жетоны на карте `CardTokens`, жетоны Древних на
   слухах `place="ongoing"`).
4. **Прелюдии / Приключения / Личные истории / Бедствия** —
   `engine/preludes.py` (`Game.prelude`, миграция 0004),
   `engine/adventures.py` (`state.adventures` — несколько одновременно),
   `engine/personal.py`, `engine/disasters.py` (`disaster_deck`,
   `destroyed_cities`, `EncounterDeck.DESTROYED`); парсер `tc--prelude`/
   `tc--adventure`/`tc--dossier`/`tc--disaster` (231 карта).
5. **Бой/монстры** — устойчивость (`Monster.physical/magical_resistance`
   из оборота карты), бонусы имущества (`inventory_combat_bonus`: один
   максимальный бонус + фильтр устойчивости: магическая — без заклинаний/
   волшебных вещей, физическая — только они), способности культиста из
   эффекта листа Древнего, `choose_monster.any_location`, `choose_location.
   max_distance`, `forbid_encounter`; размечены 3610/3602/3621.
6. **Блок 6 — операции DSL под разметку** — часть 1 сделана (15.12.2026):
   `count` + динамические `$ctx.*` (`Ref` строго `$...`), `advance_omen`,
   `reckoning`, `discard_gates`, `discard_defeated`, `discard_tickets`,
   `remove_encounter_cards`, спец-локации (`expedition`/`ruins`/`gate`) в
   `_board_location`. Часть 2 (15.12.2026): `replace_doom_increase` (3192 —
   страж в `_op_modify_doom`), `forbid_rest` (3024), `forbid_close_gate`
   (3040), `forbid_expedition` (3043), `search_ambush` (3100 + возобновление
   поискового контакта), `awaken_ancient`, `on_mythos_end`
   (`effect_hooks.apply_mythos_end`), Ми-го `adventure_instead_of_mystery`
   (приключение вместо тайны). Пассивные правила активных карт Мифа —
   `effect_hooks.ongoing_passive_steps`. **Блок 6 закрыт**. Подробности —
   `docs/HISTORY.md` («продолжение-9», «продолжение-10»).
7. **Блок 7 — мелочи** (15.12.2026): `LocationType`/`Phase` (str-enum в
   `state_models.py`, типизированы в DSL/`TurnState`/`WorldLocation`);
   переворот жетонов врат лицом вверх (`GateToken.face_up`) и порталы
   Мира грёз (`engine/portals.py`, `DreamPortal`, `spawn_portal`/
   `setup_portals`/`neighbors`/`path_type`, срез в `open_gate`, `do_move`,
   `do_local_move`, `nearest_location`); операции «посмотреть N
   верхних жетонов врат» (`op=look_gate_tokens`, `pending
   kind="gate_tokens"`, ответ `choice={"gate_tokens_top": [...],
   "gate_tokens_bottom": [...]}`) — для карт кроме Акачи — и «перевернуть
   верхние жетоны врат лицом вверх» (`op=reveal_gate_tokens`, `count`,
   `shuffle`); динамические
   «*»-статы культистов (Сизигия: жетоны на красном делении + 1; Ньярлат-
   хотеп: «ваши жетоны Древних»; `cultist_checks(game, player_id=...)`,
   пересчёт в `combat.fight_monster`). **Блок 7 закрыт**. Подробности —
   `docs/HISTORY.md` («продолжение-11»). **Хвост закрыт (15.12.2026):**
   bucket'ы инвентаря централизованы — `ITEM_BUCKETS`/`INVENTORY_BUCKETS`/
   `INVENTORY_ALL_BUCKETS` в `state_models.py` (рядом с `ITEM_CLASSES`),
   используются в `state`/`actions`/`effects`/`effect_hooks`/`reactions`;
   тесты `InventoryBucketTests` (`test_state_models.py`).
8. **Разметка контента — Мир грёз (dl), часть 1** (15.12.2026):
   `backend/data/effects/dl.json` — 328 «Предсказание будущего»
   (`on_acquire`: `look_gate_tokens` 3 + `discard_self`), 3158 «Предвестие
   катастрофы» (`on_mythos`: `reveal_gate_tokens`, `shuffle=True`), 3161
   «Миг просветления» (`on_mythos`: `reveal_gate_tokens`, 3 жетона);
   тесты `DreamlandsMarkupTests` (`test_portals.py`, 4). Отложены до
   механик: 4528, 4535, 955 — причины и нужные операции в
   `docs/backlog.md` («Разметка Мира грёз (dl): отложено до механик»).
   Подробности — `docs/HISTORY.md` («продолжение-13»).
9. **Строгий optional перебросов + механики и разметка Мира грёз (16.12.2026):**
   перебросы (способности «можете перебросить» и улики) — вопрос игроку
   ПОСЛЕ броска: `pending kind="check_reroll"` (`PendingCheck`/`CheckOffer`),
   отказ возможен, опции спрашиваются по очереди, цена в описании опции;
   `clue_rerolls` удалён из API/движка. Новые операции: `choose_effect`,
   `choose_gate` (+`discard_gates.location`, `$ctx.revealed_gate_symbol`,
   `look_gate_tokens.allow_single`), `reroll_dice` (строгий optional,
   `inventory_reroll_entries`), `reveal_other_condition` (955);
   `inventory_check_bonus` (бонусы имущества вне боя суммируются),
   `trigger="on_activate"` + `do_activate`/`services.activate_card`/
   `POST /games/{code}/activate` (не тратит действие, `activated_cards`);
   техдолг `source_card_id` закрыт (`effects._deferred_ids`). Дополнено
   (16.12.2026): опция переброса за собранность (`focus`, 1 жетон — 1
   кубик, любое число, `MAX_FOCUS`=2); «Долг» проверяется по коду
   (`state.has_condition_code`), состояние добавляется с именем карты;
   типы карт — через `Card.CardType` (enum расширен), состояния
   (blessing/curse, дубликаты, взаимная замена) — по `ConditionItem.code`
   (`meta.code`), имена — только fallback; тип карты Мифа — enum
   `traits.MythosKind` (`Событие`/`Процесс — слух`/`Процесс`); аудит
   остатков по имени/тексту (культист, устойчивость, DSL `has_condition`)
   — в `docs/HISTORY.md` («продолжение-16», «продолжение-17»).
   Размечены
   4528, 4535, 955 — `dl.json` (6 карт); тесты
   `test_dreamlands_mechanics.py` (29) + переписан `test_clue_rerolls.py`.
   Подробности — `docs/HISTORY.md` («продолжение-14»).
10. **Пилот разметки общих контактов (16.12.2026):** из 48 карт «Общий
   контакт» размечены 19 случайных (1201, 1202, 1203, 1206, 1207, 1208,
   1209, 1214, 1215, 1216, 1217, 1220, 1228, 1235, 1238, 1239, 1241,
   1243, 1246) — `core.json`; тесты
   `tests/test_general_contacts_markup.py` (20). Не размечена 1 карта —
   1218 (зона «Море», провал: «сбросьте 1 жетон улучшения» — нет
   операции снятия жетона улучшения на выбор игрока); причина и
   замечания (резерв-или-колода, `discard_item` по подтипу,
   `choose_location.steps`) — `docs/backlog.md` («Общие контакты: пилот
   разметки»). Подробности — `docs/HISTORY.md` («продолжение-18»).
   1218 размечена в блоке 11.

11. **Жетоны навыков `skill_tokens` (±1/±2) + `op=lose_improvement` +
   разметка 1218 (16.12.2026):** жетоны переведены с легаси
   `improvement_tokens: list[int]` на один знаковый двусторонний жетон на
   навык — `InvestigatorState.skill_tokens` (`{навык: +1/+2/−1/−2}`);
   временные модификаторы (`grant_action`) — `temp_skill_modifiers` (не
   жетоны); `skill_modifiers` — зеркало нетто (жетон + временный).
   Механика — `engine/skill_tokens.py`: `improve` (+1 за шаг, потолок +2),
   `worsen` (−1 за шаг; нельзя ниже значения 1 и сильнее −2),
   `lose_improvement` (смягчённо: «+2» → «+1», «+1» → сброс),
   `improvement_skills`, `sync_modifiers`; миграция старых партий один раз
   (`skill_tokens_migrated`). Новая операция `lose_improvement`
   (`LoseImprovementStep` + `LoseImprovementLog`, OPS/`_HANDLERS`): без
   `skill` — pending `kind="skill"` с `skill_action="lose"`, выбор
   навыка с жетоном улучшения. `improve_skill`, `modify_skill`,
   `reallocate_improvements` (Лола: тратится ровно величина жетона)
   переведены на `skill_tokens`. Размечена 1218 (все три зоны); тесты:
   `tests/test_skill_tokens.py` + 2 в `test_general_contacts_markup.py`.
   Всего **982 теста OK**, `mark_effects --validate`: 146 карт, ошибок 0.
   Подробности — `docs/HISTORY.md` («продолжение-19»).

12. **Авто-smoke разметки (16.12.2026):** `tests/test_markup_smoke.py` —
    каждая размеченная карта `core.json`/`dl.json`/`investigators.json`
    прогоняется в песочнице по всем сторонам/триггерам (контакты — по всем
    зонам) с rng 1 и 6; pending разрешаются автоматически, проверяется
    отсутствие `EffectError` и валидность `Game.state` по `state_models`.
    Песочница: все 2757 карт `data/cards` в БД, `build_initial_state`,
    компактные колоды, врата/улики, монстры-токены + «тренировочный»
    монстр. Ускорение: компактная колода состояний, без `Card` в
    `TestData`, `draw_condition` → один `in_bulk`. Всего **985 тестов OK**
    (прогон ~38с). Подробности — `docs/HISTORY.md` («продолжение-20»).

13. **Оставшиеся 28 «Общих контактов» + механики (16.12.2026):** все 48
    карт «Общий контакт» размечены (`core.json` — 109 карт). Механики:
    `spawn_monster.each_location` (`named_city` — именные города через
    `world.named_cities`, `city`/`wild`/`sea` — по типу, `gate` — с
    вратами; без карты/имени монстр тянется вслепую из колоды монстров),
    `move.random_location` (верхний жетон банка улик; пустой банк — выбор
    ведущего), цена `optional` жетонами ресурсов (`OptionalCost.resources`).
    +26 тестов (19 в `test_general_contacts_markup.py`, 7 в
    `test_effects.py`), всего **1011 тестов OK**, `mark_effects --validate`:
    174 карты, 0 ошибок; разметка применена к БД. Подробности —
    `docs/HISTORY.md` («продолжение-21»).

14. **Разметка карт Мифа (core), часть 1 (16.12.2026):** размечены 12
    карт (`core.json` — 121 карта): 3001, 3009, 3010, 3014, 3023, 3024,
    3034, 3035, 3036, 3037, 3038, 3040 — всего по core-Мифу 20 из 51.
    Впервые размечены пассивные правила активных карт (`trigger=passive`:
    3024 `forbid_rest`, 3040 `forbid_close_gate`; у 3024 ещё `on_reckoning`
    → `discard_ongoing`) и карта с `on_enter` (3034: `choose_player` →
    `delay`; Расплата — проверка Внимания в городе). +19 тестов (17 в
    `test_mythos.py`, 2 в `test_passive_rules.py`), всего **1030 тестов
    OK**, `mark_effects --validate`: 186 карт, 0 ошибок; разметка
    применена к БД. Отложенные 31 карта и нужные им механики —
    `docs/backlog.md` («Разметка Мифа (core): отложено до механик»).
    Подробности — `docs/HISTORY.md` («продолжение-22»).

15. **Разметка карт Мифа (core), часть 2 + механики (16.12.2026):**
    размечены ещё 9 карт (`core.json` — 130, по core-Мифу 29/51): 3004,
    3013, 3028, 3032, 3033, 3041, 3043, 3049, 3051. Механики:
    `heal_monster.all` (все монстры поля; `HealMonsterLog.token_ids`);
    `spawn_monster.each_location={"monster": "…"}` (локации с монстром);
    `discard_condition.select=true` → `pending kind="condition"`
    (`reactions.build_condition_pending`/`_resolve_condition`, `name` шага
    резолвится ссылкой); условие `conditions_at_least`; условие
    `omen_symbol_matches` + `ctx_equals.value`-ссылка; условие
    `encounter_deck_empty` (модель была — ветки в `evaluate_condition` не
    было); «паспорт» монстра в ctx (`monster_name`/`monster_epic`/
    `monster_toughness`/`monster_card_external_id`) — из `choose_monster` и
    при победе в бою (`combat._apply_defeat_effects`); `bind_deferred`
    сохраняет `$ctx.*` из `keep`; в on_mythos ctx — `omen_symbol`/
    `omen_index`. +30 тестов (16 `test_effects.py`, 13 `test_mythos.py`,
    1 `test_passive_rules.py`), всего **1060 тестов OK**,
    `mark_effects --validate`: 195 карт, 0 ошибок; разметка применена к
    БД. Отложенные 22 карты — `docs/backlog.md`. Подробности —
    `docs/HISTORY.md` («продолжение-23»).

16. **Мультивыбор предметов (`pending kind="items"`) + 3016/3018/3017
    (16.12.2026):** размечены ещё 3 карты (`core.json` — 133, по
    core-Мифу 32/51): 3016 «Бремя алчности», 3017 «Мир содрогается»,
    3018 «Предательская магия». Механики: `op=discard_items` (мультивыбор
    предметов: `select=true` → `pending kind="items"`, ответ
    `choice={"card_ids": [...]}`, пустой выбор допустим; без `select` —
    список `card_ids`), `kind="items"` в `CONTINUATION_KINDS`; `count
    what="items"` (`item_type`/`subtype`, без `item_type` — все
    карты-предметы, `ITEM_CARD_BUCKETS`); `lose` копит фактические потери
    в `ctx.lost_health`/`ctx.lost_sanity` + условие `ctx_at_least`
    (3018 → «Безумие»); `in_location`/`in_neighbor_location` понимают
    спец-жетоны (`expedition`, 3017); `bind_continuation` — в остатке
    цепочки после выбора неразрешившиеся `$ctx.*` остаются ссылками
    (`count` → `lose: "$ctx.remaining"`). +14 тестов (`DiscardItemsTests`
    в `test_effects.py` — 10; 4 в `test_mythos.py`), всего **1074 теста
    OK**, `mark_effects --validate`: 198 карт, 0 ошибок; разметка
    применена к БД. Отложенные 19 карт — `docs/backlog.md`. Подробности —
    `docs/HISTORY.md` («продолжение-24»).

17. **Механики блока 17 + разметка Мифа (core), часть 4 (16.12.2026):**
    размечены ещё 10 карт (`core.json` — 143, по core-Мифу 42/51): 3003,
    3006, 3020, 3025, 3027, 3031, 3042, 3045, 3047, 3050. Механики:
    `has_item.subtype` (3020/3031); `reckoning.scope` (`all`/`monsters`/
    `mythos`/`conditions`) + `ones` (`dice.OnesRng` — единицы на бросках,
    3025/3027), в `apply_reckoning` источники получают `player_id`
    ведущего; `count.half` (вверх) и `count.subtract` (3045); `spend.clamp`
    («сколько есть, но не больше N», 3003/3006); ссылки `$ctx.*` в цене
    `optional` (разрешаются до pending; `CostAmount` в `OptionalCost`);
    контакт самого слуха (`on_encounter` карты слуха,
    `kind="rumor:<card_id>"`, `available_encounters`/`resolve_rumor_encounter`,
    fallback `SPECIAL` для неразмеченных слухов); операция `set_expedition`
    (`SetExpeditionStep`/`SetExpeditionLog`); `SpendLog` хранит фактические
    суммы. +42 теста (22 `test_effects.py`, 7 `test_encounters.py`,
    13 `test_mythos.py`), всего **1116 тестов OK**, `mark_effects --validate`:
    208 карт, 0 ошибок; разметка применена к БД. Отложенные 9 карт —
    `docs/backlog.md`. Подробности — `docs/HISTORY.md` («продолжение-25»).
    **Аудит «может» → строгий `optional` (продолжение-26):** исправлены
    3014 (`optional` вокруг `choose_effect` — отказ возможен), 218
    (`optional` + `discard_condition select`), 828 (`optional` +
    `choose_monster epic=false` + `remove_monster`), 830 (оборот ошибочно
    повторял 828 — теперь `optional` + `restore 2/2`). Правило записано в
    `docs/effects.md` («Принципы»). +7 тестов (всего **1123**), подробности —
    `docs/HISTORY.md` («продолжение-26»).

18. **Механики блока 18 + разметка Мифа (core), часть 5 — Миф core
    ЗАКРЫТ (16.12.2026):** размечены последние 9 карт (`core.json` — 152,
    Миф core 51/51): 3007, 3011, 3021, 3022, 3026, 3030, 3044, 3046, 3048.
    Механики: `optional.joint` (совместная трата улик,
    `group_clue_count`/`pay_group_clues`); `return_solved_mystery`
    (`mysteries.return_solved_mystery`); `set_omen` + `pending kind="omen"`
    (выбор положения 0..3 без повышения безысходности); локация сыщика
    в `for_each_investigator` (3021; 3023 — счёт врат вынесен из цикла);
    `discard_ongoing.select` + `pending kind="ongoing"` (3022);
    `discard_reserve`/`fill_reserve` (3030); `close_gate_ends_rumor`
    + `resolve_encounter.force`/`ongoing_card_id` (3044; пассивки читаются
    и из `extra`); жетон карты `monster` + `set_doom` (3046);
    `remove_assets_by_cost` (3048). +39 тестов (18 `test_effects.py`,
    21 `test_mythos.py`), всего **1162 теста OK**, `mark_effects
    --validate`: 217 карт, 0 ошибок; разметка применена к БД. Подробности —
    `docs/HISTORY.md` («продолжение-27»).

19. **Виды жетонов на карте — enum `CardTokenKind` (16.12.2026):**
    `state_models.CardTokenKind` (`clue`/`elder`/`health`/`sanity`/
    `monster`/`focus`) + `state_models.CARD_TOKEN_KINDS` — единый источник
    вместо дублей (`ongoing.CARD_TOKEN_KINDS`, `personal.TOKEN_KINDS`,
    четыре `Literal[...]` в `effect_models.py`); в `CardTokens` добавлено
    поле `focus` (жетоны собранности на карте, 4450); `_token_field`/
    `_check_kind` нормализуют вид через enum. +5 тестов
    (`CardTokenKindTests`), всего **1167 тестов OK**. Подробности —
    `docs/HISTORY.md` («продолжение-28»).

20. **Разметка Мифа других дополнений: fl (6/6) + `surge`/`draw_mythos`
    (16.12.2026):** `backend/data/effects/fl.json` — все 6 карт Мифа
    «Забытых тайн» (3052–3057): 3052 (проверка Воли −2 в локации с
    вратами → `lost_in_time`), 3053 (сброс союзников `discard_items
    select` → рассудок за оставшихся → «Безумие»), 3054 (`draw_mythos`),
    3055 (`optional`: «Отравление» или −3 здоровья), 3056/3057 (слухи:
    проверка Внимания → половина [число сыщиков] улик за прекращение
    слуха; у 3057 провал → наплыв). Механики: `mythos.surge_in_location`
    + `op=surge` (`SurgeStep`/`SurgeLog`; без локации — обычный
    `monster_surge`), `op=draw_mythos` (`DrawMythosStep`/`DrawMythosLog`
    — розыгрыш следующей карты Мифа через `mythos.resolve_mythos`).
    Smoke: `fl` в `MARKUP_FILES` + `test_fl_smoke`. +20 тестов
    (`FlMythosMarkupTests` 13, `SurgeLocationTests` 4, `DrawMythosStepTests`
    2, smoke 1), всего **1187 тестов OK**, `mark_effects --validate`:
    223 карты, 0 ошибок; разметка применена к БД. Найдено ограничение:
    `optional` в середине цепочки не откладывает остаток (техдолг —
    `docs/backlog.md`). Подробности — `docs/HISTORY.md` («продолжение-29»).

21. **Разметка Мифа других дополнений: dl (22 из 24) + механики блока 21
    (16.12.2026):** `backend/data/effects/dl.json` — 26 карт: размечены
    3150–3157, 3159, 3160, 3162–3173 (3158/3161 были раньше). Отложены
    3154 «Вместе мы выстоим» (нужна совместная трата здоровья) и 3166
    «Нет пути назад» (текст эффектов по числу тайн не распарсен) —
    `docs/backlog.md` («Разметка Мифа других дополнений: dl»). Механики:
    `count what="health"/"sanity"/"focus"`; `discard_items all=true`;
    `choose_player condition`/`most_items`; условия `alone` и
    `location_has_item`; `amount`-ссылки `$ctx.*` в `ctx_at_least` и
    `card_tokens_at_least`; `open_gate from_discard` (+`count` по
    памятке; локация врат → `ctx.gate_location`); операции
    `discard_portals`/`spawn_portal`/`shuffle_gates`/`gate_token_location`;
    `spawn_monster player_id`; контекст `on_enter` активных карт Мифа
    (ведущий сыщик + локация слуха). Тесты: `tests/test_dl_mythos_markup.py`
    (57), всего **1244 теста OK**, `mark_effects --validate`: 243 карты,
    0 ошибок; разметка применена к БД. Подробности — `docs/HISTORY.md`
    («продолжение-30»).

22. **Разметка Мифа других дополнений: sr (20/20) + механики блока 22
    (16.12.2026):** `backend/data/effects/sr.json` — все 20 карт Мифа
    «Таинственных руин» (3084–3103). Механики: `lose_split` (потеря
    здоровья/рассудка на выбор, `pending kind="loss_split"`), `lose.unpreventable`,
    `discard_clues` (`pending kind="amount"` — сколько угодно улик),
    `count.magical/multiply`, `discard_items.magical/count/card_ids/
    store_as`, `discard_reserve.max_cost`, `shuffle_encounter_deck`,
    `gain_item.store_as`, пассивки `artifact_to_weapon` (3103) и
    `acquire_successes` (+ pre-flight опция в `options`/`do_acquire`, 3095),
    `start_combat.all_in_location` (3088), `flip_all_spells` (3092, единицы
    на бросках), `discard_elder_token.kind` (3093); триггеры `on_gate_close`,
    `on_encounter_resolved`, `on_state_check` (`apply_ongoing_checks`);
    `EffectSide.encounter_areas` (3101); авто-жетоны Древних слухов из
    `data.sides[0].elder_tokens` (парсер — фикс: `body_text` из всех абзацев).
    Закрыт техдолг «`optional` в середине цепочки» (+ `bind_continuation` в
    `_op_optional`). Тесты: `tests/test_sr_mythos_markup.py` (43),
    `test_sr_smoke` (smoke, `MAX_PENDING_STEPS` 80); всего **1288 тестов OK**,
    `mark_effects --validate`: 263 карты, 0 ошибок; разметка применена к БД.
    Ограничения (порядок боя 3088, «ближайший» для 3092, «с карты слухов»
    3093, перепарс core/dl/fl для elder_tokens) — `docs/backlog.md`.
    Подробности — `docs/HISTORY.md` («продолжение-31»).

23. **dl 3154 «Вместе мы выстоим» + совместная трата здоровья/рассудка
    (16.12.2026):** размечена 3154 (`dl.json` — 27 карт; dl Миф 23/24,
    отложена только 3166); текст 3154 перепарсен (два абзаца, второй —
    рассудок). Механика: `OptionalCost.health`/`sanity` (цена `optional`
    здоровьем/рассудком, `$ctx.*`-ссылки в `_resolve_cost`),
    `OptionalStep.joint_exclude_self` + `PendingChoice.joint_exclude_self`
    (при `joint` отвечающий не платит — платят «остальные»; доступность
    по общему запасу группы `effects._joint_stat_pool`),
    `effects.pay_group_stat` (совместная оплата: по порядку партии,
    «сколько может», 0 → `defeated`, `LoseLog` в лог разрешения).
    Разметка 3154: `count investigators` → `optional` (health) /
    `optional` (sanity), отказ → `count` + `lose` всего здоровья/рассудка.
    Ограничения: распределение оплаты детерминированное (не выбор
    игроков), реакции `on_event` на оплату не предлагаются.
    Тесты: `DlJointHealth3154Tests` (+7, `test_dl_mythos_markup.py`),
    всего **1295 тестов OK**, `mark_effects --validate`: 264 карты,
    0 ошибок; разметка применена к БД. Подробности — `docs/HISTORY.md`
    («продолжение-32»).

24. **dl 3166 «Нет пути назад» — Миф dl закрыт 24/24 (17.12.2026):**
    размечена 3166 (`dl.json` — 28 карт): `modify_doom` 1 →
    `if mystery_at_least 1` → «Проклятие» ведущему (`gain_condition
    code="curse"`, в `on_mythos` `self` — ведущий) → `if mystery_at_least 2`
    → `for_each_investigator` → «Проклятие» каждому. Новых механик не
    потребовалось. Текст 3166 перепарсен (`0+:/1+:/2+:`). **Найдено:**
    `data/cards/dl/mythos.json` был спарсен до фикса парсера блока 22 —
    у 16 из 24 карт Мифа dl потеряны вторые абзацы; данные перепарсены
    (`import_cards`), но у **15 карт разметка неполная** (кроме 3166) —
    список и нужные механики в `docs/backlog.md` («Долг: неполная
    разметка 15 карт Мифа dl», P1). Тесты: `DlNoWayBack3166Tests` (+3,
    `test_dl_mythos_markup.py`), всего **1298 тестов OK**,
    `mark_effects --validate`: 265 карт, 0 ошибок; разметка применена к
    БД. Подробности — `docs/HISTORY.md` («продолжение-34»).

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
- Улику можно потратить, чтобы перебросить один кубик. Любые перебросы
  («можете перебросить…», улики, собранность) — СТРОГИЙ optional ПОСЛЕ
  броска: сервер спрашивает игрока (`pending check_reroll`), отказ
  возможен. Количество кубиков (доп. кубики) определяется ДО броска.
- **Собранность**: 1 жетон — переброс 1 кубика в проверке; тратить можно
  любое число жетонов; одновременно не более 2 жетонов (`MAX_FOCUS`,
  `Inventory.add_focus`). Действие «Получение собранности» пока НЕ
  реализовано (см. `docs/backlog.md`).
- Состояния проверяются и по коду типа (`meta.code`, напр. `debt`):
  `state.has_condition_code` — «Долг» для ссуды ищется по коду, а не по
  имени карты; имя состояния берётся с карты (`draw_condition`).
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
- **Жетоны навыков**: один двусторонний жетон на навык (±1/±2);
  улучшение и ухудшение одного навыка нейтрализуют друг друга («+2»/
  «−2» = два «±1»); нельзя ухудшить ниже значения 1 и сильнее −2;
  улучшение — не выше +2. Хранилище: `skill_tokens` (навык → +1/+2/−1/−2),
  временные — `temp_skill_modifiers`, зеркало — `skill_modifiers`;
  `engine/skill_tokens.py`.
- **Заклинания**: не более одного экземпляра каждого; дубликат
  сбрасывается; обратную сторону не смотрят, пока эффект не позволит.

## Документация

- `docs/README.md` — обзор, архитектура, быстрый старт.
- `docs/api.md` — эндпоинты, JWT, WebSocket.
- `docs/data.md` — парсер карт, модели, импорт.
- `docs/game-logic.md` — лобби, колода мифов, пауза, порядок хода.
- `docs/phases.md` — **дизайн фаз** (раунд, действия, контакты, миф).
- `docs/effects.md` — DSL эффектов карт.
- `docs/backlog.md` — backlog и планы.
- `docs/HISTORY.md` — **архив сессий и подробностей** (читать точечно).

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

## Следующий шаг

- **Известный долг (P1, см. backlog):** реакции `on_event` на потерю не
  предлагаются в фазах Мифа и контактов (`loss_guard` — только действия/бой);
  в 3154 потеря трактуется как цена (`pay_group_stat` без реакций); для
  «траты» (`OptionalCost.health/sanity`) сейчас можно уйти в 0 (по правилам
  тратить последнее нельзя). Решить по-правильному: `docs/backlog.md`
  («Реакции на потерю (`on_event`) в фазах Мифа и контактов + трактовка
  3154 (lose vs spend)»), приоритет P1.
- **dl 3154 «Вместе мы выстоим» закрыта (16.12.2026, блок 23):**
  механика совместной траты здоровья/рассудка (`optional.joint_exclude_self`
  + цена `health`/`sanity`, `pay_group_stat`); см. блок 23 выше и
  `docs/backlog.md` («Разметка Мифа dl: 3154 …»).
- **«Таинственные руины» (sr) закрыт (16.12.2026):** 20/20 карт Мифа
  (`sr.json`), механики блока 22 (см. блок 22 выше, `docs/backlog.md`
  «Разметка Мифа других дополнений: sr»).
- **Мир грёз (dl) закрыт (16.12.2026):** механики 4528/4535/955 сделаны и
  размечены (`dl.json` — 6 карт), техдолг `source_card_id` закрыт; см.
  `docs/backlog.md` («Разметка Мира грёз (dl) — ВЫПОЛНЕНО»).
- **Перебросы — строгий optional везде (16.12.2026):** `check_reroll`
  (см. HANDOFF блок 9, `docs/effects.md`). `clue_rerolls` в API больше нет.
- **Общие контакты закрыты (16.12.2026):** 48/48 карт «Общий контакт»
  размечены (`core.json`), тесты `test_general_contacts_markup.py` +
  авто-smoke; новые механики — `spawn_monster.each_location`,
  `move.random_location`, `OptionalCost.resources` (см. блок 13).
- **Карты Мифа (core) — ЗАКРЫТО (16.12.2026):** размечено **51 из 51**
  (блоки 14–18). Механики последних 9 карт и подробности — блок 18 выше,
  `docs/backlog.md` («Разметка Мифа (core): отложенное закрыто»).
- **Карты Мифа (dl) — 24 из 24 (17.12.2026):** размечены 3150–3157, 3159,
  3160, 3162–3173 (блок 21), 3154 (блок 23) и 3166 (блок 24); **долг:**
  у 15 карт разметка неполная (усечённые данные парсера до фикса блока
  22) — `docs/backlog.md` («Долг: неполная разметка 15 карт Мифа dl»,
  P1).
- **Тесты разметки — гибрид (решение 16.12.2026):** детальный тест на
  каждую карту не пишем. Механика — юнит-тесты обязательно; сложные
  карты (ветвления, `choose_effect`, `optional`, pending, перебросы,
  новые ops) — детальные тесты через движок; простые — авто-smoke на все
  карты (`tests/test_markup_smoke.py` — СДЕЛАНО 16.12.2026); соответствие
  тексту — вычиткой. Детали — `docs/backlog.md` («Тесты разметки
  контента: гибрид + авто-smoke»).
1. **Разметка контента** (каркас блоков 1–7 готов): общие контакты
   (48/48 — готово), карты Мифа (core 51/51 — блок 18; fl 6/6 — блок 20;
   dl 24/24 — блок 21 + 3154 в блоке 23 + 3166 в блоке 24, но у 15 карт
   разметка неполная — долг; sr 20/20 — блок 22; осталось 116: soc 24,
   cir 24, utp 22, mom 26, mon 20),
   листы Древнего (17), тайны, слухи/процессы (69),
   прелюдии (41), приключения (56), личные истории (118), бедствия (16),
   монстры/эпические. Напоминание: новая операция — `effects.py` (OPS +
   `_op_*` + `_HANDLERS`), `effect_models.py` (Step + `STEP_MODELS`),
   `log_models.py` (Log + `LOG_MODELS`); условие — `CONDITION_MODELS` +
   `evaluate_condition`. Разметка — `backend/data/effects/*.json` +
   `manage.py mark_effects --validate`.
   **Следующий шаг:** Миф других дополнений — soc 24 (следующее
   дополнение; sr 20/20 закрыт в блоке 22, dl 24/24 — в блоках 23–24), cir 24,
   utp 22, mom 26, mon 20; либо доразметка 15 карт dl (долг P1:
   `docs/backlog.md` «Долг: неполная разметка 15 карт Мифа dl»), либо листы
   Древнего (17), тайны, слухи/процессы (69), прелюдии (41),
   приключения (56), личные истории (118), бедствия (16),
   монстры/эпические.

## ВАЖНО (окружение)

> **ОПИСАНИЕ КОМАНД (правило общения).** Перед КАЖДОЙ командой в
> инструменте — короткая фраза по-русски: что делаем и зачем (например,
> «посмотрю строки X–Y, чтобы понять формат»). Не запускать команды
> «молча» пачкой без пояснения — пользователю непонятно, зачем они.

> **ПЕРЕД КОММИТОМ (правило завершения блока, с 15.12.2026).** Завершая
> логический блок (тесты зелёные), перед `git commit`:
> 1) подробности сессии (что именно сделано, детали моделей/операций,
>    списки тестов, коммиты) дописать в `docs/HISTORY.md` отдельной
>    записью «### Сессия <дата> (продолжение-N) — <тема>»;
> 2) `docs/HANDOFF.md` держать компактным: статус, следующий шаг и 1–3
>    строки на блок + ссылка «подробности — docs/HISTORY.md»;
> 3) в конце ответа давать готовое **сообщение для нового чата**
>    («прочитай docs/HANDOFF.md и делаем <блок>»).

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
- **Правила Cline: `.clinerules` в корне.** Cline подхватывает их
  автоматически: старт с HANDOFF, НЕ сканировать репозиторий, точечные
  чтения (grep/sed), бюджет разведки ≤ 10–15 вызовов, русский язык,
  команды с пояснением, порядок добавления DSL-операций/тестов.
- **Переход в новый чат.** Примерно каждые ~100 сообщений (или когда
  контекст раздувается) переходим в новый чат: сначала обновить этот
  HANDOFF (статус, следующий шаг, незакоммиченное), затем в новом чате
  сказать «прочитай docs/HANDOFF.md и делаем <блок>».
- **БЫСТРЫЙ ПРОГОН КОНТЕКСТА (важно!).** В начале чата НЕ делать много
  мелких запросов (read_file/ls/grep по одному) и НЕ сканировать проект —
  это раздувает чат (в прошлом чате ушло ~40 сообщений только на
  контекст). Вместо этого:
  - читать HANDOFF одним `read_file` (он компактный); `docs/HISTORY.md`
    не читать (он в `.clineignore`), большие доки (`backlog`, `effects`,
    `phases`, `data`) — точечно (`grep -n` + `sed -n`);
  - остальное собирать ОДНИМ-ДВУМЯ bash-скриптами: `git status`,
    `grep -n`, `sed -n` по нужным файлам, прогон тестов — всё в одной
    команде с `echo "=== ... ==="` разделителями;
  - крупные файлы смотреть точечно (`grep -n` + `sed -n 'A,Bp'`), а не
    целиком;
  - до первого изменения кода — ориентир ≤ 10–15 вызовов инструментов;
  - параллельные независимые read-only вызовы — в одном блоке.
- **ЯЗЫК ОБЩЕНИЯ — РУССКИЙ.** Новый чат ВСЕГДА начинается на английском
  (это дефолт модели) — это НЕ ошибка пользователя. С первой же реплики
  отвечай по-русски, даже если первое сообщение пользователя короткое
  или на английском. Весь диалог, комментарии в коде и документация —
  на русском.
- БД/Redis поднимаются через docker compose (db redis).
- **`.idea/` в `.gitignore`** (с 15.12.2026): настройки PyCharm не
  версионируются (`git rm -r --cached .idea`), IDE-файлы в `git status`
  больше не появляются (файлы на диске остаются).
- Тесты: cd backend && uv run python src/backend/manage.py test apps.game.
  - **Ускорено**: `manage.py test` автоматически использует
    `config.settings.test` (быстрый MD5-хешер паролей). Прогон был
    **~3с вместо ~90с** (было: PBKDF2 на каждого `create_user` в setUp);
    сейчас полный прогон **~50с** (1244 теста) — это БОЛЬШЕ таймаута
    инструмента (30с).
    Переопределить можно через `DJANGO_SETTINGS_MODULE`.
  - **Полный прогон — ТОЛЬКО В ФОНЕ** (иначе таймаут и пустой вывод):
    `cd backend && (uv run python src/backend/manage.py test apps.game
    --noinput > /tmp/eh_tests.log 2>&1; echo DONE >> /tmp/eh_tests.log) &`,
    затем `sleep 25; tail -c 1500 /tmp/eh_tests.log` (ждать `DONE` в хвосте).
    `--noinput` ОБЯЗАТЕЛЕН: после прерванного прогона остаётся тестовая БД,
    и без него `manage.py test` падает с `EOFError` на подтверждении
    удаления БД. Точечные прогоны (модуль/класс) — обычно, они быстрые.
