"""Бизнес-логика лобби и партии.

Здесь собрана логика, не привязанная к HTTP: создание комнаты, вход,
выбор сыщика, старт игры, пауза, завершение. API-слой (api.py) вызывает
эти функции и преобразует ошибки в HTTP-ответы.

Ключевые принципы:
- Все изменяющие операции обёрнуты в @transaction.atomic: либо всё
  применяется, либо ничего (защита от «полу-применённых» изменений).
- Ошибки бизнес-логики бросаются как LobbyError; API превращает их в 400.
- После изменений вызывается broadcast_game_update — рассылка в WebSocket,
  чтобы все участники лобби увидели обновление без перезагрузки.
- Полное игровое состояние хранится в Game.state (JSON), поэтому партию
  можно поставить на паузу и продолжить позже (в т.ч. после рестарта).
"""

from __future__ import annotations

import random
import secrets
from typing import TYPE_CHECKING, Any

from django.contrib.auth.hashers import check_password, make_password
from django.db import transaction
from django.utils import timezone

from apps.game.models import Card, Expansion, Game, GameLog, Player
from apps.game.engine.state import build_initial_state, save_game_state
from apps.game.engine.state_models import Choice, MythosCardRef

if TYPE_CHECKING:  # только для аннотаций (избегаем циклического импорта)
    from apps.game.engine.actions import ActionPayload
    from apps.game.engine.results import EffectLossResult, ReactionResolveResult
    from apps.game.engine.state_models import (
        CheckActionResume,
        CheckCombatResume,
        EffectLossResume,
    )

# Допустимые символы для кода комнаты (без похожих: 0/O, 1/I/L)
CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
CODE_LENGTH = 6

# Цвета мифов и сложности
MYTHOS_COLORS = ("green", "yellow", "blue")
MYTHOS_DIFFICULTIES = ("easy", "normal", "hard")

# Соответствие цвета мифа -> значение в meta карты
COLOR_TO_META = {"green": "зелёная", "yellow": "жёлтая", "blue": "синяя"}
DIFFICULTY_TO_META = {"easy": "лёгкая", "normal": "обычная", "hard": "сложная"}


class LobbyError(Exception):
    """Ошибка бизнес-логики лобби (преобразуется в HTTP 400)."""


def generate_code() -> str:
    """Генерирует уникальный код комнаты.

    Код короткий (6 символов) и без похожих символов, чтобы его было
    удобно диктовать/вводить. Проверяем уникальность в БД.
    """
    for _ in range(20):
        code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))
        if not Game.objects.filter(code=code).exists():
            return code
    raise LobbyError("Не удалось сгенерировать код комнаты")


def get_active_game_for_user(user) -> Game | None:
    """Возвращает активную партию пользователя (если есть).

    Правило: один пользователь может участвовать только в ОДНОЙ активной
    партии (лобби / идёт / пауза). Завершённые партии не блокируют.
    """
    return (
        Game.objects.filter(
            players__user=user,
            status__in=[Game.Status.LOBBY, Game.Status.IN_PROGRESS, Game.Status.PAUSED],
        )
        .distinct()
        .first()
    )


@transaction.atomic
def create_game(
    host,
    *,
    name: str = "",
    max_players: int = 4,
    password: str = "",
    expansion_codes: list[str] | None = None,
    turn_order_mode: str = Game.TurnOrderMode.JOIN,
) -> Game:
    """Создаёт комнату. Хост автоматически становится игроком.

    Шаги:
    1. Проверка, что у хоста нет другой активной партии.
    2. Создание Game с уникальным кодом (для входа по ссылке).
    3. Привязка выбранных дополнений (влияют на доступные колоды).
    4. Хост добавляется первым игроком (seat_order=0).
    """
    if get_active_game_for_user(host):
        raise LobbyError("У вас уже есть активная партия")
    if not (1 <= max_players <= 8):
        raise LobbyError("Количество игроков должно быть от 1 до 8")

    game = Game.objects.create(
        code=generate_code(),
        name=name.strip(),
        password_hash=make_password(password) if password else "",
        host=host,
        max_players=max_players,
        turn_order_mode=turn_order_mode,
    )

    if expansion_codes:
        exps = Expansion.objects.filter(code__in=expansion_codes)
        game.expansions.set(exps)

    # Хост — первый игрок
    Player.objects.create(game=game, user=host, seat_order=0)
    log(game, f"Комната создана. Хост: {host.name}")
    return game


@transaction.atomic
def join_game(user, code: str, password: str = "") -> Player:
    """Вход в комнату по коду.

    Проверки по порядку: комната существует, она в лобби (в идущую/на
    паузе войти нельзя — «поезд ушёл»), пароль верный, игрок ещё не в
    комнате, у него нет другой активной партии, есть свободные места.
    """
    game = Game.objects.filter(code=code.upper()).first()
    if not game:
        raise LobbyError("Комната не найдена")
    if game.status != Game.Status.LOBBY:
        raise LobbyError("В эту партию уже нельзя войти")
    if game.password_hash and not check_password(password, game.password_hash):
        raise LobbyError("Неверный пароль")

    if Player.objects.filter(game=game, user=user).exists():
        raise LobbyError("Вы уже в этой комнате")

    if get_active_game_for_user(user):
        raise LobbyError("У вас уже есть активная партия")

    if game.players.count() >= game.max_players:
        raise LobbyError("Комната заполнена")

    player = Player.objects.create(
        game=game, user=user, seat_order=game.players.count()
    )
    log(game, f"{user.name} присоединился")
    broadcast_game_update(game, {"action": "player_joined"})
    return player


@transaction.atomic
def leave_game(user, game: Game) -> None:
    """Выход из комнаты (только в лобби).

    Хост не может просто выйти — он должен завершить комнату.
    """
    if game.status != Game.Status.LOBBY:
        raise LobbyError("Нельзя выйти из идущей партии")
    player = Player.objects.filter(game=game, user=user).first()
    if not player:
        raise LobbyError("Вы не в этой комнате")
    if game.host_id == user.id:
        raise LobbyError("Хост не может покинуть комнату (завершите её)")
    player.delete()
    log(game, f"{user.name} покинул комнату")
    broadcast_game_update(game, {"action": "player_left"})


