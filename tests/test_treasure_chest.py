from pathlib import Path
import sys
import unittest
from unittest.mock import call, patch

import cv2
import numpy as np


PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / "src"))

import game_popups


FIXTURE_ROOT = PROJECT / "tests" / "fixtures"
FIXTURES = tuple(FIXTURE_ROOT / name for name in (
    "chest-start-raw.png", "chest-tap1-raw.png", "chest-tap2-raw.png",
    "chest-tap3-raw.png", "chest-tap4-raw.png", "chest-return-home-raw.png",
))


class TreasureChestTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.frames = [cv2.cvtColor(cv2.imread(str(path)), cv2.COLOR_BGR2RGB) for path in FIXTURES]

    def test_four_verified_cracks_then_existing_delivery_continue_returns_home(self):
        state = {"clicks": 0}

        def advance(*position):
            state["clicks"] += 1

        def capture(**kwargs):
            return self.frames[min(state["clicks"], 5)]

        with patch.object(game_popups.utils.Input_Handler, "click") as click, \
                patch.object(game_popups.utils.Frame_Handler, "save_frame"), \
                patch.object(game_popups.utils.Frame_Handler, "get_frame", side_effect=capture), \
                patch("game_popups.time.sleep"):
            click.side_effect = advance
            self.assertTrue(game_popups.dismiss_treasure_hunt_chest(self.frames[0]))
        self.assertEqual(click.call_args_list[:4], [call(.5, 800 / 1080)] * 4)
        self.assertEqual(click.call_count, 5)
        x, y = click.call_args.args
        self.assertAlmostEqual(x, .508, delta=.004)
        self.assertAlmostEqual(y, .884, delta=.004)

    def test_treasure_delivery_variant_requires_message_and_enabled_continue(self):
        delivered = self.frames[4]
        missing = delivered.copy()
        missing[810:907, 576:1383] = 0
        with patch.object(game_popups.utils.Input_Handler, "click") as click:
            self.assertFalse(game_popups.dismiss_delivered_temporary_reward(missing))
        click.assert_not_called()

        gray = delivered.copy()
        button = gray[900:1005, 820:1135]
        button[:] = cv2.cvtColor(button, cv2.COLOR_RGB2GRAY)[..., None]
        with patch.object(game_popups.utils.Input_Handler, "click") as click:
            with self.assertRaisesRegex(RuntimeError, "without its green Continue"):
                game_popups.dismiss_delivered_temporary_reward(gray)
        click.assert_not_called()

    def test_every_closed_stage_has_the_room_and_an_active_hammer(self):
        for frame in self.frames[:4]:
            self.assertTrue(game_popups._treasure_chest_visible(frame))
        self.assertFalse(game_popups._treasure_chest_visible(self.frames[4]))
        self.assertFalse(game_popups._treasure_chest_visible(self.frames[5]))

    def test_either_missing_anchor_prevents_input(self):
        for bounds in ((825, 0, 1095, 346), (672, 842, 1190, 1005)):
            frame = self.frames[0].copy()
            left, top, right, bottom = bounds
            frame[top:bottom, left:right] = 0
            with self.subTest(bounds=bounds), patch.object(game_popups.utils.Input_Handler, "click") as click:
                self.assertFalse(game_popups.dismiss_treasure_hunt_chest(frame))
                click.assert_not_called()

    def test_persistent_closed_chest_stops_after_four_taps(self):
        with patch.object(game_popups.utils.Input_Handler, "click") as click, \
                patch.object(game_popups.utils.Frame_Handler, "save_frame"), \
                patch.object(game_popups.utils.Frame_Handler, "get_frame", return_value=self.frames[0]), \
                patch("game_popups.time.sleep"):
            self.assertFalse(game_popups.dismiss_treasure_hunt_chest(self.frames[0]))
        self.assertEqual(click.call_args_list, [call(.5, 800 / 1080)] * 4)

    def test_unrecognized_reward_reveal_gets_no_followup_click(self):
        unknown = np.zeros_like(self.frames[0])
        with patch.object(game_popups.utils.Input_Handler, "click") as click, \
                patch.object(game_popups.utils.Frame_Handler, "save_frame"), \
                patch.object(game_popups.utils.Frame_Handler, "get_frame", return_value=unknown), \
                patch("game_popups.time.sleep"):
            self.assertFalse(game_popups.dismiss_treasure_hunt_chest(self.frames[0]))
        click.assert_called_once_with(.5, 800 / 1080)
