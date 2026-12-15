"""Read-only checks of parameter mappings, resolved JSON config and network CSVs.

Uses only the Python standard library. It neither runs model code nor judges
the biological applicability of a source. See references/automatic-checks.md.
"""
from __future__ import annotations

import argparse
import sys
import csv
import json
import math
from graphlib import TopologicalSorter
from pathlib import Path

if __name__ == "__main__" and getattr(sys.flags, "safe_path", False):
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from check_records import (checked_files, csv_number, csv_records, finite, fingerprint, local,
                           parse_json, pointer, pointer_tokens, verify_check)


from physical_units import (PER_TIME_DIMENSIONS, UNITS, arithmetic_result, convert,
                            derived_value, unit_name, unit_scale)


METHODS = {"direct", "unit_conversion", "derived", "fitted", "assumption", "numerical_setting"}
REQUIRED = {
    "parameter_id", "config_path", "source_ref", "source_value", "source_unit",
    "method", "model_value", "model_unit", "derivation_ref", "code_ref", "rationale",
}


INPUT_ERRORS = (OSError, ValueError, TypeError, KeyError, IndexError, ArithmeticError, AttributeError, csv.Error)


def read_json(path):
    return parse_json(path.read_text(encoding="utf-8-sig"))


def number(value):
    if not finite(value):
        raise ValueError(f"Expected finite number, got {value!r}")
    return value


def values(value):
    if isinstance(value, list):
        for item in value:
            yield from values(item)
    else:
        yield number(value)


def same(actual, expected, rtol=1e-9, atol=0.0):
    if isinstance(expected, list):
        return isinstance(actual, list) and len(actual) == len(expected) and all(
            same(a, b, rtol, atol) for a, b in zip(actual, expected))
    if isinstance(expected, bool):
        return isinstance(actual, bool) and actual == expected
    if isinstance(expected, (int, float)):
        return not isinstance(actual, bool) and isinstance(actual, (int, float)) and math.isclose(
            number(actual), number(expected), rel_tol=rtol, abs_tol=atol)
    return type(actual) is type(expected) and actual == expected


def same_parameter(actual, expected, rtol, atol):
    """Representation tolerance must never mask loss, sign reversal or a unit-scale error."""
    if isinstance(expected, list):
        return (isinstance(actual, list) and len(actual) == len(expected) and
                all(same_parameter(a, b, rtol, atol) for a, b in zip(actual, expected)))
    if not same(actual, expected, rtol, atol):
        return False
    if finite(actual) and finite(expected) and actual != expected:
        # Use the smaller magnitude so reversing the comparison cannot hide a factor of 1000.
        scale = min(abs(actual), abs(expected))
        return abs(actual - expected) < scale and abs(actual - expected) <= max(atol, scale * rtol)
    return True


def check_config_unit(config, path, model_unit, identity, review):
    parent_path, _, leaf = path.rpartition("/")
    parent = pointer(config, parent_path) if parent_path else config
    # An indexed item has the same explicit unit as its array (including nested bounds).
    while isinstance(parent, list):
        parent_path, _, leaf = parent_path.rpartition("/")
        parent = pointer(config, parent_path) if parent_path else config
        if not parent_path and isinstance(parent, list):
            break
    declared = parent.get("unit") if isinstance(parent, dict) else None
    unit = unit_name(model_unit)
    if leaf in {"value", "lower", "upper", "bounds"} and isinstance(parent, dict) and "unit" in parent:
        expected = unit_scale(unit_name(declared))
        if unit_name(declared) != unit and (expected is None or expected != unit_scale(unit)):
            raise ValueError(f"Config declares {declared} for {leaf}, mapping declares {model_unit}")
        return
    # A name is a clue, not a schema. Keep a dimensionless fallback visible for manual review.
    if unit != "1":
        return
    for token in (leaf, parent_path.rsplit("/", 1)[-1]):
        _, separator, suffix = token.rpartition("_")
        if separator and "_per_" not in token and suffix in UNITS and suffix not in {"1", "count"}:
            review.append(dict(parameter_id=identity, config_path=path, reason=f"配置名称含单位 {suffix}，参数表填 1。请对照方程或接口核实。"))
            break


