"""Optional two-objective Brian2/Optuna trial with synthetic data.

Use --init on a new directory, then --trials 12 twice, --finalize and --replot.
Reconstruct the sampler by replaying recorded Optuna suggestions and objective
values without running Brian2. Never deserialize a previously saved sampler.
"""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import csv
from decimal import Decimal
import importlib.metadata as md
import io
import json
import math
import os
from pathlib import Path
import shutil
import sys
import time

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
import check_records as records
from check_records import (begin_run, csv_number, csv_records, fingerprint, finish_run,
                           json_bytes, local, parse_json, publish_bytes, require,
                           same_structure, verify_run)

MAX_TRIALS = 24
MAX_CALLS = MAX_TRIALS + 4
NAME = "synthetic_only"
SAMPLER_SEED = 20261123
RANGES = {"drive_mV": [14.5, 19.], "spread_mV": [0., 7.]}
LIMITS = {"mean_absolute_hz": 1., "silent_absolute": .1, "q90_absolute_hz": 3.}
INITIAL = ["reference_calibration", "initial"]
HELD = ["reference_evaluation", "evaluation"]


def read(path):
    return parse_json(path.read_text(encoding="utf-8-sig"))


def dump(path, value, previous=None):
    publish_bytes(path, json_bytes(value), replace=previous is not None, expected=previous)


@contextmanager
def writer(root):
    lock = root / ".trial-writer"
    try:
        handle = lock.open("x", encoding="utf8")
    except FileExistsError as exc:
        raise RuntimeError("Another writer or interrupted operation exists. Check its state before resuming.") from exc
    try:
        with handle:
            handle.write(str(os.getpid()))
        yield
    finally:
        lock.unlink()


def table(path, fields, rows):
    with path.open("x", encoding="utf8", newline="") as f:
        w = csv.writer(f)
        w.writerow(fields)
        w.writerows(rows)


def environment():
    return {"python": sys.version.split()[0],
            **{name: md.version(name) for name in ("brian2", "optuna", "numpy", "matplotlib")}}


def design():
    return dict(synthetic=True, scientific_claim=False, sampler_seed=SAMPLER_SEED,
                calibration="runs/reference_calibration", evaluation="runs/reference_evaluation",
                data_roles="Create both evaluation runs only after freezing the candidate.",
                acceptance=LIMITS, parameter_ranges=RANGES, max_calls=MAX_CALLS, max_candidates=MAX_TRIALS,
                selection="Among feasible trials minimize summed errors, then trial index. Otherwise diagnostic only.",
                stop="At most 24 search trials. Evaluate the frozen candidate once. No biological calibration.")


def configuration(drive, spread, seed, offset=0.):
    return dict(n=10, n_E=8, drive_mV=drive, spread_mV=spread, seed=seed, offset_mV=offset,
                duration_ms=1200., burn_ms=200., dt_ms=.2, tau_ms=20., tau_syn_ms=5.,
                rest_mV=-65., threshold_mV=-50., reset_mV=-65., refractory_ms=2.,
                delay_ms=.4, weight_E_mV=.08, weight_I_mV=-.12, p=.3)


def summarize(rates):
    ordered = sorted(rates)
    require(len(ordered) == 10 and all(math.isfinite(x) and x >= 0 for x in ordered), "Expected ten finite rates")
    # Linear 90th percentile for exactly ten ordered values, at zero-based position 8.1.
    return dict(mean_hz=sum(ordered)/10, silent_fraction=ordered.count(0)/10,
                q90_hz=(9*ordered[8]+ordered[9])/10, sorted_rates_hz=ordered)


