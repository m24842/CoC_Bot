import sys
import unittest
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from home_resources import read_home_resource_state

FIXTURE_ROOT = ROOT / "tests" / "fixtures"


def fixture(name):
    frame = cv2.imread(str(FIXTURE_ROOT / name))
    if frame is None:
        raise AssertionError(f"Missing genuine resource fixture: {name}")
    return cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)


class HomeResourceTests(unittest.TestCase):
    def test_genuine_all_full(self):
        self.assertEqual(read_home_resource_state(fixture(
            "20261121-225938-home-resource-full.png")),
            {"gold": True, "elixir": True, "dark_elixir": True})

    def test_genuine_gold_only_full(self):
        self.assertEqual(read_home_resource_state(fixture("chest-return-home-raw.png")),
                         {"gold": True, "elixir": False, "dark_elixir": False})

    def test_genuine_partial_storage(self):
        self.assertEqual(read_home_resource_state(fixture("single-upgrade-result.png")),
                         {"gold": False, "elixir": False, "dark_elixir": False})

    def test_one_pixel_empty_edge_is_not_full(self):
        original = fixture("20261121-225938-home-resource-full.png")
        for name, y1, y2, x in (("gold", 50, 70, 1495),
                                ("elixir", 125, 145, 1495),
                                ("dark_elixir", 200, 220, 1592)):
            with self.subTest(resource=name):
                frame = original.copy()
                frame[y1:y2, x] = (70, 90, 65)  # transparent trough/background
                state = read_home_resource_state(frame)
                self.assertFalse(state[name])
                self.assertEqual(sum(state.values()), 2)

    def test_battle_builder_shifted_menu_and_dimmed_rejected(self):
        for name in ("home-resource-20261121-230039.png",
                     "home-resource-20261121-230342.png",
                     "20261119-234633-wall-gold-selection.png"):
            with self.subTest(fixture=name), self.assertRaises(ValueError):
                read_home_resource_state(fixture(name))
        dimmed = (fixture("20261121-225938-home-resource-full.png") * .65).astype(np.uint8)
        with self.assertRaises(ValueError):
            read_home_resource_state(dimmed)

    def test_missing_or_wrong_size_rejected(self):
        for frame in (None, np.zeros((1080, 1920, 3), np.uint8),
                      np.zeros((720, 1280, 3), np.uint8)):
            with self.subTest(shape=getattr(frame, "shape", None)), self.assertRaises(ValueError):
                read_home_resource_state(frame)


if __name__ == "__main__":
    unittest.main()
