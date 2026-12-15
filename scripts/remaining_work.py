"""Identify scientific work the author still proposes in a current full-model draft."""
from __future__ import annotations

import csv
import json
import re
from pathlib import Path

from check_records import finite, fingerprint, local, read, require, same_readout, verify_run
from delivery_response import _visible
from reader_report import ReaderHTML


def _rx(pattern):
    return re.compile(pattern, re.IGNORECASE)


# Recognize an intended action plus its timing or context. No section title
# or word in a statement of limitations by itself establishes unfinished work.
_ACTION = _rx(
    r"复算|重算|补算|复查|重做|重跑|复测|补做|重分析|运行|积分|再算|计算|估计|量化|统计|"
    r"比[较对]|配对|对齐|分层|汇总|归一化|复核|核实|核对|检查|诊断|排查|定位|提取|"
    r"评[估价]|检验|验证|确认|分析|校准|校正|标定|修[正复改订]|调整|纠正|优化|拟合|"
    r"搜索|尝试|筛选|扫描|校验|重复|补[充齐]|测[量定试]|采集|降低|调低|改用|引入|"
    r"\b(?:re[- ]?(?:analy[sz]|evaluat|comput|calculat|assess|estimat|test|check|run|fit)|"
    r"comput|calculat|compar|quantif|evaluat|assess|correct|adjust|analy[sz]|aggregat|"
    r"stratif|estimat|measur|diagnos|optimi[sz]|collect|perform|validat|examin|"
    r"implement|verif|check|test|run|fit|repeat|extract|rescor|audit|align|pool|sample|constrain|try)\w*")
_ONWARD = _rx(
    r"下一(?:步|项|轮|批)|后续(?:工作|分析|应|需|将|建议)|待办|待做|接下来|未完成(?:的)?(?:工作|分析)|"
    r"\b(?:next (?:step|action|analysis|round)|follow[- ]up work|work remaining|to[- ]do|pending tasks?)\b")
_NEED = _rx(
    r"仍[须需待要]|还[须需要待]|尚[须需待]|有待|亟[需待]|待(?:补|复|重|检|核|验|比|评|算|测|查|确认|执行)|"
    r"需要|须(?:要|先)?|必须|应当|应该|(?<![响反对适效感呼顺相不])应(?=先|再|用|按|将|对|在|通过|从|增|补|重|复|检|修|比|构|调|测|核|计|尝|评|估|完成)|"
    r"尚未|还未|仍未|仍可|可先|优先|建议|应予|有必要|宜(?:先|将|在|按|补|比较)|"
    r"\b(?:must|should|still (?:need\w*|require\w*|await\w*)|needs? to|requires?|remains? to be|"
    r"has yet to|have yet to|yet to be|not yet|pending|recommend\w*|we will|we plan to)\b")
_POSSIBLE = _rx(
    r"可(?:以|用|从|按|再|通过|据|利|重|补|复|核|估|计|比较|检验|评估|考虑|将|做|先|直接|在)|值得|可行的|"
    r"\b(?:could|can|might|consider|would be (?:worth|useful))\b")
_CONDITIONAL = _rx(r"如果|如需|如要|如能|若|假如|倘若|视.{0,12}而定|\b(?:if|depending on)\b")
_AVAILABLE = _rx(
    r"(?:已有|现有|现存|已(?:经)?(?:保存|采集|记录|生成)|当前|本轮|原始)(?:的)?[^，。；\n]{0,12}"
    r"(?:数据|记录|读数|输出|结果|样本|试次|轨迹|曲线|仿真|尖峰|脉冲|时序|队列|表)|无需(?:再)?(?:增加|新增|追加|重新)(?:仿真|数据|采集)|"
    r"\b(?:existing|already (?:recorded|available|collected|saved)|available|current|saved|raw)\s+(?:\w+\s+){0,2}"
    r"(?:data\w*|record\w*|outputs?|traces?|samples?|observations?|runs?|files?|cohorts?)\b")
