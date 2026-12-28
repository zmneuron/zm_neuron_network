#!/usr/bin/env python3
"""Read-only completeness checks; no model execution or scientific validation."""

import argparse
import sys
import csv
import hashlib
import json
import math
import re
from collections import Counter
from graphlib import CycleError, TopologicalSorter
from pathlib import Path

if __name__ == "__main__" and getattr(sys.flags, "safe_path", False):
    sys.path.insert(0, str(Path(__file__).resolve().parent))

from check_records import fingerprint, local, module_output_rules, read, verify_check
from physical_units import convert as convert_unit, unit_scale


FIELDS = {
    "item_id", "requirement", "handling", "decision", "module_ids",
    "spec_ref", "check_refs", "status", "reason",
}
CONTRACT = (
    "function_object", "inputs", "equations_implementation", "parameters",
    "states_initialization", "outputs_connections", "timing",
)
HANDLING = {"explicit", "simplified", "fixed", "external", "not_applicable"}
STATUS = {"planned", "documented", "implemented", "checked", "not_applicable"}
PHASES = ("plan", "implemented", "delivery")


def present(value):
    return isinstance(value, str) and bool(value.strip())


def _module_contract_errors_v2(registry, modules):
    """Validate the historical strict module contract.

    Version 2 keeps its field meanings and execution graph behaviour while
    rejecting newly identified interface ambiguities.
    """
    if registry.get("contract_schema_version") != 2:
        return []
    errors = []
    policy = registry.get("interface_policy")
    if not isinstance(policy, dict):
        return ["contract_schema_version 2 requires interface_policy"]
    for key in ("unit_required", "single_state_owner", "acyclic_dependencies",
                "explicit_update_order", "linked_ports_require_matching_units"):
        if policy.get(key) is not True:
            errors.append(f"interface_policy.{key} must be true")
    by_id = {}
    for module in modules:
        mid = module.get("module_id") if isinstance(module, dict) else None
        if not present(mid):
            errors.append("strict module contract requires a nonempty module_id")
            continue
        if mid in by_id:
            errors.append(f"strict module contract duplicates module_id: {mid}")
        by_id[mid] = module
    input_ports, output_ports = {}, {}
    state_ids = set()
    for mid, module in by_id.items():
        for key in ("kind", "function_object", "parameters", "states_initialization", "outputs_connections"):
            if not present(module.get(key)):
                errors.append(f"module {mid}: strict contract missing {key}")
        equations = module.get("equations_implementation")
        if not isinstance(equations, dict) or any(not present(equations.get(key))
                for key in ("representation", "equation_ref", "implementation_ref", "discretization")):
            errors.append(f"module {mid}: equations_implementation requires representation, equation_ref, implementation_ref and discretization")
        timing = module.get("timing")
        if (not isinstance(timing, dict) or not present(timing.get("clock"))
                or not present(timing.get("update_rule")) or not isinstance(timing.get("event_order"), list)
                or not timing.get("event_order") or not present(timing.get("boundary"))
                or not present(timing.get("sampling"))):
            errors.append(f"module {mid}: timing requires clock, update_rule, event_order, boundary and sampling")
        for key in ("depends_on", "parameter_ids", "step_ids", "input_ports", "output_ports",
                    "state_variables", "update_order", "invariants", "failure_modes"):
            if not isinstance(module.get(key), list):
                errors.append(f"module {mid}: strict contract {key} must be a list")
        deps = module.get("depends_on", [])
        if isinstance(deps, list):
            if len(deps) != len(set(deps)):
                errors.append(f"module {mid}: duplicate depends_on entry")
            for dep in deps:
                if not isinstance(dep, str) or dep not in by_id or dep == mid:
                    errors.append(f"module {mid}: invalid dependency {dep!r}")
        for kind, key, target in (("input", "input_ports", input_ports), ("output", "output_ports", output_ports)):
            ports = module.get(key, [])
            if not isinstance(ports, list):
                continue
            seen = set()
            for port in ports:
                if not isinstance(port, dict):
                    errors.append(f"module {mid}: {kind} port must be an object")
                    continue
                name = port.get("name")
                if not isinstance(name, str) or not name.strip() or name in seen:
                    errors.append(f"module {mid}: invalid or duplicate {kind} port name")
                    continue
                seen.add(name)
                unit = port.get("unit")
                if not isinstance(unit, str) or not unit.strip() or unit.strip().lower() in {"unknown", "todo", "tbd"}:
                    errors.append(f"module {mid}.{name}: port unit is required")
                endpoint = port.get("source" if kind == "input" else "destination")
                if not isinstance(endpoint, str) or not endpoint.strip():
                    errors.append(f"module {mid}.{name}: {kind} endpoint is required")
                elif not endpoint.startswith(("module:", "config:", "experiment:", "solver:",
                                              "external:", "recording:", "analysis:")):
                    errors.append(f"module {mid}.{name}: endpoint must use a declared namespace")
                elif endpoint.startswith("module:") and not re.fullmatch(r"module:([^./]+(?:[./][^./]+)*)\.([^./]+)", endpoint):
                    errors.append(f"module {mid}.{name}: malformed module endpoint")
                if not isinstance(port.get("shape"), str) or not port["shape"].strip():
                    errors.append(f"module {mid}.{name}: port shape is required")
                if kind == "input" and not isinstance(port.get("required"), bool):
                    errors.append(f"module {mid}.{name}: input required must be boolean")
                if kind == "output" and (not isinstance(port.get("role"), str) or not port["role"].strip()):
                    errors.append(f"module {mid}.{name}: output role is required")
                target[(mid, name)] = port
        states = module.get("state_variables", [])
        if isinstance(states, list):
            seen_local = set()
            for state in states:
                if not isinstance(state, dict):
                    errors.append(f"module {mid}: state variable must be an object")
                    continue
                sid = state.get("state_id")
                if not isinstance(sid, str) or not sid.strip() or sid in seen_local or sid in state_ids:
                    errors.append(f"module {mid}: state_id must be globally unique")
                else:
                    seen_local.add(sid)
                    state_ids.add(sid)
                for key in ("unit", "initialization", "update", "reset"):
                    if not present(state.get(key)):
                        errors.append(f"module {mid}/{sid}: state variable missing {key}")
                if not isinstance(state.get("record"), bool):
                    errors.append(f"module {mid}/{sid}: state variable record must be boolean")
        order = module.get("update_order", [])
        if isinstance(order, list):
            if not order or any(not isinstance(item, str) or not item.strip() for item in order):
                errors.append(f"module {mid}: update_order must contain nonempty steps")
            state_names = {s.get("state_id") for s in module.get("state_variables", []) if isinstance(s, dict)}
            if state_names and not state_names.issubset(set(order)):
                errors.append(f"module {mid}: update_order must include every state_id")
        for key, fields in (("invariants", ("id", "expression")), ("failure_modes", ("id", "trigger", "response"))):
            values = module.get(key, [])
            if isinstance(values, list):
                seen = set()
                for item in values:
                    if not isinstance(item, dict) or any(not present(item.get(field)) for field in fields):
                        errors.append(f"module {mid}: each {key[:-1]} needs {', '.join(fields)}")
                        continue
                    if item["id"] in seen:
                        errors.append(f"module {mid}: duplicate {key[:-1]} id {item['id']}")
                    seen.add(item["id"])
                if not values:
                    errors.append(f"module {mid}: strict contract requires {key}")
    def endpoint(value):
        match = re.fullmatch(r"module:([^./]+(?:[./][^./]+)*)\.([^./]+)", value or "")
        return (match.group(1), match.group(2)) if match else None
    for mid, module in by_id.items():
        for port in module.get("input_ports", []):
            if not isinstance(port, dict):
                continue
            ref = endpoint(port.get("source"))
            if not ref:
                continue
            source_mid, source_port = ref
            if (source_mid, source_port) not in output_ports:
                errors.append(f"module {mid}.{port.get('name')}: source port does not exist")
                continue
            if source_mid not in module.get("depends_on", []):
                errors.append(f"module {mid}: port source {source_mid} missing from depends_on")
            source_unit = output_ports[(source_mid, source_port)].get("unit")
            if source_unit != port.get("unit") and not present(port.get("conversion")):
                errors.append(f"module {mid}.{port.get('name')}: linked units differ without conversion")
            if source_unit != port.get("unit"):
                errors.extend(_v3_unit_mapping_errors(
                    output_ports[(source_mid, source_port)], port,
                    {"unit_mapping": port.get("conversion")}, port,
                    f"module {mid}.{port.get('name')}"))
            if output_ports[(source_mid, source_port)].get("destination") != f"module:{mid}.{port.get('name')}":
                errors.append(f"module {mid}.{port.get('name')}: source and destination declarations disagree")
            if output_ports[(source_mid, source_port)].get("shape") != port.get("shape") and not present(port.get("shape_conversion")):
                errors.append(f"module {mid}.{port.get('name')}: linked shapes differ without shape_conversion")
        for port in module.get("output_ports", []):
            if not isinstance(port, dict):
                continue
            ref = endpoint(port.get("destination"))
            if not ref:
                continue
            target_mid, target_port = ref
            target = input_ports.get((target_mid, target_port))
            if target is None:
                errors.append(f"module {mid}.{port.get('name')}: destination port does not exist")
                continue
            if mid not in by_id[target_mid].get("depends_on", []):
                errors.append(f"module {target_mid}: port source {mid} missing from depends_on")
            if port.get("unit") != target.get("unit") and not present(target.get("conversion")):
                errors.append(f"module {mid}.{port.get('name')}: linked units differ without conversion")
            if port.get("unit") != target.get("unit"):
                errors.extend(_v3_unit_mapping_errors(
                    port, target,
                    {"unit_mapping": target.get("conversion")}, target,
                    f"module {mid}.{port.get('name')}"))
            if target.get("source") != f"module:{mid}.{port.get('name')}":
                errors.append(f"module {mid}.{port.get('name')}: source and destination declarations disagree")
            if port.get("shape") != target.get("shape") and not present(target.get("shape_conversion")):
                errors.append(f"module {mid}.{port.get('name')}: linked shapes differ without shape_conversion")
    # A v2 registry may explicitly document a previous-stage or solver-group
    # read.  Such a physical feedback edge is not a same-stage dependency.
    execution_graph = {mid: set(module.get("depends_on", [])) for mid, module in by_id.items()}
    for mid, module in by_id.items():
        for port in module.get("input_ports", []):
            ref = endpoint(port.get("source")) if isinstance(port, dict) else None
            semantics = port.get("read_semantics", port.get("semantics")) if isinstance(port, dict) else None
            if ref and semantics in {"state_snapshot", "delayed", "solver_group"}:
                execution_graph[mid].discard(ref[0])
    try:
        tuple(TopologicalSorter(execution_graph).static_order())
    except CycleError:
        errors.append("module dependency graph contains a cycle")
    return errors