@transaction.atomic
def select_investigator(user, game: Game, investigator_id: int) -> Player:
    """Выбор сыщика игроком.

    Ограничения: только в лобби; сыщик должен быть из выбранных
    дополнений; одного сыщика нельзя выбрать двум игрокам (уникальность
    также гарантируется constraint'ом в БД).
    """
    if game.status != Game.Status.LOBBY:
        raise LobbyError("Выбор сыщика доступен только в лобби")
    player = Player.objects.filter(game=game, user=user).first()
    if not player:
        raise LobbyError("Вы не в этой комнате")

    investigator = Card.objects.filter(
        id=investigator_id, card_type=Card.CardType.INVESTIGATOR.value
    ).first()
    if not investigator:
        raise LobbyError("Сыщик не найден")

    # Сыщик должен быть из выбранных дополнений
    if game.expansions.exists() and investigator.expansion not in game.expansions.all():
        raise LobbyError("Этот сыщик недоступен в выбранных дополнениях")

    # Сыщик не должен быть занят другим игроком
    if (
        Player.objects.filter(game=game, investigator=investigator)
        .exclude(pk=player.pk)
        .exists()
    ):
        raise LobbyError("Этот сыщик уже выбран другим игроком")

    player.investigator = investigator
    player.save(update_fields=["investigator"])
    log(game, f"{user.name} выбрал сыщика: {investigator.name}")
    broadcast_game_update(game, {"action": "investigator_selected"})
    return player


@transaction.atomic
def set_ready(user, game: Game, ready: bool) -> Player:
    """Установка готовности игрока.

    Готовым можно стать только выбрав сыщика.
    """
    if game.status != Game.Status.LOBBY:
        raise LobbyError("Готовность доступна только в лобби")
    player = Player.objects.filter(game=game, user=user).first()
    if not player:
        raise LobbyError("Вы не в этой комнате")
    if ready and not player.investigator:
        raise LobbyError("Сначала выберите сыщика")
    player.is_ready = ready
    player.save(update_fields=["is_ready"])
    broadcast_game_update(game, {"action": "ready_changed"})
    return player


@transaction.atomic
def update_settings(host, game: Game, **fields) -> Game:
    """Хост обновляет настройки лобби.

    Поддерживаемые поля: name, max_players, turn_order_mode, ancient_id,
    expansion_codes, prelude_id (None — убрать прелюдию). Менять может
    только хост и только в лобби.
    """
    if game.host_id != host.id:
        raise LobbyError("Только хост может менять настройки")
    if game.status != Game.Status.LOBBY:
        raise LobbyError("Настройки доступны только в лобби")

    if "name" in fields:
        game.name = (fields["name"] or "").strip()
    if "max_players" in fields:
        mp = fields["max_players"]
        if not (1 <= mp <= 8):
            raise LobbyError("Количество игроков должно быть от 1 до 8")
        if mp < game.players.count():
            raise LobbyError("Нельзя уменьшить лимит ниже числа игроков")
        game.max_players = mp
    if "turn_order_mode" in fields:
        if fields["turn_order_mode"] not in Game.TurnOrderMode.values:
            raise LobbyError("Некорректный режим порядка хода")
        game.turn_order_mode = fields["turn_order_mode"]
    if "ancient_id" in fields:
        ancient = Card.objects.filter(
            id=fields["ancient_id"], card_type=Card.CardType.ANCIENT.value
        ).first()
        if not ancient:
            raise LobbyError("Древний не найден")
        game.ancient = ancient
    if "expansion_codes" in fields:
        exps = Expansion.objects.filter(code__in=fields["expansion_codes"])
        game.expansions.set(exps)
    if "prelude_id" in fields:
        prelude_id = fields["prelude_id"]
        if prelude_id is None:
            game.prelude = None
        else:
            prelude = Card.objects.filter(
                id=prelude_id, card_type=Card.CardType.PRELUDE.value
            ).first()
            if not prelude:
                raise LobbyError("Прелюдия не найдена")
            game.prelude = prelude

    game.save()
    broadcast_game_update(game, {"action": "settings_updated"})
    return game


def get_ancient_mythos_requirements(ancient: Card) -> dict[str, dict[str, int]]:
    """Возвращает требуемое число карт по этапам и цветам для Древнего.

    Берётся из таблицы колоды мифов на листе Древнего.
    Результат: {"stage_1": {"green": 1, "yellow": 2, "blue": 1}, ...}
    """
    deck = (ancient.data or {}).get("ancient", {}).get("panels", {}).get(
        "mythos_deck", []
    )
    result: dict[str, dict[str, int]] = {}
    for row in deck:
        stage = row.get("stage", "")
        # "Этап I" -> "stage_1"
        stage_key = _stage_key(stage)
        if not stage_key:
            continue
        result[stage_key] = {
            "green": int(row.get("green", 0) or 0),
            "yellow": int(row.get("yellow", 0) or 0),
            "blue": int(row.get("blue", 0) or 0),
        }
    return result


def _stage_key(stage: str) -> str:
    """'Этап I' -> 'stage_1', 'Этап II' -> 'stage_2', 'Этап III' -> 'stage_3'.

    Важно: сравниваем точное значение после слова «Этап», а не endswith,
    иначе 'Этап II' и 'Этап III' ошибочно совпадут с 'I'.
    """
    mapping = {"I": "stage_1", "II": "stage_2", "III": "stage_3"}
    parts = stage.strip().split()
    if len(parts) >= 2:
        return mapping.get(parts[-1], "")
    return ""


