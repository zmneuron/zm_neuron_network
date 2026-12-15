"""Circuit reconstruction, registration, and wrong-but-consistent exports."""
from __future__ import annotations

from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"scripts"))
sys.path.insert(0, str(ROOT/"evals"))
import check_model
import check_project
import check_records
import test_check_model as base
import workflow_case


def csv_write(path, rows):
    base.write_csv(path, list(rows[0]), rows)


class CircuitAccuracy(unittest.TestCase):
    def setUp(self):
        # Compose an existing fixture, do not inherit and re-run its tests.
        self.data = base.ModelChecks()
        self.data.setUp()
        self.addCleanup(self.data.doCleanups)
        self.rule = self.data.network["connections"]["projections"]["E_I"]
        self.edges = self.data.edges

    def passed(self):
        result = self.data.check()
        self.assertEqual(result["status"], "passed", result["issues"])
        return result["summary"]["projections"]

    def failed(self, key):
        self.data.assert_issue(self.data.check(), key)

    def add(self, name, value, unit):
        self.data.add_mapped_quantity(name, value, unit, value, unit)
        return "/" + name

    def test_fixed_partner_counts_do_not_count_contacts_twice(self):
        self.data.network["connections"]["allow_multiple"] = True
        self.rule.update(count_path=self.add("total", 2, "count"), in_degree_path="/populations/E/n")
        self.passed()
        self.edges[1].update(source_id="a")
        self.failed("projection_degree")
        self.rule["in_degree_path"] = "/populations/I/n"
        self.rule["in_contacts_path"] = "/populations/E/n"
        summary = self.passed()["E_I"]
        self.assertEqual((summary["distinct_pairs"], summary["contacts"]), (1, 2))
        self.assertEqual(summary["out_degree"]["zero"], 1)
        self.assertEqual(summary["out_degree"]["mean"], 0.5)

    def test_degrees_include_targets_without_contacts(self):
        rule = self.data.network["connections"]["projections"]["I_E"]
        rule["in_degree_path"] = "/populations/I/n"
        self.failed("projection_degree")
        self.edges.append(dict(self.edges[-1], target_id="b"))
        rule["out_degree_path"] = "/populations/E/n"
        self.assertEqual(self.passed()["I_E"]["in_degree"]["minimum"], 1)
        rule["pairs_path"] = "/populations/I/n"
        self.failed("projection_counts")

    def test_pair_probability_and_per_projection_exclusions(self):
        self.rule["probability_path"] = self.add("chance", 0.01, "1")
        # One realization need not equal its expectation.
        self.assertEqual(self.passed()["E_I"]["fraction_connected"], 1)
        self.rule["probability_path"] = self.add("zero", 0, "1")
        self.failed("projection_probability")
        self.rule["probability_path"] = self.add("one", 1, "1")
        self.passed()
        self.edges.pop(0)
        self.failed("projection_probability")
        self.rule["probability_path"] = self.add("invalid_probability", 1.1, "1")
        self.failed("network_input")

    def test_eligible_pairs_exclude_autapses_only_in_same_population(self):
        self.data.network["connections"]["projections"]["E_E"] = dict(
            self.rule, target="E", probability_path=self.add("certain", 1, "1"))
        self.edges.extend([dict(self.edges[0], projection="E_E", target_id="b"),
                           dict(self.edges[1], projection="E_E", target_id="a")])
        self.assertEqual(self.passed()["E_E"]["eligible_pairs"], 2)
        self.data.network["connections"]["allow_self"] = True
        self.failed("projection_probability")

    def test_sum_of_counts_and_actual_population(self):
        self.data.network["cells"]["total_count_path"] = "/populations/E/n"
        self.failed("network_input")
        self.data.network["cells"]["total_count_path"] = self.add("total", 3, "count")
        self.passed()
        self.data.cells[2]["population"] = "E"
        self.failed("population_counts")

    def test_large_tolerance_cannot_erase_a_current_or_round_a_discrete_count(self):
        row = self.data.add_mapped_quantity("test", 10, "pA", 0.01, "nA")
        row["atol"] = "10000"
        self.passed()
        self.data.config["test"] = 0
        self.failed("parameter")
        self.data.config["test"] = 10
        self.failed("parameter")
        self.data.config["test"] = 0.01
        row.update(atol="0", rtol="1")
        self.failed("parameter")
        row.update(atol="0", rtol="0")
        self.data.add_mapped_quantity("k", 10**11+1, "count", 10**11, "count")
        self.failed("parameter")

    def test_direction_projection_and_cell_table_not_inferred_from_names(self):
        self.data.config["channel"] = "AMPA"
        self.rule["receptor_path"] = "/channel"
        self.failed("receptor")
        self.data.config["site"] = "soma"
        self.rule["target_compartment_path"] = "/site"
        self.data.save()
        def check(site):
            edges = [dict(row,receptor="AMPA",target_compartment=site) for row in self.edges]
            csv_write(self.data.root/"connections.csv", edges)
            return check_model.check_project(self.data.root, "config.json", "parameters.csv", "network.json")
        self.assertEqual(check("soma")["status"],"passed")
        self.data.assert_issue(check("axon"),"target_compartment")

    def test_delay_from_coordinates_in_converted_units(self):
        self.data.cells[0].update(x=0,y=0,z=0)
        self.data.cells[1].update(x=300,y=400,z=0)
        self.data.cells[2].update(x=0,y=0,z=0)
        self.rule["delay_bounds_path"] = self.add("range", [0.25, 2.5], "ms")
        del self.rule["delay_path"]
        self.rule["distance_delay"] = {"velocity_path":self.add("speed",50,"cm/s"),
                                       "offset_path":self.add("minimum",250,"us"),"rounding":"continuous"}
        self.edges[0]["delay"],self.edges[1]["delay"] = 0.25,1.25
        self.passed()
        self.edges[1]["delay"] = 0.25  # Inside the bounds, but wrong physical distance.
        self.failed("distance_delay")
        self.rule["distance_delay"].update(rounding="ceil",dt_path=self.add("dt",0.2,"ms"))
        self.edges[0]["delay"],self.edges[1]["delay"] = 0.4,1.4
        self.passed()
        self.rule["distance_delay"]["rounding"] = "nearest_half_up"
        self.failed("distance_delay")

    def test_unsupported_constraint_spelling_or_zeroed_csv_does_not_silently_pass(self):
        self.rule["indegree_path"] = "/populations/E/n"
        self.failed("network_input")
        self.rule.pop("indegree_path")
        self.data.cells[0]["x"] = "1e-999"
        self.failed("network_input")

    def test_critical_mapping_protects_cell_ids_without_an_instance_export(self):
        self.data.network["cells"]["runtime_parameters"] = {"tau": ["E"]}
        self.failed("network_origin")

    def test_saved_circuit_rules_bind_constraints_but_not_output_locations(self):
        self.data.save()
        plan = {"files": {"network": "network.json"}}
        root = self.data.root
        saved = {"circuit_design":check_records.circuit_design(root,plan)}
        self.data.network["cells"]["path"]="second/cells.csv"
        self.data.save()
        check_records.check_circuit_design(root,plan,saved)
        self.rule.pop("delay_path")
        self.data.save()
        with self.assertRaises(ValueError):
            check_records.check_circuit_design(root,plan,saved)
        with self.assertRaises(ValueError):
            check_records.check_circuit_design(root,{"files":{}},saved)