_V3_READ_SEMANTICS = {"state_snapshot", "delayed", "instantaneous", "solver_group"}
_V3_DATA_KINDS = {"continuous_state", "event", "flux", "current", "voltage", "parameter", "signal"}
_V3_MERGES = {"sum", "event_merge", "concat", "broadcast", "weighted_sum"}
_V3_SHAPE_OPERATIONS = {"identity", "sum", "event_merge", "concat", "broadcast", "mean", "weighted_sum"}
_V3_UNIT_MAPPING_KINDS = {"unit_scale", "unit_conversion"}
_V3_PHYSICAL_MAPPING_KINDS = {"physical_mapping", "scientific_mapping", "equation_mapping"}


def _placeholder(value):
    if not isinstance(value, str):
        return True
    text = value.strip().lower()
    return not text or text in {"?", "???", "none", "null", "todo", "tbd", "unknown", "missing", "invalid"}


def _declared_endpoint(value, module_ids):
    """Parse a module endpoint without confusing dots in a module ID."""
    if not isinstance(value, str) or not value.startswith("module:"):
        return None
    body = value[7:]
    for mid in sorted(module_ids, key=len, reverse=True):
        prefix = mid + "."
        if body.startswith(prefix) and body[len(prefix):]:
            return mid, body[len(prefix):]
    return None


