"""Check a fixed-step single-compartment current balance in pA.

Each row is one voltage update. The ionic term must come from the channel
equations or their step currents, never from rearranging this same balance.
The injected current is signed inward and the membrane currents outward.
"""
from __future__ import annotations

from collections import defaultdict
from fractions import Fraction
from itertools import groupby
import math
from operator import itemgetter

from check_records import csv_number, csv_records, event_tick, finite, local, pointer, read, require, same_readout
from physical_units import convert, derived_value
from stimulus_accuracy import stimulus_protocol
from synaptic_response import arrivals_for, input_events


def _cells(spec, network, configured):
    groups = spec["cell_parameters"]
    require(isinstance(groups, dict) and groups.keys() == network["cells"]["populations"].keys(),
            "逐群声明初始电压与整细胞电容，或比电容与实际膜面积")
    parameters = {}
    for group, rule in groups.items():
        require(isinstance(rule, dict), f"{group} 缺少膜参数")
        initial = configured(rule["initial_path"], "mV")
        if rule.keys() == {"initial_path", "capacitance_path"}:
            cap = configured(rule["capacitance_path"], "pF")
        else:
            require(rule.keys() == {"initial_path", "specific_capacitance_path", "area_path"},
                    f"{group} 电容说明含有未支持项或重复计算")
            density = configured(rule["specific_capacitance_path"], "uF/cm^2")
            area = configured(rule["area_path"], "um^2")
            require(finite(density) and finite(area) and min(density, area) > 0, f"{group} 比电容或面积无效")
            cap = derived_value("product", [density, area], ["uF/cm^2", "um^2"], "pF", group)
        require(finite(initial) and finite(cap) and cap > 0, f"{group} 起始电压或电容无效")
        parameters[group] = dict(initial_mV=initial, capacitance_pF=cap)
    return parameters


def _injection(network, config, units, cells, dt, n):
    schedule = defaultdict(lambda: defaultdict(list))
    if "stimulus" not in network:
        return schedule
    window, sources, pairs = stimulus_protocol(config, units, network["stimulus"], cells, pointer, convert)
    require(set(sources.values()) == {"step"} and window[0] == 0 and same_readout(window[1], dt*n),
            "此电流平衡检查只支持全程记录的矩形电流输入")
    for (_, target), commands in pairs.items():
        for cmd in commands:
            if cmd.enabled:
                first = event_tick(cmd.onset, dt, "电流开始")
                last = event_tick(cmd.end, dt, "电流结束")
                require(first < last <= n, "电流在当前步长下不可分辨")
                schedule[target][first].append(Fraction(str(cmd.value)))
                schedule[target][last].append(-Fraction(str(cmd.value)))
    return schedule


def _membrane_trace(project, solver, dt, stop):
    if not solver or "production_dt_ms" not in solver:
        return None, None
    require(same_readout(dt, solver["production_dt_ms"]) and same_readout(stop, solver["duration_ms"]),
            "膜电流与求解试验的时间轴不同")
    if solver.get("quantity") != "Vm":
        return None, None
    raw = read(local(project, solver["production_run"]))
    return solver["target"], convert(raw["values"], solver["unit"], "mV")


