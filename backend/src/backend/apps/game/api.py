"""API лобби и партии (django-ninja).

Все эндпоинты требуют JWT (Bearer-токен). Логика вынесена в services.py;
здесь — только HTTP-обвязка: приём запроса, вызов сервиса, преобразование
LobbyError в HTTP 400.

Группы эндпоинтов:
- Справочники: /expansions, /ancients, /investigators
- Лобби: создание/вход/выход, выбор сыщика, готовность, настройки
- Колода мифов: /mythos-requirements, /mythos-config
- Управление партией: /start, /pause, /resume, /finish
"""

from __future__ import annotations

from enum import Enum
from typing import Annotated, Any, Literal

from ninja import Router, Schema
from ninja.errors import HttpError
from ninja_jwt.authentication import JWTAuth
from pydantic import ConfigDict, Field, RootModel

from apps.game.engine import actions
from apps.game.engine.state_models import Choice, TurnState
from apps.game import services
from apps.game.models import Card, Expansion, Game, Player
from apps.game.services import LobbyError

router = Router(tags=["game"], auth=JWTAuth())


# ---------------------------------------------------------------------------
# Схемы
# ---------------------------------------------------------------------------


class ErrorOut(Schema):
    detail: str


class ExpansionOut(Schema):
    code: str
    name: str
    kind: str


class CardBrief(Schema):
    id: int
    name: str
    card_type: str
    subtype: str = ""
    expansion_code: str | None = None


class PlayerOut(Schema):
    id: int
    user_id: int
    user_name: str
    investigator: CardBrief | None = None
    seat_order: int
    is_ready: bool


class GameOut(Schema):
    id: int
    code: str
    name: str
    status: str
    host_id: int
    max_players: int
    turn_order_mode: str
    ancient: CardBrief | None = None
    prelude: CardBrief | None = None
    expansions: list[ExpansionOut]
    players: list[PlayerOut]
    has_password: bool
    current_round: int
    current_phase: str
    lead_investigator_id: int | None = None


class CreateGameIn(Schema):
    name: str = ""
    max_players: int = 4
    password: str = ""
    expansion_codes: list[str] = []
    turn_order_mode: str = "join"


class JoinGameIn(Schema):
    code: str
    password: str = ""


class SelectInvestigatorIn(Schema):
    investigator_id: int


class ReadyIn(Schema):
    ready: bool


class UpdateSettingsIn(Schema):
    name: str | None = None
    max_players: int | None = None
    turn_order_mode: str | None = None
    ancient_id: int | None = None
    expansion_codes: list[str] | None = None
    prelude_id: int | None = None


class MythosColorConfig(Schema):
    """Сложности карт одного цвета на этапе колоды мифов."""

    easy: int = 0
    normal: int = 0
    hard: int = 0


class MythosStageConfig(Schema):
    """Конфигурация этапа: количество карт по цветам."""

    green: MythosColorConfig = Field(default_factory=MythosColorConfig)
    yellow: MythosColorConfig = Field(default_factory=MythosColorConfig)
    blue: MythosColorConfig = Field(default_factory=MythosColorConfig)


class MythosConfig(Schema):
    """Конфигурация колоды мифов (этапы → цвета → сложности)."""

    model_config = ConfigDict(extra="allow")

    stage_1: MythosStageConfig = Field(default_factory=MythosStageConfig)
    stage_2: MythosStageConfig = Field(default_factory=MythosStageConfig)
    stage_3: MythosStageConfig = Field(default_factory=MythosStageConfig)


class MythosConfigIn(Schema):
    config: MythosConfig


class MythosStage(str, Enum):
    """Этапы колоды мифов."""

    STAGE_1 = "stage_1"
    STAGE_2 = "stage_2"
    STAGE_3 = "stage_3"


class MythosColorRequirement(Schema):
    """Сколько карт каждого цвета нужно на этапе (таблица Древнего)."""

    green: int = 0
    yellow: int = 0
    blue: int = 0


