"""Compare configured commands with receiver-side intervals and event logs.

The supported signals and their recording conventions are specified in
references/stimulus-accuracy.md. No model code is executed here.
"""
from __future__ import annotations

import math
from collections import defaultdict
from itertools import groupby
from operator import itemgetter
from typing import NamedTuple

from check_records import csv_number, csv_records, finite, local, require, same_readout


_SPEC = {"run_id", "start_path", "stop_path", "commands_path", "records"}
_COMMAND = {"source_id", "target_id", "kind", "at", "delay", "value", "enabled"}
_COLUMNS = {"run_id", "source_id", "target_id", "kind", "start", "stop", "time_unit", "value", "unit"}


class _Command(NamedTuple):
    onset: float
    end: float
    duration: float
    value: float
    enabled: bool


def _name(text):
    return isinstance(text, str) and bool(text) and text.strip() == text and text.isprintable()


def _span(start, stop):
    require(finite(stop - start) and stop > start and not same_readout(start, stop),
            f"时间区间为空、逆序或分辨率不足 [{start}, {stop}) ms")


def stimulus_protocol(config, units, spec, cells, pointer, convert):
    def quantity(path, unit):
        require(isinstance(path, str) and path in units, f"刺激参数缺少单位映射 {path}")
        value = pointer(config, path)
        require(finite(value), f"刺激参数须为有限标量 {path}")
        return convert(value, units[path], unit)

    left, right = quantity(spec["start_path"], "ms"), quantity(spec["stop_path"], "ms")
    _span(left, right)
    root = spec["commands_path"]
    commands = pointer(config, root)
    require(isinstance(commands, list) and commands, "缺少逐次刺激指令")
    sources, pairs = {}, defaultdict(list)
    for index, cmd in enumerate(commands):
        path = f"{root}/{index}"
        require(isinstance(cmd, dict) and cmd.get("kind") in ("step", "event"),
                f"只支持矩形电流 step 和瞬时电导增量 event，见 {path}")
        kind = cmd["kind"]
        fields = _COMMAND | {"duration"} if kind == "step" else _COMMAND
        require(cmd.keys() == fields and isinstance(cmd["enabled"], bool),
                f"指令字段不完整、含未核实项或 enabled 非布尔值，见 {path}")
        source, target = cmd["source_id"], cmd["target_id"]
        require(_name(source) and _name(target) and target in cells, f"来源或靶细胞无效，见 {path}")
        require(sources.setdefault(source, kind) == kind, f"同一来源混用不同信号 {source}")
        at, delay = quantity(path + "/at", "ms"), quantity(path + "/delay", "ms")
        onset = at + delay
        require(left <= at < right and delay >= 0 and onset < right,
                f"负延迟或指令及到达时刻超出观察窗，见 {path}")
        if delay:
            _span(at, onset)
        duration = 0.0
        if kind == "step":
            duration = quantity(path + "/duration", "ms")
            _span(onset, onset + duration)
            require(onset + duration <= right or same_readout(onset + duration, right),
                    f"电流在观察窗末端被截断，见 {path}")
        value = quantity(path + "/value", "pA" if kind == "step" else "nS")
        require((kind == "step" or value >= 0) and (value != 0 or not cmd["enabled"]),
                f"电导增量为负或已启用的刺激幅度为零，见 {path}")
        pairs[source, target].append(_Command(onset, onset + duration, duration, value, cmd["enabled"]))

    for pair, items in pairs.items():
        items.sort(key=lambda cmd: cmd.onset)
        previous = None
        for cmd in items:
            if previous:
                touching = same_readout(previous.end, cmd.onset)
                require((cmd.onset > previous.end and not touching)
                        or (touching and cmd.duration > 0 and not same_readout(previous.value, cmd.value)),
                        f"同源同靶刺激重叠或无法逐次区分 {pair}，到达于 {cmd.onset} ms")
            previous = cmd
    return (left, right), sources, pairs


