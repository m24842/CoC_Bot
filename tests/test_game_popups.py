from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import cv2
import numpy as np


PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / "src"))

from game_popups import (
    _hero_hall_requirement_visible,
    builder_edit_mode_visible,
    cancel_builder_edit_mode,
    dismiss_blocked_hero_panel,
    dismiss_cosmetics_shop,
    dismiss_delivered_temporary_reward,
    dismiss_league_placement,
    dismiss_recovered_builder_editor_notice,
    home_victory_claim_position,
    league_placement_visible,
    utils,
)


FIXTURE = PROJECT / "tests" / "fixtures" / "20261115-072911-league-placement.png"
BUILDER_EDIT_FIXTURES = tuple(
    PROJECT / "tests" / "fixtures" / name for name in (
        "20261115-074434-builder-edit-stage2.png",
        "20261115-074437-builder-edit-stage1.png",
    )
)
BLOCKED_HERO_FIXTURES = tuple(
    PROJECT / "tests" / "fixtures" / name for name in (
        "20261115-075107-locked-dragon-duke.png",
        "20261115-075214-hero-hall-required.png",
    )
)
COSMETICS_FIXTURE = PROJECT / "tests" / "fixtures" / "20261115-080024-cosmetics-shop.png"
RECOVERED_EDITOR_FIXTURE = PROJECT / "tests" / "fixtures" / "20261115-080117-builder-editor-recovered.png"
REWARD_DAY5_FIXTURE = PROJECT / "tests" / "fixtures" / "daily-reward-day5.png"
REWARD_DAY6_FIXTURE = PROJECT / "tests" / "fixtures" / "daily-reward-day6.png"
REWARD_DAY7_FIXTURE = PROJECT / "tests" / "fixtures" / "daily-reward-day7.png"
HOME_VICTORY_CLAIM_FIXTURE = PROJECT / "tests" / "fixtures" / "20261117-115116-home-victory-claim.png"


class HomeVictoryClaimTest(unittest.TestCase):
    def test_claim_requires_victory_banner_and_enabled_button(self):
        frame = cv2.cvtColor(cv2.imread(str(HOME_VICTORY_CLAIM_FIXTURE)), cv2.COLOR_BGR2RGB)
        x, y = home_victory_claim_position(frame)
        self.assertAlmostEqual(x, 0.50, delta=0.02)
        self.assertAlmostEqual(y, 0.86, delta=0.02)

        without_banner = frame.copy()
        without_banner[263:367, 768:1152] = 0
        self.assertIsNone(home_victory_claim_position(without_banner))

        gray_button = frame.copy()
        region = gray_button[853:1004, 748:1172]
        region[:] = cv2.cvtColor(region, cv2.COLOR_RGB2GRAY)[..., None]
        self.assertIsNone(home_victory_claim_position(gray_button))
TEMPORARY_REWARD_FIXTURE = PROJECT / "tests" / "fixtures" / "20261117-after-day6.png"