_EXTERNAL = _rx(
    r"(?:另(?:行|立|一项)|单独的|未来(?:的)?|后续新)(?:授权|立项|课题|研究|试验|实验)|"
    r"(?:新增|新(?:的)?|外部|独立的?)(?:的)?[^，。；]{0,9}(?:患者|受试者|队列|临床试验|动物实验|采集|实测记录|生物样本)|"
    r"(?:扩大|扩展|推广|外推)到(?:真实|临床|患者|人群)|(?:重新|另行)(?:招募|采集)|(?:若|如果).{0,10}接入真实数据|"
    r"\b(?:separate (?:real |clinical )?(?:project|study|experiment)|new (?:authorized round|(?:clinical |patient |independent )?cohort|participants|acquisition)|"
    r"(?:external|prospective) (?:clinical |patient )?cohort|newly recruited|new authorization|future (?:clinical |prospective )?stud(?:y|ies))\b")
_SCOPE = _rx(r"范围(?:外|以外|之外)|超出|不在.{0,10}范围|不(?:开展|包含|包括|涉及|纳入)|仅(?:限|做|使用)|只(?:研究|讨论|分析|采用)|另行|"
             r"\b(?:only|exclude\w*|outside|out of scope|limited to|separate (?:study|project))\b")
_NEGATED = _rx(r"无需|无须|不需(?:要)?|不必|不用|不再|不应|不宜|没有必要|"
               r"\b(?:no (?:further|additional|need)|need not|does not (?:need|require)|do not|not necessary)\b")
_FINISHED = _rx(r"(?:已(?:经)?|此前已)(?:(?:用|由|按|在|经).{1,15})?(?:复算|计算|比较|检查|核实|确认|完成|得到|给出|检验)|"
                r"(?:本文|本轮|本研究).{0,16}(?:已完成|完成了|完成[）)])|\b(?:(?:already|was|have|has been|were) (?:recomputed|compared|completed|assessed|checked|examined|computed|performed)|completed)\b")
_ARCHIVE = _rx(r"保存|归档|留存|保留|据实报告|如实报告|整理.{0,8}(?:图文|报告)|写入.{0,8}报告|"
               r"\b(?:sav\w*|archiv\w*|retain\w*|report|document|present the results)\b")
_MARKER = re.compile(r"^\s*(?:#{1,6}\s+|[-+*]\s+|[0-9]+[.、)]\s*)")
_END = re.compile(r"[。；;！？!?]+|\.(?=\s|$)")
_TURN = _rx(r"[,，]\s*(?=(?:但|不过|然而|but\b|however\b))")
_BAD_RECORD = (OSError, UnicodeError, ValueError, TypeError, KeyError, IndexError, AttributeError, csv.Error, OverflowError)


def _present_data(sentence):
    data = _AVAILABLE.search(sentence)
    return bool(data and not re.search(r"尚?(?:缺乏|缺少|不足以|不足|未包含|无法|不能|并不能)|"
        r"\b(?:are|were|is) (?:insufficient|unavailable)|\bdo not (?:allow|contain)\b", sentence[data.end():data.end()+24], re.I))


_LEVELS = (
    _rx(r"跨(?:动物|个体|被试|受试者)|独立动物|across (?:animals|subjects)|between[- ](?:animal|subject)|cross[- ](?:subject|animal)"),
    _rx(r"患者|临床|队列|人群|受试者|\b(?:patients?|clinical|cohorts?|participants?)\b"),
    _rx(r"独立.{0,6}(?:实测|生物记录|生物样本)|留出实测|independent.{0,12}(?:biological|empirical|recordings)"),
)
_NEEDS_RECORDS = _rx(
    r"(?:仍需|还需|尚需|需要|须|缺少|缺乏|等待|取得|获取|新增|招募|采集|收集|补采).{0,15}"
    r"(?:新(?:增|的)?|另外|独立|外部).{0,8}(?:患者|受试者|队列|动物|生物样本|实测|临床记录)|"
    r"(?:另行|重新)(?:采集|招募).{0,12}(?:患者|受试者|队列|动物|生物样本|实测)|"
    r"\b(?:need\w*|requir\w*|obtain\w*|acquir\w*|recruit\w*|collect\w*|await\w*)\b.{0,35}"
    r"\b(?:new|independent|external)\b.{0,20}\b(?:cohort|participants?|patients?|biological samples?|recordings?)\b")


