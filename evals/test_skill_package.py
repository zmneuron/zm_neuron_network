"""Exercise the contracts between the installed entry, templates and local tools."""
from __future__ import annotations

import csv
import json
import subprocess
import tempfile
from pathlib import Path
import re
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "evals"))
import check_cases
import check_elements
import check_model
import check_records
import review_project


class PackageChecks(unittest.TestCase):
    def test_required_packages_match_the_environment_check(self):
        dependencies = {line.strip() for line in (ROOT / "evals/requirements.txt").read_text(encoding="utf-8").splitlines()
                        if line.strip() and not line.startswith("#")}
        command = [sys.executable, "-B", "-X", "utf8", str(ROOT / "evals/test_workflow.py"), "--check-environment"]
        result = subprocess.run(command, check=True, capture_output=True, text=True, encoding="utf-8")
        report = json.loads(result.stdout)
        self.assertEqual(report["tests_run"], 0)
        self.assertEqual(report["status"], "environment_ready")
        self.assertEqual(set(report["environment"]["packages"]), dependencies)
        self.assertFalse(report["environment"]["unavailable"])

    def test_missing_dependencies_are_identified_before_simulation(self):
        # Disable site packages in the subprocess, without changing the user's environment.
        with tempfile.TemporaryDirectory() as temp:
            destination = Path(temp) / "example"
            report = Path(temp) / "result.json"
            command = [sys.executable, "-E", "-S", "-B", "-X", "utf8", str(ROOT / "evals/test_workflow.py"),
                       "--workspace", str(destination), "--report", str(report)]
            result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(result.returncode, 2, result.stdout + result.stderr)
            data = json.loads(report.read_text(encoding="utf-8"))
            self.assertEqual(data["status"], "incomplete")
            self.assertEqual(data["tests_run"], 0)
            self.assertEqual(set(data["environment"]["unavailable"]), {"numpy", "scipy", "Pillow"})
            self.assertFalse(destination.exists())

    def test_entry_name_and_invocation_agree(self):
        main = (ROOT / "SKILL.md").read_text(encoding="utf-8-sig")
        header = re.match(r"\A---\nname: ([a-z0-9_-]+)\ndescription: (\S[^\n]*)\n---\n", main)
        self.assertIsNotNone(header)
        name, description = header.groups()
        self.assertLessEqual(len(description), 1024)
        ui = (ROOT / "agents/openai.yaml").read_text(encoding="utf-8")
        self.assertIn(f'display_name: "{name}"', ui)
        prompt = next(line for line in ui.splitlines() if "default_prompt:" in line)
        self.assertEqual(re.findall(r"\$([a-z0-9_-]+)", prompt), [name])
        scenarios = check_records.read(ROOT / "evals/evals.json")
        self.assertEqual(scenarios["skill_name"], name)
        pending = check_cases.inventory(ROOT)
        self.assertEqual(pending["cases_run"], 0)
        self.assertEqual(pending["cases_checked"], len(scenarios["evals"]))
        self.assertGreater(pending["ready_count"], 0)
        for row in pending["unavailable"]:
            for entry in row["inputs"]:
                self.assertEqual(entry["reason"], "project_required")

    def test_isolated_entry_points_load_local_dependencies_from_outside_the_skill(self):
        programs = []
        for path in sorted((ROOT/"scripts").glob("*.py")):
            code = path.read_text(encoding="utf8")
            if 'if __name__ == "__main__"' in code and "import argparse" in code:
                programs.append(path)
        programs.extend(ROOT/"evals"/p for p in ("calibration_case.py", "fit_allen_voltage.py", "fit_allen_joint_grid.py", "check_cases.py"))
        self.assertIn(ROOT/"scripts/evidence_index.py", programs)
        with tempfile.TemporaryDirectory() as folder:
            for path in programs:
                with self.subTest(entry=path.name):
                    run = subprocess.run([sys.executable,"-B","-I","-S","-X","utf8",str(path),"--help"],
                                         capture_output=True, text=True, encoding="utf8", cwd=folder, timeout=45)
                    self.assertEqual(run.returncode, 0, run.stderr)
                    self.assertIn("--help", run.stdout)
            self.assertEqual(list(Path(folder).iterdir()), [])

    def test_isolated_search_runs_with_standard_library_and_ignores_working_directory(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder)/"check_records.py").write_text('raise AssertionError("wrong module")', encoding="utf8")
            for mode in ("-I", "-P"):
                command = [sys.executable, "-B", mode, "-S", "-X", "utf8", str(ROOT/"scripts/evidence_index.py"),
                           "search", "单细胞放电适应", "--type", "results", "--json"]
                result = subprocess.run(command, capture_output=True, text=True, encoding="utf8", cwd=folder, timeout=30)
                self.assertEqual(result.returncode, 0, result.stderr)
                matches = json.loads(result.stdout)["matches"]
                self.assertIn("o_cell_gouwens_mouse_index", [item["record"]["id"] for item in matches])

    def test_entry_routes_and_saved_guide_list_resolve_inside_the_skill(self):
        entry = (ROOT / "SKILL.md").read_text(encoding="utf-8-sig")
        links = re.findall(r"\[[^\]\n]+\]\(([^)\n]+)\)", entry)
        self.assertTrue(links)
        plan = check_records.read(ROOT / "assets/task_plan.json")
        guides = plan["review"]["skill_files"]
        self.assertEqual(len(guides), len(set(guides)))
        for ref in [*links, *guides]:
            if "://" not in ref:
                with self.subTest(ref=ref):
                    check_records.local(ROOT, ref)

    def test_catalog_and_templates_cover_the_same_requirements(self):
        original = check_elements.read_policy(ROOT / "references/construction-elements-checklist.md")
        plan = check_records.read(ROOT / "assets/task_plan.json")
        modules = check_records.read(ROOT / "assets/module_contracts.json")
        self.assertEqual({original["catalog_version"]}, {plan["catalog_version"], modules["catalog_version"]})
        for module in modules["modules"]:
            self.assertTrue(set(check_elements.CONTRACT) <= module.keys())
        with (ROOT / "assets/element_coverage.csv").open(encoding="utf-8-sig", newline="") as stream:
            rows = csv.DictReader(stream, strict=True)
            self.assertEqual(set(rows.fieldnames), check_elements.FIELDS)
            actual = [(r["item_id"], r["requirement"]) for r in rows]
        self.assertCountEqual(actual, [(r["id"], r["requirement"]) for r in original["items"]])
        with (ROOT / "assets/parameter_mapping.csv").open(encoding="utf-8-sig", newline="") as stream:
            header = next(csv.reader(stream, strict=True))
        self.assertEqual(len(header), len(set(header)))
        self.assertTrue(check_model.REQUIRED <= set(header))

    def test_new_project_starts_unassessed_under_the_current_contract(self):
        plan = check_records.read(ROOT / "assets/task_plan.json")
        analysis = check_records.read(ROOT / "assets/analysis_manifest.json")
        self.assertEqual(plan["run_record_contract"], check_records.RUN_SCHEMA)
        self.assertEqual(plan["review"]["study_design"]["module_output_contract"], check_records.MODULE_OUTPUT_CONTRACT)
        self.assertEqual(plan["review_contract"], review_project.CONTRACT)
        self.assertEqual(analysis["review_contract"], plan["review_contract"])
        axes = analysis["completion_review"]["axes"]
        self.assertEqual(axes.keys(), review_project.AXES.keys())
        self.assertCountEqual(plan["review"]["required_axes"], list(axes))
        for axis, (success, valid) in review_project.AXES.items():
            self.assertIn(axes[axis]["status"], valid - {success, "not_applicable"})
            self.assertFalse(axes[axis]["evidence_refs"])
        self.assertFalse(analysis["runs"] or analysis["results"] or analysis["figures"])
        self.assertIsNone(plan["review"]["simulation_budget"])


if __name__ == "__main__":
    unittest.main()
