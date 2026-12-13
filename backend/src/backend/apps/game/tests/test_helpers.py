"""Общие хелперы для тестов движка.

Состояния — это КАРТЫ (CardItem с обязательным card_id). Тестам нужны
реальные карты состояний в БД, чтобы gain_condition/колода работали.
"""

from __future__ import annotations

from apps.game.models import Card

# Стандартные состояния для тестов: имя → код типа (meta.code)
TEST_CONDITIONS = {
    "Долг": "debt",
    "Благословение": "blessing",
    "Проклятие": "curse",
    "Тёмная сделка": "dark_pact",
}


def make_condition_cards(start_id: int = 90000) -> dict[str, Card]:
    """Создаёт карты состояний в БД. Возвращает {имя: Card}."""
    cards: dict[str, Card] = {}
    for i, (name, code) in enumerate(TEST_CONDITIONS.items()):
        card = Card.objects.create(
            external_id=start_id + i,
            name=name,
            card_type="Состояние",
            data={"meta": {"code": code}},
        )
        cards[name] = card
    return cards


def condition_deck(cards: dict[str, Card]) -> dict:
    """Колода состояний из созданных карт (для state["condition_deck"])."""
    return {"cards": [c.id for c in cards.values()], "index": 0}
