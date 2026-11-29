"""Inspect author-written proposals against the original task and actual recorded outputs."""
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from check_records import begin_run, finish_run
from remaining_work import inspect_remaining_work


class RemainingWorkTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        (self.root / "docs").mkdir()
        self.report = self.root / "docs" / "results.md"
        self.plan = dict(mode="build", plan_id="task", model_version="v1", review=dict(
            objective=dict(text="计算这一个十细胞网络的峰值。"), questions=[]))
        self.decision = dict(action="complete", next_action="保存所选配置和留出评价。")
        self.delivery = {}
        self.completion = dict(scientific_checks=[], decision=self.decision, delivery=self.delivery)
        self.analysis = dict(plan_id="task", model_version="v1", completion_review=self.completion)

    def check(self, **kwargs):
        return inspect_remaining_work(self.root, self.plan, self.analysis, **kwargs)

    def test_actual_report_response_and_authored_fields(self):
        self.report.write_text("尚需用现有记录补算两种条件下的配对差异。", encoding="utf-8")
        self.delivery["response_text"] = "We should recompute the spike count from existing records."
        self.completion["scientific_checks"] = [dict(id="current", status="complete", disposition="conditional",
            next_action="复核电流峰值。", minimum_comparison="Compare both windows.")]
        self.decision["next_action"] = "重算原始轨迹的均值。"
        result = self.check()
        self.assertEqual(len(result["pending"]), 5, result)
        self.assertIn("尚需用现有记录补算两种条件下的配对差异", result["pending"])
        self.assertFalse(result["errors"])
        self.assertNotIn("重算原始轨迹的均值", self.check(pause_verified=True)["pending"])
        self.assertEqual(len(self.check(pause_verified=True)["pending"]), 4)
        self.assertNotIn("尚需用现有记录补算两种条件下的配对差异", self.check(read_reports=False)["pending"])

    def test_ambiguous_wording_remains_visible_and_no_table_is_needed(self):
        self.report.write_text("下一步把时间步长减半，重放同一刺激。\n\n## 下一步\n\n- 复测晚期活动。", encoding="utf-8")
        result = self.check()
        self.assertEqual(result["unclassified"], ["下一步把时间步长减半，重放同一刺激"])
        self.assertEqual(result["pending"], ["复测晚期活动"])
        self.report.unlink()
        self.decision["work_items"] = [dict(action="从两轮已有尖峰复算发放分布。", status="pending")]
        self.assertEqual(self.check()["pending"], ["从两轮已有尖峰复算发放分布。"])

    def test_absent_report_completed_test_and_hypothetical_extension(self):
        self.assertFalse(self.check()["errors"])
        self.plan["review"]["independent_goal"] = "test_prediction"
        self.report.write_text("冻结后在预定窗口内比较了两种条件，结果未支持原预测。结论仅适用于本网络。"
            "若要推广到临床人群，仍需招募新的患者队列。\n\n"
            "| 步骤 | 依据与仍需完成的内容 |\n|---|---|\n| 统计 | 已按每个细胞复算峰值。 |", encoding="utf-8")
        self.completion["scientific_checks"] = [dict(id="negative", status="complete", disposition="inconclusive",
            next_action="Report the failed prediction and retain the reserved data as already examined.")]
        self.assertFalse(any(self.check().values()), self.check())

    def test_a_required_cross_animal_test_is_not_an_optional_new_cohort(self):
        self.plan["review"]["questions"] = [dict(id="generalize", required=True, text="检验模型能否跨动物泛化。")]
        action = "跨动物验证仍需新增独立队列"
        self.report.write_text(action + "。", encoding="utf-8")
        self.assertEqual(self.check()["pending"], [action])
        self.assertEqual(self.check()["needs_data"], [action])
        self.decision["work_items"] = [dict(action=action, status="out_of_scope",
            scope_quote="计算这一个十细胞网络的峰值。", reason="独立队列需要采集更多动物。")]
        result = self.check()
        self.assertEqual(result["pending"], [action])
        self.assertTrue(result["errors"])
        self.plan["review"]["questions"] = []
        self.assertFalse(self.check()["errors"])
        self.assertEqual(self.check()["resolved"][0]["status"], "out_of_scope")
        self.report.unlink()
        self.decision["work_items"] = [dict(action=action, status="pending"),
            dict(action="在现有记录中复算窗口均值", status="pending")]
        self.assertEqual(len(self.check()["pending"]), 2)
        self.assertEqual(self.check()["needs_data"], [action])

    def test_scope_note_cannot_excuse_existing_data_or_quote_an_unrelated_word(self):
        action = "可利用已有记录核对各剂量对照"
        self.report.write_text(action + "。", encoding="utf-8")
        item = dict(action=action, status="out_of_scope", scope_quote="计算这一个十细胞网络的峰值。",
                    reason="拟在新的临床队列重新采样。")
        self.decision["work_items"] = [item]
        self.assertTrue(self.check()["errors"])
        self.assertEqual(self.check()["pending"], [action])
        item.update(action="另行招募新的临床队列", scope_quote="峰值")
        self.assertTrue(self.check()["errors"])
        self.assertFalse(self.check()["resolved"])
        self.plan["mode"] = "review"
        self.plan["review"]["delivery_profile"] = "scoped"
        self.assertFalse(any(self.check().values()))

    def simulation(self, name, values):
        ref = begin_run(self.root, name, stage="simulation", config={}, model_version="v1", code_refs=[TEST_CODE],
                        environment=dict(python=sys.version), command=["python", TEST_CODE], working_directory=self.root)
        csv_ref = name + "/trace.csv"
        (self.root / csv_ref).write_text("window,signal\n" + "\n".join(f"late,{v}" for v in values), encoding="utf-8")
        return ref, finish_run(self.root, ref, [csv_ref]), csv_ref

    def test_quantitative_closure_requires_the_adopted_run_and_a_reproducible_reading(self):
        (self.root / TEST_CODE).write_bytes(Path(__file__).read_bytes())
        old, first, old_csv = self.simulation("first", [10, 12])
        ref, final, data = self.simulation("adopted", [3, 5])
        self.analysis["runs"] = [dict(record=old, run_id=first["run_id"]), dict(record=ref, run_id=final["run_id"])]
        self.completion["iterations"] = [dict(role="initial", run_ref=old), dict(role="final", run_ref=ref)]
        base = dict(action="按已存记录重新计算晚窗平均信号", status="completed")
        source = dict(run_ref=ref, csv_ref=data, where={"window": "late"}, operation="mean", column="signal", value=4)
        self.decision["work_items"] = [dict(base, reading=source)]
        self.assertEqual(self.check()["resolved"][0]["reading"], source)
        for changes in (dict(run_ref=old, csv_ref=old_csv, value=11), dict(csv_ref="docs/note.md"),
                        dict(value=1), dict(where={"window": "early"})):
            with self.subTest(changes=changes):
                (self.root / "docs/note.md").write_text("已复算，均值 4。", encoding="utf-8")
                self.decision["work_items"] = [dict(base, reading=dict(source, **changes))]
                verdict = self.check()
                self.assertFalse(verdict["resolved"])
                self.assertTrue(verdict["errors"])
        self.decision["work_items"] = [dict(base, reading=source)]
        self.decision["next_action"] = base["action"] + "。"
        verdict = self.check()
        self.assertTrue(verdict["errors"])
        self.assertEqual(verdict["resolved"][0]["reading"]["value"], 4)


TEST_CODE = "simulate.py"

if __name__ == "__main__":
    unittest.main()
