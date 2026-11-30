"""Pure observations of filled Builder storage bars in the normal RGB HUD.

The caller must independently verify the active village. No capacity numbers
are inferred; each bar must paint its first drawable interior column. Amounts
within the final display pixel of capacity cannot be distinguished visually.
"""

from functools import lru_cache
from pathlib import Path
import sys

import cv2
import numpy as np


def _close(pixels, color, tolerance=3):
    return np.max(np.abs(pixels.astype(np.int16) - color), axis=-1) <= tolerance


@lru_cache(maxsize=1)
def _gold_template():
    base = Path(sys._MEIPASS) if hasattr(sys, "_MEIPASS") else Path(__file__).resolve().parents[1]
    path = base / "assets" / "upgrader" / "builder_gold.png"
    template = cv2.imread(str(path))
    if template is None:
        raise ValueError("Builder currency identity template is unavailable")
    return cv2.cvtColor(template, cv2.COLOR_BGR2RGB)


def _verify_builder_hud(frame):
    if not isinstance(frame, np.ndarray) or frame.shape != (1080, 1920, 3):
        raise ValueError("Expected a 1920x1080 RGB Builder HUD")
    if frame.dtype != np.uint8:
        raise ValueError("Expected uint8 RGB pixels")

    # The Gems plus and gem occupy this row only in the unoccluded own Builder
    # HUD. They are absent during battle/results and displaced in menus.
    samples = (
        (205, 1615, (255, 255, 255)),
        (205, 1605, (255, 255, 255)),
        (195, 1615, (235, 235, 235)),
        (188, 1600, (85, 224, 52)),
        (205, 1860, (209, 236, 121)),
        (192, 1860, (152, 205, 65)),
    )
    if not all(bool(_close(frame[y, x], color, 5)) for y, x, color in samples):
        raise ValueError("Builder resource HUD is hidden or unrecognized")

    # Home Gold has a round icon; Builder Gold has the verified square icon.
    match = cv2.matchTemplate(frame[20:95, 1820:1915], _gold_template(),
                             cv2.TM_CCOEFF_NORMED)
    score = float(cv2.minMaxLoc(match)[1])
    if not np.isfinite(score) or score < .95:
        raise ValueError("Builder currency identity was not verified")

    for y1, y2 in ((50, 70), (125, 145)):
        if not np.all(_close(frame[y1:y2, 1493], (13, 13, 13), 1)):
            raise ValueError("Builder resource bars are displaced or occluded")


def read_builder_resource_state(frame):
    """Return ``gold`` and ``elixir`` full flags, or raise ValueError.

    A one-pixel gap at the far-left fill edge returns False. This function
    performs no frame capture or game input and never estimates numeric caps.
    """
    _verify_builder_hud(frame)
    bars = {
        "gold": (56, 70, 1496, (231, 192, 13)),
        "elixir": (131, 145, 1495, (128, 39, 255)),
    }
    return {
        name: bool(np.all(_close(frame[y1:y2, x:x + 4], color)))
        for name, (y1, y2, x, color) in bars.items()
    }
