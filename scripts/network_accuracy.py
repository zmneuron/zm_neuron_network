"""Compare the realized cell and contact tables with the declared circuit.

Count distinct presynaptic partners separately from contacts.  Do not turn
a Bernoulli probability into a required edge count for one realization.
"""
from __future__ import annotations

import math
from collections import Counter, defaultdict

from check_records import csv_number, csv_records, finite, local, require
from physical_units import convert, unit_scale


def _keys(spec, allowed, what):
    require(isinstance(spec, dict), f"{what} must be an object")
    extra = set(spec) - set(allowed)
    require(not extra, f"Unsupported {what} field(s): {sorted(extra)}")


def _label(value):
    return isinstance(value, str) and bool(value) and value == value.strip()


def _rows(path, required):
    for row in csv_records(path, required):
        yield {k: v.strip() for k, v in row.items()}


def _count(value, key):
    require(finite(value) and value >= 0 and int(value) == value, f"Invalid count: {key}")
    return int(value)


def _unit(unit, kind):
    definition = unit_scale(unit)
    require(definition and definition[0] == kind, f"Expected {kind} unit, got {unit!r}")


def _bounds(pair, label):
    require(isinstance(pair, list) and len(pair) == 2 and all(map(finite, pair))
            and pair[0] <= pair[1], f"Invalid {label} bounds: {pair}")
    return pair


def _in_range(value, low, high):
    # Permit rounding from physically equivalent unit prefixes at either endpoint.
    return (low <= value or math.isclose(value, low, rel_tol=1e-12)) and (
           value <= high or math.isclose(value, high, rel_tol=1e-12))


def load_cells(project, spec, configured, summary, issue):
    """Retain the roster even when there are no edges or no spikes."""
    _keys(spec, {"path", "populations", "coordinate_bounds", "coordinate_unit",
                 "total_count_path", "runtime_parameters"}, "cells")
    paths = spec["populations"]
    require(isinstance(paths, dict) and paths and all(map(_label, paths)),
            "Declare expected populations and their count config paths")
    counts = {k: _count(configured(path, "count"), k) for k, path in paths.items()}
    if "total_count_path" in spec:
        total = _count(configured(spec["total_count_path"], "count"), "total")
        require(total == sum(counts.values()), "Sum of population sizes differs from total count")
    coords = spec.get("coordinate_bounds", {})
    require(isinstance(coords, dict) and (not coords or set(coords) == {"x", "y", "z"}),
            "Spatial checks require x, y and z bounds")
    unit = spec.get("coordinate_unit", "um")
    if coords:
        _unit(unit, "length")
    bounds = {axis: _bounds(configured(path, unit), axis) for axis, path in coords.items()}
    cells, points, observed = {}, {}, Counter()
    for row in _rows(local(project, spec["path"]), {"cell_id", "population"} | set(coords)):
        cid, name = row["cell_id"], row["population"]
        if not cid or cid in cells:
            issue("cells", f"Missing or duplicate cell_id: {cid}")
            continue
        cells[cid] = name
        observed[name] += 1
        if coords:
            xyz = tuple(csv_number(row[a]) for a in "xyz")
            for axis, val in zip("xyz", xyz):
                if not _in_range(val, *bounds[axis]):
                    issue("coordinates", f"{cid} {axis}={val} outside {bounds[axis]}")
            points[cid] = xyz
    if not cells:
        issue("cells", "No cells exported")
    if observed != Counter(counts):
        issue("population_counts", f"Expected {counts}, actual {dict(observed)}")
    summary.update(populations={k: observed[k] for k in sorted(counts.keys() | observed.keys())},
                   coordinates_checked=bool(coords), connections_checked=False)
    return cells, points


def _quantity(rule, label, name, unit, configured):
    exact, interval = name + "_path", name + "_bounds_path"
    require((exact in rule) != (interval in rule), f"Specify exactly one value or bounds path: {label} {name}")
    if interval in rule:
        return _bounds(configured(rule[interval], unit), f"{label} {name}")
    value = configured(rule[exact], unit)
    require(finite(value), f"Expected finite {name} for {label}")
    return [value, value]


