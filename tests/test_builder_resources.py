import sys
import unittest
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from builder_resources import read_builder_resource_state

FIXTURE_ROOT = ROOT / "tests" / "fixtures"
FULL = "home-resource-20261121-230342.png"
PARTIAL = "builder-loot-fixtures/20261110-0053/main_builder_raid_after_recovery.png"


def fixture(name):
    frame = cv2.imread(str(FIXTURE_ROOT / name))
    if frame is None:
        raise AssertionError(f"Missing genuine Builder resource fixture: {name}")
    return cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)


class BuilderResourceTests(unittest.TestCase):
    def test_genuine_full_gold_and_elixir(self):
        self.assertEqual(read_builder_resource_state(fixture(FULL)),
                         {"gold": True, "elixir": True})

    def test_genuine_partial_storage(self):
        for name in (PARTIAL,
                     "builder-loot-live-20261110-0107/main_builder_loot_attack_after.png"):
            with self.subTest(fixture=name):
                self.assertEqual(read_builder_resource_state(fixture(name)),
                                 {"gold": False, "elixir": False})

    def test_one_pixel_shortfall_in_each_resource(self):
        original = fixture(FULL)
        for name, y1, y2, x in (("gold", 56, 70, 1496),
                                ("elixir", 131, 145, 1495)):
            with self.subTest(resource=name):
                frame = original.copy()
                frame[y1:y2, x] = (7, 31, 45)
                state = read_builder_resource_state(frame)
                self.assertFalse(state[name])
                self.assertEqual(sum(state.values()), 1)

    def test_home_battle_and_dimmed_screens_rejected(self):
        for name in ("20261121-225938-home-resource-full.png",
                     "home-resource-20261121-230039.png",
                     "builder-resource-20261123-082754.png"):
            with self.subTest(fixture=name), self.assertRaises(ValueError):
                read_builder_resource_state(fixture(name))
        with self.assertRaises(ValueError):
            read_builder_resource_state((fixture(FULL) * .65).astype(np.uint8))

    def test_square_builder_currency_icon_required(self):
        frame = fixture(FULL)
        frame[20:95, 1820:1915] = 0
        with self.assertRaisesRegex(ValueError, "currency identity"):
            read_builder_resource_state(frame)

    def test_wrong_size_dtype_and_occluded_bar_rejected(self):
        for frame in (None, np.zeros((720, 1280, 3), np.uint8),
                      fixture(FULL).astype(np.float32)):
            with self.subTest(shape=getattr(frame, "shape", None)), self.assertRaises(ValueError):
                read_builder_resource_state(frame)
        frame = fixture(FULL)
        frame[50:70, 1493] = 100
        with self.assertRaisesRegex(ValueError, "displaced or occluded"):
            read_builder_resource_state(frame)


if __name__ == "__main__":
    unittest.main()
