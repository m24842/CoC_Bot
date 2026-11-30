"""Verify the configured village before starting or resuming bot actions."""

from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass

import cv2

from utils import Asset_Manager, Frame_Handler, configs, logger


@dataclass(frozen=True)
class VillageProfile:
    name: str
    permanent_home_builders: int


_active_village = ContextVar("active_village", default=None)
# The Daily Reward calendar leaves this much of the village-name template visible.
_DIMMED_NAME_VISIBLE_WIDTH = 152


def configured_villages():
    primary = VillageProfile(
        (getattr(configs, "EXPECTED_VILLAGE", "") or "").strip(),
        getattr(configs, "PERMANENT_HOME_BUILDERS", 5),
    )
    secondary = (getattr(configs, "SECONDARY_VILLAGE", "") or "").strip()
    if not secondary:
        return (primary,)
    if not primary.name or primary.name.casefold() == secondary.casefold():
        raise ValueError("Account rotation requires two distinct named villages")
    builder_count = getattr(configs, "SECONDARY_HOME_BUILDERS", None)
    if type(builder_count) is not int or not 1 <= builder_count <= 8:
        raise ValueError("Account rotation requires the second village's regular builder count")
    for name in (primary.name, secondary):
        if f"village_name_{name.casefold()}" not in Asset_Manager.misc_assets:
            raise ValueError(f"Account rotation requires a verification image for {name}")
    return primary, VillageProfile(secondary, builder_count)


@contextmanager
def using_village(profile):
    token = _active_village.set(profile)
    try:
        yield
    finally:
        _active_village.reset(token)


def active_home_builders():
    profile = _active_village.get()
    return profile.permanent_home_builders if profile is not None else getattr(configs, "PERMANENT_HOME_BUILDERS", 5)


def active_village_name():
    """Return the verified pass's display name, never guess outside its context."""
    profile = _active_village.get()
    return (profile.name or "Current village") if profile is not None else None


def verify_village(frame=None, *, dimmed=False, expected_name=None):
    """Check the name and village HUD in one fresh RGB game screenshot.

    Use dimmed only after recognizing the Daily Reward calendar in that frame.
    """
    if expected_name is None:
        profile = _active_village.get()
        expected_name = profile.name if profile is not None else getattr(configs, "EXPECTED_VILLAGE", "")
    expected_name = (expected_name or "").strip()
    if not expected_name:
        return True
    return _verified_village_name(frame, (expected_name,), dimmed) is not None


def identify_village(profiles, frame=None, *, dimmed=False):
    """Return exactly one configured identity, using a single frame for all candidates."""
    if len(profiles) == 1 and not profiles[0].name:
        return profiles[0]
    name = _verified_village_name(frame, (profile.name for profile in profiles), dimmed)
    return next((profile for profile in profiles if profile.name == name), None)


def _verified_village_name(frame, expected_names, dimmed):
    templates = {}
    for name in expected_names:
        template = Asset_Manager.misc_assets.get(f"village_name_{name.casefold()}")
        if template is None:
            logger.warning(f"No verification image for configured village {name}")
            return None
        if dimmed:
            template = template[:, :_DIMMED_NAME_VISIBLE_WIDTH]
        templates[name] = template

    if frame is None:
        frame = Frame_Handler.get_frame(grayscale=False)
    if frame.shape != (1080, 1920, 3):
        logger.warning(f"Cannot verify village on a screenshot of shape {frame.shape}")
        return None

    hud = Frame_Handler.crop(frame, 0.5, 0, 1, 0.13)
    icons = Asset_Manager.upgrader_assets
    home_gold = icons["home_gold"][8:-8, 8:-8]
    builder_gold = icons["builder_gold"]
    if not any(Frame_Handler.locate(icon, frame=hud, thresh=0.88) != (None, None)
               for icon in (home_gold, builder_gold)):
        logger.warning("Cannot verify village without a recognized Home or Builder HUD")
        return None

    # Bright text retains its shape as the scenery behind it changes.
    name_area = Frame_Handler.grayscale(frame[85:125, 181:415])
    # The calendar renders the village at half brightness.
    cutoff = 94 if dimmed else 189
    _, bright_text = cv2.threshold(name_area, cutoff, 255, cv2.THRESH_BINARY)
    matches = []
    for name, template in templates.items():
        x, y = Frame_Handler.locate(template, frame=bright_text, thresh=0.90)
        if x is not None and y is not None:
            matches.append(name)
    if len(matches) != 1:
        logger.warning(f"Could not uniquely verify a configured village ({', '.join(templates)})")
        return None
    return matches[0]
