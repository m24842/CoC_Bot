"""Recognize and close verified Clash of Clans popups."""

import time

import cv2
import utils


_OVERVIEW_BOUNDS = (0.09, 0.075, 0.30, 0.14)
_PLACEMENT_BOUNDS = (0.30, 0.24, 0.70, 0.32)
_LEAGUE_CLOSE_BOUNDS = (0.94, 0.06, 0.99, 0.15)
_REWARD_CLOSE_BOUNDS = (0.81, 0.10, 0.875, 0.195)
_BUILDER_EDIT_TITLE_BOUNDS = (0, 0, 0.36, 0.08)
_BUILDER_EDIT_CANCEL_BOUNDS = (0.81, 0.65, 0.995, 0.77)
_LOCKED_DRAGON_DUKE_TITLE_BOUNDS = (0.335, 0.03, 0.665, 0.11)
_HERO_PANEL_CLOSE_BOUNDS = (0.855, 0.03, 0.915, 0.13)
_HERO_HALL_NOTE_BOUNDS = (0.464, 0.72, 0.67, 0.785)
_COSMETICS_TITLE_BOUNDS = (0.39, 0.185, 0.61, 0.27)
_COSMETICS_CLOSE_BOUNDS = (0.93, 0.023, 0.995, 0.13)
_RECOVERED_EDITOR_TITLE_BOUNDS = (0.34, 0.255, 0.66, 0.35)
_RECOVERED_EDITOR_MESSAGE_BOUNDS = (0.295, 0.405, 0.705, 0.506)
_RECOVERED_EDITOR_OKAY_BOUNDS = (0.388, 0.545, 0.615, 0.74)
_TEMPORARY_REWARD_MESSAGE_BOUNDS = (0.275, 0.725, 0.712, 0.804)
_TEMPORARY_REWARD_CONTINUE_BOUNDS = (0.395, 0.798, 0.592, 0.922)
_HOME_VICTORY_BOUNDS = (0.40, 0.244, 0.60, 0.34)
_HOME_VICTORY_CLAIM_BOUNDS = (0.39, 0.79, 0.61, 0.93)
_TREASURE_WINDOW_BOUNDS = (0.43, 0, 0.57, 0.32)
_TREASURE_HAMMER_BOUNDS = (0.35, 0.78, 0.62, 0.93)
_TREASURE_DELIVERED_MESSAGE_BOUNDS = (0.30, 0.75, 0.72, 0.84)
_TREASURE_DELIVERED_CONTINUE_BOUNDS = (0.40, 0.82, 0.62, 0.94)


def _league_text_visible(frame, asset, bounds):
    template = utils.Asset_Manager.misc_assets.get(asset)
    if template is None:
        return False
    section = utils.Frame_Handler.crop(frame, *bounds)
    # Isolate the lettering from the panel's animated background.
    bright_template = cv2.inRange(template, (215, 215, 160), (255, 255, 255))
    bright_section = cv2.inRange(section, (215, 215, 160), (255, 255, 255))
    return utils.Frame_Handler.locate(bright_template, bright_section, thresh=0.95) != (None, None)


def _league_overview_visible(frame):
    return _league_text_visible(frame, "league_placement_overview", _OVERVIEW_BOUNDS)


def league_placement_visible(frame):
    """Check the tab and the specific placement message on one RGB frame."""
    return (
        _league_overview_visible(frame)
        and _league_text_visible(frame, "league_placement_message", _PLACEMENT_BOUNDS)
    )


