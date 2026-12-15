"""Compare fixed-step deterministic trajectories or cell-specific events."""
from __future__ import annotations

import csv
import math
from copy import deepcopy
from itertools import combinations
from pathlib import Path

from check_records import (checked_files, csv_number, csv_records, event_tick, finite, fingerprint,
                           local, pointer_tokens, read, require, same_structure, verify_run)


def _text(value):
    return isinstance(value, str) and value and value.strip() == value


def _positive(value, name):
    require(finite(value) and value > 0, f"{name} 须为有限正数")
    return value


def _on_grid(time, step):
    # Only tolerate floating-point representation error, never round to a nearby event.
    ticks = time / step
    require(finite(ticks) and 0 <= ticks < 2**52, "时间或步长超出可分辨范围")
    tick = round(ticks)
    require((time == 0 or tick > 0) and abs(ticks - tick) <= min(1e-6, 1e-12 * tick),
            f"{time} ms 不在 {step} ms 的时间网格上")
    return tick


def _parent(config, path):
    keys = pointer_tokens(path)
    for key in keys[:-1]:
        require(isinstance(config, dict) and key in config, f"未找到配置路径 {path}")
        config = config[key]
    require(isinstance(config, dict) and keys[-1] in config, f"未找到配置路径 {path}")
    return config, keys[-1]


def _topology(project, network):
    cells = network["cells"]
    path = local(project, cells["path"])
    ids = set()
    for row in csv_records(path, {"cell_id", "population"}):
        identity = row["cell_id"]
        require(_text(identity) and _text(row["population"]) and identity not in ids, "细胞编号或群体缺失、编号重复")
        ids.add(identity)
    require(ids, "细胞表为空")
    identity = dict(cells=fingerprint(path), coordinate_unit=cells.get("coordinate_unit", "um"))
    edges = network.get("connections")
    if edges is not None:
        path = local(project, edges["path"])
        for row in csv_records(path, {"source_id", "target_id", "projection", "weight", "delay"}):
            require(row["source_id"] in ids and row["target_id"] in ids and _text(row["projection"]), "连接端点或投射无效")
            csv_number(row["weight"])
            require(csv_number(row["delay"]) >= 0, "连接延迟为负")
        require(_text(edges["weight_unit"]) and _text(edges["delay_unit"]), "连接缺少单位")
        identity.update(connections=fingerprint(path), weight_unit=edges["weight_unit"], delay_unit=edges["delay_unit"])
    else:
        require(len(ids) == 1, "多细胞比较须提供完整连接表，无连接时保留表头")
    return ids, identity


def _validate_inputs(events, ids, duration, step):
    require(isinstance(events, list), "须提供实际送达的外源输入序列")
    previous = 0
    units = {}
    for event in events:
        require(isinstance(event, dict) and event.keys() == {"time_ms", "target", "channel", "kind", "value", "unit"},
                "外源输入须记录实际时刻、对象、通道、作用方式、数值和单位")
        time = event["time_ms"]
        require(finite(time) and previous <= time < duration, "实际输入时刻无效或未按送达顺序记录")
        _on_grid(time, step)
        previous = time
        key = event["target"], event["channel"], event["kind"]
        require(key[0] in ids and _text(key[1]) and key[2] in ("set", "impulse") and finite(event["value"])
                and _text(event["unit"]) and units.setdefault(key, event["unit"]) == event["unit"], "外源输入对象、值或单位无效")


def _number_map(values):
    return isinstance(values, dict) and values and all(_text(k) and finite(v) for k, v in values.items())


def _event_tick(t, dt):
    return event_tick(t, dt, "尖峰时刻")