def simulate(root, name, config):
    import numpy as np
    import brian2 as b
    budget_path = root / "budget.json"
    old = fingerprint(budget_path)
    budget = read(budget_path)
    require(budget["used"] == len(budget["calls"]) < MAX_CALLS, "Cumulative simulation budget exhausted or inconsistent")
    inputs = ["design.json", "environment.json"]
    if name in HELD:
        inputs.append("adopted.json")
    ref = begin_run(root, "runs/"+name, config=config, stage="synthetic_integration", model_version=name,
                    code_refs=["code/open_source_trial.py", "code/check_records.py"], command=sys.orig_argv,
                    input_refs=inputs, environment={**environment(), "backend":"numpy", "method":"euler"})
    cfg = read(root/"runs"/name/"resolved_config.json")
    budget["used"] += 1
    budget["calls"].append(dict(name=name, record=ref, status="started"))
    dump(budget_path, budget, old)
    reserved = fingerprint(budget_path)
    start = time.perf_counter()
    b.start_scope()
    b.prefs.codegen.target = "numpy"
    b.seed(cfg["seed"])
    b.defaultclock.dt = cfg["dt_ms"]*b.ms
    equations = """dv/dt = (resting_v - v + drive + syn)/tau_mem : volt (unless refractory)
                    dsyn/dt = -syn/tau_decay : volt
                    drive : volt"""
    namespace = dict(resting_v=cfg["rest_mV"]*b.mV, threshold_v=cfg["threshold_mV"]*b.mV,
                     reset_v=cfg["reset_mV"]*b.mV, tau_mem=cfg["tau_ms"]*b.ms, tau_decay=cfg["tau_syn_ms"]*b.ms)
    g = b.NeuronGroup(cfg["n"], equations, threshold="v >= threshold_v", reset="v = reset_v",
                      namespace=namespace, refractory=cfg["refractory_ms"]*b.ms, method="euler", name="cells")
    g.v = namespace["resting_v"]
    g.syn = 0*b.mV
    g.drive = (cfg["drive_mV"]+cfg["offset_mV"]+cfg["spread_mV"]*np.linspace(-1,1,cfg["n"]))*b.mV
    s = b.Synapses(g, g, "w : volt", on_pre="syn_post += w", delay=cfg["delay_ms"]*b.ms, name="connections")
    s.connect(condition="i != j", p=cfg["p"])
    s.w = np.where(np.array(s.i)<cfg["n_E"], cfg["weight_E_mV"], cfg["weight_I_mV"])*b.mV
    spikes = b.SpikeMonitor(g, name="spikes")
    volts = b.StateMonitor(g, "v", record=[0,9], dt=2*b.ms, name="voltage")
    b.run(cfg["duration_ms"]*b.ms, namespace={})
    t = np.array(spikes.t/b.ms)
    identities = np.array(spikes.i)
    counts = np.bincount(identities[t >= cfg["burn_ms"]], minlength=cfg["n"])
    rates = counts*1000/(cfg["duration_ms"]-cfg["burn_ms"])
    metrics = summarize(rates.tolist())
    out = root/"runs"/name
    table(out/"spikes.csv", ["cell_id","time_ms"], zip(identities,t))
    table(out/"rates.csv", ["cell_id","rate_hz"], enumerate(rates))
    table(out/"voltage.csv", ["time_ms","cell_0_mV","cell_9_mV"], zip(volts.t/b.ms, volts.v[0]/b.mV, volts.v[1]/b.mV))
    table(out/"connections.csv", ["source","target","weight_mV","delay_ms"],
          zip(s.i[:],s.j[:],s.w[:]/b.mV,np.full(len(s),float(s.delay[:]/b.ms))))
    dump(out/"metrics.json", metrics)
    finish_run(root, ref, ["runs/"+name+"/"+f for f in ("spikes.csv","rates.csv","voltage.csv","connections.csv","metrics.json")])
    verify_run(root, ref)
    budget["calls"][-1].update(status="completed", solver_seconds=time.perf_counter()-start)
    dump(budget_path, budget, reserved)
    return metrics, ref


def errors(metrics, reference):
    left, right = metrics["sorted_rates_hz"], reference["sorted_rates_hz"]
    require(len(left) == len(right) == 10, "The comparison must retain all ten cells")
    return [float(abs(Decimal(str(metrics["mean_hz"])) - Decimal(str(reference["mean_hz"])))),
            sum(abs(x-y) for x,y in zip(left,right))/10]


