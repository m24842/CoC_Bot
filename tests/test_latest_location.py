from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import cv2
import numpy as np


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import utils


HOME_COLORS = ((255, 242, 85), (255, 73, 255), (63, 48, 66), (211, 236, 116))
BUILDER_COLORS = ((255, 255, 87), (158, 49, 255), (211, 236, 116))


def palette_frame(colors, bottom, *, pixels=3, x=1830):
    frame = gems_frame(280 if len(colors) == 4 else 205)
    for index, color in enumerate(colors):
        y = int(1080 * (0.02 + (bottom - 0.02) * (index + 0.5) / len(colors)))
        frame[y, x:x + pixels] = color
    return frame


def gems_frame(row):
    frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
    for y, x, color in (
        (row, 1615, (255, 255, 255)),
        (row, 1605, (255, 255, 255)),
        (row - 10, 1615, (235, 235, 235)),
        (row - 17, 1600, (85, 224, 52)),
        (row, 1860, (209, 236, 121)),
        (row - 13, 1860, (152, 205, 65)),
    ):
        frame[y, x] = color
    return frame


def genuine_frame(name):
    path = Path(__file__).resolve().parent / "fixtures" / name
    frame = cv2.imread(str(path))
    if frame is None:
        raise AssertionError(f"Missing rendered location fixture: {path}")
    return cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)


class LatestLocationTests(unittest.TestCase):
    def test_upstream_palettes_recognize_the_supplied_frame_without_capture(self):
        for detector, colors, bottom in (
            (utils.in_home_base, HOME_COLORS, 0.3),
            (utils.in_builder_base, BUILDER_COLORS, 0.225),
        ):
            with self.subTest(detector=detector.__name__), \
                    patch.object(utils.Frame_Handler, "get_frame") as capture, \
                    patch.object(utils.Frame_Handler, "get_frame_section") as section_capture, \
                    patch.object(utils.Frame_Handler, "locate", return_value=(None, None)) as locate:
                self.assertTrue(detector(palette_frame(colors, bottom)))
                capture.assert_not_called()
                section_capture.assert_not_called()
                locate.assert_not_called()

    def test_missing_icon_or_isolated_color_noise_never_authorizes_the_palette(self):
        for detector, colors, bottom in (
            (utils.in_home_base, HOME_COLORS, 0.3),
            (utils.in_builder_base, BUILDER_COLORS, 0.225),
        ):
            missing = palette_frame(colors, bottom)
            missing[:int(1080 * 0.08), 1824:] = 0
            for frame in (missing, palette_frame(colors, bottom, pixels=1),
                          palette_frame(colors, bottom, x=300)):
                with self.subTest(detector=detector.__name__), \
                        patch.object(utils.Frame_Handler, "get_frame") as capture, \
                        patch.object(utils.Frame_Handler, "locate", return_value=(None, None)):
                    self.assertFalse(detector(frame))
                    capture.assert_not_called()

    def test_home_and_builder_palette_checks_remain_distinct(self):
        with patch.object(utils.Frame_Handler, "locate", return_value=(None, None)):
            self.assertFalse(utils.in_builder_base(palette_frame(HOME_COLORS, 0.3)))
            self.assertFalse(utils.in_home_base(palette_frame(BUILDER_COLORS, 0.225)))

    def test_template_fallback_uses_the_supplied_frame_and_retains_its_threshold(self):
        for detector, row in ((utils.in_home_base, 280), (utils.in_builder_base, 205)):
            frame = gems_frame(row)
            with self.subTest(detector=detector.__name__), \
                    patch.object(utils.Frame_Handler, "get_frame") as capture, \
                    patch.object(utils.Frame_Handler, "locate", return_value=(0.7, 0.2)) as locate:
                self.assertTrue(detector(frame))
                capture.assert_not_called()
                self.assertTrue(np.shares_memory(locate.call_args.kwargs["frame"], frame))
                self.assertEqual(locate.call_args.kwargs["thresh"], 0.88)

    def test_missing_gems_controls_rejects_even_a_matching_gold_coin(self):
        for detector, colors, bottom, row in (
            (utils.in_home_base, HOME_COLORS, 0.3, 280),
            (utils.in_builder_base, BUILDER_COLORS, 0.225, 205),
        ):
            frame = palette_frame(colors, bottom)
            frame[row - 20:row + 5, 1595:1620] = 0
            with self.subTest(detector=detector.__name__), \
                    patch.object(utils.Frame_Handler, "get_frame") as capture, \
                    patch.object(utils.Frame_Handler, "locate", return_value=(0.7, 0.2)) as locate:
                self.assertFalse(detector(frame))
                capture.assert_not_called()
                locate.assert_not_called()

    def test_real_own_village_huds_are_distinct(self):
        home = genuine_frame("20261121-225938-home-resource-full.png")
        builder = genuine_frame("home-resource-20261121-230342.png")
        self.assertTrue(utils.in_home_base(home))
        self.assertFalse(utils.in_builder_base(home))
        self.assertTrue(utils.in_builder_base(builder))
        self.assertFalse(utils.in_home_base(builder))
        home_cart = genuine_frame("builder-resource-20261123-082754.png")
        self.assertTrue(utils.in_home_base(home_cart))
        self.assertFalse(utils.in_builder_base(home_cart))

    def test_real_attack_and_result_screens_are_not_own_village(self):
        for name in ("home-resource-20261121-230039.png",
                     "20261117-115116-home-victory-claim.png"):
            frame = genuine_frame(name)
            with self.subTest(fixture=name):
                self.assertFalse(utils.in_home_base(frame))
                self.assertFalse(utils.in_builder_base(frame))

    def test_dimmed_and_displaced_own_huds_do_not_pass_location_checks(self):
        for detector, name in (
            (utils.in_home_base, "20261121-225938-home-resource-full.png"),
            (utils.in_builder_base, "home-resource-20261121-230342.png"),
        ):
            original = genuine_frame(name)
            with self.subTest(detector=detector.__name__):
                self.assertFalse(detector((original * 0.65).astype(np.uint8)))
                self.assertFalse(detector(np.roll(original, 20, axis=0)))

    def test_default_call_takes_exactly_one_fresh_rgb_frame(self):
        for detector, colors, bottom in (
            (utils.in_home_base, HOME_COLORS, 0.3),
            (utils.in_builder_base, BUILDER_COLORS, 0.225),
        ):
            with self.subTest(detector=detector.__name__), \
                    patch.object(utils.Frame_Handler, "get_frame", return_value=palette_frame(colors, bottom)) as capture, \
                    patch.object(utils.Frame_Handler, "get_frame_section") as section_capture:
                self.assertTrue(detector())
                capture.assert_called_once_with(grayscale=False)
                section_capture.assert_not_called()

    def test_color_fast_path_rejects_empty_grayscale_and_non_rgb_arrays(self):
        for frame in (None, np.zeros((0, 0, 3), dtype=np.uint8),
                      np.zeros((1080, 1920), dtype=np.uint8),
                      np.zeros((1080, 1920, 4), dtype=np.uint8),
                      np.zeros((1080, 1920, 3), dtype=float)):
            with self.subTest(shape=getattr(frame, "shape", None)):
                self.assertFalse(utils._resource_icon_colors_match(
                    frame, (0.95, 0.02, 1.0, 0.3), HOME_COLORS))


if __name__ == "__main__":
    unittest.main()
