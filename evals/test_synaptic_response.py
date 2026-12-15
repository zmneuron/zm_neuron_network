"""Compare direct sums with recurrence and exercise incorrect saved synaptic states."""
from __future__ import annotations

import math
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "evals"))
import test_check_model as base


class SynapticResponse(unittest.TestCase):
    def setUp(self):
        self.data = base.ModelChecks()
        self.data.setUp()
        self.addCleanup(self.data.doCleanups)
        for name, value in (("step", 0.5), ("stop", 5), ("tau_e", 1), ("tau_i", 2)):
            self.data.add_mapped_quantity(name, value, "ms", value, "ms")
        self.spec = dict(run_id="replay", mode="exponential_conductance", sample_phase="after_arrivals",
                         dt_path="/step", duration_path="/stop", atol_nS=1e-12, spikes="spikes.csv",
                         traces="g.csv", channels={"E": dict(projections=["E_I"], tau_path="/tau_e", mode="response"),
                                                   "I": dict(projections=["I_E"], tau_path="/tau_i", mode="response")})
        self.data.network["synapse_replay"] = self.spec
        self.spikes = [dict(run_id="replay", cell_id=src, time_ms=t) for src, t in
                       (("a", 0), ("b", 0), ("c", 1.5), ("a", 2), ("a", 4.5), ("b", 5))]
        self.make_traces()

    def make_traces(self, silent=False):
        self.rows = []
        after = self.spec["sample_phase"] == "after_arrivals"
        # Direct Green's function sum, independent of the recurrence in the checker.
        for channel, tau, target, events in (("E", 1, "c", [(0.5, 1), (0.5, 1), (2.5, 1), (5, 1)]),
                                             ("I", 2, "a", [(2.5, 2)])):
            for cell in "abc":
                for i in range(11):
                    t = i / 2
                    value = sum(w * math.exp(-(t - arrival)/tau) for arrival, w in events
                                if not silent and cell == target and (t > arrival or (t == arrival and after)))
                    self.rows.append(dict(run_id="replay", channel=channel, cell_id=cell, time_ms=t, g_nS=value))

    def check(self):
        base.write_csv(self.data.root / "spikes.csv", ["run_id", "cell_id", "time_ms"], self.spikes)
        base.write_csv(self.data.root / "g.csv", ["run_id", "channel", "cell_id", "time_ms", "g_nS"], self.rows)
        return self.data.check()

    def passed(self):
        result = self.check()
        self.assertEqual(result["status"], "passed", result)
        self.assertTrue(result["synapses_checked"])
        return result["summary"]["synapse_replay"]["channels"]

    def failed(self, key="synapse_replay"):
        self.data.assert_issue(self.check(), key)

    def test_direct_superposition_and_both_sampling_orders(self):
        for phase, count in (("after_arrivals", 4), ("before_arrivals", 3)):
            self.spec["sample_phase"] = phase
            self.make_traces()
            result = self.passed()
            self.assertEqual(result["E"]["arrivals"], count)
            self.assertEqual(result["I"]["arrivals"], 1)
            self.assertLess(result["E"]["max_error_nS"], 1e-14)
            self.assertEqual(sum(v["samples"] for v in result.values()), 66)

    def test_wrong_order_or_decay_and_nonconductance(self):
        self.spec["sample_phase"] = "before_arrivals"
        self.failed()
        self.spec["sample_phase"] = "after_arrivals"
        self.spec["channels"]["E"]["tau_path"] = "/tau_i"
        self.failed()
        self.spec["channels"]["E"]["tau_path"] = "/tau_e"
        self.data.network["connections"]["weight_unit"] = "pA"
        for row in self.data.rows:
            if row["parameter_id"].startswith("w_"):
                row.update(model_unit="pA", source_unit="pA")
        self.failed()

    def test_native_weight_and_delay_units_are_converted(self):
        self.data.network["connections"].update(weight_unit="uS", delay_unit="s")
        for row in self.data.edges:
            row["weight"] /= 1000
            row["delay"] /= 1000
        self.passed()
        self.data.edges[0]["delay"] += 0.0005
        self.failed()

    def test_shifted_or_wrong_spikes_and_invalid_clocks(self):
        original = self.spikes[0]
        for change in (dict(time_ms=0.5), dict(time_ms=0.1), dict(time_ms=1e-12), dict(time_ms=-1),
                       dict(time_ms=2), dict(time_ms=6), dict(cell_id="missing"), dict(cell_id="c"), dict(run_id="old")):
            with self.subTest(change=change):
                self.spikes[0] = dict(original, **change)
                self.failed()

    def test_bad_state_or_target_and_even_one_missing_sample(self):
        original = self.rows[23]
        for change in (dict(channel="I"), dict(cell_id="b"), dict(time_ms=0), dict(time_ms=1), dict(g_nS=0),
                       dict(run_id="other"), dict(g_nS=-1), dict(g_nS="nan"), dict(g_nS=2.01)):
            with self.subTest(change=change):
                self.rows[23] = dict(original, **change)
                self.failed()
        self.rows.pop(23)
        self.failed()

    def test_silent_cells_and_silent_control_are_required(self):
        self.spikes.clear()
        self.make_traces(silent=True)
        self.failed()
        for channel in self.spec["channels"].values():
            channel["mode"] = "no_input"
        self.passed()
        self.rows[0]["g_nS"] = 1e-14
        self.failed()
        self.rows = self.rows[11:]
        self.failed()

    def test_response_cannot_be_declared_silent_or_drowned_by_tolerance(self):
        self.spec["atol_nS"] = 100
        self.failed()
        self.spec["channels"]["E"]["mode"] = "no_input"
        self.spec["atol_nS"] = 1e-12
        self.failed()

    def test_uncovered_and_multiply_counted_projection(self):
        for names in ([], ["none"], ["I_E", "E_I"], ["E_I", "E_I"]):
            self.spec["channels"]["E"]["projections"] = names
            self.failed()

    def test_cross_run_mismatch_and_different_recipient(self):
        self.data.network["run_id"] = "other"
        self.failed("network_origin")
        self.data.network["run_id"] = "replay"
        self.data.edges[-1]["target_id"] = "b"
        self.failed()


if __name__ == "__main__":
    unittest.main()
