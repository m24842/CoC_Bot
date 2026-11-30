"""Exercise manual-review stops with all game and process inputs mocked."""

from contextlib import ExitStack
from itertools import count
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import coc_bot
import emulator_recovery
import failure_guard
import gui
import launch
import recovery
import utils
from failure_guard import AutomationFailure, FailureGuard


class EndObservation(BaseException):
    pass


class WorkerSafetyTests(unittest.TestCase):
    def setUp(self):
        self.folder = TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.guard = FailureGuard(Path(self.folder.name) / "guard.json")

    def observe(self, *, startup=(False, "error"), rounds=1, failure=None, idle=False):
        bot = coc_bot.CoC_Bot()
        bot._last_pass_idle = idle
        bot._last_pass_task_settings = frozenset()
        waits = []
        profile = recovery.VillageProfile("", 5)

        def wait(seconds):
            waits.append(seconds)
            if len(waits) >= rounds:
                raise EndObservation

        with ExitStack() as stack:
            stack.enter_context(patch.object(coc_bot, "online", return_value=True))
            stack.enter_context(patch.object(coc_bot, "running", return_value=True))
            timer = stack.enter_context(patch.object(coc_bot, "advance_task_mode"))
            shorten = stack.enter_context(patch.object(coc_bot, "task_mode_delay", return_value=5))
            start = stack.enter_context(patch.object(coc_bot, "start_coc", return_value=startup))
            stop = stack.enter_context(patch.object(coc_bot, "stop_coc"))
            stack.enter_context(patch.object(recovery, "configured_villages", return_value=(profile,)))
            stack.enter_context(patch.object(recovery, "identify_village", return_value=profile))
            work = stack.enter_context(patch.object(bot, "_run_village_pass", return_value=True,
                                                   side_effect=failure))
            status = stack.enter_context(patch.object(bot, "_publish_status"))
            stack.enter_context(patch.object(bot, "_wait_for_next_cycle", side_effect=lambda delay, heartbeat, **kw: wait(delay)))
            with self.assertRaises(EndObservation):
                bot.run(guard=self.guard)
        return SimpleNamespace(waits=waits, start=start, stop=stop, work=work,
                               status=status, timer=timer, shorten=shorten)

    def test_three_failures_stop_retries_and_attack_timer_cannot_shorten_backoff(self):
        observed = self.observe(rounds=3)
        self.assertEqual(observed.start.call_count, 3)
        self.assertTrue(self.guard.blocked)
        self.assertEqual(self.guard.failures, 3)
        observed.shorten.assert_not_called()
        self.assertGreaterEqual(observed.waits[0], 60)
        self.assertEqual(observed.waits[1], 2 * observed.waits[0])
        self.assertEqual(observed.status.call_args.args, ("safety_stop",))
        resumed = self.observe()
        for no_action in (resumed.start, resumed.stop, resumed.work, resumed.timer, resumed.shorten):
            no_action.assert_not_called()

    def test_unknown_startup_screen_immediately_requires_explicit_review(self):
        observed = self.observe(startup=(False, "review_required"))
        self.assertTrue(self.guard.blocked)
        observed.work.assert_not_called()
        observed.stop.assert_not_called()
        observed.shorten.assert_not_called()
        self.assertEqual(observed.status.call_args.args, ("safety_stop",))

    def test_completed_round_resets_failures_and_keeps_normal_timer_scheduling(self):
        self.guard.record_failure("Earlier failure")
        observed = self.observe(startup=(True, "running"))
        self.assertFalse(self.guard.blocked)
        self.assertEqual(self.guard.failures, 0)
        observed.work.assert_called_once()
        observed.shorten.assert_called_once()
        self.assertEqual(observed.waits, [5])

    def test_raid_failure_is_counted_instead_of_a_successful_round(self):
        observed = self.observe(startup=(True, "running"), failure=AutomationFailure("Unverified raid"))
        self.assertEqual(self.guard.failures, 1)
        observed.shorten.assert_not_called()

    def test_pause_does_not_count_as_a_failure(self):
        self.observe(startup=(False, "paused"))
        self.assertEqual(self.guard.failures, 0)

    def test_completed_idle_round_uses_smart_wait_and_keeps_attack_plan_deadline(self):
        with patch.object(coc_bot.configs, "SMART_IDLE_CHECK_INTERVAL", 15, create=True):
            observed = self.observe(startup=(True, "running"), idle=True)
        observed.shorten.assert_called_once_with(900, idle=True)
        self.assertEqual(self.guard.failures, 0)

    def test_persistence_failure_exits_with_non_restartable_code(self):
        with patch.object(self.guard, "record_failure", side_effect=OSError("Read only")):
            with self.assertRaises(SystemExit) as stopped:
                self.observe()
        self.assertEqual(stopped.exception.code, 78)


class FakePipe:
    def __init__(self, commands=None, rounds=12):
        self.commands = commands or {}
        self.rounds = rounds
        self.tick = 0

    def poll(self, timeout):
        if timeout == 0:
            return False
        self.tick += 1
        return self.tick in self.commands or self.tick > self.rounds

    def recv(self):
        return self.commands.get(self.tick, -1)

    def close(self):
        pass