def assess(metrics, reference):
    def within(field, limit):
        return abs(Decimal(str(metrics[field])) - Decimal(str(reference[field]))) <= Decimal(str(LIMITS[limit]))
    return dict(mean=within("mean_hz", "mean_absolute_hz"), silent_fraction=within("silent_fraction", "silent_absolute"),
                q90=within("q90_hz", "q90_absolute_hz"))


def initialize(root):
    (root/"code").mkdir()
    shutil.copy2(__file__, root/"code/open_source_trial.py")
    shutil.copy2(records.__file__, root/"code/check_records.py")
    dump(root/"environment.json", environment())
    dump(root/"budget.json", dict(max_calls=MAX_CALLS, max_candidates=MAX_TRIALS, used=0, calls=[]))
    dump(root/"design.json", design())
    simulate(root, INITIAL[0], configuration(16., 5., 11))
    simulate(root, INITIAL[1], configuration(16.2, .2, 11))


def validate_budget(root, budget, evaluated=False):
    calls = budget["calls"]
    n = len(calls) - len(INITIAL) - (len(HELD) if evaluated else 0)
    require(0 <= n <= MAX_TRIALS and type(budget["used"]) is int and budget["used"] == len(calls)
            and budget["max_calls"] == MAX_CALLS and budget["max_candidates"] == MAX_TRIALS,
            "Simulation accounting or budget changed")
    names = INITIAL + [f"trial_{i}" for i in range(n)] + (HELD if evaluated else [])
    for name, item in zip(names, calls, strict=True):
        require(item["name"] == name and item["record"] == f"runs/{name}/run.json" and item["status"] == "completed"
                and type(item.get("solver_seconds")) in (int, float) and 0 <= item["solver_seconds"] < math.inf,
                "Run history is incomplete, duplicated or out of order")
    require({p.name for p in (root/"runs").iterdir() if p.is_dir()} == set(names), "Unaccounted run directory")
    return n


def check_signals(folder, config):
    edges = set()
    for row in csv_records(folder/"connections.csv", ["source","target","weight_mV","delay_ms"]):
        i, j = int(row["source"]), int(row["target"])
        expected = config["weight_E_mV" if i < config["n_E"] else "weight_I_mV"]
        require(0 <= i < config["n"] and 0 <= j < config["n"] and i != j and (i,j) not in edges
                and csv_number(row["weight_mV"]) == expected
                and csv_number(row["delay_ms"]) == config["delay_ms"], "Unexpected network edge")
        edges.add((i,j))
    count = 0
    for row in csv_records(folder/"voltage.csv", ["time_ms","cell_0_mV","cell_9_mV"]):
        require(abs(csv_number(row["time_ms"])-2*count) <= 1e-9, "Invalid voltage sample time")
        for column in ("cell_0_mV", "cell_9_mV"):
            value = csv_number(row[column])
            require(count or value == config["rest_mV"], "Initial voltage differs from configuration")
        count += 1
    require(count*2 == config["duration_ms"], "Missing voltage samples")


