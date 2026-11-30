"""Payments require a verified upgrade identity, resource and readable price."""

from contextlib import ExitStack
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import upgrader
from upgrader import Upgrader
from utils import Frame_Handler, Input_Handler


class StrictUpgradeNameTests(unittest.TestCase):
    def test_weak_ambiguous_missing_and_nonfinite_names_are_rejected(self):
        for matches in (
            [(None, None, .01), (None, None, .02)],
            [(.5, .5, .94), (.5, .5, .90)],
            [(None, None, 1), (.5, .5, .2)],
            [(float("nan"), .5, .99), (.5, .5, .2)],
            [(.5, .5, float("nan")), (.5, .5, .2)],
            [(.5, .5, .95), (.5, .5, float("inf"))],
            [],
        ):
            with self.subTest(matches=matches), self.assertRaises(ValueError):
                Upgrader._confident_upgrade_name(["Archer", "Goblin"], matches)

    def test_a_confident_unique_match_returns_its_actual_identity(self):
        self.assertEqual(Upgrader._confident_upgrade_name(
            ["Archer", "Goblin"], [(.5, .5, .25), (.5, .5, .95)]), "goblin")


class StrictUpgradePaymentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = Path(__file__).resolve().parent / "fixtures" / "research-elixir-confirm.png"
        observed = cv2.imread(str(path))
        if observed is None:
            raise AssertionError(f"Missing rendered upgrade confirmation: {path}")
        cls.frame = cv2.cvtColor(observed, cv2.COLOR_BGR2RGB)
        cls.upgrader = Upgrader()
        cls.expected = (1344.5 / 1920, 905.5 / 1080)

    def setUp(self):
        # Vocabulary is local and deterministic; no wiki/OCR/model request.
        vocabulary = patch.object(upgrader, "get_vocab_in_categories",
                                  return_value=["Goblin", "Archer", "Sneaky Goblin"])
        vocabulary.start()
        self.addCleanup(vocabulary.stop)

    def locate(self, frame=None, *, name="Goblin", currencies=("elixir", "dark_elixir")):
        return self.upgrader._payment_confirm_location(
            self.frame if frame is None else frame, name, currencies)

    def test_real_research_dialog_identifies_name_price_and_regular_elixir_button(self):
        self.assertEqual(self.upgrader._recognize_upgrade_name(self.frame, ["all"]), "goblin")
        self.assertEqual(self.upgrader._confirmation_price(self.frame[933:985, 1175:1415]), 5_500_000)
        self.assertEqual(self.locate(), self.expected)
        with patch.object(Frame_Handler, "get_frame", return_value=self.frame) as capture, \
                patch.object(Input_Handler, "click") as click:
            self.assertTrue(self.upgrader._click_home_confirm(
                timeout=0, upgrade_name="Goblin", currencies=("elixir",)))
        capture.assert_called_once_with(grayscale=False)
        click.assert_called_once_with(*self.expected)

    def test_get_name_uses_one_supplied_fresh_frame_and_ignores_duplicate_vocab_entries(self):
        with patch.object(upgrader, "get_vocab_in_categories", return_value=["Goblin", "goblin", "Archer"]), \
                patch.object(Frame_Handler, "get_frame", return_value=self.frame) as capture:
            self.assertEqual(self.upgrader._get_upgrade_name(["troops"]), "goblin")
        capture.assert_called_once_with(grayscale=False)

    def test_wrong_or_unconfigured_title_and_wrong_currency_do_not_authorize_payment(self):
        self.assertEqual(self.locate(name="Archer"), (None, None))
        self.assertEqual(self.locate(name=None), (None, None))
        self.assertEqual(self.locate(currencies=("gold",)), (None, None))
        self.assertEqual(self.locate(currencies=("gems",)), (None, None))
        missing = self.frame.copy()
        missing[:150] = 0
        self.assertEqual(self.locate(missing), (None, None))

    def test_red_unaffordable_price_and_missing_digits_do_not_authorize_payment(self):
        red = self.frame.copy()
        price = red[933:985, 1175:1415]
        price[price.min(axis=2) >= 220] = (255, 123, 114)
        self.assertEqual(self.locate(red), (None, None))
        blank = self.frame.copy()
        blank[933:985, 1175:1415] = 0
        self.assertEqual(self.locate(blank), (None, None))

    def test_magic_item_button_alone_and_unknown_currency_never_receive_a_click(self):
        frame = self.frame.copy()
        frame[875:1014, 1190:1505] = 0
        with patch.object(Frame_Handler, "get_frame", return_value=frame), \
                patch.object(Input_Handler, "click") as click:
            self.assertFalse(self.upgrader._click_home_confirm(
                timeout=0, upgrade_name="Goblin", currencies=("elixir",)))
        click.assert_not_called()
        missing_icon = self.frame.copy()
        missing_icon[930:1000, 1415:1505] = 0
        self.assertEqual(self.locate(missing_icon), (None, None))

    def test_two_verified_regular_buttons_are_ambiguous(self):
        duplicate = self.frame.copy()
        duplicate[875:1014, 600:915] = self.frame[875:1014, 1190:1505]
        self.assertEqual(self.locate(duplicate), (None, None))

    def test_gem_and_builder_currency_shapes_cannot_be_used_as_regular_elixir(self):
        gem = self.upgrader.assets["currency_gems"]
        self.assertTrue(self.upgrader._payment_currency_present(gem, "gems"))
        self.assertFalse(self.upgrader._payment_currency_present(gem, "elixir"))
        self.assertFalse(self.upgrader._payment_currency_present(
            self.upgrader.assets["currency_builder_elixir"], "elixir"))
        self.assertEqual(self.locate(currencies=("builder_elixir",)), (None, None))

    def test_an_additional_gem_symbol_blocks_a_regular_resource_confirmation(self):
        with_gem = self.frame.copy()
        gem = cv2.resize(self.upgrader.assets["currency_gems"], None, fx=.45, fy=.45,
                         interpolation=cv2.INTER_NEAREST)
        height, width = gem.shape[:2]
        with_gem[970:970 + height, 1475:1475 + width] = gem
        self.assertTrue(self.upgrader._payment_currency_present(with_gem[884:1004, 1175:1514], "gems"))
        self.assertEqual(self.locate(with_gem), (None, None))

    def test_blank_green_strip_never_authorizes_a_builder_upgrade(self):
        green = np.full((1080, 1920, 3), (189, 230, 76), dtype=np.uint8)
        with patch.object(Frame_Handler, "get_frame", return_value=green), \
                patch.object(Input_Handler, "click") as click:
            self.assertFalse(self.upgrader._click_builder_confirm(
                timeout=0, upgrade_name="Archer Tower"))
        click.assert_not_called()

    def test_builder_locator_carries_expected_identity_and_currency_to_fresh_verifier(self):
        with patch.object(Frame_Handler, "get_frame", return_value=self.frame) as capture, \
                patch.object(self.upgrader, "_payment_confirm_location", return_value=self.expected) as verify:
            self.assertEqual(self.upgrader._find_builder_confirm(
                "Raged Barbarian", ("builder_elixir",)), self.expected)
        capture.assert_called_once_with(grayscale=False)
        verify.assert_called_once_with(self.frame, "Raged Barbarian", ("builder_elixir",))

    def test_failed_or_invalid_slot_observations_cannot_reuse_prior_availability(self):
        self.upgrader._observe_slot("home_builders", 2)
        self.assertEqual(self.upgrader.slot_observations["home_builders"], 2)
        with patch("time.time", return_value=0), self.assertRaises(Exception):
            self.upgrader.get_home_builders(timeout=0)
        self.assertIsNone(self.upgrader.slot_observations["home_builders"])

    def test_verified_zero_slots_and_busy_laboratory_are_preserved_as_known_values(self):
        with patch.object(Frame_Handler, "get_frame_section", return_value=np.zeros((40, 100), np.uint8)), \
                patch.object(self.upgrader, "_read_regular_slot_counter", return_value=0):
            self.assertEqual(self.upgrader.get_home_builders(timeout=1), 0)
            self.assertIs(self.upgrader.home_lab_available(timeout=1), False)
        self.assertEqual(self.upgrader.slot_observations["home_builders"], 0)
        self.assertIs(self.upgrader.slot_observations["home_lab"], False)

    def test_confirmed_builder_change_reports_upgrade_but_unchanged_builder_does_not(self):
        for final, expected_reports in ((0, 1), (1, 0)):
            with self.subTest(final=final), ExitStack() as stack:
                stack.enter_context(patch.object(upgrader, "in_builder_base", return_value=True))
                stack.enter_context(patch.object(upgrader, "MAX_UPGRADES_PER_CHECK", 1))
                stack.enter_context(patch.object(Input_Handler, "zoom"))
                stack.enter_context(patch.object(Input_Handler, "swipe_down"))
                stack.enter_context(patch("time.sleep"))
                stack.enter_context(patch.object(self.upgrader, "get_builder_builders", side_effect=[1, final]))
                stack.enter_context(patch.object(self.upgrader, "builder_upgrade", return_value="Clock Tower"))
                stack.enter_context(patch.object(upgrader, "send_notification"))
                report = stack.enter_context(patch.object(self.upgrader, "_report_confirmed_upgrade"))
                self.upgrader.run_builder_base(exclude_lab=True)
            self.assertEqual(report.call_count, expected_reports)
            if expected_reports:
                report.assert_called_once_with("clock tower", "Builder")


if __name__ == "__main__":
    unittest.main()
