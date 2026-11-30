from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import cv2
import numpy as np


PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / "src"))

import utils


DELIVERED_REWARD = PROJECT / "tests" / "fixtures" / "20261117-after-day6.png"


def village_hud(asset):
    filename = {
        "home_gold": "20261121-225938-home-resource-full.png",
        "builder_gold": "home-resource-20261121-230342.png",
    }[asset]
    # Use actual own-village controls, including the Gems HUD. A gold icon
    # alone is also visible in battle and cannot establish navigation state.
    path = PROJECT / "tests" / "fixtures" / filename
    return cv2.cvtColor(cv2.imread(str(path)), cv2.COLOR_BGR2RGB)


class BuilderNavigationTest(unittest.TestCase):
    def setUp(self):
        cache = patch.dict(utils.TEMP_CACHE)
        cache.start()
        self.addCleanup(cache.stop)

    def test_waits_then_acknowledges_delivered_temporary_storage_reward(self):
        delivery = cv2.cvtColor(cv2.imread(str(DELIVERED_REWARD)), cv2.COLOR_BGR2RGB)
        builder = village_hud("builder_gold")
        frames = [np.zeros_like(builder), delivery, builder, builder, builder]
        with patch.object(utils.Frame_Handler, "get_frame", side_effect=frames), \
                patch.object(utils.Input_Handler, "click") as click, \
                patch.object(utils.Input_Handler, "zoom") as zoom, patch("time.sleep"):
            self.assertTrue(utils.to_builder_base())
        click.assert_called_once()
        x, y = click.call_args.args
        self.assertAlmostEqual(x, .491, delta=.004)
        self.assertAlmostEqual(y, .856, delta=.004)
        zoom.assert_not_called()
        self.assertEqual(utils.TEMP_CACHE["location"], "builder_base")

    def test_unrecognized_view_times_out_without_input(self):
        unknown = np.zeros((1080, 1920, 3), dtype=np.uint8)
        with patch.object(utils.Frame_Handler, "get_frame", return_value=unknown), \
                patch.object(utils.Frame_Handler, "save_frame") as diagnostic, \
                patch.object(utils.Input_Handler, "click") as click, \
                patch.object(utils.Input_Handler, "zoom") as zoom, \
                patch("time.monotonic", side_effect=[0, 0, 15]), patch("time.sleep"):
            with self.assertRaisesRegex(RuntimeError, "current village is unrecognized"):
                utils.to_builder_base()
        click.assert_not_called()
        zoom.assert_not_called()
        self.assertIs(diagnostic.call_args.args[0], unknown)

    def test_home_to_builder_matches_the_area_resized_boat(self):
        home = village_hud("home_gold")
        builder = village_hud("builder_gold")
        boat = cv2.resize(utils.Asset_Manager.misc_assets["boat_icon"], None, fx=.45, fy=.45,
                          interpolation=cv2.INTER_AREA)
        height, width = boat.shape[:2]
        left, top = 480, 620
        home[top:top + height, left:left + width] = boat
        with patch.object(utils.Frame_Handler, "get_frame", side_effect=[home, home, builder]), \
                patch.object(utils.Input_Handler, "click") as click, \
                patch.object(utils.Input_Handler, "zoom") as zoom, patch("time.sleep"):
            self.assertTrue(utils.to_builder_base())
        click.assert_called_once()
        x, y = click.call_args.args
        self.assertAlmostEqual(x, (left + width / 2) / home.shape[1], delta=.003)
        self.assertAlmostEqual(y, (top + height / 2) / home.shape[0], delta=.003)
        zoom.assert_not_called()
