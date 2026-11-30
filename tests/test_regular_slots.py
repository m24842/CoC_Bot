"""A temporary paid helper must never authorize a regular upgrade."""

from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from upgrader import Upgrader


class RegularSlotCounterTests(unittest.TestCase):
    def test_temporary_builder_is_subtracted_from_available_count(self):
        for counter, permanent, expected in (
            ("0/6", 5, 0), ("1/6", 5, 0), ("6/6", 5, 5),
            ("0/7", 6, 0), ("1/7", 6, 0), ("7/7", 6, 6),
        ):
            with self.subTest(counter=counter, permanent=permanent):
                self.assertEqual(Upgrader._regular_available_slots(counter, permanent), expected)

    def test_temporary_researcher_does_not_make_the_regular_lab_available(self):
        self.assertEqual(Upgrader._regular_available_slots("0/2", 1), 0)
        self.assertEqual(Upgrader._regular_available_slots("1/2", 1), 0)
        self.assertEqual(Upgrader._regular_available_slots("2/2", 1), 1)

    def test_counters_without_a_temporary_helper_keep_the_available_count(self):
        for counter, permanent, expected in (
            ("0/5", 5, 0), ("3/5", 5, 3), ("5/5", 5, 5),
            ("0/6", 6, 0), ("6/6", 6, 6), ("0/1", 1, 0), ("1/1", 1, 1),
        ):
            with self.subTest(counter=counter, permanent=permanent):
                self.assertEqual(Upgrader._regular_available_slots(counter, permanent), expected)

    def test_ambiguous_unknown_or_impossible_totals_fail_closed(self):
        for counter, permanent in (
            ("", 5), ("not a counter", 5), ("1/11", 5), ("12/2", 1),
            ("9/5", 5), ("6/4", 5), ("1/8", 6), ("2/1", 1), ("0/3", 1),
        ):
            with self.subTest(counter=counter, permanent=permanent):
                with self.assertRaises(ValueError):
                    Upgrader._regular_available_slots(counter, permanent)


if __name__ == "__main__":
    unittest.main()
