"""Build two coupled passive cells, integrate three times and compare an analytic solution.

Usage: python evals/circuit_accuracy_case.py --workspace <new-directory>
The experiment is deterministic, entirely synthetic and uses the standard library.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
from pathlib import Path
import platform
import shutil
import sys

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
from check_records import begin_run, finish_run, read
from check_model import check_project, numeric_paths, pointer


def save(path, obj):
    with path.open("x", encoding="utf-8", newline="\n") as out:
        out.write(json.dumps(obj, ensure_ascii=False, allow_nan=False, indent=2) + "\n")


def table(path, fields, rows):
    with path.open("x", encoding="utf-8", newline="") as out:
        writer = csv.writer(out, lineterminator="\n")
        writer.writerow(fields.split(","))
        writer.writerows(rows)


def parameters(root, cfg):
    with (SKILL / "assets/parameter_mapping.csv").open(encoding="utf-8-sig") as src:
        header = next(csv.reader(src))
    with (root / "parameters.csv").open("x", encoding="utf-8", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=header, lineterminator="\n")
        writer.writeheader()
        labels = {"n": "count", "at": "ms", "duration": "ms", "delay": "ms", "value": "pA"}
        for i, path in enumerate(sorted(numeric_paths(cfg))):
            field = path.split("/")[-1]
            writer.writerow(dict(parameter_id=f"p{i}", config_path=path, code_ref="circuit_accuracy_case.py",
                                 model_value=pointer(cfg, path), model_unit=labels.get(field, field.split("_")[-1]),
                                 method="numerical_setting" if field in ("dt_ms", "duration_ms") else "assumption",
                                 rationale="Deterministic engineering example."))


def integrate(cfg, cells, edges):
    # nS times mV gives pA. Each pair of opposed edges represents one gap junction.
    h = cfg["dt_ms"]
    v = dict.fromkeys(cells, cfg["rest_mV"])
    voltage, inputs, recorded = [v["a"]], [], {key: [] for key in cells}
    pulse = cfg["stim"][0]
    for i in range(round(cfg["duration_ms"] / h)):
        time = i * h
        current = dict.fromkeys(cells, 0.0)
        if pulse["at"] <= time < pulse["at"] + pulse["duration"]:
            current[pulse["target_id"]] = pulse["value"]
        for cell, amp in current.items():
            if amp != (recorded[cell][-1][2] if recorded[cell] else 0):
                inputs.append(dict(time_ms=time, target=cell, channel="Iext", kind="set", value=amp, unit="pA"))
            recorded[cell].append((time, time+h, amp))
        for src, dst, _, g, _ in edges:
            current[dst] += g * (v[src] - v[dst])
        v = {k: old + h / cfg["tau_ms"] * (cfg["rest_mV"] - old + 0.001 * cfg["resistance_MOhm"] * current[k])
             for k, old in v.items()}
        voltage.append(v["a"])
    return [i * h for i in range(len(voltage))], voltage, inputs, recorded


def analytic(cfg):
    # Solving the sum and difference modes yields two independent decay rates.
    scale = 0.001 * cfg["resistance_MOhm"]
    factor = 1 + 2 * scale * cfg["coupling_nS"]
    pulse = cfg["stim"][0]
    first, last = pulse["at"], pulse["at"] + pulse["duration"]

    def response(elapsed):
        x = max(0.0, elapsed) / cfg["tau_ms"]
        return -0.5 * scale * pulse["value"] * (math.expm1(-x) + math.expm1(-factor*x) / factor)

    time = list(range(int(cfg["duration_ms"]) + 1))
    values = [cfg["rest_mV"] + response(t - first) - response(t - last) for t in time]
    inputs = [dict(time_ms=t, target="a", channel="Iext", kind="set", value=value, unit="pA")
              for t, value in ((first, pulse["value"]), (last, 0.0))]
    return time, values, inputs


def perform(root, label, config, fields):
    folder = "runs/" + label
    record_path = begin_run(root, folder, config=config, model_version="two-cells-v1", stage="simulation",
                            code_refs=["circuit_accuracy_case.py", "check_records.py"], command=sys.orig_argv,
                            environment={"python": platform.python_version()})
    record = read(root / record_path)
    cfg = read(root / record["config_ref"])
    run = record["run_id"]
    cells = ["a", "b"]
    edges = [(a, b, "gap", cfg["coupling_nS"], cfg["delay_ms"]) for a, b in (("a","b"), ("b","a"))]
    cell_path, edge_path = folder + "/cells.csv", folder + "/edges.csv"
    table(root / cell_path, "cell_id,population", ((k, "passive") for k in cells))
    table(root / edge_path, "source_id,target_id,projection,weight,delay", edges)
    network = dict(cells=dict(path=cell_path, populations={"passive": "/n"}),
                   connections=dict(path=edge_path, weight_unit="nS", delay_unit="ms", allow_self=False,
                                    allow_multiple=False, projections={"gap": dict(source="passive", target="passive",
                                        weight_path="/coupling_nS", delay_path="/delay_ms", count_path="/n")}))
    trace = folder + "/vm.json"
    outputs = [cell_path, edge_path, trace]
    raw = dict(**fields, run_id=run, run_ref=record_path, network=network, config=cfg, time_unit="ms",
               duration_ms=cfg["duration_ms"], code_sha256=record["code_sha256"],
               equations="tau*dV_i/dt=E_L-V_i+R*(I_i+g*(V_j-V_i))",
               parameters={key: cfg[key] for key in ("tau_ms", "rest_mV", "coupling_nS", "resistance_MOhm")},
               initial_state={cell: {"Vm": cfg["rest_mV"]} for cell in cells})
    if label == "analytic":
        times, values, inputs = analytic(cfg)
        raw.update(solver="analytic")
    else:
        times, values, inputs, recorded = integrate(cfg, cells, edges)
        raw.update(solver="forward_euler", dt_ms=cfg["dt_ms"])
        delivery = folder + "/received.csv"
        table(root / delivery, "run_id,source_id,target_id,kind,start,stop,time_unit,value,unit",
              ((run, "pulse", cid, "step", start, end, "ms", value, "pA")
               for cid, history in recorded.items() for start, end, value in history))
        outputs.append(delivery)
        # Only the selected run's exports are used for the independent receiver check.
        network = dict(network, run_id=run, run_ref=record_path, stimulus=dict(
            run_id=run, start_path="/zero_ms", stop_path="/duration_ms", commands_path="/stim", records=delivery))
    save(root / trace, dict(raw, inputs=inputs, time_ms=times, values=values))
    finish_run(root, record_path, outputs)
    return network, trace


def generate(root):
    root = Path(root).resolve()
    root.mkdir(parents=True, exist_ok=False)
    for source in (Path(__file__), SKILL / "scripts/check_records.py"):
        shutil.copyfile(source, root / source.name)
    cfg = dict(n=2, rest_mV=-65.0, tau_ms=10.0, resistance_MOhm=100.0, coupling_nS=1.0, delay_ms=0.0,
               duration_ms=40.0, dt_ms=0.5, zero_ms=0.0, stim=[dict(source_id="pulse", target_id="a",
               kind="step", at=4.0, delay=0, duration=26.0, value=100.0, enabled=True)])
    fields = dict(mode="deterministic_trace", target="a", quantity="Vm", unit="mV", window_ms=[0,40], sample_ms=1.0)
    rule = dict(**fields, dt_path="/dt_ms", atol=0.12, input_channels={"pulse": "Iext"},
                runs=[f"runs/{name}/vm.json" for name in ("coarse", "medium", "fine")], reference="runs/analytic/vm.json")
    parameters(root, cfg)
    save(root / "config.json", cfg)
    save(root / "planned.json", rule)
    for label, step in (("coarse", 1.0), ("medium", 0.5), ("fine", 0.25), ("analytic", None)):
        current = dict(cfg, dt_ms=step)
        if step is None:
            current.pop("dt_ms")
        network, _ = perform(root, label, current, fields)
        if step == cfg["dt_ms"]:
            save(root / "network.json", dict(network, solver_accuracy=read(root / "planned.json")))
    result = check_project(root, "config.json", "parameters.csv", "network.json")
    save(root / "construction.json", result)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", required=True, type=Path, help="new directory for the synthetic experiment")
    args = parser.parse_args()
    if args.workspace.exists():
        parser.error("Choose a new directory. No existing result will be overwritten.")
    result = generate(args.workspace)
    print(json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False))
    return 0 if result["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
