"""Select numerical checks that match a model's declared representation.

This module only selects and validates a record of checks.  It does not run a
simulator or impose one global time step, tolerance, or biological threshold.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path


PROFILES = {
    "lif_fixed_deterministic": {
        "matches": {"lif", "glif", "point", "integrate_and_fire"},
        "checks": ["deterministic_trace", "deterministic_spikes", "event_delivery"],
        "reference": "解析或高精度膜轨迹",
    },
    "conductance_hh": {
        "matches": {"hh", "conductance", "conductance_based"},
        "checks": ["gate_domain", "reversal_current", "fixed_step_reference", "resting_state"],
        "reference": "门控解析极限与独立电流钳参考",
    },
    "multicompartment": {
        "matches": {"multicompartment", "cable", "morphology"},
        "checks": ["geometry_readback", "spatial_resolution", "local_voltage", "propagation_delay"],
        "reference": "独立空间/时间细化或解析被动电缆",
    },
    "stochastic_network": {
        "matches": {"stochastic", "sde", "random_network", "poisson_network"},
        "checks": ["random_source_record", "paired_distribution", "multi_seed_statistics"],
        "reference": "同输入配对或多种子统计参考",
    },
    "multiscale_coupling": {
        "matches": {"multiscale", "coupled", "multi_clock"},
        "checks": ["clock_alignment", "exchange_convergence", "inventory_balance"],
        "reference": "独立通量积分或细化交换步长",
    },
    "external_stimulus_mapping": {
        "matches": {"external_stimulus", "field_coupled", "electrical_stimulation"},
        "checks": ["zero_stimulus", "polarity", "physical_mapping", "received_waveform"],
        "reference": "独立场/输入映射参考",
    },
}


def _labels(spec):
    values = []
    for key in ("model_type", "representation", "solver_kind"):
        value = spec.get(key)
        if isinstance(value, str) and value.strip():
            values.append(value.strip().lower())
    for value in spec.get("features", []):
        if isinstance(value, str) and value.strip():
            values.append(value.strip().lower())
    return set(values)


def select_profiles(spec):
    """Return applicable profiles without treating an unknown type as failure."""
    if not isinstance(spec, dict):
        raise ValueError("model profile input must be an object")
    explicit = spec.get("profile_ids")
    if explicit is not None:
        if not isinstance(explicit, list) or not explicit or any(not isinstance(v, str) or not v.strip() for v in explicit):
            raise ValueError("profile_ids must be a nonempty list of strings")
        unknown = sorted(set(explicit) - set(PROFILES))
        if unknown:
            raise ValueError(f"unknown profile_ids: {unknown}")
        selected = list(dict.fromkeys(explicit))
    else:
        labels = _labels(spec)
        selected = [name for name, profile in PROFILES.items() if labels & profile["matches"]]
        if not selected:
            selected = ["custom"]
    result = []
    for name in selected:
        if name == "custom":
            result.append({"profile_id": name, "status": "not_evaluated", "checks": [],
                           "reason": "模型类型未匹配内置 profile，需要按主张登记适用检查"})
            continue
        profile = PROFILES[name]
        result.append({"profile_id": name, "status": "selected", "checks": list(profile["checks"]),
                       "reference": profile["reference"], "scope": spec.get("scope", "declared model")})
    return {"selected": result, "model_labels": sorted(_labels(spec))}


def validate_profile_record(record):
    """Validate a completed profile record without marking unrun checks passed."""
    if not isinstance(record, dict):
        raise ValueError("profile record must be an object")
    profile_id = record.get("profile_id")
    if profile_id not in PROFILES and profile_id != "custom":
        raise ValueError(f"unknown profile_id: {profile_id!r}")
    if record.get("status") not in {"selected", "passed", "failed", "not_evaluated", "blocked", "not_applicable"}:
        raise ValueError("profile status is invalid")
    checks = record.get("checks")
    if not isinstance(checks, list) or any(not isinstance(item, dict) for item in checks):
        raise ValueError("profile checks must be a list of objects")
    for item in checks:
        if not isinstance(item.get("check_id"), str) or not item["check_id"].strip():
            raise ValueError("each profile check needs check_id")
        if item.get("status") not in {"passed", "failed", "not_evaluated", "blocked", "not_applicable"}:
            raise ValueError("profile check status is invalid")
        if item["status"] in {"passed", "failed"} and not isinstance(item.get("run_refs"), list):
            raise ValueError("executed profile checks need run_refs")
    return True


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    result = select_profiles(json.loads(args.input.read_text(encoding="utf-8")))
    if args.output:
        if args.output.exists():
            raise SystemExit(f"Refusing to overwrite existing file: {args.output}")
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
