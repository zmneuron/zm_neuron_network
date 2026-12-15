"""Deterministic integration tests. The numbers describe a manufactured model."""
from __future__ import annotations

import copy
import inspect
import json
import math
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from check_records import fingerprint
from solver_accuracy import check_solver_accuracy


def integrate(h, times):
    # Voltage relative to rest. Cell b stays at rest and couples into a.
    a = b = current = 0.0
    values, events = [a], []
    for t in times[:-1]:
        if t == 4:
            current = 200.0
            events.append(dict(time_ms=t, channel="Iext", target="a", kind="set", value=current, unit="pA"))
        a, b = a + h * (-a + 0.1 * current + (b - a)) / 20, b - h * b / 20
        values.append(a)
    return values, events


def analytic(times):
    return [10.0 * (1 - math.exp(-max(0, t - 4) / 10)) for t in times]


class SolverAccuracy(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.config = dict(tau_ms=20.0, duration_ms=40.0, dt_ms=0.5, seed=41)
        self.units = {"/dt_ms": "ms", "/duration_ms": "ms"}
        self.network = dict(cells=dict(path="cells.csv"), connections=dict(path="edges.csv", weight_unit="nS", delay_unit="ms"))
        (self.root / "cells.csv").write_text("cell_id,population\na,E\nb,E\n", encoding="utf8")
        (self.root / "edges.csv").write_text("source_id,target_id,projection,weight,delay\nb,a,gap,10,0\n", encoding="utf8")
        common = dict(mode="deterministic_trace", target="a", quantity="Vm", unit="mV", window_ms=[0, 40], sample_ms=1)
        self.spec = dict(**common, dt_path="/dt_ms", atol=0.12, runs=["h.json", "half.json", "quarter.json"], reference="exact.json")
        for file, h in zip([*self.spec["runs"], self.spec["reference"]], [1.0, 0.5, 0.25, None]):
            times = [i * (h or 1) for i in range(round(40 / (h or 1)) + 1)]
            raw = dict(**common, config=dict(self.config), equations="tau*dVa/dt=-Va+R*I+Rg*(Vb-Va), tau*dVb/dt=-Vb",
                       parameters=dict(tau_ms=20, resistance_MOhm=100, coupling_nS=10),
                       initial_state={"a": {"Vm": 0}, "b": {"Vm": 0}}, network=self.network,
                       duration_ms=40, time_unit="ms", time_ms=times)
            if h is not None:
                source, fn = "model.py", integrate
                values, events = integrate(h, times)
                raw.update(dt_ms=h, solver="euler", values=values, inputs=events)
                raw["config"]["dt_ms"] = h
            else:
                source, fn = "exact.py", analytic
                raw["config"].pop("dt_ms")
                raw.update(solver="analytic", values=analytic(times),
                           inputs=[dict(time_ms=4, channel="Iext", target="a", kind="set", value=200, unit="pA")])
            (self.root / source).write_text("import math\n" + inspect.getsource(fn), encoding="utf8")
            raw["code_sha256"] = {source: fingerprint(self.root / source)}
            self.save(file, raw)

    def save(self, file, raw):
        (self.root / file).write_text(json.dumps(raw), encoding="utf8")

    def load(self, file):
        return json.loads((self.root / file).read_text(encoding="utf8"))

    def check(self):
        result = check_solver_accuracy(self.root, self.spec, config=self.config, network=self.network, units=self.units)
        json.dumps(result, allow_nan=False)
        return result

    def assert_invalid(self, file, changes):
        original = self.load(file)
        for change in changes:
            with self.subTest(file=file, field=list(change)):
                self.save(file, dict(original, **change))
                result = self.check()
                self.assertEqual(result["status"], "inconclusive", result)
                self.assertTrue(result["issues"])
        self.save(file, original)

    def test_real_integration_and_production_step_have_individual_bounds(self):
        original = copy.deepcopy((self.spec, self.config, self.network))
        files = {p: p.read_bytes() for p in self.root.iterdir()}
        result = self.check()
        self.assertEqual(result["status"], "passed", result)
        self.assertEqual(result["production_run"], "half.json")
        self.assertEqual(result["sample_count"], 41)
        self.assertEqual(result["refinement"], "decreasing")
        self.assertEqual([r["status"] for r in result["runs"]], ["failed", "passed", "passed"])
        for row, error in zip(result["runs"], [0.1920100107, 0.0939351876, 0.0464700128]):
            self.assertAlmostEqual(row["max_abs_to_reference"], error, places=9)
        self.assertEqual(original, (self.spec, self.config, self.network))
        self.assertEqual(files, {p: p.read_bytes() for p in self.root.iterdir()})
        self.config["dt_ms"] = 1
        self.assertEqual(self.check()["status"], "failed")
        self.config["dt_ms"] = 0.25
        self.assertEqual(self.check()["status"], "passed")
        self.spec["production_dt_ms"] = 0.5
        self.assertEqual(self.check()["status"], "inconclusive")

    def test_without_reference_only_finer_comparisons_are_supported(self):
        self.spec.pop("reference")
        result = check_solver_accuracy(self.root, self.spec)
        self.assertLess(result["max_abs"]["coarse_medium"], self.spec["atol"])
        self.assertGreater(result["max_abs"]["coarse_fine"], self.spec["atol"])
        self.assertEqual(result["status"], "failed")
        self.assertEqual(result["scope"], "sampled_trace_step_sensitivity")
        self.assertEqual(self.check()["status"], "passed")
        for step in (0.25, 0.125):
            self.config["dt_ms"] = step
            self.assertEqual(self.check()["status"], "inconclusive")

    def test_same_seed_does_not_establish_identical_delivery(self):
        event = self.load("half.json")["inputs"][0]
        changes = [dict(inputs=[]), dict(inputs=[event, event]), dict(inputs=[dict(seed=41)])]
        changes.extend(dict(inputs=[dict(event, **change)]) for change in [
            dict(time_ms=4.5), dict(time_ms=4.01), dict(target="b"), dict(value=199),
            dict(channel="I2"), dict(unit="nA"), dict(kind="impulse"), dict(value=True)])
        self.assert_invalid("half.json", changes)
        self.assert_invalid("exact.json", [dict(inputs=[])])

    def test_realized_parameters_equations_code_and_unobserved_cell_must_match(self):
        raw = self.load("half.json")
        self.assert_invalid("half.json", [
            dict(config=dict(self.config, tau_ms=21)), dict(parameters=dict(raw["parameters"], tau_ms=21)),
            dict(initial_state={"a": {"Vm": 0}, "b": {"Vm": 2}}), dict(initial_state={"a": {"Vm": 0}}),
            dict(equations="tau*dVa/dt=-Va"), dict(solver="backward_euler"), dict(mode="stochastic"),
            dict(code_sha256=self.load("exact.json")["code_sha256"]), dict(code_sha256={})])
        self.config["tau_ms"] = 19
        self.assertEqual(self.check()["status"], "inconclusive")
        self.config["tau_ms"] = 20
        (self.root / "model.py").write_text("changed", encoding="utf8")
        self.assertEqual(self.check()["status"], "inconclusive")

    def test_current_network_and_reference_must_identify_the_same_realized_contacts(self):
        (self.root / "other.csv").write_text("source_id,target_id,projection,weight,delay\nb,a,gap,9,0\n", encoding="utf8")
        (self.root / "changed.csv").write_text("cell_id,population\na,E\nb,I\n", encoding="utf8")
        variants = [dict(self.network, connections=dict(self.network["connections"], path="other.csv")),
                    dict(self.network, cells={"path": "changed.csv"}),
                    dict(self.network, connections=dict(self.network["connections"], weight_unit="uS"))]
        for file in ("quarter.json", "exact.json"):
            self.assert_invalid(file, [dict(network=variant) for variant in variants])
        for self.network in variants:
            self.assertEqual(self.check()["status"], "inconclusive")

    def test_current_run_is_bound_to_the_selected_step(self):
        self.network["run_id"] = "run-7"
        self.assertEqual(self.check()["status"], "inconclusive")
        self.save("half.json", dict(self.load("half.json"), run_id="run-7"))
        self.assertEqual(self.check()["status"], "passed")
        self.network["stimulus"] = dict(run_id="run-8")
        self.assertEqual(self.check()["status"], "inconclusive")

    def test_consistently_wrong_delivery_across_all_steps(self):
        self.spec["input_channels"] = {"electrode": "Iext"}
        self.network["stimulus"] = dict(run_id="r1", commands_path="/stim", start_path="/start",
                                        stop_path="/duration_ms", records="delivery.csv")
        extra = dict(start=0, stim=[dict(source_id="electrode", target_id="a", kind="step", at=3, delay=1,
                                         duration=36, value=0.2, enabled=True)])
        self.units.update({"/start": "ms", "/stim/0/at": "ms", "/stim/0/delay": "ms",
                           "/stim/0/duration": "ms", "/stim/0/value": "nA"})
        self.config.update(extra)
        paths = [*self.spec["runs"], self.spec["reference"]]
        for i, file in enumerate(paths):
            raw = self.load(file)
            raw.update(run_id=f"r{i}")
            raw["config"].update(extra)
            self.save(file, raw)
        result = self.check()
        self.assertEqual(result["status"], "passed", result)
        self.assertEqual(result["stimulus_match"]["transitions"], 1)
        del self.spec["input_channels"]
        self.assertEqual(self.check()["status"], "inconclusive")
        self.spec["input_channels"] = {"electrode": "Iext"}
        for change in (dict(target="b"), dict(time_ms=5), dict(value=0.2), dict(unit="nA"),
                       dict(channel="wrong"), dict(kind="impulse")):
            for file in paths:
                raw = self.load(file)
                raw["inputs"] = [dict(dict(time_ms=4, target="a", channel="Iext", kind="set",
                                           value=200, unit="pA"), **change)]
                self.save(file, raw)
            with self.subTest(change=change):
                self.assertEqual(self.check()["status"], "inconclusive")

    def test_duplicate_run_id_and_unresolvable_clock(self):
        from solver_accuracy import _on_grid
        for file in self.spec["runs"]:
            self.save(file, dict(self.load(file), run_id="one-id"))
        self.assertEqual(self.check()["status"], "inconclusive")
        for time, step in ((1e12 + 0.25, 1), (1e-12, 1), (2**53, 1)):
            with self.assertRaises(ValueError):
                _on_grid(time, step)

    def spiking(self):
        self.spec = dict(mode="deterministic_spikes", criterion="timing", dt_path="/dt_ms", window_ms=[2, 35],
                         atol_ms=0.3, runs=self.spec["runs"])
        for i, file in enumerate(self.spec["runs"]):
            raw = self.load(file)
            for key in ("target", "sample_ms", "quantity", "unit", "values", "time_ms"):
                raw.pop(key)
            raw.update(mode=self.spec["mode"], window_ms=[2, 35], event_definition="upward 0 mV crossing",
                       run_id=f"r{i}", spikes_ms={"a": [1, (4, 4.5, 4.75)[i], 10, 35], "b": []})
            self.save(file, raw)

    def test_spike_count_stability_does_not_establish_timing(self):
        self.spiking()
        result = self.check()
        self.assertEqual(result["status"], "passed", result)
        self.assertEqual([r["status"] for r in result["runs"]], ["failed", "passed", "inconclusive"])
        self.assertEqual(result["pairwise"][1]["max_shift_ms"], 0.75)
        self.assertEqual(result["pairwise"][2]["spikes_first"], 2)
        self.spec.update(criterion="count")
        self.assertEqual(self.check()["status"], "inconclusive")  # cannot silently ignore the timing limit
        self.spec.pop("atol_ms")
        self.config["dt_ms"] = 1.0
        self.assertEqual(self.check()["status"], "passed")
        self.config["dt_ms"] = 0.25
        self.assertEqual(self.check()["status"], "inconclusive")

    def test_equal_network_count_with_a_spike_in_another_cell_fails(self):
        self.spiking()
        raw = self.load("quarter.json")
        raw["spikes_ms"] = {"a": [4.75], "b": [10]}
        self.save("quarter.json", raw)
        result = self.check()
        self.assertEqual(result["status"], "failed", result)
        row = result["pairwise"][2]
        self.assertEqual(row["changed_cells"], 2)
        self.assertIsNone(row["max_shift_ms"])
        self.assertEqual(row["spikes_first"], row["spikes_second"])

    def test_cumulative_shift_over_extra_refinements_is_not_hidden(self):
        self.spiking()
        other = self.load("quarter.json")
        other.update(run_id="eighth", dt_ms=0.125, spikes_ms={"a":[4.875, 10], "b":[]})
        other["config"]["dt_ms"] = other["dt_ms"]
        self.save("eighth.json", other)
        self.assertEqual(self.check()["status"], "passed")
        self.spec["runs"].append("eighth.json")
        result = self.check()
        self.assertEqual(result["status"], "failed",result)
        self.assertEqual(result["runs"][1]["worst_shift_ms"], 0.375)
        self.assertEqual(len(result["pairwise"]), 6)
        self.assertEqual(result["runs"][2]["status"], "passed")
        self.assertEqual(result["runs"][3]["status"], "inconclusive")

    def test_additional_native_trace_participates_in_all_comparisons(self):
        other = self.load("quarter.json")
        times = [i/8 for i in range(321)]
        other.update(dt_ms=0.125, time_ms=times, values=integrate(0.125, times)[0])
        other["config"]["dt_ms"] = other["dt_ms"]
        self.save("eighth.json", other)
        self.spec["runs"].append("eighth.json")
        result = self.check()
        self.assertEqual(result["status"], "passed", result)
        self.assertEqual(len(result["pairwise"]), 6)
        other["values"][80] += 3
        self.save("eighth.json", other)
        self.assertEqual(self.check()["status"], "failed")

    def test_silence_not_timing_and_recorded_event_times_are_checked(self):
        self.spiking()
        self.assert_invalid("half.json", [dict(spikes_ms=v) for v in (
            {"a": []}, {"a": [2, 2], "b": []}, {"a": [0.1], "b": []},
            {"a": [0, 40.5], "b": []}, {"a": [10, 4], "b": []}, {"a": [True], "b": []})])
        self.assert_invalid("half.json", [dict(event_definition="other detector")])
        for file in self.spec["runs"]:
            self.save(file, dict(self.load(file), spikes_ms=dict(a=[], b=[])))
        self.assertEqual(self.check()["status"], "inconclusive")
        self.spec.update(criterion="count")
        self.spec.pop("atol_ms")
        self.assertEqual(self.check()["status"], "passed")

    def test_replay_solver_cannot_supply_different_spikes_even_outside_window(self):
        self.spiking()
        self.network["synapse_replay"] = dict(run_id="r1", spikes="export.csv")
        path = self.root/"export.csv"
        rows = "run_id,cell_id,time_ms\nr1,a,1\nr1,a,4.5000000001\nr1,a,10\nr1,a,35\n"
        path.write_text(rows, encoding="utf8")
        self.assertEqual(self.check()["status"], "passed")
        path.write_text(rows.replace("r1,a,35", "r1,a,36"), encoding="utf8")
        self.assertEqual(self.check()["status"], "inconclusive")

    def test_equal_subwindow_and_nested_time_parameters(self):
        self.spec.update(dt_path="/clock/h", duration_path="/clock/stop", window_ms=[8, 20])
        self.units = {"/clock/h": "ms", "/clock/stop": "ms"}

        def move_clock(cfg):
            cfg["clock"] = {"stop": cfg.pop("duration_ms")}
            if "dt_ms" in cfg:
                cfg["clock"]["h"] = cfg.pop("dt_ms")

        move_clock(self.config)
        for file in [*self.spec["runs"], self.spec["reference"]]:
            raw = self.load(file)
            raw["window_ms"] = self.spec["window_ms"]
            move_clock(raw["config"])
            self.save(file, raw)
        result = self.check()
        self.assertEqual(result["status"], "passed", result)
        self.assertEqual(result["sample_count"], 13)

    def test_units_windows_duration_and_every_native_sample_are_checked(self):
        times = self.load("half.json")["time_ms"]
        times[3] = times[2]  # Hidden by common-grid subsampling.
        self.assert_invalid("half.json", [
            dict(time_ms=times), dict(time_ms=times[:-1]), dict(window_ms=[1, 40]), dict(window_ms=[0, 39]),
            dict(sample_ms=2), dict(quantity="I"), dict(target="b"), dict(unit="V"), dict(time_unit="s"),
            dict(duration_ms=39), dict(dt_ms=0.2), dict(dt_ms=True)])
        self.assert_invalid("exact.json", [dict(time_ms=times), dict(window_ms=[0, 39]), dict(dt_ms=1)])
        self.units["/dt_ms"] = "s"
        self.assertEqual(self.check()["status"], "inconclusive")

    def test_nonfinite_or_missing_raw_data_and_partial_or_reordered_series(self):
        original = self.load("quarter.json")
        for invalid in (math.inf, -math.inf, math.nan, True, None, "0"):
            values = list(original["values"])
            values[3] = invalid
            self.assert_invalid("quarter.json", [dict(values=values)])
        for change in [dict(runs=self.spec["runs"][1:]), dict(runs=self.spec["runs"][::-1]),
                       dict(reference="missing.json"), dict(mode="chaotic"), dict(atol=math.inf), dict(sample_ms=0),
                       dict(window_ms=[2, 2]), dict(window_ms=[0, 45]), dict(production_dt_ms=False)]:
            result = check_solver_accuracy(self.root, dict(self.spec, **change))
            self.assertEqual(result["status"], "inconclusive", result)
        original.pop("values")
        self.save("quarter.json", dict(original, summary={"passed": True, "max_error": 0}))
        self.assertEqual(self.check()["status"], "inconclusive")

    def test_identical_but_biased_trajectories_fail_against_analytic_solution(self):
        for file in self.spec["runs"]:
            raw = self.load(file)
            raw.update(values=[0.0] * len(raw["values"]), summary={"passed": True, "max_error": 0.0})
            self.save(file, raw)
        report = self.check()
        self.assertEqual(report["refinement"], "unchanged")
        self.assertEqual(report["status"], "failed", report)
        self.assertGreater(report["runs"][1]["max_abs_to_reference"], 9)

    def test_noncontracting_refinement_cannot_pass_by_tolerance_alone(self):
        self.spec.pop("reference")
        for file, value in zip(self.spec["runs"], (0.0, 0.01, 0.09)):
            raw = self.load(file)
            raw["values"][1:] = [value] * (len(raw["values"]) - 1)
            self.save(file, raw)
        result = self.check()
        self.assertEqual(result["status"], "failed", result)
        self.assertEqual(result["refinement"], "nondecreasing")
        self.assertLess(max(result["max_abs"].values()), self.spec["atol"])

    def test_contracting_differences_do_not_override_growing_analytic_error(self):
        for file, bias in zip(self.spec["runs"], (0.0, 0.05, 0.06)):
            raw = self.load(file)
            raw["values"] = analytic(raw["time_ms"])
            raw["values"][-1] += bias
            self.save(file, raw)
        result = self.check()
        self.assertEqual(result["refinement"], "decreasing")
        self.assertEqual(result["status"], "failed", result)
        self.assertIn("误差增大", result["issues"][0])


if __name__ == "__main__":
    unittest.main()