def _connection_side(connection, side, module_ids):
    value = connection.get(side)
    if value is None and side == "source":
        value = connection.get("from")
    if value is None and side == "target":
        value = connection.get("to")
    if isinstance(value, str):
        return _declared_endpoint(value, module_ids)
    if isinstance(value, dict):
        mid = value.get("module_id", value.get("module"))
        port = value.get("port_id", value.get("port", value.get("name")))
        if isinstance(mid, str) and isinstance(port, str) and mid in module_ids and port.strip():
            return mid, port
    mid = connection.get(f"{side}_module", connection.get(f"{side}_module_id"))
    port = connection.get(f"{side}_port", connection.get(f"{side}_port_id"))
    if isinstance(mid, str) and isinstance(port, str) and mid in module_ids and port.strip():
        return mid, port
    return None


def _v3_reference_valid(value):
    if _placeholder(value):
        return False
    # References are deliberately syntactic here.  Project-relative file
    # existence is checked by the phase-aware checker when a project exists.
    return isinstance(value, str) and not value.strip().startswith(("???", "invalid:", "missing:"))


def _v3_clock_valid(value, registry):
    if not isinstance(value, str) or _placeholder(value):
        return False
    if value in set(registry.get("clocks", [])):
        return True
    try:
        return unit_scale(value)[0] == "time"
    except (TypeError, ValueError, KeyError):
        return False


def _v3_unit_mapping_errors(source, target, connection, target_port, label):
    """Return errors for a physical interface mapping in schema v3."""
    source_unit, target_unit = source.get("unit"), target.get("unit")
    try:
        source_kind_scale = unit_scale(source_unit)
        target_kind_scale = unit_scale(target_unit)
    except (TypeError, ValueError):
        source_kind_scale = target_kind_scale = None
    if source_kind_scale is None or target_kind_scale is None:
        return [f"{label}: source and target units must be known physical units"]
    mapping = (connection.get("unit_mapping") or connection.get("physical_mapping")
               or connection.get("conversion") or target.get("unit_mapping")
               or target.get("conversion"))
    if source_kind_scale[0] == target_kind_scale[0]:
        if source_unit == target_unit:
            return []
        if not isinstance(mapping, dict) or mapping.get("kind") not in _V3_UNIT_MAPPING_KINDS:
            return [f"{label}: same-quantity unit changes require a structured unit_scale mapping"]
        if mapping.get("source_unit", source_unit) != source_unit or mapping.get("target_unit", target_unit) != target_unit:
            return [f"{label}: unit mapping endpoints disagree with the connected ports"]
        factor = mapping.get("factor", mapping.get("scale"))
        try:
            expected = float(convert_unit(1, source_unit, target_unit))
            if not isinstance(factor, (int, float)) or not math.isfinite(float(factor)) or not math.isclose(float(factor), expected, rel_tol=1e-12, abs_tol=0.0):
                return [f"{label}: unit_scale factor does not match {source_unit} -> {target_unit}"]
        except (TypeError, ValueError, ArithmeticError):
            return [f"{label}: unsupported unit conversion {source_unit} -> {target_unit}"]
        return []
    if not isinstance(mapping, dict) or mapping.get("kind") not in _V3_PHYSICAL_MAPPING_KINDS:
        return [f"{label}: different physical quantities require an explicit scientific mapping; arbitrary conversion text is not accepted"]
    required = ("equation_ref", "implementation_ref", "parameter_ids")
    if any(not _v3_reference_valid(mapping.get(key)) for key in required[:2]):
        return [f"{label}: scientific mapping requires equation_ref and implementation_ref"]
    if not isinstance(mapping.get("parameter_ids"), list) or not mapping["parameter_ids"]:
        return [f"{label}: scientific mapping requires parameter_ids"]
    return []


def _v3_shape_errors(source, target, connection, target_port, label):
    source_shape, target_shape = source.get("shape"), target.get("shape")
    if not isinstance(source_shape, str) or _placeholder(source_shape) or not isinstance(target_shape, str) or _placeholder(target_shape):
        return [f"{label}: port shapes must be nonempty strings"]
    if source_shape == target_shape:
        return []
    mapping = connection.get("shape_mapping") or target.get("shape_mapping") or target.get("shape_conversion")
    if not isinstance(mapping, dict) or mapping.get("operation") not in _V3_SHAPE_OPERATIONS:
        return [f"{label}: shape changes require a structured shape_mapping operation"]
    if mapping.get("source_shape", source_shape) != source_shape or mapping.get("target_shape", target_shape) != target_shape:
        return [f"{label}: shape_mapping endpoints disagree with the connected ports"]
    if mapping.get("operation") in {"sum", "mean", "concat", "weighted_sum"} and not mapping.get("axes"):
        return [f"{label}: {mapping['operation']} shape_mapping requires axes"]
    return []