def match_solver_inputs(config, units, spec, cells, duration_ms, inputs, channels=None):
    """Match receiver-verified commands to a solver's complete external input log.

    One set changes a current up to the next set, whereas each impulse adds
    a conductance. Distinct commands cannot be merged or counted twice.
    """
    from check_records import pointer
    from physical_units import convert

    window, sources, pairs = stimulus_protocol(config, units, spec, cells, pointer, convert)
    require(window[0] == 0 and same_readout(window[1], duration_ms),
            "联合检验须记录从 0 到仿真结束的全部外源输入")
    if channels is None:
        channels = {source: source for source in sources}
    require(isinstance(channels, dict) and channels.keys() == sources.keys() and all(map(_name, channels.values()))
            and len(set(channels.values())) == len(channels), "外源刺激来源与求解通道须逐一对应")
    expected, actual = defaultdict(list), defaultdict(list)
    for (source, target), commands in pairs.items():
        channel = channels[source]
        active = [cmd for cmd in commands if cmd.enabled]
        kind = "set" if sources[source] == "step" else "impulse"
        for i, cmd in enumerate(active):
            series = expected[target, channel, kind]
            series.append((cmd.onset, cmd.value))
            if kind == "set" and not same_readout(cmd.end, duration_ms):
                # A directly adjacent pulse sets the next level at this instant.
                if i + 1 == len(active) or not same_readout(cmd.end, active[i + 1].onset):
                    series.append((cmd.end, 0.0))
    for event in inputs:
        kind = event["kind"]
        value = convert(event["value"], event["unit"], "pA" if kind == "set" else "nS")
        actual[event["target"], event["channel"], kind].append((event["time_ms"], value))
    require(actual.keys() == expected.keys(), "求解输入与接收记录的靶细胞、通道或方式不符")
    for key, series in expected.items():
        require(len(actual[key]) == len(series), f"{key} 求解输入次数与接收记录不符")
        for i, ((time, value), (observed, amplitude)) in enumerate(zip(series, actual[key]), 1):
            require(same_readout(time, observed) and same_readout(value, amplitude),
                    f"{key} 第 {i} 次求解输入应为 {time:g} ms、{value:g}，实为 {observed:g} ms、{amplitude:g}")
    return {"channels": channels, "transitions": len(inputs)}


def _interval(row, previous, convert):
    start = convert(csv_number(row["start"]), row["time_unit"], "ms")
    stop = convert(csv_number(row["stop"]), row["time_unit"], "ms")
    _span(start, stop)
    # A gap repeated between many samples must not accumulate unnoticed.
    require(abs(start - previous) <= math.ulp(start) + math.ulp(previous),
            f"记录间断、重叠或乱序，{previous} ms 后接 {start} ms")
    return start, stop


def _charge(current, duration):
    charge = current * duration  # pA ms = fC
    require(finite(charge) and (current == 0 or charge != 0), "电荷超出数值表示范围")
    return charge


def _steps(rows, active, window, convert):
    """Yield one integrated charge per pulse. Read each raw interval only once."""
    left, right = window
    cursor = left

    def parts(end, expected):
        nonlocal cursor
        while True:
            row = next(rows, None)
            require(row and row["kind"] == "step", f"{cursor} ms 后缺少接收端电流记录")
            start, cursor = _interval(row, cursor, convert)
            current = convert(csv_number(row["value"]), row["unit"], "pA")
            require(same_readout(current, expected),
                    f"{start} ms 电流为 {current} pA，预期 {expected} pA")
            yield _charge(current, cursor - start)
            if same_readout(cursor, end):
                return
            require(cursor < end, f"电流区间跨过预期边界 {end} ms，实际至 {cursor} ms")

    for cmd in active:
        if not same_readout(cursor, cmd.onset):
            math.fsum(parts(cmd.onset, 0))
        onset = cursor
        actual = math.fsum(parts(cmd.end, cmd.value))
        expected = _charge(cmd.value, cmd.duration)
        # Subtracting two large timestamps can lose low bits of a short pulse.
        resolution = math.ulp(onset) + math.ulp(cursor)
        require(same_readout(cursor - onset, cmd.duration)
                or abs(cursor - onset - cmd.duration) <= resolution,
                f"{onset} ms 阶跃时长为 {cursor - onset} ms，预期 {cmd.duration} ms")
        require(same_readout(actual, expected) or abs(actual - expected) <= abs(cmd.value) * resolution,
                f"{onset} ms 阶跃电荷为 {actual} fC，预期 {expected} fC")
        yield actual
    if not same_readout(cursor, right):
        math.fsum(parts(right, 0))
    require(next(rows, None) is None, "观察窗结束后仍有电流记录")


