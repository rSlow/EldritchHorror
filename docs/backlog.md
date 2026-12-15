# Отложенные задачи (backlog)

> Идеи и рефакторинги, которые решили НЕ делать сейчас. Не забыть вернуться.

## Случайные локации: банк жетонов улик и стопка жетонов врат

**Статус:** ВЫПОЛНЕНО (14.12.2026, коммит `100b353`).

- **Модель**: обобщённый `Deck[T]`; `GameState.gate_deck: Deck[GateToken]`
  (стопка врат лицом вниз + сброс лицом вверх) и
  `GameState.clue_deck: Deck[ClueToken]` (банк улик + сброс);
  `Gate.token_location_id`, `ClueOnBoard.token_location_id`.
- **Данные**: `scripts/parse_token_components.py` → `data/tokens.json`
  (27 жетонов врат: локация/знак/дополнение — core 9, mom 6, utp 6,
  mon 3, dl 3; 55 жетонов улик — по одному на локацию карты мира).
- **Врата**: `mythos.open_gate(game, location=None)` — без локации тянет
  верхний жетон стопки (локация и знак с жетона; пустая стопка → сброс
  перемешивается в стопку; пусты оба → +1 doom). Закрытие врат
  возвращает жетон в сброс (`_op_close_gate`).
- **Улики**: `mythos.place_clues`/`effects.place_clue` тянут жетон из банка
  (лицо → локация; явная локация игнорирует лицо, но помнит его);
  при пустом банке и сбросе локацию выбирает ведущий
  (`pending kind="location"`); `mythos.random_location`; сброс/взятие/
  трата улик возвращают/переносят жетон (`pay_clues`, `discard_clue`,
  `take_clue`, `gain`).
- **Акачи**: `op=choose_gate_token` (`pending kind="gate_token"`) —
  посмотреть 2 верхних жетона и вернуть выбранный наверх, остальные под
  низ (при нехватке — сброс под низ стопки).
- **Публичный state**: стопка/банк отдаются как `remaining` + `discard`;
  лицо улики на поле скрыто.
- **Тесты**: `test_tokens.py` (19).

**Сделано (15.12.2026, блок 7):** переворот жетонов врат лицом вверх и
порталы Мира грёз (`engine/portals.py`, `GateToken.face_up`,
`reveal_gate_tokens`/`shuffle_gate_stack`/`rearrange_gate_tokens`), общая
операция «посмотреть N верхних жетонов» (`op=look_gate_tokens`, `pending
kind="gate_tokens"`) — для карт кроме Акачи (328 «Предсказание будущего»,
955 «Видения»), операция «перевернуть верхние жетоны врат лицом вверх»
(`op=reveal_gate_tokens`, `count`/`shuffle` — 3158, 3161, 4528, 4535);
публичный state отдаёт перевёрнутые жетоны в `revealed`.

Осталось (не критично, по мере разметки дополнений): учёт жетонов-«Задач»
из уникальной колоды (если понадобится).

## Разметка Мира грёз (dl) — ВЫПОЛНЕНО (16.12.2026)

**Статус:** ВЫПОЛНЕНО. Все 6 карт Мира грёз размечены в
`backend/data/effects/dl.json`: 328, 3158, 3161 (часть 1) + 4528
«Кодекс мифов», 4535 «Рэндольф Картер», 955 «Видения» (часть 2;
тесты `DreamlandsMarkupTests` в `test_portals.py` и
`tests/test_dreamlands_mechanics.py`, 29 шт.).

**Механики под 4528/4535/955 (сделано 16.12.2026):**
- `choose_effect` — выбор одного эффекта из вариантов (`pending
  kind="choose_effect"`, ответ `choice={"variant": N}`);
- `choose_gate` + `discard_gates.location` — выбор и сброс ОДНИХ
  открытых врат (фильтр по `symbol`, в т.ч. `$ctx.revealed_gate_symbol`);
- `reveal_gate_tokens` кладёт символ верхнего жетона в
  `ctx.revealed_gate_symbol`; `look_gate_tokens.allow_single` — вопрос и
  про один жетон (оборот 4535);
- `inventory_check_bonus` — бонусы имущества к НЕ-боевым проверкам
  (суммируются; `scope="combat"` вне боя игнорируется);
- `trigger="on_activate"` + `actions.do_activate` /
  `services.activate_card` / `POST /games/{code}/activate` — активная
  способность имущества «раз в раунд в фазу Действий» (НЕ тратит
  действие; `GameState.activated_cards`, сброс в `_reset_round_flags`);
- `reroll_dice` — «можете перебросить» как СТРОГИЙ optional ПОСЛЕ
  броска (`pending kind="check_reroll"`, `CheckOffer`, цена в описании);
- `reveal_other_condition` — пассивка 955 (оборот взятой карты другого
  сыщика → `flip_self(apply_back)`), `GainConditionLog.reveal_offers`;
- техдолг `source_card_id` закрыт: id-контекст (`source_card_id`,
  `ongoing_card_id`, `adventure_card_id`) пишется во все отложенные
  pending (`effects._deferred_ids`) и восстанавливается в `_resolve_*`.

**Перебросы — строгий optional везде (16.12.2026):** «можете перебросить»
и улики спрашиваются ПОСЛЕ броска (`pending kind="check_reroll"`),
отказ возможен (результат «как есть»); предварительное объявление
`clue_rerolls` удалено из API/движка (`dice.roll_check` остался
авто-помощником для тестов/утилит). Варианты перебросов спрашиваются
по очереди: после каждого переброса при промахе и оставшихся опциях
ставится новый вопрос. Подробности — `docs/effects.md` и
`docs/HISTORY.md` («продолжение-14»).

## Собранность (Focus): переброс кубиков — ВЫПОЛНЕНО; действие «Получение собранности» — осталось

**ВЫПОЛНЕНО (16.12.2026):** переброс за собранность — опция `focus` в
`pending check_reroll` (`checks._focus_offer`, `CheckOffer.kind="focus"`):
1 жетон — переброс 1 кубика, любое число жетонов (опция остаётся в
списке, пока жетоны есть; строгий optional после броска). Максимум
2 жетона собранности одновременно — `state_models.MAX_FOCUS`,
`Inventory.add_focus` обрезает до 2.

