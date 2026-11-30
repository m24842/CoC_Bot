from itertools import count
from pathlib import Path
import sys
import unittest
from unittest.mock import call, patch

import cv2
import numpy as np


PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / "src"))

import attacker


FIXTURE_ROOT = PROJECT / "tests" / "fixtures"
BEFORE = FIXTURE_ROOT / "20261121-100936-backup-before.png"
AFTER_ONE = FIXTURE_ROOT / "20261121-100957-backup-one-used.png"
SIEGE_ONLY = FIXTURE_ROOT / "siege-troopbar.png"


def read_rgb(path):
    return cv2.cvtColor(cv2.imread(str(path)), cv2.COLOR_BGR2RGB)


class HomeBackupTest(unittest.TestCase):
    def test_genuine_x40_and_x39_cards_each_detect_one_backup_stack(self):
        raid = attacker.Attacker()
        for path in (BEFORE, AFTER_ONE):
            with self.subTest(fixture=path.name):
                frame = read_rgb(path)
                strip = attacker.Frame_Handler.crop(frame, 0, .82, 1, 1)
                centers, kinds, counts, _ = raid.detect_troop_positions(
                    strip, return_types=True, return_counts=True
                )
                self.assertEqual(kinds.count("backup"), 1)
                self.assertEqual(kinds.count("siege"), 1)
                backup = kinds.index("backup")
                self.assertAlmostEqual(centers[backup], .4138, delta=.003)
                self.assertEqual(counts[backup], -1)
                self.assertLess(raid._home_card_gray_fraction(frame, centers[backup]), .95)

    def test_regular_siege_fixture_has_no_backup_troop(self):
        centers, kinds, counts, _ = attacker.Attacker().detect_troop_positions(
            read_rgb(SIEGE_ONLY), return_types=True, return_counts=True
        )
        self.assertNotIn("backup", kinds)
        siege = next(index for index, center in enumerate(centers) if abs(center - .197) < .002)
        self.assertEqual((kinds[siege], counts[siege]), ("siege", 1))

    def test_backup_deployment_continues_past_normal_two_second_hold(self):
        raid = attacker.Attacker()
        with (
            patch.object(attacker.Frame_Handler, "get_frame", return_value=np.zeros((1, 1, 3))),
            patch.object(raid, "_home_card_gray_fraction", side_effect=[.2, .2, .2, .97]) as depleted,
            patch.object(attacker.Input_Handler, "down") as down,
            patch.object(attacker.Input_Handler, "up") as up,
            patch("time.monotonic", side_effect=count()),
            patch("time.sleep"),
        ):
            self.assertTrue(raid._deploy_backup_troops(.414))
        self.assertEqual(depleted.call_count, 4)
        down.assert_called_once_with(.5, .8, pointer=0)
        up.assert_called_once_with(pointer=0)

    def test_undepleted_stack_times_out_and_releases_touch(self):
        raid = attacker.Attacker()
        with (
            patch.object(attacker.Frame_Handler, "get_frame", return_value=np.zeros((1, 1, 3))),
            patch.object(raid, "_home_card_gray_fraction", return_value=.2) as depleted,
            patch.object(attacker.Input_Handler, "down"),
            patch.object(attacker.Input_Handler, "up") as up,
            patch("time.monotonic", side_effect=count()),
            patch("time.sleep"),
        ):
            self.assertFalse(raid._deploy_backup_troops(.414))
        self.assertLessEqual(depleted.call_count, 12)
        up.assert_called_once_with(pointer=0)

    def test_backup_frame_failure_releases_both_held_pointers(self):
        with (
            patch.object(attacker.Frame_Handler, "get_frame", side_effect=ConnectionError("ADB unavailable")),
            patch.object(attacker.Input_Handler, "click") as click,
            patch.object(attacker.Input_Handler, "down") as down,
            patch.object(attacker.Input_Handler, "up") as up,
        ):
            with self.assertRaises(ConnectionError):
                attacker.Attacker().deploy_troops([.414], card_types=["backup"], card_counts=[-1])
        self.assertEqual(down.call_args_list, [call(.5, .8, pointer=1), call(.5, .8, pointer=0)])
        self.assertEqual(up.call_args_list, [call(pointer=0), call(pointer=1)])
        click.assert_called_once_with(.414, .9)

    def test_backup_touch_failure_still_releases_both_pointers(self):
        def hold(x, y, *, pointer):
            if pointer == 0:
                raise ConnectionError("Touch connection lost")

        with (
            patch.object(attacker.Input_Handler, "click"),
            patch.object(attacker.Input_Handler, "down", side_effect=hold),
            patch.object(attacker.Input_Handler, "up") as up,
        ):
            with self.assertRaises(ConnectionError):
                attacker.Attacker().deploy_troops([.414], card_types=["backup"], card_counts=[-1])
        self.assertEqual(up.call_args_list, [call(pointer=0), call(pointer=1)])
