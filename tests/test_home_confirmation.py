from contextlib import ExitStack, contextmanager
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import numpy as np


PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / "src"))

import utils
from upgrader import Upgrader


class FreshHomeConfirmationTests(unittest.TestCase):
    def setUp(self):
        self.upgrader = Upgrader()
        self.blank = np.zeros((1080, 1920, 3), dtype=np.uint8)
        self.confirmation = self.blank.copy()
        template = self.upgrader.assets["confirm"]
        self.left, self.top = 800, 600
        height, width = template.shape[:2]
        self.confirmation[self.top:self.top + height, self.left:self.left + width] = template
        self.expected_click = ((self.left + width / 2) / 1920,
                               (self.top + height / 2) / 1080)

    @contextmanager
    def device_frames(self, frames, cached):
        # Keep the real frame cache and recognition code; isolate only device I/O.
        capture = Mock(side_effect=frames)
        device = SimpleNamespace(screenshot=capture)
        with ExitStack() as stack:
            stack.enter_context(patch.object(utils, "ADB_Manager",
                                             SimpleNamespace(adbutils_device=device)))
            stack.enter_context(patch.object(utils.Frame_Handler, "cached_frame", cached))
            # These tests isolate freshness. The real dialog/currency/price
            # verifier is exercised by test_strict_upgrade_confirmation.
            stack.enter_context(patch.object(self.upgrader, "_payment_confirm_location",
                side_effect=lambda frame, name, currencies: utils.Frame_Handler.locate(
                    self.upgrader.assets["confirm"], frame=frame, grayscale=False, thresh=.85)))
            click = stack.enter_context(patch.object(utils.Input_Handler, "click"))
            yield capture, click

    def test_button_in_old_frame_cannot_authorize_a_click(self):
        with self.device_frames([self.blank], self.confirmation) as (capture, click):
            self.assertFalse(self.upgrader._click_home_confirm(timeout=0))
        capture.assert_called_once_with()
        click.assert_not_called()

    def test_retry_observes_button_that_appears_after_the_first_capture(self):
        with self.device_frames([self.blank, self.confirmation], self.blank) as (capture, click), \
                patch("time.time", side_effect=[0, 0, 1]), patch("time.sleep"):
            self.assertTrue(self.upgrader._click_home_confirm(timeout=1))
        self.assertEqual(capture.call_count, 2)
        click.assert_called_once_with(*self.expected_click)

    def test_capture_failure_cannot_reuse_a_previous_confirmation(self):
        with self.device_frames(RuntimeError("capture unavailable"), self.confirmation) as (capture, click):
            with self.assertRaisesRegex(RuntimeError, "capture unavailable"):
                self.upgrader._click_home_confirm(timeout=0)
        capture.assert_called_once_with()
        click.assert_not_called()


if __name__ == "__main__":
    unittest.main()
