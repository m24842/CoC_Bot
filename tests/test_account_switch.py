from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import cv2
import numpy as np


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from account_switch import _find_control, _PICKER_ACCOUNTS_BOUNDS, utils


def picker_template(label):
    template = np.full((40, 220, 3), 245, dtype=np.uint8)
    cv2.putText(template, label, (8, 28), cv2.FONT_HERSHEY_SIMPLEX,
                0.8, (20, 20, 20), 2, cv2.LINE_8)
    return template


def picker_rows(*accounts):
    frame = np.full((1080, 1920, 3), 245, dtype=np.uint8)
    for name, y in zip(accounts, (570, 711)):
        template = utils.Asset_Manager.misc_assets[f"account_picker_{name}"]
        height, width = template.shape[:2]
        frame[y:y + height, 1464:1464 + width] = template
    return frame


class SavedAccountPickerTest(unittest.TestCase):
    def setUp(self):
        templates = {f"account_picker_{name}": picker_template(name)
                     for name in ("primary", "secondary")}
        patched = patch.dict(utils.Asset_Manager.misc_assets, templates)
        patched.start()
        self.addCleanup(patched.stop)

    def test_target_is_selected_by_name_after_rows_change_order(self):
        name = "account_picker_secondary"
        first = _find_control(picker_rows("secondary", "primary"), name, _PICKER_ACCOUNTS_BOUNDS)
        second = _find_control(picker_rows("primary", "secondary"), name, _PICKER_ACCOUNTS_BOUNDS)
        self.assertLess(first[1], 0.6)
        self.assertGreater(second[1], 0.65)

    def test_ambiguous_or_missing_target_cannot_be_selected(self):
        name = "account_picker_secondary"
        for frame in (picker_rows("secondary", "secondary"), picker_rows("primary")):
            self.assertIsNone(_find_control(frame, name, _PICKER_ACCOUNTS_BOUNDS))