def _distance_rule(spec, unit, configured):
    _keys(spec, {"velocity_path", "offset_path", "rounding", "dt_path"}, "distance_delay")
    velocity = configured(spec["velocity_path"], "m/s")
    offset = configured(spec["offset_path"], unit)
    mode = spec["rounding"]
    require(finite(velocity) and velocity > 0 and finite(offset) and offset >= 0,
            "Expected a positive propagation speed and non-negative latency")
    require(mode in ("continuous", "ceil", "nearest_half_up"), "Unknown distance/delay rounding rule")
    step = None
    if mode == "continuous":
        require("dt_path" not in spec, "Continuous propagation has no time grid")
    else:
        step = configured(spec["dt_path"], unit)
        require(finite(step) and step > 0, "Delay time grid must be positive")
    return velocity, offset, mode, step


def _latency(distance_m, rule, unit):
    speed, offset, mode, step = rule
    delay = offset + convert(distance_m / speed, "s", unit)
    require(finite(delay), "Non-finite distance-dependent delay")
    if mode == "continuous":
        return delay
    ticks = delay / step
    require(finite(ticks) and ticks < 2**52, "Unresolvable delay on time grid")
    # Avoid a spurious extra step on an exact boundary after changing units.
    half_ticks = round(2 * ticks) / 2
    if abs(ticks - half_ticks) <= min(1e-9, 8 * math.ulp(ticks)):
        ticks = half_ticks
    return step * (math.ceil(ticks) if mode == "ceil" else math.floor(ticks + 0.5))


_DEGREES = ("in_degree", "out_degree", "in_contacts", "out_contacts")
_ALLOWED = {"source", "target", "count_path", "pairs_path", "probability_path",
            "weight_path", "weight_bounds_path", "delay_path", "delay_bounds_path",
            "receptor_path", "target_compartment_path", "distance_delay",
            *(name + "_path" for name in _DEGREES)}


def _projection(label, rule, spec, populations, configured, lookup, points):
    _keys(rule, _ALLOWED, f"projection {label}")
    require(_label(label) and rule["source"] in populations and rule["target"] in populations,
            f"Unknown projection population or label: {label}")
    weight = _quantity(rule, label, "weight", spec["weight_unit"], configured)
    delay = _quantity(rule, label, "delay", spec["delay_unit"], configured)
    require(delay[0] >= 0, f"Negative configured delay: {label}")
    distance = None
    if "distance_delay" in rule:
        require(points, f"{label} requires a declared three-dimensional position for each soma")
        distance = _distance_rule(rule["distance_delay"], spec["delay_unit"], configured)
    fields = {}
    for field in ("receptor", "target_compartment"):
        if field + "_path" in rule:
            value = lookup(rule[field + "_path"])
            require(_label(value), f"Expected a nonempty {field} label for {label}")
            fields[field] = value
    expected = {}
    for name in (*_DEGREES, "count", "pairs"):
        if name + "_path" in rule:
            expected[name] = _count(configured(rule[name + "_path"], "count"), f"{label} {name}")
    if "probability_path" in rule:
        prob = configured(rule["probability_path"], "1")
        require(finite(prob) and 0 <= prob <= 1, f"Invalid probability: {label}")
        expected["p"] = prob
    return weight, delay, fields, distance, expected


def _degrees(values, ids, expected, issue, label, name):
    """Include every declared source/target cell, even when absent from the edge file."""
    histogram = Counter(values[cid] for cid in ids)
    if expected is not None:
        wrong = [cid for cid in ids if values[cid] != expected]
        if wrong:
            examples = ", ".join(f"{cid}={values[cid]}" for cid in sorted(wrong)[:5])
            issue("projection_degree", f"{label} {name}: {len(wrong)} cells differ from {expected} ({examples})")
    return {"n": len(ids), "zero": histogram[0],
            "minimum": min(histogram, default=None), "maximum": max(histogram, default=None),
            "mean": sum(values.values()) / len(ids) if ids else None}


