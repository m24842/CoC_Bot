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


FULL = {"gold": True, "elixir": True, "dark_elixir": True}
PARTIAL = {"gold": True, "elixir": True, "dark_elixir": False}
FRAME = np.zeros((1080, 1920, 3), dtype=np.uint8)


@contextmanager
def resource_reading(states, *, home=True, identity=True):
    """Isolate every screenshot/identity read from the emulator."""
    with ExitStack() as stack:
        stack.enter_context(patch.object(coc_bot.configs, "PAUSE_HOME_ATTACKS_WHEN_FULL", True, create=True))
        frames = stack.enter_context(patch.object(coc_bot.Frame_Handler, "get_frame", side_effect=lambda **kw: FRAME.copy()))
        reader = stack.enter_context(patch.object(coc_bot.home_resources, "read_home_resource_state", side_effect=states))
        stack.enter_context(patch.object(coc_bot.Frame_Handler, "save_frame"))
        stack.enter_context(patch.object(coc_bot.Frame_Handler, "screenshot"))
        stack.enter_context(patch.object(coc_bot, "in_home_base", return_value=home))
        stack.enter_context(patch.object(recovery, "verify_village", return_value=identity))
        stack.enter_context(patch("time.sleep"))
        yield frames, reader


@contextmanager
def village_pass(bot, gate_results=None, *, builder_upgrades=False):
    """Run the real pass ordering with all game input and settings mocked."""
    events = []
    exclusions = {"pet_house", "builder_attacks"}
    if not builder_upgrades:
        exclusions.update({"builder_base", "builder_lab"})
    with ExitStack() as stack:
        stack.enter_context(patch.object(coc_bot.configs, "PAUSE_HOME_ATTACKS_WHEN_FULL", True, create=True))
        stack.enter_context(patch.object(coc_bot, "advance_task_mode"))
        settings = stack.enter_context(patch.object(coc_bot.Task_Handler, "get_exclusions", return_value=exclusions))
        stack.enter_context(patch.object(coc_bot.Task_Handler, "excluded", side_effect=lambda key, **kw: key in exclusions))
        stack.enter_context(patch.object(coc_bot, "to_home_base"))
        stack.enter_context(patch.object(coc_bot, "to_builder_base"))
        stack.enter_context(patch.object(coc_bot, "dismiss_cosmetics_shop", return_value=False))
        stack.enter_context(patch.object(coc_bot, "in_home_base", return_value=True))
        stack.enter_context(patch.object(coc_bot, "in_builder_base", return_value=True))
        stack.enter_context(patch.object(recovery, "verify_village", return_value=True))
        stack.enter_context(patch.object(coc_bot.Frame_Handler, "get_frame", return_value=FRAME))
        stack.enter_context(patch.object(coc_bot.Frame_Handler, "save_frame"))
        stack.enter_context(patch.object(coc_bot.Frame_Handler, "screenshot"))
        stack.enter_context(patch.object(bot, "_recover_builder_editor"))
        stack.enter_context(patch.object(bot.upgrader, "collect_builder_attack_elixir"))
        home_upgrade = stack.enter_context(patch.object(bot.upgrader, "run_home_base", side_effect=lambda *a, **kw: events.append("home_upgrade")))
        builder_upgrade = stack.enter_context(patch.object(bot.upgrader, "run_builder_base", side_effect=lambda *a, **kw: events.append("builder_upgrade")))
        attack = stack.enter_context(patch.object(bot.attacker, "run_home_base", side_effect=lambda *a, **kw: events.append("attack")))
        stack.enter_context(patch.object(bot.attacker, "run_builder_base"))
        stack.enter_context(patch("time.sleep"))
        if gate_results is not None:
            results = iter(gate_results)

            def gate():
                events.append("gate")
                return next(results)

            stack.enter_context(patch.object(bot, "_home_attack_resources_available", side_effect=gate))
        yield events, home_upgrade, builder_upgrade, attack, settings


class HomeResourceGateTest(unittest.TestCase):
    def test_all_three_full_blocks_attack_after_two_fresh_reads(self):
        bot = coc_bot.CoC_Bot()
        with resource_reading([FULL.copy(), FULL.copy()]) as (frames, reader):
            self.assertFalse(bot._home_attack_resources_available())
        self.assertGreaterEqual(frames.call_count, 2)
        self.assertEqual(reader.call_count, 2)
        self.assertTrue(all(not call.kwargs.get("use_cached", False) for call in frames.call_args_list))

    def test_one_or_two_full_resources_still_allow_attack(self):
        bot = coc_bot.CoC_Bot()
        for state in (
            {"gold": True, "elixir": False, "dark_elixir": False},
            PARTIAL,
        ):
            with self.subTest(state=state), resource_reading([state.copy(), state.copy()]) as (_, reader):
                self.assertTrue(bot._home_attack_resources_available())
            self.assertEqual(reader.call_count, 2)

    def test_unreadable_resource_state_blocks_attack(self):
        with resource_reading(ValueError("HUD cannot be read")):
            self.assertFalse(coc_bot.CoC_Bot()._home_attack_resources_available())

    def test_wrong_location_or_identity_never_reads_resource_state(self):
        for home, identity in ((False, True), (True, False)):
            with self.subTest(home=home, identity=identity), resource_reading(cycle([PARTIAL]), home=home, identity=identity) as (_, reader):
                self.assertFalse(coc_bot.CoC_Bot()._home_attack_resources_available())
            reader.assert_not_called()

    def test_unstable_fullness_does_not_authorize_a_raid(self):
        with resource_reading(cycle([FULL, PARTIAL])):
            self.assertFalse(coc_bot.CoC_Bot()._home_attack_resources_available())

    def test_full_storages_skip_raid_but_home_upgrades_still_run(self):
        bot = coc_bot.CoC_Bot()
        with village_pass(bot, [False]) as (events, upgrade, _, attack, _):
            self.assertTrue(bot._run_village_pass(lambda: None))
        self.assertEqual(events, ["home_upgrade", "gate"])
        upgrade.assert_called_once()
        attack.assert_not_called()

    def test_spending_can_enable_raid_in_same_upgrade_pass(self):
        bot = coc_bot.CoC_Bot()
        with village_pass(bot, [True]) as (events, _, _, attack, _):
            self.assertTrue(bot._run_village_pass(lambda: None))
        self.assertEqual(events, ["home_upgrade", "gate", "attack"])
        attack.assert_called_once()

    def test_later_partial_pass_resumes_without_changing_attack_setting(self):
        bot = coc_bot.CoC_Bot()
        with village_pass(bot, [False, True]) as (events, upgrade, _, attack, settings):
            self.assertTrue(bot._run_village_pass(lambda: None))
            self.assertTrue(bot._run_village_pass(lambda: None))
        self.assertEqual(events, ["home_upgrade", "gate", "home_upgrade", "gate", "attack"])
        self.assertEqual(upgrade.call_count, 2)
        self.assertEqual(settings.call_count, 2)
        attack.assert_called_once()

    def test_unknown_resource_reading_keeps_builder_upgrades_running(self):
        bot = coc_bot.CoC_Bot()
        with village_pass(bot, builder_upgrades=True) as (events, _, builder_upgrade, attack, _), \
                patch.object(coc_bot.home_resources, "read_home_resource_state", side_effect=ValueError("unreadable")):
            self.assertTrue(bot._run_village_pass(lambda: None))
        self.assertEqual(events, ["home_upgrade", "builder_upgrade"])
        builder_upgrade.assert_called_once()
        attack.assert_not_called()
