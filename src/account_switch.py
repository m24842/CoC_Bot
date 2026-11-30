"""Switch between saved Supercell ID profiles using verified game screens."""

import time

import utils
from game_popups import dismiss_delivered_temporary_reward, dismiss_league_placement
from recovery import verify_village


_PROFILE_HEADING = ("account_profile_heading", (0.105, 0.045, 0.235, 0.13))
_PROFILE_SETTINGS_BOUNDS = (0.72, 0.045, 0.86, 0.13)
_SETTINGS_BANNER = ("account_settings_banner", (0.155, 0.135, 0.365, 0.25))
_SETTINGS_SWITCH_BOUNDS = (0.623, 0.141, 0.688, 0.252)
_PICKER_HEADING = ("account_picker_heading", (0.793, 0.332, 0.894, 0.454))
_PICKER_ACCOUNTS_BOUNDS = (0.75, 0.49, 0.94, 0.762)


def _find_control(frame, asset, bounds):
    template = utils.Asset_Manager.misc_assets.get(asset)
    if template is None:
        return None

    x1, y1, x2, y2 = bounds
    section = utils.Frame_Handler.crop(frame, *bounds)
    matches = utils.Frame_Handler.locate(
        template, section, thresh=0.94, normalize=False, return_confidence=True, return_all=True
    )
    if not matches or matches[0][0] is None:
        return None

    x, y, _ = matches[0]
    height, width = template.shape[:2]
    # Nearby matches are the same control. A second distinct match is ambiguous.
    if any(abs(other_x - x) >= width / 2 or abs(other_y - y) >= height / 2
           for other_x, other_y, _ in matches[1:]):
        return None
    return (int(frame.shape[1] * x1) + x) / frame.shape[1], (int(frame.shape[0] * y1) + y) / frame.shape[0]


def _wait_for(check, description, heartbeat, timeout):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        heartbeat()
        if not utils.running():
            raise RuntimeError("Account switch interrupted by Stop")
        frame = utils.Frame_Handler.get_frame(grayscale=False)
        result = check(frame)
        if result is not None:
            return result
        time.sleep(0.3)
    raise RuntimeError(f"Account switch timed out waiting for {description}")


def _tap_control(asset, bounds, description, heartbeat, *, screen=None, before_click=lambda: None):
    def control_on_screen(frame):
        if screen is not None and _find_control(frame, *screen) is None:
            return None
        return _find_control(frame, asset, bounds)

    position = _wait_for(control_on_screen, description, heartbeat, timeout=8)
    _click(position, before_click=before_click)


def _click(position, *, before_click=lambda: None):
    if not utils.running():
        raise RuntimeError("Account switch interrupted by Stop")
    before_click()
    utils.Input_Handler.click(*position)


def _open_picker(heartbeat):
    def next_control(frame):
        if _find_control(frame, *_SETTINGS_BANNER) is not None:
            position = _find_control(frame, "account_settings_switch", _SETTINGS_SWITCH_BOUNDS)
            return (True, position) if position is not None else None
        if _find_control(frame, *_PROFILE_HEADING) is not None:
            position = _find_control(frame, "account_profile_settings", _PROFILE_SETTINGS_BOUNDS)
            return (False, position) if position is not None else None
        return None

    settings_open, position = _wait_for(next_control, "Profile or Settings", heartbeat, timeout=8)
    _click(position)
    if not settings_open:
        _tap_control("account_settings_switch", _SETTINGS_SWITCH_BOUNDS, "the Supercell ID switch button",
                     heartbeat, screen=_SETTINGS_BANNER)


def _wait_for_village(name, heartbeat):
    def target_visible(frame):
        if dismiss_league_placement(frame) or dismiss_delivered_temporary_reward(frame):
            return None
        if utils._daily_reward_overlay(frame):
            if verify_village(frame, expected_name=name, dimmed=True):
                utils.dismiss_daily_reward(frame)
            return None
        if utils.in_home_base(frame) or utils.in_builder_base(frame):
            if verify_village(frame, expected_name=name):
                return True
        return None

    _wait_for(target_visible, f"the verified {name} village", heartbeat, timeout=45)


def switch_village(current_name, target_name, heartbeat=lambda: None, *, before_select=lambda: None):
    """Open the saved account picker and verify its destination after loading."""
    target = f"account_picker_{target_name.casefold()}"
    if target not in utils.Asset_Manager.misc_assets:
        raise RuntimeError(f"No saved account picker image for {target_name}")
    if not utils.running():
        raise RuntimeError("Account switch interrupted by Stop")
    frame = utils.Frame_Handler.get_frame(grayscale=False)
    if not utils.in_home_base(frame) or not verify_village(frame, expected_name=current_name):
        raise RuntimeError(f"Cannot switch accounts without verified {current_name} Home Village")
    if current_name.casefold() == target_name.casefold():
        return

    utils.logger.info(f"Switching from {current_name} to {target_name}")
    _click((0.052, 0.108))  # Profile badge on the verified Home HUD.
    _open_picker(heartbeat)
    _tap_control(target, _PICKER_ACCOUNTS_BOUNDS, f"the saved {target_name} account",
                 heartbeat, screen=_PICKER_HEADING, before_click=before_select)
    _wait_for_village(target_name, heartbeat)
    utils.logger.info(f"Verified {target_name} after account switch")
