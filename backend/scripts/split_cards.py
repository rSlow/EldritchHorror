#!/usr/bin/env python3
"""Разбивает существующий cards.json на структуру cards/<set>/<group>.json.

Одноразовая миграция снапшота (без перепарсинга сайта). Использует
общий маппинг из card_layout.py.

Запуск:
    python backend/scripts/split_cards.py
    python backend/scripts/split_cards.py --src backend/data/cards/cards.json
"""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path

from card_layout import group_for, set_code_for

DEFAULT_SRC = Path(__file__).resolve().parent.parent / "data" / "cards" / "cards.json"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--src", default=str(DEFAULT_SRC))
    parser.add_argument("--keep", action="store_true",
                        help="Не удалять исходный cards.json")
    args = parser.parse_args()

    src = Path(args.src)
    out_dir = src.parent
    cards = json.loads(src.read_text(encoding="utf-8"))
    print(f"Загружено карт: {len(cards)}")

    # Группировка: (set_code, group) -> список карт
    buckets: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for card in cards:
        buckets[(set_code_for(card), group_for(card))].append(card)

    total = 0
    for (set_code, group), items in sorted(buckets.items()):
        set_dir = out_dir / set_code
        set_dir.mkdir(parents=True, exist_ok=True)
        path = set_dir / f"{group}.json"
        items.sort(key=lambda c: c.get("id", 0))
        path.write_text(
            json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        total += len(items)
        print(f"  {set_code}/{group}.json: {len(items)}")

    print(f"\nГотово. Разложено {total} карт в {len(buckets)} файлов.")

    if not args.keep:
        src.unlink()
        print(f"Исходный {src.name} удалён.")


if __name__ == "__main__":
    main()