def _module_contract_errors_v3(registry, modules):
    """Validate schema v3, where physical coupling and execution are separate.

    The normalized ``connections`` list is the source of truth.  A physical
    feedback loop is allowed when it reads a declared snapshot/history or is
    part of a fully specified solver group.  Only the resulting same-stage
    execution graph is topologically checked.
    """
    errors = []
    policy = registry.get("interface_policy")
    if not isinstance(policy, dict):
        return ["contract_schema_version 3 requires interface_policy"]
    for key in ("unit_required", "single_state_owner", "explicit_update_order", "linked_ports_require_matching_units"):
        if policy.get(key) is not True:
            errors.append(f"interface_policy.{key} must be true")
    by_id = {}
    for module in modules:
        mid = module.get("module_id") if isinstance(module, dict) else None
        if not isinstance(mid, str) or not mid.strip():
            errors.append("schema v3 requires a nonempty module_id")
            continue
        if mid in by_id:
            errors.append(f"schema v3 duplicates module_id: {mid}")
        by_id[mid] = module
    module_ids = set(by_id)
    input_ports, output_ports = {}, {}
    state_ids = set()
    for mid, module in by_id.items():
        for key in ("kind", "function_object", "parameters", "states_initialization", "outputs_connections"):
            if not present(module.get(key)):
                errors.append(f"module {mid}: strict contract missing {key}")
        equations = module.get("equations_implementation")
        if not isinstance(equations, dict) or any(not _v3_reference_valid(equations.get(key))
                for key in ("representation", "equation_ref", "implementation_ref", "discretization")):
            errors.append(f"module {mid}: equations_implementation has an invalid or incomplete reference")
        timing = module.get("timing")
        if not isinstance(timing, dict):
            errors.append(f"module {mid}: timing must be an object")
        else:
            if not _v3_clock_valid(timing.get("clock"), registry):
                errors.append(f"module {mid}: timing.clock is unknown or invalid")
            if _placeholder(timing.get("update_rule")) or not isinstance(timing.get("event_order"), list) or not timing.get("event_order"):
                errors.append(f"module {mid}: timing requires a defined update_rule and event_order")
            elif any(not isinstance(item, str) or _placeholder(item) for item in timing["event_order"]):
                errors.append(f"module {mid}: timing.event_order contains an invalid step")
            for key in ("boundary", "sampling"):
                if _placeholder(timing.get(key)):
                    errors.append(f"module {mid}: timing.{key} is required")
        for key in ("depends_on", "parameter_ids", "step_ids", "input_ports", "output_ports", "state_variables", "update_order", "invariants", "failure_modes"):
            if not isinstance(module.get(key), list):
                errors.append(f"module {mid}: strict contract {key} must be a list")
        deps = module.get("depends_on", [])
        if isinstance(deps, list):
            if len(deps) != len(set(deps)):
                errors.append(f"module {mid}: duplicate depends_on entry")
            for dep in deps:
                if not isinstance(dep, str) or dep not in module_ids or dep == mid:
                    errors.append(f"module {mid}: invalid dependency {dep!r}")
        for kind, key, target in (("input", "input_ports", input_ports), ("output", "output_ports", output_ports)):
            ports = module.get(key, [])
            if not isinstance(ports, list):
                continue
            seen = set()
            for port in ports:
                if not isinstance(port, dict):
                    errors.append(f"module {mid}: {kind} port must be an object")
                    continue
                name = port.get("name", port.get("port_id"))
                if not isinstance(name, str) or not name.strip() or name in seen:
                    errors.append(f"module {mid}: invalid or duplicate {kind} port name")
                    continue
                seen.add(name)
                if _placeholder(port.get("unit")):
                    errors.append(f"module {mid}.{name}: port unit is required")
                endpoint = port.get("source" if kind == "input" else "destination")
                if not isinstance(endpoint, str) or _placeholder(endpoint):
                    errors.append(f"module {mid}.{name}: {kind} endpoint is required")
                elif not endpoint.startswith(("module:", "config:", "experiment:", "solver:", "external:", "recording:", "analysis:")):
                    errors.append(f"module {mid}.{name}: endpoint must use a declared namespace")
                elif endpoint.startswith("module:") and _declared_endpoint(endpoint, module_ids) is None:
                    errors.append(f"module {mid}.{name}: malformed module endpoint")
                if not isinstance(port.get("shape"), str) or _placeholder(port.get("shape")):
                    errors.append(f"module {mid}.{name}: port shape is required")
                if kind == "input" and not isinstance(port.get("required"), bool):
                    errors.append(f"module {mid}.{name}: input required must be boolean")
                if kind == "output" and (not isinstance(port.get("role"), str) or _placeholder(port.get("role"))):
                    errors.append(f"module {mid}.{name}: output role is required")
                target[(mid, name)] = port
        states = module.get("state_variables", [])
        if isinstance(states, list):
            seen_local = set()
            for state in states:
                if not isinstance(state, dict):
                    errors.append(f"module {mid}: state variable must be an object")
                    continue
                sid = state.get("state_id")
                if not isinstance(sid, str) or _placeholder(sid) or sid in seen_local or sid in state_ids:
                    errors.append(f"module {mid}: state_id must be globally unique")
                else:
                    seen_local.add(sid); state_ids.add(sid)
                for key in ("unit", "initialization", "update", "reset"):
                    if _placeholder(state.get(key)):
                        errors.append(f"module {mid}/{sid}: state variable missing {key}")
                if not isinstance(state.get("record"), bool):
                    errors.append(f"module {mid}/{sid}: state variable record must be boolean")
        order = module.get("update_order", [])
        if isinstance(order, list):
            if not order or any(not isinstance(item, str) or _placeholder(item) for item in order):
                errors.append(f"module {mid}: update_order must contain nonempty steps")
            state_names = {s.get("state_id") for s in module.get("state_variables", []) if isinstance(s, dict)}
            if state_names and not state_names.issubset(set(order)):
                errors.append(f"module {mid}: update_order must include every state_id")
        for key, fields in (("invariants", ("id", "expression")), ("failure_modes", ("id", "trigger", "response"))):
            values = module.get(key, [])
            if isinstance(values, list):
                seen = set()
                for item in values:
                    if not isinstance(item, dict) or any(_placeholder(item.get(field)) for field in fields):
                        errors.append(f"module {mid}: each {key[:-1]} needs {', '.join(fields)}")
                        continue
                    if item["id"] in seen:
                        errors.append(f"module {mid}: duplicate {key[:-1]} id {item['id']}")
                    seen.add(item["id"])
                    if key == "invariants":
                        expression = str(item["expression"]).strip().lower()
                        if expression in {"false", "0", "never", "always false", "恒假"}:
                            errors.append(f"module {mid}: invariant {item['id']} is a constant-false placeholder")
                        if item.get("kind", item.get("type", "custom")) == "custom" and not _v3_reference_valid(item.get("check_ref", item.get("runtime_check"))):
                            errors.append(f"module {mid}: invariant {item['id']} needs a registered check_ref")
                if not values:
                    errors.append(f"module {mid}: strict contract requires {key}")

    connections = registry.get("connections")
    if not isinstance(connections, list):
        errors.append("schema v3 requires a connections list")
        connections = []
    connection_ids, incoming, outgoing = set(), {}, {}
    execution_edges = []
    for connection in connections:
        if not isinstance(connection, dict):
            errors.append("schema v3 connections must contain objects")
            continue
        cid = connection.get("connection_id", connection.get("id"))
        if not isinstance(cid, str) or _placeholder(cid) or cid in connection_ids:
            errors.append("schema v3 connections require unique connection_id values")
            continue
        connection_ids.add(cid)
        source_ref = _connection_side(connection, "source", module_ids)
        target_ref = _connection_side(connection, "target", module_ids)
        if not source_ref or not target_ref:
            errors.append(f"connection {cid}: source and target module ports are required")
            continue
        source_mid, source_name = source_ref; target_mid, target_name = target_ref
        source = output_ports.get(source_ref); target = input_ports.get(target_ref)
        if source is None:
            errors.append(f"connection {cid}: source output port does not exist ({source_mid}.{source_name})")
            continue
        if target is None:
            errors.append(f"connection {cid}: target input port does not exist ({target_mid}.{target_name})")
            continue
        incoming.setdefault(target_ref, []).append(connection)
        outgoing.setdefault(source_ref, []).append(connection)
        declared_source = _declared_endpoint(target.get("source"), module_ids)
        declared_target = _declared_endpoint(source.get("destination"), module_ids)
        if declared_source and declared_source != source_ref:
            errors.append(f"connection {cid}: input source disagrees with normalized connection")
        if declared_target and declared_target != target_ref:
            errors.append(f"connection {cid}: output destination disagrees with normalized connection")
        if source_mid == target_mid and source_name == target_name:
            errors.append(f"connection {cid}: self-connection is not a valid dynamic edge")
        data_kind = connection.get("data_kind", connection.get("kind"))
        if not isinstance(data_kind, str) or data_kind not in _V3_DATA_KINDS:
            errors.append(f"connection {cid}: unknown data_kind")
        semantics = connection.get("read_semantics", connection.get("semantics"))
        if semantics not in _V3_READ_SEMANTICS:
            errors.append(f"connection {cid}: read_semantics must be one of {sorted(_V3_READ_SEMANTICS)}")
        if semantics == "state_snapshot":
            if not any(_v3_reference_valid(connection.get(key)) for key in ("snapshot", "snapshot_ref", "snapshot_stage", "time_stage", "phase")):
                errors.append(f"connection {cid}: state_snapshot requires an explicit snapshot stage or reference")
        elif semantics == "delayed":
            delay = connection.get("delay")
            delay_unit = connection.get("delay_unit")
            if isinstance(delay, dict):
                delay_unit = delay.get("unit", delay_unit); delay = delay.get("value", delay.get("duration"))
            if delay is None:
                delay = connection.get("delay_value", connection.get("delay_ms"))
                delay_unit = delay_unit or ("ms" if connection.get("delay_ms") is not None else None)
            try:
                valid_delay = isinstance(delay, (int, float)) and math.isfinite(float(delay)) and float(delay) >= 0 and unit_scale(delay_unit)[0] == "time"
            except (TypeError, ValueError, KeyError):
                valid_delay = False
            if not valid_delay:
                errors.append(f"connection {cid}: delayed semantics requires a finite nonnegative delay with a known time unit")
            if float(delay or 0) == 0 and not any(_v3_reference_valid(connection.get(key)) for key in ("history_ref", "buffer_ref", "event_buffer", "previous_stage")):
                errors.append(f"connection {cid}: zero delay cannot substitute for a history or previous-stage read")
        elif semantics == "solver_group":
            if not isinstance(connection.get("solver_group"), str) or _placeholder(connection.get("solver_group")):
                errors.append(f"connection {cid}: solver_group semantics requires a group ID")
        if semantics == "instantaneous" or semantics == "solver_group":
            execution_edges.append((source_mid, target_mid, cid, connection.get("solver_group") if semantics == "solver_group" else None))
        errors.extend(_v3_unit_mapping_errors(source, target, connection, target, f"connection {cid}"))
        errors.extend(_v3_shape_errors(source, target, connection, target, f"connection {cid}"))

    for ref, ports in incoming.items():
        target_port = input_ports[ref]
        if len(ports) > 1:
            merge = target_port.get("merge")
            if merge not in _V3_MERGES:
                merge = next((c.get("merge") for c in ports if c.get("merge") in _V3_MERGES), None)
            if merge not in _V3_MERGES:
                errors.append(f"module {ref[0]}.{ref[1]}: multiple sources require an explicit merge rule")
    for ref, port in input_ports.items():
        endpoint = _declared_endpoint(port.get("source"), module_ids)
        count = len(incoming.get(ref, []))
        if endpoint and count == 0 and port.get("required") is True:
            errors.append(f"module {ref[0]}.{ref[1]}: required input has no normalized connection")
        if endpoint and count > 0 and endpoint != ref and endpoint not in {(c.get("source_module"), c.get("source_port")) for c in incoming[ref]}:
            # The detailed source disagreement is emitted above.  This branch
            # catches a malformed endpoint without masking the main issue.
            pass
    for ref, port in output_ports.items():
        endpoint = _declared_endpoint(port.get("destination"), module_ids)
        if endpoint and not outgoing.get(ref):
            errors.append(f"module {ref[0]}.{ref[1]}: normalized connection missing for module destination")

    groups = registry.get("solver_groups")
    if groups is None and isinstance(registry.get("execution"), dict):
        groups = registry["execution"].get("solver_groups")
    if groups is None:
        groups = []
    if not isinstance(groups, list):
        errors.append("solver_groups must be a list")
        groups = []
    group_members, group_ids = {}, set()
    for group in groups:
        if not isinstance(group, dict) or not isinstance(group.get("id"), str) or _placeholder(group.get("id")):
            errors.append("solver_groups require a nonempty id")
            continue
        gid = group["id"]
        if gid in group_ids:
            errors.append(f"duplicate solver_group id {gid}")
        group_ids.add(gid)
        members = group.get("members")
        if not isinstance(members, list) or not members:
            errors.append(f"solver_group {gid}: members are required")
            continue
        member_modules = set()
        for member in members:
            if isinstance(member, str) and member in module_ids:
                member_modules.add(member)
            elif isinstance(member, str) and member in connection_ids:
                for src, dst, cid, _ in execution_edges:
                    if cid == member:
                        member_modules.update((src, dst))
            else:
                errors.append(f"solver_group {gid}: unknown member {member!r}")
        group_members[gid] = member_modules
        for key in ("equations_ref", "solver", "synchronization", "failure_policy"):
            if not _v3_reference_valid(group.get(key)):
                # Accept the common equivalent names while keeping the
                # required semantics explicit.
                aliases = {"equations_ref": ("equations", "equation_ref"), "solver": ("method",), "synchronization": ("sync_stage",), "failure_policy": ("failure", "failure_handling")}
                if not any(_v3_reference_valid(group.get(alias)) for alias in aliases[key]):
                    errors.append(f"solver_group {gid}: missing {key}")
        residual = group.get("residual_tolerance", group.get("residual", group.get("convergence")))
        if not ((isinstance(residual, (int, float)) and math.isfinite(float(residual)) and float(residual) >= 0)
                or _v3_reference_valid(residual)):
            errors.append(f"solver_group {gid}: missing convergence or residual criterion")
    for src, dst, cid, gid in execution_edges:
        if gid and gid not in group_ids:
            errors.append(f"connection {cid}: unknown solver_group {gid}")
    # Collapse declared solver groups before checking the same-stage graph.
    node_for = {}
    for gid, members in group_members.items():
        for mid in members:
            if mid in node_for and node_for[mid] != gid:
                errors.append(f"module {mid}: belongs to multiple solver groups")
            node_for[mid] = gid
    graph = {mid: set() for mid in module_ids}
    edge_ids = {}
    for src, dst, cid, gid in execution_edges:
        left, right = node_for.get(src, src), node_for.get(dst, dst)
        if left == right:
            continue
        graph.setdefault(right, set()).add(left)
        edge_ids.setdefault((left, right), []).append(cid)
    for node in set(node_for.values()):
        graph.setdefault(node, set())
    try:
        tuple(TopologicalSorter(graph).static_order())
    except CycleError:
        cyclic_edges = [cid for (left, right), ids in edge_ids.items() if left in graph.get(right, set()) for cid in ids]
        errors.append("instantaneous execution cycle: " + ", ".join(sorted(cyclic_edges)) if cyclic_edges else "instantaneous execution cycle")
    return errors