def _scope_clauses(plan):
    review = plan.get("review", {})
    entries = [review.get("objective") or {}, *plan.get("requirements", []), *review.get("questions", [])]
    return [p for r in entries if r.get("required", True) for p in
            re.split(r"[。，；;,!?！？]|\.\s", r.get("text") or r.get("description") or "") if p.strip()]


def _external_work(sentence, scope):
    """Distinguish a prespecified transfer test from proposals for a different population."""
    levels = [level for level in _LEVELS if level.search(sentence)]
    for clause in scope:
        if (any(level.search(clause) for level in levels)
                and re.search(r"检验|确认|验证|比较|评估|评价|泛化|推广|收集|\b(?:test|validat|compar|evaluat|assess|collect|generaliz)\w*", clause, re.I)
                and not re.search(r"不(?:作|做|开展|要求|包括|纳入|检验|涉及|推广|作出|提供)|不能|无关|超出|"
                                  r"\b(?:no|not|exclude\w*|outside)\b", clause, re.I)):
            return "pending"
    if (re.search(r"另行|另立|新课题|若要|如要|若将|如需|若.{0,8}接入|推广到|外推到|"
                  r"separate |new authoriz|future stud|\bif\b", sentence, re.I)
            or any(re.search(r"合成|纯软件|仅.{0,8}仿真|synthetic|software[- ]only", part, re.I) for part in scope)):
        return None
    return "unclassified"


def _key(text):
    return re.sub(r"\s+", "", _MARKER.sub("", text).strip(" \t\n\r。；;.!！？?*")).casefold()


def _sentences(text):
    """Join wrapped paragraphs. Imperatives under an action heading inherit that context."""
    section = False
    paragraph = []
    lines = _visible(text).replace("**", "").splitlines()
    for i, raw in enumerate([*lines, ""]):
        line = raw.strip()
        heading = re.match(r"^#{1,6}\s+", line)
        row = line.startswith("|")
        if not line or heading or row or _MARKER.match(line):
            if paragraph:
                yield " ".join(paragraph), section
                paragraph.clear()
        if heading:
            section = bool(_ONWARD.search(line))
            line = line[heading.end():]
            if section and (_ONWARD.fullmatch(line.strip(" ：:")) or line.strip(" ：:") in {"下一步工作", "下一项工作"}):
                continue
        if row:
            if re.fullmatch(r"[\s|:-]+", line) or (i+1 < len(lines) and re.fullmatch(r"[\s|:-]+", lines[i+1])):
                continue
            yield line.strip("| "), section
        elif line:
            paragraph.append(_MARKER.sub("", line))


