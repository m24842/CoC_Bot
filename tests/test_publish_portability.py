"""Exercise fresh configuration and portable executable/state discovery offline."""

import importlib.util
import json
import os
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch


PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / "src"))

import emulator_recovery
import task_mode


def load_file(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class FreshConfigurationTests(unittest.TestCase):
    def test_template_can_configure_single_account_without_private_settings(self):
        import recovery

        template = load_file("portable_template", PROJECT / "src" / "configs.template.py")
        with patch.object(recovery, "configs", template):
            profiles = recovery.configured_villages()
            self.assertEqual(len(profiles), 1)
            self.assertEqual(profiles[0].name, "")
            self.assertEqual(recovery.active_home_builders(), profiles[0].permanent_home_builders)
            self.assertGreater(profiles[0].permanent_home_builders, 0)


class BundledResourceTests(unittest.TestCase):
    def test_builder_fullness_uses_the_extracted_application_assets(self):
        import cv2

        module = load_file("bundled_builder_resources", PROJECT / "src" / "builder_resources.py")
        frame = cv2.imread(str(PROJECT / "tests" / "fixtures" / "home-resource-20261121-230342.png"))
        self.assertIsNotNone(frame)
        frame = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        with TemporaryDirectory() as folder:
            bundle = Path(folder) / "extracted"
            target = bundle / "assets" / "upgrader" / "builder_gold.png"
            target.parent.mkdir(parents=True)
            shutil.copyfile(PROJECT / "assets" / "upgrader" / "builder_gold.png", target)
            with patch.object(sys, "_MEIPASS", str(bundle), create=True), \
                    patch.object(module, "__file__", str(bundle / "builder_resources.py")):
                self.assertEqual(module.read_builder_resource_state(frame),
                                 {"gold": True, "elixir": True})


class RecoveryDiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.folder = TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.root = Path(self.folder.name)
        self.player = self.root / "install" / "HD-Player.exe"
        self.player.parent.mkdir()
        self.player.touch()
        self.builtin_adb = self.player.parent / "HD-Adb.exe"
        self.builtin_adb.touch()
        data = self.root / "data" / "BlueStacks_nxt"
        data.mkdir(parents=True)
        (data / "bluestacks.conf").write_text(
            'bst.instance.Pie64.display_name="example"\n'
            'bst.instance.Pie64.adb_port="5555"\n', encoding="utf-8")
        environment = patch.dict(os.environ, {"ProgramData": str(data.parent)})
        environment.start()
        self.addCleanup(environment.stop)

    def make_recovery(self, adb_directory="", path_adb=None):
        config = SimpleNamespace(BLUESTACKS_BIN_PATH=str(self.player), ADB_ABS_DIR=adb_directory)
        with patch.object(emulator_recovery.shutil, "which", return_value=path_adb):
            return emulator_recovery.BlueStacksRecovery("example", config)

    def test_empty_adb_directory_uses_path_without_a_cwd_dependency(self):
        executable = self.root / "platform-tools" / "adb.exe"
        executable.parent.mkdir()
        executable.touch()
        self.assertEqual(self.make_recovery(path_adb=str(executable)).adb, executable.resolve())

    def test_bundled_bluestacks_adb_is_a_fallback_when_path_is_empty(self):
        self.assertEqual(self.make_recovery().adb, self.builtin_adb.resolve())

    def test_explicit_adb_directory_takes_precedence(self):
        directory = self.root / "chosen-adb"
        directory.mkdir()
        executable = directory / "adb.exe"
        executable.touch()
        self.assertEqual(self.make_recovery(str(directory), "unrelated-adb").adb, executable.resolve())

    def test_unrelated_or_inaccessible_players_never_mask_verified_instance(self):
        recovery = self.make_recovery()

        def player(executable, args):
            return SimpleNamespace(info={"name": "HD-Player.exe", "exe": executable, "cmdline": args},
                                   terminate=Mock())

        unknown = player(None, None)
        unrelated = player(str(self.root / "other" / "HD-Player.exe"), None)
        missing_args = player(str(self.player), None)
        other_instance = player(str(self.player), [str(self.player), "--instance", "Other"])
        target = player(str(self.player), [str(self.player), "--instance", "Pie64"])
        processes = [unknown, unrelated, missing_args, other_instance, target]
        with patch.object(emulator_recovery.psutil, "process_iter", return_value=processes):
            self.assertIs(recovery._player_process(), target)
        for process in processes:
            process.terminate.assert_not_called()

    def test_healthy_guest_is_usable_without_access_to_windows_process(self):
        recovery = self.make_recovery()
        with patch.object(recovery, "_player_process", return_value=None), \
                patch.object(recovery, "_port_open", return_value=True), \
                patch.object(recovery, "_adb_output", side_effect=[
                    "device", "1", "package:com.supercell.clashofclans"]), \
                patch.object(emulator_recovery.subprocess, "Popen") as launch:
            self.assertTrue(recovery.ready(lambda: True))
        launch.assert_not_called()

    def test_executable_path_alias_still_identifies_the_same_instance(self):
        recovery = self.make_recovery()
        alias_directory = self.player.parent / "path-alias"
        alias_directory.mkdir()
        alias = str(alias_directory / ".." / self.player.name)
        self.assertNotEqual(os.path.normcase(alias), os.path.normcase(str(recovery.player)))
        target = SimpleNamespace(info={
            "name": "HD-Player.exe", "exe": alias,
            "cmdline": [alias, "--instance", "Pie64"],
        }, terminate=Mock())
        with patch.object(emulator_recovery.psutil, "process_iter", return_value=[target]):
            self.assertIs(recovery._player_process(), target)
        target.terminate.assert_not_called()

    def test_inaccessible_executable_identity_does_not_authorize_process_control(self):
        recovery = self.make_recovery()
        target = SimpleNamespace(info={
            "name": "HD-Player.exe", "exe": str(self.player),
            "cmdline": [str(self.player), "--instance", "Pie64"],
        }, terminate=Mock())
        with patch.object(emulator_recovery.psutil, "process_iter", return_value=[target]), \
                patch.object(emulator_recovery.os.path, "samefile", side_effect=PermissionError):
            self.assertIsNone(recovery._player_process())
        target.terminate.assert_not_called()

    def test_unverified_guest_does_not_restart_an_unknown_process(self):
        recovery = self.make_recovery()
        with patch.object(recovery, "_player_process", return_value=None), \
                patch.object(recovery, "_port_open", return_value=True), \
                patch.object(recovery, "_adb_output", side_effect=["device", "0"]), \
                patch.object(emulator_recovery.subprocess, "Popen") as launch:
            self.assertFalse(recovery.ready(lambda: True))
        launch.assert_not_called()


class StateLocationTests(unittest.TestCase):
    def test_missing_default_plan_does_not_consume_sibling_workspace_state(self):
        with TemporaryDirectory() as folder, \
                patch.object(task_mode, "PLAN_PATH", Path(folder) / "app-data" / "plan.json"), \
                patch.dict(os.environ, {"COC_BOT_ATTACK_MODE_PLAN": ""}):
            self.assertIsNone(task_mode.tick())
            self.assertEqual(task_mode.next_delay(20), 20)

    def test_environment_and_explicit_paths_support_existing_external_plans(self):
        with TemporaryDirectory() as folder:
            selected = Path(folder) / "existing-plan.json"
            selected.write_text(json.dumps({"status": "restored"}), encoding="utf-8")
            another = Path(folder) / "other-plan.json"
            another.write_text(json.dumps({"status": "failed"}), encoding="utf-8")
            with patch.dict(os.environ, {"COC_BOT_ATTACK_MODE_PLAN": str(selected)}):
                self.assertEqual(task_mode.tick(), "restored")
                self.assertEqual(task_mode.next_delay(20), 20)
                self.assertEqual(task_mode.tick(another), "failed")


class LiveViewDiscoveryTests(unittest.TestCase):
    def test_path_adb_is_found_and_missing_explicit_path_does_not_fall_back(self):
        viewer = load_file("portable_viewer", PROJECT / "scripts" / "adb_live_view.py")
        with TemporaryDirectory() as folder:
            executable = Path(folder) / "adb.exe"
            executable.touch()
            with patch.object(viewer.shutil, "which", return_value=str(executable)):
                self.assertEqual(viewer.resolve_adb(), executable.resolve())
                with self.assertRaises(FileNotFoundError):
                    viewer.resolve_adb(Path(folder) / "missing-adb.exe")
            with patch.object(viewer.shutil, "which", return_value=None):
                with self.assertRaisesRegex(FileNotFoundError, "PATH"):
                    viewer.resolve_adb()


if __name__ == "__main__":
    unittest.main()
