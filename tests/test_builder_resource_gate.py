from contextlib import ExitStack, contextmanager
from itertools import cycle
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import numpy as np


PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / "src"))

import coc_bot
import recovery


FULL = {"gold": True, "elixir": True}
PARTIAL = {"gold": True, "elixir": False}
FRAME = np.zeros((1080, 1920, 3), dtype=np.uint8)


@contextmanager
def resource_reading(states, *, builder=True, identity=True):
    with ExitStack() as stack:
        stack.enter_context(patch.object(coc_bot.configs, "PAUSE_BUILDER_ATTACKS_WHEN_FULL", True, create=True))
        frames = stack.enter_context(patch.object(coc_bot.Frame_Handler, "get_frame", side_effect=lambda **kw: FRAME.copy()))
        reader = stack.enter_context(patch.object(coc_bot.builder_resources, "read_builder_resource_state", side_effect=states))
        stack.enter_context(patch.object(coc_bot.Frame_Handler, "save_frame"))
        stack.enter_context(patch.object(coc_bot.Frame_Handler, "screenshot"))
        stack.enter_context(patch.object(coc_bot, "in_builder_base", return_value=builder))
        stack.enter_context(patch.object(recovery, "verify_village", return_value=identity))
        stack.enter_context(patch("time.sleep"))
        yield frames, reader


@contextmanager
def village_pass(bot, builder_results=None, *, home_available=True, home_attacks=True):
    """Exercise actual pass ordering without settings, device input, or files."""
    events = []
    exclusions = {"pet_house"}
    if not home_attacks:
        exclusions.add("home_attacks")
    with ExitStack() as stack:
        stack.enter_context(patch.object(coc_bot.configs, "PAUSE_BUILDER_ATTACKS_WHEN_FULL", True, create=True))
        stack.enter_context(patch.object(coc_bot, "advance_task_mode"))
        settings = stack.enter_context(patch.object(coc_bot.Task_Handler, "get_exclusions", return_value=exclusions))
        stack.enter_context(patch.object(coc_bot.Task_Handler, "excluded", side_effect=lambda key, **kw: key in exclusions))
        stack.enter_context(patch.object(coc_bot, "to_home_base"))
        stack.enter_context(patch.object(coc_bot, "to_builder_base"))
        stack.enter_context(patch.object(coc_bot, "dismiss_cosmetics_shop", return_value=False))
        stack.enter_context(patch.object(coc_bot, "in_home_base", return_value=True))
        stack.enter_context(patch.object(coc_bot, "in_builder_base", return_value=True))
        stack.enter_context(patch.object(recovery, "verify_village", return_value=True))
        stack.enter_context(patch.object(coc_bot.Frame_Handler, "get_frame", side_effect=lambda **kw: FRAME.copy()))
        stack.enter_context(patch.object(coc_bot.Frame_Handler, "save_frame"))
        stack.enter_context(patch.object(coc_bot.Frame_Handler, "screenshot"))
        stack.enter_context(patch.object(bot, "_recover_builder_editor", side_effect=lambda: events.append("editor")))
        stack.enter_context(patch.object(bot.upgrader, "collect_builder_attack_elixir", side_effect=lambda: events.append("builder_collect")))
        home_upgrade = stack.enter_context(patch.object(bot.upgrader, "run_home_base", side_effect=lambda *a, **kw: events.append("home_upgrade")))
        builder_upgrade = stack.enter_context(patch.object(bot.upgrader, "run_builder_base", side_effect=lambda *a, **kw: events.append("builder_upgrade")))
        home_attack = stack.enter_context(patch.object(bot.attacker, "run_home_base", side_effect=lambda *a, **kw: events.append("home_attack")))
        builder_attack = stack.enter_context(patch.object(bot.attacker, "run_builder_base", side_effect=lambda *a, **kw: events.append("builder_attack")))
        stack.enter_context(patch.object(bot, "_home_attack_resources_available", return_value=home_available))
        stack.enter_context(patch("time.sleep"))
        if builder_results is not None:
            results = iter(builder_results)

            def gate():
                events.append("builder_gate")
                return next(results)

            stack.enter_context(patch.object(bot, "_builder_attack_resources_available", side_effect=gate))
        yield events, home_upgrade, builder_upgrade, home_attack, builder_attack, settings


