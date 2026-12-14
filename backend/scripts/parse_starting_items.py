#!/usr/bin/env python3
"""Генератор разметки стартовых предметов сыщиков (`on_start`).

Читает спарсенные данные карт (`data/cards/*/*.json`), разбирает
`investigator.starting_items` каждого листа сыщика и пишет DSL-разметку
`data/effects/investigators.json`:

    {"<external_id>": {"trigger": "on_start", "steps": [...]}}

Поддерживаемые форматы стартовых предметов (все, что встречаются в данных):
- `1 актив «Имя»`, `1 уникальный актив «Имя»`, `1 заклинание «Имя»`,
  `1 состояние «Имя»` — `gain_item` по точному имени карты / `gain_condition`
  по коду состояния (имя ищется с нормализацией кавычек/пробелов, есть
  алиасы опечаток листов);
- `1 улика`, `1 улика и 1 ресурс`, `1 собранность`, `1 ресурс` — `gain`;
- `1 билет на корабль/поезд/дирижабль/караван` — `gain_ticket`;
- `Улучшите {will}` / `Улучшите 1 навык на свой выбор` — `improve_skill`;
- `1 культист в локации N` — `spawn_monster` (Культист в стартовой локации);
- `Сыщик задержан` — `delay`.

Запуск:
    python backend/scripts/parse_starting_items.py
"""

from __future__ import annotations

import json
import re
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CARDS_GLOB = ROOT / "data" / "cards"
OUTPUT_PATH = ROOT / "data" / "effects" / "investigators.json"
# Ручная разметка способностей (passive/on_play): подмешивается в extra.
ABILITIES_PATH = ROOT / "data" / "investigator_abilities.json"

# Опечатки/разночтения в текстах листов сыщиков: нормализованное имя листа ->
# нормализованное имя карты.
NAME_ALIASES = {
    "голосра": "гласра",  # «Голос Ра» на листе → карта «Глас Ра»
}

# Вид карты (как в тексте листа) -> допустимые типы карт по приоритету.
KIND_TO_TYPES = {
    "актив": ("Актив", "Уникальный актив", "Артефакт"),
    "уникальный актив": ("Уникальный актив", "Актив"),
    "заклинание": ("Заклинание",),
    "состояние": ("Состояние",),
}
TYPE_TO_ITEM = {
    "Актив": "asset",
    "Уникальный актив": "unique",
    "Артефакт": "artifact",
    "Заклинание": "spell",
}

TICKETS = {
    "корабль": "ship",
    "поезд": "train",
    "дирижабль": "airship",
    "караван": "caravan",
}

SKILL_ICONS = {
    "will": "Воля",
    "knowledge": "Знания",
    "observation": "Внимание",
    "strength": "Сила",
    "communication": "Общение",
}

# Культист из базовой игры (для «1 культист в локации N»).
CULTIST_EXTERNAL_ID = 3601


def normalize_name(value: str | None) -> str:
    """Нормализует имя для сопоставления: регистр, ё, кавычки, пробелы."""
    text = (value or "").lower().replace("ё", "е")
    return re.sub(r"[«»„“”\"'`\s\-–—]+", "", text)


