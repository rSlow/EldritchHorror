"""Админка для справочников карт и дополнений."""

from django.contrib import admin

from .models import Card, Expansion, Game, GameLog, Player


@admin.register(Expansion)
class ExpansionAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "kind", "sort_order")
    search_fields = ("code", "name")
    ordering = ("sort_order",)


@admin.register(Card)
class CardAdmin(admin.ModelAdmin):
    list_display = ("external_id", "name", "card_type", "subtype", "expansion")
    list_filter = ("card_type", "expansion", "subtype")
    search_fields = ("name", "external_id")
    ordering = ("external_id",)
    readonly_fields = ("created_at", "updated_at")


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