def _events(rows, active, window, convert):
    """Each counter interval is followed by its actual individual arrivals."""
    left, right = window
    cursor = left
    previous = None
    for counter in rows:
        count = counter["value"]
        require(counter["kind"] == "count" and counter["unit"] == "count"
                and count.isascii() and count.isdecimal(), "缺少逐窗接收计数或存在多余事件")
        start, cursor = _interval(counter, cursor, convert)
        for _ in range(int(count)):
            cmd = next(active, None)
            require(cmd is not None, f"[{start}, {cursor}) ms 收到额外事件")
            row = next(rows, None)
            require(row and row["kind"] == "event" and row["stop"] == "",
                    f"{cmd.onset} ms 缺少实际事件或瞬时事件带有结束时刻")
            time = convert(csv_number(row["start"]), row["time_unit"], "ms")
            value = convert(csv_number(row["value"]), row["unit"], "nS")
            require(left <= time < right and start <= time < cursor and same_readout(time, cmd.onset)
                    and (previous is None or time > previous),
                    f"事件到达于 {time} ms，预期 {cmd.onset} ms，计数窗 [{start}, {cursor}) ms")
            require(same_readout(value, cmd.value),
                    f"{time} ms 电导增量为 {value} nS，预期 {cmd.value} nS")
            previous = time
            yield value
    require(same_readout(cursor, right), f"事件计数仅覆盖至 {cursor} ms，预期至 {right} ms")
    missing = next(active, None)
    if missing is not None:
        raise ValueError(f"漏发事件，预期到达于 {missing.onset} ms")


def check_stimulus(project, config, units, spec, cells, *, pointer, convert):
    """Return measurements only after checking every source, target and record."""
    require(isinstance(spec, dict) and spec.keys() == _SPEC and _name(spec["run_id"]),
            "stimulus 须给出 run_id、start_path、stop_path、commands_path 和 records")
    run = spec["run_id"]
    require(cells and config.get("run_id", run) == run, "缺少细胞或刺激所属运行与配置不一致")
    window, sources, pairs = stimulus_protocol(config, units, spec, cells, pointer, convert)
    path = local(project, spec["records"])

    def records():
        for index, row in enumerate(csv_records(path, _COLUMNS), 1):
            require(row.keys() == _COLUMNS and row["run_id"] == run,
                    f"{path.name} 第 {index} 条记录的运行标识或字段不符")
            yield row

    summary = {}
    for source, data in groupby(records(), itemgetter("source_id")):
        require(source in sources and source not in summary, f"未登记或未连续分组的来源 {source}")
        kind = sources[source]
        checked, measurements = set(), []
        controls = 0
        for target, rows in groupby(data, itemgetter("target_id")):
            require(target in cells and target not in checked, f"{source} 靶细胞未知或分组重复 {target}")
            checked.add(target)
            commands = pairs.get((source, target), ())
            controls += not any(cmd.enabled for cmd in commands)
            active = (cmd for cmd in commands if cmd.enabled)
            checker = _steps if kind == "step" else _events
            try:
                measurements.extend(checker(rows, active, window, convert))
            except (ValueError, ArithmeticError) as error:
                raise ValueError(f"{source} → {target}，{error}") from error
        if len(checked) != len(cells):
            missing = next(cell for cell in cells if cell not in checked)
            raise ValueError(f"缺少接收记录 {source} → {missing}，未刺激细胞也应记录")
        stats = dict(kind=kind, cells=len(checked), control_cells=controls, delivered=len(measurements))
        if kind == "step":
            stats.update(charge_fC=math.fsum(measurements), absolute_charge_fC=math.fsum(map(abs, measurements)))
        else:
            stats.update(event_sum_nS=math.fsum(measurements))
        summary[source] = stats
    require(summary.keys() == sources.keys(), f"缺少输入源记录 {sorted(sources.keys() - summary.keys())}")
    disabled = sum(not cmd.enabled for commands in pairs.values() for cmd in commands)
    return dict(run_id=run, window_ms=list(window), disabled_commands=disabled, sources=summary)
