"""Supported loading/connection states get bounded recovery, never generic input."""

from contextlib import ExitStack
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch
import xml.etree.ElementTree as ET

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import connection_recovery as recovery
import utils


def native_dialog(*, message=recovery.CONNECTION_MESSAGE, package=recovery.GAME_PACKAGE):
    root = ET.Element("hierarchy", rotation="0")
    for text, resource, cls, bounds, clickable in (
        (recovery.CONNECTION_TITLE, "alertTitle", "TextView", "[580,450][1340,492]", "false"),
        (message, "message", "TextView", "[580,510][1340,570]", "false"),
        (recovery.CONNECTION_BUTTON, "button1", "Button", "[580,592][730,642]", "true"),
    ):
        ET.SubElement(root, "node", {
            "text": text, "resource-id": "android:id/" + resource,
            "class": "android.widget." + cls, "package": package,
            "enabled": "true", "clickable": clickable, "bounds": bounds,
        })
    return root


def xml(root):
    return ET.tostring(root, encoding="unicode")


def loading_frame():
    frame = cv2.imread(str(ROOT / "tests" / "fixtures" / "startup-recovery" / "loading-screen.png"))
    if frame is None:
        raise AssertionError("Missing rendered loading-screen fixture")
    return cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)


class NativeConnectionRecognitionTests(unittest.TestCase):
    def test_exact_active_game_dialog_returns_only_its_enabled_retry_button(self):
        self.assertEqual(recovery.connection_retry_position(xml(native_dialog())),
                         (655 / 1920, 617 / 1080))

    def test_account_maintenance_update_and_modified_connection_messages_are_not_retried(self):
        for message in (
            "Another device is connecting to this village.",
            "Your account has been banned.",
            "Maintenance is in progress. Please try again later.",
            "A new update is available. Please update the game.",
            "You have lost connection with the server.",
        ):
            with self.subTest(message=message):
                self.assertIsNone(recovery.connection_retry_position(xml(native_dialog(message=message))))

    def test_other_packages_extra_notices_duplicates_and_missing_anchors_are_rejected(self):
        other = native_dialog(package="com.android.settings")
        extra = native_dialog()
        ET.SubElement(extra, "node", text="Account warning")
        duplicate = native_dialog()
        duplicate.append(ET.fromstring(ET.tostring(duplicate[2])))
        missing = native_dialog()
        missing.remove(missing[0])
        for root in (other, extra, duplicate, missing):
            with self.subTest(hierarchy=xml(root)):
                self.assertIsNone(recovery.connection_retry_position(xml(root)))

    def test_disabled_hidden_misplaced_or_unverified_button_is_rejected(self):
        for attribute, value in (
            ("enabled", "false"), ("clickable", "false"), ("visible-to-user", "false"),
            ("resource-id", "android:id/button2"), ("class", "android.widget.TextView"),
            ("bounds", "[0,0][100,100]"), ("bounds", "[580,592][590,602]"),
            ("bounds", "[580,592][580,642]"), ("bounds", "bad bounds"),
        ):
            with self.subTest(attribute=attribute, value=value):
                root = native_dialog()
                root[2].set(attribute, value)
                self.assertIsNone(recovery.connection_retry_position(xml(root)))

    def test_invalid_hierarchy_and_wrong_resolution_are_rejected(self):
        for raw in (None, "<broken", "x" * 262145):
            self.assertIsNone(recovery.connection_retry_position(raw))
        self.assertIsNone(recovery.connection_retry_position(xml(native_dialog()), width=1280, height=720))

    def test_read_is_bounded_to_active_window_and_failure_never_returns_a_button(self):
        device = Mock()
        device.jsonrpc_call.return_value = xml(native_dialog())
        self.assertIsNotNone(recovery.read_connection_retry_position(device))
        device.jsonrpc_call.assert_called_once_with("dumpWindowHierarchy", [False, 50, True], timeout=3)
        device.jsonrpc_call.side_effect = OSError("unreachable")
        self.assertIsNone(recovery.read_connection_retry_position(device))
        self.assertIsNone(recovery.read_connection_retry_position(None))