def validate_mythos_config(ancient: Card, config: dict[str, Any]) -> list[str]:
    """Проверяет конфигурацию колоды мифов. Возвращает список ошибок.

    Для каждого этапа и цвета сумма сложностей (easy+normal+hard) должна
    равняться требуемому числу карт этого цвета у Древнего.
    """
    errors: list[str] = []
    required = get_ancient_mythos_requirements(ancient)
    if not required:
        return ["У Древнего не задана таблица колоды мифов"]

    for stage_key, colors in required.items():
        stage_cfg = config.get(stage_key, {})
        for color, need in colors.items():
            color_cfg = stage_cfg.get(color, {})
            total = sum(int(color_cfg.get(d, 0) or 0) for d in MYTHOS_DIFFICULTIES)
            if total != need:
                errors.append(f"{stage_key}/{color}: нужно {need}, задано {total}")
    return errors


@transaction.atomic
def set_mythos_config(host, game: Game, config: dict[str, Any]) -> Game:
    """Хост задаёт конфигурацию колоды мифов (с валидацией)."""
    if game.host_id != host.id:
        raise LobbyError("Только хост может настраивать колоду мифов")
    if game.status != Game.Status.LOBBY:
        raise LobbyError("Настройка доступна только в лобби")
    if not game.ancient:
        raise LobbyError("Сначала выберите Древнего")

    errors = validate_mythos_config(game.ancient, config)
    if errors:
        raise LobbyError("; ".join(errors))

    game.mythos_config = config
    game.save(update_fields=["mythos_config"])
    broadcast_game_update(game, {"action": "mythos_config_updated"})
    return game


def build_mythos_deck(game: Game) -> list[MythosCardRef]:
    """Собирает колоду мифов по конфигурации.

    Механика (по правилам):
    - У Древнего есть таблица: сколько карт каждого ЦВЕТА нужно на этап.
    - СЛОЖНОСТЬ каждой карты выбирают игроки (в mythos_config).
    - Для каждого этапа берём нужное число карт каждого цвета+сложности
      случайно из пула (пул фильтруется по выбранным дополнениям).
    - Внутри этапа карты перемешиваются между собой (все цвета вместе).
    - Этапы НЕ перемешиваются между собой: идут по порядку I -> II -> III.

    Результат — плоский список карт в порядке колоды (сначала этап I,
    затем II, затем III).
    """
    if not game.ancient:
        raise LobbyError("Древний не выбран")

    required = get_ancient_mythos_requirements(game.ancient)
    config = game.mythos_config

    # Пул мифов, отфильтрованный по дополнениям
    mythos_qs = Card.objects.filter(card_type=Card.CardType.MYTHOS.value)
    if game.expansions.exists():
        mythos_qs = mythos_qs.filter(expansion__in=game.expansions.all())

    deck: list[MythosCardRef] = []
    for stage_key in ("stage_1", "stage_2", "stage_3"):
        if stage_key not in required:
            continue
        stage_cards: list[MythosCardRef] = []
        for color, need in required[stage_key].items():
            color_cfg = config.get(stage_key, {}).get(color, {})
            for difficulty in MYTHOS_DIFFICULTIES:
                count = int(color_cfg.get(difficulty, 0) or 0)
                if count <= 0:
                    continue
                pool = list(
                    mythos_qs.filter(
                        data__meta__Цвет=COLOR_TO_META[color],
                        data__meta__Сложность=DIFFICULTY_TO_META[difficulty],
                    )
                )
                if len(pool) < count:
                    raise LobbyError(
                        f"Недостаточно карт мифов: {color}/{difficulty} "
                        f"(нужно {count}, есть {len(pool)})"
                    )
                chosen = random.sample(pool, count)
                for card in chosen:
                    stage_cards.append(
                        MythosCardRef(
                            card_id=card.id,
                            name=card.name,
                            color=color,
                            difficulty=difficulty,
                            stage=stage_key,
                        )
                    )
        random.shuffle(stage_cards)  # перемешиваем внутри этапа
        deck.extend(stage_cards)

    return deck


@transaction.atomic
def start_game(host, game: Game) -> Game:
    """Старт партии с валидацией всех условий.

    Условия старта: хост, статус lobby, есть Древний, все игроки выбрали
    сыщика и готовы, колода мифов настроена корректно. Затем фиксируется
    порядок рассадки (join/manual/random), собирается колода мифов,
    ведущим становится первый по рассадке, статус -> in_progress.
    """
    if game.host_id != host.id:
        raise LobbyError("Только хост может начать игру")
    if game.status != Game.Status.LOBBY:
        raise LobbyError("Игра уже начата")

    players = list(game.players.all())
    if len(players) < 1:
        raise LobbyError("Нет игроков")
    if not game.ancient:
        raise LobbyError("Не выбран Древний")
    if not all(p.investigator for p in players):
        raise LobbyError("Не все игроки выбрали сыщика")
    if not all(p.is_ready for p in players):
        raise LobbyError("Не все игроки готовы")

    # Валидация колоды мифов
    errors = validate_mythos_config(game.ancient, game.mythos_config)
    if errors:
        raise LobbyError("Колода мифов настроена неверно: " + "; ".join(errors))

    # Порядок рассадки
    if game.turn_order_mode == Game.TurnOrderMode.RANDOM:
        random.shuffle(players)
        for i, p in enumerate(players):
            p.seat_order = i
            p.save(update_fields=["seat_order"])
    elif game.turn_order_mode == Game.TurnOrderMode.JOIN:
        for i, p in enumerate(sorted(players, key=lambda x: x.joined_at)):
            p.seat_order = i
            p.save(update_fields=["seat_order"])
    # MANUAL — порядок уже задан хостом

    # Собираем колоду мифов
    mythos_deck = build_mythos_deck(game)

    # Ведущий сыщик — первый по рассадке
    first = game.players.order_by("seat_order").first()
    game.lead_investigator = first

    game.status = Game.Status.IN_PROGRESS
    game.started_at = timezone.now()
    game.current_round = 1
    game.current_phase = "action"
    save_game_state(game, build_initial_state(game, mythos_deck))
    game.save()
    # Стартовые предметы/эффекты сыщиков (`on_start` листа сыщика) — после
    # сборки колод/резерва, чтобы `gain_item` честно забирал карты из колод.
    from apps.game.engine import effect_hooks
    effect_hooks.apply_start_effects(game)
    # Сетап листа Древнего (`on_start`): жетоны Древних, заклинание и т.п.
    effect_hooks.apply_ancient_start(game)
    # Личные истории сыщиков (если включены дополнения с ними: journey/mon)
    from apps.game.engine import personal, preludes

    personal.assign_all_personal_stories(game)
    # Прелюдия партии (выбрана в лобби): сетап и правила на всю партию
    preludes.apply_configured_prelude(game)
    game.save(update_fields=["state"])
    log(game, "Игра началась")
    broadcast_game_update(game, {"action": "game_started"})
    return game