class SupervisorSafetyTests(unittest.TestCase):
    def setUp(self):
        self.folder = TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.guard = FailureGuard(Path(self.folder.name) / "guard.json")

    def observe(self, *, pipe=None, exitcode=1):
        import multiprocessing
        import requests

        pipe = pipe or FakePipe()
        processes = []

        def process(**kwargs):
            worker = Mock(pid=len(processes) + 100, exitcode=exitcode)
            worker.is_alive.return_value = False
            processes.append(worker)
            return worker

        with ExitStack() as stack:
            stack.enter_context(patch.object(gui, "init_gui", return_value=pipe))
            stack.enter_context(patch.object(gui, "get_gui", return_value=Mock(server_port=1234)))
            stack.enter_context(patch.object(launch, "DISABLE_DEVICE_SLEEP", False))
            stack.enter_context(patch.object(launch, "INSTANCE_IDS", ["main"]))
            stack.enter_context(patch.object(coc_bot.configs, "AUTO_RECOVER_BLUESTACKS", False, create=True))
            stack.enter_context(patch.object(failure_guard, "guard_for_instance", return_value=self.guard))
            stack.enter_context(patch.object(multiprocessing, "Process", side_effect=process))
            stack.enter_context(patch.object(multiprocessing, "Value",
                                             side_effect=lambda kind, value, **kw: SimpleNamespace(value=value)))
            stack.enter_context(patch.object(requests, "get", return_value=Mock(
                ok=True, json=Mock(return_value={"running": True}))))
            post = stack.enter_context(patch.object(requests, "post"))
            stack.enter_context(patch("time.monotonic", side_effect=count(1000, 1000)))
            launch.gui_launch(SimpleNamespace(id="main", gui_port=None))
        return processes, post

    def test_latched_stop_survives_launcher_restart_without_spawning_worker(self):
        self.guard.require_review("Unknown screen")
        processes, post = self.observe()
        self.assertEqual(processes, [])
        self.assertTrue(self.guard.blocked)
        self.assertTrue(any(call.kwargs.get("json") == {"status": "safety_stop"} for call in post.call_args_list))
        self.assertEqual(post.call_args.kwargs["json"]["pause_reason"], "Unknown screen")

    def test_repeated_worker_crashes_are_bounded_across_restarts(self):
        processes, _ = self.observe()
        self.assertEqual(len(processes), 3)
        self.assertTrue(self.guard.blocked)
        self.assertEqual(self.guard.failures, 3)
        self.assertEqual(self.observe()[0], [])

    def test_safety_persistence_exit_code_is_not_automatically_restarted(self):
        processes, post = self.observe(exitcode=78)
        self.assertEqual(len(processes), 1)
        self.assertTrue(any(call.kwargs.get("json") == {"status": "safety_stop"} for call in post.call_args_list))
        self.assertIn("safety state", post.call_args.kwargs["json"]["pause_reason"])

    def test_explicit_stop_then_start_can_reset_review_latch(self):
        self.guard.require_review("Reviewed by user")
        commands = {2: {"action": "stop", "id": "main"},
                    3: {"action": "start", "id": "main"}, 5: -1}
        processes, _ = self.observe(pipe=FakePipe(commands))
        self.assertEqual(len(processes), 1)
        self.assertFalse(self.guard.blocked)
        self.assertEqual(self.guard.failures, 0)


class DirectLaunchSafetyTests(unittest.TestCase):
    def test_latched_stop_prevents_emulator_initialization_in_command_line_mode(self):
        import log

        with TemporaryDirectory() as folder:
            guard = FailureGuard(Path(folder) / "guard.json")
            guard.require_review("The startup screen needs inspection")
            with patch.object(utils, "parse_args"), \
                    patch.object(utils, "init_instance") as initialize, \
                    patch.object(log, "enable_logging"), \
                    patch.object(failure_guard, "guard_for_instance", return_value=guard), \
                    patch.object(coc_bot, "CoC_Bot") as bot:
                args = SimpleNamespace(id="main", debug=False, gui=False, gui_port=None)
                with self.assertRaises(SystemExit) as stopped:
                    launch.launch_proc(args)
        self.assertEqual(stopped.exception.code, 78)
        initialize.assert_not_called()
        bot.assert_not_called()


class EmulatorRecoverySafetyTests(unittest.TestCase):
    def test_recovery_budget_can_prevent_launch_and_termination(self):
        for running_player in (None, Mock()):
            with self.subTest(player_present=running_player is not None):
                emulator = object.__new__(emulator_recovery.BlueStacksRecovery)
                emulator.player = Path("HD-Player.exe")
                emulator.instance = "Pie64"
                emulator.next_launch = 0
                emulator.unready_since = 0
                with patch.object(emulator, "_player_process", return_value=running_player), \
                        patch.object(emulator, "_port_open", return_value=False), \
                        patch.object(emulator_recovery, "monotonic", return_value=200), \
                        patch.object(emulator_recovery.subprocess, "Popen") as spawn:
                    budget = Mock(return_value=False)
                    self.assertFalse(emulator.ready(lambda: True, before_recovery=budget))
                budget.assert_called_once()
                spawn.assert_not_called()
                if running_player is not None:
                    running_player.terminate.assert_not_called()


if __name__ == "__main__":
    unittest.main()
