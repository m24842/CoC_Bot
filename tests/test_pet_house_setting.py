"""Test GUI task defaults without local configuration or a running bot."""

import importlib.util
from pathlib import Path
import sys
from types import ModuleType
import unittest
from unittest.mock import Mock, patch


SERVER_PATH = Path(__file__).resolve().parents[1] / "src" / "gui_server" / "gui_server.py"
SERVER_SOURCE = SERVER_PATH.read_text(encoding="utf-8")


def load_server():
    config = ModuleType("configs")
    for flag in ("UPGRADE_HEROES", "UPGRADE_HOME_BASE", "UPGRADE_BUILDER_BASE",
                 "UPGRADE_HOME_LAB", "UPGRADE_PETS", "UPGRADE_BUILDER_LAB",
                 "ATTACK_HOME_BASE", "ATTACK_BUILDER_BASE", "ASSIGN_LAB_ASSISTANT",
                 "ASSIGN_BUILDER_APPRENTICE"):
        setattr(config, flag, True)
    config.INSTANCE_IDS = ["main"]
    config.WEB_APP_URL = ""
    spec = importlib.util.spec_from_file_location("pet_setting_gui_server", SERVER_PATH)
    server = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, {spec.name: server, "configs": config}), \
            patch.object(sys, "path", list(sys.path)):
        exec(compile(SERVER_SOURCE, str(SERVER_PATH), "exec"), server.__dict__)
    server.app.config["TESTING"] = True
    return server


class PetHouseSettingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = load_server()

    def setUp(self):
        self.server.instances.clear()
        self.server.bot_pipe = Mock()
        self.client = self.server.app.test_client()

    def start_instance(self, pets_enabled):
        with patch.object(self.server, "UPGRADE_PETS", pets_enabled):
            response = self.client.post("/instance_action", json={"action": "start", "id": "main"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json, 1)
        return self.client.get("/instances/main/exclude").json["exclusions"]

    def test_disabling_pets_initializes_pet_house_exclusion(self):
        self.assertEqual(self.start_instance(False), ["pet_house"])

    def test_enabled_defaults_leave_every_task_enabled(self):
        self.assertEqual(self.start_instance(True), [])

    def test_other_disabled_task_defaults_are_preserved(self):
        with patch.object(self.server, "UPGRADE_HEROES", False), \
                patch.object(self.server, "ATTACK_BUILDER_BASE", False):
            self.assertEqual(self.start_instance(False), ["builder_attacks", "heroes", "pet_house"])

    def test_explicit_pet_house_toggles_override_the_initial_setting(self):
        self.start_instance(False)
        response = self.client.post("/instances/main/exclude", json={"action": "remove", "item": "pet_house"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["exclusions"], [])
        response = self.client.post("/instances/main/exclude", json={"action": "add", "item": "pet_house"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["exclusions"], ["pet_house"])
        self.server.bot_pipe.send.assert_called_once_with({"action": "start", "id": "main"})


if __name__ == "__main__":
    unittest.main()
