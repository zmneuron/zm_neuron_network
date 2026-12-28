"""Audit what a network-size change actually preserves.

The functions compare declared summary metrics.  They do not infer biological
equivalence from a matching mean and never replace the existing network table
checks.
"""
from __future__ import annotations

import math


def compare_metrics(reference, actual, tolerances):
    if not isinstance(reference, dict) or not isinstance(actual, dict) or not isinstance(tolerances, dict):
        raise ValueError("reference, actual and tolerances must be objects")
    result = {}
    for name, tolerance in tolerances.items():
        if name not in reference or name not in actual:
            result[name] = {"status": "not_evaluated", "reason": "metric is missing"}
            continue
        if not isinstance(tolerance, (int, float)) or not math.isfinite(float(tolerance)) or tolerance < 0:
            raise ValueError(f"invalid tolerance for {name}")
        try:
            error = abs(float(actual[name]) - float(reference[name]))
        except (TypeError, ValueError):
            result[name] = {"status": "not_evaluated", "reason": "metric is not numeric"}
            continue
        result[name] = {"status": "passed" if error <= tolerance else "failed",
                        "absolute_error": error, "tolerance": float(tolerance)}
    return result


def audit_scale(record):
    """Validate and summarize a predeclared scaling record."""
    if not isinstance(record, dict):
        raise ValueError("scale record must be an object")
    for key in ("reference_size", "actual_size", "scale_factor", "preserve_metrics", "observed_metrics"):
        if key not in record:
            raise ValueError(f"scale record missing {key}")
    if not isinstance(record["reference_size"], int) or record["reference_size"] <= 0:
        raise ValueError("reference_size must be a positive integer")
    if not isinstance(record["actual_size"], int) or record["actual_size"] <= 0:
        raise ValueError("actual_size must be a positive integer")
    if not isinstance(record["scale_factor"], (int, float)) or not math.isfinite(float(record["scale_factor"])) or record["scale_factor"] <= 0:
        raise ValueError("scale_factor must be positive and finite")
    preserve = record["preserve_metrics"]
    if not isinstance(preserve, list) or not preserve or any(not isinstance(v, str) or not v.strip() for v in preserve):
        raise ValueError("preserve_metrics must be a nonempty list")
    observed = record["observed_metrics"]
    if not isinstance(observed, dict):
        raise ValueError("observed_metrics must be an object")
    missing = sorted(set(preserve) - set(observed))
    if record.get("equivalent") is True and missing:
        raise ValueError("equivalent claim lacks observed preserved metrics: " + ", ".join(missing))
    status = "not_evaluated" if missing else "evaluated"
    return {"status": status, "missing_metrics": missing,
            "reference_size": record["reference_size"], "actual_size": record["actual_size"],
            "preserve_metrics": preserve,
            "not_preserved_metrics": record.get("not_preserved_metrics", [])}
