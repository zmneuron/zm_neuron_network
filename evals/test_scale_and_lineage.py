#!/usr/bin/env python3
import sys
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from lineage_audit import audit_independence, audit_split
from scale_audit import audit_scale, compare_metrics


class ScaleAndLineageTests(unittest.TestCase):
    def test_scale_requires_observed_preserved_metrics(self):
        record = {"reference_size": 100, "actual_size": 20, "scale_factor": .2,
                  "preserve_metrics": ["mean_input", "variance_input"],
                  "observed_metrics": {"mean_input": 1.0}}
        result = audit_scale(record)
        self.assertEqual(result["status"], "not_evaluated")
        with self.assertRaises(ValueError):
            audit_scale({**record, "equivalent": True})

    def test_scale_metric_error_is_explicit(self):
        result = compare_metrics({"mean_input": 1.0}, {"mean_input": 1.1}, {"mean_input": .05})
        self.assertEqual(result["mean_input"]["status"], "failed")

    def test_protocol_split_can_share_cell_but_animal_split_cannot(self):
        rows = [{"observation_id": "a", "protocol_id": "p1", "cell_id": "c1", "animal_id": "m1", "role": "calibration"},
                {"observation_id": "b", "protocol_id": "p2", "cell_id": "c1", "animal_id": "m1", "role": "validation"}]
        self.assertEqual(audit_split(rows, level="protocol")["status"], "disjoint")
        self.assertEqual(audit_split(rows, level="animal")["status"], "overlap")

    def test_missing_parent_is_not_assumed_independent(self):
        result = audit_independence({"observation_id": "a"}, {"observation_id": "b"}, level="animal")
        self.assertEqual(result["status"], "not_evaluated")


if __name__ == "__main__":
    unittest.main()
