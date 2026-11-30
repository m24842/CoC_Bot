"""Recognize only supported loading/connection states and bound their retries.

This module never sends input. A caller must recheck its Stop control before
clicking the position returned from a fresh native-dialog hierarchy.
"""

from dataclasses import dataclass
import re
import xml.etree.ElementTree as ET

import cv2
import numpy as np


GAME_PACKAGE = "com.supercell.clashofclans"
CONNECTION_TITLE = "Connection lost"
CONNECTION_MESSAGE = (
    "You have lost connection with the server. Check your internet connection and try again."
)
CONNECTION_BUTTON = "TRY AGAIN"
_LOADING_REGIONS = (
    ("startup_loading_logo", (1220, 85, 1640, 245), False),
    ("startup_loading_word", (855, 880, 1070, 950), True),
)


def loading_screen_visible(frame, assets=None):
    """Require the real game logo and bright Loading label in their own regions."""
    if (not isinstance(frame, np.ndarray) or frame.shape != (1080, 1920, 3)
            or frame.dtype != np.uint8):
        return False
    if assets is None:
        from utils import Asset_Manager
        assets = Asset_Manager.misc_assets
    for name, (x1, y1, x2, y2), bright_text in _LOADING_REGIONS:
        template = assets.get(name)
        if (not isinstance(template, np.ndarray) or template.size == 0
                or template.ndim != 3 or template.shape[2] != 3
                or template.dtype != np.uint8):
            return False
        region = cv2.cvtColor(frame[y1:y2, x1:x2], cv2.COLOR_RGB2GRAY)
        pattern = cv2.cvtColor(template, cv2.COLOR_RGB2GRAY)
        if bright_text:
            # A dimmed loading screen behind a native dialog is not permission
            # to extend its wait or ignore the foreground notice.
            _, pattern = cv2.threshold(pattern, 215, 255, cv2.THRESH_BINARY)
            _, region = cv2.threshold(region, 215, 255, cv2.THRESH_BINARY)
            if cv2.countNonZero(pattern) < 30:
                return False
        if pattern.shape[0] > region.shape[0] or pattern.shape[1] > region.shape[1]:
            return False
        score = float(cv2.minMaxLoc(cv2.matchTemplate(region, pattern, cv2.TM_CCOEFF_NORMED))[1])
        if not np.isfinite(score) or score < .97:
            return False
    return True


def _normalized_text(value):
    return " ".join(value.split()).casefold()


def connection_retry_position(hierarchy, *, width=1920, height=1080):
    """Return a verified native TRY AGAIN button center, or None.

    Title, complete message, button, package, resource IDs, enabled state and
    geometry must all agree. Extra text (including account notices) rejects the
    entire hierarchy rather than borrowing a matching button from another view.
    """
    if (not isinstance(hierarchy, str) or len(hierarchy) > 262144
            or width != 1920 or height != 1080):
        return None
    try:
        root = ET.fromstring(hierarchy)
    except (ET.ParseError, ValueError):
        return None
    nodes = [node for node in root.iter("node") if node.get("text", "").strip()]
    required = {
        _normalized_text(CONNECTION_TITLE): ("android:id/alertTitle", "android.widget.TextView"),
        _normalized_text(CONNECTION_MESSAGE): ("android:id/message", "android.widget.TextView"),
        _normalized_text(CONNECTION_BUTTON): ("android:id/button1", "android.widget.Button"),
    }
    if len(nodes) != len(required):
        return None
    found = {}
    for node in nodes:
        text = _normalized_text(node.get("text", ""))
        expected = required.get(text)
        if expected is None or text in found:
            return None
        if (node.get("package") != GAME_PACKAGE or node.get("resource-id") != expected[0]
                or node.get("class") != expected[1] or node.get("enabled") != "true"
                or node.get("visible-to-user", "true") != "true"):
            return None
        bounds = re.fullmatch(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", node.get("bounds", ""))
        if bounds is None:
            return None
        x1, y1, x2, y2 = map(int, bounds.groups())
        if not (0 <= x1 < x2 <= width and 0 <= y1 < y2 <= height):
            return None
        if not (.25 * width <= x1 < x2 <= .75 * width
                and .3 * height <= y1 < y2 <= .75 * height):
            return None
        found[text] = (node, (x1, y1, x2, y2))
    button, (x1, y1, x2, y2) = found[_normalized_text(CONNECTION_BUTTON)]
    if button.get("clickable") != "true" or x2 - x1 < 60 or y2 - y1 < 30:
        return None
    return (x1 + x2) / (2 * width), (y1 + y2) / (2 * height)


def read_connection_retry_position(device):
    """Read one hierarchy with an explicit RPC timeout; do not reconnect devices."""
    if device is None:
        return None
    try:
        hierarchy = device.jsonrpc_call("dumpWindowHierarchy", [False, 50, True], timeout=3)
    except Exception:
        return None
    return connection_retry_position(hierarchy)


@dataclass
class StartupRecoveryBudget:
    started: float
    timeout: float
    loading_grace: float = 120
    max_retries: int = 2
    retry_backoff: float = 8

    def __post_init__(self):
        self.normal_deadline = self.started + max(0, self.timeout)
        self.hard_deadline = self.normal_deadline + max(0, self.loading_grace)
        self.deadline = self.normal_deadline
        self.next_retry_at = self.started + 3
        self.retries = 0
        self.last_kind = "unknown"

    def observe(self, kind):
        self.last_kind = kind
        # Only positively recognized loading gets the longer deadline. An
        # unrelated dialog that appears later retains the ordinary timeout.
        self.deadline = self.hard_deadline if kind == "loading" else self.normal_deadline

    def retry_due(self, now):
        return (self.retries < self.max_retries and self.next_retry_at <= now
                and now < self.normal_deadline and now < self.hard_deadline)

    def record_retry(self, now):
        if not self.retry_due(now):
            raise ValueError("Connection retry is outside its budget")
        self.retries += 1
        self.next_retry_at = now + self.retry_backoff
        self.normal_deadline = min(self.hard_deadline, now + max(0, self.timeout))
        self.deadline = self.normal_deadline

    @property
    def failure_status(self):
        return "connection_error" if self.last_kind in {"loading", "connection"} else "review_required"