@transaction.atomic
def pause_game(host, game: Game) -> Game:
    """Хост ставит игру на паузу.

    На паузе игроки могут отключаться и возвращаться; новые войти не могут.
    """
    if game.host_id != host.id:
        raise LobbyError("Только хост может поставить на паузу")
    if game.status != Game.Status.IN_PROGRESS:
        raise LobbyError("На паузу можно поставить только идущую игру")
    game.status = Game.Status.PAUSED
    game.paused_at = timezone.now()
    game.paused_by = host
    game.save(update_fields=["status", "paused_at", "paused_by"])
    log(game, "Игра поставлена на паузу")
    broadcast_game_update(game, {"action": "game_paused"})
    return game


@transaction.atomic
def resume_game(host, game: Game) -> Game:
    """Хост снимает паузу.

    По правилам продолжить можно, только когда все игроки вернулись.
    Проверка присутствия игроков реализуется на уровне WebSocket/клиента
    (кто подключён); здесь — только смена статуса хостом.
    """
    if game.host_id != host.id:
        raise LobbyError("Только хост может снять паузу")
    if game.status != Game.Status.PAUSED:
        raise LobbyError("Игра не на паузе")
    game.status = Game.Status.IN_PROGRESS
    game.paused_at = None
    game.paused_by = None
    game.save(update_fields=["status", "paused_at", "paused_by"])
    log(game, "Игра продолжена")
    broadcast_game_update(game, {"action": "game_resumed"})
    return game


@transaction.atomic
def finish_game(host, game: Game, *, defeat: bool = False) -> Game:
    """Завершение партии (хост).

    На паузе хост может завершить партию поражением, если не все игроки
    вернулись (правило «автолуз»).
    """
    if game.host_id != host.id:
        raise LobbyError("Только хост может завершить игру")
    if game.status == Game.Status.FINISHED:
        raise LobbyError("Игра уже завершена")
    game.status = Game.Status.FINISHED
    game.finished_at = timezone.now()
    game.save(update_fields=["status", "finished_at"])
    log(game, "Игра завершена поражением" if defeat else "Игра завершена")
    broadcast_game_update(game, {"action": "game_finished"})
    return game


def log(game: Game, message: str) -> GameLog:
    """Добавляет запись в журнал партии."""
    return GameLog.objects.create(
        game=game,
        round=game.current_round,
        phase=game.current_phase,
        message=message,
    )


def broadcast_game_update(game: Game, event: dict[str, Any] | None = None) -> None:
    """Рассылает обновление игры всем подключённым WebSocket-клиентам.

    Вызывается после изменений в лобби/партии. Использует слой каналов
    Channels (Redis). Если Redis недоступен — молча игнорируем, чтобы
    не ломать основной сценарий (WebSocket — вспомогательный канал).
    """
    from asgiref.sync import async_to_sync
    from channels.layers import get_channel_layer

    channel_layer = get_channel_layer()
    if channel_layer is None:
        return
    try:
        async_to_sync(channel_layer.group_send)(
            f"game_{game.code}",
            {"type": "game_update", "event": event or {}, "game": None},
        )
    except Exception:  # noqa: BLE001
        # Redis может быть недоступен — не критично для основного API
        pass

# ---------------------------------------------------------------------------
# Игровые действия (фаза действий / бой / передача жетона)
# ---------------------------------------------------------------------------


def _apply_outcome(game: Game) -> dict[str, Any] | None:
    """Завершает партию по правилам, если в state задан `outcome`.

    `state["outcome"]` выставляют правила: `advance_mystery` при победе
    (разгадано `required` тайн) или `op=end_game` (поражение/победа по
    карте). Партия переводится в `finished`, пишется лог и broadcast.
    Возвращает `{"outcome": ...}` или None, если завершать нечего.
    """
    state = game.state or {}
    outcome = state.get("outcome")
    if not outcome or game.status == Game.Status.FINISHED:
        return None
    game.status = Game.Status.FINISHED
    game.finished_at = timezone.now()
    game.save(update_fields=["status", "finished_at"])
    victory = outcome == "victory"
    log(game, "Сыщики победили!" if victory else "Сыщики проиграли")
    broadcast_game_update(
        game, {"action": "game_finished", "outcome": outcome})
    return {"outcome": outcome}


def _require_in_progress(game: Game) -> None:
    """Действия доступны только в идущей партии."""
    if game.status != Game.Status.IN_PROGRESS:
        raise LobbyError("Партия не идёт")


def _player_of(game: Game, user) -> Player:
    player = Player.objects.filter(game=game, user=user).first()
    if not player:
        raise LobbyError("Вы не участник этой партии")
    return player


def _actor_user(game: Game, actor_id: int):
    """User сыщика-исполнителя (для логов отложенных намерений)."""
    player = Player.objects.select_related("user").filter(id=actor_id).first()
    return player.user if player is not None else None


