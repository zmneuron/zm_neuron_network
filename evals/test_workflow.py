"""Check the skill and synthetic workflows (Python 3.11+, NumPy, SciPy, Pillow).

Only the original NWB data example requires h5py. Rendering additional figures
from calibration or original recordings requires Matplotlib.
"""
from __future__ import annotations

import argparse
import csv
from datetime import datetime, timezone
import hashlib
from importlib import import_module
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET

sys.dont_write_bytecode = True
SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
sys.path.insert(0, str(Path(__file__).parent))
import check_project
import workflow_case as case


class WorkflowChecks(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="zm_neuron_executed_workflow_")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.config = case.create(self.root)
        self.observed = case.execute(self.root, "r1")
        self.plan = case.describe(self.root, "r1")

    def check(self):
        return check_project.check_project(self.root)

    def test_legacy_software_success_does_not_become_final_delivery(self):
        software = self.check()
        self.assertEqual(software["status"], "passed")
        self.assertFalse(software["goal_complete"])
        self.assertEqual(software["checks"]["completion_review"]["status"], "legacy_not_reviewed")
        delivery = check_project.check_project(self.root, phase="delivery")
        self.assertEqual(delivery["status"], "failed")
        self.assertFalse(delivery["ready_to_deliver"])

    def change_json(self, path, mutation):
        data = json.loads((self.root / path).read_text(encoding="utf-8"))
        mutation(data); case.dump(self.root, path, data)
        return data

    def assert_rejected(self, expected):
        report = self.check()
        self.assertEqual(report["status"], "failed", report)
        self.assertIn(expected, json.dumps(report))

    def test_complete_executed_workflow(self):
        result = self.check()
        self.assertEqual(result["status"], "passed", result)
        self.assertGreater(self.observed["spikes"], 0)
        self.assertGreater(self.observed["delivered_events"], 0)
        self.assertEqual(result["checks"]["elements"]["covered_items"], 86)
        self.assertEqual(result["checks"]["parameters"]["derivations_recomputed"], ["n"])
        with (self.root / "analysis/output/rates.csv").open() as handle: rates = list(csv.DictReader(handle))
        rectangles = ET.parse(self.root / "analysis/output/rates.svg").getroot().findall("{http://www.w3.org/2000/svg}rect")[1:]
        self.assertEqual(len(rates), len(rectangles))
        for row, bar in zip(rates, rectangles):
            self.assertAlmostEqual(float(bar.attrib["height"]), float(row["rate_hz"])*3)

    def test_new_record_contract_does_not_accept_legacy_run(self):
        self.change_json("docs/task_plan.json", lambda p: p.update(run_record_contract="zm-neuron-run/1"))
        self.assert_rejected("Run lacks resolved provenance contract")

    def test_resolved_records_cover_real_simulation_and_analysis(self):
        root = self.root / "resolved_case"
        case.create(root)
        case.enable_run_records(root)
        observed = case.execute(root, "run")
        case.describe(root, "run")
        result = check_project.check_project(root)
        self.assertEqual(result["status"], "passed", result)
        self.assertEqual(result["checks"]["run_records"]["status"], "passed")
        self.assertGreater(observed["spikes"], 0)
        simulation = json.loads((root / "results/run/run.json").read_text())
        analysis = json.loads((root / "analysis/output/run.json").read_text())
        self.assertNotEqual(simulation["run_id"], "run")
        self.assertEqual(analysis["parents"][0]["run_id"], simulation["run_id"])
        saved = json.loads((root / analysis["config_ref"]).read_text())
        self.assertEqual(saved["window_start_ms"], 100)
        config = root / simulation["config_ref"]
        data = json.loads(config.read_text()); data["drive_mV"] = 22
        config.write_text(json.dumps(data), encoding="utf-8")
        result = check_project.check_project(root)
        self.assertEqual(result["status"], "failed", result)
        self.assertIn("Resolved configuration changed", json.dumps(result))

    def test_task_required_feature_cannot_be_omitted(self):
        self.change_json("docs/task_plan.json", lambda p: p["features"].append("lfp"))
        self.assert_rejected("Selected features lack corresponding required elements")

    def test_unproduced_table_is_not_the_recorded_result_even_if_check_is_updated(self):
        root = self.root / "mismatch"
        case.create(root)
        case.enable_run_records(root)
        case.execute(root, "run")
        case.describe(root, "run")
        original = root / "analysis/output/rates.csv"
        other = "analysis/output/alternate.csv"
        (root / other).write_bytes(original.read_bytes())
        manifest = json.loads((root / "analysis/output/analysis.json").read_text(encoding="utf-8"))
        manifest["datasets"][-1]["path"] = other
        case.dump(root, "analysis/output/analysis.json", manifest)
        check = json.loads((root / "analysis/output/check.json").read_text(encoding="utf-8"))
        check["data_sha256"][other] = case.sha(root, other)
        case.dump(root, "analysis/output/check.json", check)
        outcome = check_project.check_outputs.check_project(root, "analysis/output/analysis.json")
        self.assertEqual(outcome["status"], "failed", outcome)
        self.assertIn("alternate.csv", str(outcome["issues"]))

    def test_resolved_analysis_cannot_claim_a_parent_file_it_did_not_read(self):
        root = self.root / "undeclared_input"
        case.create(root)
        case.enable_run_records(root)
        case.execute(root, "run")
        case.describe(root, "run")
        record = json.loads((root / "analysis/output/run.json").read_text(encoding="utf-8"))
        record["input_sha256"].pop("results/run/spikes.csv")
        case.dump(root, "analysis/output/run.json", record)
        outcome = check_project.check_outputs.check_project(root, "analysis/output/analysis.json")
        self.assertEqual(outcome["status"], "failed", outcome)
        self.assertIn("spikes.csv", str(outcome["issues"]))

    def test_plan_does_not_require_future_source_files(self):
        self.change_json("model/module_contracts.json", lambda r: [m.update(status="planned", check_refs=[]) for m in r["modules"]])
        (self.root / "model/cells/dynamics.py").unlink()
        result = check_project.check_project(self.root, phase="plan")
        self.assertEqual(result["status"], "passed", result)
        self.assertEqual(self.check()["status"], "failed")

    def test_module_outputs_must_match_step_outputs(self):
        self.change_json("model/module_contracts.json", lambda r: r["modules"][0].update(result_refs=["results/r1/voltage.csv"]))
        self.assert_rejected("Module outputs differ from its step data")

    def test_required_result_cannot_be_downgraded(self):
        self.change_json("analysis/output/analysis.json", lambda a: a["results"][0].update(required=False))
        self.assert_rejected("Task-required results were waived")

    def test_failed_component_record_blocks_completion(self):
        self.change_json("results/r1/model_check.json", lambda r: r.update(status="failed"))
        self.assert_rejected("Check is not passed")

    def test_changed_code_blocks_stale_result(self):
        with (self.root / "model/cells/dynamics.py").open("a", encoding="utf-8") as handle: handle.write("\n# changed implementation\n")
        self.assert_rejected("Changed artifact")

    def test_changed_config_cannot_reuse_old_outputs(self):
        self.change_json("model/config/model.json", lambda c: c.update(drive_mV=22))
        self.assert_rejected("Check configuration differs from current task")

    def test_changed_method_requires_plan_review(self):
        with (self.root / "docs/model_spec.md").open("a", encoding="utf-8") as handle: handle.write("New objective: LFP.\n")
        self.assert_rejected("Construction method changed")

    def test_actual_instance_values_are_compared(self):
        self.change_json("results/r1/runtime.json", lambda r: r["parameters"][0]["values"].__setitem__(0, 999))
        self.change_json("results/r1/model_check.json", lambda c: c["data_sha256"].update({"results/r1/runtime.json": case.sha(self.root, "results/r1/runtime.json")}))
        self.assert_rejected("Actual instance differs from configuration")

    def test_derivation_is_recomputed(self):
        self.change_json("results/r1/runtime.json", lambda r: r["derivations"][0]["operands"][0].update(value=30))
        self.change_json("results/r1/model_check.json", lambda c: c["data_sha256"].update({"results/r1/runtime.json": case.sha(self.root, "results/r1/runtime.json")}))
        self.assert_rejected("Recomputed derivation disagrees")

    def test_runtime_export_must_be_in_recorded_check(self):
        self.change_json("results/r1/model_check.json", lambda c: c["data_sha256"].pop("results/r1/runtime.json"))
        files = self.plan["files"]
        report = check_project.check_model.check_project(self.root, files["config"], files["parameters"], files.get("network"), files["runtime"])
        self.assertEqual(report["status"], "failed", report)
        self.assertIn("Check omits declared result files", json.dumps(report))

    def test_model_update_executes_new_run(self):
        old_spikes = case.sha(self.root, "results/r1/spikes.csv")
        self.change_json("model/config/model.json", lambda c: c.update(drive_mV=22))
        after = case.execute(self.root, "r2")
        case.describe(self.root, "r2", version="m2")
        self.assertEqual(self.check()["status"], "passed")
        self.assertGreater(after["mean_rate_hz"], self.observed["mean_rate_hz"])
        self.assertEqual(old_spikes, case.sha(self.root, "results/r1/spikes.csv"))
        self.assertNotEqual(old_spikes, case.sha(self.root, "results/r2/spikes.csv"))

    def test_reanalysis_preserves_simulation(self):
        original = {str(p.relative_to(self.root)): hashlib.sha256(p.read_bytes()).hexdigest() for p in (self.root / "results/r1").iterdir() if p.is_file()}
        case.execute(self.root, "r1", start=200, simulate=False, analysis_id="a_r1_window200")
        case.describe(self.root, "r1")
        self.change_json("docs/task_plan.json", lambda p: p.update(mode="reanalyze"))
        self.assertEqual(self.check()["status"], "passed")
        current = {str(p.relative_to(self.root)): hashlib.sha256(p.read_bytes()).hexdigest() for p in (self.root / "results/r1").iterdir() if p.is_file()}
        self.assertEqual(original, current)
        manifest = json.loads((self.root / "analysis/output/analysis.json").read_text())
        self.assertEqual(manifest["analysis_id"], "a_r1_window200")

    def test_cli_checks_from_another_working_directory(self):
        result = subprocess.run([sys.executable, "-B", "-X", "utf8", str(SKILL / "scripts/check_project.py"), "--project", str(self.root)],
                                cwd=self.root.parent, capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(json.loads(result.stdout)["status"], "passed")


def source_digests(root):
    """Check the tested code, guides and templates, excluding generated results."""
    paths = [root / "SKILL.md", root / "agents/openai.yaml", root / "evals/requirements.txt",
             root / "evals/open-source-requirements.txt"]
    for folder in ("scripts", "assets", "evals", "references"):
        paths.extend(p for p in (root / folder).rglob("*") if p.is_file() and "__pycache__" not in p.parts
                     and (p.suffix == ".py" or folder != "evals" and
                          p.suffix in {".html", ".csv", ".json", ".jsonl", ".md", ".tsv", ".svg", ".png", ".excalidraw"}))
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(paths)}


