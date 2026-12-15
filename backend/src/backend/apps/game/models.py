"""Модели данных игры «Древний ужас».

На этом этапе (Этап 0) — только справочники карт и дополнений.
Игровые модели (Game, Player, Room) появятся на Этапе 1.
"""

from __future__ import annotations

from django.db import models


class Expansion(models.Model):
    """Дополнение (набор карт).

    code — короткий код набора (core, fl, mom, ...), используется для
    фильтрации колод при выборе дополнений в лобби.
    """

    code = models.CharField(max_length=32, unique=True)
    name = models.CharField(max_length=128)
    kind = models.CharField(max_length=64, blank=True)
    description = models.TextField(blank=True)
    # Порядок вывода (базовая игра — первая)
    sort_order = models.PositiveIntegerField(default=0)

    class Meta:
        ordering = ["sort_order", "name"]
        verbose_name = "Дополнение"
        verbose_name_plural = "Дополнения"

    def __str__(self) -> str:
        return self.name


class Card(models.Model):
    """Карта (или лист сыщика/Древнего).

    Общие поля вынесены в колонки для запросов/фильтрации, а вся
    специфика типа (зоны контактов, способности Древнего, навыки сыщика
    и т.п.) хранится в JSON-поле `data`.
    """

    class CardType(models.TextChoices):
        ASSET = "Актив", "Актив"
        UNIQUE_ASSET = "Уникальный актив", "Уникальный актив"
        SPELL = "Заклинание", "Заклинание"
        ARTIFACT = "Артефакт", "Артефакт"
        CONDITION = "Состояние", "Состояние"
        TALENT = "Талант", "Талант"
        MONSTER = "Монстр", "Монстр"
        EPIC_MONSTER = "Эпический монстр", "Эпический монстр"
        ENCOUNTER = "Контакт", "Контакт"
        MYTHOS = "Карта Мифа", "Карта Мифа"
        INVESTIGATOR = "Лист сыщика", "Лист сыщика"
        ANCIENT = "Лист Древнего", "Лист Древнего"
        PRELUDE = "Прелюдия", "Прелюдия"
        MYSTERY = "Тайна", "Тайна"
        ADVENTURE = "Приключение", "Приключение"
        DISASTER = "Бедствие", "Бедствие"
        TASK = "Личное задание", "Личное задание"
        OUTCOME = "Награда или последствие", "Награда или последствие"
        OTHER = "Прочее", "Прочее"

    # ID карты на arkham.town — стабильный внешний идентификатор
    external_id = models.PositiveIntegerField(unique=True)
    name = models.CharField(max_length=255)
    card_type = models.CharField(max_length=64, db_index=True)

    expansion = models.ForeignKey(
        Expansion,
        on_delete=models.PROTECT,
        related_name="cards",
        null=True,
        blank=True,
    )

    # Признак/подтип (Союзник, Талант, Событие, ...)
    subtype = models.CharField(max_length=128, blank=True, db_index=True)
    # Номер в колоде (для карт с нумерацией)
    number = models.CharField(max_length=32, blank=True)
    # Привязка к Древнему (для поисковых/особых контактов)
    ancient = models.CharField(max_length=128, blank=True, db_index=True)
    # Цена (для активов)
    cost = models.PositiveIntegerField(null=True, blank=True)

    # Полные структурированные данные карты (стороны, зоны, способности и т.д.)
    data = models.JSONField(default=dict, blank=True)

    # Разметка эффекта карты в DSL (см. docs/effects.md). Хранится ОТДЕЛЬНО
    # от data, чтобы импорт карт (перезаписывающий data) не затирал разметку.
    # Формат: {"trigger": "...", "steps": [...]} или {} (не размечено).
    effect = models.JSONField(default=dict, blank=True)

    # Ссылка на источник и изображения
    source_url = models.URLField(blank=True)
    images = models.JSONField(default=list, blank=True)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["external_id"]
        verbose_name = "Карта"
        verbose_name_plural = "Карты"
        indexes = [
            models.Index(fields=["card_type", "expansion"]),
        ]

    def __str__(self) -> str:
        return f"{self.name} ({self.card_type})"


# ---------------------------------------------------------------------------
# Игровые модели (Этап 1)
# ---------------------------------------------------------------------------