**Осталось:** действие «Получение собранности» (правило: «может
выполнить любой сыщик в любой локации: он получает один жетон
собранности») как действие фазы действий пока НЕ реализовано: есть
`gain focus` в эффектах, но нет `ACTION_FOCUS`/payload, валидации фазы,
API и тестов.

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

## Очередь отложенных выборов (`pending_choices`)

**Статус:** ВЫПОЛНЕНО (14.12.2026).

- В `Game.state` — `pending_choices: list[PendingChoice]`; голова очереди
  (индекс 0) — текущий ожидаемый выбор. `reactions.get_pending` —
  голова, `get_pending_queue` — вся очередь, `resolve` разрешает только
  голову (не-голова → ошибка «сначала разрешите предыдущий выбор»).
- Хранение/операции очереди — через `collections.deque` внутри
  хелперов (`_load_queue`/`_save_queue`), в JSON — список.
- `ambush`, `start_combat`, `optional`, `choose_location`, реакции
  (`loss_guard`) больше не пропускаются при существующем pending —
  встают в очередь.
- Пауза внутри активного боя (реакция `on_event` или выбор способности
  монстра, 3613) **заменяет** боевой pending на его месте в очереди
  (`replace_id`), сохраняя `victory_steps`/`otherwise_steps`; остальные
  ожидания остаются после.
- После возобновления боя новый выбор делается головой очереди и
  наследует исходы боя (`reactions.adopt_combat_pending`).
- `/fight` требует, чтобы голова была либо пуста, либо ожидаемым боем
  этого сыщика; бои из очереди разрешаются по одному (`remove_pending`).

Остаётся упрощение: если способность монстра приостановила контакт
выбором (3613, «сбросить союзника»), а игрок отказался, потеря
применяется сразу через `resume_after_reaction`; реакции карт на эту же
потерю не предлагаются.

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

## Каркас: оставшиеся механики (план, 15.12.2026)

**Решение:** сначала делаем весь каркас (механики), разметка контента
(контакты/мифы/предметы/сыщики/монстры/тайны) — потом, в
автоматическом/полуавтоматическом режиме (скрипты/LLM по текстам карт).

Оставшиеся блоки (в порядке приоритета; ≈ батчей по 10–15 мин):

1. ~~**Тайны (Mysteries) + победа/поражение + пробуждение Древнего**~~ —
   **СДЕЛАНО (15.12.2026)**: `engine/mysteries.py` (колода тайн Древнего,
   `init_mysteries`, `advance_mystery`, `on_awakening`), `GameState.
   mystery_deck/mysteries/outcome` (`MysteriesState`, `ActiveMystery`,
   `SolvedMysteryRef`), число тайн для победы из листа Древнего (3 по
   умолчанию, 4 — «Возрождение Старцев», 2 — Ньярлатхотеп/Хастур;
   `mysteries_required`), порог прогресса из разметки карты
   (`Card.effect["mystery_target"]`), DSL-операции `advance_mystery` /
   `end_game` и условия `mystery_at_least` / `mystery_progress_at_least` /
   `ancient_awakened`, `services._apply_outcome` (`finished` по
   `outcome`), скрытие порядка `mystery_deck` в публичном state;
   `test_mysteries.py` (30). Текст тайн парсится (`parse_cards.py`:
   `div.tc.tc--mystery` → `title`/`subtitle`/`flavor`/`text`, 105 карт
   перепарсены). Осталось: разметка карт тайн и особые Древние
   (Сизигия — 2 тайны/3 жетона → портал; Ми-го — приключение вместо
   новой тайны) — в блоке «Лист Древнего».
2. **Лист Древнего (17)** — **СДЕЛАНО базово (15.12.2026)**:
   `engine/ancients.py` (`AncientSheet`, `ancient_sheet`,
   `awakening_info`, `defeat_on_zero_doom`), панель «Культисты»
   (`apply_cultist_panel` — статы монстра «Культист» из листа Древнего
   в `_make_monster`/`spawn_monster`/`ambush`), жетоны Древних
   (`GameState.elder_tokens`/`ElderTokensState`: `omen`, `doom`,
   `locations`, `investigators`, `sheet_sanity`), триггеры листа
   `on_start`/`on_omen`/`on_doom`/`on_awakening` (+ `apply_ancient_start`
   в `start_game`), DSL-операции `place_elder_token`/
   `discard_elder_token`/`modify_sheet_tokens` и условия
   `elder_tokens_at_least`/`sheet_tokens_at_least`, динамическое
   `modify_doom.amount`, Сизигия — поражение при doom=0; `test_ancients`.
   Динамические «*»-статы культистов (15.12.2026, блок 7): Сизигия —
   ужас/стойкость = жетоны Древних на красном делении круга знамений + 1
   (`syzygy_bonus`, `red_omen_elder_tokens`); Ньярлатхотеп — ужас =
   «ваши жетоны Древних» у сражающегося сыщика (`cultist_checks(game,
   player_id=...)`, пересчёт в `combat.fight_monster`). Осталось: разметка
   17 листов (сетап/способности/тексты пробуждения), пробуждение Сизигии
   по 2 тайнам/3 жетонам (условие в разметке), жетоны Древних на слухах —
   в блоке «Слухи и Процессы».
3. **Слухи и Процессы** — **СДЕЛАНО базово (15.12.2026)**:
   `engine/ongoing.py` (`register_ongoing`/`discard_ongoing`/`count_ongoing`,
   `parse_rumor_location` — локация слуха из текста: «локация N» →
   `space-N`, названия по карте мира), `OngoingCard.tokens` (`CardTokens`:
   clue/elder/health/sanity), несколько активных карт одновременно
   (`rumors`/`processes` — списки), триггеры активных карт
   (`effect_hooks.apply_ongoing_trigger`): `on_enter` (вход в игру),
   `on_rest`, `on_acquire`, `on_gate_open`, `on_defeat`, `on_reckoning`;
   DSL `discard_ongoing`, `place_card_token`/`discard_card_token`,
   условия `ongoing_at_least`/`card_tokens_at_least`,
   `place="ongoing"` для жетонов Древних на слухах; `test_ongoing` (23).
   Осталось: разметка 69 карт (триггеры/условия/пассивные правила вроде
   «Сыщики не могут отдыхать», «Врата не могут быть закрыты»),
   «Когда должна повыситься безысходность…» (3192 — реакция на doom) и
   прерывание контактов (3100), динамические локации слухов (3101/3080).
