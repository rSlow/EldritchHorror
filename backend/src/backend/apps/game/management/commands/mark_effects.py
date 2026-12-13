"""Management-команда разметки эффектов карт (DSL).

Читает JSON-файлы разметки из backend/data/effects/ (по одному на
дополнение, напр. core.json) и накладывает их на Card.effect по
external_id. Разметка хранится отдельно от Card.data, поэтому импорт
карт её не затирает.

Формат файла: {"<external_id>": <effect>, ...}, где <effect> — либо
двусторонний {"front": {...}, "back": {...}}, либо плоский
{"trigger": ..., "steps": [...]} (см. docs/effects.md).

Использование:
    python src/backend/manage.py mark_effects            # все файлы
    python src/backend/manage.py mark_effects --file core.json
    python src/backend/manage.py mark_effects --validate  # только проверка
"""

from __future__ import annotations

import json
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from apps.game.engine import effects as effects_mod
from apps.game.models import Card

# backend/data/effects — относительно корня backend/
DEFAULT_DIR = Path(settings.BASE_DIR).parent.parent / "data" / "effects"


class Command(BaseCommand):
    help = "Накладывает разметку DSL-эффектов на карты (Card.effect)."

    def add_arguments(self, parser):
        parser.add_argument(
            "--dir",
            type=str,
            default=str(DEFAULT_DIR),
            help="Каталог с JSON-файлами разметки",
        )
        parser.add_argument(
            "--file",
            type=str,
            default="",
            help="Обработать только один файл (имя в каталоге)",
        )
        parser.add_argument(
            "--validate",
            action="store_true",
            help="Только проверить разметку, не записывать в БД",
        )

    def handle(self, *args, **options):
        data_dir = Path(options["dir"])
        if not data_dir.exists():
            raise CommandError(f"Каталог разметки не найден: {data_dir}")

        if options["file"]:
            files = [data_dir / options["file"]]
        else:
            files = sorted(data_dir.glob("*.json"))

        if not files:
            raise CommandError(f"Нет JSON-файлов разметки в {data_dir}")

        total_ok = 0
        total_err = 0
        total_missing = 0

        for path in files:
            if not path.exists():
                raise CommandError(f"Файл не найден: {path}")
            mapping = json.loads(path.read_text(encoding="utf-8"))
            self.stdout.write(f"Файл {path.name}: {len(mapping)} карт")

            with transaction.atomic():
                for ext_id_str, effect in mapping.items():
                    ext_id = int(ext_id_str)
                    errors = effects_mod.validate_effect(effect)
                    if errors:
                        total_err += 1
                        self.stderr.write(
                            self.style.ERROR(
                                f"  карта {ext_id}: " + "; ".join(errors)
                            )
                        )
                        continue

                    card = Card.objects.filter(external_id=ext_id).first()
                    if not card:
                        total_missing += 1
                        self.stderr.write(
                            self.style.WARNING(f"  карта {ext_id}: не найдена в БД")
                        )
                        continue

                    if not options["validate"]:
                        card.effect = effect
                        card.save(update_fields=["effect"])
                    total_ok += 1

        mode = "проверено" if options["validate"] else "размечено"
        self.stdout.write(
            self.style.SUCCESS(
                f"Готово. {mode}: {total_ok}, ошибок: {total_err}, "
                f"не найдено: {total_missing}"
            )
        )