class LoadingRecognitionTests(unittest.TestCase):
    def test_real_rendered_logo_and_loading_label_are_both_required(self):
        original = loading_frame()
        self.assertTrue(recovery.loading_screen_visible(original))
        for region in ((1245, 112, 1610, 220), (878, 897, 1046, 935)):
            with self.subTest(region=region):
                frame = original.copy()
                x1, y1, x2, y2 = region
                frame[y1:y2, x1:x2] = 0
                self.assertFalse(recovery.loading_screen_visible(frame))

    def test_dimmed_displaced_and_invalid_frames_cannot_extend_loading_wait(self):
        original = loading_frame()
        for frame in ((original * .65).astype(np.uint8), np.roll(original, 25, axis=0),
                      original.astype(float), original[:720, :1280], original[:, :, 0], None):
            with self.subTest(shape=getattr(frame, "shape", None)):
                self.assertFalse(recovery.loading_screen_visible(frame))
        self.assertFalse(recovery.loading_screen_visible(original, {}))


class StartupRecoveryBudgetTests(unittest.TestCase):
    def test_loading_grace_is_finite_and_not_available_to_an_unknown_dialog(self):
        budget = recovery.StartupRecoveryBudget(0, 10, loading_grace=5)
        budget.observe("loading")
        self.assertEqual(budget.deadline, 15)
        budget.observe("unknown")
        self.assertEqual(budget.deadline, 10)
        self.assertEqual(budget.failure_status, "review_required")

    def test_retry_count_spacing_and_absolute_deadline_cannot_be_extended_forever(self):
        budget = recovery.StartupRecoveryBudget(0, 10, loading_grace=5)
        self.assertFalse(budget.retry_due(2.9))
        self.assertTrue(budget.retry_due(3))
        budget.record_retry(3)
        self.assertFalse(budget.retry_due(10.9))
        self.assertTrue(budget.retry_due(11))
        budget.record_retry(11)
        self.assertEqual(budget.normal_deadline, 15)
        self.assertFalse(budget.retry_due(14))
        with self.assertRaises(ValueError):
            budget.record_retry(14)
        budget.observe("connection")
        self.assertEqual(budget.failure_status, "connection_error")