4. **Прелюдии (41), Приключения (56), Личные истории (59×2), Бедствия
   (16) + разрушенные города** — **СДЕЛАНО базово (15.12.2026)**:
   парсер текстов (`tc--prelude`/`tc--adventure`/`tc--dossier`/
   `tc--disaster`, 231 карта перепарсена и импортирована);
   `engine/preludes.py` (`Game.prelude` + лобби `prelude_id`, `on_start`
   и триггеры `on_omen`/`on_doom`/`on_awakening`/`on_reckoning`);
   `engine/adventures.py` (`state.adventures: list[AdventureState]` —
   несколько одновременно; серии/этапы I–IV, `start/complete_adventure`,
   `set_adventure_location`, контакт в локации жетона);
   `engine/personal.py` (выдача по имени сыщика из листа, `resolve_
   personal_story`, жетоны на карте задания `scope="personal"`);
   `engine/disasters.py` (`disaster_deck` — 16 карт cir, `play_disaster`
   + `on_disaster`, `destroy_city` → `destroyed_cities`, `EncounterDeck.
   DESTROYED` вместо базовых контактов, город не считается городом);
   DSL-операции/условия (`city_destroyed`, `adventure_active`,
   `personal_story_resolved`); тесты `test_preludes/adventures/personal/
   disasters` (32). Осталось: разметка 231 карты (прелюдии/приключения/
   личные истории/бедствия), сюжетные связки (Ми-го: приключение вместо
   новой тайны; Сизигия: «Парад светил»), «уберите билеты/контакты в
   коробку» из текстов бедствий, пассивные правила личных историй.
5. **Бой/монстры** — **СДЕЛАНО базово (15.12.2026)**: устойчивость
   монстров (`state.monster_resistances`, `Monster.physical/magical_
   resistance` из оборота карты), бонусы имущества в бою
   (`effect_hooks.inventory_combat_bonus`: один максимальный бонус
   `bonus_dice` с `on_combat`, фильтр по устойчивости: магическая — без
   заклинаний/волшебных вещей, физическая — только они; перебросы как
   обычно), панель «Культисты» — способности культиста берутся из эффекта
   листа Древнего (`apply_monster_trigger`), операции `choose_monster.
   any_location`, `choose_location.max_distance`, `forbid_encounter`
   (`encounters_locked`, сброс при входе в фазу контактов/раунд),
   размечены `3602/3610/3621` в `core.json`; `test_combat_traits` (22).
   Осталось: разметка боевых способностей всех монстров и панелей
   культистов 17 Древних, динамические количества в текстах способностей.
   («*»-статы Сизигии/Ньярлатхотепа сделаны 15.12.2026 — см. п. 2 и
   `combat.fight_monster`.)
6. **Операции DSL под будущую разметку** — **СДЕЛАНО частично (15.12.2026)**:
   `count` (динамические количества: «сколько слухов/врат/травм …» →
   `$ctx.count` в `health`/`sanity`/`clues`/`focus`/`resources`/`count`/
   `amount`; `Ref` строго `$...`), `advance_omen` (в т.ч. против часовой),
   `reckoning` («дважды разыграйте [Расплату]»), `discard_gates(symbol?)`,
   `discard_defeated(remove?)`, `discard_tickets(transport?, target?)`,
   `remove_encounter_cards` (бедствие 6112), спец-локации `expedition`/
   `ruins`/`gate`/`gate:<знак>` в `_board_location` (`place_clue`,
   `spawn_monster`, `count`, `nearest_location`).
   **Часть 2 (15.12.2026):** `replace_doom_increase` (3192 — страж в
   `_op_modify_doom`), `forbid_rest` (3024 — `actions.do_rest`),
   `forbid_close_gate` (3040 — `_op_close_gate`), `forbid_expedition`
   (3043 — `encounters.available_encounters`), `search_ambush` (3100 —
   засада вместо поискового контакта + `resolve_encounter` после победы),
   `awaken_ancient` (Сизигия), `on_mythos_end` (`apply_mythos_end`),
   Ми-го: `adventure_instead_of_mystery` (приключение вместо тайны).
   **Блок 6 закрыт.**
7. **Мелочи** — **СДЕЛАНО (15.12.2026)**: `LocationType`/`Phase` enum
   (`state_models.py`, типизированы в DSL `effect_models.py`, сравнения
   `actions.py`/`disasters.py`), переворот жетонов врат и порталы Мира
   грёз (`engine/portals.py`), «посмотреть N верхних жетонов» кроме Акачи
   (`op=look_gate_tokens`), динамические «*»-статы культистов
   (Сизигия/Ньярлатхотеп — см. п. 2). Подробности — `docs/HISTORY.md`.
   **Блок 7 закрыт полностью (15.12.2026):** bucket'ы инвентаря
   централизованы — `ITEM_BUCKETS` / `INVENTORY_BUCKETS` /
   `INVENTORY_ALL_BUCKETS` в `state_models.py` (рядом с `ITEM_CLASSES`),
   используются в `state`/`actions`/`effects`/`effect_hooks`/`reactions`;
   тесты `InventoryBucketTests` (`test_state_models.py`).

## Тексты карт Мифа (`on_mythos`)

**Статус:** НАЧАТО (15.12.2026): размечены 8 карт core
(3002/3005/3008/3012/3015/3019/3029/3039) в `data/effects/core.json`.
Всего карт Мифа 217 (core 51: 36 Событий, 12 «Процесс — слух», 3 Процесса).

- В контексте текста `player_id` — **ведущий сыщик** (`resolve_mythos`),
  «Ведущий сыщик …» — `target: "self"`, «Каждый сыщик …» —
  `for_each_investigator` (выборы «можете» встают в очередь по одному на
  сыщика).
- Отложенные выборы работают в фазе Мифа (сервис `resolve_mythos` не
  трогает `pending_choices`; отвечают через `/reaction`).
