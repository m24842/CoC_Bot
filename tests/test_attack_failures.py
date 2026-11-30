from contextlib import ExitStack, contextmanager
from pathlib import Path
import sys
import unittest
from unittest.mock import patch


PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / "src"))

import attacker
from failure_guard import AutomationFailure


class AttackFailureTests(unittest.TestCase):
    def setUp(self):
        self.raid = attacker.Attacker()

    @contextmanager
    def isolated_raid(self, *, search=True, complete=True):
        with ExitStack() as stack:
            for name in ("in_home_base", "in_builder_base"):
                stack.enter_context(patch.object(attacker, name, return_value=True))
            for name in ("start_normal_attack", "start_builder_attack"):
                stack.enter_context(patch.object(self.raid, name, return_value=search))
            for name in ("complete_normal_attack", "complete_builder_attack"):
                stack.enter_context(patch.object(self.raid, name, return_value=complete))
            stack.enter_context(patch.object(self.raid, "_builder_attack_snapshot"))
            stack.enter_context(patch.object(attacker.Frame_Handler, "screenshot"))
            stack.enter_context(patch.object(attacker, "runtime_snapshot"))
            stack.enter_context(patch.object(attacker, "runtime_credit_record"))
            stack.enter_context(patch("home_loot.runtime_snapshot", return_value={"verified": False}))
            stack.enter_context(patch("home_loot.runtime_credit_record"))
            stack.enter_context(patch.object(attacker, "logger"))
            release = stack.enter_context(patch.object(self.raid, "_release_home_pointers"))
            startup = stack.enter_context(patch.object(attacker, "start_coc"))
            exit_click = stack.enter_context(patch.object(attacker.Input_Handler, "click_exit"))
            yield startup, exit_click, release

    def test_wrong_village_surfaces_failure_without_search_or_cleanup_clicks(self):
        for method, location, search in (("run_home_base", "in_home_base", "start_normal_attack"),
                                         ("run_builder_base", "in_builder_base", "start_builder_attack")):
            with self.subTest(method=method), self.isolated_raid() as (startup, exit_click, release):
                with patch.object(attacker, location, return_value=False), \
                        patch("time.time", side_effect=[0, 0, 11, 11]):
                    with self.assertRaisesRegex(AutomationFailure, "village was not verified"):
                        getattr(self.raid, method)()
                getattr(self.raid, search).assert_not_called()
                startup.assert_not_called()
                exit_click.assert_not_called()
                if method == "run_home_base":
                    release.assert_called_once_with()

    def test_failed_search_surfaces_failure_without_restart_or_cleanup_clicks(self):
        for method in ("run_home_base", "run_builder_base"):
            with self.subTest(method=method), self.isolated_raid(search=False) as (startup, exit_click, release):
                with self.assertRaisesRegex(AutomationFailure, "search/scouting was not verified"):
                    getattr(self.raid, method)()
                startup.assert_not_called()
                exit_click.assert_not_called()
                if method == "run_home_base":
                    release.assert_called_once_with()

    def test_unverified_completion_surfaces_failure_without_extra_input(self):
        for method in ("run_home_base", "run_builder_base"):
            with self.subTest(method=method), self.isolated_raid(complete=False) as (startup, exit_click, release):
                with self.assertRaises(AutomationFailure):
                    getattr(self.raid, method)()
                startup.assert_not_called()
                exit_click.assert_not_called()
                if method == "run_home_base":
                    release.assert_called_once_with()

    def test_unexpected_search_errors_reach_the_failure_guard_with_the_cause(self):
        for method, search in (("run_home_base", "start_normal_attack"),
                               ("run_builder_base", "start_builder_attack")):
            with self.subTest(method=method), self.isolated_raid() as (startup, exit_click, release):
                failure = RuntimeError("capture unavailable")
                with patch.object(self.raid, search, side_effect=failure):
                    with self.assertRaises(AutomationFailure) as raised:
                        getattr(self.raid, method)()
                self.assertIs(raised.exception.__cause__, failure)
                startup.assert_not_called()
                exit_click.assert_not_called()
                if method == "run_home_base":
                    release.assert_called_once_with()

    def test_successful_completion_preserves_legacy_none_return_helpers(self):
        for method in ("run_home_base", "run_builder_base"):
            with self.subTest(method=method), self.isolated_raid(complete=None) as (startup, exit_click, release):
                self.assertTrue(getattr(self.raid, method)())
                startup.assert_not_called()
                exit_click.assert_called_once_with(.99, .99, 4, .1)

    def test_builder_recovery_requires_a_verified_village(self):
        for recovered in (False, True):
            with self.subTest(recovered=recovered), ExitStack() as stack:
                for method in ("_builder_attack_snapshot", "deploy_troops"):
                    stack.enter_context(patch.object(self.raid, method))
                for method in ("zoom", "swipe_up"):
                    stack.enter_context(patch.object(attacker.Input_Handler, method))
                stack.enter_context(patch.object(attacker, "runtime_snapshot"))
                credit = stack.enter_context(patch.object(attacker, "runtime_credit_record"))
                startup = stack.enter_context(patch.object(attacker, "start_coc", return_value=recovered))
                stack.enter_context(patch.object(attacker, "logger"))
                if recovered:
                    self.assertTrue(self.raid.complete_builder_attack())
                    credit.assert_called_once()
                else:
                    with self.assertRaisesRegex(AutomationFailure, "did not verify the village"):
                        self.raid.complete_builder_attack()
                    credit.assert_not_called()
                startup.assert_called_once_with()

    def test_home_credits_are_recorded_only_after_a_verified_raid_completion(self):
        for completed in (True, False):
            with self.subTest(completed=completed), self.isolated_raid(complete=completed):
                before, after = {"label": "before"}, {"label": "after"}
                with patch("home_loot.runtime_snapshot", side_effect=[before, after]) as observe, \
                        patch("home_loot.runtime_credit_record") as credit:
                    if completed:
                        self.assertTrue(self.raid.run_home_base())
                        credit.assert_called_once_with(before, after)
                        self.assertEqual(observe.call_count, 2)
                    else:
                        with self.assertRaises(AutomationFailure):
                            self.raid.run_home_base()
                        self.assertEqual(observe.call_count, 1)
                        credit.assert_not_called()


if __name__ == "__main__":
    unittest.main()
