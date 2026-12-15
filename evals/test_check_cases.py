"""Behavioral cases are never counted as executed by their input check."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_cases


class CaseInputs(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)/"skill"
        (self.root/"evals").mkdir(parents=True)
        self.project = Path(tmp.name)/"project"
        self.project.mkdir()
        self.question = dict(id=0, prompt="First question", files=[], follow_up="Second turn",
                             expected_output="Scoring instructions", expectations=["Reference answer"])
        self.other = dict(self.question, id=4, files=["../../../data.csv"])
        self.install([self.question, self.other])

    def install(self, cases):
        (self.root/"evals/evals.json").write_text(json.dumps(dict(skill_name="skill", evals=cases)), encoding="utf8")

    def test_missing_case_is_reported_without_hiding_usable_tasks(self):
        result = check_cases.inventory(self.root)
        self.assertEqual(result["ready_ids"], [0])
        self.assertEqual(result["status"], "incomplete")
        self.assertEqual(result["unavailable"][0]["inputs"][0]["reason"], "project_required")
        result = check_cases.inventory(self.root, project=self.project, number=4)
        self.assertNotIn("task", result)
        self.assertEqual(result["unavailable"][0]["id"], 4)
        self.assertEqual(result["cases_run"], 0)
        self.assertEqual(list(self.project.iterdir()), [])

    def test_first_turn_has_no_follow_up_or_reference_answer(self):
        result = check_cases.inventory(self.root, number=0)
        self.assertEqual(result["task"], {"id":0, "prompt":"First question", "files":[]})
        for secret in ("Second turn", "Reference answer", "Scoring instructions"):
            self.assertNotIn(secret, json.dumps(result))
        self.assertEqual(result["cases_run"], 0)
        self.assertEqual(result["status"], "inputs_ready")

    def test_content_must_exist_under_its_declared_root(self):
        file = self.project/"data.csv"
        file.write_text("", encoding="utf8")
        self.assertNotIn("task", check_cases.inventory(self.root, number=4, project=self.project))
        file.write_text("id,value\n0,1\n", encoding="utf8")
        result = check_cases.inventory(self.root, number=4, project=self.project)
        self.assertEqual(result["task"]["files"], [{"base":"project", "path":"data.csv"}])
        self.install([dict(self.other,files=["data.csv"])])
        self.assertNotIn("task", check_cases.inventory(self.root, number=4, project=self.project))
        self.assertEqual(file.read_text(encoding="utf8"), "id,value\n0,1\n")

    def test_unknown_or_duplicate_id_and_ambiguous_paths_are_invalid(self):
        with self.assertRaisesRegex(ValueError, "Unknown scenario"):
            check_cases.inventory(self.root, number=11)
        for cases in ([self.question, self.question], [dict(self.other, id=True)],
                      [dict(self.other, expectations=[""])], [dict(self.other, files="abc")]):
            self.install(cases)
            with self.assertRaises(ValueError):
                check_cases.inventory(self.root)
        for ref in ("../../outside", "../../../../outside", "C:/wrong", "/abs", "../dir/data",
                    "a/../data", "data#omitted", "a\\file", "a//file", "", "../../../"):
            with self.subTest(ref=ref), self.assertRaises(ValueError):
                check_cases.location(ref)

    def test_publication_does_not_turn_a_public_case_into_a_private_dependency(self):
        script = Path(check_cases.__file__).resolve()
        run = subprocess.run([sys.executable, "-I", "-S", "-B", "-X", "utf8", str(script), "--case", "0"],
                             cwd=self.project, capture_output=True, encoding="utf8", timeout=30)
        self.assertEqual(run.returncode, 0, run.stderr)
        report = json.loads(run.stdout)
        self.assertEqual(report["ready_ids"], [0])
        self.assertTrue(report["task"]["prompt"])
        self.assertEqual(set(report["task"]), {"id","prompt","files"})
        self.assertEqual(list(self.project.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