def _module_contract_errors(registry, modules):
    """Dispatch contract validation without silently skipping unknown versions."""
    version = registry.get("contract_schema_version")
    if type(version) is not int:
        if version is None:
            return []
        return [f"unsupported contract_schema_version: {version!r}"]
    if version == 1:
        return []
    if version == 2:
        return _module_contract_errors_v2(registry, modules)
    if version == 3:
        return _module_contract_errors_v3(registry, modules)
    return [f"unsupported contract_schema_version: {version!r}"]


def parts(value):
    return [s.strip() for s in value.split("|") if s.strip()]


def read_policy(path):
    policy = read(path.with_name("element-catalog.json"))
    if type(policy.get("schema_version")) is not int or policy["schema_version"] != 1 or not present(policy.get("catalog_version")):
        raise ValueError("Invalid element catalog version")
    if hashlib.sha256(path.read_bytes()).hexdigest() != policy.get("source_sha256"):
        raise ValueError("Checklist changed; explicitly update the catalog while preserving existing item IDs")
    items = policy.get("items")
    if not isinstance(items, list) or not items:
        raise ValueError("Missing catalog items")
    ids = [item["id"] for item in items]
    if len(ids) != len(set(ids)) or {item["category"] for item in items} != {f"{i:02d}" for i in range(1, 15)}:
        raise ValueError("Duplicate catalog IDs or missing categories")
    for item in items:
        if not present(item.get("requirement")) or any(type(item.get(k)) is not bool for k in ("conditional", "computational")):
            raise ValueError("Invalid catalog requirement or applicability policy")
    sections = re.findall(r"^### (\d{2}) [^\n]+\n(.*?)(?=^### |^## |\Z)", path.read_text(encoding="utf-8-sig"), re.M | re.S)
    actual = Counter((category, line) for category, body in sections for line in re.findall(r"^- ([^\n]+)$", body, re.M))
    expected = Counter((item["category"], item["requirement"]) for item in items)
    if actual != expected:
        raise ValueError("Catalog detailed requirements differ from source; preserve IDs and explicitly migrate changed items")
    return policy


