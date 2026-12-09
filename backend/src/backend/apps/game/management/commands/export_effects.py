"""Management-команда выгрузки разметки эффектов из БД в JSON-файлы.

Обратна команде mark_effects: берёт Card.effect у всех размеченных карт
и раскладывает по файлам backend/data/effects/<expansion_code>.json
(ключ — external_id). Так правки, сделанные в админке, можно зафиксировать
в git.

Использование:
    python src/backend/manage.py export_effects
    python src/backend/manage.py export_effects --dir /path/to/effects
"""

from __future__ import annotations

import json
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand

from apps.game.models import Card

DEFAULT_DIR = Path(settings.BASE_DIR).parent.parent / "data" / "effects"


class Command(BaseCommand):
    help = "Выгружает разметку эффектов из БД в backend/data/effects/*.json."

    def add_arguments(self, parser):
        parser.add_argument(
            "--dir",
            type=str,
            default=str(DEFAULT_DIR),
            help="Каталог для JSON-файлов разметки",
        )

    def handle(self, *args, **options):
        out_dir = Path(options["dir"])
        out_dir.mkdir(parents=True, exist_ok=True)

        # Группируем размеченные карты по коду дополнения
        by_expansion: dict[str, dict[str, dict]] = {}
        cards = (
            Card.objects.exclude(effect={})
            .select_related("expansion")
            .order_by("external_id")
        )
        for card in cards:
            code = card.expansion.code if card.expansion else "other"
            by_expansion.setdefault(code, {})[str(card.external_id)] = card.effect

        if not by_expansion:
            self.stdout.write(self.style.WARNING("Нет размеченных карт."))
            return

        for code, mapping in sorted(by_expansion.items()):
            path = out_dir / f"{code}.json"
            with open(path, "w", encoding="utf-8") as f:
                json.dump(mapping, f, ensure_ascii=False, indent=2)
                f.write("\n")
            self.stdout.write(f"  {path.name}: {len(mapping)} карт")

        total = sum(len(m) for m in by_expansion.values())
        self.stdout.write(
            self.style.SUCCESS(
                f"Готово. Выгружено {total} карт в {len(by_expansion)} файл(ов)."
            )
        )
