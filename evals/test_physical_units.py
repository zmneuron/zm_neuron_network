"""Physical arithmetic and failure cases in synthetic parameter exports."""
from __future__ import annotations

import csv
import json
import math
from pathlib import Path
import sys
import tempfile
import unittest

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL / "scripts"))
sys.path.insert(0, str(SKILL / "evals"))
import check_model
from check_records import fingerprint
from physical_units import convert, derived_value, unit_scale
from record_fixture import write_check


class PhysicalUnits(unittest.TestCase):
    def test_electrical_geometry_and_rate_conversions(self):
        for value, original, target, expected in (
            (200, "MΩ", "ohm", 2e8), (0.2, "GOhm", "MΩ", 200), (1, "mΩ", "MΩ", 1e-9),
            (100, "Ω cm", "ohm*m", 1), (1, "kΩ·cm²", "Ω m^2", 0.1),
            (0.025, "S/cm", "S/m", 2.5), (80, "pF", "nF", 0.08),
            (0.3, "mS/cm²", "pS/µm^2", 3), (1, "μF/cm²", "F/m2", 0.01),
            (2.5, "µA/cm^2", "A/m²", 0.025), (1, "mA/cm²", "pA/um2", 10),
            (0.0001, "cm2", "μm²", 10000), (4.5e-6, "mm^3", "um³", 4500),
            (20, "count/mm³", "count/um3", 2e-8), (40, "cm/s", "m/s", 0.4),
            (180, "°/s", "rad/s", math.pi), (0.02, "ms⁻¹", "Hz", 20),
            (2, "kHz", "1/ms", 2),
        ):
            with self.subTest(original=original, target=target):
                self.assertTrue(math.isclose(convert(value, original, target), expected, rel_tol=1e-14))
                self.assertTrue(math.isclose(convert(expected, target, original), value, rel_tol=1e-14))
        self.assertEqual(check_model.convert([[1000, 2], [5, 0]], "nS", "µS"), [[1, 0.002], [0.005, 0]])
        self.assertEqual(unit_scale("MOhm"), unit_scale("MΩ"))

    def test_symbols_do_not_override_quantity_kinds(self):
        for left, right in (("ms", "mS"), ("Ω cm", "Ω"), ("Ω cm²", "Ω cm"), ("S/cm", "S/cm²"),
                            ("nS", "pS/um²"), ("mV", "pA"), ("pF", "µF/cm²"), ("Hz", "rad/s"),
                            ("rad", "1"), ("count", "1"), ("cm³", "cm²")):
            with self.subTest(left=left, right=right), self.assertRaisesRegex(ValueError, "Incompatible"):
                convert(0, left, right)
        for label in ("M", "G", "C", "R", "m S", "OHM", "ms/cm²", "mV*nS", "volume_unit", "spikes/trial"):
            with self.subTest(label=label), self.assertRaisesRegex(ValueError, "Unsupported"):
                convert(1, label, label)

    def test_derived_values_in_requested_units(self):
        for op, values, units, result, expected in (
            ("product", [200, 80], ["MΩ", "pF"], "ms", 16),
            ("product", [4, -20], ["nS", "mV"], "pA", -80),
            ("product", [200, -90], ["Mohm", "pA"], "mV", -18),
            ("product", [8000, 1], ["µm²", "uF/cm²"], "pF", 80),
            ("product", [0.3, 1000], ["mS/cm^2", "um²"], "nS", 3),
            ("product", [-2, 1250], ["μA/cm²", "um^2"], "pA", -25),
            ("product", [20, 5e8], ["count/mm³", "um3"], "count", 10),
            ("product", [0.3, 1000, -20], ["mS/cm²", "um²", "mV"], "pA", -60),
            ("ratio", [80, 5], ["pF", "nS"], "ms", 16),
            ("ratio", [18, 90], ["mV", "pA"], "MΩ", 200),
            ("ratio", [1, 200], ["1", "MΩ"], "nS", 5),
            ("ratio", [5, 1000], ["nS", "µm²"], "mS/cm²", 0.5),
            ("sum", [1.5, 0.002, 500], ["ms", "s", "us"], "ms", 4),
            ("sum", [1, -1e-12, 1e-24], ["pA", "A", "pA"], "pA", 1e-24),
        ):
            with self.subTest(op=op, units=units, target=result):
                self.assertEqual(derived_value(op, values, units, result, "q"), expected)
        # A joint design already expressed in the configuration's numeric units.
        self.assertEqual(check_model.arithmetic_result("product", [200, 80, 0.001], "tau"), 16)

    def test_no_silent_rounding_scaling_or_quantity_relabeling(self):
        for op, values, units, result in (
            ("sum", [1, 1], ["mV", "nS"], "mV"), ("product", [2, 2], ["nS", "mV"], "mV"),
            ("product", [20, 1], ["Hz", "s"], "count"), ("ratio", [1, 1], ["rad", "s"], "Hz"),
            ("sum", [1, 1], ["count", "1"], "count"), ("product", [2.5, 2], ["count", "1"], "count"),
            ("product", [5, 0.5], ["count/mm³", "mm³"], "count"), ("ratio", [1, 0], ["mV", "pA"], "MΩ"),
            ("ratio", [1, 2, 3], ["1", "1", "1"], "1"), ("product", [0, 2], ["mS", "custom"], "mS"),
            ("product", [1e-300, 1e-100], ["nS", "mV"], "pA"), ("product", [1e200, 1e200], ["1", "1"], "1"),
        ):
            with self.subTest(op=op, units=units, values=values), self.assertRaises(ValueError):
                derived_value(op, values, units, result, "q")
        for value in (False, -1, 0.5, math.inf):
            with self.subTest(value=value), self.assertRaises(ValueError):
                convert(value, "count", "count")
        self.assertEqual(convert(0, "count", "count"), 0)
        self.assertEqual(convert(2**53 + 1, "count", "count"), 2**53 + 1)
        self.assertEqual(convert(float(2**60), "count", "count"), 2**60)