def _classification(sentence, scope=(), *, action_field=False, action_section=False):
    action = _ACTION.search(sentence)
    need = _NEED.search(sentence)
    onward = _ONWARD.search(sentence)
    possible = _POSSIBLE.search(sentence)
    explicit = bool(action_field or action_section or need or onward)
    available = _present_data(sentence)
    if not action_field and not onward and not action_section and (
            re.match(r"(?:但)?(?:须|需要|需)(?:说明|指出|注意)[，,:：]", sentence)
            or re.search(r"(?:待检验|待验证)的(?:假设|有效系数)", sentence)
            or re.search(r"(?:复算|重算|核对|检查).{0,20}(?:一致|相符|吻合)$", sentence)):
        return None
    finished = _FINISHED.search(sentence)
    if finished and (not (need or onward) or finished.start() > (need or onward).start()):
        return None
    negated = _NEGATED.search(sentence)
    if negated and not (available and possible) and not (need and need.start() > negated.end()):
        if not (action and action.start() < negated.start() and (explicit or possible)):
            return None
    archive = _ARCHIVE.search(sentence)
    if archive and not (action and (available and possible or need and need.start() > archive.end() or
            any(_ACTION.search(p) for p in re.split(r"[,，]|然后|以及|并|\band\b|\bthen\b", sentence[archive.end():], flags=re.I)[1:]))):
        return None
    if _EXTERNAL.search(sentence) and not available:
        return _external_work(sentence, scope) if action_field or action and (explicit or possible) else None
    if re.search(r"(?:仅在|只有在|待|等到).{0,20}(?:范围改[变动]|另行授权|任务恢复)|"
                 r"\bonly (?:if|after|when).{0,30}(?:scope changes|authorized|authorization)\b", sentence, re.I) and not available:
        return None
    if not action:
        if re.search(r"限于|局限|仅支持|只能说明|不能据此|尚不支持|未支持|"
                     r"\b(?:limited to|limitation|not supported|only supports|inconclusive|negative result)\b", sentence, re.I):
            return None
        return "unclassified" if action_field or onward or action_section else None
    if _SCOPE.search(sentence) and not available and not (need or onward):
        return "unclassified" if action_field else None
    if _CONDITIONAL.search(sentence) and not (available and (need or possible)):
        return "unclassified" if explicit or possible else None
    reanalysis = re.match(r"(?:用|从|利用|按|依据|根据|对|直接从|重新|补算|分层|复算)|(?:recompute|reanaly[sz]e|recheck|repeat)\b",
                          sentence, re.I)
    if explicit or (available and (possible or reanalysis)):
        return "pending"
    if possible and re.search(r"可考虑|值得|could|might|consider", sentence, re.I):
        return "unclassified"
    return None


def _drafts(root, plan, analysis, *, read_reports, pause_verified):
    completion = analysis.get("completion_review", {})
    delivery = completion.get("delivery") or {}
    if read_reports:
        reader = completion.get("reader_report") or {}
        refs = (analysis.get("report"), delivery.get("report_ref"), reader.get("markdown"), reader.get("html"))
        for ref in dict.fromkeys(v for v in refs if v) or ["docs/results.md"]:
            path = (root / ref.split("#", 1)[0]).resolve()
            require(path.is_relative_to(root), "报告路径在工程外：" + ref)
            if path.is_file():
                content = path.read_text(encoding="utf-8-sig")
                if path.suffix.lower() in {".html", ".htm"}:
                    doc = ReaderHTML()
                    doc.feed(content)
                    content = "".join(doc.texts).replace("\n", "\n\n")
                yield ref, content, False
    yield "delivery.response_text", delivery.get("response_text"), False
    for part in delivery.get("parts", []):
        for field in ("report_excerpt", "response_excerpt"):
            yield f"delivery.{part.get('kind', '')}.{field}", part.get(field), False
    plans = {c["id"]: c for c in plan.get("review", {}).get("scientific_checks", [])}
    for row in completion.get("scientific_checks", []):
        label = "scientific_checks." + row["id"]
        yield label + ".next_action", row.get("next_action"), True
        minimum = row.get("minimum_comparison")
        if not minimum and row.get("disposition") in {"unresolved", "conditional", "inconclusive"}:
            minimum = plans.get(row["id"], {}).get("minimum_comparison")
        yield label + ".minimum_comparison", minimum, True
    if not pause_verified:
        yield "decision.next_action", (completion.get("decision") or {}).get("next_action"), True


def _anchors(analysis):
    completion = analysis.get("completion_review") or {}
    refs = {r["run_ref"] for r in completion.get("iterations", []) if r.get("role") == "final"}
    selected = (completion.get("final_model") or {}).get("run_ref")
    if selected:
        refs.add(selected)
    if not refs:
        refs.update(completion.get("axes", {}).get("execution", {}).get("run_refs", []))
    return refs


