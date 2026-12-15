# API

Базовый URL: `/api/`
OpenAPI-схема: `/api/openapi.json` (для генерации типов на фронте:
`npm run gen:api`).

## Аутентификация

JWT (Bearer). Получить токены:

```
POST /api/token/pair
{ "email": "...", "password": "..." }
→ { "access": "...", "refresh": "..." }
```

Все эндпоинты игры требуют заголовок:
```
Authorization: Bearer <access>
```

Обновление access-токена:
```
POST /api/token/refresh
{ "refresh": "..." }
```

## Пользователи

| Метод | Путь | Описание |
|-------|------|----------|
| POST | `/api/users/register` | Регистрация (email, password, display_name) |
| GET | `/api/users/me` | Профиль текущего пользователя |

## Справочники

| Метод | Путь | Описание |
|-------|------|----------|
| GET | `/api/game/expansions` | Все дополнения |
| GET | `/api/game/ancients?expansion_codes=core,fl` | Древние (фильтр по дополнениям) |
| GET | `/api/game/investigators?expansion_codes=core` | Сыщики (фильтр по дополнениям) |

## Лобби

| Метод | Путь | Описание |
|-------|------|----------|
| POST | `/api/game/games` | Создать комнату (хост) |
| GET | `/api/game/games/active` | Активная партия пользователя |
| POST | `/api/game/games/join` | Войти по коду |
| GET | `/api/game/games/{code}` | Детали комнаты |
| POST | `/api/game/games/{code}/leave` | Покинуть комнату (в лобби) |
| POST | `/api/game/games/{code}/investigator` | Выбрать сыщика |
| POST | `/api/game/games/{code}/ready` | Установить готовность |
| PATCH | `/api/game/games/{code}/settings` | Хост: настройки (Древний, дополнения, порядок) |

### Создание комнаты

```
POST /api/game/games
{
  "name": "Партия друзей",
  "max_players": 4,
  "password": "",
  "expansion_codes": ["core"],
  "turn_order_mode": "join"   // join | manual | random
}
→ 201 { "code": "ABC123", "status": "lobby", ... }
```

### Вход по коду

```
POST /api/game/games/join
{ "code": "ABC123", "password": "" }
```

### Настройки (хост)

```
PATCH /api/game/games/{code}/settings
{
  "ancient_id": 123,
  "expansion_codes": ["core", "fl"],
  "turn_order_mode": "random",
  "max_players": 6
}
```

## Колода мифов

| Метод | Путь | Описание |
|-------|------|----------|
| GET | `/api/game/games/{code}/mythos-requirements` | Требования по этапам/цветам |
| PUT | `/api/game/games/{code}/mythos-config` | Хост: задать конфигурацию |

### Требования

```
GET /api/game/games/{code}/mythos-requirements
→ {
    "requirements": {
      "stage_1": { "green": 1, "yellow": 2, "blue": 1 },
      "stage_2": { "green": 2, "yellow": 3, "blue": 1 },
      "stage_3": { "green": 2, "yellow": 4, "blue": 0 }
    }
  }
```

### Конфигурация

Для каждого этапа и цвета — распределение по сложностям. Сумма
(`easy + normal + hard`) должна равняться требуемому числу карт цвета.

```
PUT /api/game/games/{code}/mythos-config
{
  "config": {
    "stage_1": {
      "green":  { "easy": 0, "normal": 1, "hard": 0 },
      "yellow": { "easy": 1, "normal": 1, "hard": 0 },
      "blue":   { "easy": 1, "normal": 0, "hard": 0 }
    },
    "stage_2": { ... },
    "stage_3": { ... }
  }
}
```

## Управление партией (хост)

| Метод | Путь | Описание |
|-------|------|----------|
| POST | `/api/game/games/{code}/start` | Начать игру |
| POST | `/api/game/games/{code}/pause` | Поставить на паузу |
| POST | `/api/game/games/{code}/resume` | Снять паузу |
| POST | `/api/game/games/{code}/finish?defeat=true` | Завершить (опц. поражением) |

## Игровые действия

Доступны только в идущей партии (status = in_progress). Требуют участия
в партии. Логика — в `actions.py` / `combat.py` / `phases.py`.

| Метод | Путь | Описание |
|-------|------|----------|
| GET | `/api/game/games/{code}/state` | Состояние партии + прогресс хода (публичный вид: колоды — `remaining`/`discard` без порядка карт) |
| POST | `/api/game/games/{code}/action` | Выполнить действие фазы действий (для `acquire`: `buy_card_ids`, `discard_reserve_id`, `take_loan`) |
| POST | `/api/game/games/{code}/pass` | Завершить ход / сменить фазу |
| POST | `/api/game/games/{code}/combat` | Бой с монстром (`token_id`) |
| POST | `/api/game/games/{code}/encounter` | Разыграть контакт (`kind`, `zone?`, `choice?`) |
| POST | `/api/game/games/{code}/reaction` | Ответ на ожидающий выбор (реакция / optional / локация / confirm / выбор карты из резерва — `choice={"card_id": N}` / переброс — `choice={"option": id}` / вариант эффекта — `choice={"variant": N}` / врата — `choice={"location": id}`); поля `apply`, `location`, `choice` |
| POST | `/api/game/games/{code}/activate` | Активная способность имущества «Раз в раунд в фазу Действий …» (`card_id`, `choice?`); НЕ тратит действие |
| POST | `/api/game/games/{code}/local-move` | Перемещение по местному пути (без действия) |
| POST | `/api/game/games/{code}/lead` | Передать жетон ведущего |