def _execute_action(
    game: Game,
    actor_id: int,
    action: str,
    payload: ActionPayload,
    *,
    use_options: list[str] | None = None,
    actor_user=None,
    preset_check=None,
    skip_register: bool = False,
) -> dict[str, Any]:
    """Непосредственное выполнение действия (после pre-flight выбора).

    `preset_check`/`skip_register` — продолжение действия после паузы на
    выбор перебросов (`CheckActionResume`).
    """
    from apps.game.engine import actions as actions_mod
    from apps.game.engine.phases import PhaseError

    try:
        result = actions_mod.perform_action(
            game, actor_id, action, payload,
            use_options=use_options or [],
            preset_check=preset_check, skip_register=skip_register)
    except (actions_mod.ActionError, PhaseError) as e:
        raise LobbyError(str(e))
    game.save(update_fields=["state", "current_phase", "current_round"])
    actor_user = actor_user or _actor_user(game, actor_id)
    name = actor_user.name if actor_user is not None else f"Игрок {actor_id}"
    log(game, f"{name}: действие {action}")
    data = result.model_dump(by_alias=True)
    broadcast_game_update(game, {"action": "action_performed", "result": data})
    _apply_outcome(game)
    return data


def _execute_fight(
    game: Game,
    actor_id: int,
    token_id: int,
    combat_pending,
    *,
    use_options: list[str] | None = None,
    actor_user=None,
) -> dict[str, Any]:
    """Непосредственный бой (после pre-flight выбора опций)."""
    from apps.game.engine import combat, reactions

    try:
        result = combat.fight_monster(
            game, actor_id, token_id, use_options=use_options or [])
    except combat.CombatError as e:
        raise LobbyError(str(e))
    # Снимаем ТОЛЬКО тот бой, который ждали. Если бой приостановлен на
    # реакцию/выбор способности, боевой pending уже заменён паузой —
    # его не трогаем, а послебоевые шаги засады переехали в неё (см. combat).
    aftermath = None
    if combat_pending is not None and result.pending_reaction is None:
        aftermath = combat.apply_combat_aftermath(
            game, combat_pending,
            monster_defeated=bool(result.monster_defeated))
        reactions.remove_pending(game, combat_pending.id)
    game.save(update_fields=["state"])
    actor_user = actor_user or _actor_user(game, actor_id)
    name = actor_user.name if actor_user is not None else f"Игрок {actor_id}"
    log(game, f"{name}: бой с монстром {result.monster}")
    data = result.model_dump(by_alias=True)
    if aftermath is not None:
        data["aftermath"] = aftermath.model_dump(by_alias=True)
    broadcast_game_update(game, {"action": "combat", "result": data})
    _apply_outcome(game)
    return data


def _execute_encounter(
    game: Game,
    actor_id: int,
    kind: str,
    *,
    zone: str | None = None,
    choice=None,
    use_options: list[str] | None = None,
    actor_user=None,
) -> dict[str, Any]:
    """Непосредственный розыгрыш контакта (после pre-flight выбора)."""
    from apps.game.engine import encounters

    try:
        result = encounters.resolve_encounter(
            game, actor_id, kind, zone=zone, choice=choice,
            use_options=use_options or [])
    except encounters.EncounterError as e:
        raise LobbyError(str(e))
    game.save(update_fields=["state"])
    actor_user = actor_user or _actor_user(game, actor_id)
    name = actor_user.name if actor_user is not None else f"Игрок {actor_id}"
    if result.card is not None:
        log(game, f"{name}: контакт «{result.card.name}»")
    else:
        # 3100 «Тщательно оберегаемые секреты»: вместо поискового контакта
        # монстр нападает из засады.
        log(game, f"{name}: монстр нападает из засады")
    data = result.model_dump(by_alias=True)
    broadcast_game_update(game, {"action": "encounter_resolved", "result": data})
    _apply_outcome(game)
    return data


def _execute_intent(game: Game, user, intent) -> dict[str, Any]:
    """Выполняет отложенное намерение (action/fight/encounter) после ответов."""
    from apps.game.engine.actions import ACTION_PAYLOADS
    from apps.game.engine.state_models import Choice, PendingChoice

    if intent.kind == "action":
        action = intent.action or ""
        payload_cls = ACTION_PAYLOADS.get(action)
        if payload_cls is None:
            raise LobbyError(f"Неизвестное отложенное действие: {action}")
        payload = payload_cls.model_validate(intent.payload or {})
        return _execute_action(
            game, intent.actor_id, action, payload,
            use_options=list(intent.selected),
            actor_user=_actor_user(game, intent.actor_id))
    if intent.kind == "fight":
        combat_pending = None
        if intent.combat_pending:
            combat_pending = PendingChoice.model_validate(intent.combat_pending)
        return _execute_fight(
            game, intent.actor_id, int(intent.token_id or 0), combat_pending,
            use_options=list(intent.selected),
            actor_user=_actor_user(game, intent.actor_id))
    if intent.kind == "encounter":
        choice = None
        if intent.choice:
            choice = Choice.model_validate(intent.choice)
        return _execute_encounter(
            game, intent.actor_id, intent.encounter_kind or "",
            zone=intent.zone, choice=choice,
            use_options=list(intent.selected),
            actor_user=_actor_user(game, intent.actor_id))
    raise LobbyError("Неизвестное отложенное намерение")


@transaction.atomic
def perform_action(
    user, game: Game, action: str, payload: ActionPayload
) -> dict[str, Any]:
    """Выполняет действие фазы действий от имени игрока.

    payload — типизированная модель действия (валидируется Django Ninja
    на границе API); сервис только пробрасывает её в движок.
    """
    from apps.game.engine import phases
    from apps.game.engine.phases import PhaseError

    _require_in_progress(game)
    player = _player_of(game, user)
    from apps.game.engine import reactions

    if reactions.get_pending(game) is not None:
        raise LobbyError("Сначала разрешите ожидающий выбор")
    try:
        phases.validate_action(game, player.id, action)
    except PhaseError as e:
        raise LobbyError(str(e))
    from apps.game.engine import options
    from apps.game.engine.state_models import PendingIntent

    intent = PendingIntent(
        kind="action", actor_id=player.id, action=action,
        payload=payload.model_dump())
    if options.begin_intent(game, intent):
        game.save(update_fields=["state"])
        data = options.pending_response(game)
        broadcast_game_update(
            game, {"action": "choices_requested", "result": data})
        return data
    return _execute_action(
        game, player.id, action, payload, use_options=[], actor_user=user)


