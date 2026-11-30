from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib.util
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import time
import unittest


PROJECT = Path(__file__).resolve().parents[1]
NORMAL_EXCLUSIONS = ["builder_apprentice", "lab_assistant", "pet_house"]
ATTACK_EXCLUSIONS = NORMAL_EXCLUSIONS + [
    "builder_attacks", "builder_base", "builder_base_priority", "builder_lab",
    "builder_lab_priority", "heroes", "home_base", "home_base_priority",
    "home_lab", "home_lab_priority", "pet_house_priority",
]


def timer_module():
    name = "attack_mode_timer_under_test"
    specification = importlib.util.spec_from_file_location(name, PROJECT / "src" / "task_mode.py")
    module = importlib.util.module_from_spec(specification)
    sys.modules[name] = module
    specification.loader.exec_module(module)
    return module


@contextmanager
def local_gui(*, stopped=False):
    state = {"exclusions": set(ATTACK_EXCLUSIONS), "requests": []}

    class Handler(BaseHTTPRequestHandler):
        def respond(self, status, payload):
            encoded = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)

        def do_GET(self):
            state["requests"].append(("GET", self.path, None))
            if self.path == "/instances/main/exclude" and not stopped:
                self.respond(200, {"exclusions": sorted(state["exclusions"])})
            else:
                self.respond(404, {})

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))))
            state["requests"].append(("POST", self.path, body))
            if self.path != "/instances/main/exclude" or stopped:
                self.respond(404, {})
                return
            if body.get("action") == "add":
                state["exclusions"].add(body["item"])
            elif body.get("action") == "remove":
                state["exclusions"].discard(body["item"])
            else:
                self.respond(400, {})
                return
            self.respond(200, {"exclusions": sorted(state["exclusions"])})

        def log_message(self, format, *arguments):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, kwargs={"poll_interval": .05}, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", state
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


class AttackModeTimerTest(unittest.TestCase):
    def run_due_plan(self, api):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "attack-mode-plan.json"
            path.write_text(json.dumps({
                "id": "integration-test", "api": api, "instance": "main",
                "deadline": time.time() - 1, "normal_exclusions": NORMAL_EXCLUSIONS,
                "status": "pending",
            }), encoding="utf-8")
            result = timer_module().tick(path)
            return result, json.loads(path.read_text(encoding="utf-8"))

    def test_due_plan_restores_settings_and_verifies_without_start_or_stop(self):
        with local_gui() as (api, state):
            # Exercise both directions of the exclusion delta.
            state["exclusions"].remove("pet_house")
            result, plan = self.run_due_plan(api)
        self.assertEqual(result, "restored")
        self.assertEqual(plan["status"], "restored")
        self.assertEqual(state["exclusions"], set(NORMAL_EXCLUSIONS))
        requests = state["requests"]
        self.assertGreaterEqual(sum(method == "GET" for method, _, _ in requests), 2)
        self.assertEqual(requests[-1][:2], ("GET", "/instances/main/exclude"))
        self.assertTrue(all(path == "/instances/main/exclude" for _, path, _ in requests))
        self.assertIn(("POST", "/instances/main/exclude", {"action": "add", "item": "pet_house"}), requests)
        self.assertTrue(any(method == "POST" and body["action"] == "remove" for method, _, body in requests))

    def test_manually_stopped_instance_cancels_without_any_post(self):
        with local_gui(stopped=True) as (api, state):
            result, plan = self.run_due_plan(api)
        self.assertEqual(result, "cancelled_if_stopped")
        self.assertIn("cancel", plan["status"])
        self.assertEqual(state["requests"], [("GET", "/instances/main/exclude", None)])
