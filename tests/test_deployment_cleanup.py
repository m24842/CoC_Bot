"""Touch cleanup regressions without emulator, game assets, or OCR imports."""

import importlib.util
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch

import numpy as np


ATTACKER_SOURCE = Path(__file__).resolve().parents[1] / "src" / "attacker.py"


def load_attacker():
    utilities = ModuleType("utils")
    utilities.Input_Handler = SimpleNamespace(down=Mock(), up=Mock(), click=Mock())
    utilities.Frame_Handler = SimpleNamespace(get_frame_section=Mock(return_value=np.zeros((2, 2, 3))))
    utilities.Asset_Manager = SimpleNamespace(attacker_assets={}, misc_assets={})
    utilities.logger = Mock()
    utilities.require_exit = lambda *args, **kwargs: lambda method: method
    config = ModuleType("configs")
    config.TROOP_DEPLOY_TIME = 1
    spec = importlib.util.spec_from_file_location("deployment_cleanup_attacker", ATTACKER_SOURCE)
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, {"utils": utilities, "configs": config}):
        spec.loader.exec_module(module)
    return module


class DeploymentCleanupTests(unittest.TestCase):
    def setUp(self):
        self.module = load_attacker()
        self.inputs = self.module.Input_Handler
        self.frames = self.module.Frame_Handler
        self.raid = self.module.Attacker()
        clock = patch("time.monotonic", return_value=0)
        clock.start()
        self.addCleanup(clock.stop)

    def deploy(self):
        self.raid.deploy_troops([.3], card_types=["troop"])

    def test_slot_selection_failure_releases_the_additional_pointer(self):
        error = RuntimeError("Slot selection failed")
        self.inputs.click.side_effect = error
        with self.assertRaises(RuntimeError) as raised:
            self.deploy()
        self.assertIs(raised.exception, error)
        self.inputs.up.assert_called_once_with(pointer=1)
        self.inputs.click.assert_called_once_with(.3, .9)

    def test_frame_failure_releases_both_pointers_without_another_click(self):
        error = OSError("Frame transport unavailable")
        self.frames.get_frame_section.side_effect = error
        with self.assertRaises(OSError) as raised:
            self.deploy()
        self.assertIs(raised.exception, error)
        self.assertEqual(self.inputs.up.call_args_list, [call(pointer=0), call(pointer=1)])
        self.inputs.click.assert_called_once_with(.3, .9)

    def test_failed_down_still_attempts_release_in_case_the_send_was_partial(self):
        for pointer in (0, 1):
            with self.subTest(pointer=pointer):
                self.inputs.up.reset_mock()
                error = OSError("Touch send failed")

                def down(x, y, *, pointer, fail=pointer):
                    if pointer == fail:
                        raise error

                self.inputs.down.side_effect = down
                with self.assertRaises(OSError) as raised:
                    self.deploy()
                self.assertIs(raised.exception, error)
                expected = [call(pointer=0), call(pointer=1)] if pointer == 0 else [call(pointer=1)]
                self.assertEqual(self.inputs.up.call_args_list, expected)

    def test_cancellation_releases_both_pointers_and_is_not_swallowed(self):
        for error in (KeyboardInterrupt(), SystemExit(2)):
            with self.subTest(error=type(error).__name__):
                self.inputs.up.reset_mock()
                self.frames.get_frame_section.side_effect = error
                with self.assertRaises(type(error)) as raised:
                    self.deploy()
                self.assertIs(raised.exception, error)
                self.assertEqual(self.inputs.up.call_args_list, [call(pointer=0), call(pointer=1)])

    def test_cleanup_errors_do_not_mask_the_original_failure(self):
        error = OSError("Original frame failure")
        self.frames.get_frame_section.side_effect = error
        self.inputs.up.side_effect = ConnectionError("Touch connection also lost")
        with self.assertRaises(OSError) as raised:
            self.deploy()
        self.assertIs(raised.exception, error)
        self.assertEqual(self.inputs.up.call_args_list, [call(pointer=0), call(pointer=1)])
        self.assertEqual(self.module.logger.exception.call_count, 2)

    def test_new_cancellation_during_cleanup_propagates_and_releases_the_other_pointer(self):
        self.frames.get_frame_section.side_effect = OSError("Original frame failure")
        for cancellation in (KeyboardInterrupt(), SystemExit(2)):
            with self.subTest(cancellation=type(cancellation).__name__):
                self.inputs.up.reset_mock()

                def up(*, pointer):
                    if pointer == 0:
                        raise cancellation

                self.inputs.up.side_effect = up
                with self.assertRaises(type(cancellation)) as raised:
                    self.deploy()
                self.assertIs(raised.exception, cancellation)
                self.assertEqual(self.inputs.up.call_args_list, [call(pointer=0), call(pointer=1)])

    def test_cleanup_failure_on_an_otherwise_successful_deployment_is_reported(self):
        for pointer in (0, 1):
            with self.subTest(pointer=pointer):
                self.inputs.up.reset_mock()
                self.inputs.click.reset_mock()
                error = ConnectionError("Release failed")

                def up(*, pointer, fail=pointer):
                    if pointer == fail:
                        raise error

                self.inputs.up.side_effect = up
                with self.assertRaises(ConnectionError) as raised:
                    self.deploy()
                self.assertIs(raised.exception, error)
                self.assertEqual(self.inputs.up.call_args_list, [call(pointer=0), call(pointer=1)])
                self.inputs.click.assert_called_once_with(.3, .9)

    def test_success_preserves_the_original_input_order(self):
        sequence = Mock()
        for name in ("down", "up", "click"):
            sequence.attach_mock(getattr(self.inputs, name), name)
        self.deploy()
        self.assertEqual(sequence.mock_calls, [
            call.down(.5, .8, pointer=1), call.click(.3, .9),
            call.down(.5, .8, pointer=0), call.up(pointer=0),
            call.up(pointer=1), call.click(.01, .9),
        ])

    def test_an_unrelated_caller_exception_does_not_hide_a_new_cleanup_failure(self):
        error = ConnectionError("Release failed during a retry")
        self.inputs.up.side_effect = error
        try:
            raise ValueError("Earlier unrelated error")
        except ValueError:
            with self.assertRaises(ConnectionError) as raised:
                self.deploy()
        self.assertIs(raised.exception, error)
        self.assertEqual(self.inputs.up.call_args_list, [call(pointer=0), call(pointer=1)])


if __name__ == "__main__":
    unittest.main()
