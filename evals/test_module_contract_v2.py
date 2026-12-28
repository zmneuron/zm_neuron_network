#!/usr/bin/env python3
"""Structural tests for the strict module logic contract."""
import importlib.util
import unittest
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
spec = importlib.util.spec_from_file_location("check_elements", ROOT / "scripts/check_elements.py")
checker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(checker)


def module(mid, deps=None, inputs=None, outputs=None, states=None, order=None):
    return {
        "module_id": mid,
        "kind": "test",
        "depends_on": deps or [],
        "parameter_ids": [],
        "step_ids": ["step"],
        "function_object": "synthetic function",
        "input_ports": inputs or [],
        "equations_implementation": {"representation": "discrete", "equation_ref": "docs/model.md#eq", "implementation_ref": "model.py:step", "discretization": "explicit"},
        "parameters": "synthetic parameters",
        "state_variables": states or [],
        "states_initialization": "zero at start",
        "output_ports": outputs or [],
        "outputs_connections": "declared ports",
        "timing": {"clock": "ms", "update_rule": "fixed step", "event_order": ["input", "state", "output"], "boundary": "left closed right open", "sampling": "every step"},
        "update_order": order or ["inputs -> outputs"],
        "invariants": [{"id": mid + ".finite", "expression": "all outputs are finite"}],
        "failure_modes": [{"id": mid + ".invalid", "trigger": "invalid input", "response": "stop"}],
        "code_refs": ["model.py"],
        "result_refs": [],
        "check_refs": [],
        "status": "planned",
    }


def registry(modules):
    return {
        "contract_schema_version": 2,
        "interface_policy": {
            "unit_required": True,
            "single_state_owner": True,
            "acyclic_dependencies": True,
            "explicit_update_order": True,
            "linked_ports_require_matching_units": True,
        },
        "modules": modules,
    }


class StrictModuleContractTests(unittest.TestCase):
    def test_valid_link_and_state_order(self):
        source = module("source", outputs=[{"name": "voltage", "unit": "mV", "destination": "module:target.input", "shape": "scalar", "role": "signal"}])
        target = module("target", deps=["source"], inputs=[{"name": "input", "unit": "mV", "source": "module:source.voltage", "shape": "scalar", "required": True}], states=[{"state_id": "target.x", "unit": "mV", "initialization": "zero", "update": "integrate", "reset": "zero", "record": True}], order=["target.x", "compute output"])
        self.assertEqual(checker._module_contract_errors(registry([source, target]), [source, target]), [])

    def test_cycle_is_rejected(self):
        modules = [module("a", ["b"]), module("b", ["a"])]
        self.assertIn("dependency graph contains a cycle", " ".join(checker._module_contract_errors(registry(modules), modules)))

    def test_unit_mismatch_requires_conversion(self):
        source = module("source", outputs=[{"name": "current", "unit": "nA", "destination": "module:target.input", "shape": "scalar", "role": "signal"}])
        target = module("target", deps=["source"], inputs=[{"name": "input", "unit": "pA", "source": "module:source.current", "shape": "scalar", "required": True}])
        errors = checker._module_contract_errors(registry([source, target]), [source, target])
        self.assertTrue(any("linked units differ" in item for item in errors))

    def test_state_owner_and_update_order_are_explicit(self):
        state = {"state_id": "shared.x", "unit": "mV", "initialization": "zero", "update": "integrate", "reset": "zero", "record": False}
        a = module("a", states=[state], order=["inputs -> outputs"])
        b = module("b", states=[dict(state)], order=["shared.x", "compute output"])
        errors = checker._module_contract_errors(registry([a, b]), [a, b])
        self.assertTrue(any("state_id must be globally unique" in item for item in errors))
        self.assertTrue(any("update_order must include every state_id" in item for item in errors))

    def test_endpoint_shape_and_timing_are_required(self):
        source = module("source", outputs=[{"name": "voltage", "unit": "mV", "destination": "bad-endpoint", "role": "signal"}])
        target = module("target", deps=["source"], inputs=[{"name": "input", "unit": "mV", "source": "module:source.voltage", "required": True}])
        target["timing"] = {"clock": "ms"}
        errors = checker._module_contract_errors(registry([source, target]), [source, target])
        self.assertTrue(any("endpoint must use a declared namespace" in item for item in errors))
        self.assertTrue(any("port shape is required" in item for item in errors))
        self.assertTrue(any("timing requires" in item for item in errors))

    def test_v2_rejects_arbitrary_cross_quantity_conversion_text(self):
        source = module("source", outputs=[{"name": "current", "unit": "nA", "destination": "module:target.input", "shape": "scalar", "role": "signal"}])
        target = module("target", deps=["source"], inputs=[{"name": "input", "unit": "mV", "source": "module:source.current", "shape": "scalar", "required": True, "conversion": "anything"}])
        errors = checker._module_contract_errors(registry([source, target]), [source, target])
        self.assertTrue(any("arbitrary conversion text" in item for item in errors))

    def test_v2_explicit_snapshot_feedback_is_not_rejected_as_a_cycle(self):
        a = module("a", deps=["b"], inputs=[{"name": "input", "unit": "mV", "source": "module:b.output", "shape": "scalar", "required": True, "read_semantics": "state_snapshot"}], outputs=[{"name": "output", "unit": "mV", "destination": "module:b.input", "shape": "scalar", "role": "signal"}])
        b = module("b", deps=["a"], inputs=[{"name": "input", "unit": "mV", "source": "module:a.output", "shape": "scalar", "required": True, "read_semantics": "state_snapshot"}], outputs=[{"name": "output", "unit": "mV", "destination": "module:a.input", "shape": "scalar", "role": "signal"}])
        self.assertFalse(any("cycle" in item for item in checker._module_contract_errors(registry([a, b]), [a, b])))


if __name__ == "__main__":
    unittest.main()