def check_connections(project, network, cells, points, configured, lookup, summary, manual, issue):
    spec = network["connections"]
    _keys(spec, {"path", "projections", "allow_self", "allow_multiple", "weight_unit", "delay_unit"},
          "connections")
    projections = spec["projections"]
    require(isinstance(projections, dict) and projections, "Declare source and target populations")
    for key in ("allow_self", "allow_multiple"):
        require(type(spec.get(key)) is bool, f"Explicit boolean required: {key}")
    _unit(spec["delay_unit"], "time")
    require(unit_scale(spec["weight_unit"]) is not None, "Unknown synapse weight unit")
    spatial_unit = network["cells"].get("coordinate_unit", "um")
    rules = {label: _projection(label, rule, spec, network["cells"]["populations"],
                                configured, lookup, points) for label, rule in projections.items()}
    populations = defaultdict(list)
    for cid, group in cells.items():
        populations[group].append(cid)

    # At most one entry per distinct ordered pair (or per projection and pair for multapses).
    seen = set()
    counts = {label: {name: Counter() for name in _DEGREES} for label in projections}
    totals = Counter(dict.fromkeys(projections, 0))
    required = {"source_id", "target_id", "projection", "weight", "delay"}
    for row in _rows(local(project, spec["path"]), required):
        source, target, label = row["source_id"], row["target_id"], row["projection"]
        totals[label] += 1
        if source not in cells or target not in cells or label not in projections:
            issue("connections", f"Unknown cell or projection: {source}->{target} {label}")
            continue
        rule = projections[label]
        if (cells[source], cells[target]) != (rule["source"], rule["target"]):
            issue("direction", f"Wrong source/target populations: {source}->{target} {label}")
        if source == target and not spec["allow_self"]:
            issue("self_connection", f"Self connection: {source}")
        pair = (label, source, target) if spec["allow_multiple"] else (source, target)
        degree = counts[label]
        degree["in_contacts"][target] += 1
        degree["out_contacts"][source] += 1
        if pair not in seen:
            seen.add(pair)
            degree["in_degree"][target] += 1
            degree["out_degree"][source] += 1
        elif not spec["allow_multiple"]:
            issue("multiple_contacts", f"Repeated directed pair: {pair}")
        weight, delay, expected_fields, distance_rule, _ = rules[label]
        for field, expected in expected_fields.items():
            if row.get(field) != expected:
                issue(field, f"{label} {source}->{target}: {row.get(field)!r} differs from {expected!r}")
        for name, bounds in (("weight", weight), ("delay", delay)):
            actual = csv_number(row[name])
            if bounds[0] == bounds[1]:
                valid = math.isclose(actual, bounds[0], rel_tol=1e-9)
            else:
                valid = _in_range(actual, *bounds)
            if not valid or name == "delay" and actual < 0:
                issue(name, f"{source}->{target} {label}: {actual} outside {bounds}")
        if distance_rule is not None:
            length = convert(math.dist(points[source], points[target]), spatial_unit, "m")
            prediction = _latency(length, distance_rule, spec["delay_unit"])
            measured = csv_number(row["delay"])
            if not math.isclose(measured, prediction, rel_tol=1e-9):
                issue("distance_delay", f"{label} {source}->{target}: expected {prediction}, got {measured}")

    stats = {}
    for label, rule in projections.items():
        expected = rules[label][-1]
        source_ids, target_ids = populations[rule["source"]], populations[rule["target"]]
        possible = len(source_ids) * len(target_ids)
        if rule["source"] == rule["target"] and not spec["allow_self"]:
            possible -= len(source_ids)
        contacts = totals[label]
        pairs = sum(counts[label]["in_degree"].values())
        for key, actual in (("count", contacts), ("pairs", pairs)):
            if key in expected and actual != expected[key]:
                issue("projection_counts", f"{label} {key}: expected {expected[key]}, observed {actual}")
        prob = expected.get("p")
        entry = {"contacts": contacts, "distinct_pairs": pairs, "eligible_pairs": possible,
                 "fraction_connected": pairs / possible if possible else None}
        if prob is not None:
            entry["declared_pair_probability"] = prob
            if (prob == 0 and pairs != 0) or (prob == 1 and pairs != possible):
                issue("projection_probability", f"{label} p={prob}, observed {pairs} of {possible} pairs")
        if not contacts and "count" not in expected and expected.get("pairs") != 0 and prob != 0:
            manual.append(dict(projection=label, reason="该通路没有导出连接。请核对零连接是否符合设计和实际抽样。"))
        for key, values in counts[label].items():
            ids = target_ids if key.startswith("in_") else source_ids
            entry[key] = _degrees(values, ids, expected.get(key), issue, label, key)
            if not ids and expected.get(key, 0) > 0:
                issue("projection_degree", f"{label}: {key} requested for an empty population")
        stats[label] = entry
    summary.update(connections_checked=True, contacts_by_projection=dict(totals),
                   projections=stats)
