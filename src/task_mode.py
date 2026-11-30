"""A saved deadline for returning temporary attack mode to regular tasks."""

import json
import os
from pathlib import Path
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


PLAN_PATH = Path.home() / ".CoC_Bot" / "attack-mode-plan.json"
TERMINAL = {"restored", "cancelled_if_stopped", "failed"}


def _plan_path(explicit=None):
    """An explicit path also supports existing plans stored outside app data."""
    if explicit is not None:
        return Path(explicit).expanduser()
    return Path(os.environ.get("COC_BOT_ATTACK_MODE_PLAN") or PLAN_PATH).expanduser()


def _read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _save(path, plan):
    path = Path(path)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(plan, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def _exclusions(plan, action=None, item=None):
    url = f"{plan['api'].rstrip('/')}/instances/{plan['instance']}/exclude"
    data = None if action is None else json.dumps({"action": action, "item": item}).encode()
    request = Request(url, data=data, headers={"Content-Type": "application/json"})
    with urlopen(request, timeout=5) as response:
        return set(json.load(response)["exclusions"])


def tick(plan_path=None):
    """Advance the timer at a safe task boundary; never start or stop the bot."""
    plan_path = _plan_path(plan_path)
    if not Path(plan_path).is_file():
        return None
    plan = _read(plan_path)
    if plan.get("status") in TERMINAL:
        return plan["status"]
    plan["pid"] = os.getpid()
    plan["checked_at"] = time.time()
    if time.time() < plan["deadline"]:
        plan["status"] = "waiting"
        _save(plan_path, plan)
        return "waiting"
    try:
        current = _exclusions(plan)
        desired = set(plan["normal_exclusions"])
        for item in sorted(desired - current):
            _exclusions(plan, "add", item)
        for item in sorted(current - desired):
            _exclusions(plan, "remove", item)
        actual = _exclusions(plan)
        if actual != desired:
            raise ValueError(f"Regular task verification failed: {sorted(actual)}")
        plan["status"] = "restored"
        plan["restored_at"] = time.time()
        plan["verified_exclusions"] = sorted(actual)
        plan.pop("last_error", None)
    except HTTPError as error:
        plan["status"] = "cancelled_if_stopped" if error.code == 404 else "retry"
        plan["last_error"] = str(error)
    except (URLError, TimeoutError, OSError, ValueError) as error:
        plan["status"] = "retry"
        plan["last_error"] = str(error)
    _save(plan_path, plan)
    return plan["status"]


def next_delay(default, plan_path=None, *, idle=False):
    """Keep farming between account rounds until the temporary mode expires."""
    plan_path = _plan_path(plan_path)
    if not Path(plan_path).is_file():
        return default
    plan = _read(plan_path)
    if plan.get("status") in TERMINAL:
        return default
    remaining = plan["deadline"] - time.time()
    if idle:
        return min(default, max(1, remaining))
    return min(default, 5, max(1, remaining))