- Активные слухи/процессы **смоделированы**: `ongoing.register_ongoing`
  (постановка на локацию, распарсенную из текста, `on_enter`),
  `effect_hooks.apply_ongoing_trigger` (`on_gate_open` и др.),
  `effect_hooks.ongoing_passive_steps` (пассивные правила),
  `apply_mythos_end` (`on_mythos_end`), `discard_ongoing`. См. блоки 3 и 6
  каркаса.
- ~~реакции на повышение безысходности (3192), пассивные правила активных
  карт (3024/3040/3043/3100), связки Ми-го и Сизигии~~ — СДЕЛАНО
  (15.12.2026, см. п.6 «Каркас: оставшиеся механики»).
- Уже есть в DSL (15.12.2026): `count` + `$ctx.count` (динамические
  количества), `advance_omen` (в т.ч. против часовой), `reckoning`,
  `discard_gates`, `discard_defeated`, `discard_tickets`,
  `remove_encounter_cards`, спец-локации `expedition`/`ruins`/`gate`,
  `replace_doom_increase`, `forbid_rest`, `forbid_close_gate`,
  `forbid_expedition`, `search_ambush`, `awaken_ancient`,
  `resolve_encounter`, `trigger: passive` активных карт Мифа и
  `trigger: on_mythos_end`.

## Колоды активов/артефактов/заклинаний/состояний и резерв

**Статус:** фазы 1–4 ВЫПОЛНЕНЫ (14.12.2026 — фазы 1–3; 15.12.2026 — фаза 4:
выбор карты из резерва, «Задачи» как обычный подтип, публичный state).

### Факты из данных (проверено)
- `Card.subtype` (из `meta["Признак"]`) содержит сырой признак:
  `"Вещь — Волшебная, Реликвия, Оружие"`, `"Союзник — Персонаж"`,
  `"Услуга — Командная"`, `"Безделушка — Волшебное"`, `"Ореол"`,
  `"Чары — Командные"`, `"Задача"`.
- `Card.cost` — цена актива (1–4); `Card.number` — копия заклинания.
- Заклинания: **Ореол / Чары / Ритуал** (+ «Командные»).
- Уникальные активы гетерогенны: 90 из 194 — «Задача» (личные задания).
- Состояния (231): все двусторонние, `meta.code` — 49 кодов;
  категории (meta.Признак): **Талант, Напасть, Безумие, Препятствие,
  Дар, Травма, Соглашение, Болезнь, Погоня, Воздействие, Ограничение,
  Сделка**. Уточнение: «Соглашение — Обычное» — это «Долг» (`debt`);
  «Соглашение» без приписки — `pact`/`dark_pact`/`funding`.
- **«Редкий» в данных отсутствует** — не выдумываем.
- Написания разнятся: «Волшебная/Волшебное/Волшебный»,
  «Командная/Командные», «Обычное» — нормализуем.

### Сделано (фаза 1)
- `engine/traits.py`: `parse_traits(raw) -> ItemTraits` — категория,
  нормализованные подтипы (`волшебный`, `реликвия`, `книга`, `оружие`,
  `эликсир`, `таро`, `персонаж`, `командный`, `обычный`, `дар`),
  флаги `ally/magical/team/relic/weapon/book/elixir/tarot/character`,
  `spell_kind`; константы `CONDITION_CATEGORIES`;
  тесты `test_traits.py` (10).

### Сделано (фаза 2)
- `Deck.discard`; хелперы `draw_deck_card` (верх/низ),
  `draw_deck_by_name` (колода → сброс), `return_card_to_deck`
  (двусторонние — в колоду, остальные — в сброс), `draw_item`,
  `refill_asset_reserve`.
- `GameState`: `asset_deck`, `artifact_deck`, `spell_deck`,
  `unique_deck`, `asset_reserve`; сборка при старте (`build_item_deck`,
  резерв 4), фильтр по включённым дополнениям.
- `gain_item` без id — из колоды (заклинания/состояния снизу, `name` —
  поиск); `discard_item` и `discard_self` возвращают карту в колоду/сброс.
- `do_acquire` — покупка ТОЛЬКО из резерва (сумма цен ≤ успехов),
  сброс карты резерва (`discard_reserve_id`), добор резерва в конце;
  результат содержит `reserve`/`discarded_reserve_id`.
- API: `/state` — публичный вид: колоды счётчиками (`remaining`) и
  открытым `discard`, без порядка карт (мифы — `mythos_remaining`);
  резерв открыт.
- Тесты: `test_decks` (8), `test_public_state` (3), DSL/acquire (9).

### Сделано (фаза 3, 14.12.2026)
- **`Deck` переработан**: теперь это «неоткрытые» + «сброс» —
  `{"cards": [...], "discard": [...]}` (без `index`). `cards[0]` — верх,
  `cards[-1]` — низ; `Deck.take_top/take_bottom/take_by_id/reshuffle`.
  Пустая колода сразу перетасовывается из сброса. Это убрало двусмысленность
  `index` (поиск мог вернуть уже вытянутую карту) и работает для всех
  колод: предметные, монстры, контакты.
- **Модели карт-предметов**: `CardItem` — база, наследники `AssetItem`,
  `UniqueItem`, `SpellItem`, `ArtifactItem`, `ConditionItem` (поле `kind`),
  фабрика `make_card_item(item_type, ...)`; корзины `Inventory` типизированы,
  добавлена `Inventory.uniques`; `uniques` в переборах (эффекты/реакции/
  хуки/обмен).
- **DSL-фильтры `gain_item`**: `subtype`, `spell_kind`
  (Ореол/Чары/Ритуал), `max_cost`, `from_reserve`; поиск «колода → сброс»,
  после найденной карты колода тасуется; явная карта забирается из
  колоды/сброса/резерва (без дубля), из резерва — с добором.
- **Дубликаты**: заклинание/состояние с уже имеющимся именем сбрасывается
  и тянется снова (лимит попыток по размеру колоды); если у сыщика все
  копии — карту не получает (`GainItemLog.skipped`).
- **Состояния по категориям**: `gain_condition.subtype`,
  `discard_condition.subtype`; случайные состояния — снизу колоды.
- **Уникальные активы**: отдельная колода `unique_deck` и корзина
  `Inventory.uniques`; «Задачи» случайно не выдаются (только явный
  `subtype`/карта); обмен типом `unique` разрешён по умолчанию; сброс —
  двусторонняя карта замешивается в колоду.