def _colored_template_position(frame, asset, bounds, color_min, color_max):
    template = utils.Asset_Manager.misc_assets.get(asset)
    if template is None:
        return None
    x1, y1, x2, y2 = bounds
    section = utils.Frame_Handler.crop(frame, x1, y1, x2, y2)
    x, y = utils.Frame_Handler.locate(template, section, grayscale=False, thresh=0.96)
    if x is None or y is None:
        return None

    # Require the observed color as well as the template shape.
    height, width = template.shape[:2]
    left = round(x * section.shape[1] - width / 2)
    top = round(y * section.shape[0] - height / 2)
    button = section[top:top + height, left:left + width]
    color = cv2.inRange(button, color_min, color_max)
    if cv2.countNonZero(color) < color.size * 0.2:
        return None
    return x1 + x * (x2 - x1), y1 + y * (y2 - y1)


def _red_template_position(frame, asset, bounds):
    return _colored_template_position(frame, asset, bounds, (155, 0, 0), (255, 110, 110))


def daily_reward_close_position(frame):
    """Find the enabled red close button on a recognized reward calendar."""
    if not utils._daily_reward_overlay(frame):
        return None
    return _red_template_position(frame, "daily_reward_close", _REWARD_CLOSE_BOUNDS)


def _panel_cleared(panel_visible):
    """Verify disappearance on two consecutive fresh frames."""
    clear_frames = 0
    for _ in range(5):
        time.sleep(0.35)
        current = utils.Frame_Handler.get_frame(grayscale=False)
        if panel_visible(current):
            clear_frames = 0
            continue
        clear_frames += 1
        if clear_frames == 2:
            return True
    return False


def dismiss_league_placement(frame=None):
    """Close the specific placement popup once and confirm it has disappeared.

    Return False when absent. Raise if the popup is present and cannot be
    closed with confidence, so the caller can stop before taking other actions.
    """
    if frame is None:
        frame = utils.Frame_Handler.get_frame(grayscale=False)
    if not league_placement_visible(frame):
        return False
    close = _red_template_position(frame, "league_placement_close", _LEAGUE_CLOSE_BOUNDS)
    if close is None:
        raise RuntimeError("League placement popup found without its red close button")

    utils.Input_Handler.click(*close)
    # A changing placement message alone does not mean the panel closed.
    if not _panel_cleared(_league_overview_visible):
        raise RuntimeError("League placement popup did not close after its red X was clicked")
    utils.logger.info("Closed League placement popup")
    return True


def builder_edit_mode_visible(frame):
    """Recognize Builder Base Edit Mode on either stage, even if dimmed."""
    title = utils.Asset_Manager.misc_assets.get("builder_edit_mode_title")
    if title is None:
        return False
    section = utils.Frame_Handler.crop(frame, *_BUILDER_EDIT_TITLE_BOUNDS)
    return utils.Frame_Handler.locate(title, section, thresh=0.96) != (None, None)


def cancel_builder_edit_mode(frame=None):
    """Tap the verified red Cancel once and check that the editor closes."""
    if frame is None:
        frame = utils.Frame_Handler.get_frame(grayscale=False)
    if not builder_edit_mode_visible(frame):
        return False
    cancel = _red_template_position(frame, "builder_edit_mode_cancel", _BUILDER_EDIT_CANCEL_BOUNDS)
    if cancel is None:
        raise RuntimeError("Builder Base Edit Mode found without its red Cancel button")

    utils.Input_Handler.click(*cancel)
    if not _panel_cleared(builder_edit_mode_visible):
        raise RuntimeError("Builder Base Edit Mode did not close after its red Cancel was clicked")
    utils.logger.info("Cancelled Builder Base Edit Mode")
    return True


def _locked_dragon_duke_visible(frame):
    title = utils.Asset_Manager.misc_assets.get("locked_dragon_duke_title")
    if title is None:
        return False
    section = utils.Frame_Handler.crop(frame, *_LOCKED_DRAGON_DUKE_TITLE_BOUNDS)
    return utils.Frame_Handler.locate(title, section, thresh=0.96) != (None, None)


def _hero_hall_requirement_visible(frame):
    # The red message template covers the fixed text and excludes the level.
    return _red_template_position(frame, "hero_hall_requirement_note", _HERO_HALL_NOTE_BOUNDS) is not None


