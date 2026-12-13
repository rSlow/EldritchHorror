# Eldritch Horror — документация

Онлайн-реализация настольной игры «Древний ужас» (Eldritch Horror).

## Содержание

- [Обзор проекта](#обзор-проекта)
- [Архитектура](#архитектура)
- [Структура репозитория](#структура-репозитория)
- [Технологии](#технологии)
- [Быстрый старт](#быстрый-старт)
- [Документация по разделам](#документация-по-разделам)

## Обзор проекта

Проект состоит из двух частей:

- **backend** — Django + django-ninja (REST API) + Django Channels (WebSocket).
- **frontend** — React + TypeScript + Vite (в разработке).

Игровые данные (карты, дополнения) спарсены с [arkham.town](https://arkham.town)
и хранятся в PostgreSQL.

## Архитектура

```
┌─────────────┐     HTTP (REST)      ┌──────────────────┐
│  Frontend   │ ───────────────────► │  Django + ninja  │
│  (React)    │                      │      API         │
│             │ ◄─────────────────── │                  │
│             │   WebSocket (Channels)│  ┌────────────┐  │
└─────────────┘                      │  │  services  │  │
                                     │  └─────┬──────┘  │
                                     │        │         │
                                     │  ┌─────▼──────┐  │
                                     │  │  models    │  │
                                     │  └─────┬──────┘  │
                                     └────────┼─────────┘
                                              │
                              ┌───────────────┼───────────────┐
                              │               │               │
                        ┌─────▼─────┐   ┌─────▼─────┐   ┌─────▼─────┐
                        │ PostgreSQL│   │   Redis   │   │   Media   │
                        │  (данные) │   │ (channels)│   │ (картинки)│
                        └───────────┘   └───────────┘   └───────────┘
```

### Слои бэкенда

1. **models** (`apps/*/models.py`) — структуры данных (карты, партии, игроки).
2. **services** (`apps/game/services.py`) — бизнес-логика (создание комнаты,
   старт, сборка колоды мифов, пауза). Не зависит от HTTP.
3. **api** (`apps/*/api.py`) — HTTP-эндпоинты django-ninja. Тонкая обвязка
   над сервисами: приём запроса → вызов сервиса → ответ/ошибка.
4. **consumers** (`apps/game/consumers.py`) — WebSocket для realtime-синхронизации.
5. **engine** (`apps/game/engine/`) — игровая логика: состояние
   (`state`, `state_models`), действия, бой, эффекты/DSL (`effects`,
   `effect_models`, `effect_hooks`), фазы, контакты, мифы, реакции,
   кубики, пути и карта мира. Чистые модули без HTTP/БД-транзакций.
   Тесты — `apps/game/tests/`.

### Ключевые принципы

- **Транзакции**: все изменяющие операции обёрнуты в `@transaction.atomic`
  («всё или ничего»).
- **Состояние в БД**: полное игровое состояние хранится в `Game.state` (JSON),
  поэтому партию можно поставить на паузу и продолжить позже.
- **WebSocket — транспорт, не хранилище**: при подключении клиент получает
  полный снапшот из БД, дальше — инкрементальные события.

## Структура репозитория

```
EldrichHorror/
├── backend/
│   ├── src/backend/
│   │   ├── config/          # настройки, urls, asgi, routing
│   │   └── apps/
│   │       ├── users/       # пользователи, JWT
│   │       └── game/        # карты, партии, лобби, WebSocket
│   ├── scripts/             # парсер карт, скачивание картинок
│   └── data/                # JSON-снапшоты карт (генерируются)
├── frontend/                # React + TS + Vite
├── docs/                    # эта документация
└── docker-compose.yaml      # PostgreSQL + Redis
```

## Технологии

### Backend
- Python 3.12, Django 6.1
- django-ninja (REST API + OpenAPI)
- django-ninja-jwt (аутентификация)
- Django Channels + channels-redis (WebSocket)
- PostgreSQL 16, Redis 7
- Pillow (обработка изображений)

### Frontend
- React 19, TypeScript, Vite
- zustand (состояние), @tanstack/react-query (запросы)
- react-hook-form + zod (формы/валидация)
- openapi-fetch / openapi-typescript (типы из OpenAPI)

## Быстрый старт

```bash
# 1. Поднять БД и Redis
docker compose up -d db redis

# 2. Применить миграции
cd backend
uv run python src/backend/manage.py migrate

# 3. Импортировать карты (если ещё не импортированы)
uv run python src/backend/manage.py import_cards

# 4. Запустить сервер (ASGI, с WebSocket)
uv run python src/backend/manage.py runserver
```

API: http://127.0.0.1:8000/api/
OpenAPI: http://127.0.0.1:8000/api/openapi.json
Админка: http://127.0.0.1:8000/admin/

## Документация по разделам

- [API](api.md) — эндпоинты, аутентификация, примеры.
- [Игровая логика](game-logic.md) — лобби, колода мифов, пауза, порядок хода.
- [Данные карт](data.md) — парсер, структура карт, импорт.