def _spike_trains(trains, ids, duration, step, window):
    """Validate all events before choosing the half-open comparison window."""
    require(isinstance(trains, dict) and trains.keys() == ids, "须导出全部细胞的尖峰，静默细胞保留空列表")
    stop = _on_grid(duration, step)
    first, end = (_on_grid(t, step) for t in window)
    selected = {}
    for cell in sorted(ids):
        events = trains[cell]
        require(isinstance(events, list), f"{cell} 缺少尖峰列表")
        previous = -1
        selected[cell] = []
        for time in events:
            require(finite(time), f"{cell} 的尖峰时刻无效")
            # Some simulators record a small positive epsilon at threshold crossings.
            tick = _event_tick(time, step)
            require(previous < tick <= stop, f"{cell} 尖峰重复、乱序或越界")
            previous = tick
            if first <= tick < end:
                selected[cell].append(tick * step)
    return selected


def _check_shared_spikes(project, replay, selected_path, step):
    """One production run cannot supply different trains for timing and synaptic checks."""
    from collections import defaultdict
    raw = read(local(project, selected_path))
    observed = defaultdict(list)
    for row in csv_records(local(project, replay["spikes"]), {"run_id", "cell_id", "time_ms"}):
        require(row["run_id"] == replay["run_id"] and row["cell_id"] in raw["spikes_ms"],
                "突触和求解记录的来源细胞或运行不同")
        observed[row["cell_id"]].append(_event_tick(csv_number(row["time_ms"]), step))
    for cell, train in raw["spikes_ms"].items():
        require(observed[cell] == [_event_tick(t, step) for t in train], f"{cell} 求解与突触记录的尖峰不一致")


def _timing_difference(first, second):
    changes = [cid for cid, a in first.items() if len(a) != len(second[cid])]
    # A missing or extra spike can invalidate every subsequent ordinal match.
    # Never compute a latency bound on a selectively matched subset.
    n = sum(map(len, first.values()))
    shift = None
    if not changes and n:
        shift = max(abs(x - y) for cid in first for x, y in zip(first[cid], second[cid]))
    return dict(changed_cells=len(changes), examples=changes[:5],
                spikes_first=n, spikes_second=sum(map(len, second.values())), max_shift_ms=shift)


def _compare_spikes(paths, steps, traces, spec, chosen):
    pairs = {(i, j): _timing_difference(traces[i], traces[j])
             for i, j in combinations(range(len(steps)), 2)}
    timing = spec["criterion"] == "timing"
    results = []
    for i in range(len(steps)):
        comparisons = [value for (a, b), value in pairs.items() if a >= i]
        worst = None
        status, issues = "passed", []
        if not comparisons:
            status = "inconclusive"
            issues.append("采用的最细档缺少更细实算")
        elif any(pair["changed_cells"] for pair in comparisons):
            status = "failed"
            issues.append("有细胞的尖峰数改变，不能仅凭总数相同认定结果稳定")
        elif timing:
            if comparisons[0]["max_shift_ms"] is None:
                status = "inconclusive"
                issues.append("观察窗内没有尖峰，无法比较时序")
            else:
                worst = max(p["max_shift_ms"] for p in comparisons)
                if worst > spec["atol_ms"] and not math.isclose(worst, spec["atol_ms"], rel_tol=1e-12):
                    status = "failed"
                    issues.append(f"同一细胞对应尖峰最多偏移 {worst:g} ms，超过容差")
        results.append(dict(path=paths[i], dt_ms=steps[i], status=status, issues=issues,
                            worst_shift_ms=worst, finer_runs=len(steps)-1-i))
    return dict(status=results[chosen]["status"], issues=results[chosen]["issues"], runs=results,
                scope="per_cell_spike_" + spec["criterion"] + "_step_sensitivity",
                window_ms=spec["window_ms"], interval="[start, stop)", cells=len(traces[0]),
                criterion=spec["criterion"], atol_ms=spec.get("atol_ms"),
                pairwise=[dict(first_ms=steps[a], second_ms=steps[b], **delta) for (a, b), delta in pairs.items()])


