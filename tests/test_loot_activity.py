from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
import activity_status
import builder_loot
from recovery import VillageProfile, using_village
import utils


def snapshot(gold, elixir, *, capped=False):
    return {"verified": True, "balances": {"gold": gold, "elixir": elixir, "gems": 10},
            "cap_suspected": {"gold": capped, "elixir": False}}


class LootActivityTests(unittest.TestCase):
    def record(self, *, capped=False, account="Primary"):
        with TemporaryDirectory() as folder, \
                patch.object(utils, "DEBUG_DIR", Path(folder)), \
                patch.object(utils, "logger", Mock()), \
                patch.object(activity_status, "report_activity") as report:
            if account:
                with using_village(VillageProfile(account, 5)):
                    result = builder_loot.runtime_credit_record(
                        "builder_attack_credit", snapshot(100, 200), snapshot(170, 250, capped=capped))
            else:
                result = builder_loot.runtime_credit_record(
                    "builder_attack_credit", snapshot(100, 200), snapshot(170, 250))
        return result, report

    def test_only_verified_stored_credit_is_sent_with_its_account_and_deduplication_id(self):
        result, report = self.record()
        self.assertTrue(result["verified"])
        observed = report.call_args.kwargs
        self.assertEqual(observed["account"], "Primary")
        self.assertEqual((observed["loot"]["gold"], observed["loot"]["elixir"]), (70, 50))
        self.assertEqual(observed["loot"]["event_id"], f"builder_attack_credit:{result['time_utc']}")
        activity_status.validate_update(observed)

    def test_storage_cap_reports_unknown_credit_without_fake_zeroes(self):
        result, report = self.record(capped=True)
        self.assertFalse(result["verified"])
        observed = report.call_args.kwargs["loot"]
        self.assertFalse(observed["verified"])
        self.assertNotIn("gold", observed)
        self.assertNotIn("elixir", observed)

    def test_unattributed_observation_cannot_pollute_another_accounts_totals(self):
        _, report = self.record(account=None)
        report.assert_not_called()


if __name__ == "__main__":
    unittest.main()