def _hero_panel_close_position(frame):
    return _red_template_position(frame, "locked_dragon_duke_close", _HERO_PANEL_CLOSE_BOUNDS)


def dismiss_blocked_hero_panel(frame=None):
    """Close a locked Dragon Duke or an upgrade blocked by Hero Hall level."""
    if frame is None:
        frame = utils.Frame_Handler.get_frame(grayscale=False)
    if _locked_dragon_duke_visible(frame):
        panel = "Dragon Duke (Locked) panel"
        panel_visible = _locked_dragon_duke_visible
    elif _hero_hall_requirement_visible(frame):
        panel = "Hero Hall requirement panel"
        panel_visible = _hero_hall_requirement_visible
    else:
        return False
    close = _hero_panel_close_position(frame)
    if close is None:
        raise RuntimeError(f"{panel} found without its red close button")

    utils.Input_Handler.click(*close)
    if not _panel_cleared(lambda current: panel_visible(current) or _hero_panel_close_position(current) is not None):
        raise RuntimeError(f"{panel} did not close after its red X was clicked")
    utils.logger.info(f"Closed {panel}")
    return True


def _template_visible(frame, asset, bounds):
    template = utils.Asset_Manager.misc_assets.get(asset)
    if template is None:
        return False
    section = utils.Frame_Handler.crop(frame, *bounds)
    return utils.Frame_Handler.locate(template, section, thresh=0.96) != (None, None)


def _cosmetics_shop_visible(frame):
    return _template_visible(frame, "cosmetics_shop_title", _COSMETICS_TITLE_BOUNDS)


def dismiss_cosmetics_shop(frame=None):
    """Close the verified Cosmetics shop using only its red X."""
    if frame is None:
        frame = utils.Frame_Handler.get_frame(grayscale=False)
    if not _cosmetics_shop_visible(frame):
        return False
    close = _red_template_position(frame, "cosmetics_shop_close", _COSMETICS_CLOSE_BOUNDS)
    if close is None:
        raise RuntimeError("Cosmetics shop found without its red close button")

    utils.Input_Handler.click(*close)
    if not _panel_cleared(_cosmetics_shop_visible):
        raise RuntimeError("Cosmetics shop did not close after its red X was clicked")
    utils.logger.info("Closed Cosmetics shop")
    return True


def _recovered_editor_title_visible(frame):
    return _template_visible(frame, "builder_editor_recovered_title", _RECOVERED_EDITOR_TITLE_BOUNDS)


def dismiss_recovered_builder_editor_notice(frame=None):
    """Acknowledge the exact recovered session notice above the Builder editor."""
    if frame is None:
        frame = utils.Frame_Handler.get_frame(grayscale=False)
    if not builder_edit_mode_visible(frame) or not _recovered_editor_title_visible(frame):
        return False
    if not _template_visible(frame, "builder_editor_recovered_message", _RECOVERED_EDITOR_MESSAGE_BOUNDS):
        return False
    okay = _colored_template_position(
        frame, "builder_editor_recovered_okay", _RECOVERED_EDITOR_OKAY_BOUNDS,
        (60, 142, 0), (190, 255, 155),
    )
    if okay is None:
        raise RuntimeError("Recovered Builder editor notice found without its green Okay button")

    utils.Input_Handler.click(*okay)
    if not _panel_cleared(_recovered_editor_title_visible):
        raise RuntimeError("Recovered Builder editor notice did not close after Okay was clicked")
    utils.logger.info("Acknowledged recovered Builder editor notice")
    return True


def _temporary_reward_delivery_visible(frame):
    return (_template_visible(frame, "temporary_reward_delivered_message", _TEMPORARY_REWARD_MESSAGE_BOUNDS)
            or _template_visible(frame, "treasure_delivered_message", _TREASURE_DELIVERED_MESSAGE_BOUNDS))


