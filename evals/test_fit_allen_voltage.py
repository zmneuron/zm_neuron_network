import hashlib
from pathlib import Path
import sys
import tempfile
import unittest
from contextlib import nullcontext
from unittest.mock import patch

import numpy as np

import fit_allen_joint_grid as joint_grid
import fit_allen_voltage as voltage
from fit_allen_voltage import BINS_MS, Sweep, evaluate, fit


class VoltageFitTests(unittest.TestCase):
    def test_hdf5_is_needed_only_for_reading_a_verified_recording(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(sys.modules, {"h5py": None}):
            path = Path(folder) / "small-test-file.nwb"
            path.write_bytes(b"synthetic test")
            with self.assertRaisesRegex(ValueError, "original Allen"):
                with voltage.open_specimen(path):
                    self.fail("An unrelated file cannot be used")
            with patch.object(voltage, "FILE_SHA256", hashlib.sha256(path.read_bytes()).hexdigest()):
                with self.assertRaisesRegex(ModuleNotFoundError, "NWB.*h5py"):
                    with voltage.open_specimen(path):
                        self.fail("A file reader is necessary for this step")

    def test_existing_figure_is_preserved_before_loading_plotting_tools(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict(sys.modules, {"matplotlib": None}):
            path = Path(folder) / "voltage.png"
            path.write_bytes(b"existing figure")
            for target in (path, path.with_suffix("")):
                with self.assertRaises(FileExistsError):
                    voltage.plot_comparison(None, {}, target)
            self.assertEqual(path.read_bytes(), b"existing figure")

    def test_ambiguous_limits_fail_before_the_original_recording_is_opened(self):
        import subprocess
        with tempfile.TemporaryDirectory() as tmp:
            limits = Path(tmp)/"limits.json"
            for data in ('{"training_rmse_mv":0,"training_rmse_mv":2}',
                         '{"late_rmse_mv":1e-9999}', '{"early_rmse_mv":NaN}'):
                limits.write_text(data, encoding="utf8")
                result = subprocess.run([sys.executable, "-I", "-S", "-B", "-X", "utf8", joint_grid.__file__,
                                         "never-open.nwb", "--development-limits", str(limits)],
                                        capture_output=True, encoding="utf8", cwd=tmp, timeout=40)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("ValueError: limits.json", result.stderr)
                self.assertNotIn("FileNotFoundError", result.stderr)
        with patch.object(joint_grid, "open_specimen") as opening, self.assertRaises(ValueError):
            joint_grid.run(None, development_limits={"early_rmse_mv":10**600})
        opening.assert_not_called()

    def test_recover_known_rc_from_sampled_voltages(self):
        fs = 20_000
        t_ms = 1000 * np.arange(fs) / fs
        training = []
        for number, current in enumerate((-70, -30)):
            delta = 140 * current / 1000 * (1 - np.exp(-t_ms / 13))
            edges = np.rint(BINS_MS * fs / 1000).astype(int)
            bins = np.array([delta[start:stop].mean() for start, stop in edges])
            training.append(Sweep(number, current, fs, -70, bins))
        model = fit(training, range(1, 81))
        self.assertAlmostEqual(model["R_Mohm"], 140)
        self.assertEqual(model["tau_ms"], 13)
        self.assertLess(model["training_rmse_mv"], 1e-12)

    def test_early_and_late_components_have_equal_weight(self):
        sweep = Sweep(1, -50, 20_000, -70, np.array([-8.0] * 20 + [-12.0]))
        model = fit([sweep], [0])
        metrics = evaluate(sweep, model)
        self.assertAlmostEqual(model["R_Mohm"], 200)
        self.assertAlmostEqual(metrics["early_rmse_mv"], 2)
        self.assertAlmostEqual(metrics["late_model_minus_measured_mv"], 2)
        self.assertAlmostEqual(metrics["weighted_rmse_mv"], 2)

    def test_development_comparison_distinguishes_gain_and_time_course(self):
        fs = 20_000
        t_ms = 1000 * np.arange(fs) / fs
        edges = np.rint(BINS_MS * fs / 1000).astype(int)

        def compare(mv_per_pa):
            bins = np.array([mv_per_pa[start:stop].mean() for start, stop in edges])

            def read(_nwb, number, current):
                self.assertIn(number, joint_grid.TRAIN)
                return Sweep(number, current, fs, -75, current * bins)

            with patch.object(joint_grid, "open_specimen", return_value=nullcontext(None)), \
                    patch.object(joint_grid, "read_sweep", side_effect=read) as reader:
                result = joint_grid.run(None, development_only=True)
            self.assertEqual([c.args[1:] for c in reader.call_args_list], list(joint_grid.TRAIN.items()))
            self.assertEqual(result["data_use"], "development_only")
            return result

        constant = compare(np.full(fs, 0.185))
        ohmic = constant["fitted_models"]["ohmic"]
        self.assertAlmostEqual(ohmic["parameters"]["R_Mohm"], 185)
        self.assertAlmostEqual(ohmic["training_rmse_mv"], 0)
        self.assertGreater(min(row["training_rmse_mv"] for row in constant["fixed_ohmic"]), 0.1)
        self.assertAlmostEqual(constant["per_sweep_constant_lower_bound"]["training_rmse_mv"], 0)

        dynamic = compare(0.185 * (1 - np.exp(-t_ms / 12)))
        rc = dynamic["fitted_models"]["RC"]
        bound = dynamic["per_sweep_constant_lower_bound"]
        self.assertEqual(rc["parameters"]["tau_ms"], 12)
        self.assertAlmostEqual(rc["parameters"]["R_Mohm"], 185)
        self.assertLess(rc["training_rmse_mv"], bound["training_rmse_mv"])
        self.assertLessEqual(bound["training_rmse_mv"], dynamic["fitted_models"]["ohmic"]["training_rmse_mv"] + 1e-12)
        for row, sweep in zip(bound["sweeps"], rc["sweeps"]):
            observed = np.array([window["measured_delta_mv"] for window in sweep["windows"]])
            best = (observed[:-1].mean() + observed[-1]) / 2
            mse = (np.mean((observed[:-1] - best) ** 2) + (observed[-1] - best) ** 2) / 2
            self.assertAlmostEqual(row["best_constant_delta_mv"], best)
            self.assertAlmostEqual(row["weighted_rmse_mv"], np.sqrt(mse))
            self.assertEqual(row["constant_late_minus_first_mv"], 0)
            self.assertAlmostEqual(row["RC_late_minus_first_mv"], row["measured_late_minus_first_mv"])

    def test_joint_grid_and_frozen_predictions(self):
        fs = 20_000
        times = 1000 * np.arange(fs) / fs
        unit_response = 0.2 * (1 - np.exp(-times / 16))  # 200 MΩ, 80 pF, in mV per pA.
        edges = np.rint(BINS_MS * fs / 1000).astype(int)
        bins = np.array([unit_response[start:stop].mean() for start, stop in edges])

        def compare(offset, *, limits=None, development_only=False, forbid_holdout=False):
            def read(_nwb, number, current):
                if forbid_holdout:
                    self.assertIn(number, joint_grid.TRAIN)
                measured = current * bins
                if number == joint_grid.NEW_SWEEP:
                    measured = measured + offset
                return Sweep(number, current, fs, -75, measured)

            with patch.object(joint_grid, "open_specimen", return_value=nullcontext(None)), \
                    patch.object(joint_grid, "read_sweep", side_effect=read):
                return joint_grid.run(None, development_only=development_only, development_limits=limits)

        clean, shifted = compare(0), compare(5)
        self.assertEqual(clean["frozen_models"], shifted["frozen_models"])
        self.assertEqual(clean["frozen_models"]["joint_RC"], {"R_Mohm": 200, "C_pF": 80, "tau_ms": 16})
        rows = clean["development_grid"]
        self.assertEqual(len({(r["parameters"]["R_Mohm"], r["parameters"]["C_pF"]) for r in rows}), 9)
        self.assertEqual(clean["grid_condition_evaluations"], 36)
        for row in rows:
            p = row["parameters"]
            self.assertEqual(p["tau_ms"], p["R_Mohm"] * p["C_pF"] / 1000)
            self.assertEqual({s["sweep"] for s in row["sweeps"]}, {23, 24, 26, 27})
        final = shifted["held_out"]["joint_RC"]
        self.assertEqual(final["sweep"], 22)
        self.assertEqual(len(final["windows"]), len(BINS_MS))
        self.assertAlmostEqual(final["weighted_rmse_mv"], 5)
        for window in final["windows"]:
            self.assertAlmostEqual(window["predicted_delta_mv"] - window["measured_delta_mv"], -5)
            self.assertAlmostEqual(window["model_minus_measured_mv"], -5)
            self.assertAlmostEqual(window["absolute_error_mv"], 5)

        limits = {"early_rmse_mv": 3, "late_rmse_mv": 0.25}
        development = compare(20, limits=limits, development_only=True, forbid_holdout=True)
        self.assertNotIn("held_out", development)
        accepted = development["compatible_parameters"]
        self.assertGreater(len(accepted), 1)
        expected = [r["parameters"] for r in development["development_grid"]
                    if r["early_rmse_mv"] <= 3 and r["late_rmse_mv"] <= 0.25]
        self.assertEqual(accepted, expected)
        tested = compare(20, limits=limits)
        self.assertEqual([r["parameters"] for r in tested["held_out_compatible"]], accepted)
        self.assertEqual(tested["frozen_models"]["joint_RC"], clean["frozen_models"]["joint_RC"])

    def test_no_eligible_candidate_keeps_test_sweep_unopened(self):
        def read(_nwb, number, current):
            self.assertIn(number, joint_grid.TRAIN)
            return Sweep(number, current, 20000, -75, np.full(len(BINS_MS), 3.14159))
        with patch.object(joint_grid, "open_specimen", return_value=nullcontext(None)), \
                patch.object(joint_grid, "read_sweep", side_effect=read):
            result = joint_grid.run(None, development_limits={"training_rmse_mv": 0})
        self.assertEqual(result["compatible_parameters"], [])
        self.assertEqual(result["held_out"], {})
        self.assertEqual(len(result["development_grid"]), 9)


if __name__ == "__main__":
    unittest.main()