- **Факты из справочника (уникальные активы)**: двусторонние, копий может
  быть сколько угодно (в т.ч. одинаковых), считаются имуществом и
  обмениваются; «возьмите случайный актив» — только обычные активы.
- Размечен `3614` (Ми-го): `on_defeat` → `gain_item` артефакта.
- **Явная карта — строгий забор** (14.12.2026): `gain_item` по
  `card_id`/`card_external_id` ищет резерв → колоду → сброс; если конкретный
  экземпляр у другого сыщика, ищется другая копия по имени; если карты нет
  в доступе — не выдаётся (`GainItemLog.skipped`, `owner_player_id`,
  `card_name`). Убран «спавн» карты из воздуха. `discard_item` с явным
  id без карты не сбрасывает «последний попавшийся» (ссылка `$choice.*`
  без выбора сохраняет детерминированный запасной вариант).
  `from_reserve` разрешён только для `item_type: "asset"` (резерв — только
  обычные активы); не-активы из резерва не берутся даже при некорректном
  state.
- **Очередь `pending_choices`** (14.12.2026) — см. отдельный раздел;
  несколько выборов/боёв/реакций больше не теряются.
- Тесты: `test_decks` (+16: модель Deck, фильтры, резерв, уникальные,
  состояния, `from_reserve`, именованный актив из резерва),
  `test_effects` (+23: фильтры/состояния, enum’ы признаков, fallback тега,
  строгий явный gain/discard, две засады в очереди), `test_reactions`
  (+3: очередь optional, две реакции на потери, adopt исходов боя),
  `test_actions` (+1: тег «Долга»), `test_combat` (+4: 3614, очередь
  боёв, отказ `/fight` при чужом выборе, замена боевого pending в
  очереди), `test_starting_items` (+12: `on_start`, операции стартовых
  предметов, 59 листов, стартовые локации),
  `test_investigator_abilities` (+20: пассивки и действия Чарли/Боба,
  Дженни, core-пассивки и хуки проверок). Всего **567**.

### Правила (справочник)
- **Резерв**: 4 карты активов лицом вверх; при взятии/сбросе карты из
  резерва место сразу добирается верхней из колоды (но не во время
  действия «Приобретение активов»).
- **Приобретение активов**: проверка Общения; взять из резерва любое
  число карт суммой цены ≤ успехов; иначе — сбросить 1 карту из
  резерва; при монстре в локации нельзя.
- **Получение имущества**: случайная карта — верх колоды
  (заклинания/состояния/уникальные активы — **снизу**, двусторонние);
  дубликат заклинания/состояния сбрасывается и тянется снова (пока это
  возможно); по подтипу/имени — поиск в колоде, затем в сбросе, затем
  колода тасуется. Конкретная карта: колода → сброс → резерв; не найдена —
  не получает.
- **Сброс**: карта → сброс рядом с колодой; двусторонние
  (заклинания/состояния/уникальные активы) сразу замешиваются в колоду;
  пустая колода — перетасовать сброс.

### Сделано (фаза 4, 15.12.2026)
- **Выбор карты из резерва** (правило «Получение карты из резерва»:
  «берёт из резерва одну подходящую карту на свой выбор»):
  `gain_item` с `from_reserve` — несколько подходящих карт резерва →
  `pending kind="item"` (`options` — id карт, `choices` — названия/цены/
  признаки, ответ `/reaction` с `choice={"card_id": N}`); одна карта —
  берётся сразу; ни одной — `from_discard`/пропуск.
  `state.reserve_candidates`, `reactions.build_item_pending` /
  `_resolve_item` / `append_pending_steps`, `GainItemLog.pending/
  pending_id/options`, `services.resolve_reaction` (метка «выбор
  предмета»). Остаток цепочки эффекта после `gain_item` откладывается до
  ответа (`effects.apply_steps` → `_attach_continuation`).
- **«Задачи»** (`Card.subtype` = «Задача»): это обычный подтип (личное
  задание; 90 карт в уникальных активах и 7 в обычных активах, только в
  дополнениях). Проверено: ни в справочнике правил arkham.town, ни в
  текстах карт «Задачи» как отдельного правила/выдачи нет. Исключение
  `exclude_tasks` из случайных выдач убрано — «Задача» выпадает как
  обычная карта своей колоды; «выдача по Древнему/локации» из старой
  записи была домыслом и снята.
- **Публичный state**: корзина `uniques` у сыщика отдаётся как есть;
  `unique_deck` скрыт по порядку (`remaining` + открытый `discard`).
  Тесты: `test_reserve_choice.py` (7), обновлены `test_decks`
  («Задача» в случайной выдаче) и `test_public_state` (uniques).

### Что разблокирует
- `3614` «возьмите 1 артефакт» — СДЕЛАНО (разметка + добор из колоды);
- награды за победу; контакты «возьмите случайную вещь/заклинание/
  состояние-безумие»; `has_item` по подтипу (союзник/волшебное/оружие).

## Боевые способности монстров (проверки ужаса/ущерба)

**Статус:** механики ВЫПОЛНЕНЫ (14.12.2026 — автоматические способности;
15.12.2026 — выбор игрока и подтип «Союзник»); осталось — разметка монстров
дополнений по мере контента (механика это позволяет, см. ниже).

Сделано:
- триггеры `on_horror_fail`/`on_horror_success`/`on_damage_fail`/
  `on_damage_success` (до потери; `prevent_loss` уменьшает потерю),
  `on_health_lost`/`on_sanity_lost` (после потери и сохранения);
- `skip_damage` — пропуск проверки ущерба (`FightResult.skipped_damage`);
- `remove_monster` по успеху завершает бой победой (с `on_defeat`);
- `FightResult.ability_effects` / `CombatResumeResult.ability_effects`;
- **выбор игрока в способности** (3613): `optional` ставит
  `pending_choice` и приостанавливает бой (`resume` = `CombatResume`);
  согласие платит цену (`OptionalCost.subtype` — «актив-союзник») и
  снимает потерю (`prevent_loss`), отказ применяет потерю
  (`combat.resume_after_reaction`); `CardItem.subtype` +
  `traits.item_matches`;
