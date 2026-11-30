from contextlib import ExitStack
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from adbutils.errors import AdbError
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import utils


class AndroidStartupOverlayTests(unittest.TestCase):
    def startup(self, collapse_error=None, *, keep_open=False, warm_verified=True,
                home=True, warm_hud=True):
        events = []
        frame = np.zeros((1080, 1920, 3), dtype=np.uint8)

        def shell(command):
            events.append(("shell", command))
            if command == "cmd statusbar collapse" and collapse_error is not None:
                raise collapse_error
            return ""

        def capture(**kwargs):
            events.append(("frame",))
            return frame

        checks = iter([warm_verified, True] if keep_open else [True])

        def verify(*args, **kwargs):
            events.append(("verify",))
            return next(checks)

        device = SimpleNamespace(shell=Mock(side_effect=shell))
        with ExitStack() as stack:
            stack.enter_context(patch.object(utils, "ADB_Manager", SimpleNamespace(adbutils_device=device)))
            stack.enter_context(patch.object(utils.Emulator_Manager, "wake"))
            stack.enter_context(patch.object(utils, "running", return_value=True))
            stack.enter_context(patch.object(utils.configs, "KEEP_GAME_OPEN_ON_IDLE", keep_open, create=True))
            stack.enter_context(patch.dict(utils.TEMP_CACHE))
            stack.enter_context(patch.object(utils, "to_system_home",
                                             side_effect=lambda: events.append(("system_home",))))
            stack.enter_context(patch.object(utils, "render_text", return_value=frame[:1, :1]))
            stack.enter_context(patch.object(utils.Input_Handler, "click_exit",
                                             side_effect=lambda **kwargs: events.append(("corner",))))
            stack.enter_context(patch.object(utils.Frame_Handler, "get_frame", side_effect=capture))
            stack.enter_context(patch.object(utils, "in_home_base", **(
                {"side_effect": [False, home]} if not warm_hud else {"return_value": home})))
            stack.enter_context(patch.object(utils, "in_builder_base", return_value=not home))
            stack.enter_context(patch.object(utils, "_daily_reward_overlay", return_value=False))
            stack.enter_context(patch("recovery.verify_village", side_effect=verify))
            for name in ("dismiss_league_placement", "dismiss_treasure_hunt_chest",
                         "dismiss_delivered_temporary_reward"):
                stack.enter_context(patch(f"game_popups.{name}", return_value=False))
            warning = stack.enter_context(patch.object(utils.logger, "warning"))
            self.assertEqual(utils.start_coc(detailed=True), (True, "running"))
            location = utils.TEMP_CACHE["location"]
        return events, warning, location

    def test_collapses_panel_after_corner_taps_before_first_frame(self):
        events, warning, _ = self.startup()
        self.assertEqual(events, [
            ("system_home",),
            ("shell", "am start -S -W -n com.supercell.clashofclans/com.supercell.titan.GameApp"),
            ("corner",), ("shell", "cmd statusbar collapse"), ("frame",), ("verify",),
        ])
        warning.assert_not_called()

    def test_adb_failure_warns_and_still_verifies_village(self):
        for error in (AdbError("shell unavailable"), OSError("transport unavailable")):
            with self.subTest(error=type(error).__name__):
                events, warning, _ = self.startup(error)
                self.assertEqual(events[-3:], [("shell", "cmd statusbar collapse"), ("frame",), ("verify",)])
                warning.assert_called_once()
                self.assertIn("notification panel", warning.call_args.args[0])

    def test_verified_warm_home_or_builder_skips_game_reset(self):
        for home in (True, False):
            with self.subTest(home=home):
                events, warning, location = self.startup(keep_open=True, home=home)
                self.assertEqual(events, [("shell", "cmd statusbar collapse"),
                                          ("frame",), ("verify",)])
                self.assertEqual(location, "home_base" if home else "builder_base")
                warning.assert_not_called()

    def test_unverified_warm_village_uses_normal_startup(self):
        events, _, _ = self.startup(keep_open=True, warm_verified=False)
        self.assertEqual(events[:4], [("shell", "cmd statusbar collapse"),
                                     ("frame",), ("verify",), ("system_home",)])
        self.assertIn(("shell", "am start -S -W -n com.supercell.clashofclans/com.supercell.titan.GameApp"), events)
        self.assertEqual(events[-2:], [("frame",), ("verify",)])

    def test_missing_warm_hud_uses_normal_startup(self):
        events, _, _ = self.startup(keep_open=True, warm_hud=False)
        self.assertEqual(events[:3], [("shell", "cmd statusbar collapse"),
                                     ("frame",), ("system_home",)])
        self.assertEqual(events[-2:], [("frame",), ("verify",)])

    def test_unexpected_errors_are_not_silently_swallowed(self):
        device = SimpleNamespace(shell=Mock(side_effect=RuntimeError("unexpected")))
        with patch.object(utils, "ADB_Manager", SimpleNamespace(adbutils_device=device)):
            with self.assertRaisesRegex(RuntimeError, "unexpected"):
                utils._collapse_android_statusbar()


if __name__ == "__main__":
    unittest.main()
