"""Compare R and C pairs, or diagnose time-course error using only development sweeps."""

import argparse
import json
import sys
from itertools import product
from math import isfinite, sqrt
from pathlib import Path
from statistics import fmean

if __name__ == "__main__" and getattr(sys.flags, "safe_path", False):
    sys.path.insert(0, str(Path(__file__).resolve().parent))

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from check_records import read as read_limits

# Resolve --help and reject ambiguous input before loading numerical dependencies.
if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("nwb", type=Path, help="Local path to the original Allen NWB file 491200821")
    parser.add_argument("--compare-development", action="store_true",
                        help="Compare fitted representations on the four development steps only")
    parser.add_argument("--development-limits", type=Path,
                        help="JSON of prespecified maximum training_rmse_mv, early_rmse_mv and/or late_rmse_mv")
    args = parser.parse_args()
    limits = read_limits(args.development_limits) if args.development_limits else None

try:
    import numpy as np
except ModuleNotFoundError as error:
    raise ModuleNotFoundError("Install NumPy in the active Python environment before fitting voltage data") from error
from fit_allen_voltage import SPECIMEN, TRAIN, WEIGHTS, evaluate, fit, open_specimen, read_sweep


RESISTANCES_MOHM = (150, 200, 250)
CAPACITANCES_PF = (60, 80, 100)
NEW_SWEEP = 22
NEW_CURRENT_PA = -110


def score_parameters(training, parameters):
    sweeps = [evaluate(sweep, parameters, include_windows=True) for sweep in training]
    rmse = sqrt(fmean(sweep["weighted_rmse_mv"] ** 2 for sweep in sweeps))
    early = sqrt(fmean(sweep["early_rmse_mv"] ** 2 for sweep in sweeps))
    late = sqrt(fmean(sweep["late_model_minus_measured_mv"] ** 2 for sweep in sweeps))
    return {"parameters": parameters, "training_rmse_mv": rmse, "early_rmse_mv": early,
            "late_rmse_mv": late, "sweeps": sweeps}


def evaluate_grid(training):
    rows = []
    for resistance, capacitance in product(RESISTANCES_MOHM, CAPACITANCES_PF):
        parameters = {"R_Mohm": resistance, "C_pF": capacitance, "tau_ms": resistance * capacitance / 1000}
        rows.append(score_parameters(training, parameters))
    return rows


def compare_development(training):
    fixed = [score_parameters(training, {"R_Mohm": r, "tau_ms": 0}) for r in RESISTANCES_MOHM]
    fitted = {}
    for name, times in (("ohmic", [0]), ("RC", range(1, 81))):
        model = fit(training, times)
        fitted[name] = score_parameters(training, {"R_Mohm": model["R_Mohm"], "tau_ms": model["tau_ms"]})

    # A different freely chosen voltage for each step is more permissive than a shared R.
    # Its optimum is the weighted mean of that sweep's bins, under the original loss.
    constant_rows = []
    for sweep, rc in zip(training, fitted["RC"]["sweeps"]):
        value = float(np.average(sweep.delta_mv, weights=WEIGHTS))
        rmse = sqrt(float(np.sum(WEIGHTS * (value - sweep.delta_mv) ** 2)))
        first, late = rc["windows"][0], rc["windows"][-1]
        constant_rows.append({
            "sweep": sweep.number, "step_pa": sweep.current_pa,
            "best_constant_delta_mv": value, "weighted_rmse_mv": rmse,
            "measured_late_minus_first_mv": late["measured_delta_mv"] - first["measured_delta_mv"],
            "constant_late_minus_first_mv": 0.0,
            "RC_late_minus_first_mv": late["predicted_delta_mv"] - first["predicted_delta_mv"],
        })
    return {
        "specimen": SPECIMEN, "file_id": 491200821, "data_use": "development_only",
        "development_sweeps": [sweep.number for sweep in training],
        "fixed_ohmic": fixed, "fitted_models": fitted,
        "per_sweep_constant_lower_bound": {
            "training_rmse_mv": sqrt(fmean(row["weighted_rmse_mv"] ** 2 for row in constant_rows)),
            "sweeps": constant_rows,
        },
    }


def run(path, *, development_only=False, development_limits=None):
    if development_limits is not None:
        fields = {"training_rmse_mv", "early_rmse_mv", "late_rmse_mv"}
        if (not isinstance(development_limits, dict) or not development_limits
                or not development_limits.keys() <= fields or
                not all(type(v) in (int, float) and 0 <= v <= sys.float_info.max and isfinite(v) for v in development_limits.values())):
            raise ValueError("Development limits must be prespecified nonnegative finite RMSE values in mV")
    with open_specimen(path) as nwb:
        training = [read_sweep(nwb, number, current) for number, current in TRAIN.items()]
        if development_only and development_limits is None:
            return compare_development(training)
        candidates = evaluate_grid(training)
        result = {"specimen": SPECIMEN, "file_id": 491200821, "development_grid": candidates,
                  "grid_condition_evaluations": sum(len(row["sweeps"]) for row in candidates)}
        eligible = candidates
        if development_limits is not None:
            for row in candidates:
                row["development_checks"] = {field: row[field] <= bound for field, bound in development_limits.items()}
            eligible = [row for row in candidates if all(row["development_checks"].values())]
            result["development_limits_mv"] = development_limits
            result["compatible_parameters"] = [row["parameters"] for row in eligible]
        if development_only:
            result.update(compare_development(training))
            return result
        if not eligible:
            return dict(result, frozen_models={}, held_out={}, evaluation_status="not_opened_no_eligible_candidate")
        winner = min(eligible, key=lambda row: row["training_rmse_mv"])
        frozen = {"joint_RC": winner["parameters"], "ohmic": fit(training, [0])}
        stronger_step = read_sweep(nwb, NEW_SWEEP, NEW_CURRENT_PA)
        held_out = {
            name: evaluate(stronger_step, model, include_windows=True)
            for name, model in frozen.items()
        }
        if development_limits is not None:
            result["held_out_compatible"] = [
                {"parameters": p, "prediction": held_out["joint_RC"] if p == winner["parameters"]
                 else evaluate(stronger_step, p, include_windows=True)} for p in result["compatible_parameters"]]
    return dict(result, frozen_models=frozen, held_out=held_out)


if __name__ == "__main__":
    print(json.dumps(run(args.nwb, development_only=args.compare_development, development_limits=limits),
                     indent=2, allow_nan=False))