def checked_metrics(root, name, config, matched=None):
    folder = root/"runs"/name
    run = verify_run(root, f"runs/{name}/run.json", check_current_code=True)
    inputs = {"design.json", "environment.json"} | ({"adopted.json"} if name in HELD else set())
    require(set(run["input_sha256"]) == inputs
            and set(run["code_sha256"]) == {"code/check_records.py", "code/open_source_trial.py"}
            and run["config_ref"] == f"runs/{name}/resolved_config.json", f"Wrong inputs for {name}")
    require(same_structure(run["environment"], {**read(root/"environment.json"), "backend":"numpy", "method":"euler"})
            and run["stage"] == "synthetic_integration" and run["model_version"] == name
            and same_structure(read(local(root,run["config_ref"])), config), f"Wrong configuration for {name}")
    files = ("spikes.csv", "rates.csv", "connections.csv", "metrics.json", "voltage.csv")
    require(set(run["output_sha256"]) == {f"runs/{name}/{f}" for f in files}, "Run outputs are incomplete")
    if matched:
        require(fingerprint(folder/"connections.csv") == fingerprint(root/"runs"/matched/"connections.csv"),
                "Comparison uses a different network")
    check_signals(folder, config)
    counts = [0]*config["n"]
    previous = [-math.inf]*config["n"]
    last_time = 0.
    for row in csv_records(folder/"spikes.csv", ["time_ms", "cell_id"]):
        cell, when = int(row["cell_id"]), csv_number(row["time_ms"])
        require(0 <= cell < len(counts) and last_time <= when < config["duration_ms"]
                and when - previous[cell] >= config["refractory_ms"]-1e-9
                and abs(when-round(when/config["dt_ms"])*config["dt_ms"]) <= 1e-9, "Invalid spike")
        last_time = previous[cell] = when
        if when >= config["burn_ms"]:
            counts[cell] += 1
    rates = [v*1000/(config["duration_ms"]-config["burn_ms"]) for v in counts]
    exported = [(int(r["cell_id"]), csv_number(r["rate_hz"])) for r in csv_records(folder/"rates.csv", ["cell_id","rate_hz"])]
    require(sorted(exported) == list(enumerate(rates)), "Cell rates do not reproduce the recorded spikes")
    values = summarize(rates)
    require(same_structure(values, read(folder/"metrics.json")), "Stored metrics do not match the complete population")
    return values


def candidate(number, params, metrics, reference):
    return dict(number=number, parameters=params, errors=errors(metrics, reference),
                record=f"runs/trial_{number}/run.json", acceptance=assess(metrics, reference))


def model(params, *, evaluation=False):
    for key, (lo, hi) in RANGES.items():
        require(type(params[key]) in (float, int) and lo <= params[key] <= hi, "Invalid parameter")
    return configuration(params["drive_mV"], params["spread_mV"], 29 if evaluation else 11,
                         1.5 if evaluation else 0.)


def ledger(root, *, evaluated=False):
    for name, path in (("open_source_trial.py", __file__), ("check_records.py", records.__file__)):
        require(local(root, "code/"+name).read_bytes() == Path(path).read_bytes(), "Stored trial source changed")
    require(same_structure(read(local(root, "design.json")), design()), "Design changed")
    require(same_structure(read(local(root, "environment.json")), environment()), "Environment changed")
    require(not any((root/p).exists() for p in ("sampler.pkl", "sampler_state.json")),
            "Prior sampler format. Preserve the original experiment and start a separate workspace.")
    if not evaluated:
        require(not any((root/p).exists() for p in ("adopted.json", "summary.json", "comparison.png", "comparison.svg")),
                "Already frozen or finalized. Do not reuse the evaluation for tuning.")
    budget = read(local(root, "budget.json"))
    n = validate_budget(root, budget, evaluated)
    ref = checked_metrics(root, INITIAL[0], configuration(16., 5., 11))
    initial = checked_metrics(root, INITIAL[1], configuration(16.2, .2, 11), INITIAL[0])
    entries, results = [], []
    for i in range(n):
        name = f"trial_{i}"
        config = read(local(root, f"runs/{name}/resolved_config.json"))
        params = {k:config[k] for k in RANGES}
        metrics = checked_metrics(root, name, model(params), INITIAL[0])
        results.append(metrics)
        entries.append(candidate(i, params, metrics, ref))
    if n:
        require(same_structure(entries, read(local(root, "candidates.json"))), "Candidate ledger differs from runs")
        require(local(root, "study.db") == root/"study.db", "Use the study in this workspace")
    else:
        require(not (root/"study.db").exists() and not (root/"candidates.json").exists(), "Unexpected study state")
    return entries, ref, initial, results, budget


def suggest(trial):
    return {key:trial.suggest_float(key, *limits) for key, limits in RANGES.items()}


def complete(memory, trial, item):
    for key in ("record", "acceptance"):
        trial.set_user_attr(key, item[key])
    return memory.tell(trial, item["errors"])


