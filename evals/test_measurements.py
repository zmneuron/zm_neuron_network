"""Check the same source against calibrated, scientific and published quantities."""
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from measurements import csv_statistic, verify_claim
from scientific_review import _value


class MeasurementChecks(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.path = self.root / "units.csv"
        self.source = dict(csv_ref="units.csv", column="current")
        self.table("group,current\nA,1e-12\nA,3e-12\nB,0\n")

    def table(self, data):
        self.path.write_text(data, encoding="utf-8")

    def statistic(self, **kwargs):
        return csv_statistic(self.root, dict(self.source, **kwargs), {self.path})

    def test_all_uses_agree_in_original_units(self):
        selected = dict(self.source, operation="mean", where={"group": "A"})
        refs = set()
        self.assertEqual(_value(self.root, selected, refs), self.statistic(**selected))
        self.assertEqual(refs, {"units.csv"})
        claim = dict(selected, value=2e-12, text="2e-12 A", unit="A")
        self.assertEqual(verify_claim(self.root, claim, {self.path}, {self.path}), "2e-12 A")
        with self.assertRaises(ValueError):
            verify_claim(self.root, dict(claim, value=0))
        with self.assertRaises(ValueError):
            verify_claim(self.root, dict(claim, format=".2f", text="0.00 A"))
        with self.assertRaises(ValueError):
            _value(self.root, dict(selected, value=False), refs)

    def test_uniqueness_and_missing_strata(self):
        self.assertEqual(self.statistic(operation="zero_fraction"), 1 / 3)
        self.assertEqual(self.statistic(operation="max"), 3e-12)
        self.assertEqual(self.statistic(operation="min"), 0)
        self.assertEqual(self.statistic(operation="min", where={"group": "A"}), 1e-12)
        self.assertEqual(self.statistic(operation="count", where={"group": "B"}), 1)
        with self.assertRaises(ValueError):
            _value(self.root, self.source, set())
        for fields in (dict(where={"group": "C"}), dict(where={"absent": "X"}),
                       dict(operation="first"), dict(operation="count", where={"group": "C"}),
                       dict(operation="count", where={"group": None})):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                self.statistic(**fields)
        with self.assertRaises(ValueError):
            csv_statistic(self.root, self.source, set())

    def test_ambiguous_or_out_of_range_data_cannot_become_zero(self):
        for data in ("current,current\n1,2\n", "current,x\n0\n", "x\n0\n",
                     "current\n1e-600\n", "current\nNaN\n", "current\n1e400\n",
                     "current\n5e-324\n0\n0\n"):
            self.table(data)
            with self.subTest(data=data), self.assertRaises(ValueError):
                self.statistic()
            with self.subTest(data=data), self.assertRaises(ValueError):
                _value(self.root, dict(self.source, operation="mean"), set())

    def test_large_values_and_cancellation(self):
        self.table("current\n1e308\n1e308\n")
        self.assertEqual(self.statistic(operation="median"), 1e308)
        with self.assertRaises(ValueError):
            self.statistic(operation="sum")
        self.table("current\n1e308\n1e308\n-1e308\n-1e308\n1\n")
        self.assertEqual(self.statistic(operation="sum"), 1)
        self.table("current,other\n1e-250,4e300\n2e-250,3e300\n3e-250,2e300\n")
        self.assertAlmostEqual(self.statistic(operation="pearson", other_column="other"), -1)
        self.table("current,other\n1,2\n1,4\n")
        with self.assertRaises(ValueError):
            self.statistic(operation="pearson", other_column="other")

    def test_difference_must_use_comparable_units(self):
        left = dict(self.source, where={"group": "A"}, unit="A")
        right = dict(self.source, where={"group": "B"}, unit="A")
        raw = dict(operation="difference", left=left, right=right)
        claim = dict(left, value=2e-12, text="2e-12 A", raw_calculation=raw)
        self.assertEqual(verify_claim(self.root, claim), "2e-12 A")
        right["unit"] = "mV"
        with self.assertRaises(ValueError):
            verify_claim(self.root, claim)


if __name__ == "__main__":
    unittest.main()
