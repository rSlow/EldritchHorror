#!/usr/bin/env python3
"""
Парсер карты игрового мира «Древнего ужаса» с arkham.town/eh/world.

На странице несколько ОТДЕЛЬНЫХ полей, каждое в своей секции
<section class="ht-sec wb" id="...">:

    base        — основное поле (города/моря/глуши) — базовая игра
    egypt       — египетское поле — дополнение «Под пирамидами» (utp)
    dreamlands  — Мир грёз — дополнение «Мир грёз» (dl)
    antarctica  — Антарктида — дополнение «Хребты безумия» (mom)
    board       — служебные элементы (шкала безысходности и т.п.) — пропуск

Каждое поле привязано к дополнению: при старте партии берём только поля
включённых дополнений, локации отключённых полей в игру не попадают.

Структура локации (article.wp):
    data-kind  — city | wild | space | mark
    data-name  — имя локации («Аркхэм», «Клетка 1», ...)
    data-place — id локации (arkham, space-1, ...)
    .wp-t span — тип локации (город/глушь/море); у mark пусто
    .wp-pop ul li a — колоды контактов (ссылки /eh/search/<deck>)
    .wp-n a    — карты, привязанные к локации (экспедиция/сновидения)

Результат — backend/data/world.json:
    [
      {"field": "base", "expansion": "core", "places": [ {...}, ... ]},
      {"field": "egypt", "expansion": "utp", "places": [...]},
      ...
    ]

Запуск:
    python backend/scripts/parse_world.py
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import requests
from bs4 import BeautifulSoup

BASE_URL = "https://arkham.town"
OUTPUT_PATH = Path(__file__).resolve().parent.parent / "data" / "world.json"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
    )
}

# Поле (id секции) -> код дополнения. Служебная секция "board" не входит.
FIELD_TO_EXPANSION = {
    "base": "core",
    "egypt": "utp",
    "dreamlands": "dl",
    "antarctica": "mom",
}

# Тип локации (рус.) -> код
TYPE_CODES = {"город": "city", "глушь": "wild", "море": "sea"}


def fetch(url: str) -> str:
    resp = requests.get(url, headers=HEADERS, timeout=30)
    resp.raise_for_status()
    return resp.text


def _deck_from_href(href: str) -> str:
    """'/eh/search/america' -> 'america'."""
    return href.rstrip("/").rsplit("/", 1)[-1]


def _parse_place(wp) -> dict[str, Any]:
    """Парсит одну локацию (article.wp)."""
    type_el = wp.select_one(".wp-t span")
    type_ru = type_el.get_text(strip=True) if type_el else ""
    type_code = TYPE_CODES.get(type_ru, "")

    decks: list[str] = []
    linked_cards: list[int] = []
    for li in wp.select(".wp-pop ul li"):
        link = li.find("a", href=re.compile(r"/eh/search/"))
        if link:
            decks.append(_deck_from_href(link["href"]))
        for a in li.select(".wp-n a"):
            m = re.search(r"/eh/card/(\d+)", a.get("href", ""))
            if m:
                linked_cards.append(int(m.group(1)))

    return {
        "id": wp.get("data-place", ""),
        "name": wp.get("data-name", ""),
        "kind": wp.get("data-kind", ""),   # city | wild | space | mark
        "type": type_code,                 # city | wild | sea | "" (для mark)
        "decks": decks,                    # базовые колоды контактов локации
        "linked_cards": linked_cards,
    }


def parse_world(html: str) -> list[dict[str, Any]]:
    """Парсит карту мира в список полей с локациями."""
    soup = BeautifulSoup(html, "html.parser")
    fields: list[dict[str, Any]] = []

    for section in soup.select("section.ht-sec.wb"):
        field_id = section.get("id", "")
        expansion = FIELD_TO_EXPANSION.get(field_id)
        if not expansion:
            continue  # служебная секция (board) или неизвестное поле

        places = [_parse_place(wp) for wp in section.select(".wp")]
        fields.append(
            {
                "field": field_id,
                "expansion": expansion,
                "places": places,
            }
        )

    return fields


def main() -> None:
    print("Загрузка карты мира...")
    html = fetch(f"{BASE_URL}/eh/world")
    fields = parse_world(html)
    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_text(
        json.dumps(fields, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    total = sum(len(f["places"]) for f in fields)
    print(f"Готово: {len(fields)} полей, {total} локаций -> {OUTPUT_PATH}")
    for f in fields:
        print(f"  {f['field']:12s} ({f['expansion']}): {len(f['places'])} локаций")


if __name__ == "__main__":
    main()
