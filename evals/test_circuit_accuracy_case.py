"""Exercise the public accuracy example as installed, with a current simulator record."""
from pathlib import Path
import json
import subprocess
import sys
import tempfile
import unittest

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL/"scripts"))
sys.path.insert(0, str(SKILL/"evals"))
import check_model
import circuit_accuracy_case
from check_records import read


class CircuitExample(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)/"双细胞 example"

    def check(self):
        return check_model.check_project(self.root, "config.json", "parameters.csv", "network.json")

    def test_real_solver_cli_and_no_overwrite(self):
        cmd = [sys.executable, "-I", "-B", "-S", "-X", "utf8", str(SKILL/"evals/circuit_accuracy_case.py"),
               "--workspace", str(self.root)]
        def call():
            return subprocess.run(cmd, capture_output=True, text=True, encoding="utf8", cwd=self.root.parent, timeout=45)
        first = call()
        self.assertEqual(first.returncode, 0, first.stdout + first.stderr)
        result = json.loads(first.stdout)
        self.assertTrue(result["network_origin_checked"] and result["stimulus_checked"] and result["solver_checked"])
        self.assertEqual(self.check(), result)
        report = result["summary"]["solver_accuracy"]
        self.assertEqual(report["verified_simulation_runs"], 3)
        self.assertEqual(report["stimulus_match"]["transitions"], 2)
        self.assertEqual([r["status"] for r in report["runs"]], ["failed", "passed", "passed"])
        for row, error in zip(report["runs"], (0.1920672863, 0.0937453825, 0.0463248851)):
            self.assertAlmostEqual(row["max_abs_to_reference"], error, places=8)
        self.assertNotEqual(call().returncode, 0)
        self.assertEqual(self.check(), result)

    def test_alter_one_coarse_voltage_within_tolerance_cannot_rewrite_the_archived_result(self):
        result = circuit_accuracy_case.generate(self.root)
        self.assertEqual(result["status"], "passed", result)
        path = self.root/"runs/coarse/vm.json"
        raw = read(path)
        raw["values"][1] += 1e-8
        path.write_text(json.dumps(raw), encoding="utf8")
        report = self.check()
        self.assertEqual(report["status"], "failed", report)
        self.assertEqual(report["issues"][0]["check"], "solver_accuracy")

    def test_compared_runs_cannot_drop_record_of_one_execution(self):
        circuit_accuracy_case.generate(self.root)
        path = self.root/"runs/fine/vm.json"
        raw = read(path)
        raw.pop("run_ref")
        path.write_text(json.dumps(raw), encoding="utf8")
        report = self.check()
        self.assertEqual(report["status"], "failed", report)
        self.assertIn("run_context", report["issues"][0]["detail"])


if __name__ == "__main__":
    unittest.main()