class Game(models.Model):
    """Партия / комната.

    Жизненный цикл статусов:
        lobby -> in_progress <-> paused -> finished

    - lobby: набор игроков, выбор сыщиков/Древнего/дополнений/мифов.
    - in_progress: идёт игра.
    - paused: хост поставил на паузу; игроки могут отключаться/возвращаться,
      новые войти не могут; продолжить можно, когда все вернулись.
    - finished: партия завершена (победой или поражением).

    Полное игровое состояние (колоды, позиции, счётчики и т.п.) хранится
    в JSON-поле `state`, чтобы партию можно было поставить на паузу и
    продолжить позже (в т.ч. после перезапуска сервера).
    """

    class Status(models.TextChoices):
        LOBBY = "lobby", "Лобби"
        IN_PROGRESS = "in_progress", "Идёт игра"
        PAUSED = "paused", "Пауза"
        FINISHED = "finished", "Завершена"

    class TurnOrderMode(models.TextChoices):
        JOIN = "join", "По порядку входа"
        MANUAL = "manual", "Вручную (хост)"
        RANDOM = "random", "Случайно при старте"

    # Короткий код для входа по ссылке
    code = models.CharField(max_length=12, unique=True, db_index=True)
    name = models.CharField(max_length=128, blank=True)
    # Пароль комнаты (хранится хэшем; пусто — без пароля)
    password_hash = models.CharField(max_length=128, blank=True)

    status = models.CharField(
        max_length=16, choices=Status.choices, default=Status.LOBBY, db_index=True
    )

    host = models.ForeignKey(
        "users.User", on_delete=models.PROTECT, related_name="hosted_games"
    )
    max_players = models.PositiveSmallIntegerField(default=4)

    # Древний (лист Древнего) и выбранные дополнения
    ancient = models.ForeignKey(
        Card,
        on_delete=models.PROTECT,
        related_name="games_as_ancient",
        null=True,
        blank=True,
        limit_choices_to={"card_type": "Лист Древнего"},
    )
    expansions = models.ManyToManyField(
        Expansion, related_name="games", blank=True
    )
    # Прелюдия партии (необязательная карта «Прелюдия», выбирается в лобби)
    prelude = models.ForeignKey(
        Card,
        on_delete=models.SET_NULL,
        related_name="games_as_prelude",
        null=True,
        blank=True,
        limit_choices_to={"card_type": "Прелюдия"},
    )

    turn_order_mode = models.CharField(
        max_length=16, choices=TurnOrderMode.choices, default=TurnOrderMode.JOIN
    )

    # Конфигурация колоды мифов: этап -> цвет -> {easy, normal, hard}
    mythos_config = models.JSONField(default=dict, blank=True)

    # Текущий ведущий сыщик (жетон ведущего). Ходит первым в фазах;
    # в конце фазы Мифа может передать жетон другому сыщику.
    lead_investigator = models.ForeignKey(
        "Player",
        on_delete=models.SET_NULL,
        related_name="leading_games",
        null=True,
        blank=True,
    )

    # Пошаговость
    current_round = models.PositiveIntegerField(default=0)
    current_phase = models.CharField(max_length=32, blank=True)

    # Полный снапшот игрового состояния (для паузы/восстановления).
    # Здесь: колода мифов и её индекс, позиции сыщиков, счётчики и т.п.
    state = models.JSONField(default=dict, blank=True)

    # Пауза
    paused_at = models.DateTimeField(null=True, blank=True)
    paused_by = models.ForeignKey(
        "users.User",
        on_delete=models.SET_NULL,
        related_name="paused_games",
        null=True,
        blank=True,
    )

    # Жизненный цикл
    created_at = models.DateTimeField(auto_now_add=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)
    last_activity_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Партия"
        verbose_name_plural = "Партии"
        indexes = [
            models.Index(fields=["status"]),
        ]

    def __str__(self) -> str:
        return f"{self.code} ({self.get_status_display()})"

    @property
    def is_active(self) -> bool:
        """Активная партия (блокирует участие в других)."""
        return self.status in (
            self.Status.LOBBY,
            self.Status.IN_PROGRESS,
            self.Status.PAUSED,
        )


class Player(models.Model):
    """Участник партии (игрок за столом).

    Ограничения (constraints):
    - один user не может быть дважды в одной партии;
    - одного сыщика нельзя выбрать двум игрокам в одной партии.
    """

    game = models.ForeignKey(Game, on_delete=models.CASCADE, related_name="players")
    user = models.ForeignKey(
        "users.User", on_delete=models.CASCADE, related_name="players"
    )
    # Выбранный сыщик (лист сыщика), может быть не выбран до старта
    investigator = models.ForeignKey(
        Card,
        on_delete=models.PROTECT,
        related_name="players_as_investigator",
        null=True,
        blank=True,
        limit_choices_to={"card_type": "Лист сыщика"},
    )
    # Порядок рассадки (фиксируется при старте)
    seat_order = models.PositiveSmallIntegerField(default=0)
    is_ready = models.BooleanField(default=False)

    joined_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["seat_order", "joined_at"]
        verbose_name = "Игрок"
        verbose_name_plural = "Игроки"
        constraints = [
            models.UniqueConstraint(
                fields=["game", "user"], name="unique_player_per_game"
            ),
            models.UniqueConstraint(
                fields=["game", "investigator"],
                name="unique_investigator_per_game",
                condition=models.Q(investigator__isnull=False),
            ),
        ]

    def __str__(self) -> str:
        return f"{self.user} @ {self.game.code}"


class GameLog(models.Model):
    """Запись в журнале событий партии."""

    game = models.ForeignKey(Game, on_delete=models.CASCADE, related_name="logs")
    round = models.PositiveIntegerField(default=0)
    phase = models.CharField(max_length=32, blank=True)
    message = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]
        verbose_name = "Запись журнала"
        verbose_name_plural = "Журнал партии"

    def __str__(self) -> str:
        return f"[{self.game.code}] {self.message[:50]}"
