"""Run a small LIF network with the installed Brian2 backend.

This is an actual simulator execution and readback check.  The parameters are
synthetic software-test values and are not a biological calibration.
"""
from __future__ import annotations

import argparse
import json
import math
from pathlib import Path


def run(workspace: Path) -> dict:
    import brian2 as b
    import numpy as np

    workspace = workspace.resolve()
    workspace.mkdir(parents=True, exist_ok=False)
    b.start_scope()
    b.prefs.codegen.target = "numpy"
    b.defaultclock.dt = 0.1 * b.ms
    n = 4
    rest = -65.0 * b.mV
    threshold = -50.0 * b.mV
    tau = 20.0 * b.ms
    b.seed(20261228)
    cells = b.NeuronGroup(
        n,
        "dv/dt = (rest - v + drive) / tau : volt\n"
        "drive : volt",
        threshold="v >= threshold",
        reset="v = rest",
        method="exact",
    )
    cells.v = rest
    cells.drive = np.array([14.0, 16.0, 18.0, 20.0]) * b.mV
    spikes = b.SpikeMonitor(cells)
    voltage = b.StateMonitor(cells, "v", record=True)
    b.run(100.0 * b.ms)

    times = np.asarray(voltage.t / b.ms, dtype=float)
    values = np.asarray(voltage.v / b.mV, dtype=float)
    spike_times = np.asarray(spikes.t / b.ms, dtype=float)
    spike_cells = np.asarray(spikes.i, dtype=int)
    if values.shape[0] != n or values.shape[1] < 500:
        raise RuntimeError("Brian2 returned an incomplete voltage recording")
    if not np.isfinite(values).all() or not np.isfinite(times).all():
        raise RuntimeError("Brian2 returned a non-finite recording")
    if any(later < earlier for earlier, later in zip(times, times[1:])):
        raise RuntimeError("Brian2 time vector is not monotonic")
    if any(cell < 0 or cell >= n for cell in spike_cells):
        raise RuntimeError("Brian2 returned an invalid spike identity")

    result = {
        "status": "passed",
        "backend": "Brian2",
        "simulator_version": str(b.__version__),
        "network": {"cell_count": n, "duration_ms": 100.0, "dt_ms": 0.1},
        "recording": {
            "sample_count": int(values.shape[1]),
            "start_ms": float(times[0]),
            "end_ms": float(times[-1]),
            "initial_mV": values[:, 0].tolist(),
            "peak_mV": values.max(axis=1).tolist(),
            "spike_count": int(spikes.num_spikes),
            "spike_cells": sorted(set(int(value) for value in spike_cells)),
        },
        "scope": "Brian2 backend execution and readback only; no biological calibration",
    }
    if any(not math.isfinite(value) for value in result["recording"]["peak_mV"]):
        raise RuntimeError("Brian2 summary contains a non-finite value")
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