- размечены core-монстры: 3608 (Паранойя), 3613 (Маньяк), 3625
  (Проклятие), 3627 (−1 здоровье), 3628 (пропуск Силы + лечение 2),
  3902 (пропуск Силы), 3904 (сброс актива).

Осталось:
- ~~**выбор игрока** (3613: «можете сбросить актив-союзника вместо потери
  здоровья»)~~ — ВЫПОЛНЕНО (14.12.2026): `optional` внутри способности
  ставит `pending_choice` и приостанавливает бой (`resume` = `CombatResume`),
  ответ — `/reaction`; при согласии цена (`OptionalCost.subtype`) платится
  и применяются шаги (`prevent_loss`), при отказе потеря применяется как
  обычно; в `core.json` размечен `3613`;
- ~~**подтип «Союзник»** у актива~~ — ВЫПОЛНЕНО: `CardItem.subtype`
  (сырой признак `Card.subtype`), фильтры — `traits.ItemTraits.matches` /
  `traits.item_matches`; `cost.subtype` в `optional`; 3904 можно уточнить
  таким же фильтром;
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

**Статус:** ВЫПОЛНЕНО (14.12.2026 — основная часть; 15.12.2026 — остаток):
- `EffectTrigger` — enum, все вызовы через него (`triggers.py`);
- `Skill(str, Enum)` — навыки в `state_models`; DSL (`check`,
  `modify_skill`, условие `skill_at_least`) и `MonsterCheck.skill`
  типизированы, опечатка — ошибка валидации (`use_enum_values` оставляет
  строки в JSON); `state.SKILL_NAMES` выводится из enum;
- `ConditionCode` — enum уже был; DSL `gain_condition.code` теперь
  `ConditionCode | None` (49 кодов, совпадает с данными);
- `Card.CardType` — расширен до реальных значений (добавлены `Монстр`,
  `Эпический монстр`, `Артефакт`, `Уникальный актив`); сравнения
  «эпический монстр» и фильтр `card_type="Монстр"` — через enum;
- **признаки предметов/состояний** (`traits.py`): `ItemCategory`,
  `ConditionCategory`, `SpellKind`, `ItemSubtype` + union `TraitTag`;
  DSL поля `subtype`/`spell_kind`/`cost.subtype` типизированы (значения
  русские — как в картах, опечатка/регистр — ошибка валидации);
  `ConditionItem.subtype` хранит тег, при пустом берётся из `Card`.

**Закрыто (15.12.2026):**
- `LocationType` (city/wild/sea) и `Phase` — str-enum в `state_models.py`,
  типизированы в DSL (`effect_models.py`), сравнения в `actions`/
  `disasters`/`WorldLocation`/`TurnState` (блок 7);
- словари bucket'ов централизованы: `ITEM_BUCKETS` / `INVENTORY_BUCKETS` /
  `INVENTORY_ALL_BUCKETS` в `state_models.py` (рядом с `ITEM_CLASSES`),
  используются в `state`/`actions`/`effects`/`effect_hooks`/`reactions`
  (было: 5 дублей кортежей/словарей).

Зоны контактов (`Город/Глушь/Море`) валидировать нельзя — это данные
карты (могут быть именами локаций).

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

**Статус:** ВЫПОЛНЕНО (14.12.2026): `backend/data/paths.json` (80 рёбер:
`local`/`path`/`train`/`ship`, базовое поле + боковые) + `engine/paths.py`
(`build_graph`, `neighbors`, `path_type`, `are_neighbors`,
`local_neighbors`, `shortest_path`). Используется в `actions.do_travel`
(соседство + тип пути, билеты поезда/корабля), `actions.do_local_move`
(местный путь без действия, раз в раунд), `effects` (`move_toward`,
`nearest_location`, условие соседства); порталы Мира грёз добавляются
поверх графа — `engine/portals.py` (`portal_edges`, `neighbors`,
`path_type`). Тесты — `test_paths.py`, `test_portals.py`, `TravelTests`.

Ниже — исходный дизайн (оставлен для истории).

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

## Пассивные свойства и стартовые предметы сыщиков

**Статус:** стартовые предметы — ВЫПОЛНЕНО (14.12.2026) для всех 59 сыщиков;
хук `passive` + Чарли Кейн, Боб Дженкинс, действие Дженни Барнс — ВЫПОЛНЕНО
(14.12.2026); core-пассивки 2/3/4/5/6/7/8/9/10/11 и core-действия
3/4/5/6/7/8/9/10/11/12 — ВЫПОЛНЕНО (14.12.2026); остальные
пассивки/действия — разметка по мере контента (механика `passive` и особых
действий готова).

### Сделано: стартовые предметы (`on_start`)

- Новый триггер `on_start` (`EffectTrigger.ON_START`), хук
  `effect_hooks.apply_start_effects` — вызывается в `start_game` после
  сборки state/колод; для каждого сыщика применяется эффект стороны 0
  его листа (`ctx.player_id`, `ctx.location`).
- Операции DSL: `gain_ticket` (билеты train/ship/airship/caravan),
  `improve_skill` (жетон улучшения, потолок +2; без `skill` — выбор
  навыка `pending_choice(kind="skill")`, ответ `/reaction` с
  `choice={"skill": ...}`), `gain`/`spend` с `resources` (жетоны
  ресурсов: `ResourceItem`, `Inventory.resources`).
- Правило «Получение определённой карты»: именованный актив сначала
  ищется в резерве, затем в колоде/сбросе (`draw_item(name=...)`).
- Скрипт `scripts/parse_starting_items.py` разбирает `starting_items`
  всех листов (13 паттернов) → `data/effects/investigators.json`
  (59 карт, один файл на листы сыщиков, чтобы дописывать пассивки).
- Стартовые локации: `«Токио, Япония» → tokyo`, `«(локация 8)» → space-8`
  (`state._parse_start_location`).
- Нюансы: «Голос Ра» на листе Мари → карта «Глас Ра» (алиас в скрипте);
  «Знай врага своего» на листе назван активом, а в данных — уникальный
  актив; «1 культист» → Культист базовой игры (3601) в стартовой локации;
  билеты airship/caravan хранятся, но маршруты для них в `paths` пока не
  реализованы (поездка — только train/ship).

