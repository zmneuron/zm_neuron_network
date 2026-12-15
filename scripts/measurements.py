"""Recompute scientific observations, calibration readouts and reported values from CSV.

A scientific measurement defaults to one uniquely selected record. A claim
defaults to the mean, as in the original delivery format. Keep this distinction
explicit at the two call sites, and use the same arithmetic thereafter.
"""
from __future__ import annotations

import csv
from fractions import Fraction
import math
import re
import statistics

from check_records import csv_number, csv_records, finite, local, require, same_readout
from recovery_fraction import FRACTION_UNITS, recovery_from_rows

SCALARS = {"first", "mean", "median", "sum", "min", "max", "zero_fraction"}
PAIRED = {"paired_mean", "paired_ci95_low", "paired_ci95_high"}
STATISTICS = {"mean": "mean", "average": "mean", "均值": "mean", "平均值": "mean",
              "median": "median", "中位数": "median", "sum": "sum", "总和": "sum",
              "min": "min", "minimum": "min", "最小值": "min",
              "max": "max", "maximum": "max", "最大值": "max",
              "count": "count", "计数": "count",
              "zero_fraction": "zero_fraction", "零值比例": "zero_fraction",
              "pearson": "pearson", "recovery_fraction": "recovery_fraction"}
COUNT_UNITS = {"count", "counts", "次", "个", "spike", "spikes", "event", "events", "rows"}


def check_statistic(target, source):
    """Detect a conflicting direct aggregation. A unique row can already be an estimate."""
    if not isinstance(source, dict):
        return
    requested = STATISTICS.get(target["statistic"].strip().casefold())
    if not requested:
        return
    raw = source.get("raw_calculation") or {}
    require(isinstance(raw, dict), "Invalid raw calculation")
    operation = raw.get("operation") or source.get("operation")
    if operation in set(STATISTICS.values()) | {"count"}:
        require(operation == requested,
                f"目标统计量 {target['statistic']} 与实际取数运算 {operation} 不同")


def column_units(root, datasets):
    """Resolve units for the actual file and column, including CSV exports of recordings."""
    result = {}
    for data in datasets:
        reference = data.get("path") or data.get("observations_ref") or data.get("source_ref")
        if not reference or data.get("available") is False or not data.get("fields"):
            continue
        path = local(root, reference)
        for key, field in data["fields"].items():
            if isinstance(field, dict) and field.get("unit"):
                unit = _field(field["unit"], "column unit").strip().replace("μ", "u").replace("µ", "u")
                require(result.setdefault((path, key), unit) == unit, f"Conflicting units for {reference}/{key}")
    return result


def _check_unit(root, source, unit, declared):
    op = source.get("operation", "mean")
    if op in {"zero_fraction", "pearson", "recovery_fraction"}:
        require(unit in FRACTION_UNITS | {""}, "A fraction or correlation is dimensionless")
        return
    if op == "count":
        require(unit in COUNT_UNITS | {"1", ""}, "A count cannot carry a physical unit")
        return
    actual = declared.get((local(root, source["csv_ref"]), source.get("column")))
    if not actual:
        return
    unit = unit.strip().replace("μ", "u").replace("µ", "u")
    if actual in COUNT_UNITS and (unit in COUNT_UNITS | {"1", ""} or
            op in {"mean", "median"} and unit.partition("/")[0] in COUNT_UNITS and unit.partition("/")[2]):
        return
    require(unit == actual or {unit, actual} <= FRACTION_UNITS | {""},
            f"Reported unit {unit!r} conflicts with the actual column unit {actual!r} in {source['csv_ref']}")


def _field(value, label):
    require(isinstance(value, str) and value.strip(), f"Missing {label}")
    return value


def _normalized(values):
    """Rescale by a power of two to keep sums of squares in range."""
    _, exponent = math.frexp(max(map(abs, values)))
    return [math.ldexp(v, -exponent) for v in values]


def aggregate(operation, values, other=()):
    require(values, "Claim selector matches no data")
    if operation == "first":
        require(len(values) == 1, "First-value claim needs a unique row")
        return values[0]
    if operation == "zero_fraction":
        return sum(v == 0 for v in values) / len(values)
    if operation in {"min", "max"}:
        return (min if operation == "min" else max)(values)
    if operation == "median":
        values = sorted(values)
        mid = len(values) // 2
        if len(values) % 2:
            return values[mid]
        # Avoid doubling the largest representable reading before averaging.
        values = values[mid - 1:mid + 1]
        operation = "mean"
    if operation == "mean":
        result = statistics.mean(values)
        if not result and any(values):
            require(sum(map(Fraction, values)) == 0, "Nonzero mean rounded to zero")
        return result
    if operation == "sum":
        try:
            return math.fsum(values)
        except OverflowError:
            return float(sum(map(Fraction, values)))
    if operation == "pearson":
        require(len(values) >= 2 and min(other) < max(other) and min(values) < max(values),
                "Correlation needs paired, finite, varying observations")
        return statistics.correlation(_normalized(values), _normalized(other))
    raise ValueError(f"Unsupported claim operation: {operation}")


