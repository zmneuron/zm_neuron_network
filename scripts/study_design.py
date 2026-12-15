"""Check the recorded design decisions behind scientific model selection."""
from __future__ import annotations

from pathlib import Path, PureWindowsPath

from check_records import local, require


ROLES = ("baseline", "adverse", "regulation")
CORE_TOPICS = {"scientific_question", "model", "control", "readout"}
MATERIAL_TOPICS = {"material_state", "scope", "resources"}
MATERIAL_KINDS = {"protocol", "manuscript", "observations", "summary"}
OPEN_ANSWERS = {"待定", "待补", "待确认", "未确定", "未解决", "tbd", "todo", "pending"}


def filled(value):
    return isinstance(value, str) and bool(value.strip())


def primary_readouts(choice):
    """Bind a planned report value to its column and experimental stratum."""
    if "primary_readouts" not in choice:
        return {}
    rows = choice["primary_readouts"]
    require(isinstance(rows, dict) and rows, "请登记已确定的主要读数与取数位置")
    for claim_id, source in rows.items():
        require(filled(claim_id) and isinstance(source, dict)
                and set(source) == {"csv_ref", "column", "where", "operation"}
                and all(filled(source[key]) for key in ("csv_ref", "column"))
                and source["operation"] in {"first", "mean", "median", "sum", "min", "max", "zero_fraction"}
                and isinstance(source["where"], dict)
                and all(filled(k) and filled(v) for k, v in source["where"].items()),
                "主要数值请注明表、指标列、条件选择和标量算法，行选择使用实际表内文字")
        ref = source["csv_ref"]
        path = PureWindowsPath(ref)
        require(not path.anchor and ".." not in path.parts and "#" not in ref
                and path.suffix.casefold() == ".csv", "主要读数须指向工程内的 CSV 表")
    return rows


def study_component_roles(review):
    """Determine the biological components from the agreed regulation scope."""
    design = review["study_design"]
    entry = design.get("entry", "question")
    require(entry in {"question", "materials"}, "请注明从科学问题或实验材料进入研究设计")
    components = review.get("model_components")
    require(isinstance(components, list) and all(isinstance(k, str) for k in components)
            and len(set(components)) == len(components) and set(components) <= set(ROLES),
            "请逐一登记模型实际包含的部分")
    mode = review.get("regulation", {}).get("mode")
    require(mode in {"not_requested", "scoped", "implementation"}, "请按本次委托登记调控范围")
    if mode in {"not_requested", "scoped"}:
        require("baseline" in components and "regulation" not in components,
                "请保留实际参照条件；实施调控时须登记完整调控研究")
    else:
        require(set(components) == set(ROLES), "完整调控研究须保留基线、负面影响和调控三个组成部分")
    return tuple(role for role in ROLES if role in components)


def study_conditions(root, review):
    """Validate the same scope and condition identities at design and delivery."""
    components = study_component_roles(review)
    scope = review.get("regulation", {})
    if scope.get("mode") in {"not_requested", "scoped"}:
        require(filled(scope.get("reason")), "请写明本轮研究范围的依据")
        local(root, scope.get("source_ref"))
    conditions = review["study_design"].get("conditions")
    require(isinstance(conditions, dict) and set(conditions) <= set(ROLES)
            and all(filled(conditions.get(role)) for role in components)
            and all(value == "" for role, value in conditions.items() if role not in components),
            "为每个适用部分登记一个实际条件，未采用部分可省略或留空")
    active = {role: conditions[role] for role in components}
    require(len({value.strip() for value in active.values()}) == len(active),
            "为每个适用部分登记一个可区别的实际条件标识")
    return active


def check_material_intake(root, review):
    design = review["study_design"]
    intake = design.get("material_intake")
    require(isinstance(intake, dict), "材料选模须登记材料、出处和已选方向")
    kinds = intake.get("kinds")
    require(isinstance(kinds, list) and kinds and all(isinstance(kind, str) and kind in MATERIAL_KINDS for kind in kinds)
            and len(kinds) == len(set(kinds)), "请按实际材料登记方案、文稿、逐对象数据或汇总结果")
    local(root, intake.get("inventory_ref"))
    require(intake.get("selected_by") in {"user", "delegated"}, "正式构建前须有研究者选择或明确委托的方向")
    local(root, intake.get("selection_ref"))


