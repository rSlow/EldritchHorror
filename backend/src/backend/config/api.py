"""Главный API django-ninja: собирает все роутеры приложений.

OpenAPI-схема доступна по /api/openapi.json (для генерации типов на фронте).
"""

from ninja import NinjaAPI
from ninja_jwt.routers.obtain import obtain_pair_router
from ninja_jwt.routers.verify import verify_router

from apps.game.api import router as game_router
from apps.users.api import router as users_router

api = NinjaAPI(
    title="Eldritch Horror API",
    version="0.1.0",
    description="API игры «Древний ужас»",
)

# JWT: /api/token/pair (login), /api/token/refresh, /api/token/verify
api.add_router("/token", obtain_pair_router, tags=["auth"])
api.add_router("/token", verify_router, tags=["auth"])

# Пользователи: /api/users/register, /api/users/me
api.add_router("/users", users_router)

# Игра: /api/game/...
api.add_router("/game", game_router)
