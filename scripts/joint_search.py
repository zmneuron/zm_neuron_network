"""Check a finite joint calibration design against the actual candidate configurations."""
from __future__ import annotations

import csv
import math
from graphlib import TopologicalSorter
from itertools import islice, product
from pathlib import Path, PurePosixPath

from calibration import finite, fingerprint
from check_model import check_config_unit, pointer
from physical_units import arithmetic_result, convert, derived_value, unit_scale
from check_records import fingerprint as file_digest, local, read, require, verify_run


def _labels(values, name):
    require(isinstance(values, list) and values and all(
        isinstance(v, str) and v and v.strip() == v or type(v) is int for v in values
    ), f"{name} 须列出条件名或重复标识")
    require(len(set(map(str, values))) == len(values), f"{name} 存在重复标识")
    return values


def task_axes(space):
    design = space["joint_search"]
    require(isinstance(space.get("config_refs"), list) and all(isinstance(v, str) for v in space["config_refs"]),
            "config_refs 须列出实际候选配置的路径")
    return {"config_ref": _labels(space["config_refs"], "config_refs"),
            "condition": _labels(design["conditions"], "conditions"),
            "repeat": _labels(design["repeats"], "repeats")}


def check_design(root: Path, space, configurations):
    """Check coverage by counting distinct feasible tuples, without expanding a huge product."""
    design = space["joint_search"]
    require(isinstance(design, dict) and design.get("mode") in {"full", "sparse"},
            "联合搜索须说明完整组合 full 或稀疏联合取样 sparse")
    axes = design.get("axes")
    require(isinstance(axes, dict) and axes and all(isinstance(p, str) and p.startswith("/") for p in axes),
            "按实际配置路径列出独立待估参数及候选值")
    for path, values in axes.items():
        require(isinstance(values, list) and len(values) >= 2 and all(finite(v) for v in values)
                and len(set(values)) == len(values), f"独立待估参数须有多个不同的有限候选值：{path}")
    derived = design.get("derived", {})
    require(isinstance(derived, dict), "派生量须对应具体配置字段与计算式")
    require(not (set(axes) & set(derived)), "同一参数不能既独立取值又由其他量推导")
    from mismatch import _fixed, contrast_axes
    rule = contrast_axes(space, configurations)
    if rule is not None:
        require(set(rule["parameter_paths"]) == set(axes) and not rule.get("representation_path"),
                "首轮联合搜索使用同一模型，失配对照的独立参数须与组合轴一致")
    order = list(axes)
    levels = [set(axes[p]) for p in order]
    reference = read(local(root, design["reference_ref"]))
    original = tuple(pointer(reference, p) for p in order)
    require(all(finite(v) for v in original), "原始配置缺少待估参数的有限参考值")
    paths = order + list(derived)
    required_units = set(paths)
    equations = {}
    for path, formula in derived.items():
        require(isinstance(formula, dict) and isinstance(formula.get("operands"), list) and formula["operands"],
                f"派生量缺少方程或上游量：{path}")
        args = formula["operands"]
        require(all(finite(a) or isinstance(a, str) and a.startswith("/") for a in args), f"派生量的操作数无效：{path}")
        required_units.update(a for a in args if isinstance(a, str))
        equations[path] = [a for a in args if isinstance(a, str) and a in derived]
    units = design.get("units")
    if "units" in design:
        require(isinstance(units, dict) and required_units == units.keys() and all(map(unit_scale, units.values())),
                "逐项声明所有搜索轴、派生量及公式所用配置字段的物理单位")
        for path in axes:
            convert(axes[path], units[path], units[path])
    list(TopologicalSorter(equations).static_order())
    fixed = _fixed(reference, paths)
    tasks = task_axes(space)
    output = design.get("task_output")
    require(isinstance(output, str) and output.endswith(".csv") and not any(c in output for c in "\\:*?#[]")
            and not PurePosixPath(output).is_absolute() and ".." not in PurePosixPath(output).parts
            and PurePosixPath(output).as_posix() == output, "task_output 须为本次模拟输出目录内的 CSV 相对路径")
    require(set(configurations) == set(tasks["config_ref"]), "组合须与事前登记的实际配置文件逐一对应")
    scheduled = set()
    if design["reference_ref"] in configurations:
        require(fingerprint(configurations[design["reference_ref"]]) == fingerprint(reference),
                "原始配置与同名候选文件不一致")
    for ref, config in {design["reference_ref"]: reference, **configurations}.items():
        require(_fixed(config, paths) == fixed, f"固定参数、方程或结构在不同组合间发生变化：{ref}")
        if units is not None:
            for path, unit in units.items():
                check_config_unit(config, path, unit, path, [])
                observed = pointer(config, path)
                require(finite(observed), f"待估参数或派生量须为有限标量 {path}")
                convert(observed, unit, unit)
        for path, formula in derived.items():
            numbers = [pointer(config, a) if isinstance(a, str) else a for a in formula["operands"]]
            recorded = pointer(config, path)
            require(finite(recorded) and all(map(finite, numbers)), f"派生量或其上游缺少有限数值：{ref} {path}")
            if units is None:
                # Older, registered formulas specify their own conversion factors.
                value = arithmetic_result(formula.get("operation"), numbers, path)
            else:
                inputs = [units[a] if isinstance(a, str) else "1" for a in formula["operands"]]
                value = derived_value(formula.get("operation"), numbers, inputs, units[path], path)
            discrete = units is not None and unit_scale(units[path])[0] == "count"
            require(finite(value) and (recorded == value if discrete else math.isclose(recorded, value, rel_tol=1e-9)),
                    f"派生量与方程不一致：{ref} {path}")
    for ref, config in configurations.items():
        point = tuple(pointer(config, p) for p in order)
        require(all(finite(v) and v in options for v, options in zip(point, levels)),
                f"配置使用了预设范围以外的候选值：{ref}")
        require(point not in scheduled, f"同一参数组合登记了两次，条件与随机重复应单独记录：{ref}")
        scheduled.add(point)

    excluded = set()
    exclusions = design.get("excluded", [])
    require(isinstance(exclusions, list), "剔除项须列出参数组合及事前依据")
    for item in exclusions:
        require(isinstance(item, dict) and isinstance(item.get("values"), dict)
                and set(item["values"]) == set(order) and isinstance(item.get("reason"), str)
                and item["reason"].strip(), "每个剔除组合须给出完整参数取值及剔除原因")
        point = tuple(item["values"][p] for p in order)
        require(all(finite(v) and v in options for v, options in zip(point, levels))
                and point not in scheduled and point not in excluded, "剔除组合超出范围、已排程或重复")
        excluded.add(point)

    total = math.prod(map(len, levels))
    unsampled = total - len(excluded) - len(scheduled)
    sampled_ranges = {path: [min(row[i] for row in scheduled), max(row[i] for row in scheduled)]
                      for i, path in enumerate(order)}
    if design["mode"] == "full":
        require(unsampled == 0, f"完整联合搜索遗漏 {unsampled} 组，须补齐或登记明确的事前剔除依据")
    elif unsampled:
        for i, options in enumerate(levels):
            # An entire marginal level can be removed by the declared joint constraints.
            size_at_level = total // len(options)
            removed = {}
            for row in excluded:
                removed[row[i]] = removed.get(row[i], 0) + 1
            feasible_levels = [v for v in options if removed.get(v, 0) < size_at_level]
            sampled = {row[i] for row in scheduled}
            require(len(sampled) > 1 or len(feasible_levels) == 1,
                    f"稀疏联合设计遗漏了仍可改变的参数：{order[i]}")
        if len(order) > 1:
            at_reference = [b in options for b, options in zip(original, levels)]
            single_changes = sum(len(options) - int(at_reference[i]) for i, options in enumerate(levels)
                                 if all(at_reference[:i] + at_reference[i + 1:]))
            def joint(point):
                return sum(v != b for v, b in zip(point, original)) > 1
            possible_joint = total - int(all(at_reference)) - single_changes - sum(map(joint, excluded))
            require(not possible_joint or any(map(joint, scheduled)),
                    "稀疏首轮只有逐个调参，须安排可行的多参数同时变化组合")
    return dict(mode=design["mode"], cartesian=total, excluded=len(excluded), scheduled=len(scheduled),
                unsampled=unsampled, development_tasks=len(scheduled) * len(tasks["condition"]) * len(tasks["repeat"]),
                sampled_ranges=sampled_ranges, reference_fingerprint=fingerprint(reference),
                **({"units": units} if units is not None else {}))