class MythosRequirements(RootModel[dict[MythosStage, MythosColorRequirement]]):
    """Требования к колоде мифов: этап → цвета."""


class MythosRequirementsOut(Schema):
    requirements: MythosRequirements


# ---------------------------------------------------------------------------
# Хелперы
# ---------------------------------------------------------------------------


def _card_brief(card: Card | None) -> CardBrief | None:
    if not card:
        return None
    return CardBrief(
        id=card.id,
        name=card.name,
        card_type=card.card_type,
        subtype=card.subtype,
        expansion_code=card.expansion.code if card.expansion else None,
    )


def _player_out(p: Player) -> PlayerOut:
    return PlayerOut(
        id=p.id,
        user_id=p.user_id,
        user_name=p.user.name,
        investigator=_card_brief(p.investigator),
        seat_order=p.seat_order,
        is_ready=p.is_ready,
    )


def _game_out(game: Game) -> GameOut:
    return GameOut(
        id=game.id,
        code=game.code,
        name=game.name,
        status=game.status,
        host_id=game.host_id,
        max_players=game.max_players,
        turn_order_mode=game.turn_order_mode,
        ancient=_card_brief(game.ancient),
        prelude=_card_brief(game.prelude),
        expansions=[
            ExpansionOut(code=e.code, name=e.name, kind=e.kind)
            for e in game.expansions.all()
        ],
        players=[
            _player_out(p)
            for p in game.players.select_related("user", "investigator").all()
        ],
        has_password=bool(game.password_hash),
        current_round=game.current_round,
        current_phase=game.current_phase,
        lead_investigator_id=game.lead_investigator_id,
    )


def _get_game(code: str) -> Game:
    game = Game.objects.filter(code=code.upper()).first()
    if not game:
        raise HttpError(404, "Комната не найдена")
    return game


def _require_member(game: Game, user) -> Player:
    player = Player.objects.filter(game=game, user=user).first()
    if not player:
        raise HttpError(403, "Вы не участник этой партии")
    return player


# ---------------------------------------------------------------------------
# Справочники (для лобби)
# ---------------------------------------------------------------------------


@router.get("/expansions", response=list[ExpansionOut])
def list_expansions(request):
    """Список всех дополнений (для выбора в лобби)."""
    return [
        ExpansionOut(code=e.code, name=e.name, kind=e.kind)
        for e in Expansion.objects.all()
    ]


@router.get("/ancients", response=list[CardBrief])
def list_ancients(request, expansion_codes: str = ""):
    """Список Древних (опционально — по кодам дополнений через запятую)."""
    qs = Card.objects.filter(card_type=Card.CardType.ANCIENT.value)
    if expansion_codes:
        codes = [c.strip() for c in expansion_codes.split(",") if c.strip()]
        qs = qs.filter(expansion__code__in=codes)
    return [_card_brief(c) for c in qs]


@router.get("/investigators", response=list[CardBrief])
def list_investigators(request, expansion_codes: str = ""):
    """Список сыщиков (опционально — по кодам дополнений)."""
    qs = Card.objects.filter(card_type=Card.CardType.INVESTIGATOR.value)
    if expansion_codes:
        codes = [c.strip() for c in expansion_codes.split(",") if c.strip()]
        qs = qs.filter(expansion__code__in=codes)
    return [_card_brief(c) for c in qs]


# ---------------------------------------------------------------------------
# Лобби
# ---------------------------------------------------------------------------


@router.post("/games", response={201: GameOut, 400: ErrorOut})
def create_game(request, payload: CreateGameIn):
    """Создать комнату (хост)."""
    try:
        game = services.create_game(
            request.user,
            name=payload.name,
            max_players=payload.max_players,
            password=payload.password,
            expansion_codes=payload.expansion_codes,
            turn_order_mode=payload.turn_order_mode,
        )
    except LobbyError as e:
        raise HttpError(400, str(e))
    return 201, _game_out(game)


