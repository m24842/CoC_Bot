"""Persist a per-instance stop after repeated failures or required review.

This guards operational failures; it does not conceal automation or prevent
game-account penalties. Only an explicit reset releases an existing stop.
"""

from dataclasses import dataclass
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import quote

import portalocker


DEFAULT_FAILURE_LIMIT = 3
_INVALID_STATE_REASON = "Safety state is unreadable or invalid; manual reset is required."


class AutomationFailure(RuntimeError):
    """A failed action that must propagate without unverified cleanup input."""


@dataclass(frozen=True)
class _State:
    failures: int = 0
    blocked: bool = False
    reason: str = ""


class FailureGuard:
    def __init__(self, path, limit=DEFAULT_FAILURE_LIMIT):
        if type(limit) is not int or limit < 1:
            raise ValueError("The failure limit must be a positive integer")
        self.path = Path(path)
        self.limit = limit

    def _read(self):
        try:
            value = json.loads(self.path.read_text(encoding="utf-8"))
            if (not isinstance(value, dict)
                    or set(value) != {"version", "failures", "blocked", "reason"}
                    or type(value["version"]) is not int or value["version"] != 1
                    or type(value["failures"]) is not int or value["failures"] < 0
                    or type(value["blocked"]) is not bool
                    or not isinstance(value["reason"], str)
                    or len(value["reason"]) > 512
                    or ((value["failures"] or value["blocked"]) and not value["reason"].strip())):
                raise ValueError("Invalid failure guard state")
            return _State(value["failures"], value["blocked"] or value["failures"] >= self.limit,
                          value["reason"])
        except FileNotFoundError:
            return _State()
        except (OSError, UnicodeError, ValueError, TypeError):
            return _State(blocked=True, reason=_INVALID_STATE_REASON)

    @property
    def blocked(self):
        return self._read().blocked

    @property
    def failures(self):
        return self._read().failures

    @property
    def reason(self):
        return self._read().reason

    def _lock(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        return portalocker.Lock(str(self.path) + ".lock", mode="a", timeout=5)

    def _write(self, state):
        temporary_path = None
        try:
            with NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.path.parent,
                                    prefix="failure-guard-", suffix=".tmp", delete=False) as temporary:
                temporary_path = Path(temporary.name)
                json.dump({"version": 1, "failures": state.failures,
                           "blocked": state.blocked, "reason": state.reason}, temporary)
                temporary.flush()
                os.fsync(temporary.fileno())
            temporary_path.replace(self.path)
        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)

    @staticmethod
    def _reason(reason):
        if not isinstance(reason, str):
            raise TypeError("A failure guard reason must be text")
        return " ".join(reason.split())[:512] or "Automation stopped; manual review is required."

    def record_failure(self, reason):
        reason = self._reason(reason)
        with self._lock():
            previous = self._read()
            if previous.blocked:
                return True
            failures = previous.failures + 1
            blocked = failures >= self.limit
            self._write(_State(failures, blocked, reason))
            return blocked

    def require_review(self, reason):
        reason = self._reason(reason)
        with self._lock():
            previous = self._read()
            if not previous.blocked:
                self._write(_State(previous.failures, True, reason))

    def record_success(self):
        with self._lock():
            previous = self._read()
            if not previous.blocked and previous.failures:
                self._write(_State())

    def reset(self):
        """Release the stop only after the caller explicitly requests a reset."""
        with self._lock():
            self.path.unlink(missing_ok=True)


def guard_for_instance(instance_id):
    from utils import APP_DATA_DIR

    if not isinstance(instance_id, str) or not instance_id:
        raise ValueError("A failure guard requires a nonempty instance ID")
    return FailureGuard(APP_DATA_DIR / f"failure-guard-{quote(instance_id, safe='')}.json")