def _identifiers(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from _identifiers(item)
        else:
            yield item.id()


DEPENDENCIES = {"numpy": ("numpy", "array"), "scipy": ("scipy.special", "betaincinv"), "Pillow": ("PIL.Image", "open")}


def check_environment():
    """Import the actual operations used, including compiled modules."""
    versions, unavailable = {}, {}
    for package, (module, operation) in DEPENDENCIES.items():
        try:
            getattr(import_module(module), operation)
            versions[package] = import_module(module.partition(".")[0]).__version__
        except (ImportError, OSError, AttributeError, ValueError) as exc:
            unavailable[package] = str(exc)
    if sys.version_info < (3, 11):
        unavailable["python"] = "Python 3.11 or later is required"
    return {"python": sys.version.split()[0], "packages": versions, "unavailable": unavailable}


def write_report(path, report):
    if path:
        with path.open("x", encoding="utf-8") as handle:
            json.dump(report, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
    print(json.dumps({k: v for k, v in report.items() if k not in ("test_log", "files_sha256")}, ensure_ascii=False, indent=2))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check-environment", action="store_true", help="Only check dependencies, without running tests")
    parser.add_argument("--report", type=Path)
    parser.add_argument("--workspace", type=Path, help="Optional new isolated directory retaining a passing example")
    args = parser.parse_args()
    if args.workspace and args.check_environment:
        parser.error("--workspace requires running the suite")
    if args.workspace and args.workspace.exists():
        parser.error("Use a new example directory")
    if args.report and (args.report.exists() or not args.report.parent.is_dir()):
        parser.error("Choose a new report file in an existing directory")
    if args.workspace and args.report and args.workspace.resolve() == args.report.resolve():
        parser.error("The example and test report require different paths")
    environment = check_environment()
    if args.check_environment or environment["unavailable"]:
        unavailable = bool(environment["unavailable"])
        report = {"executed_utc": datetime.now(timezone.utc).isoformat(), "command": sys.orig_argv,
                  "status": "incomplete" if unavailable else "environment_ready",
                  "environment": environment, "tests_run": 0, "scope": "Dependency check only. No tests were run."}
        if unavailable:
            report["next_action"] = "Use Python 3.11+ in an isolated environment with python -m pip install -r evals/requirements.txt"
        write_report(args.report, report)
        return 2 if unavailable else 0
    log = io.StringIO()
    before = source_digests(SKILL)
    # Collect all test modules once, with no manual suite that can drift.
    suite = unittest.TestLoader().discover(str(SKILL / "evals"), pattern="test_*.py")
    methods = list(_identifiers(suite))
    if not methods or len(set(methods)) != len(methods):
        raise RuntimeError("Workflow discovery yielded no tests or duplicate test methods")
    result = unittest.TextTestRunner(stream=log, verbosity=2).run(suite)
    retained = None
    success = result.wasSuccessful() and len(methods) == result.testsRun
    if args.workspace and success:
        args.workspace.mkdir(parents=True, exist_ok=False)
        case.create(args.workspace)
        actual = case.execute(args.workspace, "r1")
        case.describe(args.workspace, "r1")
        checked = check_project.check_project(args.workspace)
        retained = {"path": str(args.workspace.resolve()), "actual": actual, "check": checked["status"]}
        if checked["status"] != "passed":
            retained["issues"] = checked.get("issues", [])
            success = False
    after = source_digests(SKILL)
    changed = sorted(key for key in set(before) | set(after) if before.get(key) != after.get(key))
    status = "failed" if not success or changed else "incomplete" if result.skipped else "passed"
    report = {"executed_utc": datetime.now(timezone.utc).isoformat(), "command": sys.orig_argv, "status": status,
              "environment": environment, "tests_discovered": len(methods), "tests_run": result.testsRun, "skipped": len(result.skipped),
              "failures": len(result.failures), "errors": len(result.errors), "test_log": log.getvalue(),
              "retained_example": retained, "files_sha256": before, "changed_during_tests": changed,
              "scope": "Software and synthetic numerical tests. Biological validity and independent task performance require separate assessment."}
    print(log.getvalue())
    write_report(args.report, report)
    return 0 if status == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
