#!/usr/bin/env python3
"""Собирает символы карт Мифа (omen/rec/gate/clue/surge/rum) с arkham.town.

На странице карты шаги указаны иконками в узле:
    /html/body/main/div/div[2]/div[2]/section[1]/div[2]/div[1]
(в HTML это ``div.tier`` со ``span.mi <code>``).

Результат: ``backend/data/mythos_symbols.json`` — ``external_id`` → коды.
Запуск::

    cd backend && python scripts/parse_mythos_symbols.py
"""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests
from bs4 import BeautifulSoup

DATA_DIR = Path(__file__).resolve().parents[1] / "data"
CARDS_DIR = DATA_DIR / "cards"
OUT_PATH = DATA_DIR / "mythos_symbols.json"
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; EldrichHorror parser)"}
SYMBOLS = {"omen", "rec", "gate", "clue", "surge", "rum"}


def load_cards() -> list[dict]:
    """Все карты Мифа из снапшота (у них есть url)."""
    cards: list[dict] = []
    for path in sorted(CARDS_DIR.glob("*/mythos.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        cards.extend(card for card in data if card.get("url"))
    return cards


def parse_symbols(card: dict, session: requests.Session) -> tuple[int, list[str]]:
    """Скачивает карту и возвращает (external_id, [коды символов])."""
    card_id = int(card["id"])
    try:
        resp = session.get(card["url"], headers=HEADERS, timeout=30)
        resp.raise_for_status()
    except requests.RequestException as exc:
        print(f"  ! {card_id}: {exc}")
        return card_id, []

    soup = BeautifulSoup(resp.text, "html.parser")
    tier = soup.find("div", class_="tier")
    if tier is None:
        return card_id, []

    codes: list[str] = []
    for span in tier.find_all("span"):
        classes = [c for c in span.get("class", []) if c != "mi"]
        code = classes[0] if classes else ""
        if code in SYMBOLS and code not in codes:
            codes.append(code)
    return card_id, codes


def main() -> None:
    cards = load_cards()
    session = requests.Session()
    result: dict[int, list[str]] = {}
    with ThreadPoolExecutor(max_workers=6) as pool:
        for card_id, codes in pool.map(
            lambda c: parse_symbols(c, session), cards
        ):
            result[card_id] = codes
            print(f"{card_id}: {', '.join(codes) or '—'}")

    OUT_PATH.write_text(
        json.dumps(
            dict(sorted(result.items())), ensure_ascii=False, indent=2
        ),
        encoding="utf-8",
    )
    print(f"Готово: {len(result)} карт → {OUT_PATH}")


if __name__ == "__main__":
    main()
