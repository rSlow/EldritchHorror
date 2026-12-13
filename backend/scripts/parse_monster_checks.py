#!/usr/bin/env python3
"""Собирает проверки ужаса/ущерба монстров с arkham.town.

Оборот карты: ``.srow.w`` — первая проверка (обычно Воля), ``.srow.s`` —
вторая (обычно Сила). В каждой строке:

- ``div/div[1]/span`` — навык (title/alt);
- ``div/div[1]/text()`` — модификатор проверки (может отсутствовать);
- ``div/div[2]/text()`` — величина ужаса/урона.

Результат: ``backend/data/monster_checks.json`` — ``external_id`` →
``{"horror": {...}, "damage": {...}}``.
Запуск::

    cd backend && python scripts/parse_monster_checks.py
"""

from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests
from bs4 import BeautifulSoup

DATA_DIR = Path(__file__).resolve().parents[1] / "data"
CARDS_DIR = DATA_DIR / "cards"
OUT_PATH = DATA_DIR / "monster_checks.json"
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; EldrichHorror parser)"}


def load_cards() -> list[dict]:
    """Все карты монстров из снапшота (у них есть url)."""
    cards: list[dict] = []
    for path in sorted(CARDS_DIR.glob("*/monsters.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        cards.extend(card for card in data if card.get("url"))
    return cards


def _number(text: str) -> int:
    """'−1' / '+2' / '3 урон' → int (0, если числа нет)."""
    text = text.replace("−", "-").replace("–", "-")
    match = re.search(r"[-+]?\d+", text)
    return int(match.group()) if match else 0


def parse_checks(card: dict, session: requests.Session) -> tuple[int, dict]:
    """Возвращает (external_id, {"horror"/"damage": ...})."""
    card_id = int(card["id"])
    try:
        resp = session.get(card["url"], headers=HEADERS, timeout=30)
        resp.raise_for_status()
    except requests.RequestException as exc:
        print(f"  ! {card_id}: {exc}")
        return card_id, {}

    soup = BeautifulSoup(resp.text, "html.parser")
    checks: dict[str, dict] = {}
    for row in soup.select(".srow"):
        icon = row.find("span", class_="ic")
        skill = icon.get("title") if icon else ""
        divs = row.find_all("div", recursive=False)
        if not skill or len(divs) < 2:
            continue
        # Убираем подпись «проверка X», оставляя модификатор.
        for small in divs[0].find_all("small"):
            small.decompose()
        check = {
            "skill": skill,
            "modifier": _number(divs[0].get_text(" ", strip=True)),
            "amount": _number(divs[1].get_text(" ", strip=True)),
        }
        classes = row.get("class", [])
        if "w" in classes:
            checks["horror"] = check
        elif "s" in classes:
            checks["damage"] = check
    return card_id, checks


def main() -> None:
    cards = load_cards()
    session = requests.Session()
    result: dict[int, dict] = {}
    with ThreadPoolExecutor(max_workers=6) as pool:
        for card_id, checks in pool.map(
            lambda c: parse_checks(c, session), cards
        ):
            if checks:
                result[card_id] = checks
                print(f"{card_id}: {checks}")

    OUT_PATH.write_text(
        json.dumps(
            dict(sorted(result.items())), ensure_ascii=False, indent=2
        ),
        encoding="utf-8",
    )
    print(f"Готово: {len(result)} карт → {OUT_PATH}")


if __name__ == "__main__":
    main()
