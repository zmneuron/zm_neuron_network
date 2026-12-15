"""The numerical test suite must remain runnable without optional graphics packages."""
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

import calibration_figures as charts


class CalibrationFigureChecks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.summary = {"status":"completed", "reference_type":"synthetic", "representative":"c1",
                        "evaluated_count":1, "candidate_count":1, "accepted_count":1, "evaluation_passed":1}

    def write(self, ref, value):
        target = self.root / ref
        target.parent.mkdir(parents=True, exist_ok=True)
        raw = (value if isinstance(value, str) else json.dumps(value)).encode("utf-8")
        target.write_bytes(raw)
        return hashlib.sha256(raw).hexdigest()

    def record(self, sources):
        self.summary["figure_inputs"] = "results/figure_inputs.json"
        self.summary["figure_inputs_sha256"] = self.write(self.summary["figure_inputs"], sources)
        self.write("results/summary.json", self.summary)

    def test_reject_duplicate_or_ambiguous_values_in_preserved_bytes(self):
        for raw in (b'{"x":1,"x":2}', b'{"n":1e-990}', b'[NaN]', b'[1e990]'):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                charts.decode(raw)
        ref = "analysis/output/candidates.csv"
        for table in ("id,id\nx,y\n", "id,rate\nx\n", "id,rate\nx,1,2\n"):
            self.record({ref:self.write(ref, table)})
            with self.subTest(table=table), self.assertRaises(ValueError):
                charts.Inputs(self.root).table(ref)

    def test_untouched_table_is_read_but_replacing_one_number_is_rejected(self):
        table = "analysis/output/candidates.csv"
        self.record({table: self.write(table, "id,rate\nc1,45\n")})
        src = charts.Inputs(self.root)
        self.assertEqual(src.table(table), [{"id":"c1", "rate":"45"}])
        self.write(table, "id,rate\nc1,54\n")
        with self.assertRaisesRegex(ValueError, "已变动"):
            src.table(table)

    def test_unlisted_source_and_changed_list_are_rejected(self):
        self.record({"foo":self.write("foo","A")})
        self.write("bar","B")
        with self.assertRaisesRegex(ValueError, "未登记"):
            charts.Inputs(self.root).raw("bar")
        self.write(self.summary["figure_inputs"], {})
        with self.assertRaisesRegex(ValueError, "已变动"):
            charts.Inputs(self.root)

    def test_cannot_downgrade_when_input_list_remains(self):
        self.write("results/figure_inputs.json", {})
        self.write("results/summary.json", self.summary)
        with self.assertRaisesRegex(ValueError, "缺少"):
            charts.Inputs(self.root)

    def test_legacy_scope_is_explicit(self):
        self.write("results/summary.json", self.summary)
        with self.assertWarnsRegex(UserWarning, "旧算例"):
            src = charts.Inputs(self.root)
        self.assertIsNone(src.index)

    def test_incomplete_or_changed_selection_stops_before_drawing(self):
        ref = "results/selection_frozen.json"
        frozen = {"representative":"c2","members":[{"candidate_id":"c2"}]}
        self.record({ref:self.write(ref, frozen)})
        with self.assertRaisesRegex(ValueError, "不一致"):
            charts.load_inputs(self.root)
        self.summary["status"] = "failed"
        self.write("results/summary.json", self.summary)
        with self.assertRaisesRegex(ValueError, "已完成"):
            charts.load_inputs(self.root)

    def test_preserve_previous_program_and_figures(self):
        self.write("analysis/plot.py", "original")
        with self.assertRaises(FileExistsError):
            charts.output_paths(self.root)
        paths, program = charts.output_paths(self.root, "analysis/other")
        self.assertEqual(len(paths), 6)
        self.assertEqual(program, self.root / "analysis/other/plot.py")
        self.assertFalse(program.parent.exists())
        (self.root / "analysis/plot.py").write_bytes(Path(charts.__file__).read_bytes())
        self.write("analysis/figures/q2_ensemble.png", "original")
        with self.assertRaises(FileExistsError):
            charts.output_paths(self.root)
        self.assertEqual((self.root / "analysis/figures/q2_ensemble.png").read_bytes(), b"original")
        with self.assertRaises(ValueError):
            charts.output_paths(self.root, "../elsewhere")
