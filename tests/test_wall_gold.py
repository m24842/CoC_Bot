from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import cv2


PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / "src"))

from upgrader import Upgrader
from utils import Frame_Handler, Input_Handler


CURRENT = PROJECT / "tests" / "fixtures" / "20261119-234633-wall-gold-selection.png"
LATEST = PROJECT / "tests" / "fixtures" / "20261120-122423-wall-gold-selection.png"
OLDER = PROJECT / "tests" / "fixtures" / "watch-20261109-233901"
OLDER_SELECTION = OLDER / "1794260529860706000_main_home_wall_after_selection.png"
OLDER_PROMPT = OLDER / "1794260533610274700_main_home_wall_before_confirm.png"


class WallGoldSelectionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.wall = cv2.cvtColor(cv2.imread(str(CURRENT)), cv2.COLOR_BGR2RGB)
        cls.upgrader = Upgrader()

    def test_current_wall_selects_only_the_gold_button(self):
        self.assertTrue(self.upgrader._wall_selection_visible(self.wall))
        x, y = self.upgrader._wall_gold_upgrade_location(self.wall)
        self.assertAlmostEqual(x, 493.5 / 1920, delta=.003)
        self.assertAlmostEqual(y, 1000 / 1080, delta=.003)
        with patch.object(Frame_Handler, "get_frame", return_value=self.wall), \
                patch.object(Input_Handler, "click") as click:
            self.assertTrue(self.upgrader._click_wall_gold_upgrade())
        click.assert_called_once_with(x, y)

    def test_game_rendered_title_matches_latest_and_previous_scenery(self):
        frame = cv2.cvtColor(cv2.imread(str(LATEST)), cv2.COLOR_BGR2RGB)
        self.assertTrue(self.upgrader._wall_selection_visible(frame))
        self.assertEqual(self.upgrader._wall_gold_upgrade_location(frame), (.25703125, .9259259259259259))
        frame[590:646, 510:900] = 0
        self.assertFalse(self.upgrader._wall_selection_visible(frame))

    def test_elixir_and_rings_without_gold_never_click(self):
        frame = self.wall.copy()
        frame[865:1040, 405:580] = 0
        self.assertIsNone(self.upgrader._wall_gold_upgrade_location(frame))
        with patch.object(Frame_Handler, "get_frame", return_value=frame), \
                patch.object(Input_Handler, "click") as click:
            self.assertFalse(self.upgrader._click_wall_gold_upgrade())
        click.assert_not_called()

    def test_unaffordable_gold_price_is_rejected(self):
        frame = self.wall.copy()
        price = frame[878:905, 428:544]
        price[price.min(axis=2) > 210] = (255, 123, 114)
        self.assertIsNone(self.upgrader._wall_gold_upgrade_location(frame))

    def test_gold_controls_require_the_selected_wall_title(self):
        frame = self.wall.copy()
        frame[590:646, 510:900] = 0
        self.assertFalse(self.upgrader._wall_selection_visible(frame))
        self.assertIsNone(self.upgrader._wall_gold_upgrade_location(frame))

    def test_older_wall_selection_works_and_upgrade_prompt_is_distinct(self):
        selection = cv2.cvtColor(cv2.imread(str(OLDER_SELECTION)), cv2.COLOR_BGR2RGB)
        prompt = cv2.cvtColor(cv2.imread(str(OLDER_PROMPT)), cv2.COLOR_BGR2RGB)
        self.assertTrue(self.upgrader._wall_selection_visible(selection))
        self.assertIsNotNone(self.upgrader._wall_gold_upgrade_location(selection))
        self.assertFalse(self.upgrader._wall_selection_visible(prompt))
        self.assertIsNone(self.upgrader._wall_gold_upgrade_location(prompt))