def _task_rows(path, axes, allowed):
    """Keep one unambiguous status per task per run. Separate runs can document retries."""
    states = {}
    try:
        with path.open(encoding="utf-8-sig", newline="") as stream:
            rows = csv.DictReader(stream, strict=True)
            header = rows.fieldnames or []
            require(len(set(header)) == len(header) and all(k.strip() for k in header)
                    and set(axes) | {"status"} <= set(header),
                    f"联合任务结果表头重名或缺少组合、条件、重复或状态列：{path.name}")
            for row in rows:
                require(None not in row and None not in row.values(), f"联合任务结果行与表头不符：{path.name}")
                slot = tuple(row[name] for name in axes)
                require(all(v in options for v, options in zip(slot, allowed)), f"运行含未登记的联合任务：{slot}")
                state = row["status"]
                require(state in {"completed", "failed", "partial", "pending"}, f"未知任务状态：{slot}")
                require(states.setdefault(slot, state) == state, f"同一运行内的联合任务状态冲突：{slot}")
    except csv.Error as error:
        raise ValueError(f"联合任务 CSV 格式无效：{path.name} {error}") from error
    return states.items()


def check_runs(root, saved, plan_id, runs, model_version):
    """Count distinct completed parameter/condition/repeat slots from archived simulator outputs."""
    space_file = local(root, saved["ref"])
    require(file_digest(space_file) == saved["sha256"], "联合搜索方案与事前版本不同")
    space = read(space_file)
    design = space["joint_search"]
    summary = saved["joint_search"]
    require(fingerprint(read(local(root, design["reference_ref"]))) == summary["reference_fingerprint"]
            and file_digest(local(root, space["rationale_ref"])) == saved["rationale_sha256"],
            "原始对照配置或联合搜索的事前依据已改变")
    file_hashes, configurations = {}, {}
    for ref, digest in saved["configs"].items():
        path = local(root, ref)
        configurations[ref] = read(path)
        require(fingerprint(configurations[ref]) == digest, f"事前登记的候选配置已改变：{ref}")
        file_hashes[ref] = file_digest(path)
    require(fingerprint(check_design(root, space, configurations)) == fingerprint(summary),
            "联合搜索的任务数或覆盖范围与事前配置不一致")
    axes = task_axes(space)
    allowed = [set(map(str, vals)) for vals in axes.values()]
    completed, attempted, failed = set(), set(), set()
    code_versions = set()
    for run_item in runs:
        ref = run_item["record"]
        record = read(local(root, ref))
        output = (PurePosixPath(ref).parent / design["task_output"]).as_posix()
        if (record.get("stage") != "simulation" or record.get("model_version") != model_version
                or output not in record.get("output_sha256", {})):
            continue
        run = verify_run(root, ref, require_completed=False)
        require("run_id" not in run_item or run_item["run_id"] == run["run_id"], f"任务记录与运行身份不符：{ref}")
        context = run.get("review_context", {})
        if context.get("plan_id") != plan_id:
            continue
        captured = read(local(root, context["requirements_ref"])).get("parameter_space", {})
        if any(captured.get(k) != saved[k] for k in ("sha256", "configs", "joint_search", "rationale_sha256")):
            continue
        require(file_digest(local(root, output)) == run["output_sha256"][output], f"本次任务结果已改变：{output}")
        resolved = fingerprint(read(local(root, run["config_ref"])))
        solver = fingerprint(run["code_sha256"])
        for slot, state in _task_rows(local(root, output), axes, allowed):
            cfg = slot[0]
            require(saved["configs"][cfg] == resolved or run["input_sha256"].get(cfg) == file_hashes[cfg],
                    f"运行未使用这项任务的登记配置：{cfg}")
            if state != "pending":
                attempted.add(slot)
            if run["status"] == "completed" and state == "completed":
                completed.add(slot)
                code_versions.add(solver)
            elif state != "pending":
                failed.add(slot)
    require(len(code_versions) <= 1, "同一版本号包含不同的模拟代码，须按实际版本分别核对联合搜索")
    remaining = summary["development_tasks"] - len(completed)
    examples = []
    if remaining:
        slots = product(*(map(str, vals) for vals in axes.values()))
        examples = list(islice((slot for slot in slots if slot not in completed), 3))
    return dict(summary, status="incomplete" if remaining else "passed", attempted_tasks=len(attempted),
                completed_tasks=len(completed), tasks_with_failed_attempts=len(failed), failed_or_partial_tasks=len(failed - completed),
                remaining_tasks=remaining, remaining_examples=examples)
