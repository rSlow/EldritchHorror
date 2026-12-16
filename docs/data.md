# Данные карт

## Источник

Карты спарсены с [arkham.town](https://arkham.town) — русскоязычная база
по «Древнему ужасу». Парсер: `backend/scripts/parse_cards.py`.

## Что парсится

- **12 дополнений**: 9 официальных + 3 фанатских.
- **2757 карт**: активы, заклинания, состояния, таланты, контакты,
  мифы, листы сыщиков, листы Древних.

## Компоненты-жетоны

`backend/data/tokens.json` (парсер `backend/scripts/parse_token_components.py`):
- `gate_tokens` — 27 жетонов врат: локация, знак знамения, дополнение
  (core 9, mom 6, utp 6, mon 3, dl 3; источник — вики-страница «Врата»);
- `clue_tokens` — 55 жетонов улик: по одному на локацию карты мира
  (лицо жетона — локация; core 36, dl 7, utp 6, mom 6).

Файл версионируется (исключение в `.gitignore`); загружается
`engine/tokens.py` в `Deck[GateToken]` / `Deck[ClueToken]` при старте.

## Структура снапшота

Снапшот генерируется парсером (не в git) и разложен **по набору и типу**:

```
backend/data/cards/
  expansions.json            # список дополнений
  core/                      # папка набора (core, fl, mom, ...)
    assets.json              # активы (обычные + уникальные)
    spells.json              # заклинания
    conditions.json          # состояния
    contacts.json            # все виды контактов
    mythos.json              # карты Мифа
    mysteries.json           # тайны
    monsters.json            # монстры (обычные + эпические)
    investigators.json       # листы сыщиков
    ancients.json            # листы Древних
    ...
  fl/  mom/  sr/  utp/  soc/  dl/  cir/  mon/  yuggoth/  journey/  outerworlds/
```

Маппинг «тип карты → файл» и «набор → папка» — в
`backend/scripts/card_layout.py` (общий для парсера и импорта).
Все виды контактов складываются в один `contacts.json`.

Каждая карта:
```json
{
  "id": 12345,
  "name": "Название",
  "type": "Актив",
  "meta": {
    "Набор": "Базовая игра",
    "Цвет": "зелёная",
    "Сложность": "обычная",
    "Признак": "Событие"
  },
  "sides": [ ... ],
  "images": ["https://.../face.jpg", "https://.../back.jpg"],
  "ancient": { ... },
  "source_url": "https://arkham.town/..."
}
```

**`sides` — только настоящие стороны.** Секция-рубашка колоды (`.plainback`
на arkham.town: «Общая рубашка колоды …, текста на обороте нет») НЕ
сохраняется как сторона: у односторонних карт (карты Мифа, контакты,
обычные активы) оборота нет. Иначе `is_two_sided_card` (`len(sides) > 1`)
считал бы их двусторонними и, например, сброс актива замешивался бы в
колоду вместо сброса. Парсер (`parse_cards.py`, `_parse_sides`) такие
секции пропускает.

**`body_text` и жетоны Древних слухов (16.12.2026).** `body_text` стороны
собирается из ВСЕХ абзацев `.body` (`" ".join` по `p`), а не только из
первого — иначе терялись эффекты карт из нескольких абзацев (3094/3099/
3100/3102/3103 и др.). Для слухов с надписью «Слух · жетонов Древних: N»
(`.tier .rum`) парсер пишет `elder_tokens: N` в сторону — `ongoing.
register_ongoing` кладёт столько жетонов Древних на карту при входе в
игру.

**Тайны (`mysteries.json`).** Текст лицевой стороны тайны лежит в
`div.tc.tc--mystery` (на arkham.town — путь
`/html/body/main/div/div[2]/div[2]/section[1]/div[2]`, пример
`/eh/card/3401`). Парсер кладёт в сторону (`_parse_sides`): `title`
(`.t`), `subtitle` (`.anc-tag`, напр. «Тайна · Азатот»), `flavor`
(флавор `.fl`) и `text` — список абзацев правил (`.pt p`). Иконки в
тексте — в квадратных скобках (`[Внимание]`, `[число сыщиков]`).
Блок `.tc--mystery` не обрабатывается парсером контактов (`_parse_tc`).

**Прелюдии, приключения, личные истории, бедствия.** Парсер
(`parse_cards._parse_sides`) разбирает их блоки `div.tc` (исключены из
`_parse_tc` через `NON_CONTACT_TC`):
- **Прелюдия** (`tc--prelude`, `preludes.json`, 41): `subtitle` (`.kindtag`
  «Прелюдия»), `title` (`.t`), `flavor` (`.fl`), `text` (`.pt p`).
- **Приключение** (`tc--adventure`, `adventures.json`, 56): `title`
  (`.advh .t`), `deck` (`.advh .deck`: «Сны об Ином мире — I», «Антарктика
  II»), `stage` (`.stamp`: I–IV), `flavor`, `text` (`.cols p`).
- **Личное задание** (`tc--dossier`, `personal.json`, 59): сторона 0 —
  `subtitle` («Личное задание»), `investigator` (`.who .t`), `role`,
  `task` («Задание: …»), `title` (название задания); сторона 1 — `title`,
  `flavor`, `text`, `outcomes` (ссылки `a.oc.good`/`a.oc.bad`: награда и
  последствие, `card_id`).
- **Награда или последствие** (`tc--dossier`, 59): двусторонняя — сторона
  0 «Награда», сторона 1 «Последствие» (`subtitle` из `.kindtag`, `title`,
  `text`).
- **Бедствие** (`tc--disaster`, `disasters.json`, 16): `subtitle`
  (`.flash` «Экстренный выпуск · бедствие»), `title`, `flavor`, `text`.

**Состояния (`conditions.json`).** У карт типа «Состояние» в `meta`
есть поле `code` — стабильный код типа (`debt`, `blessing`, `curse`,
`dark_pact`, …). Названия состояний дублируются между дополнениями
(«Долг» есть в core/mom/soc/…), поэтому движок ищет карту в колоде
состояний по `code`, а не по `name`. Полный список кодов — enum
`ConditionCode` в `apps/game/engine/state_models.py`.

## Символы карт Мифа

`backend/data/mythos_symbols.json` — карта `external_id → [коды]`, где коды
соответствуют иконкам-шагам на карте:

| Код | Шаг |
|---|---|
| `omen` | Передвиньте знамение |
| `rec` | Расплата |
| `gate` | Откройте врата |
| `clue` | Выложите улики |
| `surge` | Наплыв монстров |
| `rum` | Слух (признак карты) |

Источник — узел карточки на arkham.town
`/html/body/main/div/div[2]/div[2]/section[1]/div[2]/div[1]` (`div.tier`
со `span.mi <код>`). Пересобрать: `python backend/scripts/parse_mythos_symbols.py`.

## Проверки монстров

`backend/data/monster_checks.json` — карта `external_id → {"horror", "damage"}`,
где каждая проверка — `{"skill", "modifier", "amount"}`. Источник — оборот
карты монстра (`.srow.w` / `.srow.s`): навык в `span`, модификатор —
текст первой ячейки, величина — вторая ячейка. Пересобрать:
`python backend/scripts/parse_monster_checks.py`.

## Модели

### Expansion
Дополнение: `code` (core, fl, mom, ...), `name`, `kind`, `sort_order`.

### Card
Карта. Общие поля вынесены в колонки (для запросов), специфика — в `data` (JSON):
- `external_id` — ID на arkham.town (уникальный);
- `name`, `card_type`, `subtype`, `number`;
- `expansion` — FK на дополнение;
- `ancient` — привязка к Древнему (для поисковых контактов);
- `cost` — цена (для активов);
- `data` — полные структурированные данные;
- `effect` — разметка DSL-эффекта (см. `docs/effects.md`), отдельно от `data`;
- `images` — URL изображений.

## Импорт

Импорт читает `expansions.json` и все `cards/<set>/<group>.json` рекурсивно.

```bash
cd backend
uv run python src/backend/manage.py import_cards          # добавить/обновить
uv run python src/backend/manage.py import_cards --flush  # очистить и залить заново
```

## Разбиение старого снапшота

Если есть монолитный `cards.json` (старый формат), разложить его по новой
структуре без перепарсинга:

```bash
cd backend/scripts
python split_cards.py            # разложит и удалит cards.json
python split_cards.py --keep     # оставить исходный файл
```

## Изображения

Скрипт `backend/scripts/download_images.py` скачивает картинки и делает
два размера (thumb 300px, full 900px) в JPEG:

```bash
uv run python scripts/download_images.py --expansion core   # базовая игра
uv run python scripts/download_images.py                    # всё
```

Результат: `backend/media/cards/{id}/face_thumb.jpg`, `face_full.jpg`,
`back_thumb.jpg`, `back_full.jpg`.

## Мифы

- 217 карт мифов.
- **Не привязаны к Древнему** — пул общий, фильтруется по дополнениям.
- Атрибуты: цвет (зелёная/жёлтая/синяя), сложность (лёгкая/обычная/сложная),
  признак (Событие / Процесс / Процесс — слух).