def check_study_design(root, plan):
    report = dict(status="incomplete", resolved=0, applicable=0, open_decisions=[], stages={}, issues=[])
    try:
        version = plan.get("schema_version", 1)
        require(type(version) is int and version in (1, 2), "不支持的任务计划版本")
        review = plan.get("review", {})
        if version == 1 and "study_design" not in review:
            return dict(report, status="previous_protocol")
        require(plan.get("review_contract") == "zm-neuron-review/2", "新设计须使用当前研究复核约定")
        require(type(review.get("final_model_requested", False)) is bool, "是否要求最终模型须明确为 true 或 false")
        if review.get("delivery_profile") == "scoped" and review.get("final_model_requested") is not True:
            require(filled(review.get("delivery_scope_reason")), "说明本次限定交付的实际范围")
            local(root, review.get("delivery_scope_ref"))
            return dict(report, status="scoped")
        require(review.get("delivery_profile", "full_model") == "full_model", "完整研究须按完整模型交付")
        design = review.get("study_design")
        require(isinstance(design, dict), "缺少科学提问与模型选择记录 review.study_design")
        require(design.get("tier") in {"exploratory", "standard", "precise"}, "请登记本研究已采用的建模档位")
        material_led = design.get("entry") == "materials"
        core_topics = CORE_TOPICS | MATERIAL_TOPICS if material_led else CORE_TOPICS
        if material_led:
            check_material_intake(root, review)
        else:
            require(design.get("material_intake") is None, "已登记实验材料，请使用材料选模入口")
        records = review.get("questions", [])
        require(isinstance(records, list), "请逐项登记科学问题")
        seen_questions = set()
        for question in records:
            require(isinstance(question, dict) and filled(question.get("id"))
                    and type(question.get("required")) is bool, "科学问题缺少标识或是否必答的明确记录")
            qid = question["id"]
            require(qid == qid.strip() and qid not in seen_questions, f"科学问题标识重复或含首尾空格 {qid}")
            seen_questions.add(qid)
        questions = {q["id"] for q in records if q["required"]}
        require(bool(questions), "至少登记一个需回答的主科学问题")
        rows = design.get("decisions")
        require(isinstance(rows, list) and rows, "列出本阶段真正影响研究的适用决定")
        report["applicable"] = len(rows)
        ids, prompts, topics = set(), set(), set()
        critical_open = []
        for row in rows:
            require(isinstance(row, dict), "设计决定必须包含问题和依据")
            identity, prompt, topic = (row.get(k) for k in ("id", "prompt", "topic"))
            require(filled(identity) and identity == identity.strip() and identity not in ids and filled(prompt),
                    "请给每项设计决定唯一编号，并写明要解决的问题")
            normalized = "".join(prompt.casefold().split())
            require(normalized not in prompts, f"同一决定被重复计数 {identity}")
            require(filled(topic) and topic == topic.strip() and row.get("question_id") in questions and type(row.get("critical")) is bool,
                    f"请说明决定 {identity} 的主题、主问题和重要性")
            ids.add(identity)
            prompts.add(normalized)
            topics.add(topic)
            stage = row.get("stage", "研究设计")
            require(filled(stage) and stage == stage.strip(), f"请注明决定 {identity} 所属的研究阶段")
            counts = report["stages"].setdefault(stage, {"resolved": 0, "applicable": 0})
            counts["applicable"] += 1
            answer = row.get("answer")
            resolved = (filled(answer) and answer.strip().casefold() not in OPEN_ANSWERS
                        and filled(row.get("source_ref")))
            if resolved:
                try:
                    local(root, row["source_ref"])
                except (ValueError, OSError):
                    resolved = False
                    report["issues"].append(f"{identity} 的出处无法打开，请引用项目内保存论文或研究者决定的记录")
            if resolved:
                report["resolved"] += 1
                counts["resolved"] += 1
            else:
                report["open_decisions"].append(identity)
                if topic in core_topics or row["critical"]:
                    critical_open.append(identity)
        total = len(rows)
        report["coverage_percent"] = round(100 * report["resolved"] / total, 2)
        for stage, counts in report["stages"].items():
            known, applicable = counts["resolved"], counts["applicable"]
            counts["coverage_percent"] = round(100 * known / applicable, 2)
            if 100 * known < 95 * applicable:
                report["issues"].append(f"{stage}有依据的决定为 {known}/{applicable}，请补查未决项的依据，仅就需要研究者选择的事项提问")
        if critical_open:
            report["issues"].append("尚未解决的关键决定 " + ", ".join(critical_open))
        if core_topics - topics:
            report["issues"].append("缺少必要的研究设计决定 " + ", ".join(sorted(core_topics - topics)))
        choices = design.get("model_choices")
        registration = design.get("readout_registration")
        require(registration in (None, "per_question"), "主读数登记方式无效")
        require(isinstance(choices, list), "请逐题登记科学选模依据")
        seen, readouts = set(), {}
        project = Path(root).resolve()
        for choice in choices:
            require(isinstance(choice, dict), "模型选择必须指向一个主科学问题")
            qid = choice.get("question_id")
            require(qid in questions and qid not in seen, "模型选择所指主问题无效或重复")
            seen.add(qid)
            primary = primary_readouts(choice)
            for claim_id, source in primary.items():
                require((project / source["csv_ref"]).resolve().is_relative_to(project),
                        f"{qid} 的主要读数超出工程目录")
                require(readouts.setdefault(claim_id, source) == source,
                        f"不同问题为同一结论 {claim_id} 登记了不同的主要读数")
            if registration == "per_question" and not primary:
                method = choice.get("non_scalar_readout", {})
                require(isinstance(method, dict) and method.get("kind") in {"trajectory", "distribution", "other"}
                        and filled(method.get("description")) and filled(method.get("method_ref")),
                        f"{qid} 须登记主要数值，或说明非标量读数与原比较方法")
                local(root, method["method_ref"])
            if not all(filled(choice.get(k)) for k in ("selected", "alternative", "observable", "reason", "source_ref")):
                report["issues"].append(f"{qid} 缺少采用模型、备选或固定复现的边界、判别读数、选择理由或资料")
                continue
            require(choice["selected"].strip().casefold() != choice["alternative"].strip().casefold(),
                    f"{qid} 的备选与采用模型相同")
            try:
                local(root, choice["source_ref"])
            except (ValueError, OSError):
                report["issues"].append(f"{qid} 的选模出处须指向项目内已保存的文献或方法记录")
        if questions - seen:
            report["issues"].append("缺少选模依据的主问题 " + ", ".join(sorted(questions - seen)))
        study_conditions(root, review)
        if not report["issues"]:
            report["status"] = "ready"
    except (ValueError, KeyError, TypeError, OSError, AttributeError) as error:
        report["issues"].append(str(error))
    return report