def study(root, entries):
    """Replay only selection decisions. The SQLite copy is an independent record of all completed trials."""
    import optuna
    optuna.logging.set_verbosity(optuna.logging.WARNING)
    sampler = optuna.samplers.TPESampler(seed=SAMPLER_SEED, n_startup_trials=6)
    directions = ["minimize", "minimize"]
    memory = optuna.create_study(study_name=NAME, sampler=sampler, directions=directions)
    storage = "sqlite:///"+(root/"study.db").as_posix()
    if not entries:
        return memory, optuna.create_study(study_name=NAME, storage=storage, directions=directions)
    saved = optuna.load_study(study_name=NAME, storage=storage)
    history = saved.trials
    require(saved.directions == memory.directions and len(history) == len(entries), "Study and calls differ")
    for prior, item in zip(history, entries, strict=True):
        t = memory.ask()
        require(t.number == prior.number == item["number"] and prior.state == optuna.trial.TrialState.COMPLETE
                and same_structure(prior.params, item["parameters"])
                and same_structure(suggest(t), prior.params)
                and same_structure(prior.values, item["errors"])
                and same_structure(prior.user_attrs, {k:item[k] for k in ("record", "acceptance")}),
                "Stored trial or replay does not match the observed data")
        complete(memory, t, item)
        require(memory.trials[-1].distributions == prior.distributions, "Distribution changed")
    return memory, saved


def optimize(root, count):
    entries, ref, _, _, _ = ledger(root)
    require(type(count) is int and 1 <= count <= MAX_TRIALS-len(entries), "Requested trials exceed remaining budget")
    memory, saved = study(root, entries)
    path = root/"candidates.json"
    previous = fingerprint(path) if entries else None
    for _ in range(count):
        t = memory.ask()
        params = suggest(t)
        metrics, _ = simulate(root, f"trial_{t.number}", model(params))
        item = candidate(t.number, params, metrics, ref)
        saved.add_trial(complete(memory, t, item))
        entries.append(item)
        dump(path, entries, previous)
        previous = fingerprint(path)


def acceptable(item):
    return set(item["acceptance"]) == {"mean", "silent_fraction", "q90"} and all(
        decision is True for decision in item["acceptance"].values())


def choose(entries):
    require(bool(entries), "No completed candidates to freeze")
    feasible = [c for c in entries if acceptable(c)]
    chosen = min(feasible or entries, key=lambda c:(sum(Decimal(str(x)) for x in c["errors"]), c["number"]))
    return dict(candidate=chosen, calibration_accepted=bool(feasible),
                role="frozen for evaluation" if feasible else "unaccepted diagnostic candidate",
                reason="Screen all criteria before ranking. Synthetic interface test only.")


def summary_from_runs(root):
    entries, ref, initial, results, budget = ledger(root, evaluated=True)
    decision = choose(entries)
    require(same_structure(read(local(root, "adopted.json")), decision), "Frozen candidate does not match calibration")
    study(root, entries)
    chosen = decision["candidate"]
    selected = results[chosen["number"]]
    eval_ref = checked_metrics(root, HELD[0], configuration(16., 5., 29, 1.5))
    final = checked_metrics(root, HELD[1], model(chosen["parameters"], evaluation=True), HELD[0])
    passed = assess(final, eval_ref)
    return dict(synthetic=True, scientific_claim=False, initial=initial, calibration_reference=ref,
                selected=selected, initial_acceptance=assess(initial, ref), calibration_acceptance=assess(selected, ref),
                evaluation=final, evaluation_reference=eval_ref, evaluation_acceptance=passed,
                calibration_accepted=decision["calibration_accepted"], selected_number=chosen["number"],
                joint_pass=decision["calibration_accepted"] and all(passed.values()),
                candidate_count=len(entries), feasible_candidates=sum(map(acceptable, entries)), budget=budget,
                scope="Synthetic integration test only. No biological data or optimizer comparison."), entries


