"""Админка для справочников карт и дополнений."""

from __future__ import annotations

from django import forms
from django.contrib import admin
from django.utils.html import format_html
from django.utils.safestring import mark_safe

from apps.game.engine import effects as effects_mod

from .models import Card, Expansion, Game, GameLog, Player


@admin.register(Expansion)
class ExpansionAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "kind", "sort_order")
    search_fields = ("code", "name")
    ordering = ("sort_order",)


class HasEffectFilter(admin.SimpleListFilter):
    """Фильтр карт по наличию разметки эффекта."""

    title = "разметка эффекта"
    parameter_name = "has_effect"

    def lookups(self, request, model_admin):
        return (("yes", "Размечено"), ("no", "Не размечено"))

    def queryset(self, request, queryset):
        if self.value() == "yes":
            return queryset.exclude(effect={})
        if self.value() == "no":
            return queryset.filter(effect={})
        return queryset


class CardAdminForm(forms.ModelForm):
    """Форма карты с валидацией DSL-эффекта.

    Поле `effect` — JSON (см. docs/effects.md). При сохранении прогоняем
    effects.validate_effect и не даём сохранить разметку с ошибками.
    """

    class Meta:
        model = Card
        fields = "__all__"
        widgets = {
            "effect": forms.Textarea(attrs={
                "rows": 18,
                "cols": 100,
                "class": "vLargeTextField",
                "style": "font-family: monospace;",
            }),
            "data": forms.Textarea(attrs={
                "rows": 10,
                "cols": 100,
                "class": "vLargeTextField",
                "style": "font-family: monospace;",
            }),
        }

    def clean_effect(self):
        effect = self.cleaned_data.get("effect") or {}
        errors = effects_mod.validate_effect(effect)
        if errors:
            raise forms.ValidationError(
                "Ошибки в разметке эффекта: " + "; ".join(errors)
            )
        return effect


@admin.register(Card)
class CardAdmin(admin.ModelAdmin):
    form = CardAdminForm
    list_display = (
        "external_id", "name", "card_type", "subtype", "expansion",
        "has_effect",
    )
    list_filter = ("card_type", "expansion", "subtype", HasEffectFilter)
    search_fields = ("name", "external_id")
    ordering = ("external_id",)
    readonly_fields = ("created_at", "updated_at", "card_text_preview")
    fieldsets = (
        (None, {
            "fields": (
                "external_id", "name", "card_type", "subtype",
                "expansion", "number", "ancient", "cost",
            ),
        }),
        ("Эффект (DSL)", {
            "fields": ("effect", "card_text_preview"),
            "description": (
                "Разметка эффекта в DSL (см. docs/effects.md). "
                "Формат: {\"front\": {...}, \"back\": {...}} или "
                "{\"trigger\": ..., \"steps\": [...]}. "
                "Пустой объект {} — карта не размечена."
            ),
        }),
        ("Сырые данные", {
            "fields": ("data", "source_url", "images"),
            "classes": ("collapse",),
        }),
        ("Служебное", {
            "fields": ("created_at", "updated_at"),
            "classes": ("collapse",),
        }),
    )

    @admin.display(description="Эффект", boolean=True)
    def has_effect(self, obj: Card) -> bool:
        """Есть ли у карты разметка эффекта."""
        return bool(obj.effect)

    @admin.display(description="Текст карты (для справки)")
    def card_text_preview(self, obj: Card) -> str:
        """Показывает текст сторон карты рядом с разметкой эффекта."""
        if not obj or not obj.data:
            return "—"
        sides = obj.data.get("sides", [])
        if not sides:
            return "—"
        parts = []
        for side in sides:
            idx = side.get("side", 0)
            title = side.get("title") or side.get("plaque") or ""
            text = side.get("text") or side.get("body_text") or ""
            if isinstance(text, list):
                text = " ".join(text)
            label = "Лицо" if idx == 0 else "Оборот"
            parts.append(
                format_html(
                    "<div style='margin-bottom:8px'>"
                    "<b>{} — {}</b><br>{}</div>",
                    label, title, text or "—",
                )
            )
        return mark_safe("".join(str(p) for p in parts))


class PlayerInline(admin.TabularInline):
    model = Player
    extra = 0
    fields = ("user", "investigator", "seat_order", "is_ready")


@admin.register(Game)
class GameAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "status", "host", "ancient", "max_players", "created_at")
    list_filter = ("status", "turn_order_mode")
    search_fields = ("code", "name")
    readonly_fields = ("created_at", "last_activity_at", "started_at", "finished_at")
    inlines = [PlayerInline]


@admin.register(Player)
class PlayerAdmin(admin.ModelAdmin):
    list_display = ("user", "game", "investigator", "seat_order", "is_ready")
    list_filter = ("is_ready",)
    search_fields = ("user__email", "game__code")


@admin.register(GameLog)
class GameLogAdmin(admin.ModelAdmin):
    list_display = ("game", "round", "phase", "message", "created_at")
    list_filter = ("phase",)
    search_fields = ("message", "game__code")
