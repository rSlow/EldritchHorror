# Данные карт

## Источник

Карты спарсены с [arkham.town](https://arkham.town) — русскоязычная база
по «Древнему ужасу». Парсер: `backend/scripts/parse_cards.py`.

## Что парсится

- **12 дополнений**: 9 официальных + 3 фанатских.
- **2757 карт**: активы, заклинания, состояния, таланты, контакты,
  мифы, листы сыщиков, листы Древних.

## Структура JSON

Снапшот: `backend/data/cards/cards.json` (генерируется, не в git).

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
- `images` — URL изображений.

## Импорт

```bash
cd backend
uv run python src/backend/manage.py import_cards          # добавить/обновить
uv run python src/backend/manage.py import_cards --flush  # очистить и залить заново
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