def numeric_paths(value, prefix=""):
    if isinstance(value, dict):
        for key, item in value.items():
            token = str(key).replace("~", "~0").replace("/", "~1")
            yield from numeric_paths(item, prefix + "/" + token)
    elif isinstance(value, list):
        for i, item in enumerate(value):
            yield from numeric_paths(item, prefix + "/" + str(i))
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        number(value)
        yield prefix


def csv_rows(path, required):
    for row in csv_records(path, required):
        yield {key: value.strip() for key, value in row.items()}


def artifact(project, reference):
    return local(project, reference)


def _parameter_value(value):
    if isinstance(value, list):
        if not value:
            raise ValueError("Empty array cannot define a mapped parameter")
        for item in value:
            _parameter_value(item)
    elif value is None or isinstance(value, dict):
        raise ValueError("Use a scalar/list value; map distribution fields separately")


def _check_mappings(rows):
    # Check each proper prefix directly, including when the child appears first.
    paths = {row["config_path"] for row in rows}
    for path in paths:
        tokens = path.split("/")
        for index in range(2, len(tokens)):
            parent = "/".join(tokens[:index])
            if parent in paths:
                raise ValueError(f"Overlapping parameter mappings: {parent} and {path}")


def check_project(project, config_path, parameters_path, network_path=None, runtime_path=None):
    project = Path(project).resolve()
    report = {
        "status": "failed", "scope": "Declared parameters, circuit exports and requested numerical comparisons only",
        "parameters_checked": 0, "numeric_config_values": 0, "network_checked": False,
        "issues": [], "manual_review": [], "summary": {},
    }

    def issue(check, detail):
        report["issues"].append({"check": check, "detail": str(detail)})

    try:
        config = read_json(local(project, str(config_path)))
        if not isinstance(config, dict):
            raise ValueError("Resolved config must be a JSON object")
        numeric = set(numeric_paths(config))
        report["numeric_config_values"] = len(numeric)
        rows = list(csv_rows(local(project, str(parameters_path)), REQUIRED))
        if not rows:
            raise ValueError("Parameter mapping has no data rows")
    except INPUT_ERRORS as error:
        issue("input", error)
        return report

    try:
        _check_mappings(rows)
    except ValueError as error:
        issue("parameter", error)
    covered, ids, paths, units = set(), set(), set(), {}
    for row in rows:
        identity = row["parameter_id"]
        path = row["config_path"]
        report["parameters_checked"] += 1
        try:
            if not identity or identity in ids or path in paths:
                raise ValueError("Missing/duplicate parameter_id or duplicate config_path")
            ids.add(identity)
            paths.add(path)
            method = row["method"]
            if method not in METHODS or not row["rationale"] or not row["model_unit"]:
                raise ValueError("Method, rationale and model_unit are required")
            artifact(project, row["code_ref"])
            expected = parse_json(row["model_value"])
            _parameter_value(expected)
            actual = pointer(config, path)
            check_config_unit(config, path, row["model_unit"], identity, report["manual_review"])
            rtol = csv_number(row.get("rtol") or "1e-9")
            atol = csv_number(row.get("atol") or "0")
            if not 0 <= rtol < 1 or atol < 0:
                raise ValueError("Expected 0 <= rtol < 1 and nonnegative atol")
            if unit_name(row["model_unit"]) == "count":
                # Count identity is discrete, including in arrays and very large networks.
                convert(actual, "count", "count")
                convert(expected, "count", "count")
                if actual != expected:
                    raise ValueError("A configuration count must match exactly")
            if not same_parameter(actual, expected, rtol, atol):
                raise ValueError(f"Config value {actual!r} differs from mapped value {expected!r}")
            if method not in {"assumption", "numerical_setting"} and not row["source_ref"]:
                raise ValueError("source_ref is required for this method")
            if method in {"direct", "unit_conversion"}:
                original = parse_json(row["source_value"])
                if method == "direct":
                    if unit_name(row["source_unit"]) != unit_name(row["model_unit"]):
                        raise ValueError("Direct adoption must retain units; use unit_conversion")
                    converted = original
                else:
                    converted = convert(original, row["source_unit"], row["model_unit"])
                if row["model_unit"] == "count" and expected != converted:
                    raise ValueError("A source count must match exactly")
                if not same_parameter(expected, converted, rtol, atol):
                    raise ValueError(f"Mapped value disagrees with source/conversion: {converted!r}")
            elif method in {"derived", "fitted"}:
                artifact(project, row["derivation_ref"])
                report["manual_review"].append({"parameter_id": identity, "method": method,
                                                "reference": row["derivation_ref"]})
            for bound, compare in (("lower_bound", lambda a, b: a >= b),
                                   ("upper_bound", lambda a, b: a <= b)):
                if row.get(bound):
                    limit = csv_number(row[bound])
                    if not all(compare(value, limit) for value in values(actual)):
                        raise ValueError(f"Value outside {bound}={limit}")
            if row.get("integer", "").lower() not in {"", "true", "false"}:
                raise ValueError("integer must be true, false or empty")
            if row.get("integer", "").lower() == "true" and not all(float(x).is_integer() for x in values(actual)):
                raise ValueError("Expected integer value(s)")
            for leaf in numeric_paths(actual, path):
                covered.add(leaf)
                units[leaf] = unit_name(row["model_unit"])
            units[path] = unit_name(row["model_unit"])
        except INPUT_ERRORS as error:
            issue("parameter", f"{identity or '(unnamed)'} {path}: {error}")
    missing = sorted(numeric - covered)
    if missing:
        issue("coverage", "Unmapped or invalid numeric config fields: " + ", ".join(missing))

    report.update(stimulus_checked=False, solver_checked=False, synapses_checked=False,
                  membrane_checked=False, network_origin_checked=False)
    cells = observed = None
    if network_path is not None:
        try:
            network = read_json(local(project, str(network_path)))
            cells = check_network(project, config, units, network, report, issue)
        except INPUT_ERRORS as error:
            issue("network_input", error)
    report["runtime_checked"] = False
    if runtime_path is not None:
        try:
            observed = check_runtime(project, config_path, config, rows, runtime_path, report)
        except INPUT_ERRORS as error:
            issue("runtime_parameters", error)
    if cells is not None:
        try:
            _verify_network_origin(project, config, network, observed, cells, report)
        except INPUT_ERRORS as error:
            issue("network_origin", error)
    report["status"] = "passed" if not report["issues"] else "failed"
    return report


