"""Run a minimal passive-cell simulation with the installed NEURON backend.

The case is a software integration check.  It exercises section construction,
the built-in passive mechanism, current injection, vector recording, and the
time integrator.  It does not represent a fitted biological cell.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path


def run(workspace: Path) -> dict:
    from neuron import __version__ as neuron_version
    from neuron import h

    workspace = workspace.resolve()
    workspace.mkdir(parents=True, exist_ok=False)
    h.load_file("stdrun.hoc")

    soma = h.Section(name="soma")
    soma.L = 20.0
    soma.diam = 20.0
    soma.nseg = 1
    soma.Ra = 100.0
    soma.cm = 1.0
    soma.insert("pas")
    soma.g_pas = 0.0001
    soma.e_pas = -65.0

    stimulus = h.IClamp(soma(0.5))
    stimulus.delay = 1.0
    stimulus.dur = 5.0
    stimulus.amp = 0.1

    times = h.Vector().record(h._ref_t)
    voltages = h.Vector().record(soma(0.5)._ref_v)
    h.dt = 0.025
    h.tstop = 20.0
    h.finitialize(-65.0)
    h.continuerun(h.tstop)

    t_values = [float(value) for value in times]
    v_values = [float(value) for value in voltages]
    if len(t_values) != len(v_values) or len(t_values) < 100:
        raise RuntimeError("NEURON returned an incomplete recording")
    if any(not math.isfinite(value) for value in t_values + v_values):
        raise RuntimeError("NEURON returned a non-finite recording")
    if any(later < earlier for earlier, later in zip(t_values, t_values[1:])):
        raise RuntimeError("NEURON time vector is not monotonic")

    result = {
        "status": "passed",
        "backend": "NEURON",
        "simulator_version": str(neuron_version),
        "section": {
            "name": soma.name(),
            "L_um": float(soma.L),
            "diam_um": float(soma.diam),
            "nseg": int(soma.nseg),
            "Ra_ohm_cm": float(soma.Ra),
            "cm_uF_cm2": float(soma.cm),
            "g_pas_S_cm2": float(soma.g_pas),
            "e_pas_mV": float(soma.e_pas),
        },
        "stimulus": {
            "delay_ms": float(stimulus.delay),
            "duration_ms": float(stimulus.dur),
            "amplitude_nA": float(stimulus.amp),
        },
        "recording": {
            "sample_count": len(t_values),
            "start_ms": t_values[0],
            "end_ms": t_values[-1],
            "initial_mV": v_values[0],
            "peak_mV": max(v_values),
            "final_mV": v_values[-1],
        },
        "scope": "NEURON backend execution and readback only; no biological calibration",
    }
    (workspace / "result.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return result


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(run(args.workspace), ensure_ascii=False))


if __name__ == "__main__":
    main()