def _record(project, path, raw, analytic):
    if "run_ref" not in raw:
        return None
    record = verify_run(project, raw["run_ref"])
    require(record["run_id"] == raw.get("run_id") and (analytic or record["stage"] == "simulation"),
            f"{path} 的运行编号或计算阶段不符")
    require(same_structure(read(local(project, record["config_ref"])), raw["config"]),
            f"{path} 配置与实际运行不同")
    require(raw["code_sha256"] == record["code_sha256"], f"{path} 求解程序与实际运行不同")
    exported = {local(project, p) for p in record["output_sha256"]}
    paths = [path] + [raw["network"][k]["path"] for k in ("cells", "connections") if k in raw["network"]]
    require(all(local(project, p) in exported for p in paths), f"{path} 轨迹或网络表未登记为该次运行的输出")
    return record


def _trace(project, path, spec, *, reference_step=None):
    raw = read(local(project, path))
    spiking = spec["mode"] == "deterministic_spikes"
    fields = ("mode", "window_ms") if spiking else ("mode", "target", "quantity", "unit", "sample_ms", "window_ms")
    for key in fields:
        require(same_structure(raw.get(key), spec[key]), f"{path} 与预定的 {key} 不符")
    require(raw["time_unit"] == "ms", f"{path} 时间必须以 ms 导出")
    duration = _positive(raw["duration_ms"], "duration_ms")
    config = raw["config"]
    parent, leaf = _parent(config, spec.get("duration_path", "/duration_ms"))
    require(same_structure(parent[leaf], duration), f"{path} 实际终止时间与配置不同")
    checked_files(project, raw["code_sha256"], "求解或参照代码")
    record = _record(project, path, raw, reference_step is not None)
    require(_text(raw["equations"]) and _number_map(raw["parameters"]), "须提供模型方程及实际参数")
    sample = spec.get("sample_ms")
    if reference_step is not None:
        require(raw["solver"] == "analytic" and "dt_ms" not in raw, "参照须单独提供解析解")
        step = sample
    else:
        step = _positive(raw["dt_ms"], "dt_ms")
        parent, leaf = _parent(config, spec["dt_path"])
        require(same_structure(parent.pop(leaf), step), f"{path} 实际积分步长与配置不同")
        require(_text(raw["solver"]) and raw["solver"] != "analytic", "缺少实际积分方法")

    ids, topology = _topology(project, raw["network"])
    initial = raw["initial_state"]
    require(isinstance(initial, dict) and initial.keys() == ids and all(map(_number_map, initial.values())),
            "须提供每个细胞的实际初始状态")
    _validate_inputs(raw["inputs"], ids, duration, reference_step if reference_step is not None else step)

    start, stop = spec["window_ms"]
    require(stop <= duration, f"{path} 未覆盖观察窗")
    if spiking:
        require(_text(raw.get("event_definition")), f"{path} 须明确事件定义及检测方式")
        selected = _spike_trains(raw["spikes_ms"], ids, duration, step, spec["window_ms"])
    else:
        target = spec["target"]
        require(target in ids and spec["quantity"] in initial[target], "初始状态未包含所查细胞和变量")
        # Check every native sample before selecting a common observation window.
        times, values = raw["time_ms"], raw["values"]
        require(isinstance(times, list) and isinstance(values, list) and len(times) == len(values) == _on_grid(duration, step) + 1,
                f"{path} 须从 0 到终点逐步输出时间与原始读数")
        require(all(finite(t) and _on_grid(t, step) == i for i, t in enumerate(times)),
                f"{path} 时间序列缺失、重复或偏移")
        require(all(map(finite, values)) and values[0] == initial[target][spec["quantity"]], f"{path} 读数无效或首值与初始状态不同")
        _on_grid(duration, sample)
        stride = _on_grid(sample, step)
        selected = values[_on_grid(start, sample) * stride:_on_grid(stop, sample) * stride + 1:stride]
    common = {key: raw[key] for key in ("config", "duration_ms", "equations", "parameters", "initial_state", "inputs")}
    common["network"] = topology
    if spiking:
        common["event_definition"] = raw["event_definition"]
    if reference_step is None:
        common.update(solver=raw["solver"], code_sha256=raw["code_sha256"],
                      run_context={k: record[k] for k in ("model_version", "environment")} if record else None)
    if "run_id" in raw:
        require(_text(raw["run_id"]), f"{path} 的运行编号无效")
    return step, common, selected, raw.get("run_id")


