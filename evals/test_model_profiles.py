#!/usr/bin/env python3
import sys
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from model_profiles import select_profiles, validate_profile_record


class ModelProfileTests(unittest.TestCase):
    def test_profile_follows_declared_model_type(self):
        result = select_profiles({"model_type": "hh", "solver_kind": "fixed_step"})
        self.assertEqual([item["profile_id"] for item in result["selected"]], ["conductance_hh"])
        self.assertIn("gate_domain", result["selected"][0]["checks"])

    def test_unknown_model_is_pending_and_does_not_get_a_false_pass(self):
        result = select_profiles({"model_type": "new_custom_model"})
        self.assertEqual(result["selected"][0]["status"], "not_evaluated")

    def test_explicit_unknown_profile_is_rejected(self):
        with self.assertRaises(ValueError):
            select_profiles({"profile_ids": ["does_not_exist"]})

    def test_executed_check_requires_run_reference(self):
        with self.assertRaises(ValueError):
            validate_profile_record({"profile_id": "conductance_hh", "status": "passed",
                                     "checks": [{"check_id": "gate_domain", "status": "passed"}]})
        self.assertTrue(validate_profile_record({"profile_id": "conductance_hh", "status": "selected",
                                                  "checks": [{"check_id": "gate_domain", "status": "not_evaluated"}]}))


if __name__ == "__main__":
    unittest.main()