def read_catalog(path):
    return {item["id"]: item["requirement"] for item in read_policy(path)["items"]}


class Review:
    def __init__(self, project):
        self.project = project.resolve()
        self.errors = []

    def require(self, condition, message):
        if not condition:
            self.errors.append(message)

    def path(self, value, label, must_exist=True):
        if not present(value):
            self.errors.append(f"{label}: missing file reference")
            return None
        ref = value.split("#", 1)[0].strip()
        if not ref or Path(ref).is_absolute() or re.match(r"^[A-Za-z]:", ref):
            self.errors.append(f"{label}: use a project-relative file path")
            return None
        path = (self.project / ref).resolve()
        if not path.is_relative_to(self.project):
            self.errors.append(f"{label}: file escapes project directory")
            return None
        if must_exist and (not path.is_file() or path.stat().st_size == 0):
            self.errors.append(f"{label}: file is missing or empty: {ref}")
        return path

    def refs(self, values, label, must_exist, required):
        if not isinstance(values, list) or any(not present(v) for v in values):
            self.errors.append(f"{label}: expected a list of file references")
            return set()
        self.require(bool(values) or not required, f"{label}: references are required")
        return {p for v in values if (p := self.path(v, label, must_exist)) is not None}


def check(project, coverage, modules_path, checklist, phase, source_checklist=None, *, plan=None):
    review = Review(project)
    report = {
        "phase": phase, "passed": False, "errors": review.errors,
        "scope": "Checklist coverage and recorded checks bound to current files; actual execution and scientific validity require review.",
        "source_checklist_compared": source_checklist is not None,
    }
    try:
        if phase not in PHASES:
            raise ValueError(f"Unknown element check phase: {phase}")
        policy = read_policy(checklist)
        catalog = {item["id"]: item["requirement"] for item in policy["items"]}
        report["catalog_version"] = policy["catalog_version"]
        report["checklist_sha256"] = hashlib.sha256(checklist.read_bytes()).hexdigest()
        report["expected_items"] = len(catalog)
        if source_checklist is not None:
            review.require(
                checklist.read_text(encoding="utf-8-sig") == source_checklist.read_text(encoding="utf-8-sig"),
                "source checklist differs from bundled checklist; update the checklist and coverage before proceeding",
            )
        coverage_path = review.path(coverage, "coverage")
        registry_path = review.path(modules_path, "modules")
        if review.errors:
            return report
        with coverage_path.open(encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle, strict=True)
            header = reader.fieldnames or []
            review.require(len(header) == len(set(header)) and FIELDS.issubset(header),
                           "coverage: required columns are missing or duplicated")
            rows = list(reader)
        registry = read(registry_path)
        review.require(registry.get("catalog_version") == policy["catalog_version"], "Module registry uses another catalog version")
        scope = registry.get("model_scope")
        review.require(scope in {"network", "population_network", "single_cell"}, "model_scope: choose network, population_network or single_cell")
        required = registry.get("required_items")
        if not isinstance(required, dict):
            review.errors.append("required_items: expected item IDs mapped to reasons")
            required = {}
        for item, reason in required.items():
            review.require(item in catalog and present(reason), f"required_items: invalid item or missing reason: {item}")
        modules = registry.get("modules")
        if not isinstance(modules, list) or not modules:
            raise ValueError("modules: at least one active module is required")
        strict_errors = _module_contract_errors(registry, modules)
        contract_version = registry.get("contract_schema_version", 1)
        legacy = contract_version in (None, 1)
        missing_evidence = []
        if contract_version == 3:
            if not isinstance(registry.get("connections"), list):
                missing_evidence.append("connections")
            for module in modules:
                if isinstance(module, dict) and not module.get("check_refs"):
                    missing_evidence.append(f"{module.get('module_id', '<unknown>')}.check_refs")
        report["module_contract"] = {
            "schema_version": contract_version,
            "strict": contract_version in (2, 3),
            "structural_status": "failed" if strict_errors else ("legacy_unverified" if legacy else "passed"),
            "runtime_status": "not_checked",
            "issues": list(strict_errors),
            "legacy": legacy,
            "missing_evidence": missing_evidence,
            "errors": strict_errors,
        }
        review.errors.extend(strict_errors)
        if plan is None and (review.project / "docs/task_plan.json").is_file():
            plan = read(local(review.project, "docs/task_plan.json"))
        plan = plan or {}
        options = plan.get("review", {})
        output_review = report["module_outputs"] = {"status": "not_checked", "observations": {}, "rejected": {}, "missing": []}
        try:
            rules = module_output_rules(plan)
            metric_contract = (options.get("study_design") or {}).get("module_output_contract")
            if (options.get("baseline_sha256") and isinstance(options.get("baseline_ref"), str)
                    and (metric_contract or (review.project / options["baseline_ref"]).is_file())):
                original = local(review.project, options["baseline_ref"])
                frozen = (read(original).get("study_design") or {}).get("module_output_contract")
                if frozen or metric_contract:
                    review.require(fingerprint(original) == options["baseline_sha256"] and frozen == metric_contract,
                                   "当前关键模块复算约定与原先冻结的设计不符")
            output_review["status"] = "planned" if rules else "not_applicable" if metric_contract else "previous_protocol"
        except (OSError, ValueError, TypeError, KeyError) as error:
            review.errors.append(str(error))
            rules = None
            output_review.update(status="incomplete", missing=[str(error)])
        seen_modules = set()
        implemented = phase in {"implemented", "delivery"}
        # Many checklist items share one run. Read and verify its check record
        # once in this invocation, never across two reviews of the project.
        records = {}

        def checked_record(ref):
            if ref not in records:
                observations = {}
                try:
                    record = verify_check(project, ref, observed_module_metrics=observations)
                except (OSError, ValueError, TypeError, KeyError, csv.Error, OverflowError) as error:
                    review.errors.append(f"{ref}: {error}")
                    for name, value in observations.items():
                        if value["matched"] is False:
                            detail = {k: value[k] for k in ("actual", "recorded_actual", "unit", "run_ref", "data_ref")}
                            detail.update({k: value["definition"][k] for k in ("expected", "bounds", "atol", "rtol")
                                           if k in value["definition"]})
                            output_review["rejected"].setdefault(name, []).append(dict(detail, check_ref=ref))
                    record, observations = None, {}
                records[ref] = record, observations
            return records[ref]

        for module in modules:
            if not isinstance(module, dict):
                raise ValueError("each module must be an object")
            mid = module.get("module_id")
            if not present(mid) or not re.fullmatch(r"[A-Za-z0-9_./-]+", mid):
                review.errors.append("module_id: use a nonempty stable identifier")
                continue
            review.require(mid not in seen_modules, f"duplicate module: {mid}")
            seen_modules.add(mid)
            for field in CONTRACT:
                value = module.get(field)
                if field in {"equations_implementation", "timing"} and registry.get("contract_schema_version") in (2, 3):
                    review.require(isinstance(value, dict) and bool(value), f"module {mid}: missing {field}")
                else:
                    review.require(present(value), f"module {mid}: missing {field}")
            state = module.get("status")
            review.require(state in {"planned", "implemented", "checked"}, f"module {mid}: invalid status")
            review.require(not implemented or state == "checked", f"module {mid}: implementation has not been checked")
            code = review.refs(module.get("code_refs"), f"module {mid} code_refs", implemented, True)
            results = review.refs(module.get("result_refs"), f"module {mid} result_refs", True, implemented)
            checks = review.refs(module.get("check_refs"), f"module {mid} check_refs", True, implemented)
            review.require(not code.intersection(results | checks), f"module {mid}: source files cannot serve as run results or check records")
            if implemented and state == "checked":
                covered_code, covered_data = set(), set()
                for ref in module.get("check_refs", []):
                    record, observations = checked_record(ref)
                    if record is None:
                        continue
                    review.require(mid in record["module_ids"], f"Check does not cover module {mid}: {ref}")
                    covered_code.update((review.project / p).resolve() for p in record["code_sha256"])
                    covered_data.update((review.project / p).resolve() for p in record["data_sha256"])
                    for name, measured in observations.items():
                        definition = measured["definition"]
                        if not rules or name not in rules or definition["module_id"] != mid:
                            continue
                        retained = measured["requirements_sha256"] == options.get("baseline_sha256")
                        if not retained and options.get("previous_requirements_ref"):
                            from final_model import preserved_formal_run
                            run = read(local(review.project, record["run_ref"]))
                            retained = preserved_formal_run(review.project, plan, record["run_ref"], run)
                        checked_source = {local(review.project, p): digest for p, digest in record["code_sha256"].items()}
                        executed = {local(review.project, p): digest for p, digest in measured["run_code"].items()}
                        shared = code & executed.keys()
                        if (rules[name] != definition or record.get("model_version") != plan.get("model_version")
                                or measured["plan_id"] != plan.get("plan_id") or not retained
                                or (review.project / measured["data_ref"]).resolve() not in results or not shared
                                or any(checked_source.get(path) != executed[path] for path in shared)):
                            review.errors.append(f"{mid}/{name} 与当前任务、模块源码、登记的结果或运行前取数定义不符")
                            continue
                        public = {k: measured[k] for k in ("actual", "unit", "run_id", "run_ref", "data_ref")}
                        public.update({k: definition[k] for k in ("expected", "bounds", "atol", "rtol") if k in definition})
                        output_review["observations"].setdefault(name, []).append(dict(public, module_id=mid, check_ref=ref))
                review.require(code <= covered_code and results <= covered_data,
                               f"module {mid}: check records omit declared source or result files")
        if rules:
            review.require({rule["module_id"] for rule in rules.values()} <= seen_modules,
                           "关键读数指向模块表中未启用的模块")
            if implemented:
                missing = sorted(set(rules) - output_review["observations"].keys())
                output_review.update(missing=missing, status="incomplete" if missing else "verified")
                review.require(not missing, "关键模块缺少与事前判据一致的本次运行实算值：" + "、".join(missing))
        seen = set()
        linked = set()
        core = {item["id"] for item in policy["items"] if item["computational"]}
        conditional = {item["id"] for item in policy["items"] if item["conditional"]}
        if scope == "single_cell":
            conditional |= {item["id"] for item in policy["items"] if item["category"] in {"07", "08"}}
        if registry.get("dynamics") == "static":
            conditional |= set(policy.get("static_optional_items", []))
        for row in rows:
            if None in row or any(row.get(field) is None for field in FIELDS):
                review.errors.append("coverage: malformed row or missing field")
                continue
            item = row["item_id"].strip()
            review.require(item in catalog, f"unknown item: {item}")
            review.require(item not in seen, f"duplicate item: {item}")
            seen.add(item)
            review.require(row["requirement"] == catalog.get(item), f"{item}: requirement differs from checklist")
            handling, status = row["handling"].strip(), row["status"].strip()
            review.require(handling in HANDLING, f"{item}: invalid or missing handling")
            review.require(status in STATUS, f"{item}: invalid or missing status")
            review.require(present(row["decision"]), f"{item}: missing concrete decision")
            if handling != "explicit":
                review.require(present(row["reason"]), f"{item}: missing reason for {handling}")
            review.path(row["spec_ref"], f"{item} spec_ref")
            mids = parts(row["module_ids"])
            review.require(len(mids) == len(set(mids)), f"{item}: duplicate linked module")
            linked.update(mids)
            review.require(all(mid in seen_modules for mid in mids), f"{item}: references an unknown module")
            inactive = handling == "not_applicable"
            if inactive:
                review.require(item in conditional and item not in required, f"{item}: a general or goal-required item cannot be not_applicable")
                review.require(status == "not_applicable" and not mids, f"{item}: not_applicable must have matching status and no active module")
            else:
                review.require(status != "not_applicable", f"{item}: handling and status disagree")
                if item in core or item in required:
                    review.require(bool(mids), f"{item}: a computational or goal-required item needs a module")
                if implemented:
                    expected = {"checked"} if mids else {"checked", "documented"}
                    review.require(status in expected, f"{item}: applicable item remains incomplete")
            review.refs(parts(row["check_refs"]), f"{item} check_refs", True, implemented and not inactive)
            if implemented and not inactive:
                checked_modules = set()
                for ref in parts(row["check_refs"]):
                    check, _ = checked_record(ref)
                    if check is not None:
                        checked_modules.update(check["module_ids"])
                        if plan.get("model_version"):
                            review.require(check["model_version"] == plan["model_version"],
                                           f"{item}: check uses another model version")
                missing = set(mids) - checked_modules
                review.require(not missing, f"{item}: checks omit linked modules: {', '.join(sorted(missing))}")
        review.require(seen == set(catalog), "coverage: items are missing or unknown: " + ", ".join(sorted(seen ^ set(catalog))))
        review.require(seen_modules.issubset(linked), "modules are unlinked to checklist: " + ", ".join(sorted(seen_modules - linked)))
        report.update({"covered_items": len(seen & set(catalog)), "modules": len(seen_modules), "model_scope": scope})
        if contract_version == 3 and implemented and not strict_errors and not missing_evidence and not review.errors:
            report["module_contract"]["runtime_status"] = "checked"
        elif contract_version == 3:
            report["module_contract"]["runtime_status"] = "pending"
    except (OSError, ValueError, TypeError, KeyError, AttributeError, IndexError, ArithmeticError, csv.Error) as exc:
        review.errors.append(f"cannot complete checks: {exc}")
    report["passed"] = not review.errors
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", required=True, type=Path)
    parser.add_argument("--coverage", default="docs/element_coverage.csv")
    parser.add_argument("--modules", default="model/module_contracts.json")
    parser.add_argument("--phase", choices=PHASES, required=True)
    parser.add_argument("--checklist", type=Path, default=Path(__file__).resolve().parents[1] / "references/construction-elements-checklist.md")
    parser.add_argument("--source-checklist", type=Path)
    parser.add_argument("--output", help="New project-relative JSON file; parent must already exist")
    args = parser.parse_args(argv)
    report = check(args.project, args.coverage, args.modules, args.checklist, args.phase, args.source_checklist)
    if args.output:
        output_review = Review(args.project)
        path = output_review.path(args.output, "output", must_exist=False)
        if output_review.errors:
            report["errors"].extend(output_review.errors)
            report["passed"] = False
        else:
            try:
                with path.open("x", encoding="utf-8") as handle:
                    json.dump(report, handle, ensure_ascii=False, indent=2)
                    handle.write("\n")
            except OSError as exc:
                report["errors"].append(f"cannot save new report: {exc}")
                report["passed"] = False
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
