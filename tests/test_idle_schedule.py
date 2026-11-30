from contextlib import ExitStack
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import coc_bot
from idle_schedule import idle_interval_seconds, pass_is_idle, round_delay
import task_mode


SLOTS = {"home_builders": 0, "builder_builders": 0, "home_lab": False,
         "builder_lab": False, "pet_house": False}
FULL = {"Home": {"gold": True, "elixir": True, "dark_elixir": True},
        "Builder": {"gold": True, "elixir": True}}


class IdleScheduleTests(unittest.TestCase):
    def test_verified_full_stores_and_busy_slots_allow_longer_checks(self):
        self.assertTrue(pass_is_idle(SLOTS, set(), FULL))
        self.assertEqual(round_delay(6, [True, True], 2, SimpleNamespace()), (900, True))

    def test_available_builder_or_research_keeps_normal_checks(self):
        for key in SLOTS:
            slots = dict(SLOTS, **{key: 1 if "builders" in key else True})
            with self.subTest(key=key):
                self.assertFalse(pass_is_idle(slots, set(), FULL))

    def test_unknown_or_partial_resources_and_slots_never_extend_idle(self):
        for key in SLOTS:
            with self.subTest(slot=key):
                self.assertFalse(pass_is_idle(dict(SLOTS, **{key: None}), set(), FULL))
        for village in FULL:
            for readings in (None, {}, {key: False for key in FULL[village]},
                             {key: 1 for key in FULL[village]}):
                with self.subTest(village=village, readings=readings):
                    self.assertFalse(pass_is_idle(SLOTS, set(), dict(FULL, **{village: readings})))

    def test_disabled_tasks_do_not_require_unneeded_reads(self):
        excluded = {"home_base", "home_lab", "pet_house", "builder_base", "builder_lab",
                    "home_attacks", "builder_attacks"}
        self.assertTrue(pass_is_idle({}, excluded, {}))
        self.assertTrue(pass_is_idle(dict(SLOTS, home_builders=1), set(), FULL, home_reserved=1))

    def test_every_configured_account_must_have_a_known_idle_pass(self):
        for observations in ([], [True], [True, False], [True, None], [True, True, True]):
            self.assertEqual(round_delay(6, observations, 2, SimpleNamespace()), (6, False))

    def test_setting_is_bounded_and_invalid_values_disable_it(self):
        self.assertEqual(idle_interval_seconds(SimpleNamespace(SMART_IDLE_CHECK_INTERVAL=99999)), 3600)
        for value in (0, -1, True, "15", None, float("nan"), float("inf")):
            with self.subTest(value=value):
                self.assertEqual(idle_interval_seconds(SimpleNamespace(SMART_IDLE_CHECK_INTERVAL=value)), 0)
        self.assertEqual(round_delay(1800, [True], 1, SimpleNamespace()), (1800, False))

    def test_changed_settings_between_accounts_invalidate_idle_evidence(self):
        before = frozenset({"home_base", "home_lab"})
        after = frozenset()
        self.assertEqual(round_delay(6, [True, True], 2, SimpleNamespace(), settings=[before, after]), (6, False))
        self.assertEqual(round_delay(6, [True, True], 2, SimpleNamespace(), settings=[before, None]), (6, False))
        self.assertEqual(round_delay(6, [True, True], 2, SimpleNamespace(), settings=[before, before]), (900, True))

    def test_task_changes_wake_an_idle_worker_without_waiting_for_the_full_interval(self):
        now = {"value": 0}
        heartbeat = Mock()
        def wait(seconds):
            now["value"] += seconds
        with patch("time.monotonic", side_effect=lambda: now["value"]), \
                patch("time.sleep", side_effect=wait), \
                patch.object(coc_bot, "running", return_value=True), \
                patch.object(coc_bot.Task_Handler, "get_exclusions", return_value=[]), \
                patch.object(coc_bot.Task_Handler, "excluded", return_value=False):
            coc_bot.CoC_Bot._wait_for_next_cycle(900, heartbeat, task_settings=frozenset({"home_base"}))
        self.assertLessEqual(now["value"], 10)

    def test_idle_plan_sleep_wakes_at_the_restore_deadline_without_five_second_polling(self):
        with TemporaryDirectory() as folder:
            plan = Path(folder) / "plan.json"
            plan.write_text(json.dumps({"status": "waiting", "deadline": 160}), encoding="utf-8")
            with patch.object(task_mode.time, "time", return_value=100):
                self.assertEqual(task_mode.next_delay(900, plan, idle=True), 60)
                self.assertEqual(task_mode.next_delay(900, plan), 5)

    def test_long_wait_keeps_watchdog_alive_and_honors_stop(self):
        now = {"value": 0}
        waits = []

        def wait(seconds):
            waits.append(seconds)
            now["value"] += seconds

        heartbeat = Mock()
        with patch("time.monotonic", side_effect=lambda: now["value"]), \
                patch("time.sleep", side_effect=wait), \
                patch.object(coc_bot, "running", return_value=True):
            coc_bot.CoC_Bot._wait_for_next_cycle(45, heartbeat)
        self.assertEqual(sum(waits), 45)
        self.assertLessEqual(max(waits), 10)
        self.assertGreaterEqual(heartbeat.call_count, 4)
        now["value"] = 0
        waits.clear()
        with patch("time.monotonic", side_effect=lambda: now["value"]), \
                patch("time.sleep", side_effect=wait), \
                patch.object(coc_bot, "running", return_value=False):
            coc_bot.CoC_Bot._wait_for_next_cycle(900, heartbeat)
        self.assertLessEqual(sum(waits), 10)


if __name__ == "__main__":
    unittest.main()
