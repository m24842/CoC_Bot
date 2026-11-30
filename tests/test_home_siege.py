from pathlib import Path
import sys
import unittest
from unittest.mock import call, patch

import cv2
import numpy as np


PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / "src"))

import attacker


SIEGE_TROOP_BAR = PROJECT / "tests" / "fixtures" / "siege-troopbar.png"


class HomeSiegeTest(unittest.TestCase):
    def test_genuine_siege_card_is_detected(self):
        frame = cv2.cvtColor(cv2.imread(str(SIEGE_TROOP_BAR)), cv2.COLOR_BGR2RGB)
        centers, kinds, counts, _ = attacker.Attacker().detect_troop_positions(
            frame, return_types=True, return_counts=True
        )
        siege = next(index for index, center in enumerate(centers) if abs(center - 0.197) < 0.002)
        self.assertEqual((kinds[siege], counts[siege]), ("siege", 1))

    def test_clan_exclusion_keeps_available_siege_card(self):
        raid = attacker.Attacker()
        center = np.array([0.11, 0.20, 0.29, 0.37])
        bounds = [edge for value in center for edge in (value - 0.03, value + 0.03)]
        strip = np.zeros((194, 1920, 3), dtype=np.uint8)
        detected = center, bounds, ["troop", "clan", "siege", "hero"], [-1, 1, 1, 1], 0
        with (
            patch.object(attacker, "ATTACK_SLOT_RANGE", (0, 10)),
            patch.object(raid, "_prepare_home_deployment"),
            patch.object(raid, "detect_troop_positions", return_value=detected),
            patch.object(raid, "_confirm_home_troop_deployment", return_value=True) as confirm,
            patch.object(raid, "deploy_troops") as deploy,
            patch.object(raid, "_wait_for_home_raid_result", return_value=True),
            patch.object(attacker.Frame_Handler, "get_frame_section", return_value=strip),
            patch.object(attacker.Frame_Handler, "locate", return_value=(None, None)),
            patch.object(attacker.Frame_Handler, "screenshot"),
            patch.object(attacker.Frame_Handler, "save_frame"),
            patch.object(attacker.Input_Handler, "swipe_left"),
            patch("time.sleep"),
        ):
            self.assertTrue(raid.complete_normal_attack(exclude_clan_troops=True))
        confirm.assert_called_once_with(0.11)
        _, eligible, kinds, _ = deploy.call_args.args
        self.assertEqual(dict(zip(kinds, eligible)), {"troop": 0, "clan": 0, "siege": 1})

    def test_siege_selects_card_and_taps_battlefield_once(self):
        with (
            patch.object(attacker.Input_Handler, "down"),
            patch.object(attacker.Input_Handler, "up"),
            patch.object(attacker.Input_Handler, "click") as click,
        ):
            attacker.Attacker().deploy_troops([0.20], card_types=["siege"], card_counts=[1])
        self.assertEqual(click.call_args_list, [call(0.20, 0.9), call(0.5, 0.8), call(0.01, 0.9)])
