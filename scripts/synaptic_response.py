"""Reconstruct linear exponential conductances from presynaptic events and actual contacts.

This narrow replay checks the summed state variable g, not postsynaptic current,
voltage, biological receptor identity or the validity of the source spike train.
No NumPy, simulator or user code is loaded.
"""
from __future__ import annotations

import math
from collections import defaultdict
from itertools import groupby
from operator import itemgetter

from check_records import csv_number, csv_records, event_tick as _tick, finite, local, require
from physical_units import convert, unit_scale


def _projection_map(spec, projections, configured):
    channels = spec["channels"]
    require(isinstance(channels, dict) and channels, "须列出电导通道")
    by_projection, decay_times = {}, {}
    for channel, rule in channels.items():
        require(isinstance(channel, str) and channel and channel == channel.strip() and isinstance(rule, dict)
                and rule.keys() == {"projections", "tau_path", "mode"}, "电导通道字段无效")
        names = rule["projections"]
        require(isinstance(names, list) and names and rule["mode"] in ("response", "no_input"),
                f"{channel} 须声明投射及响应或零输入对照")
        tau = configured(rule["tau_path"], "ms")
        require(finite(tau) and tau > 0, f"{channel} 衰减时间常数须为正数")
        decay_times[channel] = tau
        for name in names:
            require(name in projections and name not in by_projection, f"未知或重复的投射 {name}")
            by_projection[name] = channel
    require(by_projection.keys() == projections.keys(), "须逐项指定网络中每条投射的电导通道")
    return by_projection, decay_times


def input_events(project, network, cells, configured, dt, n):
    """Load actual events and contacts for replay and current balance."""
    spec = network["synapse_replay"]
    run = spec["run_id"]
    spec_edges = network["connections"]
    weight_unit = spec_edges["weight_unit"]
    require((unit_scale(weight_unit) or (None,))[0] == "conductance", "此复算须使用实际电导增量，不能以电压或电流代替")
    channels, tau = _projection_map(spec, spec_edges["projections"], configured)

    # Keep spike lists and the incoming graph. Only one target/channel trace
    # and its arrival times are needed while streaming the sample table.
    spikes = defaultdict(list)
    for row in csv_records(local(project, spec["spikes"]), {"run_id", "cell_id", "time_ms"}):
        src = row["cell_id"]
        require(row["run_id"] == run and src in cells, "突触前事件所属运行或来源不符")
        tick = _tick(csv_number(row["time_ms"]), dt, "突触前尖峰")
        require(tick <= n and (not spikes[src] or tick > spikes[src][-1]),
                f"{src} 的尖峰重复、逆序或超出记录长度")
        spikes[src].append(tick)
    incoming = defaultdict(list)
    required = {"source_id", "target_id", "projection", "weight", "delay"}
    for row in csv_records(local(project, spec_edges["path"]), required):
        src, dst = row["source_id"].strip(), row["target_id"].strip()
        require(src in cells and dst in cells, "连接表含未知细胞")
        weight = convert(csv_number(row["weight"]), weight_unit, "nS")
        delay = convert(csv_number(row["delay"]), spec_edges["delay_unit"], "ms")
        require(weight >= 0, "单指数电导增量不可为负，作用方向另由反转电位等决定")
        incoming[channels[row["projection"].strip()], dst].append((src, weight, _tick(delay, dt, "连接延迟")))
    return tau, spikes, incoming


def arrivals_for(incoming, spikes, key, n, phase):
    """Group positive jumps at their grid point and count contacts individually."""
    count = 0
    arrivals = defaultdict(float)
    for src, weight, latency in incoming[key]:
        for spike in spikes.get(src, ()):
            at = spike + latency
            if at > n or (at == n and phase == "before_arrivals"):
                break
            if weight:
                arrivals[at] += weight
                count += 1
    return arrivals, count


def check_synapses(project, network, cells, configured):
    """Compare successive samples, including silent targets and the initial condition."""
    spec = network["synapse_replay"]
    fields = {"run_id", "mode", "sample_phase", "dt_path", "duration_path",
              "spikes", "traces", "channels", "atol_nS"}
    require(isinstance(spec, dict) and spec.keys() == fields and spec["mode"] == "exponential_conductance",
            "只支持固定步长、零初始电导、加性单指数突触")
    run = spec["run_id"]
    require(isinstance(run, str) and run.strip() == run and run, "缺少本次运行编号")
    phase = spec["sample_phase"]
    require(phase in ("before_arrivals", "after_arrivals"), "须明确同一时刻先采样还是先送达")
    atol = spec["atol_nS"]
    require(finite(atol) and atol >= 0, "电导容差须为非负有限值，单位 nS")
    dt = configured(spec["dt_path"], "ms")
    stop = configured(spec["duration_path"], "ms")
    require(finite(dt) and dt > 0 and finite(stop) and stop > 0, "积分步长和时长须为正数")
    n = _tick(stop, dt, "仿真时长")
    require(n > 0, "仿真时长不足一步")
    tau, spikes, incoming = input_events(project, network, cells, configured, dt, n)

    observed = set()
    stats = {c: dict(samples=0, arrivals=0, max_error_nS=0.0, peak_nS=0.0,
                     mode=spec["channels"][c]["mode"]) for c in tau}
    traces = csv_records(local(project, spec["traces"]), {"run_id", "channel", "cell_id", "time_ms", "g_nS"})
    for key, rows in groupby(traces, itemgetter("channel", "cell_id")):
        channel, target = key
        require(channel in tau and target in cells and key not in observed, f"缺失或重复的电导记录组 {key}")
        observed.add(key)
        out = stats[channel]
        decay = math.exp(-dt / tau[channel])
        require(0 < decay < 1, f"{channel} 衰减超出数值分辨范围")
        arrivals, count = arrivals_for(incoming, spikes, key, n, phase)
        out["arrivals"] += count
        state = 0.0
        target_peak = 0.0
        for index, row in enumerate(rows):
            require(row["run_id"] == run and index <= n and _tick(csv_number(row["time_ms"]), dt, "电导时间") == index,
                    f"{key} 记录身份错误、漏采或重复采样，预期第 {index} 步")
            value = csv_number(row["g_nS"])
            change = arrivals.get(index, 0.0)
            expected = state + change if phase == "after_arrivals" else state
            error = abs(value - expected)
            require(finite(expected) and value >= 0 and error <= atol,
                    f"{channel} → {target}，{index*dt:g} ms 电导应为 {expected:g} nS，实为 {value:g} nS")
            require(expected != 0 or value == 0, f"{key} 零初态或无输入时出现非零电导")
            out["max_error_nS"] = max(out["max_error_nS"], error)
            target_peak = max(target_peak, value)
            out["samples"] += 1
            state = (state + change) * decay
        require(index == n, f"{key} 电导记录在终止前中断")
        require(not arrivals or target_peak > atol, f"{key} 实际响应未高于容差")
        out["peak_nS"] = max(out["peak_nS"], target_peak)
    require(len(observed) == len(cells) * len(tau), "须为所有通道和细胞保存电导，包括静默及未连接的细胞")
    for channel, out in stats.items():
        if out["mode"] == "response":
            require(out["arrivals"] and out["peak_nS"] > atol, f"{channel} 未观察到高于容差的突触响应")
        else:
            require(not out["arrivals"], f"{channel} 零输入对照收到非零增量")
    return dict(run_id=run, dt_ms=dt, duration_ms=stop, sample_phase=phase, spikes=sum(map(len, spikes.values())),
                atol_nS=atol, channels=stats)