### Сделано: хук `passive` и Чарли/Боб (14.12.2026)

- `effect_hooks.apply_investigator_passive` — применяет `trigger="passive"`
  стороны 0 листа сыщика; действия читают его лог.
- Операции: `modify_cost` (`amount`, `min`) — скидка в резерве;
  `acquire_gift` — право дарить купленные активы; `trade_anywhere` —
  обмен в любой локации; `grant_action` — реальная выдача доп. действия
  (`turn.granted_actions`, `phases.register_action` разрешает действие
  вне очереди, кредит тратится; `modifier` пока не применяется);
  `choose_player` (`pending kind="player"`, ответ `/reaction` с
  `choice={"player_id": ...}`).
- `do_acquire`: пассивки активного сыщика; `PurchasedItem.base_cost`
  (до скидки) / `cost` (фактическая) / `recipient_id`;
  `AcquirePayload.recipients` (card_id → player_id) — подарки Чарли;
  `on_acquire` подаренной карты срабатывает у получателя (и `discard_self`
  убирает из инвентаря получателя).
- `do_trade`: флаг `trade_anywhere` снимает требование одной локации.
- `do_special(card_id=None)`: особое действие с ЛИСТА сыщика
  (`trigger="on_play"` стороны 0, ограничение раз в раунд на компонент) —
  действие Чарли «другой сыщик совершает 1 доп. действие».
- Разметка Чарли (12), Боба (45) и Дженни (34) — `data/investigator_abilities.json`;
  `scripts/parse_starting_items.py` подмешивает её как `extra` в
  `data/effects/investigators.json` (59 карт, валидно).
- Упрощения: действие Боба «обмен в любой локации» реализовано как
  `trade_anywhere` в обычном действии «Обмен»; пассивки остальных
  сыщиков — backlog.
- **Core-пассивки и хуки проверок** (14.12.2026): операции `bonus_dice`
  (доп. кубики: любой/указанный навык, scope any/combat),
  `monster_check_cap` (ужас/ущерб монстра), `prevent_delay`,
  `double_improve`; условие `location_type`; фильтры
  `for_each_investigator` (`same_location`, `location_type`);
  `effect_hooks.investigator_check_bonus` (пассивки сыщиков в локации),
  `investigator_monster_caps`, `investigator_has_passive_op`; бонусы
  применены в `_op_check`/`do_acquire`/`do_rest`/`combat`; размечены
  core-сыщики: 2 Джим (бой +1 кубик; действие — лечение рассудка в
  локации), 3 Диана (ужас до 1), 5 Лео (+1 кубик в глуши), 6 Лили
  (улучшение дважды), 8 Марк (нельзя задержать), 10 Сайлас (+1 кубик в
  море), 11 Триш (действие: улика, если улик нет).
- **Core-действия, часть 2** (14.12.2026): операции `choose_monster`
  (`pending kind="monster"`, ответ `choice={"monster_token_id": N}`),
  `remove_monsters_in_location` (эпические пропускаются),
  `exchange_health_sanity` (`choice.source`/`choice.amount`),
  `choose_location` (`path_type` — соседи по типу пути, `any_location` —
  любая другая локация), `gain_item.from_discard` + `state.draw_from_discard`
  / `take_card_from_sources` + fallback для `$choice`-ссылки карты,
  `trade_anywhere.items` (виды, разрешённые на расстоянии),
  `monsters_in_location` (`name`/`gate_location`), `effects.bind_deferred`
  (привязка выбранного родительского выбора во вложенных pending).
  Размечены: **3 Диана** (сброс всех монстров / перенос культиста в любую
  локацию; «либо…либо…» через `optional`, ветка отказа = перенос),
  **4 Жаклин** (обмен уликами в любой локации — пассивка
  `trade_anywhere.items=["clue"]`; упрощение: через обычное действие
  «Обмен»), **5 Лео** (`check Общение` → союзник из резерва или сброса;
  `choice.card_id` — явный выбор), **6 Лили** (`exchange_health_sanity`),
  **8 Марк** (`lose health 1` + рана монстру через `choose_monster`),
  **9 Норман** (`optional cost.clues=2` → сброс монстра из локации с
  вратами), **10 Сайлас** (переход по `ship`-пути + доп. действие).
- **Core-пассивки, часть 3** (14.12.2026): `GameState.passive_uses`
  (ключи `<player_id>:<op>`, сброс в `_reset_round_flags`); **7 Лола** —
  действие `reallocate_improvements` и пассивка `bonus_dice.once_per_round`
  (+1 кубик в её локации); **4 Жаклин** — `clue_on_other_condition`
  (улика за чужое состояние, кроме «обычных»); **9 Норман** —
  `clue_to_sanity` + `effects.plan_clue_payment`/`pay_clues` (1 рассудок
  вместо недостающей улики; `spend`, цена `optional`, Мир грёз);
  **34 Дженни** — `remove_debt_once` (`notify_condition_gained`, в т.ч.
  ссуда в `do_acquire`); **1 Акачи** — `move_after_close_gate`
  (`EffectContext.encounter_kind == "otherworld"` →
  `optional`/`choose_location`).
- **Опции «можете»: pre-flight (вариант C)** (14.12.2026, коммит
  `40eb903`): `engine/options.py` — реестр провайдеров опций
  (`check_bonus`/`clue_to_sanity`), `PendingOption`/`PendingIntent`,
  `GameState.pending_intent`, `pending kind="confirm"` (ответ
  `choice={"selected": [...]}`). Сервисы откладывают действие/бой/контакт
  до ответов (`awaiting_choices`, затем `intent_result` в `/reaction`),
  передают выбранные `use_options` в проверки/оплату (булевы флаги
  убраны из API/payload); `optional` pending помнит `use_options`.
  Жаклин/Дженни — `pending optional` (`passive_op`, `reveal_card_id`);
  отказ не тратит «раз в раунд». Жетоны улучшений —
  `InvestigatorState.improvement_tokens` (1/2): `reallocate_improvements`
  тратит целые жетоны, «+2»-жетон не дробится. `discard_condition`
  возвращает карту в колоду. Тесты: `test_options.py` (7), обновлён
  `test_investigator_abilities`; всего **618 тестов OK**.
  Упрощения прошлой сессии сняты. Если понадобится вопрос буквально
  перед каждым броском — добавлять continuations (вариант B) поверх
  этого же реестра опций.