@router.get("/games/active", response={200: GameOut, 404: ErrorOut})
def active_game(request):
    """Активная партия текущего пользователя (если есть)."""
    game = services.get_active_game_for_user(request.user)
    if not game:
        raise HttpError(404, "Нет активной партии")
    return _game_out(game)


@router.post("/games/join", response={200: GameOut, 400: ErrorOut})
def join_game(request, payload: JoinGameIn):
    """Войти в комнату по коду."""
    try:
        services.join_game(request.user, payload.code, payload.password)
    except LobbyError as e:
        raise HttpError(400, str(e))
    game = _get_game(payload.code)
    return _game_out(game)


@router.get("/games/{code}", response=GameOut)
def get_game(request, code: str):
    """Детали комнаты."""
    game = _get_game(code)
    _require_member(game, request.user)
    return _game_out(game)


@router.post("/games/{code}/leave", response={200: dict, 400: ErrorOut})
def leave_game(request, code: str):
    """Покинуть комнату (в лобби)."""
    game = _get_game(code)
    try:
        services.leave_game(request.user, game)
    except LobbyError as e:
        raise HttpError(400, str(e))
    return {"ok": True}


@router.post("/games/{code}/investigator", response={200: PlayerOut, 400: ErrorOut})
def select_investigator(request, code: str, payload: SelectInvestigatorIn):
    """Выбрать сыщика."""
    game = _get_game(code)
    try:
        player = services.select_investigator(
            request.user, game, payload.investigator_id
        )
    except LobbyError as e:
        raise HttpError(400, str(e))
    return _player_out(player)


@router.post("/games/{code}/ready", response={200: PlayerOut, 400: ErrorOut})
def set_ready(request, code: str, payload: ReadyIn):
    """Установить готовность."""
    game = _get_game(code)
    try:
        player = services.set_ready(request.user, game, payload.ready)
    except LobbyError as e:
        raise HttpError(400, str(e))
    return _player_out(player)


@router.patch("/games/{code}/settings", response={200: GameOut, 400: ErrorOut})
def update_settings(request, code: str, payload: UpdateSettingsIn):
    """Хост: обновить настройки лобби."""
    game = _get_game(code)
    fields = payload.dict(exclude_unset=True)
    try:
        game = services.update_settings(request.user, game, **fields)
    except LobbyError as e:
        raise HttpError(400, str(e))
    return _game_out(game)


@router.get("/games/{code}/mythos-requirements", response=MythosRequirementsOut)
def mythos_requirements(request, code: str):
    """Требования к колоде мифов для выбранного Древнего."""
    game = _get_game(code)
    _require_member(game, request.user)
    if not game.ancient:
        raise HttpError(400, "Древний не выбран")
    return MythosRequirementsOut(
        requirements=MythosRequirements.model_validate(
            services.get_ancient_mythos_requirements(game.ancient)
        )
    )


@router.put("/games/{code}/mythos-config", response={200: GameOut, 400: ErrorOut})
def set_mythos_config(request, code: str, payload: MythosConfigIn):
    """Хост: задать конфигурацию колоды мифов."""
    game = _get_game(code)
    try:
        game = services.set_mythos_config(
            request.user, game, payload.config.model_dump()
        )
    except LobbyError as e:
        raise HttpError(400, str(e))
    return _game_out(game)


@router.post("/games/{code}/start", response={200: GameOut, 400: ErrorOut})
def start_game(request, code: str):
    """Хост: начать игру."""
    game = _get_game(code)
    try:
        game = services.start_game(request.user, game)
    except LobbyError as e:
        raise HttpError(400, str(e))
    return _game_out(game)


@router.post("/games/{code}/pause", response={200: GameOut, 400: ErrorOut})
def pause_game(request, code: str):
    """Хост: поставить на паузу."""
    game = _get_game(code)
    try:
        game = services.pause_game(request.user, game)
    except LobbyError as e:
        raise HttpError(400, str(e))
    return _game_out(game)