def _supported_run(root, plan, analysis, ref):
    record = verify_run(root, ref)
    for field in ("model_version", "plan_id"):
        if plan.get(field):
            require(analysis.get(field) == plan[field], "结果所属的任务或模型版本不同")
    require(record["model_version"] == analysis.get("model_version"), "读数来自其他模型版本")
    context = record.get("review_context")
    if context:
        require(context["plan_id"] == analysis.get("plan_id"), "运行属于另一项研究")
    anchors = _anchors(analysis)
    parents = {p["record"] for p in record["parents"]}
    if record["stage"] == "simulation":
        require(ref in anchors, "读数没有对应当前采用的运行：" + ref)
    else:
        declared = {r["record"] for r in analysis.get("runs", [])}
        declared.update(r["analysis_run_ref"] for r in analysis.get("completion_review", {}).get("comparisons", [])
                        if r.get("analysis_run_ref") and not r.get("historical"))
        require(record["stage"] == "analysis" and ref in declared and parents & anchors,
                "分析输出没有对应当前采用的仿真：" + ref)
    return record


def _reading(root, plan, analysis, source):
    from measurements import verify_claim as _claim
    require(isinstance(source, dict) and source.get("operation") and finite(source.get("value")), "须给出具体的原始取数方法和实测值")
    record = _supported_run(root, plan, analysis, source.get("run_ref"))
    path = local(root, source.get("csv_ref"))
    require(path.suffix.lower() == ".csv" and source["csv_ref"] in record["output_sha256"], "取数表须为所指运行实际产生的 CSV")
    require(source["operation"] == "count" or source.get("column"), "须指明实际取数列")
    raw = {path}
    if record["stage"] == "analysis":
        raw = _analysis_inputs(root, plan, analysis, record)
    claim = dict(source, format=".15g", text=format(source["value"], ".15g") + (" " + source["unit"] if source.get("unit") else ""))
    _claim(root, claim, {path}, raw)
    return dict(source)


def _analysis_inputs(root, plan, analysis, record):
    """Adopted and control observations that were actual inputs to this analysis."""
    anchors = _anchors(analysis)
    completion = analysis["completion_review"]
    comparisons = {r["run_ref"] for r in completion.get("comparisons", [])}
    manifest = {r["record"]: r["run_id"] for r in analysis.get("runs", [])}
    raw = set()
    for link in record["parents"]:
        ref = link["record"]
        if ref not in anchors and not (ref in comparisons and manifest.get(ref) == link["run_id"]):
            continue
        # verify_run has checked the frozen parent record, including its inputs,
        # code, outputs and captured plan. Bind only bytes the analysis consumed.
        parent = read(local(root, ref))
        if ref not in anchors:
            context = parent.get("review_context") or {}
            if context.get("plan_id") != analysis["plan_id"]:
                continue
        raw.update(local(root, p) for p, digest in parent["output_sha256"].items()
                   if record["input_sha256"].get(p) == digest)
    return raw