### Действие

```json
POST /api/game/games/ABCD12/action
{ "action": "rest", "payload": { "enter_dreamlands": false } }
```

Типы действий (`action`): `rest`, `acquire`, `trade`, `travel`,
`special`, `local`. Payload каждого действия — pydantic-модель
(`apps/game/engine/actions.py`); Django Ninja валидирует JSON в нужную модель
по полю `action` (дискриминированный union `ActionIn`). Неизвестные
ключи и неверные типы → **HTTP 422**.

- `rest` (`RestPayload`): `{enter_dreamlands?, spend_clue?}`
- `acquire` (`AcquirePayload`): `{buy_card_ids?, take_loan?}`
- `trade` (`TradePayload` + `TradeItem`): `{to_player_id, items: [{type, value}], allow_restricted?}`
- `travel` (`TravelPayload`): `{to_location, ticket?}` — `to_location` можно
  именем или id (state хранит id); `ticket`: `train`|`ship`
- `special` (`SpecialPayload`): `{card_id?, monster_token_id?, choice?}`
- `local` (`LocalPayload`): `{location?}`

**Перебросы кубиков — строгий optional ПОСЛЕ броска.** Никакого
предварительного `clue_rerolls` в payload нет. Если после броска есть
промах и доступные опции (улики; жетоны собранности; способности
имущества «можете перебросить…»), проверка приостанавливается: в
очереди появляется
`pending kind="check_reroll"` (`check` — кубики и варианты, у каждого
`PendingOption` — `label` и `description` с ценой). Ответ — `/reaction`:
`apply=false` — оставить результат как есть; `apply=true` +
`choice={"option": id}` — применить опцию (цена списывается). После
переброса при оставшемся промахе и оставшихся опциях ставится новый
вопрос (опции спрашиваются по очереди). Итог проверки — `clues_spent`
в результате/логе; пассивка Триш удваивает перебросы за улику
(1 улика — 2 кубика).

**Pre-flight опции «можете».** Если перед действием/боем/контактом у
игроков есть доступные «можете»-опции (например, бонус Лолы на проверку
или замена улики рассудком у Нормана), ответ `POST /action`, `/combat`
или `/encounter` — не результат, а
`{"awaiting_choices": true, "pending": {...}, "pending_choices": [...]}`;
действие НЕ выполняется, пока не ответят все владельцы опций. У каждого
confirm-pending `kind="confirm"`, `choices` — список опций (`id`,
`owner_id`, `kind`, `label`, `description`, `data`). Ответ — `/reaction`
с `choice={"selected": ["passive:<owner_id>:bonus_dice", ...]}`
(подмножество id; `apply=false` — пустой выбор). Когда все confirm
разрешены, ответ `/reaction` содержит `intent_result` — итоговый
результат действия/боя/контакта. Пока висит ожидающий выбор, новое
действие/контакт отклоняются («Сначала разрешите ожидающий выбор»).

### Бой

```json
POST /api/game/games/ABCD12/combat
{ "token_id": 7 }
```

Проверки ужаса/ущерба — с паузой на выбор перебросов
(`pending kind="check_reroll"`); после ответа бой продолжается
(`resume` в ответе `/reaction`).

### Перемещение по местному пути

Перемещение по пути типа `local` (Египет, Антарктида, Мир грёз) — **без
траты действия**, раз в раунд на сыщика. Задержанный сыщик не может.

```json
POST /api/game/games/ABCD12/local-move
{ "to_location": "Пирамиды" }
```

### Передача жетона ведущего

```json
POST /api/game/games/ABCD12/lead
{ "to_player_id": 12 }
```

## WebSocket

Подключение к лобби/партии:

```
ws://<host>/ws/game/{code}/?token=<access>
```

Токен передаётся в query-параметре (браузерный WebSocket не умеет
кастомные заголовки).

### Сообщения от сервера

При подключении — полный снапшот:
```json
{ "type": "snapshot", "game": { ... } }
```

При изменениях — инкрементальное событие:
```json
{ "type": "update", "event": { "action": "player_joined" }, "game": null }
```

Возможные `action`: `player_joined`, `player_left`, `investigator_selected`,
`ready_changed`, `settings_updated`, `mythos_config_updated`, `game_started`,
`game_paused`, `game_resumed`, `game_finished`.

### Сообщения от клиента

Запросить свежий снапшот:
```json
{ "type": "refresh" }
```

### Коды закрытия

- `4001` — нет/невалидный токен.
- `4003` — пользователь не участник партии.

## Ошибки

Ошибки бизнес-логики возвращаются с HTTP 400 и телом:
```json
{ "detail": "Текст ошибки" }
```