class VerifiedExecution(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        workflow_case.create(self.root)
        workflow_case.enable_run_records(self.root)
        workflow_case.execute(self.root, "trial")
        self.plan = workflow_case.describe(self.root, "trial")
        self.files = self.plan["files"]

    def check(self):
        return check_model.check_project(self.root, self.files["config"], self.files["parameters"],
                                         self.files["network"], self.files["runtime"])

    def test_executed_graph_is_bound_to_its_own_record(self):
        result = self.check()
        self.assertEqual(result["status"],"passed",result)
        self.assertTrue(result["network_origin_checked"])
        self.assertEqual(result["summary"]["cell_parameters_checked"],["tau_ms","threshold_mV"])
        for key in ("connections","cells"):
            with self.subTest(key=key):
                path = self.root/self.files["network"]
                before = path.read_bytes()
                spec = check_records.read(path)
                copy = "elsewhere-" + key + ".csv"
                (self.root/copy).write_bytes((self.root/spec[key]["path"]).read_bytes())
                spec[key]["path"] = copy
                base.write_json(path,spec)
                self.assertEqual(self.check()["status"],"failed")
                self.assertEqual(check_project.check_project(self.root)["status"],"failed")
                path.write_bytes(before)

    def test_equal_length_ghost_object_does_not_replace_a_cell(self):
        path = self.root/self.files["runtime"]
        runtime = check_records.read(path)
        runtime["parameters"][0]["object_ids"][0]="not-a-cell"
        base.write_json(path,runtime)
        receipt = self.root/runtime["check_ref"]
        check = check_records.read(receipt)
        check["data_sha256"][self.files["runtime"]] = check_records.fingerprint(path)
        base.write_json(receipt,check)
        result = self.check()
        self.assertEqual(result["status"],"failed")
        self.assertIn("cell IDs differ",str(result["issues"]))


if __name__ == "__main__":
    unittest.main()