def check_runtime(project, config_path, config, mappings, runtime_path, report):
    runtime = read_json(local(project, str(runtime_path)))
    if not isinstance(runtime, dict) or type(runtime.get("schema_version")) is not int or runtime["schema_version"] != 1:
        raise ValueError("Unsupported runtime parameter schema")
    if runtime.get("config_sha256") != fingerprint(local(project, str(config_path))):
        raise ValueError("Runtime export belongs to another configuration")
    checked_code = checked_files(project, runtime.get("code_sha256"), "runtime exporter and model code")
    check = verify_check(project, runtime.get("check_ref"), config_path=config_path,
                         code_refs=runtime["code_sha256"], result_refs=[str(runtime_path)])
    if check["run_id"] != runtime.get("run_id"):
        raise ValueError("Runtime export/check run mismatch")
    mapping = {row["parameter_id"]: row for row in mappings}
    by_path = {row["config_path"]: unit_name(row["model_unit"]) for row in mappings}
    observed = runtime.get("parameters")
    if not isinstance(observed, list) or not observed:
        raise ValueError("No actual instance parameters exported")
    seen = set()
    for item in observed:
        identity = item["parameter_id"]
        if identity not in mapping or identity in seen:
            raise ValueError(f"Unknown/duplicate runtime parameter: {identity}")
        seen.add(identity)
        row = mapping[identity]
        if item.get("config_path") != row["config_path"]:
            raise ValueError(f"Runtime/config path mismatch: {identity}")
        artifact(project, item["getter_ref"])
        if local(project, item["getter_ref"]) not in checked_code:
            raise ValueError(f"Getter implementation is not bound to runtime export: {identity}")
        ids, actual = item.get("object_ids"), item.get("values")
        if (not isinstance(ids, list) or not ids or len(ids) != len(set(ids)) or
                any(not isinstance(x, str) or not x or x != x.strip() for x in ids)):
            raise ValueError(f"Missing/duplicate runtime object IDs: {identity}")
        if not isinstance(actual, list) or len(actual) != len(ids):
            raise ValueError(f"Runtime object/value count mismatch: {identity}")
        if "count_path" in item:
            if by_path.get(item["count_path"]) != "count":
                raise ValueError(f"Runtime count_path requires a mapped count: {identity}")
            if len(ids) != number(pointer(config, item["count_path"])):
                raise ValueError(f"Incomplete runtime object coverage: {identity}")
        else:
            report["manual_review"].append({"parameter_id": identity, "reason": "Runtime object completeness needs project-specific check"})
        expected = pointer(config, row["config_path"])
        for value in actual:
            same_label = unit_name(item["unit"]) == unit_name(row["model_unit"])
            converted = value if same_label and unit_name(item["unit"]) != "count" else convert(
                value, item["unit"], row["model_unit"])
            if ((row["model_unit"] == "count" and converted != expected) or
                    not same_parameter(converted, expected, csv_number(row.get("rtol") or "1e-9"),
                                       csv_number(row.get("atol") or "0"))):
                raise ValueError(f"Actual instance differs from configuration: {identity}")
    derived, dependencies = {}, {}
    derivations = runtime.get("derivations", [])
    if not isinstance(derivations, list):
        raise ValueError("Runtime derivations must be an array")
    for item in derivations:
        identity = item["parameter_id"]
        if identity not in mapping or identity in derived or mapping[identity]["method"] != "derived":
            raise ValueError(f"Unknown/duplicate/non-derived arithmetic result: {identity}")
        operands = item.get("operands")
        if not isinstance(operands, list) or not operands:
            raise ValueError(f"Missing derivation operands: {identity}")
        target = mapping[identity]["config_path"]
        dependencies[target] = []
        numbers, operand_units = [], []
        for operand in operands:
            if not isinstance(operand, dict) or not all(
                    isinstance(operand.get(key), str) and operand[key].strip() for key in ("unit", "source_ref")):
                raise ValueError(f"Missing operand unit/source: {identity}")
            if "config_path" in operand:
                path = operand["config_path"]
                if path not in by_path:
                    raise ValueError(f"Unknown operand config path for {identity}: {path}")
                value = convert(number(pointer(config, path)), by_path[path], operand["unit"])
                if (value != operand["value"] if by_path[path] == "count"
                        else not same_parameter(value, operand["value"], 1e-9, 0.0)):
                    raise ValueError(f"Operand differs from actual configuration: {identity} {path}")
                dependencies[target].append(path)
            numbers.append(number(operand["value"]))
            operand_units.append(unit_name(operand["unit"]))
        calculated = derived_value(item.get("operation"), numbers, operand_units, item["result_unit"], identity)
        row = mapping[identity]
        unit = unit_name(row["model_unit"])
        result = convert(calculated, item["result_unit"], unit)
        expected = pointer(config, row["config_path"])
        if unit == "count":
            matches = result == number(expected)
        else:
            matches = same_parameter(result, expected, csv_number(row.get("rtol") or "1e-9"),
                                     csv_number(row.get("atol") or "0"))
        if not matches:
            raise ValueError(f"Recomputed derivation disagrees with configuration: {identity} "
                             f"({result} {unit} vs {expected} {unit})")
        derived[identity] = {"value": result, "unit": unit}
        reason = "已复算数值和单位，仍需核实操作数来源、单位声明与公式适用条件。"
        if "volume_unit" in operand_units:
            reason = "仅将同名 volume_unit 约分。请核实两处体积单位定义、取值和来源。"
        report["manual_review"].append({"parameter_id": identity, "reason": reason})
    list(TopologicalSorter(dependencies).static_order())
    report.update(runtime_checked=True, runtime_parameter_ids=sorted(seen),
                  derivations_recomputed=sorted(derived), derivation_values=derived)
    return runtime, check


