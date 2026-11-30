from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from failure_guard import FailureGuard, guard_for_instance


class FailureGuardTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.path = self.root / "state" / "guard.json"
        self.guard = FailureGuard(self.path)

    def test_missing_state_is_idle_and_does_not_create_a_record(self):
        self.assertFalse(self.guard.blocked)
        self.assertEqual(self.guard.failures, 0)
        self.assertEqual(self.guard.reason, "")
        self.assertFalse(self.path.exists())

    def test_three_failures_survive_restarts_and_are_visible_to_existing_readers(self):
        reader = FailureGuard(self.path)
        self.assertFalse(self.guard.record_failure("Startup failed"))
        self.assertEqual(reader.failures, 1)
        self.assertEqual(reader.reason, "Startup failed")
        restarted = FailureGuard(self.path)
        self.assertFalse(restarted.record_failure("Village unverified"))
        self.assertTrue(self.guard.record_failure("Still unverified"))
        self.assertTrue(reader.blocked)
        self.assertEqual(reader.failures, 3)
        self.assertEqual(reader.reason, "Still unverified")
        self.assertTrue(FailureGuard(self.path).blocked)

    def test_success_resets_consecutive_failures_before_limit(self):
        self.guard.record_failure("First failure")
        self.guard.record_failure("Second failure")
        FailureGuard(self.path).record_success()
        self.assertFalse(self.guard.blocked)
        self.assertEqual(self.guard.failures, 0)
        self.assertEqual(self.guard.reason, "")
        self.assertFalse(self.guard.record_failure("A new sequence"))
        self.assertEqual(self.guard.failures, 1)

    def test_success_and_later_failures_cannot_release_or_replace_a_latched_stop(self):
        self.guard.require_review("Unexpected account notice")
        self.assertTrue(self.guard.blocked)
        self.assertEqual(self.guard.failures, 0)
        restarted = FailureGuard(self.path)
        restarted.record_success()
        self.assertTrue(restarted.record_failure("Later failure"))
        restarted.require_review("Another notice")
        self.assertTrue(self.guard.blocked)
        self.assertEqual(self.guard.reason, "Unexpected account notice")
        self.assertEqual(self.guard.failures, 0)

    def test_explicit_reset_releases_other_readers_and_is_idempotent(self):
        self.guard.require_review("Needs inspection")
        FailureGuard(self.path).reset()
        self.assertFalse(self.guard.blocked)
        self.assertEqual(self.guard.failures, 0)
        self.assertEqual(self.guard.reason, "")
        self.guard.reset()
        self.assertFalse(self.path.exists())

    def test_corrupt_state_stays_blocked_until_an_explicit_reset(self):
        self.path.parent.mkdir()
        for raw in ('{', 'null', '[]',
                    json.dumps({"version": 1, "failures": True, "blocked": False, "reason": "bad"}),
                    json.dumps({"version": 1, "failures": -1, "blocked": False, "reason": "bad"}),
                    json.dumps({"version": 1, "failures": 2, "blocked": "false", "reason": "bad"})):
            with self.subTest(raw=raw):
                self.path.write_text(raw, encoding="utf-8")
                self.assertTrue(FailureGuard(self.path).blocked)
                self.assertIn("manual reset", self.guard.reason)
                self.guard.record_success()
                self.assertTrue(self.guard.record_failure("Should not clear corruption"))
                self.guard.require_review("Should not replace corruption")
                self.assertEqual(self.path.read_text(encoding="utf-8"), raw)
                self.guard.reset()
                self.assertFalse(self.guard.blocked)

    def test_unreadable_state_is_blocked_without_leaking_the_os_error(self):
        with patch.object(Path, "read_text", side_effect=PermissionError("private path or details")):
            self.assertTrue(self.guard.blocked)
            self.assertIn("manual reset", self.guard.reason)
            self.assertNotIn("private path", self.guard.reason)

    def test_failed_atomic_replace_raises_and_preserves_the_previous_record(self):
        self.guard.record_failure("First failure")
        previous = self.path.read_bytes()
        with patch.object(Path, "replace", side_effect=PermissionError("Cannot save state")):
            with self.assertRaises(PermissionError):
                self.guard.record_failure("Second failure")
        self.assertEqual(self.path.read_bytes(), previous)
        self.assertEqual(FailureGuard(self.path).failures, 1)
        self.assertEqual(list(self.path.parent.glob("*.tmp")), [])

    def test_failure_counters_are_serialized_across_guard_objects(self):
        def record(index):
            return FailureGuard(self.path, limit=20).record_failure(f"Failure {index}")

        with ThreadPoolExecutor(max_workers=4) as workers:
            results = list(workers.map(record, range(8)))
        self.assertEqual(results, [False] * 8)
        self.assertEqual(FailureGuard(self.path, limit=20).failures, 8)

    def test_instance_paths_are_contained_and_instances_have_independent_state(self):
        with patch.dict(sys.modules, {"utils": SimpleNamespace(APP_DATA_DIR=self.root)}):
            ids = ("main", "second", "../outside", "..\\outside", "C:\\escape", "a/b", "a%2Fb")
            guards = [guard_for_instance(name) for name in ids]
        self.assertEqual(len({guard.path for guard in guards}), len(ids))
        for guard in guards:
            self.assertEqual(guard.path.parent, self.root)
        guards[0].require_review("Main requires review")
        for guard in guards[1:]:
            self.assertFalse(guard.blocked)
        self.assertTrue(guards[0].blocked)

    def test_invalid_limits_are_rejected_before_any_state_is_written(self):
        for limit in (0, -1, True, 1.5):
            with self.subTest(limit=limit), self.assertRaises(ValueError):
                FailureGuard(self.path, limit=limit)
        self.assertFalse(self.path.exists())


if __name__ == "__main__":
    unittest.main()