def local_move(user, game: Game, to_location: str) -> dict[str, Any]:
    """Перемещение по местному пути (без действия, раз в раунд)."""
    from apps.game.engine import actions as actions_mod

    _require_in_progress(game)
    player = _player_of(game, user)
    try:
        result = actions_mod.do_local_move(
            game, player.id, to_location=to_location
        )
    except actions_mod.ActionError as e:
        raise LobbyError(str(e))
    game.save(update_fields=["state"])
    log(game, f"{user.name}: местный путь "
              f"{result.from_location} -> {result.to_location}")
    data = result.model_dump(by_alias=True)
    broadcast_game_update(game, {"action": "local_move", "result": data})
    _apply_outcome(game)
    return data


@transaction.atomic
def activate_card(
    user, game: Game, card_id: int, *, choice: Choice | None = None
) -> dict[str, Any]:
    """Активирует активную способность имущества («Раз в раунд …»).

    Способность `trigger="on_activate"` («Раз в раунд в фазу Действий вы
    можете …», 4535 «Рэндольф Картер»): доступна только активному сыщику
    в его ход фазы Действий, НЕ тратит действие. Ограничение «раз в
    раунд» — на компонент (`GameState.activated_cards`).
    """
    from apps.game.engine import actions as actions_mod, phases, reactions

    _require_in_progress(game)
    player = _player_of(game, user)
    if reactions.get_pending(game) is not None:
        raise LobbyError("Сначала разрешите ожидающий выбор")
    turn = phases.get_turn_state(game)
    if turn.phase != phases.PHASE_ACTION:
        raise LobbyError("Сейчас не фаза действий")
    if turn.active_player_id != player.id:
        raise LobbyError("Сейчас не ваш ход")
    try:
        result = actions_mod.do_activate(
            game, player.id, card_id=card_id, choice=choice)
    except actions_mod.ActionError as e:
        raise LobbyError(str(e))
    game.save(update_fields=["state"])
    log(game, f"{user.name}: активная способность карты {card_id}")
    data = result.model_dump(by_alias=True)
    broadcast_game_update(game, {"action": "card_activated", "result": data})
    _apply_outcome(game)
    return data


@transaction.atomic
def pass_turn(user, game: Game) -> dict[str, Any]:
    """Завершает ход активного игрока (передаёт следующему / меняет фазу)."""
    from apps.game.engine import phases

    _require_in_progress(game)
    player = _player_of(game, user)
    turn = phases.get_turn_state(game)
    if turn.active_player_id != player.id:
        raise LobbyError("Сейчас не ваш ход")
    try:
        new_turn = phases.advance_turn(game)
    except phases.PhaseError as e:
        raise LobbyError(str(e))
    game.save(update_fields=["state", "current_phase", "current_round"])
    log(game, f"{user.name}: ход завершён")
    turn_dict = new_turn.model_dump()
    broadcast_game_update(game, {"action": "turn_passed", "turn": turn_dict})
    _apply_outcome(game)
    return turn_dict


@transaction.atomic
def fight(
    user, game: Game, token_id: int
) -> dict[str, Any]:
    """Бой сыщика с монстром (с pre-flight опциями «можете»).

    Перебросы кубиков в проверках боя — строгий optional после броска
    (`pending kind="check_reroll"`), см. `resolve_reaction`.
    """
    from apps.game.engine import options, reactions
    from apps.game.engine.state_models import PendingIntent

    _require_in_progress(game)
    player = _player_of(game, user)
    pending = reactions.get_pending(game)
    combat_pending = None
    if pending is not None:
        if pending.kind != "combat":
            raise LobbyError("Сначала разрешите ожидающий выбор")
        if pending.player_id != player.id:
            raise LobbyError("Сейчас бой ждёт другого сыщика")
        if pending.monster_token_id != token_id:
            raise LobbyError("Сейчас нужно сразиться с другим монстром")
        combat_pending = pending
    intent = PendingIntent(
        kind="fight", actor_id=player.id, token_id=token_id,
        combat_pending=(
            combat_pending.model_dump() if combat_pending is not None else None
        ),
    )
    if options.begin_intent(game, intent):
        # Боевой pending переносится в намерение: confirm становится головой.
        if combat_pending is not None:
            reactions.remove_pending(game, combat_pending.id)
        game.save(update_fields=["state"])
        data = options.pending_response(game)
        broadcast_game_update(
            game, {"action": "choices_requested", "result": data})
        return data
    return _execute_fight(
        game, player.id, token_id, combat_pending,
        use_options=[], actor_user=user)


@transaction.atomic
def resolve_encounter(
    user,
    game: Game,
    kind: str,
    *,
    zone: str | None = None,
    choice: Choice | None = None,
) -> dict[str, Any]:
    """Разыгрывает контакт в фазе контактов (с pre-flight опциями «можете»).

    Перебросы кубиков в проверках контакта — строгий optional после броска
    (`pending kind="check_reroll"`).
    """
    from apps.game.engine import encounters, options, phases
    from apps.game.engine.state_models import PendingIntent

    _require_in_progress(game)
    player = _player_of(game, user)

    turn = phases.get_turn_state(game)
    if turn.phase != phases.PHASE_ENCOUNTER:
        raise LobbyError("Сейчас не фаза контактов")
    if turn.active_player_id != player.id:
        raise LobbyError("Сейчас не ваш ход")
    from apps.game.engine import reactions

    if reactions.get_pending(game) is not None:
        raise LobbyError("Сначала разрешите ожидающий выбор")
    if not encounters.is_encounter_available(game, player.id, kind):
        raise LobbyError(f"Контакт «{kind}» недоступен в этой локации")

    intent = PendingIntent(
        kind="encounter", actor_id=player.id, encounter_kind=kind,
        zone=zone,
        choice=choice.model_dump() if choice is not None else {})
    if options.begin_intent(game, intent):
        game.save(update_fields=["state"])
        data = options.pending_response(game)
        broadcast_game_update(
            game, {"action": "choices_requested", "result": data})
        return data
    return _execute_encounter(
        game, player.id, kind, zone=zone, choice=choice,
        use_options=[], actor_user=user)


