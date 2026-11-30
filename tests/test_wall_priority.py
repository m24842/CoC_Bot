from contextlib import ExitStack, contextmanager
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

import numpy as np


PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / "src"))

import home_resources
import recovery
import upgrader


FULL = {"gold": True, "elixir": True, "dark_elixir": True}
SPACE = {"gold": False, "elixir": True, "dark_elixir": True}


@contextmanager
def priority_observation(worker, states=None, *, home=True, identity=True,
                         builders=1, enabled=True, running=True, wall_result="wall"):
    """Isolate priority decisions from every emulator read and game action."""
    frames = [np.zeros((1080, 1920, 3), dtype=np.uint8),
              np.ones((1080, 1920, 3), dtype=np.uint8)]
    with ExitStack() as stack:
        stack.enter_context(patch.object(upgrader.configs, "PRIORITIZE_HOME_WALLS_WHEN_GOLD_FULL", enabled, create=True))
        stack.enter_context(patch.object(upgrader, "OPEN_HOME_BUILDERS", 0))
        capture = stack.enter_context(patch.object(upgrader.Frame_Handler, "get_frame", side_effect=frames))
        stack.enter_context(patch.object(upgrader.Frame_Handler, "save_frame"))
        stack.enter_context(patch.object(upgrader.Frame_Handler, "screenshot"))
        location = stack.enter_context(patch.object(upgrader, "in_home_base", return_value=home))
        verify = stack.enter_context(patch.object(recovery, "verify_village", return_value=identity))
        reader = stack.enter_context(patch.object(home_resources, "read_home_resource_state",
                                                  side_effect=states if states is not None else [FULL.copy(), FULL.copy()]))
        counter = stack.enter_context(patch.object(worker, "get_home_builders", return_value=builders))
        stack.enter_context(patch.object(upgrader, "running", return_value=running))
        wall = stack.enter_context(patch.object(worker, "home_specified_upgrade", return_value=wall_result))
        stack.enter_context(patch("time.sleep"))
        yield frames, capture, location, verify, reader, counter, wall


class FullGoldWallPriorityTests(unittest.TestCase):
    def test_two_fresh_verified_full_reads_authorize_only_one_gold_wall_attempt(self):
        worker = upgrader.Upgrader()
        with priority_observation(worker) as (frames, capture, location, verify, reader, counter, wall):
            worker._prioritize_full_gold_wall()
        self.assertEqual(capture.call_count, 2)
        self.assertTrue(all(not c.kwargs.get("use_cached", False) for c in capture.call_args_list))
        for mock in (location, verify, reader):
            self.assertEqual(mock.call_count, 2)
            for index, call in enumerate(mock.call_args_list):
                self.assertIs(call.args[0], frames[index])
        counter.assert_called_once_with(1)
        wall.assert_called_once_with("Wall")

    def test_partial_or_changing_gold_never_spends_on_priority_walls(self):
        for states in ([SPACE, SPACE], [FULL, SPACE], [SPACE, FULL]):
            with self.subTest(states=states):
                worker = upgrader.Upgrader()
                with priority_observation(worker, states) as (_, _, _, _, _, _, wall):
                    worker._prioritize_full_gold_wall()
                wall.assert_not_called()

    def test_full_gold_does_not_require_full_elixir_or_dark_elixir(self):
        worker = upgrader.Upgrader()
        state = {"gold": True, "elixir": False, "dark_elixir": False}
        with priority_observation(worker, [state.copy(), state.copy()]) as (_, _, _, _, _, _, wall):
            worker._prioritize_full_gold_wall()
        wall.assert_called_once_with("Wall")

    def test_unreadable_or_unverified_hud_never_authorizes_a_wall(self):
        for kwargs in ({"states": ValueError("HUD obscured")}, {"home": False}, {"identity": False}):
            with self.subTest(kwargs=kwargs):
                worker = upgrader.Upgrader()
                with priority_observation(worker, **kwargs) as (_, _, _, _, reader, _, wall):
                    worker._prioritize_full_gold_wall()
                wall.assert_not_called()
                if "home" in kwargs or "identity" in kwargs:
                    reader.assert_not_called()

    def test_reserved_builder_and_stop_requests_are_respected(self):
        for builders, reserve, running in ((0, 0, True), (1, 1, True), (1, 0, False)):
            with self.subTest(builders=builders, reserve=reserve, running=running):
                worker = upgrader.Upgrader()
                with priority_observation(worker, builders=builders, running=running) as (_, _, _, _, _, _, wall), \
                        patch.object(upgrader, "OPEN_HOME_BUILDERS", reserve):
                    worker._prioritize_full_gold_wall()
                wall.assert_not_called()

    def test_disabled_priority_does_not_capture_or_select_a_wall(self):
        worker = upgrader.Upgrader()
        with priority_observation(worker, enabled=False) as (_, capture, _, _, _, counter, wall):
            worker._prioritize_full_gold_wall()
        capture.assert_not_called()
        counter.assert_not_called()
        wall.assert_not_called()

    def test_cancellation_is_not_swallowed_by_priority_recovery(self):
        for error in (KeyboardInterrupt(), SystemExit()):
            with self.subTest(error=type(error).__name__):
                worker = upgrader.Upgrader()
                with priority_observation(worker) as (_, _, _, _, _, _, wall):
                    wall.side_effect = error
                    with self.assertRaises(type(error)):
                        worker._prioritize_full_gold_wall()


