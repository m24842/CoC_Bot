"""Local, best-effort activity reporting; no device input or network on import.

Select an account before sending upgrade or loot events. Events must include
that same account. Verified loot needs a stable event_id, and measures stored
resource changes rather than gross battle rewards. Home and Builder currencies
are counted separately. None always means unknown.
"""

from collections import deque
from copy import deepcopy
import logging
import sys
from threading import Lock
import time
from urllib.parse import quote


RESOURCES = ("gold", "elixir", "dark_elixir")
_FIELDS = {"account", "task", "pause_reason", "upgrade", "loot"}


class StaleAccountError(ValueError):
    """An event belongs to an account other than the selected account."""


def _text(value, limit, *, nullable=False):
    if value is None and nullable:
        return None
    if not isinstance(value, str):
        raise ValueError("Expected text")
    value = " ".join(value.split())
    if not value or len(value) > limit or "\x00" in value:
        raise ValueError("Invalid text length")
    return value


def validate_update(value):
    if not isinstance(value, dict) or not value or not set(value) <= _FIELDS:
        raise ValueError("Invalid activity fields")
    result = {}
    for field, limit in (("account", 80), ("task", 160), ("pause_reason", 320)):
        if field in value:
            result[field] = _text(value[field], limit, nullable=True)
    if "upgrade" in value:
        upgrade = value["upgrade"]
        if (not isinstance(upgrade, dict)
                or set(upgrade) != {"name", "village", "verified"}
                or upgrade["verified"] is not True
                or not isinstance(upgrade["village"], str)
                or upgrade["village"] not in {"Home", "Builder"}):
            raise ValueError("A confirmed upgrade requires a name and village")
        result["upgrade"] = {"name": _text(upgrade["name"], 120),
                             "village": upgrade["village"], "verified": True}
    if "loot" in value:
        loot = value["loot"]
        allowed = {"verified", "kind", "village", "event_id", *RESOURCES}
        if (not isinstance(loot, dict) or not set(loot) <= allowed
                or type(loot.get("verified")) is not bool
                or not isinstance(loot.get("village"), str)
                or loot["village"] not in {"Home", "Builder"}):
            raise ValueError("Invalid loot observation")
        result["loot"] = {"verified": loot["verified"], "kind": _text(loot.get("kind"), 80),
                          "village": loot["village"]}
        for resource in RESOURCES:
            amount = loot.get(resource)
            if amount is not None and (type(amount) is not int or not 0 <= amount <= 10 ** 12):
                raise ValueError("Invalid resource amount")
            if not loot["verified"] and amount is not None:
                raise ValueError("Unverified loot cannot supply resource amounts")
            if resource == "dark_elixir" and loot["village"] == "Builder" and amount is not None:
                raise ValueError("Builder loot cannot include Dark Elixir")
            result["loot"][resource] = amount
        if loot["verified"]:
            if all(result["loot"][resource] is None for resource in RESOURCES):
                raise ValueError("Verified loot requires a measured resource")
            result["loot"]["event_id"] = _text(loot.get("event_id"), 160)
        elif "event_id" in loot:
            result["loot"]["event_id"] = _text(loot["event_id"], 160)
    if ("upgrade" in result or "loot" in result) and not result.get("account"):
        raise ValueError("Activity events require an explicit account")
    return result


def _new_loot():
    return {"status": "unverified", "kind": None, "village": None, "last_credit": None,
            "totals": {"Home": {resource: None for resource in RESOURCES},
                       "Builder": {resource: None for resource in ("gold", "elixir")}},
            "verified_events": 0}


class ActivityState:
    """In-memory session data, isolated by emulator instance and village."""

    def __init__(self):
        self.account = None
        self.task = None
        self.pause_reason = None
        self.updated_at = None
        self.accounts = {}
        self._seen = {}
        self._lock = Lock()

    def _snapshot(self):
        selected = self.accounts.get(self.account, {})
        return deepcopy({"account": self.account, "task": self.task,
                         "pause_reason": self.pause_reason, "updated_at": self.updated_at,
                         "last_upgrade": selected.get("last_upgrade"),
                         "loot": selected.get("loot", _new_loot()), "accounts": self.accounts})

    def snapshot(self):
        with self._lock:
            return self._snapshot()

    def update(self, value):
        update = validate_update(value)
        with self._lock:
            event = "upgrade" in update or "loot" in update
            if event and update["account"] != self.account:
                raise StaleAccountError("Select the current account before reporting its events")
            account = update.get("account", self.account)
            if account and account not in self.accounts:
                if len(self.accounts) >= 16:
                    raise ValueError("Too many accounts in this session")
                self.accounts[account] = {"last_upgrade": None, "loot": _new_loot()}
                self._seen[account] = deque(maxlen=128)
            if account != self.account:
                self.task = self.pause_reason = None
            self.account = account
            for field in ("task", "pause_reason"):
                if field in update:
                    setattr(self, field, update[field])
            now = time.time()
            if "upgrade" in update:
                self.accounts[account]["last_upgrade"] = {
                    "name": update["upgrade"]["name"], "village": update["upgrade"]["village"],
                    "confirmed_at": now}
            if "loot" in update:
                observed = update["loot"]
                recorded = self.accounts[account]["loot"]
                event_key = (observed["village"], observed.get("event_id"))
                duplicate = event_key in self._seen[account]
                if not duplicate:
                    recorded["status"] = "verified" if observed["verified"] else "unverified"
                    recorded["kind"] = observed["kind"]
                    recorded["village"] = observed["village"]
                    recorded["last_credit"] = None
                    if observed["verified"]:
                        recorded["last_credit"] = {resource: observed[resource] for resource in RESOURCES}
                        for resource in RESOURCES:
                            amount = observed[resource]
                            if amount is not None:
                                totals = recorded["totals"][observed["village"]]
                                totals[resource] = (totals[resource] or 0) + amount
                        recorded["verified_events"] += 1
                        self._seen[account].append(event_key)
            self.updated_at = now
            return self._snapshot()


def report_activity(**fields):
    """POST a validated event to the local desktop GUI, without retrying.

    This intentionally ignores WEB_APP_URL. Telemetry is never sent to an
    external dashboard, proxy, redirect, or third-party service.
    """
    try:
        if "account" not in fields:
            try:
                # A verified context already has recovery loaded. Do not
                # initialize its OCR/device dependencies just to report text.
                active_name = getattr(sys.modules.get("recovery"), "active_village_name", None)
                account = active_name() if callable(active_name) else None
            except Exception:
                account = None
            if isinstance(account, str) and account.strip():
                fields["account"] = account
        payload = validate_update(fields)
        import utils
        import requests

        port = utils.TEMP_CACHE.get("gui_port")
        instance = utils.INSTANCE_ID
        if type(port) is not int or not 1 <= port <= 65535 or not isinstance(instance, str) or not instance:
            return False
        url = f"http://127.0.0.1:{port}/instances/{quote(instance, safe='')}/activity"
        with requests.Session() as session:
            session.trust_env = False
            response = session.post(url, json=payload, timeout=(0.3, 0.8), allow_redirects=False)
        return 200 <= response.status_code < 300
    except Exception:
        logging.getLogger(__name__).debug("Activity update was unavailable")
        return False
