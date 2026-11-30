"""Activity remains local, account-specific, and explicit about unknown loot."""

from pathlib import Path
import runpy
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

import activity_status
from gui_server import gui_server as server


def loot(event_id="first", *, gold=100, elixir=20, village="Builder"):
    return {"verified": True, "kind": "builder_attack_credit", "event_id": event_id,
            "gold": gold, "elixir": elixir, "village": village}


class ActivityAPITests(unittest.TestCase):
    def setUp(self):
        instance = server.Instance("main")
        self.instances = patch.object(server, "instances", {"main": instance})
        self.instances.start()
        self.addCleanup(self.instances.stop)
        self.client = server.app.test_client()
        self.path = "/instances/main/activity"

    def update(self, **data):
        response = self.client.post(self.path, json=data)
        self.assertEqual(response.status_code, 200, response.get_data(as_text=True))
        return response.get_json()

    def test_initial_state_is_unknown_and_legacy_status_response_is_unchanged(self):
        value = self.client.get(self.path).get_json()
        self.assertIsNone(value["account"])
        self.assertIsNone(value["last_upgrade"])
        self.assertEqual(value["loot"]["status"], "unverified")
        self.assertTrue(all(amount is None for totals in value["loot"]["totals"].values() for amount in totals.values()))
        self.assertEqual(value["accounts"], {})
        self.assertIsNone(value["updated_at"])
        old = self.client.post("/instances/main/status", json={"status": "now"})
        self.assertEqual(old.get_json(), {"status": "now"})
        self.assertEqual(self.client.get("/instances/main/status").get_json(), {"status": "now"})

    def test_partial_updates_merge_and_pause_can_be_explicitly_cleared(self):
        self.update(account="First village", task="Checking upgrades", pause_reason="Storage full")
        value = self.update(task="Checking builders", pause_reason=None)
        self.assertEqual(value["account"], "First village")
        self.assertEqual(value["task"], "Checking builders")
        self.assertIsNone(value["pause_reason"])
        self.assertIsInstance(value["updated_at"], float)

    def test_account_switches_never_attribute_old_events_to_the_new_account(self):
        self.update(account="First village", task="Upgrading", pause_reason="Earlier pause")
        self.update(account="First village",
                    upgrade={"name": "Archer Queen", "village": "Home", "verified": True},
                    loot=loot())
        second = self.update(account="Second village")
        self.assertIsNone(second["task"])
        self.assertIsNone(second["pause_reason"])
        self.assertIsNone(second["last_upgrade"])
        self.assertIsNone(second["loot"]["totals"]["Builder"]["gold"])
        stale = self.client.post(self.path, json={"account": "First village", "loot": loot("late")})
        self.assertEqual(stale.status_code, 409)
        self.assertEqual(self.client.get(self.path).get_json(), second)
        self.update(account="Second village", loot=loot("second", gold=30, elixir=5))
        first = self.update(account="First village")
        self.assertEqual(first["last_upgrade"]["name"], "Archer Queen")
        self.assertEqual(first["loot"]["totals"]["Builder"]["gold"], 100)
        self.assertEqual(first["accounts"]["Second village"]["loot"]["totals"]["Builder"]["gold"], 30)

    def test_verified_loot_is_idempotent_and_unverified_does_not_become_zero(self):
        self.update(account="First village")
        first = self.update(account="First village", loot=loot())
        repeated = self.update(account="First village", loot=loot())
        self.assertEqual(first["loot"], repeated["loot"])
        self.assertEqual(repeated["loot"]["verified_events"], 1)
        unknown = self.update(account="First village", loot={"verified": False, "kind": "cart_collection_credit", "village": "Builder"})
        self.assertEqual(unknown["loot"]["status"], "unverified")
        self.assertIsNone(unknown["loot"]["last_credit"])
        self.assertEqual(unknown["loot"]["totals"]["Builder"]["gold"], 100)
        self.assertIsNone(unknown["loot"]["totals"]["Home"]["dark_elixir"])
        zero = self.update(account="First village", loot=loot("measured-zero", gold=0, elixir=0))
        self.assertEqual(zero["loot"]["last_credit"]["gold"], 0)
        self.assertEqual(zero["loot"]["totals"]["Builder"]["gold"], 100)

    def test_home_and_builder_resource_gains_are_never_combined(self):
        self.update(account="First village")
        self.update(account="First village", loot=loot("same-id", gold=100))
        value = self.update(account="First village", loot=loot("same-id", gold=50, village="Home"))
        self.assertEqual(value["loot"]["totals"]["Builder"]["gold"], 100)
        self.assertEqual(value["loot"]["totals"]["Home"]["gold"], 50)
        self.assertEqual(value["loot"]["verified_events"], 2)

    def test_invalid_or_unverified_events_never_partially_mutate_activity(self):
        self.update(account="First village", task="Checking")
        before = self.client.get(self.path).get_json()
        payloads = [None, [], {}, {"unknown": "field"}, {"task": "x" * 161},
                    {"account": ""}, {"account": "First village", "upgrade": {
                        "name": "Wall", "village": "Home", "verified": False}},
                    {"account": "First village", "upgrade": {
                        "name": "Wall", "village": [], "verified": True}},
                    {"account": "First village", "loot": {"verified": True, "kind": "attack", "village": "Builder", "gold": 3}},
                    {"account": "Second village", "loot": {"verified": False, "kind": "attack", "village": "Builder", "gold": 0}},
                    {"account": "First village", "loot": loot(gold=True)},
                    {"account": "First village", "loot": loot(gold=-1)},
                    {"account": "First village", "loot": loot(gold=float("nan"))},
                    {"account": "First village", "loot": loot(gold="100")},
                    {"account": "First village", "loot": {**loot(), "dark_elixir": 3}},
                    {"loot": loot()}]
        for payload in payloads:
            with self.subTest(payload=payload):
                response = self.client.post(self.path, json=payload)
                self.assertEqual(response.status_code, 400)
                self.assertEqual(self.client.get(self.path).get_json(), before)

    def test_unknown_instances_and_non_json_posts_are_rejected(self):
        self.assertEqual(self.client.get("/instances/missing/activity").status_code, 404)
        self.assertEqual(self.client.post("/instances/missing/activity", json={"task": "Waiting"}).status_code, 404)
        self.assertEqual(self.client.post(self.path, data="not JSON").status_code, 400)

    def test_dashboard_escapes_account_and_upgrade_text(self):
        account = '</script><script>alert("account")</script>'
        self.update(account=account)
        self.update(account=account, upgrade={"name": '<img src=x onerror="alert(1)">',
                                            "village": "Home", "verified": True})
        response = self.client.get("/instances/main")
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertNotIn(account, html)
        self.assertNotIn('<img src=x onerror="alert(1)">', html)
        self.assertIn("\\u003c/script\\u003e", html)
        self.assertIn("document.getElementById('activity_account').textContent", html)
        self.assertIn("document.getElementById('activity_upgrade').textContent", html)

    def test_returned_snapshots_cannot_mutate_another_account(self):
        state = server.instances["main"].activity
        state.update({"account": "First village"})
        snapshot = state.update({"account": "First village", "loot": loot()})
        snapshot["accounts"]["First village"]["loot"]["totals"]["Builder"]["gold"] = -999
        self.assertEqual(state.snapshot()["loot"]["totals"]["Builder"]["gold"], 100)


