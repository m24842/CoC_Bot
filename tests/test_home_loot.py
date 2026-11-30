from contextlib import ExitStack
from copy import deepcopy
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import cv2

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import home_loot
import recovery
import utils


BALANCES = {"gold": 8113600, "elixir": 6304071, "dark_elixir": 198198, "gems": 1244}


def fixture(name="single-upgrade-result.png"):
    frame = cv2.imread(str(ROOT / "tests" / "fixtures" / name))
    if frame is None:
        raise AssertionError("Missing rendered Home HUD fixture")
    return cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)


def ocr_results(balances=BALANCES):
    return [([], str(balances[resource]), .98) for resource in home_loot.ROIS for _ in range(2)]


def reader_for(*readings):
    return SimpleNamespace(recognize=Mock(side_effect=[[row] for values in readings for row in ocr_results(values)]))


def snapshot(identity="pass", observation="before", delta=0):
    return {"verified": True, "identity_verified": True, "stable_reads": 2,
            "account": "PrimaryVillage", "context_id": identity, "observation_id": observation,
            "balances": {r: value + (delta if r != "gems" else 0) for r, value in BALANCES.items()},
            "confidence": {r: .98 for r in BALANCES}, "home_hud_confidence": .99,
            "cap_suspected": {r: False for r in home_loot.RESOURCES}}


class HomeHudLootTests(unittest.TestCase):
    def test_observed_home_number_regions_read_all_four_complete_numbers(self):
        reader = reader_for(BALANCES)
        result = home_loot.read_home_hud(fixture(), reader, utils.Asset_Manager.upgrader_assets["home_gold"])
        self.assertEqual(result["balances"], BALANCES)
        self.assertEqual(result["cap_suspected"], {r: False for r in home_loot.RESOURCES})
        self.assertEqual(reader.recognize.call_count, 8)
        self.assertGreater(result["home_hud_confidence"], .99)
        for call in reader.recognize.call_args_list:
            self.assertEqual(call.kwargs["allowlist"], "0123456789")
            self.assertEqual(call.kwargs["detail"], 1)

    def test_wrong_village_dimmed_hud_and_missing_coin_never_reach_ocr(self):
        missing_coin = fixture()
        missing_coin[20:100, 1830:1920] = 0
        for frame in (fixture("home-resource-20261121-230342.png"),
                      fixture("home-resource-20261121-230039.png"),
                      (fixture() * .65).astype("uint8"), missing_coin):
            reader = reader_for(BALANCES)
            with self.subTest(frame=frame.shape), self.assertRaises(ValueError):
                home_loot.read_home_hud(frame, reader, utils.Asset_Manager.upgrader_assets["home_gold"])
            reader.recognize.assert_not_called()

    def test_low_ambiguous_incomplete_or_disagreeing_ocr_cannot_supply_amounts(self):
        for responses in (
            [[([], "8113600", .8)]] * 3,
            [[([], "8113600", .98)], [([], "8113601", .98)]],
            [[([], "113600", .98)]],
            [[([], "8113600", float("nan"))]],
            [[([], "8113600", .98), ([], "0", .99)]],
        ):
            with self.subTest(responses=responses), self.assertRaises(ValueError):
                home_loot.read_home_hud(fixture(), SimpleNamespace(recognize=Mock(side_effect=responses)),
                                        utils.Asset_Manager.upgrader_assets["home_gold"])


class HomeCreditTests(unittest.TestCase):
    def test_only_proven_nonnegative_net_stored_gains_get_numbers_and_stable_event_id(self):
        before, after = snapshot(), snapshot(observation="after", delta=500)
        record = home_loot.credit_record(before, after)
        self.assertTrue(record["verified"])
        self.assertEqual({r: record[r] for r in home_loot.RESOURCES}, {r: 500 for r in home_loot.RESOURCES})
        self.assertEqual(record["event_id"], home_loot.credit_record(before, after)["event_id"])

    def test_caps_gem_changes_account_changes_and_negative_deltas_stay_unknown(self):
        base = snapshot(observation="after", delta=10)
        variants = []
        for resource in home_loot.RESOURCES:
            capped = deepcopy(base)
            capped["cap_suspected"][resource] = True
            variants.append(capped)
        for field, value in (("account", "SecondVillage"), ("context_id", "another-pass"), ("verified", False)):
            changed = deepcopy(base)
            changed[field] = value
            variants.append(changed)
        for resource, value in (("gems", 1243), ("dark_elixir", 198197)):
            changed = deepcopy(base)
            changed["balances"][resource] = value
            variants.append(changed)
        bad_confidence = deepcopy(base)
        bad_confidence["confidence"]["gold"] = .1
        variants += [bad_confidence, None]
        for after in variants:
            with self.subTest(after=after):
                record = home_loot.credit_record(snapshot(), after)
                self.assertFalse(record["verified"])
                self.assertFalse(set(home_loot.RESOURCES) & set(record))


