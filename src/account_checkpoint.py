"""Persist one account handoff across emulator or worker restarts."""

from dataclasses import asdict, dataclass
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import quote


MAX_SWITCH_ATTEMPTS = 2


@dataclass(frozen=True)
class PendingSwitch:
    source: str
    destination: str
    attempts: int


def checkpoint_path(instance_id):
    from utils import APP_DATA_DIR

    return APP_DATA_DIR / f"account-switch-{quote(instance_id, safe='')}.json"


def load_switch_checkpoint(path):
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    checkpoint = PendingSwitch(**value)
    if (not isinstance(checkpoint.source, str) or not checkpoint.source
            or not isinstance(checkpoint.destination, str) or not checkpoint.destination
            or checkpoint.source == checkpoint.destination
            or type(checkpoint.attempts) is not int or not 1 <= checkpoint.attempts <= MAX_SWITCH_ATTEMPTS):
        raise ValueError("Invalid account switch checkpoint")
    return checkpoint


def record_switch_attempt(path, source, destination):
    if not source or not destination or source == destination:
        raise ValueError("An account switch needs two distinct villages")
    previous = load_switch_checkpoint(path)
    attempts = 1
    if previous is not None:
        if (previous.source, previous.destination) != (source, destination):
            raise RuntimeError("Another account handoff is already pending")
        if previous.attempts >= MAX_SWITCH_ATTEMPTS:
            raise RuntimeError("Account switch has reached its retry limit")
        attempts = previous.attempts + 1
    checkpoint = PendingSwitch(source, destination, attempts)

    temp_path = None
    try:
        with NamedTemporaryFile(mode="w", dir=path.parent, encoding="utf-8", delete=False) as temporary:
            temp_path = Path(temporary.name)
            json.dump(asdict(checkpoint), temporary)
            temporary.flush()
            os.fsync(temporary.fileno())
        temp_path.replace(path)
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)
    return checkpoint
