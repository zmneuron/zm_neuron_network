#!/usr/bin/env python3
"""Negative-first tests for the schema v3 module contract."""
import importlib.util
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
spec = importlib.util.spec_from_file_location("check_elements_v3", ROOT / "scripts/check_elements.py")
checker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(checker)


def module(mid, source, destination, *, unit="mV", invariant=None):
    return {
        "module_id": mid,
        "kind": "synthetic",
        "depends_on": [],
        "parameter_ids": [],
        "step_ids": ["step"],
        "function_object": "model.py:step",
        "input_ports": [{"name": "input", "unit": unit, "source": source, "shape": "scalar", "required": True}],
        "equations_implementation": {
            "representation": "discrete",
            "equation_ref": "docs/model.md#equation-1",
            "implementation_ref": "model.py:step",
            "discretization": "explicit",
        },
        "parameters": "synthetic parameters",
        "state_variables": [{
            "state_id": f"{mid}.x", "unit": unit, "initialization": "zero",
            "update": "integrate", "reset": "zero", "record": True,
        }],
        "states_initialization": "zero at run start",
        "output_ports": [{"name": "output", "unit": unit, "destination": destination, "shape": "scalar", "role": "signal"}],
        "outputs_connections": "normalized connections",
        "timing": {
            "clock": "ms", "update_rule": "fixed_step",
            "event_order": ["snapshot", "state", "output"],
            "boundary": "left_closed_right_open", "sampling": "every_step",
        },
        "update_order": [f"{mid}.x", "compute output"],
        "invariants": [invariant or {
            "id": f"{mid}.finite", "expression": "all outputs are finite",
            "kind": "finite",
        }],
        "failure_modes": [{"id": f"{mid}.invalid", "trigger": "invalid input", "response": "stop"}],
        "code_refs": ["model.py"], "result_refs": [], "check_refs": [], "status": "planned",
    }


def registry(modules, connections, **extra):
    value = {
        "contract_schema_version": 3,
        "interface_policy": {
            "unit_required": True,
            "single_state_owner": True,
            "explicit_update_order": True,
            "linked_ports_require_matching_units": True,
        },
        "connections": connections,
        "modules": modules,
    }
    value.update(extra)
    return value


class ModuleContractV3Tests(unittest.TestCase):
    def two_way(self, semantics="state_snapshot"):
        a = module("a", "module:b.output", "module:b.input")
        b = module("b", "module:a.output", "module:a.input")
        links = [
            {"connection_id": "a_to_b", "source": "module:a.output", "target": "module:b.input",
             "data_kind": "continuous_state", "read_semantics": semantics, "snapshot_stage": "previous_step"},
            {"connection_id": "b_to_a", "source": "module:b.output", "target": "module:a.input",
             "data_kind": "continuous_state", "read_semantics": semantics, "snapshot_stage": "previous_step"},
        ]
        return registry([a, b], links), [a, b]

    def test_snapshot_feedback_is_allowed(self):
        reg, modules = self.two_way()
        self.assertEqual(checker._module_contract_errors(reg, modules), [])

    def test_undefined_instantaneous_feedback_is_rejected_with_connection_ids(self):
        reg, modules = self.two_way("instantaneous")
        errors = checker._module_contract_errors(reg, modules)
        self.assertTrue(any("instantaneous execution cycle" in error and "a_to_b" in error and "b_to_a" in error for error in errors))

    def test_string_conversion_cannot_change_physical_quantity(self):
        a = module("a", "external:input", "module:b.input", unit="nA")
        b = module("b", "module:a.output", "recording:output", unit="mV")
        b["input_ports"][0]["conversion"] = "not a conversion"
        links = [{"connection_id": "a_to_b", "source": "module:a.output", "target": "module:b.input",
                  "data_kind": "current", "read_semantics": "state_snapshot", "snapshot_stage": "previous_step"}]
        errors = checker._module_contract_errors(registry([a, b], links), [a, b])
        self.assertTrue(any("different physical quantities require" in error for error in errors))

    def test_unit_scale_is_recomputed(self):
        a = module("a", "external:input", "module:b.input", unit="nA")
        b = module("b", "module:a.output", "recording:output", unit="pA")
        b["input_ports"][0]["unit_mapping"] = {"kind": "unit_scale", "source_unit": "nA", "target_unit": "pA", "factor": 1000}
        links = [{"connection_id": "a_to_b", "source": "module:a.output", "target": "module:b.input",
                  "data_kind": "current", "read_semantics": "state_snapshot", "snapshot_stage": "previous_step"}]
        self.assertEqual(checker._module_contract_errors(registry([a, b], links), [a, b]), [])
        b["input_ports"][0]["unit_mapping"]["factor"] = 1
        self.assertTrue(any("unit_scale factor" in error for error in checker._module_contract_errors(registry([a, b], links), [a, b])))

    def test_normalized_connection_catches_wrong_declared_source(self):
        a = module("a", "module:b.output", "module:b.input")
        b = module("b", "module:b.output", "module:a.input")
        links = [{"connection_id": "a_to_b", "source": "module:a.output", "target": "module:b.input",
                  "data_kind": "continuous_state", "read_semantics": "state_snapshot", "snapshot_stage": "previous_step"}]
        errors = checker._module_contract_errors(registry([a, b], links), [a, b])
        self.assertTrue(any("input source disagrees" in error for error in errors))

    def test_unknown_version_and_placeholder_runtime_fields_are_rejected(self):
        reg, modules = self.two_way()
        reg["contract_schema_version"] = True
        self.assertTrue(any("unsupported contract_schema_version" in error for error in checker._module_contract_errors(reg, modules)))
        reg["contract_schema_version"] = 3
        modules[0]["timing"]["event_order"] = [None]
        modules[0]["invariants"] = [{"id": "bad", "expression": "False", "kind": "finite"}]
        errors = checker._module_contract_errors(reg, modules)
        self.assertTrue(any("event_order" in error for error in errors))
        self.assertTrue(any("constant-false" in error for error in errors))

    def test_solver_group_requires_execution_definition(self):
        reg, modules = self.two_way("solver_group")
        for link in reg["connections"]:
            link["solver_group"] = "g1"
        reg["solver_groups"] = [{"id": "g1", "members": ["a", "b"], "equations_ref": "docs/model.md#eq",
                                  "solver": "newton", "synchronization": "joint", "failure_policy": "stop",
                                  "residual_tolerance": 1e-10}]
        self.assertEqual(checker._module_contract_errors(reg, modules), [])
        reg["solver_groups"][0]["equations_ref"] = "???"
        self.assertTrue(any("missing equations_ref" in error for error in checker._module_contract_errors(reg, modules)))


if __name__ == "__main__":
    unittest.main(verbosity=2)