@router.post("/games/{code}/resume", response={200: GameOut, 400: ErrorOut})
def resume_game(request, code: str):
    """Хост: снять паузу."""
    game = _get_game(code)
    try:
        game = services.resume_game(request.user, game)
    except LobbyError as e:
        raise HttpError(400, str(e))
    return _game_out(game)


@router.post("/games/{code}/finish", response={200: GameOut, 400: ErrorOut})
def finish_game(request, code: str, defeat: bool = False):
    """Хост: завершить игру (опционально — поражением)."""
    game = _get_game(code)
    try:
        game = services.finish_game(request.user, game, defeat=defeat)
    except LobbyError as e:
        raise HttpError(400, str(e))
    return _game_out(game)

# ---------------------------------------------------------------------------
# Игровые действия (фаза действий / бой / жетон ведущего)
# ---------------------------------------------------------------------------


class RestActionIn(Schema):
    """Действие «Отдых»: action=rest + RestPayload."""

    action: Literal["rest"]
    payload: actions.RestPayload = Field(default_factory=actions.RestPayload)


class AcquireActionIn(Schema):
    """Действие «Приобретение активов»: action=acquire + AcquirePayload."""

    action: Literal["acquire"]
    payload: actions.AcquirePayload = Field(
        default_factory=actions.AcquirePayload
    )


class TradeActionIn(Schema):
    """Действие «Обмен»: action=trade + TradePayload (to_player_id обязателен)."""

    action: Literal["trade"]
    payload: actions.TradePayload


class TravelActionIn(Schema):
    """Действие «Путешествие»: action=travel + TravelPayload."""

    action: Literal["travel"]
    payload: actions.TravelPayload = Field(
        default_factory=actions.TravelPayload
    )


class SpecialActionIn(Schema):
    """Действие «Особое»: action=special + SpecialPayload."""

    action: Literal["special"]
    payload: actions.SpecialPayload = Field(
        default_factory=actions.SpecialPayload
    )


class LocalActionIn(Schema):
    """Действие «Местное»: action=local + LocalPayload."""

    action: Literal["local"]
    payload: actions.LocalPayload = Field(default_factory=actions.LocalPayload)


# Дискриминированный union: Django Ninja сам валидирует JSON в нужную
# модель payload по полю `action` (ошибки → HTTP 422).
ActionIn = Annotated[
    RestActionIn
    | AcquireActionIn
    | TradeActionIn
    | TravelActionIn
    | SpecialActionIn
    | LocalActionIn,
    Field(discriminator="action"),
]


class FightIn(Schema):
    token_id: int


class LocalMoveIn(Schema):
    to_location: str


class ActivateIn(Schema):
    """Активация способности имущества «Раз в раунд в фазу Действий …»."""

    card_id: int
    choice: Choice = Field(default_factory=Choice)


class TransferLeadIn(Schema):
    to_player_id: int


class ReactionIn(Schema):
    reaction_id: str
    apply: bool = True
    # kind="location": выбранная локация (id или имя из карты мира)
    location: str | None = None
    # Выбор игрока для отложенных шагов (например, card_id предмета цены)
    choice: Choice = Field(default_factory=Choice)


class EncounterIn(Schema):
    kind: str
    # Зона контакта — ключ из данных карты (Город/Глушь/Море или имя
    # локации); не произвольная структура.
    zone: str | None = None
    choice: Choice = Field(default_factory=Choice)


class GameStateOut(Schema):
    # state — сырой JSON партии (граница JSON, не игровая модель).
    state: dict[str, Any]
    turn: TurnState
    current_round: int
    current_phase: str
    lead_investigator_id: int | None = None


@router.get("/games/{code}/state", response={200: GameStateOut, 400: ErrorOut})
def get_state(request, code: str):
    """Текущее игровое состояние (state + прогресс хода)."""
    game = _get_game(code)
    _require_member(game, request.user)
    return services.get_game_state(game)


