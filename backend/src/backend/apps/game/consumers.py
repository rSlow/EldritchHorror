"""WebSocket-консьюмеры для партии.

Лобби-канал: клиенты подключаются к /ws/game/{code}/ и получают
обновления состояния комнаты в реальном времени. При подключении
отправляется полный снапшот, далее — инкрементальные события.

Аутентификация: JWT-токен передаётся в query-параметре ?token=...
(браузерный WebSocket не умеет кастомные заголовки).
"""

from __future__ import annotations

import json

from channels.db import database_sync_to_async
from channels.generic.websocket import AsyncWebsocketConsumer
from django.contrib.auth import get_user_model
from ninja_jwt.tokens import AccessToken

from apps.game.models import Game, Player

User = get_user_model()


@database_sync_to_async
def get_user_from_token(token: str):
    """Возвращает пользователя по JWT access-токену или None."""
    try:
        access = AccessToken(token)
        return User.objects.get(id=access["user_id"])
    except Exception:  # noqa: BLE001
        return None


@database_sync_to_async
def get_game_snapshot(code: str, user) -> dict | None:
    """Собирает снапшот комнаты для отправки клиенту.

    Возвращает None, если пользователь не участник или комнаты нет.
    """
    game = Game.objects.filter(code=code.upper()).first()
    if not game:
        return None
    if not Player.objects.filter(game=game, user=user).exists():
        return None

    players = []
    for p in game.players.select_related("user", "investigator").all():
        players.append(
            {
                "id": p.id,
                "user_id": p.user_id,
                "user_name": p.user.name,
                "investigator": (
                    {"id": p.investigator.id, "name": p.investigator.name}
                    if p.investigator
                    else None
                ),
                "seat_order": p.seat_order,
                "is_ready": p.is_ready,
            }
        )

    return {
        "id": game.id,
        "code": game.code,
        "name": game.name,
        "status": game.status,
        "host_id": game.host_id,
        "max_players": game.max_players,
        "turn_order_mode": game.turn_order_mode,
        "ancient": (
            {"id": game.ancient.id, "name": game.ancient.name}
            if game.ancient
            else None
        ),
        "expansions": [
            {"code": e.code, "name": e.name, "kind": e.kind}
            for e in game.expansions.all()
        ],
        "players": players,
        "has_password": bool(game.password_hash),
        "current_round": game.current_round,
        "current_phase": game.current_phase,
        "lead_investigator_id": game.lead_investigator_id,
    }


class LobbyConsumer(AsyncWebsocketConsumer):
    """WebSocket для лобби/партии.

    Группа: game_{code}. Все участники получают broadcast при изменениях.
    """

    async def connect(self):
        self.code = self.scope["url_route"]["kwargs"]["code"].upper()
        self.group_name = f"game_{self.code}"

        # Токен из query-строки
        query = self.scope.get("query_string", b"").decode()
        token = ""
        for part in query.split("&"):
            if part.startswith("token="):
                token = part[len("token="):]
                break

        if not token:
            await self.close(code=4001)
            return

        self.user = await get_user_from_token(token)
        if not self.user:
            await self.close(code=4001)
            return

        snapshot = await get_game_snapshot(self.code, self.user)
        if snapshot is None:
            await self.close(code=4003)
            return

        await self.channel_layer.group_add(self.group_name, self.channel_name)
        await self.accept()

        # Отправляем полный снапшот при подключении
        await self.send(
            text_data=json.dumps({"type": "snapshot", "game": snapshot})
        )

    async def disconnect(self, close_code):
        if hasattr(self, "group_name"):
            await self.channel_layer.group_discard(
                self.group_name, self.channel_name
            )

    async def receive(self, text_data=None, bytes_data=None):
        """Клиент может запросить обновление снапшота."""
        if not text_data:
            return
        try:
            data = json.loads(text_data)
        except json.JSONDecodeError:
            return
        if data.get("type") == "refresh":
            snapshot = await get_game_snapshot(self.code, self.user)
            if snapshot:
                await self.send(
                    text_data=json.dumps({"type": "snapshot", "game": snapshot})
                )

    # --- Обработчики broadcast-событий из группы ---

    async def game_update(self, event):
        """Событие обновления игры (рассылается из сервисов)."""
        await self.send(
            text_data=json.dumps(
                {"type": "update", "event": event.get("event", {}), "game": event.get("game")}
            )
        )
