#!/usr/bin/env python3
"""
Скачивание изображений карт с arkham.town и подготовка локальных версий.

Для каждой карты скачивает лицевую сторону и рубашку, делает два размера
(thumbnail и full) в формате JPEG и сохраняет в backend/media/cards/{id}/.

Структура результата:
    backend/media/cards/{id}/face_thumb.jpg
    backend/media/cards/{id}/face_full.jpg
    backend/media/cards/{id}/back_thumb.jpg
    backend/media/cards/{id}/back_full.jpg

Запуск:
    python backend/scripts/download_images.py                # все карты
    python backend/scripts/download_images.py --expansion core  # только базовая игра
    python backend/scripts/download_images.py --limit 20     # первые 20 (для теста)
    python backend/scripts/download_images.py --force        # перекачать существующие

После скачивания обновляет поле images_local в cards/<set>/<group>.json
на локальные пути.
"""

from __future__ import annotations

import argparse
import io
import json
import sys
import time
from pathlib import Path
from typing import Any

import requests
from PIL import Image

BASE_URL = "https://arkham.town"
BACKEND_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BACKEND_DIR / "data" / "cards"
MEDIA_DIR = BACKEND_DIR / "media" / "cards"

# Размеры (по длинной стороне, px)
THUMB_SIZE = 300
FULL_SIZE = 900
JPEG_QUALITY = 85

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"
    )
}


def fetch_bytes(url: str, session: requests.Session, retries: int = 3) -> bytes | None:
    """Скачивает байты с ретраями."""
    for attempt in range(retries):
        try:
            resp = session.get(url, headers=HEADERS, timeout=30)
            resp.raise_for_status()
            return resp.content
        except Exception:  # noqa: BLE001
            time.sleep(1.5 * (attempt + 1))
    return None


def resize_and_save(raw: bytes, dest: Path, max_size: int) -> bool:
    """Ресайзит изображение по длинной стороне и сохраняет в JPEG."""
    try:
        img = Image.open(io.BytesIO(raw))
        img = img.convert("RGB")
        img.thumbnail((max_size, max_size), Image.LANCZOS)
        dest.parent.mkdir(parents=True, exist_ok=True)
        img.save(dest, "JPEG", quality=JPEG_QUALITY, optimize=True)
        return True
    except Exception as exc:  # noqa: BLE001
        print(f"    ! ошибка обработки {dest.name}: {exc}", file=sys.stderr)
        return False


def process_card(
    card: dict[str, Any], session: requests.Session, force: bool
) -> dict[str, Any] | None:
    """Скачивает и обрабатывает изображения одной карты.

    Возвращает обновлённый словарь images (локальные пути) или None при ошибке.
    """
    card_id = card["id"]
    urls = card.get("images", [])
    if not urls:
        return None

    out_dir = MEDIA_DIR / str(card_id)
    local: dict[str, Any] = {}

    # Первое изображение — лицо, второе — рубашка (если есть)
    sides = ["face", "back"]
    for idx, url in enumerate(urls[:2]):
        side = sides[idx]
        thumb_path = out_dir / f"{side}_thumb.jpg"
        full_path = out_dir / f"{side}_full.jpg"

        if not force and thumb_path.exists() and full_path.exists():
            local[side] = {
                "thumb": f"cards/{card_id}/{side}_thumb.jpg",
                "full": f"cards/{card_id}/{side}_full.jpg",
            }
            continue

        raw = fetch_bytes(url, session)
        if raw is None:
            print(f"    ! не скачалось: {url}", file=sys.stderr)
            continue

        ok_thumb = resize_and_save(raw, thumb_path, THUMB_SIZE)
        ok_full = resize_and_save(raw, full_path, FULL_SIZE)
        if ok_thumb and ok_full:
            local[side] = {
                "thumb": f"cards/{card_id}/{side}_thumb.jpg",
                "full": f"cards/{card_id}/{side}_full.jpg",
            }

    return local or None


def main() -> None:
    parser = argparse.ArgumentParser(description="Скачивание изображений карт")
    parser.add_argument("--expansion", help="Только карты указанного дополнения (код)")
    parser.add_argument("--limit", type=int, help="Ограничить число карт (для теста)")
    parser.add_argument("--force", action="store_true", help="Перекачать существующие")
    args = parser.parse_args()

    card_files = sorted(DATA_DIR.glob("*/*.json"))
    if not card_files:
        print(
            f"Не найдены файлы карт в {DATA_DIR}/*/*.json. "
            f"Сначала запустите parse_cards.py",
            file=sys.stderr,
        )
        sys.exit(1)

    # Загружаем карты из всех файлов, запоминая, откуда каждая пришла
    cards: list[dict[str, Any]] = []
    card_source: dict[int, Path] = {}
    for path in card_files:
        for card in json.loads(path.read_text(encoding="utf-8")):
            cards.append(card)
            card_source[card["id"]] = path

    # Фильтр по дополнению (по имени набора в meta)
    if args.expansion:
        exp_map = {
            "core": "Базовая игра",
            "fl": "Забытые тайны",
            "mom": "Хребты безумия",
            "sr": "Таинственные руины",
            "utp": "Под пирамидами",
            "soc": "Знамения Каркозы",
            "dl": "Мир грёз",
            "cir": "Разрушенные города",
            "mon": "Маски Ньярлатхотепа",
            "yuggoth": "Дети Юггота (фанатское)",
            "journey": "Путешествие в неизведанное (фанатское)",
            "outerworlds": "Больше иных миров (фанатское)",
        }
        target = exp_map.get(args.expansion)
        if not target:
            print(f"Неизвестный код дополнения: {args.expansion}", file=sys.stderr)
            sys.exit(1)
        cards = [c for c in cards if c.get("meta", {}).get("Набор") == target]

    if args.limit:
        cards = cards[: args.limit]

    print(f"К обработке: {len(cards)} карт")
    session = requests.Session()

    updated = 0
    for i, card in enumerate(cards, 1):
        local = process_card(card, session, args.force)
        if local:
            card["images_local"] = local
            updated += 1
        if i % 25 == 0:
            print(f"  обработано {i}/{len(cards)}")
        time.sleep(0.1)

    # Сохраняем обновлённые файлы (только те, где что-то изменилось)
    by_file: dict[Path, list[dict[str, Any]]] = {}
    for card in cards:
        by_file.setdefault(card_source[card["id"]], []).append(card)
    for path, items in by_file.items():
        items.sort(key=lambda c: c.get("id", 0))
        path.write_text(
            json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    print(f"\nГотово. Обработано карт: {updated}/{len(cards)}")
    print(f"Изображения: {MEDIA_DIR}")
    print(f"JSON обновлён: {len(by_file)} файлов в {DATA_DIR}")


if __name__ == "__main__":
    main()