class BuilderResourceGateTest(unittest.TestCase):
    def test_both_builder_stores_full_block_after_two_fresh_reads(self):
        with resource_reading([FULL.copy(), FULL.copy()]) as (frames, reader):
            self.assertFalse(coc_bot.CoC_Bot()._builder_attack_resources_available())
        self.assertGreaterEqual(frames.call_count, 2)
        self.assertEqual(reader.call_count, 2)
        self.assertTrue(all(not call.kwargs.get("use_cached", False) for call in frames.call_args_list))

    def test_space_in_either_builder_store_allows_attack(self):
        for state in (PARTIAL, {"gold": False, "elixir": True}):
            with self.subTest(state=state), resource_reading([state.copy(), state.copy()]) as (_, reader):
                self.assertTrue(coc_bot.CoC_Bot()._builder_attack_resources_available())
            self.assertEqual(reader.call_count, 2)

    def test_unreadable_builder_resources_block_attack(self):
        with resource_reading(ValueError("Builder HUD unreadable")):
            self.assertFalse(coc_bot.CoC_Bot()._builder_attack_resources_available())

    def test_wrong_location_or_identity_never_reads_builder_resources(self):
        for builder, identity in ((False, True), (True, False)):
            with self.subTest(builder=builder, identity=identity), resource_reading(cycle([PARTIAL]), builder=builder, identity=identity) as (_, reader):
                self.assertFalse(coc_bot.CoC_Bot()._builder_attack_resources_available())
            reader.assert_not_called()

    def test_unstable_builder_fullness_does_not_authorize_raid(self):
        with resource_reading(cycle([FULL, PARTIAL])):
            self.assertFalse(coc_bot.CoC_Bot()._builder_attack_resources_available())

    def test_full_builder_stores_keep_upgrades_and_home_attack_running(self):
        bot = coc_bot.CoC_Bot()
        with village_pass(bot, [False]) as (events, home_upgrade, builder_upgrade, home_attack, builder_attack, _):
            self.assertTrue(bot._run_village_pass(lambda: None))
        home_upgrade.assert_called_once()
        builder_upgrade.assert_called_once()
        home_attack.assert_called_once()
        builder_attack.assert_not_called()
        self.assertLess(events.index("builder_collect"), events.index("builder_upgrade"))
        self.assertLess(events.index("builder_upgrade"), events.index("builder_gate"))
        self.assertLess(max(i for i, event in enumerate(events) if event == "editor"), events.index("builder_gate"))

    def test_partial_builder_store_resumes_on_later_pass(self):
        bot = coc_bot.CoC_Bot()
        with village_pass(bot, [False, True], home_attacks=False) as (_, _, builder_upgrade, home_attack, builder_attack, settings):
            self.assertTrue(bot._run_village_pass(lambda: None))
            self.assertTrue(bot._run_village_pass(lambda: None))
        self.assertEqual(builder_upgrade.call_count, 2)
        self.assertEqual(settings.call_count, 2)
        home_attack.assert_not_called()
        builder_attack.assert_called_once()

    def test_full_home_stores_do_not_block_builder_attack_with_space(self):
        bot = coc_bot.CoC_Bot()
        with village_pass(bot, [True], home_available=False) as (events, _, builder_upgrade, home_attack, builder_attack, _):
            self.assertTrue(bot._run_village_pass(lambda: None))
        home_attack.assert_not_called()
        builder_upgrade.assert_called_once()
        builder_attack.assert_called_once()
        self.assertLess(events.index("builder_upgrade"), events.index("builder_gate"))
        self.assertLess(events.index("builder_gate"), events.index("builder_attack"))

    def test_unreadable_builder_stores_skip_only_builder_raid(self):
        bot = coc_bot.CoC_Bot()
        with village_pass(bot) as (_, _, builder_upgrade, home_attack, builder_attack, _), \
                patch.object(coc_bot.builder_resources, "read_builder_resource_state", side_effect=ValueError("unreadable")):
            self.assertTrue(bot._run_village_pass(lambda: None))
        home_attack.assert_called_once()
        builder_upgrade.assert_called_once()
        builder_attack.assert_not_called()
