from pathlib import Path
import sys
import unittest
from contextlib import ExitStack
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import coc_bot
import recovery
import account_checkpoint
from failure_guard import FailureGuard


PRIMARY = recovery.VillageProfile("PrimaryVillage", 6)
SECONDARY = recovery.VillageProfile("SecondVillage", 5)


class AfterSweep(BaseException):
    """Stop the worker at its first idle or retry delay."""


class AccountRotationTest(unittest.TestCase):
    def run_sweep(self, current, *, profiles=(PRIMARY, SECONDARY), running=None, switch_error=None, pending=None, keep_game_open=False):
        events = []

        def switch_village(source, destination, *, heartbeat, before_select):
            events.append(("switch", source, destination))
            before_select()
            if switch_error is not None:
                raise switch_error
            heartbeat()

        def village_pass(heartbeat):
            heartbeat()
            # Verify the context used by in-raid restarts and the builder counter.
            recovery.verify_village()
            events.append(("builders", recovery.active_home_builders()))
            return True

        def verified_name(frame, expected_names, dimmed):
            name, = expected_names
            events.append(("pass", name))
            return name

        switch_module = SimpleNamespace(switch_village=switch_village)
        bot = coc_bot.CoC_Bot()
        with ExitStack() as stack:
            checkpoint_file = Path(stack.enter_context(TemporaryDirectory())) / "switch.json"
            if pending is not None:
                for _ in range(pending.attempts):
                    account_checkpoint.record_switch_attempt(checkpoint_file, pending.source, pending.destination)
            stack.enter_context(patch.object(account_checkpoint, "checkpoint_path", return_value=checkpoint_file))
            stack.enter_context(patch.object(recovery, "configured_villages", return_value=profiles))
            stack.enter_context(patch.object(recovery, "identify_village", return_value=current))
            stack.enter_context(patch.object(recovery, "_verified_village_name", side_effect=verified_name))
            stack.enter_context(patch.object(coc_bot, "online", return_value=True))
            stack.enter_context(patch.object(coc_bot.configs, "KEEP_GAME_OPEN_ON_IDLE", keep_game_open, create=True))
            stack.enter_context(patch.object(coc_bot, "advance_task_mode"))
            stack.enter_context(patch.object(coc_bot, "task_mode_delay", side_effect=lambda delay: delay))
            stack.enter_context(patch.object(coc_bot, "running", **(running or {"return_value": True})))
            startup = stack.enter_context(patch.object(coc_bot, "start_coc", return_value=(True, "running")))
            stack.enter_context(patch.object(coc_bot, "stop_coc", side_effect=lambda **kwargs: events.append(("stop",))))
            status = stack.enter_context(patch.object(bot, "_publish_status"))
            stack.enter_context(patch.object(bot, "_run_village_pass", side_effect=village_pass))
            stack.enter_context(patch.dict(sys.modules, {"account_switch": switch_module}))
            sleep = stack.enter_context(patch("time.sleep", side_effect=AfterSweep))
            with self.assertRaises(AfterSweep):
                bot.run(guard=FailureGuard(checkpoint_file.with_name("guard.json")))
            startup.assert_called_once_with(detailed=True, startup_profiles=profiles)
            sleep.assert_called_once()
            completed_checkpoint = account_checkpoint.load_switch_checkpoint(checkpoint_file)
        return events, status.call_args.args[0], completed_checkpoint

    def test_runs_both_profiles_then_waits(self):
        events, status, pending = self.run_sweep(PRIMARY)
        self.assertEqual(events, [
            ("pass", "PrimaryVillage"), ("builders", 6), ("switch", "PrimaryVillage", "SecondVillage"),
            ("pass", "SecondVillage"), ("builders", 5), ("stop",),
        ])
        self.assertIsInstance(status, float)
        self.assertIsNone(pending)

    def test_starts_with_primary_even_when_secondary_was_open(self):
        events, _, _ = self.run_sweep(SECONDARY)
        self.assertEqual(events[:2], [("switch", "SecondVillage", "PrimaryVillage"), ("pass", "PrimaryVillage")])
        self.assertEqual(events[-3:], [("pass", "SecondVillage"), ("builders", 5), ("stop",)])

    def test_unrecognized_account_prevents_tasks_and_switch(self):
        events, status, _ = self.run_sweep(None)
        self.assertEqual(events, [])
        self.assertEqual(status, "account_check")

    def test_stop_prevents_starting_the_switch(self):
        events, status, pending = self.run_sweep(PRIMARY, running={"side_effect": [True, True, False]})
        self.assertEqual(events, [("pass", "PrimaryVillage"), ("builders", 6)])
        self.assertEqual(status, "paused")
        self.assertIsNone(pending)

    def test_failed_switch_leaves_unknown_account_untouched(self):
        events, status, pending = self.run_sweep(PRIMARY, switch_error=RuntimeError("Could not verify destination"))
        self.assertEqual(events, [("pass", "PrimaryVillage"), ("builders", 6), ("switch", "PrimaryVillage", "SecondVillage")])
        self.assertEqual(status, "error")
        self.assertEqual(pending, account_checkpoint.PendingSwitch("PrimaryVillage", "SecondVillage", 1))

    def test_single_account_still_waits_after_its_own_pass(self):
        events, status, _ = self.run_sweep(PRIMARY, profiles=(PRIMARY,))
        self.assertEqual(events, [("pass", "PrimaryVillage"), ("builders", 6), ("stop",)])
        self.assertIsInstance(status, float)

    def test_visible_mode_keeps_verified_village_open_between_passes(self):
        events, status, pending = self.run_sweep(SECONDARY, profiles=(SECONDARY,), keep_game_open=True)
        self.assertEqual(events, [("pass", "SecondVillage"), ("builders", 5)])
        self.assertIsInstance(status, float)
        self.assertIsNone(pending)

    def test_resume_already_selected_secondary_without_switching_back(self):
        checkpoint = account_checkpoint.PendingSwitch("PrimaryVillage", "SecondVillage", 1)
        events, status, pending = self.run_sweep(SECONDARY, pending=checkpoint)
        self.assertEqual(events, [("pass", "SecondVillage"), ("builders", 5), ("stop",)])
        self.assertIsInstance(status, float)
        self.assertIsNone(pending)

    def test_resume_selected_primary_then_finish_normal_sweep(self):
        checkpoint = account_checkpoint.PendingSwitch("SecondVillage", "PrimaryVillage", 1)
        events, status, pending = self.run_sweep(PRIMARY, pending=checkpoint)
        self.assertEqual(events, [
            ("pass", "PrimaryVillage"), ("builders", 6), ("switch", "PrimaryVillage", "SecondVillage"),
            ("pass", "SecondVillage"), ("builders", 5), ("stop",),
        ])
        self.assertIsInstance(status, float)
        self.assertIsNone(pending)

    def test_retry_same_pending_click_when_still_on_source(self):
        checkpoint = account_checkpoint.PendingSwitch("PrimaryVillage", "SecondVillage", 1)
        events, status, pending = self.run_sweep(PRIMARY, pending=checkpoint, switch_error=RuntimeError("Disconnected"))
        self.assertEqual(events, [("switch", "PrimaryVillage", "SecondVillage")])
        self.assertEqual(status, "error")
        self.assertEqual(pending, account_checkpoint.PendingSwitch("PrimaryVillage", "SecondVillage", 2))

    def test_retry_limit_prevents_account_actions_when_still_on_source(self):
        checkpoint = account_checkpoint.PendingSwitch("PrimaryVillage", "SecondVillage", account_checkpoint.MAX_SWITCH_ATTEMPTS)
        events, status, pending = self.run_sweep(PRIMARY, pending=checkpoint)
        self.assertEqual(events, [])
        self.assertEqual(status, "account_check")
        self.assertEqual(pending, checkpoint)