def _formal_comparison(root, plan, analysis, item, comparisons):
    import calibration
    from measurements import csv_statistic as _csv_statistic
    from review_project import _target_content
    identity = item["comparison_id"]
    matching = [r for r in analysis.get("completion_review", {}).get("comparisons", []) if r.get("id") == identity]
    require(len(matching) == 1 and not matching[0].get("historical"), "须引用当前分析内的正式比较：" + str(identity))
    row = matching[0]
    run = _supported_run(root, plan, analysis, row["run_ref"])
    measurements = read(local(root, row["measurements_ref"]))
    measurements = measurements.get("measurements", measurements)
    if comparisons is None:
        targets = _target_content(root, row["targets_ref"])
        context = run.get("review_context") or {}
        capture = context.get("requirements_ref") or plan.get("review", {}).get("baseline_ref")
        if capture:
            require(row["targets_ref"] in read(local(root, capture)).get("criteria", {}), "所引比较未使用已登记的原判据")
        else:
            require(row["targets_ref"] in plan.get("review", {}).get("criteria_refs", []), "所引比较没有原判据")
        score = calibration.score_targets(targets, measurements, candidate_id=row["candidate_id"],
                    config=read(local(root, run["config_ref"])), data_role=row["data_role"], run_status=run["status"],
                    project_root=root, run_ref=row["run_ref"], targets_ref=row["targets_ref"], dataset_ids=row["dataset_ids"])
        require(score == read(local(root, row["score_ref"])), "正式比较的评分与当前观测不符")
    else:
        score = comparisons.get(identity, {})
        require(score.get("run_ref") == row["run_ref"] and not score.get("historical"), "不存在本轮已复算的同一比较")
    rows = [r for r in score.get("rows", []) if r["id"] == item["target_id"]] if "target_id" in item else [
        r for r in score.get("rows", []) if r.get("required")]
    require(rows and all(r.get("state") in {"passed", "unmet"} and finite(r.get("value")) for r in rows),
            "正式比较缺少已实际评价的读数")
    outputs = dict.fromkeys(run["output_sha256"], row["run_ref"])
    if row.get("analysis_run_ref"):
        extracted = _supported_run(root, plan, analysis, row["analysis_run_ref"])
        require(any(p["run_id"] == run["run_id"] for p in extracted["parents"]), "比较的取数分析来自其他仿真")
        outputs.update(dict.fromkeys(extracted["output_sha256"], row["analysis_run_ref"]))
    result = []
    for stat in rows:
        obs = measurements[stat["id"]]
        source = obs.get("source") or {}
        require(obs.get("status") == "observed" and obs.get("value") == stat["value"]
                and source.get("csv_ref") in outputs, "比较的数值没有对应实际运行输出")
        if comparisons is None:
            actual = _csv_statistic(root, source, {local(root, source["csv_ref"])})
            require(same_readout(actual, stat["value"]), "比较数值与原始读数不符")
        result.append(dict(source, target_id=stat["id"], run_ref=outputs[source["csv_ref"]], value=stat["value"]))
    return result


def verify_completed_item(root, plan, analysis, item, *, comparisons=None):
    """Verify one closure without reading any report, including a preserved prior round."""
    root = Path(root).resolve()
    require(item.get("status") == "completed" and isinstance(item.get("action"), str) and item["action"].strip(),
            "须注明已经完成的具体事项")
    require(("comparison_id" in item) != ("reading" in item), "须引用一项正式比较或注明一次可以复算的原始读数")
    if "reading" in item:
        return dict(item, reading=_reading(root, plan, analysis, item["reading"]))
    return dict(item, verified_readings=_formal_comparison(root, plan, analysis, item, comparisons))


def _scope_basis(root, plan, item):
    reason, quote = item.get("reason"), item.get("scope_quote")
    require(isinstance(reason, str) and reason.strip() and _key(reason) not in
            {_key(item["action"]), "范围外", "超出范围", "outofscope", "outside"},
            "须说明所提工作为何超出原任务")
    require(isinstance(quote, str) and quote.strip(), "须引用原任务对目标或范围的具体说明")
    review = plan.get("review", {})
    objective = review.get("objective") or {}
    entries = [objective, *plan.get("requirements", [])]
    texts = [r.get("text") or r.get("description") or "" for r in entries]
    texts.append(review.get("delivery_scope_reason") or "")
    if not any(quote in t for t in texts):
        refs = {r.get("source_ref") for r in entries} | {review.get("delivery_scope_ref")}
        ref = item.get("scope_ref") or objective.get("source_ref")
        require(ref and ref in refs, "范围依据须来自原计划登记的委托来源")
        path = local(root, ref)
        if review.get("baseline_ref"):
            saved = read(local(root, review["baseline_ref"]))
            recorded = saved.get("requirement_sources", {})
            if recorded:
                require(recorded.get(ref) == fingerprint(path), "范围来源与事前登记不一致")
        texts.append(path.read_text(encoding="utf-8-sig"))
    boundary = r"[。；;!?！？\n，,.]"
    words = quote.strip(" \t\r\n。；;!?！？，,.")
    complete = re.compile(r"(?:^|" + boundary + r")\s*" + re.escape(words) + r"\s*(?=$|" + boundary + ")")
    require(any(quote in t and complete.search(t) for t in texts),
        "须引用可核对的完整目标或具体范围条款，片段不足以说明差别")
    expansion = _EXTERNAL.search(item["action"] + " " + reason)
    require(expansion or _SCOPE.search(quote), "原目标与拟排除事项之间缺少具体范围差别")


