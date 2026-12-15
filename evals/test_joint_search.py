"""Finite joint designs and measured job coverage from an actual batched RC calculation."""
from datetime import datetime, timezone
from itertools import product
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
sys.path.insert(0, str(SKILL / "evals"))
import calibration
import check_records
import joint_search
import review_fixture as fixture
import review_project


BATCH = '''import csv, json, math, platform, sys
from pathlib import Path
from check_records import begin_run, finish_run
root = Path.cwd()
dest, length, disposition = sys.argv[1:]
space = json.loads((root / "space.json").read_text(encoding="utf-8"))
refs = space["config_refs"]
rec = begin_run(root, dest, config={"mode":"batch"}, stage="simulation", model_version="v1",
    code_refs=["batch.py","check_records.py"], input_refs=refs + ["space.json"],
    command=sys.orig_argv, environment={"python":platform.python_version()})
with (root / dest / "fit.csv").open("w", newline="") as handle:
    out = csv.writer(handle)
    out.writerow(["config_ref","condition","repeat","status","delta_mV"])
    count = 0
    for ref in refs:
        cfg = json.loads((root / ref).read_text())
        tau_ms = cfg["R"] * cfg["C"] / 1000
        for step in (-50, -90):
            for repeat in (1, 2, 3):
                value = cfg["gain"] * cfg["R"] * step / 1000 * (1 - math.exp(-20 / tau_ms))
                count += 1
                if count <= int(length):
                    status = disposition if count == int(length) else "completed"
                    out.writerow([ref,step,repeat,status,value])
finish_run(root, rec, [dest+"/fit.csv"])
'''


class JointSearchTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.axes = {"/R": [100, 150, 200, 250], "/C": [60, 80, 100], "/gain": [1, 2]}
        self.configs = {}
        for i, values in enumerate(product(*self.axes.values())):
            cfg = dict(zip(("R", "C", "gain"), values))
            ref = f"cfg/p{i}.json"
            fixture.dump(self.root, ref, cfg)
            self.configs[ref] = cfg
        ref = next(iter(self.configs))
        self.grid = dict(mode="full", axes=self.axes, reference_ref=ref, excluded=[],
                         conditions=[-50, -90], repeats=[1, 2, 3], task_output="fit.csv")
        self.space = dict(rationale_ref="rationale.txt", config_refs=list(self.configs), joint_search=self.grid)
        (self.root / "rationale.txt").write_text("Synthetic joint parameter coverage for software testing.")

    def design(self, refs=None):
        refs = self.space["config_refs"] if refs is None else refs
        return joint_search.check_design(self.root, dict(self.space, config_refs=refs),
                                         {ref: self.configs[ref] for ref in refs})

    def test_full_coverage_distinguishes_excluded_from_unsampled(self):
        whole = self.design()
        self.assertEqual((whole["cartesian"], whole["development_tasks"]), (24, 144))
        refs = self.space["config_refs"][:-1]
        with self.assertRaisesRegex(ValueError, "遗漏 1 组"):
            self.design(refs)
        excluded = dict(values={"/R": 250, "/C": 100, "/gain": 2}, reason="Synthetic upper-limit constraint")
        self.grid["excluded"] = [excluded]
        constrained = self.design(refs)
        self.assertEqual((constrained["excluded"], constrained["development_tasks"], constrained["unsampled"]), (1, 138, 0))
        excluded["reason"] = " "
        with self.assertRaises(ValueError):
            self.design(refs)

    def test_sparse_search_must_vary_parameters_together_when_feasible(self):
        self.grid["mode"] = "sparse"
        base = self.configs["cfg/p0.json"]
        one_at_a_time = [ref for ref, cfg in self.configs.items() if sum(cfg[k] != v for k,v in base.items()) <= 1]
        with self.assertRaisesRegex(ValueError, "逐个调参"):
            self.design(one_at_a_time)
        sparse = self.design(["cfg/p0.json", "cfg/p23.json"])
        self.assertEqual((sparse["scheduled"], sparse["unsampled"], sparse["development_tasks"]), (2, 22, 12))
        self.grid["excluded"] = [dict(values={"/" + k: v for k,v in cfg.items()}, reason="Synthetic coupling constraint")
                                 for ref, cfg in self.configs.items() if ref not in one_at_a_time]
        self.assertEqual(self.design(one_at_a_time)["unsampled"], 0)

    def test_real_batched_outputs_retries_and_capture(self):
        r = self.root
        (r / "batch.py").write_text(BATCH)
        shutil.copyfile(SKILL/"scripts/check_records.py", r/"check_records.py")
        fixture.dump(r, "space.json", self.space)
        saved = dict(ref="space.json", sha256=check_records.fingerprint(r/"space.json"),
                     configs={ref:calibration.fingerprint(cfg) for ref,cfg in self.configs.items()},
                     joint_search=self.design(), rationale_sha256=check_records.fingerprint(r/"rationale.txt"))
        protocol = dict(review_contract="zm-neuron-review/2", plan_id="rc-grid")
        fixture.dump(r, "capture.json", dict(protocol, captured_at_utc=datetime.now(timezone.utc).isoformat(),
                                             parameter_space=saved))
        fixture.dump(r, "docs/task_plan.json", dict(protocol, model_version="v1", current_model={"name":"RC"}, review=dict(
            baseline_ref="capture.json", baseline_sha256=check_records.fingerprint(r/"capture.json"),
            scientific_checks=[{"id":"time-course"}], delivery_profile="scoped")))
        runs = []
        for dest, n, state, expected in (("first",143,"completed",143),("retry",144,"failed",143),
                                         ("done",144,"completed",144)):
            subprocess.run([sys.executable,"-B","batch.py",dest,str(n),state], cwd=r, check=True, capture_output=True)
            runs.append(dict(record=dest+"/run.json"))
            report = joint_search.check_runs(r, saved, "rc-grid", runs, "v1")
            self.assertEqual(report["completed_tasks"], expected)
            self.assertEqual(report["remaining_tasks"], 144-expected)
            self.assertEqual(report["status"], "passed" if expected==144 else "incomplete")
        self.assertEqual(report["tasks_with_failed_attempts"], 1)
        self.assertEqual(joint_search.check_runs(r, saved, "other-study", runs, "v1")["completed_tasks"], 0)
        self.assertEqual(joint_search.check_runs(r, saved, "rc-grid", runs, "v2")["completed_tasks"], 0)
        altered = dict(saved, joint_search=dict(saved["joint_search"], development_tasks=0))
        with self.assertRaisesRegex(ValueError, "任务数"):
            joint_search.check_runs(r, altered, "rc-grid", [], "v1")
        table = r / "done/fit.csv"
        lines = table.read_text().splitlines()
        for variant, message in (
                ([lines[0] + ",status", *(line + ",completed" for line in lines[1:])], "表头重名"),
                ([*lines, lines[1].replace("completed", "failed")], "状态冲突"),
                ([*lines, lines[1] + ",extra"], "行与表头不符")):
            with self.subTest(message=message):
                table.write_text("\n".join(variant) + "\n")
                record = fixture.read(r, "done/run.json")
                record["output_sha256"]["done/fit.csv"] = check_records.fingerprint(table)
                fixture.dump(r, "done/run.json", record)
                with self.assertRaisesRegex(ValueError, message):
                    joint_search.check_runs(r, saved, "rc-grid", runs, "v1")
        (r / "done/fit.csv").write_text("config_ref,condition,repeat,status\n")
        with self.assertRaises(ValueError):
            joint_search.check_runs(r, saved, "rc-grid", runs, "v1")

    def test_same_named_reference_must_match_the_preserved_config(self):
        ref = self.grid["reference_ref"]
        self.configs[ref] = dict(self.configs[ref], undeclared=True)
        with self.assertRaisesRegex(ValueError, "原始配置与同名候选"):
            self.design()

    def test_whitespace_does_not_create_an_extra_repetition(self):
        self.grid["repeats"] = [1, "1 "]
        with self.assertRaisesRegex(ValueError, "repeats"):
            self.design()

    def test_dimensioned_rc_grid_including_an_original_and_24_candidates(self):
        self.grid["units"] = {"/R": "MΩ", "/C": "pF", "/tau": "ms", "/gain": "1"}
        formula = {"operation": "product", "operands": ["/R", "/C"]}
        self.grid["derived"] = {"/tau": formula}
        for ref, cfg in self.configs.items():
            cfg.update(tau=cfg["R"] * cfg["C"] / 1000)
            fixture.dump(self.root, ref, cfg)
        self.assertEqual(self.design()["units"]["/tau"], "ms")
        formula["operands"].append(0.001)
        with self.assertRaisesRegex(ValueError, "派生量与方程"):
            self.design()
        formula["operands"].pop()
        self.configs["cfg/p23.json"]["tau"] *= 1000
        with self.assertRaisesRegex(ValueError, "cfg/p23.json"):
            self.design()
        self.grid["units"]["/tau"] = "mV"
        with self.assertRaisesRegex(ValueError, "Incompatible dimensions"):
            self.design()
        self.grid["units"].pop("/C")
        with self.assertRaisesRegex(ValueError, "物理单位"):
            self.design()

    def test_derived_axis_and_rounded_count_cannot_pass(self):
        self.grid["derived"] = {"/R": {"operation": "product", "operands": ["/C", "/gain"]}}
        with self.assertRaisesRegex(ValueError, "独立取值"):
            self.design()
        self.grid.pop("derived")
        self.grid["units"] = {"/R": "count", "/C": "pF", "/gain": "1"}
        self.axes["/R"][-1] = 250.0000000001
        with self.assertRaisesRegex(ValueError, "count"):
            self.design()

    def test_derived_values_follow_the_equation_and_structure_is_fixed(self):
        self.grid["derived"] = {"/tau":{"operation":"product", "operands":["/R","/C",0.001]}}
        for ref, cfg in self.configs.items():
            cfg.update(tau=cfg["R"] * cfg["C"] / 1000, model="RC")
            fixture.dump(self.root, ref, cfg)
        self.assertEqual(self.design()["cartesian"], 24)
        changed = self.configs["cfg/p1.json"]
        changed["tau"] += 1
        with self.assertRaisesRegex(ValueError, "派生量与方程"):
            self.design()
        changed["tau"] -= 1
        changed["model"] = "instant"
        with self.assertRaisesRegex(ValueError, "方程或结构"):
            self.design()

    def test_normal_capture_checks_declared_grid(self):
        root = self.root / "ordinary"
        capture = review_project.capture_review
        def register(project, **kwargs):
            space = fixture.read(root, "data/space.json")
            space["joint_search"] = dict(mode="full", axes={"/drive_mV":[24,25,26,27]},
                reference_ref="model/config.json", conditions=["rest"], repeats=[1], task_output="jobs.csv")
            fixture.dump(root, "data/space.json", space)
            return capture(project, **kwargs)
        with patch.object(review_project, "capture_review", register), self.assertRaisesRegex(ValueError, "遗漏 1 组"):
            fixture.create(root, parameter_space=True)

    def test_full_model_delivery_keeps_unrun_joint_work_open(self):
        import optimization_round_case as case
        root, config = case.prepare(self.root / "study")
        first, old, candidate = case.run_initial(root, config)
        base, other = "data/fit_a.json", "data/fit_b.json"
        case.dump(root, base, candidate)
        case.dump(root, other, dict(candidate, drive_mV=26))
        case.dump(root, "data/fit_plan.json", dict(config_refs=[base, other], rationale_ref="docs/model_spec.md",
            joint_search=dict(mode="full", axes={"/drive_mV": [candidate["drive_mV"], 26]}, reference_ref=base,
                              conditions=["rest"], repeats=[1,2], task_output="fit_tasks.csv")))
        original = case.make_plan
        def with_grid(*args):
            plan = original(*args)
            plan["review"]["parameter_space_ref"] = "data/fit_plan.json"
            return plan
        with patch.object(case, "make_plan", with_grid):
            result = case.finish_case(root, first, old, candidate)
        self.assertFalse(result["final_model_ready"])
        self.assertTrue(result["continue_now"])
        audit = result["checks"]["completion_review"]
        self.assertEqual(audit["checks"]["joint_search"]["remaining_tasks"], 4)
        self.assertIn("联合搜索", result["next_action"])


if __name__ == "__main__":
    unittest.main()
