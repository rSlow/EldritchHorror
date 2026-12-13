"""Таксономия предметов (активы, уникальные активы, артефакты, заклинания).

Сырой признак карты лежит в `Card.subtype` (импортируется из
`meta["Признак"]` или `subtitle` заклинания) и бывает вида:

    "Вещь — Волшебная, Реликвия, Оружие"
    "Союзник — Персонаж"
    "Услуга — Командная"
    "Безделушка — Волшебное"
    "Чары — Командные"
    "Ореол" / "Ритуал" / "Задача"

`parse_traits` нормализует строку в модель `ItemTraits`: категорию
(Союзник/Вещь/Безделушка/Услуга/Задача/Предмет или вид заклинания),
множество подтипов (волшебный/реликвия/книга/оружие/эликсир/таро/
персонаж/командный) и удобные флаги.

Замечания по данным:
- в разметке встречаются разные формы: «Волшебная»/«Волшебное»/
  «Волшебный», «Командная»/«Командные» — нормализуются к одному подтипу;
- «редкий» в данных НЕ встречается (нет такого признака) — не выдумываем;
- «Уникальный актив» — гетерогенная колода: 90 из 194 карт — «Задача»
  (личные задания), остальные — союзники/вещи/безделушки.
- Состояния (`CONDITION_CATEGORIES`): Талант, Напасть, Безумие,
  Препятствие, Дар, Травма, Соглашение (— Обычное), Болезнь, Погоня,
  Воздействие, Ограничение, Сделка; `meta.code` — 49 кодов (см.
  `ConditionCode`); все карты двусторонние.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

# Категории предметов (первая часть признака)
ITEM_CATEGORIES = (
    "Союзник", "Вещь", "Безделушка", "Услуга", "Задача", "Предмет",
)
# Виды заклинаний (признак заклинания — это его вид, не категория предмета)
SPELL_KINDS = ("Ореол", "Чары", "Ритуал")

# Категории состояний (meta.Признак карт «Состояние»)
CONDITION_CATEGORIES = (
    "Талант", "Напасть", "Безумие", "Препятствие", "Дар", "Травма",
    "Соглашение", "Болезнь", "Погоня", "Воздействие", "Ограничение",
    "Сделка",
)

# Нормализация подтипов: префикс в нижнем регистре → каноническое имя
_SUBTYPE_PREFIXES = (
    ("волшебн", "волшебный"),
    ("командн", "командный"),
    ("реликви", "реликвия"),
    ("книг", "книга"),
    ("оружи", "оружие"),
    ("эликсир", "эликсир"),
    ("таро", "таро"),
    ("персонаж", "персонаж"),
    ("обычн", "обычный"),
)


def _normalize_subtype(part: str) -> str:
    """Нормализует один подтип («Волшебное» → «волшебный»)."""
    value = part.strip().lower()
    for prefix, canonical in _SUBTYPE_PREFIXES:
        if value.startswith(prefix):
            return canonical
    return value


class ItemTraits(BaseModel):
    """Разобранная таксономия предмета (см. docstring модуля)."""

    model_config = ConfigDict(extra="forbid")

    raw: str = ""
    category: str = ""
    subtypes: list[str] = Field(default_factory=list)

    @property
    def spell_kind(self) -> str | None:
        """Вид заклинания (Ореол/Чары/Ритуал) или None."""
        return self.category if self.category in SPELL_KINDS else None

    @property
    def ally(self) -> bool:
        """Карта — союзник (Союзник/Союзник — Персонаж)."""
        return self.category == "Союзник"

    @property
    def magical(self) -> bool:
        return "волшебный" in self.subtypes

    @property
    def team(self) -> bool:
        return "командный" in self.subtypes

    @property
    def relic(self) -> bool:
        return "реликвия" in self.subtypes

    @property
    def weapon(self) -> bool:
        return "оружие" in self.subtypes

    @property
    def book(self) -> bool:
        return "книга" in self.subtypes

    @property
    def elixir(self) -> bool:
        return "эликсир" in self.subtypes

    @property
    def tarot(self) -> bool:
        return "таро" in self.subtypes

    @property
    def character(self) -> bool:
        return "персонаж" in self.subtypes

    @property
    def task(self) -> bool:
        """Карта — личное задание («Задача» уникального актива)."""
        return self.category == "Задача"

    def matches(self, query: str | None) -> bool:
        """Совпадает ли предмет с подтипом/категорией из фильтра разметки.

        Принимает категорию («Союзник», «Вещь»), подтип в любом написании
        («Оружие»/«оружие», «Волшебное»/«волшебный») или вид заклинания
        («Ореол»). Пустой запрос совпадает с любым предметом — так фильтр
        можно не указывать в разметке.
        """
        if not query:
            return True
        norm = _normalize_subtype(query)
        if norm == self.category.strip().lower():
            return True
        if self.spell_kind and norm == self.spell_kind.lower():
            return True
        return norm in self.subtypes


def item_matches(item, query: str | None) -> bool:
    """Проверяет подтип предмета инвентаря по фильтру разметки.

    Принимает `CardItem` или сырой dict (старые тесты/state). Если у
    предмета не заполнен `subtype`, он не совпадает с непустым фильтром.
    """
    raw = (
        getattr(item, "subtype", "")
        if not isinstance(item, dict)
        else item.get("subtype", "")
    )
    return parse_traits(raw).matches(query)


def parse_traits(raw: str | None) -> ItemTraits:
    """Разбирает сырой признак карты в `ItemTraits`.

    Понимает форматы «Категория — Подтип, Подтип» и одиночный вид
    (заклинания «Ореол»/«Чары»/«Ритуал», «Задача» и т.п.).
    """
    text = (raw or "").strip()
    if not text:
        return ItemTraits()
    if " — " in text:
        category, rest = text.split(" — ", 1)
    else:
        category, rest = text, ""
    subtypes = [
        _normalize_subtype(part)
        for part in rest.split(",")
        if part.strip()
    ]
    return ItemTraits(
        raw=text, category=category.strip(), subtypes=subtypes)