def scalar_statistic(path, source, operation):
    """Read one explicitly defined statistic. Filter on exact source cell text."""
    require(isinstance(source, dict), "A measurement needs a CSV selector")
    where = source.get("where", {})
    require(isinstance(where, dict) and all(isinstance(k, str) and k.strip() and
            (isinstance(v, str) or finite(v) or isinstance(v, bool)) for k, v in where.items()),
            "Invalid claim row selector")
    require(isinstance(operation, str) and operation in SCALARS | {"count", "pearson"},
            f"Unsupported claim operation: {operation}")
    required = set(where)
    if operation != "count":
        required.add(_field(source.get("column"), "claim column"))
    if operation == "pearson":
        required.add(_field(source.get("other_column"), "other claim column"))
    selected = (row for row in csv_records(path, required) if all(row[k] == str(v) for k, v in where.items()))
    if operation == "count":
        count = sum(1 for _ in selected)
        require(count > 0, "Claim selector matches no data")
        return count
    values, other = [], []
    for row in selected:
        values.append(csv_number(row[source["column"]]))
        if operation == "pearson":
            other.append(csv_number(row[source["other_column"]]))
    try:
        actual = aggregate(operation, values, other)
    except ArithmeticError as error:
        raise ValueError(f"{path.name}: {operation} exceeds the numerical range") from error
    require(finite(actual), "Claim statistic is not finite")
    return actual


def csv_statistic(root, claim, allowed):
    require(isinstance(claim, dict), "Missing quantitative claim or source")
    path = local(root, claim.get("csv_ref"))
    require(allowed is None or path in allowed, "Quantitative claim CSV is not bound to a completed run or declared reference data")
    where = claim.get("where", {})
    require(isinstance(where, dict), "Invalid claim row selector")
    operation = claim.get("operation", "mean")
    require(isinstance(operation, str), "Invalid claim operation")
    if operation in PAIRED:
        from paired_readout import contrast
        result = contrast(path, claim["unit_id"], claim["arm"], claim["column"], claim["left"], claim["right"],
                          unit=claim["unit"], expected_ids=claim.get("expected_ids"), where=where)
        if operation == "paired_mean":
            return result["mean"]
        require(result["ci95"] is not None, "A paired confidence interval requires at least two independent units")
        return result["ci95"][0 if operation == "paired_ci95_low" else 1]
    if operation == "recovery_fraction":
        with path.open(encoding="utf-8-sig", newline="") as handle:
            try:
                return recovery_from_rows(csv.DictReader(handle, strict=True), claim, where)
            except csv.Error as error:
                raise ValueError(f"恢复比例原表的 CSV 格式无效：{error}") from error
    return scalar_statistic(path, claim, operation)


def _display(actual, claim):
    spec = claim.get("format", ".6g")
    # Only numeric formats. Bound field width and precision before formatting.
    require(isinstance(spec, str) and re.fullmatch(r"[+ -]?z?#?0?[0-9]{0,3}[,_]?(?:\.[0-9]{1,3})?[eEfFgGd%]?", spec),
            "Invalid quantitative display format")
    rendered = format(actual, spec)
    number = rendered.strip().removesuffix("%").replace(",", "").replace("_", "")
    require(finite(float(number)) and (actual == 0 or float(number) != 0),
            "Displayed value is out of range or rounds a nonzero observation to zero")
    if claim.get("unit"):
        unit = _field(claim["unit"], "claim unit")
        require(not spec.endswith("%"), "A percentage format already includes its unit")
        rendered += " " + unit
    require(claim.get("text") == rendered, "Claim display does not match its recomputed value/format/unit")
    return rendered


def verify_claim(root, claim, allowed=None, raw_paths=None, *, declared_units=None):
    actual = csv_statistic(root, claim, allowed)
    raw = claim.get("raw_calculation")
    if raw is not None:
        require(isinstance(raw, dict), "Invalid raw calculation")
        permitted = raw_paths if raw_paths is not None else allowed
        if raw.get("operation") == "difference":
            derived = csv_statistic(root, raw["left"], permitted) - csv_statistic(root, raw["right"], permitted)
            units = {term["unit"] for term in (raw["left"], raw["right"], claim) if term.get("unit")}
            require(len(units) <= 1, "A difference requires comparable units")
        else:
            derived = csv_statistic(root, raw, permitted)
            if raw.get("operation") in PAIRED:
                require((claim.get("unit") or "1") == raw["unit"], "Paired result and underlying readout units differ")
        require(same_readout(derived, actual),
                "Reported statistic disagrees with recomputation from its underlying observations")
    elif raw_paths is not None:
        require(local(root, claim.get("csv_ref")) in raw_paths,
                "A derived result table needs a raw calculation for its reported quantitative claim")
    terms = [raw["left"], raw["right"]] if raw and raw.get("operation") == "difference" else [raw or {}]
    if declared_units is not None:
        require(isinstance(claim.get("unit", ""), str), "Invalid reported unit")
        for source in (claim, *terms):
            if source:
                _check_unit(root, source, claim.get("unit", ""), declared_units)
    if any(term.get("operation") == "recovery_fraction" for term in [claim, *terms]):
        require(not claim.get("unit") or claim["unit"] in FRACTION_UNITS, "恢复比例的结果单位应为无量纲")
    require(same_readout(actual, claim.get("value")), "Quantitative claim disagrees with actual CSV data")
    return _display(actual, claim)