def check_network(project, config, units, spec, report, issue):
    from network_accuracy import check_connections, load_cells

    if not isinstance(spec, dict) or not isinstance(spec.get("cells"), dict):
        raise ValueError("Network specification requires cells")
    unknown = set(spec) - {"cells", "connections", "stimulus", "synapse_replay", "solver_accuracy",
                           "membrane_balance", "run_id", "run_ref"}
    if unknown:
        raise ValueError(f"Unknown network checks: {sorted(unknown)}")

    def configured(path, target_unit):
        if path not in units:
            raise ValueError(f"Expected config path needs a valid parameter mapping: {path}")
        return convert(pointer(config, path), units[path], target_unit)

    summary = report["summary"]
    cells, points = load_cells(project, spec["cells"], configured, summary, issue)
    report["network_checked"] = True
    if "connections" in spec:
        check_connections(project, spec, cells, points, configured, lambda path: pointer(config, path),
                          summary, report["manual_review"], issue)
    if "stimulus" in spec:
        try:
            from stimulus_accuracy import check_stimulus
            summary["stimulus"] = check_stimulus(project, config, units, spec["stimulus"], cells,
                                                 pointer=pointer, convert=convert)
            report["stimulus_checked"] = True
        except INPUT_ERRORS as error:
            issue("stimulus", error)
    if "synapse_replay" in spec:
        try:
            from synaptic_response import check_synapses
            summary["synapse_replay"] = check_synapses(project, spec, cells, configured)
            report["synapses_checked"] = True
        except INPUT_ERRORS as error:
            issue("synapse_replay", error)
    if "solver_accuracy" in spec:
        from solver_accuracy import check_solver_accuracy
        result = check_solver_accuracy(project, spec["solver_accuracy"], config=config, network=spec, units=units)
        summary["solver_accuracy"] = result
        if result["status"] == "passed" and report["synapses_checked"]:
            from check_records import same_readout
            trace = summary["synapse_replay"]
            if (not same_readout(trace["dt_ms"], result["production_dt_ms"])
                    or not same_readout(trace["duration_ms"], result["duration_ms"])):
                issue("network_origin", "电导回放与采用的求解记录步长或时长不一致")
        if result["scope"] == "sampled_trace_step_sensitivity":
            report["manual_review"].append({"reason": "本次仅比较步长敏感性，缺少解析参照，不能据此断定方程实现正确。"})
        if result.get("verified_simulation_runs") == 0:
            report["manual_review"].append({"reason": "步长比较缺少各档独立的运行记录，仍需核实每档的原始导出、代码和计算环境。"})
        if result["scope"].startswith("per_cell_spike_"):
            report["manual_review"].append({"reason": "逐细胞尖峰计数稳定只支持计数复现。时序、轨迹及生理有效性各需单独检验。"})
        report["solver_checked"] = result["status"] == "passed"
        if not report["solver_checked"]:
            issue("solver_accuracy", "; ".join(result["issues"]) or result["status"])
    if "membrane_balance" in spec:
        try:
            from membrane_balance import check_balance
            summary["membrane_balance"] = check_balance(project, config, units, spec, cells, configured, summary)
            report["membrane_checked"] = True
            report["manual_review"].append({"reason": "须核实离子电流来自通道方程或独立记录。电流平衡无法辨别用同一式子反算的电流。"})
        except INPUT_ERRORS as error:
            issue("membrane_balance", error)
    return cells


