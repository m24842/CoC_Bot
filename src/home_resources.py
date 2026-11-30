"""Read filled Home storage bars from an unoccluded 1920x1080 RGB HUD.

The caller must verify the current village before using this observation.  No
capacity numbers are inferred: a full bar must paint its first drawable column.
The display cannot distinguish amounts within its final pixel of capacity.
"""

import numpy as np


def _close(pixels, color, tolerance=3):
    return np.max(np.abs(pixels.astype(np.int16) - color), axis=-1) <= tolerance


def _verify_home_hud(frame):
    if not isinstance(frame, np.ndarray) or frame.shape != (1080, 1920, 3):
        raise ValueError("Expected a 1920x1080 RGB Home HUD")
    if frame.dtype != np.uint8:
        raise ValueError("Expected uint8 RGB pixels")

    # The fixed Home Gems plus and gem are absent during attacks, results and
    # Builder Base. Multiple separated samples also reject dimmed overlays.
    samples = (
        (280, 1615, (255, 255, 255)),
        (280, 1605, (255, 255, 255)),
        (270, 1615, (235, 235, 235)),
        (263, 1600, (85, 224, 52)),
        (280, 1860, (209, 236, 121)),
        (267, 1860, (152, 205, 65)),
    )
    if not all(bool(_close(frame[y, x], rgb, 5)) for y, x, rgb in samples):
        raise ValueError("Home resource HUD is hidden or unrecognized")

    # These straight black borders establish the three bars' exact position.
    for y1, y2, x in ((50, 70, 1493), (125, 145, 1493), (200, 220, 1590)):
        if not np.all(_close(frame[y1:y2, x], (13, 13, 13), 1)):
            raise ValueError("Home resource bars are displaced or occluded")


def read_home_resource_state(frame):
    """Return ``gold``, ``elixir`` and ``dark_elixir`` full flags.

    Raise ValueError when the normal Home resource HUD cannot be established.
    A partial bar, including a one-pixel gap at its extreme left, returns False.
    This function is pure and never captures frames or interacts with the game.
    """
    _verify_home_hud(frame)
    bars = {
        "gold": (50, 70, 1495, (231, 192, 13)),
        "elixir": (125, 145, 1495, (192, 39, 192)),
        "dark_elixir": (200, 220, 1592, (39, 13, 51)),
    }
    return {
        name: bool(np.all(_close(frame[y1:y2, x:x + 4], color)))
        for name, (y1, y2, x, color) in bars.items()
    }