class DailyRewardClaimTest(unittest.TestCase):
    def test_recognizes_day7_despite_background_gradient(self):
        frame = cv2.cvtColor(cv2.imread(str(REWARD_DAY7_FIXTURE)), cv2.COLOR_BGR2RGB)
        with patch.object(utils.OCR_Handler, "local_ocr", return_value=["Clafm"]):
            x, y = utils._daily_reward_claim(frame)
        self.assertAlmostEqual(x, 0.706, delta=0.003)
        self.assertAlmostEqual(y, 0.717, delta=0.003)

    def test_recognizes_narrower_day5_button_after_ocr_misread(self):
        frame = cv2.cvtColor(cv2.imread(str(REWARD_DAY5_FIXTURE)), cv2.COLOR_BGR2RGB)
        with patch.object(utils.OCR_Handler, "local_ocr", return_value=["Clafm"]):
            x, y = utils._daily_reward_claim(frame)
        self.assertAlmostEqual(x, 0.363, delta=0.003)
        self.assertAlmostEqual(y, 0.716, delta=0.003)

    def test_recognizes_day6_when_other_edge_is_narrower(self):
        frame = cv2.cvtColor(cv2.imread(str(REWARD_DAY6_FIXTURE)), cv2.COLOR_BGR2RGB)
        with patch.object(utils.OCR_Handler, "local_ocr", return_value=["Clafm"]):
            x, y = utils._daily_reward_claim(frame)
        self.assertAlmostEqual(x, 0.516, delta=0.003)
        self.assertAlmostEqual(y, 0.716, delta=0.003)

    def test_visual_fallback_rejects_added_icons_and_multiple_buttons(self):
        reference = utils.Asset_Manager.misc_assets["daily_reward_claim_day4"]
        button = cv2.resize(reference, (234, 82), interpolation=cv2.INTER_NEAREST)
        frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
        frame[732:814, 579:813] = button
        with patch.object(utils.OCR_Handler, "local_ocr", return_value=["Clafm"]):
            self.assertIsNotNone(utils._daily_reward_claim(frame))
            marked = frame.copy()
            cv2.circle(marked, (771, 773), 6, (255, 205, 17), -1)
            self.assertIsNone(utils._daily_reward_claim(marked))
            frame[732:814, 284:518] = button
            self.assertIsNone(utils._daily_reward_claim(frame))


def league_panel(*, message=True, close=True):
    frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
    regions = [("overview", 196, 91)]
    if message:
        regions.append(("message", 596, 272))
    if close:
        regions.append(("close", 1817, 72))
    for name, x, y in regions:
        crop = utils.Asset_Manager.misc_assets[f"league_placement_{name}"]
        height, width = crop.shape[:2]
        frame[y:y + height, x:x + width] = crop
    return frame


class LeaguePlacementTest(unittest.TestCase):
    def test_ordinary_league_overview_does_not_click(self):
        with patch.object(utils.Input_Handler, "click") as click:
            self.assertFalse(dismiss_league_placement(league_panel(message=False)))
        click.assert_not_called()

    def test_placement_message_and_x_without_overview_do_not_click(self):
        frame = league_panel()
        frame[91:137, 196:532] = 0
        with patch.object(utils.Input_Handler, "click") as click:
            self.assertFalse(dismiss_league_placement(frame))
        click.assert_not_called()

    def test_missing_red_x_prevents_any_click(self):
        frame = league_panel(close=False)
        with patch.object(utils.Input_Handler, "click") as click:
            with self.assertRaisesRegex(RuntimeError, "without its red close button"):
                dismiss_league_placement(frame)
        click.assert_not_called()

    def test_grey_x_is_rejected(self):
        frame = league_panel()
        button = frame[72:148, 1817:1894]
        button[:] = cv2.cvtColor(button, cv2.COLOR_RGB2GRAY)[..., None]
        with patch.object(utils.Input_Handler, "click") as click:
            with self.assertRaisesRegex(RuntimeError, "without its red close button"):
                dismiss_league_placement(frame)
        click.assert_not_called()

    def test_changing_placement_message_is_not_a_close(self):
        with patch.object(utils.Input_Handler, "click") as click, \
                patch.object(utils.Frame_Handler, "get_frame", return_value=league_panel(message=False)), \
                patch("game_popups.time.sleep"):
            with self.assertRaisesRegex(RuntimeError, "did not close"):
                dismiss_league_placement(league_panel())
        click.assert_called_once()

    def test_close_clicks_once_and_requires_consecutive_clear_frames(self):
        frame = league_panel()
        clear = np.zeros_like(frame)
        with patch.object(utils.Input_Handler, "click") as click, \
                patch.object(utils.Frame_Handler, "get_frame", side_effect=[clear, frame, clear, clear]) as capture, \
                patch("game_popups.time.sleep"):
            self.assertTrue(dismiss_league_placement(frame))
        click.assert_called_once()
        self.assertEqual(capture.call_count, 4)

    def test_recognizes_and_closes_genuine_placement_frame(self):
        frame = cv2.cvtColor(cv2.imread(str(FIXTURE)), cv2.COLOR_BGR2RGB)
        self.assertTrue(league_placement_visible(frame))
        with patch.object(utils.Input_Handler, "click") as click, \
                patch.object(utils.Frame_Handler, "get_frame", return_value=np.zeros_like(frame)) as capture, \
                patch("game_popups.time.sleep"):
            self.assertTrue(dismiss_league_placement(frame))
        click.assert_called_once()
        x, y = click.call_args.args
        self.assertAlmostEqual(x, 0.966, delta=0.003)
        self.assertAlmostEqual(y, 0.102, delta=0.004)
        self.assertEqual(capture.call_count, 2)


