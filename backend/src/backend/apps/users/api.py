"""API пользователей: регистрация и профиль.

JWT-эндпоинты (login/refresh/verify) предоставляются django-ninja-jwt
и подключаются в config/api.py.
"""

from __future__ import annotations

from django.contrib.auth import get_user_model
from ninja import Router, Schema
from ninja.errors import HttpError
from ninja_jwt.authentication import JWTAuth

User = get_user_model()

router = Router(tags=["users"])


class RegisterIn(Schema):
    email: str
    password: str
    display_name: str = ""


class UserOut(Schema):
    id: int
    email: str
    display_name: str
    name: str


class ErrorOut(Schema):
    detail: str


@router.post("/register", response={201: UserOut, 400: ErrorOut}, auth=None)
def register(request, payload: RegisterIn):
    """Регистрация нового пользователя по email и паролю."""
    email = payload.email.strip().lower()
    if not email or "@" not in email:
        raise HttpError(400, "Некорректный email")
    if len(payload.password) < 8:
        raise HttpError(400, "Пароль должен быть не короче 8 символов")
    if User.objects.filter(email=email).exists():
        raise HttpError(400, "Пользователь с таким email уже существует")

    user = User.objects.create_user(
        email=email,
        password=payload.password,
        display_name=payload.display_name.strip(),
    )
    return 201, user


@router.get("/me", response=UserOut, auth=JWTAuth())
def me(request):
    """Профиль текущего пользователя."""
    return request.user