@transaction.atomic
def resolve_mythos(user, game: Game) -> dict[str, Any]:
    """Разыгрывает верхнюю карту Мифа (фаза Мифа, ход ведущего).

    Проверяет, что сейчас фаза Мифа и ход ведущего, тянет карту и
    разыгрывает её слева направо (знамение/врата/наплыв/улики/текст).
    Сохраняет state и рассылает обновление.
    """
    from apps.game.engine import mythos, phases

    _require_in_progress(game)
    player = _player_of(game, user)

    turn = phases.get_turn_state(game)
    if turn.phase != phases.PHASE_MYTHOS:
        raise LobbyError("Сейчас не фаза Мифа")
    if game.lead_investigator_id != player.id:
        raise LobbyError("Карту Мифа разыгрывает ведущий")

    try:
        result = mythos.resolve_mythos(game)
    except mythos.MythosError as e:
        raise LobbyError(str(e))

    game.save(update_fields=["state"])
    log(game, f"{user.name}: карта Мифа «{result.card.name}»")
    payload = result.model_dump(by_alias=True)
    broadcast_game_update(game, {
        "action": "mythos_resolved", "result": payload})
    _apply_outcome(game)
    return payload


@transaction.atomic
def resolve_reaction(
    user, game: Game, reaction_id: str, apply: bool,
    *, location: str | None = None, choice=None,
) -> dict[str, Any]:
    """Разрешает ожидающую реакцию (применить/отказаться) и продолжает.

    Два вида продолжения (resume.kind):
    - "effect_loss" — потеря здоровья/рассудка вне боя (из effects._op_lose):
      применяем остаток потери к цели (target_player_id);
    - иначе (бой) — combat.resume_after_reaction (продолжение боя).
    """
    from apps.game.engine import combat, reactions

    _require_in_progress(game)
    player = _player_of(game, user)
    try:
        res = reactions.resolve(
            game, player.id, reaction_id, apply,
            location=location, choice=choice)
    except reactions.ReactionError as e:
        raise LobbyError(str(e))

    resume_result = None
    aftermath = None
    intent_result = None
    pending = res.pending
    resume = pending.resume
    from apps.game.engine.state_models import (
        CheckActionResume,
        CheckCombatResume,
        EffectLossResume,
    )

    if isinstance(resume, EffectLossResume):
        resume_result = _resume_effect_loss(game, res, resume)
    elif isinstance(resume, CheckActionResume):
        if res.check is not None:
            resume_result = _resume_action_check(game, user, res, resume)
    elif isinstance(resume, CheckCombatResume):
        if res.check is not None:
            resume_result, aftermath = _resume_combat_check(
                game, res, resume)
    elif resume is not None and pending.kind != "check_reroll":
        # Продолжаем бой с остатком потери
        try:
            resume_result = combat.resume_after_reaction(
                game, player.id, remaining_loss=res.remaining,
                resume=resume)
        except combat.CombatError as e:
            raise LobbyError(str(e))
        # Боевой контакт завершён: применяем «если победили / иначе».
        # Если бой снова приостановлен (выбор способности монстра) —
        # контакт ещё не закончен: новый выбор делаем текущим (голова
        # очереди) и переносим в него исходы боя.
        new_pending = getattr(resume_result, "pending_reaction", None)
        if new_pending is None:
            aftermath = combat.apply_combat_aftermath(
                game, pending,
                monster_defeated=bool(
                    getattr(resume_result, "monster_defeated", False)))
        else:
            reactions.adopt_combat_pending(game, pending, new_pending.id)

    if pending.kind == "confirm":
        from apps.game.engine import options as options_mod

        intent = options_mod.take_ready_intent(game)
        if intent is not None:
            intent_result = _execute_intent(game, user, intent)
    game.save(update_fields=["state"])
    kind = pending.kind
    label = {"reaction": "реакция", "optional": "необязательный шаг",
             "grant": "передача действия", "location": "выбор локации",
             "skill": "выбор навыка", "player": "выбор сыщика",
             "monster": "выбор монстра", "confirm": "выбор опций",
             "item": "выбор предмета", "items": "выбор предметов",
             "check_reroll": "выбор переброса",
             "choose_effect": "выбор эффекта", "gate": "выбор врат"}.get(
                 kind, "выбор")
    log(game, f"{user.name}: {label} {'применён' if apply else 'отклонён'}")
    # API/WebSocket получают JSON — модели конвертируем в dict.
    if resume_result is not None and hasattr(resume_result, "model_dump"):
        resume_payload = resume_result.model_dump(by_alias=True)
    else:
        resume_payload = resume_result
    payload = {
        "reaction": res.model_dump(by_alias=True),
        "resume": resume_payload,
        "aftermath": (
            aftermath.model_dump(by_alias=True)
            if aftermath is not None else None
        ),
        "intent_result": intent_result,
    }
    broadcast_game_update(game, {
        "action": "reaction_resolved",
        "result": payload,
    })
    _apply_outcome(game)
    return payload


def _resume_effect_loss(
    game: Game,
    res: ReactionResolveResult,
    resume: EffectLossResume,
) -> EffectLossResult:
    """Применяет остаток потери (вне боя) к цели после ответа на реакцию."""
    from apps.game.engine.results import EffectLossResult
    from apps.game.engine.state import get_investigator, save_investigator
    from apps.game.engine.state_models import EffectLossResume

    target_id = resume.target_player_id
    event = resume.event
    remaining = res.remaining
    inv = get_investigator(game, target_id)
    if inv is None:
        raise LobbyError("Цель потери не найдена в партии")

    result = EffectLossResult(
        target_player_id=target_id,
        event=event,
        remaining_loss=remaining,
    )
    if remaining > 0:
        if event == "health_lost":
            inv.health = max(0, inv.health - remaining)
        elif event == "sanity_lost":
            inv.sanity = max(0, inv.sanity - remaining)
    if inv.health <= 0 or inv.sanity <= 0:
        inv.defeated = True
        result.defeated = True

    save_investigator(game, target_id, inv)
    return result


