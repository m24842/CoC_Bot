from hashlib import shake_256
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from recovery import (
    Asset_Manager, Frame_Handler, VillageProfile, configs, identify_village,
    verify_village,
)
import recovery


def name_template(label):
    # Fixed binary identity patterns keep geometry independent of font metrics.
    # A long template must extend past the calendar's 152px visible prefix while
    # still fitting fully inside the 234px HUD region with its 5px inset.
    width = min(210, max(64, len(label) * 11))
    template = np.zeros((24, width), dtype=np.uint8)
    pixels = 20 * (width - 4)
    digest = shake_256(label.encode("utf-8")).digest((pixels + 7) // 8)
    bits = np.unpackbits(np.frombuffer(digest, dtype=np.uint8), count=pixels)
    template[2:-2, 2:-2] = bits.reshape(20, width - 4) * 255
    return template


def village_frame(hud_icon=None, player_name="primary"):
    frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
    if hud_icon is not None:
        icon = Asset_Manager.upgrader_assets[hud_icon]
        height, width = icon.shape[:2]
        frame[30:30 + height, 1700:1700 + width] = icon
    if player_name:
        name = Asset_Manager.misc_assets[f"village_name_{player_name}"]
        height, width = name.shape[:2]
        frame[90:90 + height, 186:186 + width] = name[..., None]
    return frame


class VillageVerificationTest(unittest.TestCase):
    def setUp(self):
        templates = {f"village_name_{name}": name_template(name)
                     for name in ("primary", "secondary", "longvillagealphaprime")}
        patched = patch.dict(Asset_Manager.misc_assets, templates)
        patched.start()
        self.addCleanup(patched.stop)

    def test_existing_configuration_without_new_account_options_uses_single_account(self):
        # Updating the source does not replace the user's ignored configs.py.
        with patch.object(recovery, "configs", SimpleNamespace()):
            profiles = recovery.configured_villages()
            self.assertEqual(profiles, (VillageProfile("", 5),))
            self.assertEqual(recovery.active_home_builders(), 5)
            with recovery.using_village(VillageProfile("secondary", 6)):
                self.assertEqual(recovery.active_home_builders(), 6)
            self.assertEqual(recovery.active_home_builders(), 5)

    def test_empty_configuration_does_not_request_a_screenshot(self):
        with patch.object(configs, "EXPECTED_VILLAGE", "", create=True), \
                patch.object(Frame_Handler, "get_frame") as capture:
            self.assertTrue(verify_village())
            capture.assert_not_called()

    def test_recognizes_both_villages_from_the_supplied_frame(self):
        with patch.object(configs, "EXPECTED_VILLAGE", "Primary", create=True), \
                patch.object(Frame_Handler, "get_frame") as capture:
            for hud_icon in ("home_gold", "builder_gold"):
                with self.subTest(hud_icon=hud_icon):
                    self.assertTrue(verify_village(village_frame(hud_icon)))
            capture.assert_not_called()

    def test_requires_identity_and_hud_to_coexist_in_the_frame(self):
        with patch.object(configs, "EXPECTED_VILLAGE", "Primary", create=True):
            self.assertFalse(verify_village(village_frame()))
            self.assertFalse(verify_village(village_frame("home_gold", player_name=False)))

    def test_dimmed_frame_requires_explicit_selection_and_the_same_hud(self):
        with patch.object(configs, "EXPECTED_VILLAGE", "Primary", create=True):
            frame = village_frame("home_gold") // 2
            self.assertFalse(verify_village(frame))
            self.assertTrue(verify_village(frame, dimmed=True))
            self.assertFalse(verify_village(village_frame() // 2, dimmed=True))

    def test_other_configured_profile_is_rejected(self):
        with patch.object(configs, "EXPECTED_VILLAGE", "Secondary", create=True):
            self.assertFalse(verify_village(village_frame("home_gold")))

    def test_dimmed_calendar_accepts_the_visible_prefix_of_any_long_name(self):
        template = Asset_Manager.misc_assets["village_name_longvillagealphaprime"]
        self.assertGreater(template.shape[1], 152)
        frame = village_frame("home_gold", player_name="longvillagealphaprime")
        frame[85:125, 338:415] = 0
        with patch.object(configs, "EXPECTED_VILLAGE", "LongVillageAlphaPrime", create=True):
            self.assertFalse(verify_village(frame))
            frame //= 2
            self.assertFalse(verify_village(frame))
            self.assertTrue(verify_village(frame, dimmed=True))

    def test_shared_visible_prefix_cannot_select_between_configured_names(self):
        first = Asset_Manager.misc_assets["village_name_longvillagealphaprime"]
        second = first.copy()
        second[:, 152:] = 255 - second[:, 152:]
        profiles = (VillageProfile("LongVillageAlphaPrime", 5), VillageProfile("LongVillageBeta", 5))
        with patch.dict(Asset_Manager.misc_assets, {"village_name_longvillagebeta": second}):
            frame = village_frame("home_gold", player_name="longvillagealphaprime")
            self.assertEqual(identify_village(profiles, frame), profiles[0])
            frame //= 2
            frame[85:125, 338:415] = 0
            self.assertIsNone(identify_village(profiles, frame, dimmed=True))

    def test_device_failure_reaches_the_recovery_caller(self):
        with patch.object(configs, "EXPECTED_VILLAGE", "Primary", create=True), \
                patch.object(Frame_Handler, "get_frame", side_effect=ConnectionError):
            with self.assertRaises(ConnectionError):
                verify_village()