def load_cards() -> tuple[list[dict], dict[str, list[dict]]]:
    """Читает все карты; возвращает (список, индекс по нормализованному имени)."""
    all_cards: list[dict] = []
    by_name: dict[str, list[dict]] = defaultdict(list)
    for path in sorted(CARDS_GLOB.glob("*/*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        for card in data:
            all_cards.append(card)
            by_name[normalize_name(card.get("name"))].append(card)
    return all_cards, by_name


def resolve_card(
    by_name: dict[str, list[dict]], kind: str, name: str
) -> dict | None:
    """Ищет карту по тексту вида «актив «Имя»» (с приоритетом типа)."""
    key = normalize_name(name)
    key = NAME_ALIASES.get(key, key)
    candidates = by_name.get(key) or []
    for wanted in KIND_TO_TYPES.get(kind, ()):
        for card in candidates:
            if card.get("type") == wanted:
                return card
    return candidates[0] if candidates else None


def parse_item(
    text: str,
    by_name: dict[str, list[dict]],
    *,
    investigator: str,
    errors: list[str],
) -> list[dict]:
    """Одна строка стартовых предметов -> список шагов DSL."""
    line = (text or "").strip()
    if not line:
        return []

    # «1 <вид> «Имя»»: актив / уникальный актив / заклинание / состояние
    match = re.match(r"^1 (.+?) «(.+)»$", line)
    if match:
        kind, name = match.group(1), match.group(2)
        card = resolve_card(by_name, kind, name)
        if card is None:
            errors.append(f"{investigator}: карта не найдена: {line}")
            return []
        if card.get("type") == "Состояние":
            code = ((card.get("meta") or {}).get("code") or "").strip()
            if not code:
                errors.append(f"{investigator}: нет кода состояния: {line}")
                return []
            return [{"op": "gain_condition", "target": "self", "code": code}]
        item_type = TYPE_TO_ITEM.get(card.get("type") or "")
        if item_type is None:
            errors.append(
                f"{investigator}: неподдерживаемый тип карты "
                f"{card.get('type')}: {line}")
            return []
        return [{
            "op": "gain_item", "target": "self",
            "item_type": item_type, "name": card.get("name"),
        }]

    if line == "1 улика":
        return [{"op": "gain", "target": "self", "clues": 1}]
    if line == "1 улика и 1 ресурс":
        return [{"op": "gain", "target": "self", "clues": 1, "resources": 1}]
    if line == "1 собранность":
        return [{"op": "gain", "target": "self", "focus": 1}]
    if line == "1 ресурс":
        return [{"op": "gain", "target": "self", "resources": 1}]

    match = re.match(r"^1 билет на (.+)$", line)
    if match:
        transport = TICKETS.get(match.group(1).strip().lower())
        if transport is None:
            errors.append(f"{investigator}: неизвестный транспорт: {line}")
            return []
        return [{"op": "gain_ticket", "target": "self",
                 "transport": transport}]

    if line == "Улучшите 1 навык на свой выбор":
        return [{"op": "improve_skill", "target": "self"}]
    match = re.match(r"^Улучшите \{(\w+)\}$", line)
    if match:
        skill = SKILL_ICONS.get(match.group(1).lower())
        if skill is None:
            errors.append(f"{investigator}: неизвестный навык: {line}")
            return []
        return [{"op": "improve_skill", "target": "self", "skill": skill}]

    match = re.match(r"^1 культист в локации (\d+)$", line)
    if match:
        # Культист выкладывается в стартовую локацию сыщика (номер в тексте
        # листа совпадает со стартовой локацией листа).
        return [{
            "op": "spawn_monster",
            "card_external_id": CULTIST_EXTERNAL_ID,
            "name": "Культист",
            "location": "$ctx.location",
        }]

    if line == "Сыщик задержан":
        return [{"op": "delay", "target": "self"}]

    errors.append(f"{investigator}: не разобран стартовый предмет: {line}")
    return []


def main() -> None:
    all_cards, by_name = load_cards()
    investigators = [c for c in all_cards if c.get("type") == "Лист сыщика"]
    abilities: dict[str, list[dict]] = {}
    if ABILITIES_PATH.exists():
        abilities = json.loads(ABILITIES_PATH.read_text(encoding="utf-8"))
    markup: dict[str, dict] = {}
    errors: list[str] = []

    for card in sorted(investigators, key=lambda c: int(c.get("id", 0))):
        inv = card.get("investigator") or {}
        steps: list[dict] = []
        for line in inv.get("starting_items") or []:
            steps.extend(parse_item(
                line, by_name,
                investigator=card.get("name") or "", errors=errors))
        extra = abilities.get(str(card["id"]))
        if steps or extra:
            effect: dict = {"trigger": "on_start", "steps": steps}
            if extra:
                effect["extra"] = extra
            markup[str(card["id"])] = effect

    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_text(
        json.dumps(markup, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"Сыщиков: {len(investigators)}, с on_start: {len(markup)}")
    print(f"Записано: {OUTPUT_PATH}")
    if errors:
        print(f"Ошибок: {len(errors)}")
        for err in errors:
            print("  -", err)
        raise SystemExit(1)


if __name__ == "__main__":
    main()