def _resume_action_check(
    game: Game, user, res: ReactionResolveResult, resume: CheckActionResume
) -> dict[str, Any]:
    """Продолжает действие после завершения приостановленной проверки.

    Проверка уже финализирована (`res.check`): повторно вызываем действие
    с готовым результатом (`preset_check`, без повторной регистрации).
    """
    from apps.game.engine.actions import ACTION_PAYLOADS
    from apps.game.engine.dice import CheckResult

    payload_cls = ACTION_PAYLOADS.get(resume.action)
    if payload_cls is None:
        raise LobbyError(f"Неизвестное отложенное действие: {resume.action}")
    payload = payload_cls.model_validate(resume.payload or {})
    summary = res.check
    preset = CheckResult(
        skill=summary.skill,
        dice_count=int(summary.dice_count),
        rolls=list(summary.rolls),
        successes=int(summary.successes),
        clues_spent=int(summary.clues_spent),
    )
    return _execute_action(
        game, int(res.pending.player_id), resume.action, payload,
        use_options=list(resume.use_options or ()),
        actor_user=user, preset_check=preset, skip_register=True,
    )


def _resume_combat_check(
    game: Game, res: ReactionResolveResult, resume: CheckCombatResume
):
    """Продолжает бой после завершения приостановленной проверки.

    Возвращает (результат боя, aftermath засады | None). Если бой снова
    приостановлен — новый выбор становится текущим (голова очереди).
    """
    from apps.game.engine import combat, reactions
    from apps.game.engine.dice import CheckResult

    summary = res.check
    preset = CheckResult(
        skill=summary.skill,
        dice_count=int(summary.dice_count),
        rolls=list(summary.rolls),
        successes=int(summary.successes),
        clues_spent=int(summary.clues_spent),
    )
    try:
        result = combat.resume_after_check(
            game, int(res.pending.player_id), preset, resume)
    except combat.CombatError as e:
        raise LobbyError(str(e))
    aftermath = None
    new_pending = getattr(result, "pending_reaction", None)
    if new_pending is None:
        aftermath = combat.apply_combat_aftermath(
            game, res.pending,
            monster_defeated=bool(getattr(result, "monster_defeated", False)))
    else:
        reactions.adopt_combat_pending(game, res.pending, new_pending.id)
    return result, aftermath


@transaction.atomic
def transfer_lead(user, game: Game, to_player_id: int) -> dict[str, Any]:
    """Передаёт жетон ведущего (в конце фазы Мифа)."""
    from apps.game.engine import phases

    _require_in_progress(game)
    player = _player_of(game, user)
    if game.lead_investigator_id != player.id:
        raise LobbyError("Передать жетон может только ведущий")
    try:
        phases.transfer_lead(game, to_player_id)
    except phases.PhaseError as e:
        raise LobbyError(str(e))
    game.save(update_fields=["lead_investigator"])
    log(game, f"Жетон ведущего передан игроку {to_player_id}")
    broadcast_game_update(game, {"action": "lead_transferred"})
    return {"lead_investigator_id": game.lead_investigator_id}


# Колоды в state, порядок которых скрыт от клиентов (публично — только
# количество оставшихся карт и открытый сброс).
HIDDEN_DECK_KEYS = (
    "monster_deck", "condition_deck", "asset_deck", "artifact_deck",
    "spell_deck", "unique_deck", "gate_deck", "clue_deck",
    "mystery_deck",
)


def _public_deck(deck: dict[str, Any]) -> dict[str, Any]:
    """Публичный вид колоды: остаток и сброс (порядок карт скрыт).

    Жетоны врат, перевёрнутые лицом вверх в стопке (`face_up`, Мир грёз),
    открыты по правилам — отдаются списком `revealed` (порядок стопки при
    этом не раскрывается: остальные жетоны скрыты).
    """
    cards = list(deck.get("cards") or [])
    result: dict[str, Any] = {
        "remaining": len(cards),
        "discard": list(deck.get("discard") or []),
    }
    revealed = [
        card for card in cards
        if isinstance(card, dict) and card.get("face_up")
    ]
    if revealed:
        result["revealed"] = revealed
    return result


def _public_state(state: dict[str, Any]) -> dict[str, Any]:
    """Состояние для клиента: без скрытого порядка колод.

    Сброс лежит лицом вверх (открыт по правилам), порядок колод —
    скрытая информация. Колоды контактов/мифов тоже отдаём счётчиками.
    """
    import copy

    public = copy.deepcopy(state)
    for key in HIDDEN_DECK_KEYS:
        deck = public.get(key)
        if isinstance(deck, dict):
            public[key] = _public_deck(deck)
    decks = public.get("encounter_decks")
    if isinstance(decks, dict):
        public["encounter_decks"] = {
            code: _public_deck(deck) if isinstance(deck, dict) else deck
            for code, deck in decks.items()
        }
    mythos = public.get("mythos_deck")
    if isinstance(mythos, list):
        index = int(public.get("mythos_index") or 0)
        public["mythos_deck"] = []
        public["mythos_remaining"] = max(0, len(mythos) - index)
    # Улики на поле лежат лицом вниз: лицо жетона (token_location_id) —
    # скрытая информация, наружу отдаём только локацию улики.
    clues = public.get("clues_on_board")
    if isinstance(clues, list):
        public["clues_on_board"] = [
            {"location_id": clue.get("location_id")}
            if isinstance(clue, dict) else clue
            for clue in clues
        ]
    return public


def get_game_state(game: Game) -> dict[str, Any]:
    """Возвращает игровое состояние (state) и прогресс хода.

    `state` — публичный вид: без скрытого порядка колод (см.
    `_public_state`); сброс и резерв остаются открытыми.
    """
    from apps.game.engine import phases

    return {
        "state": _public_state(game.state or {}),
        "turn": phases.get_turn_state(game).model_dump(),
        "current_round": game.current_round,
        "current_phase": game.current_phase,
        "lead_investigator_id": game.lead_investigator_id,
    }