class LocalReporterTests(unittest.TestCase):
    def test_import_never_initializes_devices_or_sends_requests(self):
        with patch.dict(sys.modules, {"utils": None, "requests": None}):
            loaded = runpy.run_path(str(ROOT / "src" / "activity_status.py"))
        self.assertTrue(callable(loaded["report_activity"]))

    def reporter(self, status=200, *, port=62907, instance="main", error=None):
        fake_utils = SimpleNamespace(TEMP_CACHE={"gui_port": port}, INSTANCE_ID=instance,
                                     WEB_APP_URL="https://outside.example")
        session = Mock()
        session.__enter__ = Mock(return_value=session)
        session.__exit__ = Mock(return_value=False)
        session.post.side_effect = error
        session.post.return_value = SimpleNamespace(status_code=status)
        return fake_utils, session

    def test_reporter_uses_only_local_non_proxy_non_redirecting_requests(self):
        import requests

        fake_utils, session = self.reporter(instance="main?other")
        with patch.dict(sys.modules, {"utils": fake_utils}), \
                patch.object(requests, "Session", return_value=session):
            self.assertTrue(activity_status.report_activity(account="First village", task="Checking"))
        self.assertFalse(session.trust_env)
        args, kwargs = session.post.call_args
        self.assertEqual(args[0], "http://127.0.0.1:62907/instances/main%3Fother/activity")
        self.assertFalse(kwargs["allow_redirects"])
        self.assertLessEqual(sum(kwargs["timeout"]), 1.1)
        self.assertEqual(kwargs["json"], {"account": "First village", "task": "Checking"})

    def test_missing_local_endpoint_or_invalid_payload_never_sends_data(self):
        import requests

        for port, instance in ((None, "main"), (True, "main"), (0, "main"), (65536, "main"), (62907, None)):
            with self.subTest(port=port, instance=instance):
                fake_utils, session = self.reporter(port=port, instance=instance)
                with patch.dict(sys.modules, {"utils": fake_utils}), \
                        patch.object(requests, "Session", return_value=session):
                    self.assertFalse(activity_status.report_activity(task="Checking"))
                session.post.assert_not_called()
        with patch.object(requests, "Session") as session:
            self.assertFalse(activity_status.report_activity(loot={"verified": False, "gold": 3}))
        session.assert_not_called()

    def test_a_lost_account_selection_is_repaired_by_the_next_verified_context_task(self):
        import requests

        state = activity_status.ActivityState()
        state.update({"account": "First village", "task": "Earlier task"})
        fake_utils, session = self.reporter()
        attempts = []

        def post(url, *, json, **kwargs):
            attempts.append(json)
            if len(attempts) == 1:
                return SimpleNamespace(status_code=503)
            state.update(json)
            return SimpleNamespace(status_code=200)

        session.post.side_effect = post
        context = SimpleNamespace(active_village_name=lambda: "Second village")
        with patch.dict(sys.modules, {"utils": fake_utils, "recovery": context}), \
                patch.object(requests, "Session", return_value=session):
            self.assertFalse(activity_status.report_activity(account="Second village", task="Checking village"))
            self.assertTrue(activity_status.report_activity(task="Checking Home upgrades"))
        self.assertEqual(attempts[1]["account"], "Second village")
        self.assertEqual(state.snapshot()["account"], "Second village")
        self.assertEqual(state.snapshot()["task"], "Checking Home upgrades")

    def test_outside_verified_context_never_guesses_and_explicit_clear_is_preserved(self):
        import requests

        for context_name, fields, expected in (
            (None, {"task": "Verifying the connection"}, {"task": "Verifying the connection"}),
            ("Second village", {"account": None, "task": "Verifying the connection"},
             {"account": None, "task": "Verifying the connection"}),
        ):
            with self.subTest(context=context_name, fields=fields):
                fake_utils, session = self.reporter()
                context = SimpleNamespace(active_village_name=lambda: context_name)
                with patch.dict(sys.modules, {"utils": fake_utils, "recovery": context}), \
                        patch.object(requests, "Session", return_value=session):
                    self.assertTrue(activity_status.report_activity(**fields))
                self.assertEqual(session.post.call_args.kwargs["json"], expected)

    def test_transport_failure_rejection_and_redirect_are_best_effort_without_retries(self):
        import requests

        for status, error in ((409, None), (404, None), (302, None), (200, requests.Timeout())):
            with self.subTest(status=status, error=type(error).__name__):
                fake_utils, session = self.reporter(status, error=error)
                with patch.dict(sys.modules, {"utils": fake_utils}), \
                        patch.object(requests, "Session", return_value=session):
                    self.assertFalse(activity_status.report_activity(task="Waiting"))
                session.post.assert_called_once()


if __name__ == "__main__":
    unittest.main()