@router.post("/games/{code}/action", response={200: dict, 400: ErrorOut})
def perform_action(request, code: str, payload: ActionIn):
    """Выполнить действие фазы действий.

    Payload уже провалидирован Django Ninja в модель нужного действия
    (см. `ActionIn` — дискриминированный union по полю `action`).
    """
    game = _get_game(code)
    try:
        result = services.perform_action(
            request.user, game, payload.action, payload.payload
        )
    except LobbyError as e:
        raise HttpError(400, str(e))
    return result


@router.post("/games/{code}/pass", response={200: dict, 400: ErrorOut})
def pass_turn(request, code: str):
    """Завершить ход (передать следующему / сменить фазу)."""
    game = _get_game(code)
    try:
        turn = services.pass_turn(request.user, game)
    except LobbyError as e:
        raise HttpError(400, str(e))
    return turn


@router.post("/games/{code}/local-move", response={200: dict, 400: ErrorOut})
def local_move(request, code: str, payload: LocalMoveIn):
    """Перемещение по местному пути (без действия, раз в раунд)."""
    game = _get_game(code)
    try:
        result = services.local_move(request.user, game, payload.to_location)
    except LobbyError as e:
        raise HttpError(400, str(e))
    return result


@router.post("/games/{code}/activate", response={200: dict, 400: ErrorOut})
def activate_card(request, code: str, payload: ActivateIn):
    """Активировать активную способность имущества (не тратит действие)."""
    game = _get_game(code)
    try:
        result = services.activate_card(
            request.user, game, payload.card_id, choice=payload.choice)
    except LobbyError as e:
        raise HttpError(400, str(e))
    return result


@router.post("/games/{code}/combat", response={200: dict, 400: ErrorOut})
def fight(request, code: str, payload: FightIn):
    """Бой с монстром."""
    game = _get_game(code)
    try:
        result = services.fight(request.user, game, payload.token_id)
    except LobbyError as e:
        raise HttpError(400, str(e))
    return result


@router.post("/games/{code}/reaction", response={200: dict, 400: ErrorOut})
def resolve_reaction(request, code: str, payload: ReactionIn):
    """Разрешить ожидающую реакцию (применить/отказаться)."""
    game = _get_game(code)
    try:
        result = services.resolve_reaction(
            request.user, game, payload.reaction_id, payload.apply,
            location=payload.location, choice=payload.choice,
        )
    except LobbyError as e:
        raise HttpError(400, str(e))
    return result


@router.post("/games/{code}/lead", response={200: dict, 400: ErrorOut})
def transfer_lead(request, code: str, payload: TransferLeadIn):
    """Передать жетон ведущего (в конце фазы Мифа)."""
    game = _get_game(code)
    try:
        result = services.transfer_lead(request.user, game, payload.to_player_id)
    except LobbyError as e:
        raise HttpError(400, str(e))
    return result


@router.get("/games/{code}/encounters", response={200: dict, 400: ErrorOut})
def list_encounters(request, code: str):
    """Доступные контакты в локации текущего сыщика (фаза контактов)."""
    from apps.game.engine import encounters

    game = _get_game(code)
    player = _require_member(game, request.user)
    return {
        "available": [
            option.model_dump() for option in
            encounters.available_encounters(game, player.id)
        ],
        "pending_combat": [
            monster.model_dump() for monster in
            encounters.pending_combat(game, player.id)
        ],
    }


@router.post("/games/{code}/encounter", response={200: dict, 400: ErrorOut})
def resolve_encounter(request, code: str, payload: EncounterIn):
    """Разыграть контакт (вытянуть карту и применить эффект)."""
    game = _get_game(code)
    try:
        result = services.resolve_encounter(
            request.user, game, payload.kind,
            zone=payload.zone, choice=payload.choice,
        )
    except LobbyError as e:
        raise HttpError(400, str(e))
    return result


@router.post("/games/{code}/mythos", response={200: dict, 400: ErrorOut})
def resolve_mythos(request, code: str):
    """Разыграть верхнюю карту Мифа (фаза Мифа, ход ведущего)."""
    game = _get_game(code)
    try:
        result = services.resolve_mythos(request.user, game)
    except LobbyError as e:
        raise HttpError(400, str(e))
    return result