def builder_editor(*, title=True, cancel=True):
    frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
    if title:
        frame[11:69, 12:640] = utils.Asset_Manager.misc_assets["builder_edit_mode_title"]
    if cancel:
        frame[720:803, 1578:1900] = utils.Asset_Manager.misc_assets["builder_edit_mode_cancel"]
    return frame


class BuilderEditModeTest(unittest.TestCase):
    def test_cancel_without_builder_editor_title_does_not_click(self):
        with patch.object(utils.Input_Handler, "click") as click:
            self.assertFalse(cancel_builder_edit_mode(builder_editor(title=False)))
        click.assert_not_called()

    def test_editor_without_verified_red_cancel_does_not_click(self):
        for frame in (builder_editor(cancel=False), builder_editor() // 2):
            with self.subTest(frame_mean=frame.mean()), patch.object(utils.Input_Handler, "click") as click:
                self.assertTrue(builder_edit_mode_visible(frame))
                with self.assertRaisesRegex(RuntimeError, "without its red Cancel button"):
                    cancel_builder_edit_mode(frame)
                click.assert_not_called()

    def test_editor_dimmed_after_cancel_is_not_verified_closed(self):
        frame = builder_editor()
        with patch.object(utils.Input_Handler, "click") as click, \
                patch.object(utils.Frame_Handler, "get_frame", return_value=frame // 2) as capture, \
                patch("game_popups.time.sleep"):
            with self.assertRaisesRegex(RuntimeError, "did not close"):
                cancel_builder_edit_mode(frame)
        click.assert_called_once()
        self.assertEqual(capture.call_count, 5)

    def test_cancel_clicks_once_and_checks_consecutive_clear_frames(self):
        frame = builder_editor()
        clear = np.zeros_like(frame)
        with patch.object(utils.Input_Handler, "click") as click, \
                patch.object(utils.Frame_Handler, "get_frame", side_effect=[clear, frame, clear, clear]) as capture, \
                patch("game_popups.time.sleep"):
            self.assertTrue(cancel_builder_edit_mode(frame))
        click.assert_called_once()
        self.assertEqual(capture.call_count, 4)

    def test_real_builder_edit_modes_find_the_correct_cancel(self):
        for fixture in BUILDER_EDIT_FIXTURES:
            with self.subTest(fixture=fixture.name):
                frame = cv2.cvtColor(cv2.imread(str(fixture)), cv2.COLOR_BGR2RGB)
                self.assertTrue(builder_edit_mode_visible(frame))
                with patch.object(utils.Input_Handler, "click") as click, \
                        patch.object(utils.Frame_Handler, "get_frame", return_value=np.zeros_like(frame)), \
                        patch("game_popups.time.sleep"):
                    self.assertTrue(cancel_builder_edit_mode(frame))
                click.assert_called_once()
                x, y = click.call_args.args
                self.assertAlmostEqual(x, 0.906, delta=0.004)
                self.assertAlmostEqual(y, 0.705, delta=0.004)


def hero_panel(*, blocker=None, close=True):
    frame = np.zeros((1080, 1920, 3), dtype=np.uint8)
    assets = utils.Asset_Manager.misc_assets
    if blocker == "locked":
        frame[45:106, 670:1250] = assets["locked_dragon_duke_title"]
    elif blocker == "requirement":
        frame[794:826, 915:1238] = assets["hero_hall_requirement_note"]
    if close:
        frame[42:129, 1652:1744] = assets["locked_dragon_duke_close"]
    return frame


class BlockedHeroPanelTest(unittest.TestCase):
    def test_generic_hero_panel_close_is_ignored(self):
        with patch.object(utils.Input_Handler, "click") as click:
            self.assertFalse(dismiss_blocked_hero_panel(hero_panel()))
        click.assert_not_called()

    def test_hero_hall_note_must_be_red(self):
        frame = hero_panel(blocker="requirement")
        note = frame[794:826, 915:1238]
        note[:] = cv2.cvtColor(note, cv2.COLOR_RGB2GRAY)[..., None]
        with patch.object(utils.Input_Handler, "click") as click:
            self.assertFalse(dismiss_blocked_hero_panel(frame))
        click.assert_not_called()

    def test_dragon_duke_without_locked_suffix_is_ignored(self):
        frame = hero_panel(blocker="locked")
        frame[45:106, 1020:1250] = 0
        with patch.object(utils.Input_Handler, "click") as click:
            self.assertFalse(dismiss_blocked_hero_panel(frame))
        click.assert_not_called()

    def test_main_dialog_without_its_close_does_not_click_background_x(self):
        frame = hero_panel(blocker="locked", close=False)
        frame[5:92, 1815:1907] = utils.Asset_Manager.misc_assets["locked_dragon_duke_close"]
        with patch.object(utils.Input_Handler, "click") as click:
            with self.assertRaisesRegex(RuntimeError, "without its red close button"):
                dismiss_blocked_hero_panel(frame)
        click.assert_not_called()

    def test_still_visible_foreground_close_prevents_success(self):
        with patch.object(utils.Input_Handler, "click") as click, \
                patch.object(utils.Frame_Handler, "get_frame", return_value=hero_panel()) as capture, \
                patch("game_popups.time.sleep"):
            with self.assertRaisesRegex(RuntimeError, "did not close"):
                dismiss_blocked_hero_panel(hero_panel(blocker="requirement"))
        click.assert_called_once()
        self.assertEqual(capture.call_count, 5)

    def test_actual_hero_panels_choose_only_the_foreground_close(self):
        for fixture in BLOCKED_HERO_FIXTURES:
            with self.subTest(fixture=fixture.name):
                frame = cv2.cvtColor(cv2.imread(str(fixture)), cv2.COLOR_BGR2RGB)
                self.assertEqual(_hero_hall_requirement_visible(frame), "hero-hall-required" in fixture.name)
                with patch.object(utils.Input_Handler, "click") as click, \
                        patch.object(utils.Frame_Handler, "get_frame", return_value=np.zeros_like(frame)) as capture, \
                        patch("game_popups.time.sleep"):
                    self.assertTrue(dismiss_blocked_hero_panel(frame))
                click.assert_called_once()
                x, y = click.call_args.args
                self.assertAlmostEqual(x, 0.884, delta=0.004)
                self.assertAlmostEqual(y, 0.078, delta=0.004)
                self.assertEqual(capture.call_count, 2)


class ObservedPopupTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.shop = cv2.cvtColor(cv2.imread(str(COSMETICS_FIXTURE)), cv2.COLOR_BGR2RGB)
        cls.notice = cv2.cvtColor(cv2.imread(str(RECOVERED_EDITOR_FIXTURE)), cv2.COLOR_BGR2RGB)
        cls.editor = cv2.cvtColor(cv2.imread(str(BUILDER_EDIT_FIXTURES[1])), cv2.COLOR_BGR2RGB)

    def test_observed_popups_click_only_the_verified_dismissal(self):
        for dismiss, frame, position in (
            (dismiss_cosmetics_shop, self.shop, (0.961, 0.077)),
            (dismiss_recovered_builder_editor_notice, self.notice, (0.501, 0.643)),
        ):
            with self.subTest(handler=dismiss.__name__), \
                    patch.object(utils.Input_Handler, "click") as click, \
                    patch.object(utils.Frame_Handler, "get_frame", return_value=self.editor) as capture, \
                    patch("game_popups.time.sleep"):
                self.assertTrue(dismiss(frame))
                click.assert_called_once()
                x, y = click.call_args.args
                self.assertAlmostEqual(x, position[0], delta=0.003)
                self.assertAlmostEqual(y, position[1], delta=0.003)
                self.assertEqual(capture.call_count, 2)

    def test_incomplete_popup_identity_cannot_trigger_a_click(self):
        for dismiss, original, (left, top, right, bottom) in (
            (dismiss_cosmetics_shop, self.shop, (773, 208, 1147, 280)),
            (dismiss_recovered_builder_editor_notice, self.notice, (0, 0, 656, 78)),
            (dismiss_recovered_builder_editor_notice, self.notice, (598, 450, 1320, 535)),
        ):
            frame = original.copy()
            frame[top:bottom, left:right] = 0
            with self.subTest(handler=dismiss.__name__, erased=(left, top)), \
                    patch.object(utils.Input_Handler, "click") as click:
                self.assertFalse(dismiss(frame))
                click.assert_not_called()

    def test_disabled_buttons_cannot_trigger_a_click(self):
        for dismiss, original, (left, top, right, bottom) in (
            (dismiss_cosmetics_shop, self.shop, (1794, 33, 1896, 132)),
            (dismiss_recovered_builder_editor_notice, self.notice, (772, 607, 1150, 781)),
        ):
            frame = original.copy()
            button = frame[top:bottom, left:right]
            button[:] = cv2.cvtColor(button, cv2.COLOR_RGB2GRAY)[..., None]
            with self.subTest(handler=dismiss.__name__), patch.object(utils.Input_Handler, "click") as click:
                with self.assertRaisesRegex(RuntimeError, "without its"):
                    dismiss(frame)
                click.assert_not_called()

    def test_a_persistent_notice_does_not_click_again(self):
        with patch.object(utils.Input_Handler, "click") as click, \
                patch.object(utils.Frame_Handler, "get_frame", return_value=self.notice) as capture, \
                patch("game_popups.time.sleep"):
            with self.assertRaisesRegex(RuntimeError, "did not close"):
                dismiss_recovered_builder_editor_notice(self.notice)
        click.assert_called_once()
        self.assertEqual(capture.call_count, 5)


class TemporaryRewardDeliveryTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.delivery = cv2.cvtColor(cv2.imread(str(TEMPORARY_REWARD_FIXTURE)), cv2.COLOR_BGR2RGB)

    def test_clicks_green_continue_and_waits_for_two_clear_frames(self):
        with patch.object(utils.Input_Handler, "click") as click, \
                patch.object(utils.Frame_Handler, "get_frame", return_value=np.zeros_like(self.delivery)) as capture, \
                patch("game_popups.time.sleep"):
            self.assertTrue(dismiss_delivered_temporary_reward(self.delivery))
        click.assert_called_once()
        x, y = click.call_args.args
        self.assertAlmostEqual(x, 0.491, delta=0.003)
        self.assertAlmostEqual(y, 0.856, delta=0.003)
        self.assertEqual(capture.call_count, 2)

    def test_requires_specific_delivery_message_even_when_continue_is_present(self):
        without_message = self.delivery.copy()
        without_message[786:861, 539:1351] = 0
        with patch.object(utils.Input_Handler, "click") as click:
            self.assertFalse(dismiss_delivered_temporary_reward(without_message))
        click.assert_not_called()

    def test_rejects_gray_continue_and_leaves_skip_untouched(self):
        disabled = self.delivery.copy()
        button = disabled[867:978, 780:1107]
        button[:] = cv2.cvtColor(button, cv2.COLOR_RGB2GRAY)[..., None]
        with patch.object(utils.Input_Handler, "click") as click:
            with self.assertRaisesRegex(RuntimeError, "without its green Continue"):
                dismiss_delivered_temporary_reward(disabled)
        click.assert_not_called()

    def test_persistent_delivery_never_clicks_again(self):
        with patch.object(utils.Input_Handler, "click") as click, \
                patch.object(utils.Frame_Handler, "get_frame", return_value=self.delivery) as capture, \
                patch("game_popups.time.sleep"):
            with self.assertRaisesRegex(RuntimeError, "did not close"):
                dismiss_delivered_temporary_reward(self.delivery)
        click.assert_called_once()
        self.assertEqual(capture.call_count, 5)