def check_balance(project, config, units, network, cells, configured, summary):
    spec = network["membrane_balance"]
    fields = {"mode", "run_id", "dt_path", "duration_path", "records", "cell_parameters",
              "voltage_phase", "reversals", "atol_pA"}
    require(isinstance(spec, dict) and fields <= spec.keys() <= fields | {"threshold_path"}
            and spec["mode"] == "single_compartment", "仅支持固定步长、单室、固定电容的离散电流平衡")
    run, phase, atol = spec["run_id"], spec["voltage_phase"], spec["atol_pA"]
    require(isinstance(run, str) and run and run == run.strip() and phase in ("start", "end"),
            "须说明运行编号和突触电流采用步首或步末电压")
    require(finite(atol) and atol >= 0, "须以 pA 指定非负的电流残差容差")
    dt, stop = configured(spec["dt_path"], "ms"), configured(spec["duration_path"], "ms")
    require(finite(dt) and dt > 0 and finite(stop) and stop >= dt, "步长或时长无效")
    n = event_tick(stop, dt, "总时长")
    parameters = _cells(spec, network, configured)
    if "stimulus" in network:
        require("stimulus" in summary, "须先通过电极接收记录检查")
    schedule = _injection(network, config, units, cells, dt, n)
    tau, spikes, incoming = {}, {}, {}
    threshold = None
    if "synapse_replay" in network:
        replay = summary.get("synapse_replay")
        require(replay and same_readout(dt, replay["dt_ms"]) and same_readout(stop, replay["duration_ms"]),
                "须先在相同步长和时长下核对实际突触电导")
        tau, spikes, incoming = input_events(project, network, cells, configured, dt, n)
        if "threshold_path" in spec:
            threshold = configured(spec["threshold_path"], "mV")
            require(finite(threshold), "须指定上穿阈值")
    else:
        require("connections" not in network and "threshold_path" not in spec,
                "含连接或需逐尖峰核对时须提供单指数电导与突触前事件")
    require(isinstance(spec["reversals"], dict) and spec["reversals"].keys() == tau.keys(),
            "反转电位需逐一对应重建的电导通道")
    reversal = {name: configured(path, "mV") for name, path in spec["reversals"].items()}
    require(all(map(finite, reversal.values())), "反转电位须为标量")
    decay = {k: math.exp(-dt/value) for k, value in tau.items()}
    vm_id, vm = _membrane_trace(project, summary.get("solver_accuracy"), dt, stop)
    columns = {"run_id", "cell_id", "time_ms", "before_mV", "after_mV", "ionic_pA", "injected_pA"}
    raw = csv_records(local(project, spec["records"]), columns)
    checked = set()
    peak, crossings = 0.0, 0
    for cid, rows in groupby(raw, itemgetter("cell_id")):
        require(cid in cells and cid not in checked, f"电流表中细胞未知或分组重复 {cid}")
        checked.add(cid)
        cell = parameters[cells[cid]]
        previous = cell["initial_mV"]
        conductance = dict.fromkeys(tau, 0.0)
        arrivals = {k: arrivals_for(incoming, spikes, (k, cid), n, "before_arrivals")[0] for k in tau}
        events = []
        current = Fraction(0)
        amperage = 0.0
        for i, row in enumerate(rows):
            require(row.keys() == columns and row["run_id"] == run and i < n and
                    event_tick(csv_number(row["time_ms"]), dt, "步首时刻") == i,
                    f"{cid} 第 {i} 步时间、来源或字段有误")
            before, after = csv_number(row["before_mV"]), csv_number(row["after_mV"])
            injected, ionic = csv_number(row["injected_pA"]), csv_number(row["ionic_pA"])
            require(same_readout(previous, before), f"{cid} 第 {i} 步电压与初值或前一时刻不连续")
            if vm_id == cid:
                require(same_readout(before, vm[i]) and same_readout(after, vm[i+1]),
                        f"{cid} 第 {i} 步电压与求解器的电压轨迹不一致")
            if threshold is not None and before < threshold <= after:
                events.append(i+1)
            if i in schedule[cid]:
                current += sum(schedule[cid][i])
                amperage = float(current)
            require(same_readout(injected, amperage), f"{cid} 第 {i} 步实际注入电流与输入不同")
            voltage = before if phase == "start" else after
            synaptic = 0.0
            for k in tau:
                g = conductance[k] + arrivals[k].get(i, 0.0)
                synaptic += g * (voltage - reversal[k])  # nS mV = pA
                conductance[k] = g * decay[k]
            residual = cell["capacitance_pF"] * (after - before) / dt + ionic + synaptic - injected
            require(finite(residual) and abs(residual) <= atol,
                    f"{cid} 在 {i*dt:g} ms 电流平衡残差 {residual:g} pA，容差 {atol:g} pA")
            peak = max(peak, abs(residual))
            previous = after
        require(i+1 == n, f"{cid} 电流记录在终止前中断")
        if threshold is not None:
            require(events == spikes.get(cid, []), f"{cid} 电压上穿时刻与突触前事件不一致")
            crossings += len(events)
    require(checked == cells.keys(), "缺少部分细胞的膜电流记录")
    return dict(run_id=run, dt_ms=dt, duration_ms=stop, voltage_phase=phase, cell_parameters=parameters,
                cell_steps=n*len(checked), max_abs_pA=peak, atol_pA=atol, reversal_mV=reversal,
                threshold_mV=threshold, crossings=crossings if threshold is not None else None,
                solver_vm_cell=vm_id)
