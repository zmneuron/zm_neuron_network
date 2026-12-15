"""Dependency-free tests for the optional Brian2/Optuna experiment."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import open_source_trial as trial


class TrialTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        self.reference = trial.summarize([0]*4+[14,20,25,30,34,37])

    def history(self, n, evaluated=False):
        calls = []
        names = trial.INITIAL + [f"trial_{i}" for i in range(n)] + (trial.HELD if evaluated else [])
        for name in names:
            (self.root/"runs"/name).mkdir(parents=True)
            calls.append(dict(name=name, record=f"runs/{name}/run.json", status="completed", solver_seconds=1.2))
        return dict(max_calls=28, max_candidates=24, used=len(calls), calls=calls)

    def test_initialization_withholds_both_evaluation_runs(self):
        with patch.object(trial, "environment", return_value={"python":"fixture"}), patch.object(trial, "simulate") as call:
            trial.initialize(self.root)
        self.assertEqual([item.args[1] for item in call.call_args_list], trial.INITIAL)
        self.assertTrue(all(item.args[2]["seed"] == 11 for item in call.call_args_list))

    def test_budget_reserves_two_calls_and_rejects_early_evaluation(self):
        b = self.history(24, True)
        self.assertEqual(trial.validate_budget(self.root, b, True), 24)
        with self.assertRaises(ValueError):
            trial.validate_budget(self.root, b)

    def test_incomplete_or_extra_runs_are_never_implicitly_repeated(self):
        b = self.history(2)
        self.assertEqual(trial.validate_budget(self.root, b), 2)
        for field, wrong in (("status","started"), ("record","runs/trial_0/run.json"), ("solver_seconds",True)):
            original = b["calls"][-1][field]
            b["calls"][-1][field] = wrong
            with self.subTest(field=field), self.assertRaises(ValueError):
                trial.validate_budget(self.root, b)
            b["calls"][-1][field] = original
        (self.root/"runs/evaluation").mkdir()
        with self.assertRaises(ValueError):
            trial.validate_budget(self.root, b)

    def test_reject_invalid_counts_before_creating_a_study(self):
        with patch.object(trial, "ledger", return_value=([{}]*23, None, None, None, None)), patch.object(trial, "study") as db:
            for count in (0, -1, 2, True):
                with self.subTest(count=count), self.assertRaises(ValueError):
                    trial.optimize(self.root, count)
        db.assert_not_called()

    def test_single_writer_does_not_remove_a_live_lock(self):
        with trial.writer(self.root):
            with self.assertRaises(RuntimeError), trial.writer(self.root):
                self.fail("Second writer entered")
            self.assertTrue((self.root/".trial-writer").is_file())
        self.assertFalse((self.root/".trial-writer").exists())

    def test_distribution_keeps_silent_cells_and_exact_limits(self):
        self.assertEqual(self.reference["q90_hz"], 34.3)
        self.assertEqual(self.reference["silent_fraction"], .4)
        edge = dict(self.reference, silent_fraction=.3, mean_hz=17., q90_hz=37.3)
        self.assertTrue(all(trial.assess(edge, self.reference).values()))
        self.assertFalse(trial.assess(dict(edge, silent_fraction=.2999999), self.reference)["silent_fraction"])
        with self.assertRaises(ValueError):
            trial.summarize(self.reference["sorted_rates_hz"][1:])

    def test_no_feasible_candidate_is_labeled_diagnostic(self):
        with self.assertRaises(ValueError):
            trial.choose([])
        bad = trial.candidate(1, {}, dict(self.reference, silent_fraction=.2), self.reference)
        self.assertFalse(trial.choose([bad])["calibration_accepted"])
        for acceptance in ({}, {"mean":True}, dict(mean=True, silent_fraction=1, q90=True)):
            self.assertFalse(trial.acceptable(dict(bad, acceptance=acceptance)))

    def test_check_every_limit_before_ranking_candidates(self):
        low = trial.candidate(0, {}, dict(self.reference, q90_hz=39.), self.reference)
        high = trial.candidate(1, {}, dict(self.reference, mean_hz=16.5), self.reference)
        self.assertEqual(trial.choose([low, dict(high, number=2), high])["candidate"]["number"], 1)

    def test_equal_tenths_use_the_prespecified_trial_order(self):
        a = trial.candidate(9, {}, self.reference, self.reference)
        a["errors"] = [.2,.4]
        b = dict(a, number=11, errors=[.3,.3])
        self.assertEqual(trial.choose([b,a])["candidate"]["number"], 9)

    def test_frozen_record_precedes_both_evaluation_calls(self):
        params = {"drive_mV":16., "spread_mV":5.}
        entries = [trial.candidate(0, params, self.reference, self.reference)]
        seen = []
        def monitor(root, name, config):
            self.assertEqual(trial.read(root/"adopted.json")["candidate"], entries[0])
            self.assertEqual(config["seed"], 29)
            self.assertEqual(config["offset_mV"], 1.5)
            seen.append(name)
        with patch.object(trial, "ledger", return_value=(entries,)), patch.object(trial, "study"), \
             patch.object(trial, "simulate", side_effect=monitor), patch.object(trial, "plot"), \
             patch.object(trial, "summary_from_runs", return_value=({}, entries)):
            trial.finalize(self.root)
        self.assertEqual(seen, trial.HELD)

    def test_changed_report_cannot_be_redrawn(self):
        trial.dump(self.root/"summary.json", {"joint_pass": True})
        with patch.object(trial, "summary_from_runs", return_value=({"joint_pass":False}, [])), \
             patch.object(trial, "plot") as draw, self.assertRaises(ValueError):
            trial.replot(self.root)
        draw.assert_not_called()

    def test_connections_and_voltage_must_match_the_experiment(self):
        cfg = trial.configuration(16., 5., 11)
        trial.table(self.root/"connections.csv", ["source","target","weight_mV","delay_ms"], [(0,1,.08,.4),(9,2,-.12,.4)])
        trial.table(self.root/"voltage.csv", ["time_ms","cell_0_mV","cell_9_mV"], [(t,-65,-65) for t in range(0,1200,2)])
        trial.check_signals(self.root, cfg)
        for changes in (dict(weight_I_mV=.12), dict(delay_ms=.2), dict(n_E=10), dict(duration_ms=1000.)):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                trial.check_signals(self.root, dict(cfg, **changes))


if __name__ == "__main__":
    unittest.main()