def inspect_remaining_work(root, plan, analysis, *, comparisons=None, pause_verified=False, read_reports=True):
    """Return pending actions, ambiguous passages, and malformed dispositions."""
    from review_project import full_model_task
    root = Path(root).resolve()
    result = dict(pending=[], needs_data=[], unclassified=[], errors=[], resolved=[])
    if not analysis or not full_model_task(plan):
        return result
    candidates = {}
    scope = []
    try:
        scope = _scope_clauses(plan)
        drafts = _drafts(root, plan, analysis, read_reports=read_reports, pause_verified=pause_verified)
        for label, text, action_field in drafts:
            if not text:
                continue
            require(isinstance(text, str), label + " 须为文字")
            for paragraph, section in _sentences(text):
                for phrase in _END.split(paragraph):
                    for clause in _TURN.split(phrase):
                        clause = clause.strip()
                        if not clause:
                            continue
                        status = _classification(clause, scope, action_field=action_field, action_section=section)
                        key = _key(clause)
                        if status and (key not in candidates or status == "pending"):
                            candidates[key] = (clause, status)
    except _BAD_RECORD as exc:
        result["errors"].append(str(exc))
    items = (analysis.get("completion_review", {}).get("decision") or {}).get("work_items", [])
    if not isinstance(items, list):
        result["errors"].append("decision.work_items 须列出具体事项")
        items = []
    seen = set()
    pending_items = set()
    uses = set()
    for item in items:
        try:
            require(isinstance(item, dict) and isinstance(item.get("action"), str) and item["action"].strip(),
                    "工作事项缺少具体原句")
            action = item["action"]
            key = _key(action)
            require(key not in seen, "同一工作事项重复登记：" + action)
            seen.add(key)
            status = item.get("status")
            require(status in {"completed", "pending", "out_of_scope"}, "未知的工作事项状态：" + action)
            if status == "pending":
                candidates[key] = (action, "pending")
                pending_items.add(key)
            elif status == "completed":
                checked = verify_completed_item(root, plan, analysis, item, comparisons=comparisons)
                readings = checked.get("verified_readings", [checked.get("reading")])
                use = frozenset(json.dumps({k: v for k, v in r.items() if k not in {"value", "target_id", "text", "format"}},
                                           sort_keys=True, ensure_ascii=False) for r in readings)
                require(use not in uses, "不同事项仅引用了同一取数，请逐项说明原本要检验的读数")
                uses.add(use)
                result["resolved"].append(checked)
                if key in candidates and candidates[key][1] == "pending":
                    result["errors"].append("已核实所引读数，草稿仍将这一项写为待做，请按结果更正原句：" + action)
                candidates.pop(key, None)
            else:
                require(not _present_data(action) and _external_work(action, scope) != "pending",
                        "原题要求或现有数据可完成的工作仍须核实：" + action)
                _scope_basis(root, plan, item)
                result["resolved"].append(dict(item))
                candidates.pop(key, None)
        except _BAD_RECORD as exc:
            result["errors"].append(str(exc))
    for sentence, status in candidates.values():
        result[status].append(sentence)
        if status == "pending" and _NEEDS_RECORDS.search(sentence) and not _present_data(sentence):
            if _key(sentence) in pending_items or _external_work(sentence, scope) == "pending":
                result["needs_data"].append(sentence)
    return result