def _verify_network_origin(project, config, spec, observed, cells, report):
    """Require a recorded circuit to belong to the same execution as the measured objects."""
    from check_records import RUN_SCHEMA, same_structure, verify_run

    measured, check = observed if observed else (None, None)
    roster = spec["cells"].get("runtime_parameters", {})
    if not isinstance(roster, dict):
        raise ValueError("cells.runtime_parameters must map parameter IDs to population lists")
    if roster:
        if not measured:
            raise ValueError("Inspecting runtime cell IDs requires an instance export")
        by_id = {item["parameter_id"]: item for item in measured["parameters"]}
        for pid, groups in roster.items():
            if not (isinstance(groups, list) and groups and len(set(groups)) == len(groups)
                    and set(groups) <= spec["cells"]["populations"].keys() and pid in by_id):
                raise ValueError(f"Invalid runtime population assignment: {pid}")
            expected = {cid for cid, pop in cells.items() if pop in groups}
            actual = set(by_id[pid]["object_ids"])
            if actual != expected:
                raise ValueError(f"{pid} cell IDs differ: missing {sorted(expected-actual)[:5]}, "
                                 f"extra {sorted(actual-expected)[:5]}")
        report["summary"]["cell_parameters_checked"] = sorted(roster)

    target = spec.get("run_ref")
    if "run_ref" in spec:
        local(project, target)
    if check:
        if "run_ref" in spec and local(project, target) != local(project, check["run_ref"]):
            raise ValueError("Network and instance export identify different run records")
        target = check["run_ref"]
    run_id = spec.get("run_id")
    if "run_id" in spec and (not isinstance(run_id, str) or not run_id.strip()):
        raise ValueError("Network run_id must be nonempty")
    exports = []
    for section, checked, fields in (("stimulus", "stimulus_checked", ("records",)),
                                     ("synapse_replay", "synapses_checked", ("spikes", "traces")),
                                     ("membrane_balance", "membrane_checked", ("records",)),
                                     ("solver_accuracy", "solver_checked", ("production_run",))):
        if section not in spec:
            continue
        if not report[checked]:
            return  # The section already explains its own unsupported or invalid output.
        observed_row = report["summary"][section]
        identity = observed_row.get("run_id", observed_row.get("production_run_id"))
        if identity is not None:
            if run_id is not None and identity != run_id:
                raise ValueError(f"{section} and network run IDs differ")
            run_id = identity
        record = observed_row if section == "solver_accuracy" else spec[section]
        exports.extend(record[k] for k in fields)
    if not target:
        report["manual_review"].append({"reason": "只核对导出表与配置，未提供运行记录，不能确认这些数据来自采用的仿真。"})
        return
    data = read_json(local(project, target))
    if run_id is not None and data["run_id"] != run_id:
        raise ValueError("Network or stimulus belongs to a different run")
    refs = [spec[k]["path"] for k in ("cells", "connections") if k in spec]
    refs.extend(exports)
    paths = [local(project, ref) for ref in refs]
    if len(paths) != len(set(paths)):
        raise ValueError("Each declared network table must reference a distinct execution output")
    if data.get("record_schema") == RUN_SCHEMA:
        # verify_check has already validated its run. With a standalone
        # --network, explicitly verify the record, its configuration and outputs.
        if not check:
            data = verify_run(project, target)
        if not same_structure(read_json(local(project, data["config_ref"])), config):
            raise ValueError("Network configuration differs from the executed configuration")
        if data["stage"] not in {"simulation", "construction"}:
            raise ValueError("Network tables must come from the construction or simulation run")
        outputs = {local(project, k) for k in data["output_sha256"]}
        report["network_model_version"] = data["model_version"]
    elif check and "run_ref" not in spec:
        outputs = {local(project, k) for k in check["data_sha256"]}
        report["manual_review"].append({"reason": "旧格式只能检查已登记的文件，无法确认每份表都是该轮直接导出。"})
    else:
        raise ValueError("A network run_ref requires a verified run record")
    for path in paths:
        if path not in outputs:
            raise ValueError(f"Network export does not belong to the checked run: {path.name}")
    report["network_run_id"] = data["run_id"]
    report["network_run_ref"] = target
    report["network_origin_checked"] = data.get("record_schema") == RUN_SCHEMA


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, default=Path.cwd())
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--parameters", type=Path, required=True)
    parser.add_argument("--network", type=Path, help="Optional network check specification")
    parser.add_argument("--runtime", type=Path, help="Actual instance values and arithmetic derivations")
    parser.add_argument("--output", type=Path, help="Optional NEW report file; existing files are never overwritten")
    args = parser.parse_args(argv)
    report = check_project(args.project, args.config, args.parameters, args.network, args.runtime)
    text = json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False)
    if args.output:
        try:
            output = (args.project / args.output).resolve()
            if not output.is_relative_to(args.project.resolve()):
                raise ValueError("Report output outside project")
            with output.open("x", encoding="utf-8") as stream:
                stream.write(text + "\n")
        except (OSError, ValueError) as error:
            report["status"] = "failed"
            report["issues"].append({"check": "report_output", "detail": str(error)})
            text = json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False)
    print(text)
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
