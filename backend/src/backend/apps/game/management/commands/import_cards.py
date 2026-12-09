"""Management-команда импорта карт из JSON-снапшота в базу данных.

Использование:
    python src/backend/manage.py import_cards
    python src/backend/manage.py import_cards --data-dir /path/to/cards
    python src/backend/manage.py import_cards --flush   # очистить перед импортом

Ожидает expansions.json и карты в backend/data/cards/<set>/<group>.json
(раскладка по набору и типу, см. backend/scripts/card_layout.py).
"""

from __future__ import annotations

import json
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.game.models import Card, Expansion

# backend/data/cards — относительно корня backend/
DEFAULT_DATA_DIR = Path(settings.BASE_DIR).parent.parent / "data" / "cards"


class Command(BaseCommand):
    help = "Импортирует дополнения и карты из JSON-снапшота в базу данных."

    def add_arguments(self, parser):
        parser.add_argument(
            "--data-dir",
            type=str,
            default=str(DEFAULT_DATA_DIR),
            help="Каталог с expansions.json и cards.json",
        )
        parser.add_argument(
            "--flush",
            action="store_true",
            help="Удалить существующие карты и дополнения перед импортом",
        )

    def handle(self, *args, **options):
        data_dir = Path(options["data_dir"])
        exp_path = data_dir / "expansions.json"

        if not exp_path.exists():
            raise CommandError(
                f"Не найден {exp_path}. Ожидался expansions.json."
            )

        # Карты лежат в подпапках наборов: cards/<set>/<group>.json
        card_files = sorted(data_dir.glob("*/*.json"))
        if not card_files:
            raise CommandError(
                f"Не найдены файлы карт в {data_dir}/*/*.json."
            )

        expansions = json.loads(exp_path.read_text(encoding="utf-8"))
        cards: list[dict] = []
        for path in card_files:
            cards.extend(json.loads(path.read_text(encoding="utf-8")))

        self.stdout.write(
            f"Загружено из JSON: {len(expansions)} дополнений, "
            f"{len(cards)} карт из {len(card_files)} файлов"
        )

        with transaction.atomic():
            if options["flush"]:
                self.stdout.write("Очистка существующих данных...")
                Card.objects.all().delete()
                Expansion.objects.all().delete()

            exp_map = self._import_expansions(expansions)
            self._import_cards(cards, exp_map)

        self.stdout.write(
            self.style.SUCCESS(
                f"Готово. Дополнений: {Expansion.objects.count()}, "
                f"карт: {Card.objects.count()}"
            )
        )

    def _import_expansions(self, expansions: list[dict]) -> dict[str, Expansion]:
        """Создаёт/обновляет дополнения. Возвращает map code -> Expansion."""
        exp_map: dict[str, Expansion] = {}
        for order, exp in enumerate(expansions):
            obj, _ = Expansion.objects.update_or_create(
                code=exp["code"],
                defaults={
                    "name": exp.get("name", exp["code"]),
                    "kind": exp.get("kind", ""),
                    "description": exp.get("description", ""),
                    "sort_order": order,
                },
            )
            exp_map[exp["code"]] = obj
        return exp_map

    def _import_cards(
        self, cards: list[dict], exp_map: dict[str, Expansion]
    ) -> None:
        """Создаёт/обновляет карты."""
        # Карта "Название набора" -> Expansion (в meta хранится имя, не код).
        # Нормализуем имена: убираем суффикс "(фанатское)" и лишние пробелы.
        def _norm(name: str) -> str:
            name = name.replace("(фанатское)", "").strip()
            return " ".join(name.split()).lower()

        name_to_exp = {_norm(e.name): e for e in exp_map.values()}

        to_create: list[Card] = []
        to_update: list[Card] = []
        existing = {c.external_id: c for c in Card.objects.all()}

        for raw in cards:
            meta = raw.get("meta", {})
            exp_name = meta.get("Набор", "")
            expansion = name_to_exp.get(_norm(exp_name))

            # Признак/подтип: из meta или из первой стороны
            subtype = meta.get("Признак", "")
            if not subtype and raw.get("sides"):
                subtype = raw["sides"][0].get("subtitle", "")

            cost = None
            if meta.get("Цена"):
                try:
                    cost = int(meta["Цена"])
                except (ValueError, TypeError):
                    cost = None

            fields = {
                "name": raw.get("name", ""),
                "card_type": raw.get("type", ""),
                "expansion": expansion,
                "subtype": subtype,
                "number": meta.get("Номер", ""),
                "ancient": meta.get("Древний", ""),
                "cost": cost,
                "data": raw,
                "source_url": raw.get("url", ""),
                "images": raw.get("images", []),
            }

            ext_id = raw["id"]
            if ext_id in existing:
                obj = existing[ext_id]
                for k, v in fields.items():
                    setattr(obj, k, v)
                to_update.append(obj)
            else:
                to_create.append(Card(external_id=ext_id, **fields))

        if to_create:
            Card.objects.bulk_create(to_create, batch_size=500)
        if to_update:
            Card.objects.bulk_update(
                to_update,
                fields=[
                    "name",
                    "card_type",
                    "expansion",
                    "subtype",
                    "number",
                    "ancient",
                    "cost",
                    "data",
                    "source_url",
                    "images",
                ],
                batch_size=500,
            )

        self.stdout.write(
            f"  создано: {len(to_create)}, обновлено: {len(to_update)}"
        )