- **Перебросы уликами + пассивка Триш** (15.12.2026): единый менеджер
  проверок `engine/checks.py` (`perform_check` → `CheckOutcome`): бонусы
  пассивок, перебросы уликами (объявление игрока `clue_rerolls` — общий
  `ActionPayload`, `/combat`, `/encounter`; максимум ограничен уликами в
  руке; остановка, когда все кубики стали успехами), порог Благословения/
  Проклятия, списание улик (жетоны — в сброс банка) и сохранение сыщика.
  На него переведены `effects._op_check`/`_op_check_by_successes`,
  `do_rest` (Мир грёз), `do_acquire` (Общение), бой (`fight_monster`,
  `_continue_damage_phase`). `CheckSummary` переехала в `results.py` и
  стала базой боевых результатов (`HorrorCheckResult`/`DamageCheckResult`/
  `CombatCheckResult`) — `clues_spent` объявлено в одном месте; у логов
  `CheckLog`/`CheckBySuccessesLog` тоже есть `clues_spent`. Пассивка
  `clue_reroll` (`dice_per_clue=2`) + хук
  `investigator_clue_reroll_dice` (сыщики в локации актора, включая её
  саму), разметка Триш (11) в `investigator_abilities.json`,
  перегенерирован `data/effects/investigators.json`. `roll_die` (чистый
  d6, напр. `[Расплата]` «Благословения») — НЕ проверка, улики на него не
  тратятся. `CombatResume`/`PendingIntent` — поле `clue_rerolls` (перенос
  через паузу на реакцию/выбор и pre-flight). Тесты:
  `test_clue_rerolls.py` (28). Всего **665 тестов OK**.
- Осталось по core-сыщикам: все core-сыщики закрыты (пассивка Триш
  сделана); остальные 46 сыщиков — по мере разметки.
- **Как добавлять новые «можете»**: реакции на событие — шаги `optional` +
  `passive_op`/pending (или новые события движка); решения до проверки/
  оплаты — новый провайдер в `engine/options.py` + проверка
  `use_options` в соответствующем хуке; в API/payload ничего добавлять не
  нужно (`_action_needs` определяет нужные типы опций для намерения).

- **Дженни Барнс (34)** (14.12.2026): действие «Вы или другой сыщик в
  городской локации можете приобрести активы и получить +2 [Общение] во
  время этого действия» — `choose_player` (`exclude_self=false`,
  `location_type="city"`) → `grant_action` (`action="acquire"`,
  `skill="Общение"`, `modifier=2`). `TurnState.granted_actions` хранит
  `list[GrantedAction]` (count/action/skill/modifier); `peek_granted_action`
  + `register_action` расходуют подходящий кредит (в т.ч. активному
  сыщику сверх лимита), `perform_action` применяет временный модификатор
  навыка на время действия и откатывает его после. Пассивка Дженни про
  «Долг» (реакция на взятие состояния) пока не размечена.

Стартовые тексты (`Card.data["investigator"]["abilities"]`, только текстом):

- **Чарли Кейн (12, core):**
  - Действие: «Другой сыщик на ваш выбор может немедленно совершить
    1 дополнительное действие.»
  - «Приобретая активы, вы можете позволить другим сыщикам взять любые
    приобретённые вами карты.»
- **Боб Дженкинс (45, «Разрушенные города»):**
  - Действие: «Вы можете обменяться с другим сыщиком в любой локации
    любым числом вещей или безделушек.»
  - «Когда вы приобретаете активы, снизьте на 1 цену каждой карты в
    резерве (но не ниже 1).»

Проблемы (пассивки):
- Пассивки/действия остальных 57 сыщиков не размечены: `trigger="passive"`
  и `on_play` в `Card.effect` листов не заполнены и движком не вызываются
  (кроме Чарли/Боба). Всего 118 способностей: 59 «Действие:» + 59
  пассивных/прочих — размечать порциями (начинать с простых/базовых).
- `do_acquire`/`do_trade` читают лишь пассивки acquire-контекста;
  остальные хуки (`on_check`/`on_combat`/модификаторы бросков и т.п.) —
  по мере разметки.
- Особый старт Люка Робинсона («любая локация, в которой есть врата») —
  локация пока пустая, нужно правило выбора.

Предлагаемый дизайн:
1. **Хук пассивок сыщика**: пометки в `Card.effect` листа (сторона 0,
  `trigger="passive"`), а `actions` читает эффект и применяет модификатор
  по образцу `skip_damage` (операция → запись лога → действие читает).
2. **Боб**: операция `modify_cost` (`amount`, `min`) — `do_acquire`
  уменьшает цену каждой карты резерва (не ниже 1) на время его действия;
  в результате — базовая и итоговая цена.
3. **Чарли**: пассивный флаг `acquire_gift` — `do_acquire` принимает
  распределение купленных карт (`recipients: {card_id: player_id}`),
  проверяет, что получатели — сыщики партии; карта попадает сразу в
  инвентарь получателя (локация не ограничена — по тексту).
  **Решено:** `on_acquire` подаренной карты срабатывает **у получателя**
  (он «берёт» карту).
4. **Чарли (действие)**: 1 дополнительное действие другому сыщику —
  зависит от реализации `grant_action` (сейчас заглушка/pending grant).
5. ~~**Стартовые предметы — общий стартовый DSL**~~ — СДЕЛАНО (см. выше):
   `on_start`, `gain_ticket`, `improve_skill`, ресурсы, разметка всех 59.

Открытые вопросы:
- Боб: скидка действует только в его действии (текст «когда вы
  приобретаете»). **UI (решено):** в резерве показываем базовую цену и
  рядом фактическую (сниженную); базовую можно зачёркивать для наглядности.
- ~~Нужны операции выдачи билетов/ресурсов для `on_start`~~ — СДЕЛАНО.
- ~~Уникальные стартовые предметы (например, «Личный помощник»)~~ — СДЕЛАНО
  (`gain_item item_type="unique"` по имени, поиск в `unique_deck`).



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