class HomeUpgradeOrderingTests(unittest.TestCase):
    def run_home_check(self, *, exclude_base=False, wall_error=None):
        worker = upgrader.Upgrader()
        events = []
        frame = np.zeros((1080, 1920, 3), dtype=np.uint8)

        def wall_attempt(name):
            self.assertEqual(name, "Wall")
            events.append("wall")
            if wall_error is not None:
                raise wall_error
            return "wall"

        def lab_check(*args):
            events.append("lab")
            return False  # Busy research must not prevent a normal building turn.

        with ExitStack() as stack:
            stack.enter_context(patch.object(upgrader.configs, "PRIORITIZE_HOME_WALLS_WHEN_GOLD_FULL", True, create=True))
            stack.enter_context(patch.object(upgrader, "OPEN_HOME_BUILDERS", 0))
            stack.enter_context(patch.object(upgrader, "MAX_UPGRADES_PER_CHECK", 1))
            stack.enter_context(patch.object(upgrader, "running", return_value=True))
            stack.enter_context(patch.object(upgrader.Input_Handler, "zoom"))
            stack.enter_context(patch.object(upgrader.Input_Handler, "swipe_down"))
            stack.enter_context(patch.object(upgrader.Frame_Handler, "get_frame", return_value=frame))
            stack.enter_context(patch.object(upgrader.Frame_Handler, "screenshot"))
            stack.enter_context(patch.object(upgrader.Frame_Handler, "save_frame"))
            stack.enter_context(patch.object(upgrader, "in_home_base", return_value=True))
            stack.enter_context(patch.object(recovery, "verify_village", return_value=True))
            stack.enter_context(patch.object(home_resources, "read_home_resource_state", return_value=FULL.copy()))
            stack.enter_context(patch.object(upgrader.Task_Handler, "excluded", return_value=True))
            stack.enter_context(patch.object(worker, "home_specified_upgrade", side_effect=wall_attempt))
            stack.enter_context(patch.object(worker, "home_lab_available", side_effect=lab_check))
            stack.enter_context(patch.object(worker, "get_home_builders", side_effect=[1, 1, 0]))
            stack.enter_context(patch.object(worker, "home_upgrade",
                                             side_effect=lambda **kw: events.append("building") or "barracks"))
            stack.enter_context(patch.object(upgrader, "send_notification"))
            stack.enter_context(patch("time.sleep"))
            worker.run_home_base(exclude_base=exclude_base, exclude_pet=True)
        return events

    def test_full_gold_wall_attempt_precedes_research_and_normal_building(self):
        self.assertEqual(self.run_home_check(), ["wall", "lab", "building"])

    def test_wall_failure_still_allows_research_and_normal_building(self):
        self.assertEqual(self.run_home_check(wall_error=RuntimeError("wall menu changed")),
                         ["wall", "lab", "building"])

    def test_excluded_buildings_also_exclude_walls_but_research_continues(self):
        self.assertEqual(self.run_home_check(exclude_base=True), ["lab"])


if __name__ == "__main__":
    unittest.main()
