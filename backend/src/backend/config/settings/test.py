"""Настройки для прогона тестов.

Наследует dev-настройки и ускоряет то, что не влияет на логику тестов:
- быстрый хешер паролей (MD5 вместо PBKDF2) — создание пользователей в
  setUp перестаёт занимать ~0.3с на каждого (главный источник медленных
  тестов);
- отключённые валидаторы паролей.

Запуск: DJANGO_SETTINGS_MODULE=config.settings.test manage.py test ...
"""

from .dev import *  # noqa: F401, F403

# Быстрый хешер паролей — только для тестов.
PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.MD5PasswordHasher",
]

# Валидаторы паролей в тестах не нужны.
AUTH_PASSWORD_VALIDATORS = []
