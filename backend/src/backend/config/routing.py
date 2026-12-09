"""Маршруты WebSocket (Django Channels)."""

from django.urls import re_path

from apps.game.consumers import LobbyConsumer

websocket_urlpatterns = [
    # /ws/game/{code}/?token=...
    re_path(r"^ws/game/(?P<code>[A-Za-z0-9]+)/$", LobbyConsumer.as_asgi()),
]