class RuntimeUnits(unittest.TestCase):
    def check(self, configured, unit, operation, operands, result_unit=None, *, source="synthetic",
              conversion=None, atol=0, config_operands=None):
        """The config, mapping and instance export always agree, even in faulty cases."""
        with tempfile.TemporaryDirectory(prefix="zm_units_") as folder:
            root = Path(folder)
            (root / "model.py").write_text("raise AssertionError('must not execute')\n", encoding="utf-8")
            config = {"q": {"value": configured, "unit": unit}}
            if config_operands:
                config.update({name: value for name, (value, _) in config_operands.items() if name != "q/value"})
            (root / "config.json").write_text(json.dumps(config), encoding="utf-8")
            (root / "run.json").write_text(json.dumps({"run_id": "r", "status": "completed"}), encoding="utf-8")
            row = dict(parameter_id="q", config_path="/q/value", method="derived", source_ref="synthetic",
                       source_value="", source_unit="", model_value=json.dumps(configured), model_unit=unit,
                       code_ref="model.py", derivation_ref="model.py", rationale="synthetic arithmetic check",
                       atol=atol)
            if conversion:
                row.update(method="unit_conversion", source_value=json.dumps(conversion[0]),
                           source_unit=conversion[1], derivation_ref="")
            with (root / "params.csv").open("w", newline="", encoding="utf-8") as handle:
                writer = csv.DictWriter(handle, fieldnames=list(row))
                writer.writeheader()
                writer.writerow(row)
                for name, (v, u) in (config_operands or {}).items():
                    if name != "q/value":
                        writer.writerow(dict(row, parameter_id=name, config_path="/" + name, model_value=json.dumps(v),
                                             model_unit=u, source_value=json.dumps(v), source_unit=u, method="direct"))
            instance = dict(parameter_id="q", config_path="/q/value", object_ids=["a"], values=[configured],
                            unit=unit, getter_ref="model.py")
            runtime = dict(schema_version=1, run_id="r", config_sha256=fingerprint(root / "config.json"),
                           code_sha256={"model.py": fingerprint(root / "model.py")}, check_ref="check.json",
                           parameters=[instance])
            if operation is not None:
                runtime["derivations"] = [dict(parameter_id="q", operation=operation, result_unit=result_unit or unit,
                                               operands=[dict(value=v, unit=u, source_ref=source) for v, u in operands])]
            if config_operands:
                for item, name in zip(runtime["derivations"][0]["operands"], config_operands):
                    item["config_path"] = "/" + name
            (root / "runtime.json").write_text(json.dumps(runtime), encoding="utf-8")
            write_check(root, "check.json", code=["model.py"], data=["runtime.json"], config="config.json",
                        run_id="r", run_ref="run.json", modules=[], steps=[])
            return check_model.check_project(root, "config.json", "params.csv", runtime_path="runtime.json")

    def test_density_mapping_against_the_source_and_declared_interface(self):
        for value, label, status in ((0.01, "F/m²", "passed"), (1, "F/m²", "failed"),
                                     (0.01, "F", "failed"), (0.01, "S/m²", "failed")):
            with self.subTest(value=value, label=label):
                result = self.check(value, label, None, [], conversion=(1, "µF/cm²"))
                self.assertEqual(result["status"], status, result)
                if status == "failed":
                    self.assertEqual(result["issues"][0]["check"], "parameter")

    def test_runtime_recomputes_in_declared_then_mapped_unit(self):
        result = self.check(16, "ms", "product", [(200, "MΩ"), (80, "pF")], "s")
        self.assertEqual(result["status"], "passed", result)
        self.assertEqual(result["derivations_recomputed"], ["q"])
        self.assertEqual(result["derivation_values"]["q"], {"value": 16, "unit": "ms"})
        self.assertTrue(result["manual_review"])

    def test_operand_values_bound_to_source_and_cycles_rejected(self):
        actual = {"R": (200, "MΩ"), "C": (80, "pF")}
        result = self.check(16, "ms", "product", [(0.2, "GΩ"), (80, "pF")], config_operands=actual)
        self.assertEqual(result["status"], "passed", result)
        # Compensation preserves the product and hides the wrong factors.
        result = self.check(16, "ms", "product", [(100, "MΩ"), (160, "pF")], config_operands=actual)
        self.assertEqual(result["status"], "failed")
        self.assertIn("Operand differs", str(result["issues"]))
        result = self.check(16, "ms", "sum", [(16, "ms")], config_operands={"q/value": (16, "ms")})
        self.assertEqual(result["status"], "failed")
        self.assertIn("cycle", str(result["issues"]).lower())

    def test_wrong_scale_fails_even_when_all_exported_numbers_agree(self):
        for configured, unit, op, operands in (
            (16000, "ms", "product", [(200, "MΩ"), (80, "pF")]),
            (300, "nS", "product", [(0.3, "mS/cm²"), (1000, "µm²")]),
            (0.5, "MΩ", "ratio", [(2, "mV"), (4, "pA")]),
            (1.002, "ms", "sum", [(1, "ms"), (0.002, "s")]),
        ):
            with self.subTest(unit=unit, operation=op):
                result = self.check(configured, unit, op, operands)
                self.assertEqual(result["status"], "failed", result)
                self.assertFalse(result["runtime_checked"])
                self.assertIn("Recomputed derivation disagrees", result["issues"][0]["detail"])

    def test_large_tolerance_does_not_hide_a_missing_scale_or_change_a_count(self):
        for result in (
            self.check(16000, "ms", "product", [(200, "MΩ"), (80, "pF")], atol=1e6),
            self.check(11, "count", "product", [(20, "count/mm³"), (0.5, "mm³")], atol=1),
        ):
            self.assertEqual(result["status"], "failed", result)
            self.assertIn("Recomputed derivation disagrees", result["issues"][0]["detail"])

    def test_wrong_dimensions_unknown_labels_and_unidentified_operands_fail(self):
        for result in (
            self.check(20, "Hz", "sum", [(10, "Hz"), (10, "rad/s")]),
            self.check(16, "ms", "product", [(200, "MΩ"), (80, "pF")], "mV"),
            self.check(16, "mV", "product", [(200, "MΩ"), (80, "pF")], "ms"),
            self.check(6, "nS", "product", [(2, "weight"), (3, "gain")]),
            self.check(3, "ms", "sum", [(2, "ms"), (1, "ms")], source=" "),
        ):
            self.assertEqual(result["status"], "failed", result)
            self.assertEqual(result["issues"][0]["check"], "runtime_parameters")

    def test_legacy_symbolic_volume_and_manual_formula_are_distinct(self):
        result = self.check(10, "count", "product", [(20, "count/volume_unit"), (0.5, "volume_unit")])
        self.assertEqual(result["status"], "passed", result)
        self.assertEqual(result["derivations_recomputed"], ["q"])
        self.assertTrue(any("volume_unit" in r.get("reason", "") for r in result["manual_review"]))
        result = self.check(10, "count", "product", [(20, "count/volume_unit"), (0.5, "mm³")])
        self.assertEqual(result["status"], "failed", result)
        result = self.check(2, "spikes/trial", None, [])
        self.assertEqual(result["status"], "passed", result)
        self.assertEqual(result["derivations_recomputed"], [])
        self.assertTrue(any(r.get("method") == "derived" for r in result["manual_review"]))


if __name__ == "__main__":
    unittest.main()
