"""A three-cell implicit-Euler circuit with analytic conductance pulses."""
from __future__ import annotations

import math
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import test_check_model as base


class MembraneBalance(unittest.TestCase):
    def setUp(self):
        data = self.data = base.ModelChecks()
        data.setUp()
        self.addCleanup(data.doCleanups)
        for name, value, unit in (("dt", 0.5, "ms"), ("stop", 3, "ms"), ("zero", 0, "ms"),
                                  ("cap", 0.001, "nF"), ("spec", 1, "uF/cm²"), ("area", 100, "um²"),
                                  ("start", -0.065, "V"), ("th", -50, "mV"), ("syn_tau", 2, "ms"),
                                  ("rev_E", 0, "mV"), ("rev_I", -80, "mV")):
            data.add_mapped_quantity(name, value, unit, value, unit)
        data.config["stim"] = []
        delivery = []
        for i, cid in enumerate("ab"):
            cmd = dict(source_id="drive", target_id=cid, at=0, delay=0, kind="step", duration=0.5,
                       value=60, enabled=True)
            data.config["stim"].append(cmd)
            for key in ("at", "delay", "duration", "value"):
                unit = "pA" if key == "value" else "ms"
                data.rows.append(dict(data.rows[0], parameter_id=f"cmd_{i}_{key}", config_path=f"/stim/{i}/{key}",
                                      integer="", source_value=str(cmd[key]), model_value=str(cmd[key]),
                                      source_unit=unit, model_unit=unit))
        for cid in "abc":
            for start, stop, value in ([(0, 0.5, 60), (0.5, 3, 0)] if cid != "c" else [(0, 3, 0)]):
                delivery.append(dict(run_id="r", source_id="drive", target_id=cid, kind="step", start=start,
                                     stop=stop, time_unit="ms", value=value, unit="pA"))
        self.write("input.csv", delivery)
        self.write("events.csv", [dict(run_id="r", cell_id=cid, time_ms=t)
                                  for cid,t in (("a",0.5),("b",0.5),("c",1.5))])
        self.spec = dict(mode="single_compartment", run_id="r", dt_path="/dt", duration_path="/stop",
                         threshold_path="/th", records="steps.csv", voltage_phase="end", atol_pA=1e-10,
                         cell_parameters={"E": dict(initial_path="/start", capacitance_path="/cap"),
                                          "I": dict(initial_path="/start", area_path="/area", specific_capacitance_path="/spec")},
                         reversals={"E": "/rev_E", "I": "/rev_I"})
        data.network.update(membrane_balance=self.spec,
            stimulus=dict(run_id="r", start_path="/zero", stop_path="/stop", commands_path="/stim", records="input.csv"),
            synapse_replay=dict(mode="exponential_conductance", run_id="r", dt_path="/dt", duration_path="/stop",
                                sample_phase="after_arrivals", atol_nS=1e-12, spikes="events.csv", traces="g.csv",
                                channels={"E": dict(mode="response", tau_path="/syn_tau", projections=["E_I"]),
                                          "I": dict(mode="response", tau_path="/syn_tau", projections=["I_E"])}))
        self.steps = []
        conductances = []
        for cid in "abc":
            v = -65.0
            for i in range(7):
                t = i * 0.5
                gE = 2 * math.exp(-(t - 1)/2) if cid == "c" and t >= 1 else 0
                gI = 2 * math.exp(-(t - 2.5)/2) if cid == "a" and t >= 2.5 else 0
                for key, value in (("E",gE), ("I",gI)):
                    conductances.append(dict(run_id="r", channel=key, cell_id=cid, time_ms=t, g_nS=value))
                if i < 6:
                    applied = 60 if not i and cid in "ab" else 0
                    # Fixed 1 pF, 0.2 nS leak, implicit evaluation at the end of each 0.5 ms step.
                    new = (2*v - 0.2*65 - 80*gI + applied)/(2 + 0.2 + gI + gE)
                    self.steps.append(dict(run_id="r", cell_id=cid, time_ms=t, before_mV=v,
                                           after_mV=new, injected_pA=applied, ionic_pA=0.2*(new+65)))
                    v = new
        self.write("g.csv", sorted(conductances, key=lambda r:(r["channel"],r["cell_id"])))

    def write(self, name, rows):
        base.write_csv(self.data.root/name, list(rows[0]), rows)

    def check(self):
        self.write("steps.csv", self.steps)
        return self.data.check()

    def fail_balance(self):
        result = self.check()
        self.assertEqual({issue["check"] for issue in result["issues"]}, {"membrane_balance"}, result)

    def test_reversal_area_and_upward_crossings(self):
        result = self.check()
        self.assertEqual(result["status"], "passed", result)
        checks = result["summary"]["membrane_balance"]
        self.assertTrue(result["membrane_checked"])
        self.assertEqual(checks["crossings"], 3)
        self.assertEqual(checks["cell_steps"], 18)
        self.assertEqual(checks["cell_parameters"]["E"]["capacitance_pF"], 1)
        self.assertEqual(checks["cell_parameters"]["I"]["capacitance_pF"], 1)
        self.assertLess(checks["max_abs_pA"], 1e-12)

    def test_wrong_electrode_signal_and_ionic_term(self):
        first = self.steps[0]
        for change in (dict(injected_pA=-60), dict(ionic_pA=-first["ionic_pA"]),
                       dict(before_mV=0), dict(after_mV=0), dict(run_id="old"), dict(time_ms=0.5)):
            self.steps[0] = dict(first, **change)
            with self.subTest(**change):
                self.fail_balance()

    def test_wrong_gating_sign_update_phase_and_unmatched_threshold(self):
        for change in (dict(voltage_phase="start"), dict(reversals={"E":"/rev_I","I":"/rev_E"}),
                       dict(threshold_path="/rev_E"), dict(reversals={"E":"/rev_E"}), dict(mode="cable")):
            self.data.network["membrane_balance"] = dict(self.spec, **change)
            with self.subTest(**change):
                self.fail_balance()

    def test_corrupt_area_or_hidden_multiplicity(self):
        group = self.spec["cell_parameters"]["I"]
        self.data.add_mapped_quantity("double", 200, "um^2", 200, "um^2")
        group["area_path"] = "/double"
        self.fail_balance()
        group.update(area_path="/area", capacitance_path="/cap")
        self.fail_balance()

    def test_omitting_current_or_silent_cells_is_not_allowed(self):
        self.steps.pop()
        self.fail_balance()
        self.steps = self.steps[:12]
        self.fail_balance()

    def test_cannot_treat_a_network_as_an_isolated_cell(self):
        self.data.network.pop("synapse_replay")
        self.spec.pop("threshold_path")
        self.spec["reversals"] = {}
        self.fail_balance()


if __name__ == "__main__":
    unittest.main()