class StartupRecoveryIntegrationTests(unittest.TestCase):
    def startup(self, mode, *, timeout=1, grace=2, stop_at=None, notice_changes=False):
        now = {"value": 0.0}
        unknown = np.zeros((1080, 1920, 3), dtype=np.uint8)
        home = unknown.copy()
        home[0, 0] = 255
        loading = loading_frame()
        clicks = []

        def frame(**kwargs):
            if mode == "slow_loading":
                return loading if now["value"] < 2 else home
            if mode == "connection_then_home":
                return home if clicks else unknown
            return loading if mode == "stuck_loading" else unknown

        native = Mock()
        def current_hierarchy(*args, **kwargs):
            if mode in {"slow_loading", "stuck_loading"}:
                return "<hierarchy/>"
            account_notice = mode == "account_notice" or (notice_changes and now["value"] >= 3)
            return xml(native_dialog(message="Your account has been suspended." if account_notice
                                     else recovery.CONNECTION_MESSAGE))

        native.jsonrpc_call.side_effect = current_hierarchy
        device = SimpleNamespace(shell=Mock(return_value=""), _uiautomator_device=native)
        real_budget = recovery.StartupRecoveryBudget
        with ExitStack() as stack:
            stack.enter_context(patch.object(utils, "ADB_Manager", SimpleNamespace(
                adbutils_device=device, _uiautomator_device=native)))
            stack.enter_context(patch.object(utils.Emulator_Manager, "wake"))
            stack.enter_context(patch.object(utils.configs, "KEEP_GAME_OPEN_ON_IDLE", False, create=True))
            stack.enter_context(patch.object(utils, "running", side_effect=lambda: stop_at is None or now["value"] < stop_at))
            system_home = stack.enter_context(patch.object(utils, "to_system_home"))
            stack.enter_context(patch.object(utils, "TEMP_CACHE", {}))
            stack.enter_context(patch.object(utils.Frame_Handler, "get_frame", side_effect=frame))
            stack.enter_context(patch.object(utils.Frame_Handler, "screenshot"))
            stack.enter_context(patch.object(utils, "in_home_base", side_effect=lambda f: bool(np.all(f[0, 0] == 255))))
            stack.enter_context(patch.object(utils, "in_builder_base", return_value=False))
            stack.enter_context(patch("recovery.verify_village", return_value=True))
            stack.enter_context(patch.object(utils, "_daily_reward_overlay", return_value=False))
            for name in ("dismiss_league_placement", "dismiss_treasure_hunt_chest", "dismiss_delivered_temporary_reward"):
                stack.enter_context(patch("game_popups." + name, return_value=False))
            stack.enter_context(patch.object(recovery, "StartupRecoveryBudget",
                                             side_effect=lambda started, t: real_budget(started, t, loading_grace=grace)))
            click = stack.enter_context(patch.object(utils.Input_Handler, "click",
                                                     side_effect=lambda *xy: clicks.append((now["value"], xy))))
            corner = stack.enter_context(patch.object(utils.Input_Handler, "click_exit"))
            stop = stack.enter_context(patch.object(utils, "stop_coc"))
            stack.enter_context(patch("time.monotonic", side_effect=lambda: now["value"]))
            stack.enter_context(patch("time.sleep", side_effect=lambda seconds: now.__setitem__("value", now["value"] + seconds)))
            result = utils.start_coc(timeout=timeout, detailed=True)
        corner.assert_not_called()
        stop.assert_not_called()
        existing_connection = mode in {"connection_then_home", "stuck_connection"}
        launches = [args.args[0] for args in device.shell.call_args_list if "am start" in args.args[0]]
        if existing_connection:
            self.assertEqual(launches, [])
            system_home.assert_not_called()
        else:
            self.assertEqual(launches, ["am start -S -W -n com.supercell.clashofclans/com.supercell.titan.GameApp"])
            system_home.assert_called_once()
        return result, now["value"], clicks, native

    def test_known_loading_can_finish_after_normal_timeout_without_another_launch_or_input(self):
        result, elapsed, clicks, native = self.startup("slow_loading", timeout=1, grace=3)
        self.assertEqual(result, (True, "running"))
        self.assertEqual(elapsed, 2)
        self.assertEqual(clicks, [])
        # One read-only preflight finds no native dialog; loading polling needs
        # no additional hierarchy RPCs and performs one ordinary launch.
        self.assertEqual(native.jsonrpc_call.call_count, 1)

    def test_persistent_loading_stops_at_hard_deadline_as_a_connection_failure(self):
        result, elapsed, clicks, _ = self.startup("stuck_loading")
        self.assertEqual(result, (False, "connection_error"))
        self.assertEqual(elapsed, 3)
        self.assertEqual(clicks, [])

    def test_exact_connection_retry_uses_observed_button_then_verifies_village(self):
        result, elapsed, clicks, _ = self.startup("connection_then_home", timeout=4)
        self.assertEqual(result, (True, "running"))
        self.assertEqual(clicks, [(3, (655 / 1920, 617 / 1080))])
        self.assertEqual(elapsed, 3)

    def test_persistent_connection_dialog_gets_only_two_spaced_retries(self):
        result, elapsed, clicks, _ = self.startup("stuck_connection", timeout=10)
        self.assertEqual(result, (False, "connection_error"))
        self.assertEqual([when for when, _ in clicks], [3, 11])
        self.assertEqual(elapsed, 12)

    def test_account_notice_never_receives_a_retry_and_requires_review(self):
        result, _, clicks, _ = self.startup("account_notice")
        self.assertEqual(result, (False, "review_required"))
        self.assertEqual(clicks, [])

    def test_user_stop_prevents_a_due_connection_retry(self):
        result, _, clicks, _ = self.startup("stuck_connection", timeout=10, stop_at=3)
        self.assertEqual(result, (False, "paused"))
        self.assertEqual(clicks, [])

    def test_preflight_coordinates_are_revalidated_after_backoff(self):
        result, _, clicks, _ = self.startup("stuck_connection", timeout=4, notice_changes=True)
        self.assertEqual(result, (False, "review_required"))
        self.assertEqual(clicks, [])


if __name__ == "__main__":
    unittest.main()
