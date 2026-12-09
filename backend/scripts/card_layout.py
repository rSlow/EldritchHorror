"""Раскладка снапшота карт по файлам: cards/<set>/<group>.json.

Общий модуль для парсера (parse_cards.py) и импорта (import_cards.py).
Чистый Python — без Django.

Карты группируются по типу в «группы» (файлы). Все виды контактов
складываются в один contacts.json, чтобы не плодить десятки файлов.
"""

from __future__ import annotations

# Тип карты (как на arkham.town) -> имя файла-группы (без .json)
TYPE_TO_GROUP: dict[str, str] = {
    "Актив": "assets",
    "Уникальный актив": "assets",
    "Заклинание": "spells",
    "Артефакт": "artifacts",
    "Состояние": "conditions",
    "Талант": "talents",
    "Карта Мифа": "mythos",
    "Бедствие": "disasters",
    "Тайна": "mysteries",
    "Приключение": "adventures",
    "Прелюдия": "preludes",
    "Монстр": "monsters",
    "Эпический монстр": "monsters",
    "Лист сыщика": "investigators",
    "Лист Древнего": "ancients",
    "Личное задание": "personal",
    "Награда или последствие": "personal",
    "Справочная карта": "reference",
    # Все виды контактов -> contacts
    "Общий контакт": "contacts",
    "Особый контакт": "contacts",
    "Поисковый контакт": "contacts",
    "Поисковый контакт в Антарктиде": "contacts",
    "Экспедиционный контакт": "contacts",
    "Сновидческий контакт": "contacts",
    "Контакт в Ином мире": "contacts",
    "Контакт в Америке": "contacts",
    "Контакт в Европе": "contacts",
    "Контакт в Азии и Австралии": "contacts",
    "Контакт в Африке": "contacts",
    "Контакт в Египте": "contacts",
    "Контакт в горах": "contacts",
    "Контакт в Мире грёз": "contacts",
    "Контакт в разрушенном городе": "contacts",
    "Контакт в таинственных руинах": "contacts",
    "Контакт в Мискатоникской экспедиции": "contacts",
}

# Название набора (meta["Набор"]) -> код набора (папка)
SET_NAME_TO_CODE: dict[str, str] = {
    "Базовая игра": "core",
    "Забытые тайны": "fl",
    "Хребты безумия": "mom",
    "Таинственные руины": "sr",
    "Под пирамидами": "utp",
    "Знамения Каркозы": "soc",
    "Мир грёз": "dl",
    "Разрушенные города": "cir",
    "Маски Ньярлатхотепа": "mon",
    "Дети Юггота (фанатское)": "yuggoth",
    "Путешествие в неизведанное (фанатское)": "journey",
    "Больше иных миров (фанатское)": "outerworlds",
}


def _norm_set(name: str) -> str:
    """Нормализует имя набора (убирает «(фанатское)», лишние пробелы)."""
    name = name.replace("(фанатское)", "").strip()
    return " ".join(name.split())


def set_code_for(card: dict) -> str:
    """Код набора (папки) для карты. По meta['Набор'], иначе 'other'."""
    raw = (card.get("meta") or {}).get("Набор", "")
    if raw in SET_NAME_TO_CODE:
        return SET_NAME_TO_CODE[raw]
    # Попытка по нормализованному имени
    norm = _norm_set(raw)
    for name, code in SET_NAME_TO_CODE.items():
        if _norm_set(name) == norm:
            return code
    return "other"


def group_for(card: dict) -> str:
    """Имя файла-группы для карты. По типу, иначе 'other'."""
    return TYPE_TO_GROUP.get(card.get("type", ""), "other")
