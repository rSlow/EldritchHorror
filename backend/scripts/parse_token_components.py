#!/usr/bin/env python3
"""Парсер компонентов-жетонов: стопка жетонов врат и банк жетонов улик.

Источники:
- жетоны врат — вики-страница «Врата» (таблицы «Список врат»):
  локация + знак знамения + дополнение;
- жетоны улик — по одному на каждую локацию игрового мира (data/world.json):
  на лицевой стороне жетона указана локация.

Результат — backend/data/tokens.json:

    {
      "gate_tokens": [
        {"location_id": "arkham", "symbol": "красный", "expansion": "core"},
        ...
      ],
      "clue_tokens": [
        {"location_id": "arkham", "expansion": "core"},
        ...
      ]
    }

Знаки: green → зелёный, blue → синий, red → красный.
Дополнения: Core Game → core, Mountains of Madness → mom,
Masks of Nyarlathotep → mon, Under the Pyramids → utp,
The Dreamlands → dl.

Запуск:
    python backend/scripts/parse_token_components.py
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import requests

ROOT = Path(__file__).resolve().parent.parent
WORLD_PATH = ROOT / "data" / "world.json"
OUTPUT_PATH = ROOT / "data" / "tokens.json"

WIKI_API = "https://eldritchhorror.fandom.com/ru/api.php"
WIKI_PAGE = "Врата"
HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
    )
}

SYMBOLS = {"green": "зелёный", "blue": "синий", "red": "красный"}
EXPANSION_TAGS = {
    "Core Game": "core",
    "MoM imagelink": "mom",     # Mountains of Madness (Хребты безумия)
    "MoN imagelink": "mon",     # Masks of Nyarlathotep (Маски Ньярлатхотепа)
    "UtP imagelink": "utp",     # Under the Pyramids (Под пирамидами)
    "TD imagelink": "dl",       # The Dreamlands (Мир грёз)
}
# Названия из таблицы (в т.ч. английские) → id локации.
LOCATION_ALIASES = {
    "сан-франциско": "san-francisco",
    "аркхэм": "arkham",
    "буэнос-айрес": "buenos-aires",
    "лондон": "london",
    "рим": "rome",
    "пирамиды": "pyramids",
    "сердце африки": "heart-of-africa",
    "антарктида": "antarctica",
    "стамбул": "istanbul",
    "тунгуска": "tunguska",
    "гималаи": "himalayas",
    "шанхай": "shanghai",
    "токио": "tokyo",
    "сидней": "sydney",
    # Sideboards (английские названия с вики)
    "city of the elder things": "city-of-elder-things",
    "plateau of leng": "plateau-of-leng",
    "miskatonic outpost": "miskatonic-outpost",
    "the sahara desert": "sahara",
    "the nile river": "nile",
    "cairo": "cairo",
    "ulthar": "ulthar",
    "dylath-leen": "dylath-leen",
    "celephaïs": "celephais",
    "celephais": "celephais",
}


def _norm(value: str) -> str:
    return re.sub(r"\s+", " ", (value or "").strip().lower())


def load_world_locations() -> tuple[list[dict[str, Any]], dict[str, str]]:
    """Возвращает (список токенов улик, индекс имя→id)."""
    fields = json.loads(WORLD_PATH.read_text(encoding="utf-8"))
    clue_tokens: list[dict[str, Any]] = []
    by_name: dict[str, str] = {}
    for field in fields:
        expansion = field.get("expansion", "core")
        for place in field.get("places") or []:
            loc_id = place.get("id")
            if not loc_id:
                continue
            clue_tokens.append(
                {"location_id": loc_id, "expansion": expansion})
            by_name[_norm(place.get("name", ""))] = loc_id
    by_name.update(LOCATION_ALIASES)
    return clue_tokens, by_name


def fetch_wikitext() -> str:
    """Тянет wikitext страницы «Врата» через MediaWiki API."""
    resp = requests.get(
        WIKI_API,
        params={
            "action": "parse", "page": WIKI_PAGE,
            "prop": "wikitext", "format": "json",
        },
        headers=HEADERS,
        timeout=30,
    )
    resp.raise_for_status()
    data = resp.json()
    return data["parse"]["wikitext"]["*"]


def _parse_location(raw: str, by_name: dict[str, str]) -> str | None:
    """Локация из ячейки таблицы вики → id."""
    text = raw.strip()
    # «R'lyeh ([[Space 3|Локация 3]])» / «(Локация 3)»
    match = re.search(r"Локация\s+(\d+)", text)
    if match:
        return f"space-{match.group(1)}"
    match = re.search(r"\[\[[^|\]]+\|([^\]]+)\]\]", text)
    name = match.group(1) if match else text
    linked = re.match(r"\[\[([^|\]]+)(?:\|[^\]]+)?\]\]", text)
    if linked and not match:
        name = linked.group(1)
    name = name.strip()
    if name.lower() == "cairo":
        return "cairo"
    return by_name.get(_norm(name))


def parse_gate_rows(
    wikitext: str, by_name: dict[str, str], errors: list[str]
) -> list[dict[str, Any]]:
    """Разбирает строки таблиц «Список врат» в список жетонов врат."""
    rows: list[dict[str, Any]] = []
    for block in re.split(r"\|\-", wikitext):
        cells = [line[1:].strip() for line in block.splitlines()
                 if line.startswith("|") and not line.startswith("|}")]
        if len(cells) < 3:
            continue
        loc_cell, symbol_cell, expansion_cell = cells[:3]
        icon = re.search(r"\{\{icon\|(\w+)\}\}", symbol_cell)
        if not icon:
            continue
        symbol = SYMBOLS.get(icon.group(1))
        if not symbol:
            errors.append(f"неизвестный знак: {symbol_cell}")
            continue
        exp_match = re.search(r"\{\{([^}]+)\}\}", expansion_cell)
        if not exp_match:
            continue
        expansion = EXPANSION_TAGS.get(exp_match.group(1).strip())
        if not expansion:
            errors.append(f"неизвестное дополнение: {expansion_cell}")
            continue
        location_id = _parse_location(loc_cell, by_name)
        if not location_id:
            errors.append(f"локация не найдена: {loc_cell}")
            continue
        rows.append({
            "location_id": location_id,
            "symbol": symbol,
            "expansion": expansion,
        })
    # Убираем дубли (если одна и та же строка попала в разбор дважды)
    seen: set[tuple[str, str, str]] = set()
    unique: list[dict[str, Any]] = []
    for row in rows:
        key = (row["location_id"], row["symbol"], row["expansion"])
        if key in seen:
            continue
        seen.add(key)
        unique.append(row)
    return unique


def main() -> None:
    clue_tokens, by_name = load_world_locations()
    errors: list[str] = []
    wikitext = fetch_wikitext()
    gate_tokens = parse_gate_rows(wikitext, by_name, errors)

    known_locations = {t["location_id"] for t in clue_tokens}
    for token in gate_tokens:
        if token["location_id"] not in known_locations:
            errors.append(
                f"жетон врат для неизвестной локации: {token['location_id']}")

    output = {
        "gate_tokens": gate_tokens,
        "clue_tokens": clue_tokens,
    }
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_text(
        json.dumps(output, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(f"Жетонов врат: {len(gate_tokens)}")
    print(f"Жетонов улик: {len(clue_tokens)}")
    print(f"Записано: {OUTPUT_PATH}")
    if errors:
        print(f"Ошибок: {len(errors)}")
        for error in errors:
            print("  -", error)
        raise SystemExit(1)


if __name__ == "__main__":
    main()