def finalize(root):
    entries, *_ = ledger(root)
    decision = choose(entries)
    study(root, entries)
    dump(root/"adopted.json", decision)
    simulate(root, HELD[0], configuration(16., 5., 29, 1.5))
    simulate(root, HELD[1], model(decision["candidate"]["parameters"], evaluation=True))
    summary, verified = summary_from_runs(root)
    dump(root/"summary.json", summary)
    plot(root, summary, verified)


def replot(root):
    summary, entries = summary_from_runs(root)
    require(same_structure(summary, read(local(root, "summary.json"))), "Summary differs from original results")
    plot(root, summary, entries)


def plot(root, summary, entries):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    with plt.rc_context({"svg.fonttype":"none", "svg.hashsalt":"zm-neural", "font.family":"DejaVu Sans"}):
        fig, ax = plt.subplots(1, 3, figsize=(12.6, 4.5))
        label = "Frozen candidate" if summary["calibration_accepted"] else "Diagnostic only"
        styles = {"Initial": ("s:", "#597183", 4), label: ("o-", "#116a78", 4),
                  "Synthetic reference": ("D--", "#ba530f", 7)}
        try:
            for index, keys, title in [(0, [("initial","Initial"), ("selected",label),
                                          ("calibration_reference","Synthetic reference")], "Calibration"),
                                       (2, [("evaluation",label), ("evaluation_reference","Synthetic reference")],
                                        "Held-out condition and seed")]:
                for key, name in keys:
                    fmt, color, size = styles[name]
                    ax[index].plot(range(1,11), summary[key]["sorted_rates_hz"], fmt, label=name, ms=size,
                                   color=color, markerfacecolor="none" if name == "Synthetic reference" else color)
                ax[index].set(xlabel="Ordered cell", ylabel="Rate (Hz)", title=title)
                ax[index].set_xticks([1, 2, 4, 6, 8, 10])
            for passed, name, color in [(False, "Outside limits", "#8a5883"), (True, "Within all limits", "#087b6c")]:
                points = [c["errors"] for c in entries if acceptable(c) == passed]
                if points:
                    ax[1].scatter(*zip(*points), color=color, label=f"{name} ({len(points)})", s=30,
                                  marker="D" if passed else "x")
            count = len(entries)
            ax[1].set(xlabel="Mean error (Hz)", ylabel="Distribution error (Hz)",
                      title=f"{count} actual candidate" + ("s" if count != 1 else ""))
            ax[1].set(xlim=(0, None), ylim=(0, None))
            for panel in ax:
                panel.spines[["top", "right"]].set_visible(False)
                panel.legend(fontsize=8, frameon=False, loc="upper center", bbox_to_anchor=(.5,-.22), ncol=2)
            fig.suptitle("Synthetic software trial  •  " + label + " #" + str(summary["selected_number"]))
            fig.tight_layout()
            for fmt in ("png", "svg"):
                dest = root/("comparison."+fmt)
                output = io.BytesIO()
                fig.savefig(output, format=fmt, dpi=160, metadata={"Date":None} if fmt == "svg" else None)
                if dest.exists():
                    require(local(root, dest.name).read_bytes() == output.getvalue(),
                            f"Existing {dest.name} differs. Preserve and inspect it before regenerating.")
                else:
                    publish_bytes(dest, output.getvalue())
        finally:
            plt.close(fig)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--workspace", type=Path, required=True)
    action = p.add_mutually_exclusive_group(required=True)
    action.add_argument("--init", action="store_true")
    action.add_argument("--trials", type=int)
    action.add_argument("--finalize", action="store_true")
    action.add_argument("--replot", action="store_true")
    args = p.parse_args()
    root = args.workspace.resolve()
    if args.init:
        root.mkdir(parents=True, exist_ok=False)
    with writer(root):
        if args.init:
            initialize(root)
        elif args.trials is not None:
            optimize(root, args.trials)
        elif args.finalize:
            finalize(root)
        else:
            replot(root)
        print(json.dumps(dict(used_calls=read(root/"budget.json")["used"], workspace=str(root)), ensure_ascii=False))


if __name__ == "__main__":
    main()