class HomeRuntimeLootTests(unittest.TestCase):
    def test_two_stable_frames_require_the_same_named_identity_without_external_ocr(self):
        reader = reader_for(BALANCES, BALANCES)
        handler = SimpleNamespace(reader=reader, get_text=Mock(), local_ocr=Mock(), external_ocr=Mock())
        with recovery.using_village(recovery.VillageProfile("PrimaryVillage", 5)), \
                patch.object(utils, "OCR_Handler", handler), \
                patch.object(utils.Frame_Handler, "get_frame", return_value=fixture()) as capture, \
                patch.object(recovery, "verify_village", return_value=True) as verify, patch("time.sleep"):
            observed = home_loot.runtime_snapshot("before")
        self.assertTrue(observed["verified"])
        self.assertEqual(capture.call_count, 2)
        self.assertEqual(observed["account"], "PrimaryVillage")
        self.assertEqual(observed["balances"], BALANCES)
        self.assertTrue(all(c.kwargs["expected_name"] == "PrimaryVillage" for c in verify.call_args_list))
        for untouched in (handler.get_text, handler.local_ocr, handler.external_ocr):
            untouched.assert_not_called()

    def test_missing_reader_never_initializes_ocr_and_reports_unknown_without_captures(self):
        handler = SimpleNamespace(get_text=Mock(), local_ocr=Mock(), external_ocr=Mock())
        with recovery.using_village(recovery.VillageProfile("PrimaryVillage", 5)), \
                patch.object(utils, "OCR_Handler", handler), \
                patch.object(utils.Frame_Handler, "get_frame") as capture:
            observed = home_loot.runtime_snapshot("before")
        self.assertFalse(observed["verified"])
        capture.assert_not_called()
        for untouched in (handler.get_text, handler.local_ocr, handler.external_ocr):
            untouched.assert_not_called()

    def test_unnamed_context_or_failed_name_verification_cannot_authorize_a_snapshot(self):
        for profile, name_verified in ((recovery.VillageProfile("", 5), True),
                                       (recovery.VillageProfile("PrimaryVillage", 5), False)):
            reader = reader_for(BALANCES)
            with recovery.using_village(profile), patch.object(utils, "OCR_Handler", SimpleNamespace(reader=reader)), \
                    patch.object(utils.Frame_Handler, "get_frame", return_value=fixture()), \
                    patch.object(recovery, "verify_village", return_value=name_verified):
                observed = home_loot.runtime_snapshot("before")
            self.assertFalse(observed["verified"])
            reader.recognize.assert_not_called()

    def test_unstable_balances_stop_after_three_frames(self):
        readings = [{**BALANCES, "gold": BALANCES["gold"] + i} for i in range(3)]
        with recovery.using_village(recovery.VillageProfile("PrimaryVillage", 5)), \
                patch.object(utils, "OCR_Handler", SimpleNamespace(reader=reader_for(*readings))), \
                patch.object(utils.Frame_Handler, "get_frame", return_value=fixture()) as capture, \
                patch.object(recovery, "verify_village", return_value=True), patch("time.sleep"):
            observed = home_loot.runtime_snapshot("before")
        self.assertFalse(observed["verified"])
        self.assertEqual(capture.call_count, 3)

    def test_dashboard_receives_verified_numbers_or_explicit_unknown_only(self):
        for valid in (True, False):
            with recovery.using_village(recovery.VillageProfile("PrimaryVillage", 5)), \
                    patch("activity_status.report_activity") as report:
                _, context = home_loot._active_identity()
                before = snapshot(identity=context) if valid else None
                after = snapshot(identity=context, observation="after", delta=100) if valid else None
                record = home_loot.runtime_credit_record(before, after)
            event = report.call_args.kwargs
            self.assertEqual(event["account"], "PrimaryVillage")
            self.assertEqual(event["loot"]["verified"], valid)
            self.assertEqual(record["verified"], valid)
            if valid:
                self.assertEqual(event["loot"]["gold"], 100)
                self.assertTrue(event["loot"]["event_id"])
            else:
                self.assertFalse(set(home_loot.RESOURCES) & set(event["loot"]))


if __name__ == "__main__":
    unittest.main()