def _temporary_reward_continue_position(frame):
    if _template_visible(frame, "treasure_delivered_message", _TREASURE_DELIVERED_MESSAGE_BOUNDS):
        return _colored_template_position(
            frame, "treasure_delivered_continue", _TREASURE_DELIVERED_CONTINUE_BOUNDS,
            (60, 142, 0), (190, 255, 155),
        )
    return _colored_template_position(
        frame, "temporary_reward_delivered_continue", _TEMPORARY_REWARD_CONTINUE_BOUNDS,
        (60, 142, 0), (190, 255, 155),
    )


def dismiss_delivered_temporary_reward(frame=None):
    """Acknowledge an item that has already been delivered to Temporary Storage."""
    if frame is None:
        frame = utils.Frame_Handler.get_frame(grayscale=False)
    if not _temporary_reward_delivery_visible(frame):
        return False
    continue_position = _temporary_reward_continue_position(frame)
    if continue_position is None:
        raise RuntimeError("Temporary Storage delivery found without its green Continue button")

    utils.Input_Handler.click(*continue_position)
    if not _panel_cleared(lambda current: _temporary_reward_delivery_visible(current)
                          or _temporary_reward_continue_position(current) is not None):
        raise RuntimeError("Temporary Storage delivery did not close after Continue was clicked")
    utils.logger.info("Acknowledged item delivery to Temporary Storage")
    return True


def home_victory_claim_position(frame):
    """Find Claim Reward on a verified Home raid victory result."""
    if not _template_visible(frame, "home_victory_result_title", _HOME_VICTORY_BOUNDS):
        return None
    return _colored_template_position(
        frame, "home_victory_claim_reward", _HOME_VICTORY_CLAIM_BOUNDS,
        (60, 142, 0), (190, 255, 155),
    )


def _treasure_chest_visible(frame):
    for asset, bounds in (
        ("treasure_room_window", _TREASURE_WINDOW_BOUNDS),
        ("treasure_active_hammer", _TREASURE_HAMMER_BOUNDS),
    ):
        template = utils.Asset_Manager.misc_assets.get(asset)
        if template is None:
            return False
        section = utils.Frame_Handler.crop(frame, *bounds)
        if utils.Frame_Handler.locate(template, section, grayscale=False, thresh=0.96) == (None, None):
            return False
    return True


def dismiss_treasure_hunt_chest(frame=None):
    """Open the verified earned chest, then acknowledge a known delivered item."""
    if frame is None:
        frame = utils.Frame_Handler.get_frame(grayscale=False)
    if not _treasure_chest_visible(frame):
        return False

    def save_stage(current, filename):
        try:
            utils.Frame_Handler.save_frame(current, filename)
        except Exception as error:
            utils.logger.warning(f"Could not save Treasure Hunt screen: {error}")

    save_stage(frame, "treasure_chest_before.png")
    for attempt in range(4):
        if not _treasure_chest_visible(frame):
            break
        utils.Input_Handler.click(0.5, 800 / 1080)
        time.sleep(2)
        for _ in range(6):
            frame = utils.Frame_Handler.get_frame(grayscale=False)
            if (_treasure_chest_visible(frame) or _temporary_reward_delivery_visible(frame)
                    or utils.in_home_base(frame) or utils.in_builder_base(frame)):
                break
            time.sleep(0.35)
        save_stage(frame, f"treasure_chest_stage_{attempt + 1}.png")

    if _temporary_reward_delivery_visible(frame):
        dismiss_delivered_temporary_reward(frame)
        frame = utils.Frame_Handler.get_frame(grayscale=False)
    if utils.in_home_base(frame) or utils.in_builder_base(frame):
        utils.logger.info("Opened earned Treasure Hunt chest and returned to the village")
        return True
    save_stage(frame, "treasure_chest_unrecognized_reveal.png")
    utils.logger.warning("Treasure Hunt reached an unrecognized reveal; no further input requested")
    return False
