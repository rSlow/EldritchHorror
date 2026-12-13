"""Тесты графа путей (paths.py)."""

from __future__ import annotations

from django.test import TestCase

from apps.game.engine import paths


class PathsTests(TestCase):
    def test_are_neighbors_true(self):
        self.assertTrue(paths.are_neighbors("arkham", "london"))

    def test_are_neighbors_false(self):
        self.assertFalse(paths.are_neighbors("arkham", "tokyo"))

    def test_path_type_ship(self):
        self.assertEqual(paths.path_type("arkham", "london"), "ship")

    def test_path_type_train(self):
        # Аркхэм — Клетка 5 поездом
        self.assertEqual(paths.path_type("arkham", "space-5"), "train")

    def test_path_type_path(self):
        # Амазония — Буэнос-Айрес тропой
        self.assertEqual(paths.path_type("amazon", "buenos-aires"), "path")

    def test_path_type_local(self):
        # Застава Мискатоника — Антарктида местным путём
        self.assertEqual(
            paths.path_type("miskatonic-outpost", "antarctica"), "local")

    def test_path_type_none_for_non_neighbors(self):
        self.assertIsNone(paths.path_type("arkham", "tokyo"))

    def test_symmetric(self):
        self.assertEqual(
            paths.path_type("arkham", "london"),
            paths.path_type("london", "arkham"),
        )

    def test_neighbors_returns_list(self):
        nb = paths.neighbors("arkham")
        self.assertIsInstance(nb, list)
        tos = {e["to"] for e in nb}
        self.assertIn("london", tos)
        self.assertIn("space-5", tos)

    def test_neighbors_unknown_location(self):
        self.assertEqual(paths.neighbors("nowhere"), [])

    def test_local_neighbors(self):
        # У Антарктиды есть местный путь к Заставе Мискатоника
        self.assertIn("miskatonic-outpost", paths.local_neighbors("antarctica"))

    def test_graph_has_no_self_loops(self):
        graph = paths.build_graph()
        for loc, edges in graph.items():
            for e in edges:
                self.assertNotEqual(loc, e["to"])

    def test_all_edge_types_valid(self):
        graph = paths.build_graph()
        for edges in graph.values():
            for e in edges:
                self.assertIn(e["type"], paths.PATH_TYPES)

    def test_no_duplicate_pairs(self):
        # Между парой локаций не должно быть двух путей разных типов
        from collections import defaultdict
        pairs = defaultdict(set)
        for e in paths.build_graph().items():
            pass
        import json
        edges = json.loads(paths.PATHS_PATH.read_text(encoding="utf-8"))
        for e in edges:
            pairs[tuple(sorted([e["a"], e["b"]]))].add(e["type"])
        for k, v in pairs.items():
            self.assertEqual(len(v), 1, f"несколько типов для {k}: {v}")