def _distance(a, b):
    require(len(a) == len(b) >= 2, "共同观察窗须覆盖至少两个采样点")
    distance = max(abs(x - y) for x, y in zip(a, b))
    require(finite(distance), "最大绝对差超出可表示的有限范围")
    return distance


def _compare(project, spec, config, network, units):
    require(isinstance(spec, dict) and spec.get("mode") in ("deterministic_trace", "deterministic_spikes"),
            "只支持固定步长确定性轨迹或尖峰，不据此评价随机或混沌网络")
    spiking = spec["mode"] == "deterministic_spikes"
    fields = {"mode", "dt_path", "window_ms", "runs"}
    optional = {"production_dt_ms", "duration_path", "input_channels"}
    if spiking:
        require(spec.get("criterion") in ("count", "timing"), "须预先选择逐细胞计数或时序")
        fields.add("criterion")
        if spec["criterion"] == "timing":
            fields.add("atol_ms")
            _positive(spec["atol_ms"], "atol_ms")
    else:
        fields.update(("sample_ms", "quantity", "target", "unit", "atol"))
        optional.add("reference")
        require(all(_text(spec[k]) for k in ("quantity", "target", "unit")), "须登记变量、对象及单位")
        sample = _positive(spec["sample_ms"], "sample_ms")
        tol = _positive(spec["atol"], "atol")
    require(fields <= spec.keys() <= fields | optional, "求解检查的字段缺失或不受支持")
    window = spec["window_ms"]
    require(isinstance(window, list) and len(window) == 2 and all(map(finite, window)) and 0 <= window[0] < window[1],
            "观察窗须以 ms 登记起止时刻")
    paths = spec["runs"]
    require(isinstance(paths, list) and len(paths) >= 3 and all(map(_text, paths)), "须从粗到细提供至少三档原始输出")
    duration_path = spec.get("duration_path", "/duration_ms")
    require(spec["dt_path"] != duration_path, "步长和终止时间须分别登记")
    if units is not None:
        require(units.get(spec["dt_path"]) == units.get(duration_path) == "ms", "配置的步长和终止时间须均为 ms")

    steps, traces, run_ids = [], [], []
    for path in paths:
        step, identity, values, run_id = _trace(project, path, spec)
        if steps:
            require(math.isclose(steps[-1], 2 * step, rel_tol=1e-12), "实际步长须逐档减半")
            for key in identity:
                require(same_structure(identity[key], baseline[key]), f"{path} 的 {key} 与粗步长运行不同")
        else:
            baseline = identity
        steps.append(step)
        traces.append(values)
        run_ids.append(run_id)
    if network is not None:
        require(same_structure(_topology(project, network)[1], baseline["network"]), "步长试验的细胞或连接与当前工程不同")
    if config is not None:
        current = deepcopy(config)
        parent, leaf = _parent(current, spec["dt_path"])
        production = _positive(parent.pop(leaf), "生产步长")
        require(same_structure(current, baseline["config"]), "步长试验与当前配置不同")
    else:
        production = spec.get("production_dt_ms", steps[0])
    require(finite(production) and production in steps and same_structure(production, spec.get("production_dt_ms", production)),
            "生产步长须与当前配置和实算之一一致")
    chosen_index = steps.index(production)
    ids = [run for run in run_ids if run is not None]
    require(len(ids) == len(set(ids)), "不同步长实算不能共用同一个运行编号")
    stimulus_match = None
    if "input_channels" in spec:
        require(isinstance(spec["input_channels"], dict) and network is not None and "stimulus" in network,
                "input_channels 须与刺激记录配套提供")
    if network is not None:
        for declared in (network, network.get("stimulus", {}), network.get("synapse_replay", {})):
            if "run_id" in declared:
                require(_text(declared["run_id"]) and declared["run_id"] == run_ids[chosen_index],
                        "采用步长对应的运行编号与当前网络或刺激记录不符")

        if "stimulus" in network:
            from stimulus_accuracy import match_solver_inputs
            require(config is not None and units is not None, "联合检验须提供配置与参数单位")
            stimulus_match = match_solver_inputs(config, units, network["stimulus"], baseline["initial_state"],
                                                 baseline["duration_ms"], baseline["inputs"], spec.get("input_channels"))

    selected = dict(production_dt_ms=production, production_run=paths[chosen_index], stimulus_match=stimulus_match,
                    verified_simulation_runs=len(steps) if baseline["run_context"] else 0,
                    production_run_id=run_ids[chosen_index], duration_ms=baseline["duration_ms"], solver=baseline["solver"])
    if spiking:
        if network is not None and "synapse_replay" in network:
            _check_shared_spikes(project, network["synapse_replay"], paths[chosen_index], production)
        return {**selected, **_compare_spikes(paths, steps, traces, spec, chosen_index)}

    reference = None
    if "reference" in spec:
        _, identity, reference, ref_id = _trace(project, spec["reference"], spec, reference_step=steps[0])
        require(ref_id is None or ref_id not in ids, "解析参照与数值试验的运行编号重复")
        for key in identity:
            require(same_structure(identity[key], baseline[key]), f"解析参照的 {key} 与实算不同")

    pairs = {(a, b): _distance(traces[a], traces[b]) for a, b in combinations(range(len(steps)), 2)}
    adjacent = [pairs[i, i+1] for i in range(len(steps)-1)]
    contracts = all(y < x or x == y == 0 for x, y in zip(adjacent, adjacent[1:]))
    trend = "unchanged" if not any(adjacent) else "decreasing" if contracts else "nondecreasing"
    errors = [_distance(v, reference) for v in traces] if reference is not None else [None] * len(steps)
    growing_error = reference is not None and any(y > x for x, y in zip(errors, errors[1:]))
    results = []
    for i in range(len(steps)):
        difference = max((d for (a, b), d in pairs.items() if a == i), default=None)
        worst = max((d for (a, b), d in pairs.items() if a >= i), default=None)
        issues = []
        if trend == "nondecreasing":
            issues.append("相邻档的最大差未随步长细化减小")
        if growing_error:
            issues.append("细化步长后与解析参照的最大误差增大")
        if worst is not None and worst > tol:
            issues.append("该档及更细步长的最大差超过容差")
        if reference is not None and max(errors[i:]) > tol:
            issues.append("该档或更细步长与解析参照的最大误差超过容差")
        status = "failed" if issues else "passed"
        if i == len(steps)-1 and reference is None:
            status = "inconclusive"
            issues.append("最细档缺少解析参照或更细实算")
        results.append(dict(path=paths[i], dt_ms=steps[i], status=status, issues=issues,
                            max_abs_to_finer=difference, max_abs_to_reference=errors[i]))
    chosen = results[chosen_index]
    return dict(status=chosen["status"], issues=chosen["issues"], **selected,
                scope="sampled_trace_vs_reference" if reference is not None else "sampled_trace_step_sensitivity",
                target=spec["target"], quantity=spec["quantity"], unit=spec["unit"], window_ms=window, sample_ms=sample,
                sample_count=len(traces[0]), atol=tol, reference=spec.get("reference"), runs=results, refinement=trend,
                pairwise=[dict(first_ms=steps[a], second_ms=steps[b], max_abs=value) for (a,b), value in pairs.items()],
                **({"max_abs": dict(coarse_medium=pairs[0,1], medium_fine=pairs[1,2], coarse_fine=pairs[0,2])}
                   if len(steps) == 3 else {}))


def check_solver_accuracy(project, spec, *, config=None, network=None, units=None):
    """Read raw JSON exports and report only the selected step's comparison."""
    try:
        return _compare(Path(project).resolve(), spec, config, network, units)
    except (ValueError, TypeError, KeyError, IndexError, OSError, ArithmeticError, AttributeError, csv.Error) as error:
        return dict(status="inconclusive", issues=[f"无法比较求解结果，{error}"], scope="unverified")
