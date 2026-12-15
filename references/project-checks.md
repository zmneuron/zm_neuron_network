# 本轮要求、实际检查与联合核对

用于完整构建方案和模型交付。讨论阶段不要求建立全部文件；仅调研不执行实施检查。原有要素、参数与输出工具继续负责各自内容，`check_project.py` 核对它们是否对应同一任务与当前模型。脚本均默认只读，不执行模型、公式字符串或来源代码。

用于选型的[探索小运行](workflow-checks.md#探索小运行与正式构建)先保存其真实范围、设置和产物，不要求先让最终网络通过联合检查。现有脚本没有“跳过完整性但仍通过”的探索模式，不新增这种标记。探索纳入正式模型时补齐实际对应及适用检查；正式方案与交付的要求保持不变。

## 在构建前登记本轮要求

从委托确定任务范围后再填模板。模板空项只用于起草。`review.regulation.mode` 按[调控范围](regulation-design.md)填 `not_requested`、`scoped` 或 `implementation`。未委托调控时记录理由与原要求出处，不引入干预比较。`review.simulation_budget` 只登记真实的资源约束，调用次数用 `simulator calls`，累计计算。本轮未定上限可保留 `null`，不能据此声称资源用尽。

将[任务模板](../assets/task_plan.json)填写为 `docs/task_plan.json`。它是对当前构建方法的结构化引用，不另写一份科学方案。先人工核对用户目标、主要输出及必需机制，再登记；工具不会从一段自然语言自动推导完整研究要求。

| 字段 | 含义 |
|---|---|
| `schema_version` | 新建计划使用整数 `2`。第 1 版按原约定检查，结果单列新版科学设计与中文图件尚未评价。 |
| `plan_id, model_version, catalog_version` | 当前方案、模型及清单版本。模块索引和当前分析使用相同标识；历史运行保留自己的来源。 |
| `mode` | `research/build/modify/reanalyze/audit`。只讨论无需完整任务文件；研究方案只用 `--phase plan`。 |
| `run_record_contract` | 新工程采用 `zm-neuron-run/1`，按[运行记录约定](versioning.md#运行记录与阶段衔接)生成解析配置与父/子运行记录；联合检查逐份核实。旧记录未声明时单列 `legacy_not_verified`，不冒充已验证，也不伪造历史补齐。 |
| `dynamics, state, state_reason` | `spiking/rate/static`；`resting/other/static`。选择默认静息态以外的状态时说明授权范围与理由。静态结构不填写虚构动力学。 |
| `features` | 已选择的 `spatial/lfp/plasticity/resting_spiking/resting_rate`；它们在清单目录中关联必须覆盖的事项。其他机制通过明确的事项登记，必要时扩充有版本的规则。 |
| `spec_ref, spec_sha256` | 当前完整构建方法及文件 SHA256（用于检查文件是否改变）。方法改动后核对要求，更新记录，不能只改校验值绕过审阅。 |
| `files` | 逐项表、模块索引、参数表、实际配置、实际实例导出、分析记录；`network` 可指向[网络数值检查说明](network-accuracy.md)。对使用 `zm-neuron-run/1` 的正式工程，需从实例记录或 `network.run_ref` 确认相同模型版本及本次运行的实际导出。不使用的可选路径删除字段，不能填写空路径后声称完成。 |
| `runtime_parameter_ids` | 本轮必须从实际对象核对的关键参数标识，在运行前确定。动态构建至少有一项；参数数量、适用对象及覆盖范围按研究需要确定，不能只挑已通过的参数。 |
| `requirements` | 每项包含唯一 `id`、具体 `description`、原要求或决定的 `source_ref`，以及 `item_ids,module_ids,parameter_ids,step_ids,result_ids` 数组。除不涉及具体参数时的 `parameter_ids` 外均非空。用简短出处和 `source_kind` 区分 `user`、`document_suggestion`、`assistant_choice`；文档建议说明是否采纳及理由，后来明确取舍优先，不复制整段私人聊天。这里登记本轮必需要求。 |
| `review_contract, review` | 新任务采用 `zm-neuron-review/2`，在同一计划中保存原目标、科学问题、必需完成项、数据用途、接受依据和适用技能文件；开始记录与恢复/交付核对见下节。不能只登记实现者容易完成的事项。 |

例如，要求计算 LFP 时将 `lfp` 加入 `features`，把相关详细事项与观测模块、参数、步骤和结果关联。不能遗漏该特征后称工具已自动确认用户目标；方案阶段的人工核对仍是必要工作。模块表中 `required_items` 保留这些事项及原因，联合检查确认没有漏登记或被改为不适用。各模块的 `parameter_ids,step_ids` 指向本项目实际条目，不生成独立的一套数值。

`analysis.json` 当前使用 `schema_version: 2`，增加 `plan_id,model_version`。旧格式仍可用于范围有限的输出检查；联合交付检查需要版本 2。修改任务保留完整清单，只重做受影响的检查；未受影响的记录要能证明其输入与代码未变。重分析保留模型方案及仿真来源，分析标识单独更新，原始数据不能因更新分析而重写。

## 科学提问、选模和结果图怎样登记

决定表中的 `prompt` 写需要解决的设计问题。材料、文献或已记录的委托能回答时，执行者直接填写答案与出处。只有答案依赖研究者尚未作出的取舍时才发问。

完整交付由执行者填写 `review.study_design`。`tier` 取 `exploratory`、`standard` 或 `precise`。`decisions` 每行保存 `id, question_id, topic, prompt, answer, source_ref, critical`，关联已登记的主问题，`source_ref` 指向项目内的资料或决策记录。科学问题、选模、对照、主读数四个主题分别用 `scientific_question, model, control, readout`。其他实际决定可自定主题，影响核心结果的标 `critical: true`。尚待回答时留空答案或出处，保留在分母中。不同阶段可另填 `stage`；分阶段分别达到 95%，也可直接查看每阶段的分子和分母。论文 DOI 和用户回答记入所引的项目文件；程序核对文件可打开，执行者核对其内容确实支持该决定。运行 `python scripts/check_project.py --project <工程> --phase plan`，查看 `checks.study_design` 中的实际分子、分母及尚待确定的事项。正式运行前保存本轮设计。已登记的非关键待定项可补入答案与出处。研究问题、采用模型或对照有实质修改时，按新一轮保留原始记录。[提问及 95% 的定义](interview.md#何时结束提问并进入实施)

材料选模时将 `review.study_design.entry` 设为 `materials`。在同一对象下填写 `material_intake`，用 `kinds` 列出实际材料（`protocol` 方案、`manuscript` 草稿或相近论文、`observations` 逐对象数据、`summary` 汇总），`inventory_ref` 指向项目内的材料说明，`selected_by` 填 `user` 或 `delegated`，`selection_ref` 指向选择或委托的记录；可共用同一方法文件。在原决定表补充适用的材料状态 `material_state`、研究范围 `scope` 和资源 `resources`，这三类取舍均需解决。单纯调研或前瞻方案仍可按原限定交付。常规新建使用模板中的 `question`，旧计划省略入口时按科学问题读取。新模板的调控模式留待按委托填写。已有记录的比较范围与采用依据沿用原约定。

`model_choices` 每个必答主问题一行，填写 `question_id, selected, alternative, observable, reason, source_ref`。`selected` 指实际采用的模型或模块，`alternative` 写明另一种可行表示，指定复现时写明原表示所限的解释，`observable` 是判别读数。`reason` 写出候选在什么条件下预期有何差异，以及为什么选用当前表示。在 `conditions` 将每个适用部分指向互异的真实条件。从科学问题或材料进入均按确认范围同步填写 `model_components`、`study_design.conditions` 和 `component_calibration`。完整调控保留 `baseline, adverse, regulation` 与 `implementation`。仅研究基线或基线及扰动时登记对应部分，`regulation.mode` 填 `not_requested` 或仅调研设计的 `scoped`，并填 `reason, source_ref`。参照部分使用真实条件名。多种正常刺激在原比较方案和条件变式中逐项登记，图中仍须能定位各实际输出；有实验刺激本身不意味着研究了病理或治疗。逐题选模的完整说明沿用方法表。模板中的 `component_calibration` 要按各条件的实际用途填写，承担定参的填 `targets`，其余用 `outside_calibration` 记下理由与来源；条件图本身不增加校准或补实验要求。明确限定的交付使用已有 `delivery_profile: scoped` 并保存用户限定范围的出处。

有已确定、可由标量表格复算的主读数时，在上述选模行的 `primary_readouts` 复用交付结论 ID，登记将来的取数表、列、条件和聚合算法。例如 `{"narrow_difference":{"csv_ref":"analysis/contrasts.csv","column":"mean_delta","where":{"metric":"slope_35_45","contrast":"fewer_minus_weaker"},"operation":"first"}}`。同一主张的区间端点可按各自列登记。支持 `first/mean/median/sum/zero_fraction`，条件按表中原文字填写。正式交付时结果段的 `question_groups[].claim_ids` 指向同一条可复算数值，程序核对出处并核对在报告和答复中的显示。新分析单列。轨迹、层级统计等使用原比较器，说明相应窗口与取数依据。旧工程保留原有登记，通过原判据与读数人工回查。

在 `analysis.json` 的 `completion_review.delivery.figure_roles` 填入模型图 `model_figure` 及每个已登记部分各自独立的图号。完整调控研究分别为 `baseline, adverse, regulation` 指定对应结果图。模型示意图单列，完整研究另交付至少 6 幅各有科学信息的实算结果图，按[完整交付要求](result-delivery.md)核对。模型图条目的 `model_overview` 用 `flow` 和 `modules` 列出图内实际标注，用 `contribution` 写图上具体创新或复现内容。每题沿用 `question_groups` 的结果图、数值和解释。结果图的 `design_ref` 可直接指向图件计划中的一条参考图阅读记录；同一节有多篇论文时用 `literature_figure` 指定 `paper, panel, comparison, reason`。同一运行且各条件共用一张表时，可用 `condition_measurements` 按条件引用既有 `comparison_id, measurement_id` 的数据行及列。图件实际显示为位图或轮廓文字时，在其 `visual_review` 中按导出文件记下 `file, sha256, labels, observation`，记录正常阅读尺寸下亲眼看到的中文标注与具体情况。每个结果图与每个主问题均须能回到已有运行和读数。[呈现与读图](literature-figures.md)

新模板的 `readout_registration: per_question` 要求每题落实取数方式。若主要比较使用完整轨迹、分布或其他无法用上述标量表达的读数，填 `non_scalar_readout`，用 `kind`（`trajectory/distribution/other`）、`description` 和 `method_ref` 引用已有的比较方法。设计冻结时一并保存。读数在每道题的回答或明确标明该题的小节中展示。报告与答复按完整数值、正负号及单位核对。条件的显示名可以翻译，作图使用的条件标识应能找到实际运行或该条件的取数行。

两个机制直接比较时，可以从汇总表按列读出均值和区间，并把每项的 `raw_calculation` 指向原始逐单位表。例如 `{"csv_ref":"results/paired.csv","column":"rate","unit":"Hz","unit_id":"network","arm":"condition","left":"fewer","right":"weaker","where":{"window":"rest"},"operation":"paired_ci95_low"}`。同一表用 `paired_mean`、`paired_ci95_low`、`paired_ci95_high` 分别复核均值和双侧配对 t 区间端点。可用 `expected_ids` 登记预定编号。一个单位只报告差值。

双侧 95% t 区间用同一组配对差值和自由度 `n−1` 计算。临界值由 `T²/(df+T²)` 服从的 Beta 分布反解，避免不同版本的逆 t 函数在末位产生不一致。历史结果若仅端点末位变化，先核对运行环境、纳入单位和配对差值，再由原始数据另存复算表。保留原表，不能改动原定容许范围或把不确定性当作数值舍入。

## 记录实际检查，不手工填写成功标签

模块和完成步骤的 `check_refs` 指向 JSON 检查记录。记录由本次实际执行的检查代码产生，包含：

```json
{
  "schema_version": 1,
  "check_id": "cell_response",
  "status": "passed",
  "command": "python tests/check_cell.py --run results/r1",
  "run_ref": "results/r1/run.json",
  "run_id": "r1",
  "model_version": "m1",
  "module_ids": ["cells"],
  "step_ids": ["cell_response"],
  "config_ref": "results/r1/config_used.json",
  "config_sha256": "由实际文件计算",
  "code_sha256": {"model/cells/dynamics.py": "由实际文件计算"},
  "data_sha256": {"results/r1/raw/voltage.csv": "由实际文件计算"},
  "metrics": [
    {"name": "response_error", "actual": 0.0, "expected": 0.0, "atol": 0.01, "unit": "mV"}
  ]
}
```

示例只说明字段，不提供通用生理阈值；实际值、容差与判定根据本轮协议填写。指标可用有限数值的 `actual/expected/rtol/atol`，或 `actual/bounds`；离散检查可用布尔 `actual/expected`。至少有一项实际指标。不能把有失败项的报告改写为 `passed`，工具也会根据保存值重新核对判定。

运行记录的 `run_id` 必须相同且 `status: completed`；构建或分析操作可有自己的真实运行记录，不冒充完整仿真。`code_sha256` 覆盖模块源码及依赖的自定义机制/导出代码，`data_sha256` 覆盖用于该检查的数据。一个模块的多份检查共同覆盖它声明的代码和结果。文件改变、配置不匹配、报告属于其他模块/步骤或判定失败时，原完成记录失效。

采用新运行约定时，检查脚本还会核对真实解析配置、已归档源码、输入、父记录及已完成输出；输出检查同样读取这些绑定。检查记录中 `config_ref` 是该次检查实际采用的配置，与被检查运行的产生配置各司其职；比较多个条件时不把它们都改成主配置的校验值。工具只验证所声明的关系，未登记的科学要求或实际依赖仍须按[科学约束](scientific-constraints.md)审查，`passed` 不证明机制成立。

校验值用于发现改变，不能替代可恢复源码，也不能证明记录真实。仍需检查命令、入口和数据来源；通用工具不会判断所有后端的函数是否真正被调用。按模块安排能体现实际作用的检查，如受控输入、机制关闭或方向/延迟响应；静态模块检查实际生成结构，不伪造时间轨迹。

## 联合检查与缺口报告

```text
python <skill_dir>/scripts/check_project.py --project <project> --phase plan
python <skill_dir>/scripts/check_project.py --project <project> --phase implemented
```

需要保存时加 `--output results/<run_id>/project_check.json`，只在已有目录中新建文件，不覆盖原记录。报告分开列出要素、参数/实例与输出检查，实测验证另行报告。计划阶段检查方法、要求和计划中的模块关系，不要求源码已存在；实施阶段读取实际记录、参数与输出。不因没有全文、原始数据或预算就将本轮必需要求改为可选。

旧工程缺少新格式时从实际记录补充可恢复内容。无法恢复的运行或检查明确未完成，不能为通过新工具补写从未发生的检查。独立交付时复制实际使用的检查脚本及其导入依赖；联合检查直接附上当时使用的 `scripts/` 目录及各项实际依赖，保留 `measurements.py` 与 `observation_sources.py` 等共用模块。清单检查还需同时保存原文副本与 `element-catalog.json`；以 `--checklist` 指向随工程保存的清单。采用网页导出时另保留 `build_viewer.py` 及对应的 `assets/progress_viewer.html`；自动打开还保留 `preview_viewer.py`。网页服务不作为科学检查通过的前置条件。

## 逐阶段回查与结束条件

采用[有限联合搜索](fit-recordings.md#有限组合怎样登记和核对)的工程在事前保存各独立参数档位、原始对照、排定组合和条件与重复。完整研究和指定的构建或修改任务通过[联合设计和实际运行核对](../scripts/joint_search.py)计算 `checks.joint_search`，给出原始组合数、剔除与未采样数、实际完成和待补任务。生理误差及独立检验由原校准与采用检查分别判定。

常规联合入口是 `python scripts/check_project.py --project <project> --phase implemented`。进入最终交付时用 `--phase delivery`。退出码 0、2、1 分别表示本次适用检查通过、已经核对但尚未完成、发现错误。可分别查看 `structure_status` 和 `completion_status`。完整模型交付看 `final_model_ready`，发送正文另看 `ready_to_send_final_model`。限定任务按原委托作答。

完整建模在转阶段、发现失配和准备交付时使用下表。顺查时从研究者原始委托出发，确认本步交给下一步的内容。倒查时另走一条能暴露共同错误的计算路径。例如，用逐细胞脉冲时刻和记录时长重算发放率，再与报告中的群体汇总相对照。重复阅读同一份汇总不能发现它共同使用的错误分母。

以“最终模型符合实测”为目的的新完整生物研究，保留 `independent_goal: require_support`。交付时同时查看 `final_model_ready` 和 `matches_real_data`。后者要求同一采用配置在各项必需开发指标上达标，并由冻结后、未参与选择的必需生物记录支持其预测。综合入口的 `checks.completion_review.checks.empirical_agreement` 列出校准状态、独立评价和采用运行，`final_evidence.empirical_evaluation` 给出评价的原始记录和具体目标。判定限于本次对象、条件、独立层级及预定误差。若原委托只要求检验一条可证伪的预测，可在运行前登记 `test_prediction`。有判别力的阴性可以回答这个问题；此时 `matches_real_data` 仍为假。旧协议、阶段结果和只读审查保留原用途，现有材料达不到这些条件时留待评价。

| 阶段 | 用什么判断这一步做实了 | 发现问题后实际做什么 |
|---|---|---|
| 问题与范围 | 从原委托能还原每条必需结论、所需比较、允许改动及总预算。 | 补查已有材料，沿用已定取舍，只有改变研究目标或授权的缺项才交给研究者。 |
| 解释与判别读数 | 为同一现象列出可区分的预测，指明哪次刺激、哪个时间窗和哪类记录能区分。 | 两种机制都能拟合均值时，保留二者，利用现有条件比较适应时程、条件差或逐细胞分布。资料确实不足时写出最有判别力的下一项测量。 |
| 方法与事前判据 | 从每条主张找到建模量、实测量及转换、统计单位、容许误差、数据用途和实际对照。 | 比较定义或观测转换有误，先修正协议。用过的结果转入开发记录，另留正式检验。 |
| 构建与运行 | 对影响预测的组件，用已知输入或匹配对照，核实实际送达、状态改变及下游读数。在所属运行的输出重算已登记的量。 | 输入置零而效应仍存在，先查输入通路、共同驱动、对照配对和读数转换，实施修正后运行相同对照。 |
| 校准与独立检验 | 同一采用版本逐项满足原定必需校准条件；冻结后用未参与选择的生物记录评价原定预测。 | 均值合格而分布失配时，从采样、统计分母、实现、参数和机制查起。执行能区分原因的最小比较，再复查全部必需项。独立数据一经用于修正，就要重新安排独立检验。 |
| 结论与交付 | 每条数值、方向和支持范围都能倒查至冻结版本、实际输出、原实测记录及独立单位。复算主比较，核对图及将发送的正文。 | 不一致就回到最早改变判断的步骤，改正后重算受影响的输出和结论。此前无关、身份与配置一致的已有运行可以复用。 |

**如何判断“有 95% 把握”。** 完善度按原定必需要求逐项核实。即使 20 项中的 19 项通过，剩余一项影响主结论时仍须处理。模型准确度按具体预测、误差和适用对象评价。新模板会要求对生物预测明确精度主张。若关注平均预测偏差，用 `acceptance.precision_claim: mean_error_95` 并事前登记允许误差、独立留出的单位和 `paired_error` 目标。由实际配对的预测与实测值计算双侧 95% 区间，区间落在容许范围内才支持这项**平均偏差**主张。个体预测是否足够准确还须比较逐单位绝对误差、误差分布或相应覆盖率。若研究目标是轨迹、分类、机制方向或采用其他统计方法，使用 `precision_claim: limited` 并在 `precision_scope` 写明该方法、能判断的精度和局限，保留原方法的实算结果。明确要求的准确度检验不得降为较弱目标。理论模型按其解析结果、数值误差或已知解评价。适用假设与统计细节见[校准方法](calibration.md)。

**什么时候继续。** 当前检查的 `stage_review` 按上述六步列出哪些内容查到了、哪些未能评价，以及下一项工作。`requirement_coverage` 的分母来自原定和追加的必需项，分子来自采用版本逐项核实的结果；无法从原登记和该运行计算时留空。它衡量履约程度。新种子检查计算稳定性。两者都不能估计整体模型为真的概率。发现问题后，只要授权、数据与资源允许，就在本轮执行 `next_action` 指向的实质工作，记录修正和新结果，重新复核；阶段报告和单批结束不终止任务。旧工程的只读审查只报告可核事实与无法追认之处。

交付前核对每项足以改变结论的事实。即使所有提问都附了出处，也要按原始标本和记录编号核对动物数、细胞数和各自的重复试次，再看它们能约束哪条预测。方法学评分、重复运行同一脚本以及逐项区间都不能相加成为整模型的概率。需要同时支持一组预测时，事先确定整组用途和适当的联合判定办法。[均值置信区间及适用含义](https://www.itl.nist.gov/div898/handbook/eda/section3/eda352.htm)

独立试验能排除事前预测时，可以完成“检验此预测”的任务。要求达到给定性能时，同一阴性结果意味着该性能目标仍未达到。区间跨界、缺失响应和留出单位不足分别记录；继续能做的比较。确认授权总量耗尽、外部数据暂不可取、已实测排尽有依据的修正或研究者叫停时，保留原标准，说明已尝试什么、为何仍不足、恢复要件及可继续的独立工作。各类停止依据沿用下节的原记录。

## 结束前如何处理已发现的不足

准备报告和最终答复时，把其中的不足、尚待完成的比较和优化建议逐项对回原委托、科学问题与实际结果。先确定缺少这个结果会改变哪条结论，再查现有记录、可用输入和剩余授权。若研究者已经委托在给定预算内持续优化，达到最低校准要求后仍要完成可能改变原定性能、稳健性或使用判断的可行比较。按原判据保留改善、无改善或退化的结果。相同决定沿用一次，研究者只需处理确实改变范围、资源或科学目的的选择。

| 目前的情况 | 本轮实际动作 | 何时可以收束 |
|---|---|---|
| 原结论还依赖某项比较，已有记录可重算或已有授权可运行 | 先做足以改变判断的比较，保留产物和结果。比如比较同一细胞两轮的净突触驱动，可以从原有时间序列取相同窗口。只有输入、方程、协议或必要观测改变时才重跑相应模拟。 | 对照原判据复查受影响结论、此前达标指标和准备发送的正文。仍有同类缺口就继续处理。 |
| 多项工作中一项缺数据、机器或额度 | 说明具体缺少的记录或资源和恢复条件，继续能独立完成的分析、修正及图文交付。新仿真的额度用完时仍可复算已有输出。 | 原题内可行工作已尽时按下文的实测失败或外部暂停处理。研究者明确叫停时保留待办供恢复。 |
| 原问题已经按约定回答，下一项建议涉及新对象、新用途或更广的推广 | 如实写明当前结论适用的条件和新研究能检验什么。例如软件网络中的机制比较已完成，跨动物预测需要另采生物记录。 | 可交付原任务。原题就是跨动物预测时，缺少独立动物仍是原任务的缺口。具备判别力的阴性依原预设目标解释。 |

沿用 `completion_review.decision`。下一批拟运行参数保存在 `next_batch`，仍可实施的备选在 `alternatives` 标明 `feasible:true`。报告中新发现的原题待办，在改写草稿或切换轮次前，将具体动作及要复核的读数保存在本轮 `work_items`，状态用 `pending`，续接时保留本轮分析。完成用 `completed`，关联实际比较的 `comparison_id` 或具体运行、表列、条件和重算值。有歧义的建议若确属新问题，用 `out_of_scope`，以 `scope_quote` 引用原任务范围并在 `reason` 说明差别。已由原批次或原比较核实的结果直接复用。

常规检查的 `checks.remaining_work` 列出已识别的待做动作和须判断的原句。原题的某项检验确需新增独立记录时，先核对已有来源。已核实资料受阻，可用该项的 `dataset_id` 对应原登记的缺失资料，保留这项等待及恢复条件。`continue_now=true` 表示本次调用还有应执行的动作，按 `next_action` 继续使用相应工具。可发送阶段报告时在当前会话通报，然后执行下一项工作。获准发送最终正文时核对 `ready_to_send_final_model`。程序能核对登记的动作、数值出处和一部分明确表述。最终仍要通读报告及答复，判断措辞不同的局限是否影响原结论。

## 在阶段转换恢复和交付前执行复核

没有保存事前要求的草稿应先查看缺项，`--capture` 返回的 `acceptance_status` 和 `pending` 指明已有标准与未决内容。完成设计才能开始正式比较。新一轮调参沿用原要求，保留上一轮分析与相应文件。绑定过的原件丢失时找回原件。无计划的早期项目按[旧记录续接](versioning.md#缺少当前计划时怎样恢复)处理。

即使没有交付资格，仍可核查阶段报告。`--stage-report-output` 生成的新稿必须与已复算内容相符。导出完整正文时，`--response-output` 先核对将实际写出的正文。输出须在工程内，使用尚不存在的路径，不能与计划、结论文件或其他输出重合。`--capture` 不与发送稿核对或报告导出混用。

首次讨论先在原方案和进度记录中保存用户原话的出处、已确定的目标及待决定范围。逐批讨论时可随时查看设计完成度。科学问题、选模、对照和主读数已明确且达到 95% 后，在正式运行前用 [review_project.py](../scripts/review_project.py) 的 `--capture` 保存本轮原定设计。之后沿用 `docs/task_plan.json` 保存当前要求，`analysis.json` 保存完成判断，`docs/progress.md` 记录关键决定与下一动作。

| 时点 | 实际读取与处理 | 不允许的替代 |
|---|---|---|
| 开始一轮任务 | 恢复原目标、来源性质、已确认取舍和范围；登记必须完成的比较与产物，说明不适用事项；保存实际采用的规则版本 | 将助手的建议自动算作用户要求，或只把已经容易完成的内容登记为必需 |
| 从方法进入构建、从局部检查进入正式运行 | 读当前要求和本阶段规则，确认机制/参数、来源转换、数据用途、观测及接受依据已具体化，预算仍足够 | 每一步通读全部技能，或仅因阶段标签改变就机械要求用户批准 |
| 中断或新会话恢复 | 对照原要求和当前规则版本，核实实际任务、有效配置、已有结果、未解决项和累计预算；规则变化先判断影响，必要时重读受影响章节 | 用旧进度猜测进程仍在运行，重新启动已完成计算，或用新版规则悄悄改旧指标 |
| 比较后及最终交付前 | 从用户目标顺着问题、机制/参数、运行、真实数据、迭代决定到图文结论逐项核对；复算关键数值，实看图件，并检查实际将发送的核心正文 | 检查文件存在、六个标题或实现者自评后自动把全部状态填成 complete |

采用规则变化与科学范围变化分别记录。常规规则修复可以在既有授权内应用，但须说明哪些结论/记录受影响；删除或降低用户原必需要求须有真实的用户决定来源，不能只更新文件摘要以绕过核对。旧工程只读审查时输出未复核或无法恢复项，不补造历史登记、原始运行和事前标准。

工程自有计划表和结果格式时，可从一条原要求找到当时采用的代码、配置和运行，再从对应的逐条件结果复算指标，注明可判断的结论及缺项。需要运行本技能的自动检查时，才按其输入格式映射这些记录，保留每项原始出处。

五项状态独立报告：

| 判断 | 看什么实际内容 |
|---|---|
| 运行完成 | 本轮必要运行与分析是否实际结束，是否对应采用的配置、代码、输入和时间范围 |
| 校准满足 | 预定可比条件与统计单位下，各项必需接受规则是否满足；均值合格不能抵消分布或其他约束失败 |
| 独立评价支持 | 冻结后的模型是否得到未参与选择且条件可比的相应数据支持；新种子或合成参考不冒充生物数据 |
| 科学问题已回答 | 原问题是否得到有判别能力的比较与合理解释；**主要拟合指标未满足文献与真实数据要求时不属于有效阴性，须继续优化**；有效阴性或未能区分可以是答案，缺比较/数据则仍未完成 |
| 交付完整 | 六项适用内容是否由同版实际产物组成，报告和最终答复都包含核心说明、量化结果及图件，而不只有附件链接 |

校准与假设检验在第一次运行前分别登记。全模型维持五项判断，`goal_complete` 反映本轮科研目标，`ready_to_deliver`、`ready_to_send` 分别反映交付材料和实际待发送文件。每次检查须读取问题和各项状态。模型、模块、参数、结果或正文检查已经报错时，先定位并修复，再从原入口复核。若当下受阻，可交付标明错误、影响和恢复条件的阶段说明。成功退出、报告排版完整或某次仿真结束均不足以宣布研究完成。

完整建模采用或修改模型时，检查自动启用。其他任务若确实交付一个最终模型，可以声明 `review.final_model_requested=true` 并使用完整交付。每个必需的 `requirements[].acceptance` 在正式运行前写入依据、条件、时段、对照、判据与结果对应关系，见[同一采用模型的逐项核对](final-model.md)。补查遗漏时保留原记录，在 `review.scope_changes` 保存来源和理由。补入必需要求时用 `change=add:requirement:<id>`，补入必需判据时用 `change=add:criterion:<目标文件>#<id>`。新一轮捕获识别上轮运行对应的要求文件；有多份候选文件或尚未正式运行时，通过 `review.previous_requirements_ref` 指定并保留上一轮。每一轮都重查早先的必需标准。事后放宽范围不能作为已达到原标准的依据。

跨轮沿用研究方案时，原先分别检验的比较和独立队列仍要分别核对。通常保留已有的比较和资料编号。若多个比较或队列均改名，且无法从条件和观测单位确定原先的对应关系，在新比较中用 `replaces_comparison_ids`、在新资料中用 `replaces_dataset_ids` 标明前身。一项必需比较须有自己对应的结果，直接比对原定的两批独立观测也须保留两个独立来源或事先划分的统计单位。

只有当前最终交付检查的 `final_model_ready=true` 才表示最终采用版本满足完整建模要求。发送六项正文还须检查实际文件，核对 `ready_to_send_final_model`。用户需要阶段结果时，可用 `review_project.py --project <工程目录> --stage-report-output docs/stage.md` 输出当下已经核实的数据、缺口及后续工作，发送前以 `--stage-report-file docs/stage.md` 复核。此时依据 `stage_report_ready_to_send` 发送该进展说明，科研检查的退出状态仍反映原任务。处于 `continue_required` 或 `repair_required` 时继续执行。

- 新建生物模型的 `review.calibration_evidence` 默认为 `biological`。每个必需校准目标的 `source_ref` 应指向对应实验记录或其提取表，登记中给出原论文、数据集或采集批次的可定位出处。同一比较中引用其他实测资料不能补足该指标的来源。明确限定的纯软件或教学示例可以在 `scoped` 范围下声明 `software_only`，注明范围依据。阶段报告逐项显示原标准、模型读数、单位和实际偏差。旧计划未声明此项时按原约定复核，只有逐项核对了已保存的实测出处及读数，才可按新标准报告达标。
- 在 `review.component_calibration` 为本轮各部分登记 `mode: targets`，并在必需校准目标写明 `component`。仅承担预测、对照等职责的部分可登记 `outside_calibration`，写明 `reason,source_ref`。已有目标缺少合格数据时保留原目标和缺口。程序逐部分从当前运行的逐项比较汇总；多个部分不能共用一个未归属的达标结论。
- 以检验预测为目的时在 `review.independent_goal` 登记 `test_prediction`。若已约定必须证明支持才达到用途要求，登记 `require_support`；旧计划未声明时沿用后者。前者得到阴性结果仍可完成：预先留出的观测和判据均已核对，所有必需结果均有有效测量，独立评价保留 `not_supported`，注明 `evaluation_completed,adequacy_reason`；对应问题引用实际比较并解释效应范围和精度。设计不足、测量缺失和运行失败须保留为未评价或无法判定。主张效应可忽略，还须在原始单位上与预定的实质差异界限比较。 对检验本身可以得出阴性回答。原目标还要求正向支持时，该用途目标继续保留为未达到；重新建模后使用新的独立观测。
- 在 `review.selection_uses` 登记事前筛选规则，在 `completion_review.selection_uses` 或 `iterations[].selection_uses` 补记实际用过的资料。每条写 `dataset_id,feature,quantity,rule_ref`，`feature` 为 `value/direction/contrast`；只用了部分观测时列出真实 `observation_ids`。相同来源的不同文件可共享稳定的 `source_id`。候选轮将比较列入 `comparison_ids` 即表示其参与决策。逐条核对真实筛选代码、表格、淘汰记录及全部试过的方向，包括没有出现在标准比较文件中的条件。使用后的数据可以报告为开发结果；新种子可检查计算稳定性，生物独立评价需要预先保留且未参与选择的观测。
- 各适用模块的失配先按数据可比性、机制、参数、观测方法或对照设计定位。在 `decision.attribution,correction_ref,affected_comparison_ids,next_action` 中记录判断。参数问题写入 `next_batch` 并实际运行；机制或观测问题回查文献、公开代码和实测，修正后重跑受影响的条件。复查已达标项目。运行与恢复见[上轮决定与本轮复算](round-followup.md)。
- 有可行修正时继续迭代。已完成事前限定范围内的可行比较、仍未达到实测要求时，可以按下述规则记录 `scientific_failure`，保留科研目标未达标的状态。用户明确叫停或授权范围内的工作已尽、余项确受外部条件阻断时可暂时停工。`decision.action=stop` 保留 `source_ref,gap,recovery_condition,next_action`。`attempts` 记录已试方法及其 `evidence_ref`。外部受阻时，逐项说明备选方法的 `method,feasible:false,blocked_by,evidence_ref`，将原始回复关联到受影响的尝试或备选方法。
  - `range_exhausted` 或 `no_justified_batch` 用于有界候选已充分测试的情形。自动核对事前限定的有限候选、各候选的有效实测比较及其余可行修正已经排查的依据。连续参数搜索按实际覆盖范围报告候选的失配及已知原因，保留未检验范围。`independent_non_support` 仅适用于原目标明确要求正向支持、冻结预测已完成有效独立检验且其余可行工作已尽。按范围说明失败原因、仍成立的结果和影响。对仅要求检验预测的任务，有判别力的阴性结果可完成该项检验。
  - `user_decision` 使用 `source_kind=user`，`source_excerpt` 引用用户当前的完整停令。可指向保存的单条消息，或含 `role,content` 的原始消息记录。消息列表按最近一条用户消息判读。核对整句及上下文，区分立即停工、要求继续、否定停止和约定将来满足条件再停。
  - `budget_exhausted` 核对用户或资源方给出的总授权、计量单位和累计实际消耗。可引用写明额度的原话，也可使用资源方原记录中的 `scope:"total",limit,unit`，如有 `remaining` 必须为零。首轮模拟调用数须有对应的实际运行记录。
  - `resources_unavailable` 和 `missing_data` 引用资源方、资料提供方或实际访问日志，`source_kind` 分别可填 `resource_provider`、`data_provider`、`access_log`。可直接核对带请求地址的 HTTP 拒绝或服务故障响应，也可核对提供方保存的 `url` 或 `resource,request_id` 及实际状态。例如，计算队列返回 HTTP 503 或明确记录 `available:false` 时，即使仍有模拟额度，也可能需要等待队列恢复。资料缺失还须将回复与相应资料条目关联。一批运行结束、手写的故障解释和仅注明备选方法不可行，都不足以判定暂停。
  - 自动检查能识别部分中英文直接停令和常见的外部状态记录。其他语言、复杂条件或来源归属不清时，保留原文供人工核实，同时继续可做的工作。尚未核实的 `stop` 会得到 `repair_required`，科研目标保持未完成。

交付复核还需按[文字、表格与图件检查](external-skills/clear-writing.md#输出前如何检查)实际查看当前输出：名称/单位是否一致、术语和条件是否能理解、图内文字是否显示完整、改写是否保留数据与结论强度。图件的查看与修订记录复用 `figure_plan.md`，其他问题写入原复核说明；不新建另一套完成状态。未看的图件保持待检查，已发现且影响理解的文字问题先修正，不能凭软件检查通过宣称文字检查也通过。

现有 `--phase plan/implemented` 的软件检查不能替代交付复核。已有可读任务计划但未声明新约定时，返回 `legacy_not_reviewed`；任务计划缺失或不可读则返回 `failed` 并说明原因。按实际返回值报告，不能凭“旧工程”预期改写状态；这些状态说明记录尚不足以复核，不等于生物学结论失败，也不自动写成研究完成。

### 记录与运行约定

本轮开始登记 `review.display_progress: true` 和 `review.model_components`，前者要求最终正文实际包含状态表，后者记录适用的基础/负面影响/调控部分。`review.viewer.auto_open` 默认 `true`，工程与计划建立后立即按[当前对话打开](execution-management.md#在-codex-内查看)执行；继续优化/调参时在恢复工程后、研究讨论前重新打开或刷新，阶段转换、恢复和交付时同时更新相应页面，查看器可访问不能替代浏览器已打开或科研完成判断。原要求中启用的展示不能删字段绕过；新增实现关联按实际工作补齐。阶段展示及字段见[用户可见状态](execution-management.md#让用户看见阶段与验证结果)。

复用 [task_plan.json](../assets/task_plan.json) 和 [analysis_manifest.json](../assets/analysis_manifest.json)，新建任务均声明 `review_contract: "zm-neuron-review/2"`。不要复制整套空模板后批量填写成功。

- 每项 `requirements` 写明 `id,description,source_kind,source_ref`，继续使用原有模块、步骤、参数和结果关联。来源性质是 `user/document_suggestion/assistant_choice`；来源文件保存必要的目标与决定摘要，不要求复制私人聊天。构建过程中补充实现关联不算缩减范围。
- `review` 保存 `objective`、`questions[{id,text,required}]`、`required_axes`、适用的 `skill_files`、`criteria_refs`、`datasets` 与 `baseline_ref`。接受依据使用 [校准工具](../scripts/calibration.py) 的目标格式，明确数据用途、条件、统计单位及范围。捕获前可以保留待确定问题，正式运行前补齐必要标准并记录变化；不能把运行后才决定的标准说成事前标准。
- 数据条目含 `id,kind,role,available,comparable,used_for_selection,conditions,source_ref`；`kind` 为 `biological/synthetic/model_output`，`role` 为 `calibration/evaluation/reference`。`source_ref` 指向实际来源记录或观测文件，多文件资料另列 `files`；目标的 `source_ref` 必须对应所比较数据的一项已登记来源。捕获时保留这些文件的校验值，更新资料另存版本，数据用途变化则更新条目而不改原始观测。没有数据写 `available:false` 和 `unavailable_reason`；用于新方向或选参的数据在现有工程记录中同步用途，不能只在答复提及，也不能换编号后重新宣称独立。
- 完整模型采用 `delivery_profile: full_model`。原任务只要调研、教学或部分分析时用 `scoped`，在 `delivery_parts` 按原顺序选适用部分，并以 `delivery_scope_reason/ref` 说明原范围。不能事后借此删除原任务必需结果。`independent_evidence: synthetic` 只用于明确的软件试验，真实生物评价默认 `biological`。
- `analysis.completion_review` 保存五项 `axes`、逐要求 `requirements`、实际 `comparisons`、`iterations`、累计 `budget`、继续/停止 `decision` 和 `delivery`。判断均写明 `assessor,reason,evidence_refs`；运行成功、校准满足、独立支持、科学问题已回答、交付完整分别为 `completed/satisfied/supported/answered/complete`，未做、不支持和不适用使用各自状态，不能自动转换。
- 比较条目关联 `axis,data_role,dataset_ids,targets_ref,measurements_ref,score_ref,config_ref,run_ref,candidate_id`。观测值除单位、条件等原有字段外，`source` 指向实际输出 CSV 的 `csv_ref,column,operation,where`；工具从运行绑定的数据复算后再判定。历史比较显式标为 `historical:true`，不能用于宣称当前模型满足要求。
- 正文中的关键数值应从已登记的原始记录计算。若正文引用派生结果表，在相应的 `delivery.claims[]` 写入 `raw_calculation`，重新计算并比对表值与正文。均值使用原始列和条件，配对相关用 `pearson` 与同一行的 `column,other_column`，组间差用 `difference` 与两个原始选择 `left,right`。三条件的恢复比例用 `recovery_fraction` 从逐独立单位读数计算，预先指定估计量与小分母处理。更复杂的变换保留原分析代码、输入、逐层输出及复算过程，人工核对统计单位和变换含义。[恢复比例的字段与算例](comparative-experiments.md#从逐单位数据写出结论)
- 迭代条目用 `initial/candidate/final` 关联实际运行、配置、比较和取舍理由。预算记录累计 `limit/consumed`。完整研究有未满足项且仍有可行工作时，登记 `continue` 并执行。参数偏差对应下一批有依据的配置，机制、观测方法或对照偏差对应受影响条件的修正和重跑。按本节区分继续优化、原定范围内已核实的失败和外部原因暂停。充分的阴性检验在科学回答中记录实际比较、`comparison_complete` 和 `adequacy_reason`。
- `delivery` 引用实际 `report_ref` 并保存准备发送的 `response_text`。`parts` 以 `abstract,methods,equations,questions,biological_comparison,limitation` 顺序保存完整分节正文（含本节图与公式）、关联已有图件、量化 `claims` 和问题图组。数值只能来自已登记完成运行的输出（派生表需实际分析运行），或所声明的参考文件；任意 CSV 与文字自洽不算有效。图件明确 `depiction: schematic/actual_model/data_result`，最终答复使用可显示的绝对本地图片路径。公式关联 `methods_ref` 指向的构建方法正文、实际公式、符号单位、参数文件、源码及对应代码段；不能只列六个标题。发送前确认实际答复与已检查内容相同。

```text
python <skill_dir>/scripts/review_project.py --project <project> --capture --skill <采用的skill目录>
python <skill_dir>/scripts/review_project.py --project <project> --checkpoint start
python <skill_dir>/scripts/review_project.py --project <project> --checkpoint transition
python <skill_dir>/scripts/review_project.py --project <project> --checkpoint resume
python <skill_dir>/scripts/check_project.py --project <project> --phase delivery
```

捕获只执行一次且不覆盖原记录；之后的检查只读。若使用的规则不在执行脚本同目录下，检查也传相同的 `--skill`。`scope_changes` 保存真实来源、原因、原范围标识及影响；`skill_changes` 保存变动文件的前后版本、复核人、依据和是否改变科学标准。原目标不变的下一轮继续引用原要求，并补充本轮目标，不重置历史规避原失配。

复核结果分别给出 `consistent`（记录与数值一致）、`ready_to_deliver`（可交付如实报告）、`goal_complete`（所登记的必需目标均满足）；退出码 `0/2/1` 分别表示满足、尚未满足或旧格式未复核、记录不一致。初期读取建议 `read_next` 仅指导下一步，不能证明实际已读。使用可执行例子了解完整嵌套字段：`python <skill_dir>/evals/review_fixture.py --help`；软件失败用例见 [test_review_project.py](../evals/test_review_project.py)，已并入现有工作流测试。

最终检查返回的 `progress.table_markdown` 须放入报告与答复第5项，再次核对并以 `--response-output <新文本路径>` 导出发送稿。中途问题不取消六项交付，追加答复只能在科研交付块之后；详见[完整正文组装](result-delivery.md#中途补充不取消完整交付)。首次检查未放表会明确报告缺项；用 `required_progress_table` 补稿后重新检查，`progress` 仍显示当前真实状态，不把补稿模板当作已完成；不能因缺表直接取消展示要求。

阶段性开源复用同时读取任务计划中的 `reuse`：当前阶段是否比较已有能力，实际采用版本/本次更新检查与交接是否明确，软件运行是否关联对应版本的真实记录。规则及最小结构见[阶段性接入](open-source-reuse.md#在现有记录中落实采用)。结构通过只表示记录对应，不证明来源可靠、已经阅读或科研方法有效；旧工程缺记录时明确未审查，不自动补写历史。

完整调控实施还核对 `review.regulation` 与 `completion_review.regulation`。已登记的实施范围不得删除后规避多组合搜索和确认；初期设计未齐可登记 `pending`，但不能标为研究完成。检查器从保存配置与实际 CSV 重算 B/D0/候选/确认，检查搜索设计、固定模型、独立条件、分项约束、真实调用与预算及三类结果关联。阴性且比较充分可完成研究过程，缺搜索/确认则未完成；两者都不能自动变成“恢复”或生物学独立评价支持。记录方式和计算范围见[调控执行与复核](regulation-design.md#执行记录与完成复核)。程序之外仍须查看原委托、作用实现、完整文献协议、原始分布/轨迹和图件，判断可比性、搜索充分性与科学结论。

## 当前模型与实际发送的检查

新任务使用`zm-neuron-review/2`，以下内容仍保存在原任务计划、分析记录和方法正文，不增加第二套流程。AI从当前方法、配置和实际分析生成这些字段，不要求用户填写程序表格。旧`/1`可按原约定读取，但返回提示说明未接受这些新增检查；升级时保存原记录，逐项判断影响，不把回顾补记说成运行前已经核对。

**当前模型。** `docs/task_plan.json`是当前入口。`current_model`包含`name,spec_ref,config_ref,changed_parameter_ids,parameter_bindings`；方法及配置引用须与计划原字段一致，具体模型名出现在当前方法及两份摘要。每个绑定含`parameter_id,config_pointer,value,unit,spec_excerpt`，把本轮变更和关键参数对应到配置、原参数CSV及方法中的实际说明。检查整张参数表的配置值；`modify`还需`previous_config_ref`，据前后配置识别漏报的变更。旧配置确实不可得时写`previous_config_unavailable_reason`，保留尚未完成状态，不能靠只绑定一个未变参数通过。数字与短文本对应并不证明自然语言解释正确，仍须科学复核。

**主要效应和偏差。** `review.scientific_checks`在计算前按问题登记必需的比较及重要方法取舍，`completion_review.scientific_checks`保存同ID的实算结果和处置。不用一个通用“模型合理”项目替代各题的主要比较。

对会影响主结论的比较，填写具体可检验的 `description`，需要指向上层主张时可另写 `conclusion`。报告所涉主张、实际读数和仍可保留的观察。`outcome_scope` 说明 `outcome` 针对哪项判据。数值稳定性只回答精度问题，统计单位或实验顺序的核对只回答比较设计问题。完整且有判别力的比较可支持假设（`supported`）或不支持假设（`not_supported`）。多个解释仍相容时用 `inconclusive`，条件、数据归属或必要配对有缺口时用 `not_evaluated`。只有[原主张仍需判别](scientific-questions.md#判断补充实验是否必要)时才在 `minimum_comparison` 说明最小补充比较。完整的参照误差可以直接报告，该字段可留空。

一项参数错误可能只影响部分问题。错误报告标出参数表文件、CSV 行、参数 ID、配置文件和字段路径。要保留能独立完成的科学比较，在运行前用 `parameter_ids` 列出该比较实际依赖的参数。明确独立于模型参数的读数可填空数组；没有填写时，参数异常期间依赖关系仍未知。核对原计划与本轮分析、原始运行或留存的实测记录后，正常审查入口会分别重算可归属的项目。依赖错误参数、事后改变依赖、无法确定统计单位或原始对照归属的结论保持未评价。已核实的单侧读数和已有时间窗可作为描述性观察保存，整体交付仍须处理参数错误。

| 类型 | 开始时登记 | 从实际结果记录与检查 |
|---|---|---|
| `reference_change` | `id,question_id,kind,required,basis_ref,description,unit,tolerance,tolerance_basis` | `before,after,reference`引用实际CSV选择；参考可为数值或`lower/upper`区间。分别重算初始及最终距离；误差增大须说明取舍或尚未解决，不能用均值改善抵消。分布和时程先用适合问题的分析生成指标及图，不能以此标量接口取代完整比较。 |
| `numerical_effect` | 同上；按每个主要条件差单列，精度依据来自问题；必要时加`direction_floor` | `before/after`为配对效应及可用区间，记录`pairing_ref/pairing_reason`说明实际网络和输入对应。超出精度、重要变号或区间明显变化分别处置；一组稳定不能替代另一组。小幅过零本身不证明有作用或无作用。 |
| `method_assumption` | `id,question_id,kind,required,basis_ref,description` | `original_method,implemented_method,choice_reason,consequence`说明最近邻方法、关键输入/突触/观测假设及选择后果。按实际资料写已采用、条件性采用或尚未解决，不强制统一受体、三维表示或输入配平。 |
| `mechanism_activity` | 问题列出 `required_mechanisms`。各机制登记 `mechanism_id`、运行来源、正式时窗、观测量、作用方向与判据。 | 从该次运行输出读取量值，逐窗区分短暂出现与持续作用。必要时在共同时间点核对只改变该机制的匹配对照。 |
| `comparison_design` | 问题列出 `required_design_dimensions`。按适用维度登记 `dimension_id`、预定单位、范围、水平、重复或配对字段。 | 从实际逐行记录检查单组设计，或跨来源检查留出 ID 的交集、相同配对键上的实得数值。偏差及支持范围见[比较规则](scientific-constraints.md#预注册比较与实际执行记录)。 |

当分母声称为独立动物或细胞时，可在 `comparison_design` 用 `rule: one_row_per_unit`、`expected: true` 和现有 `source.column` 指定单位 ID。`where` 选择实际纳入分母的记录。程序返回纳入行数、不同 ID 数和超过每单位一行的重复行数。同一细胞可有多次刺激，原刺激记录仍可用于刺激层面的分析。细胞比例要对照真正进入计算的逐细胞汇总行；这些细胞是否来自独立动物，另按实验设计核对。

这两类检查的取数方法和判读见[科学约束](scientific-constraints.md)。明确本轮可用的模拟预算时，把 `limit,unit` 写入事前 `review.simulation_budget`；用尽的调用需与实际运行记录相符。完整建模交付还核对 `delivery.reproduction.commands` 中发表的命令、默认或显式配置和采用版本，沿用[结果交付](result-delivery.md)中的说明。实现检查与复现材料的缺口须进入当前判断。

CSV选择使用已有的`csv_ref,column,where,operation`；数值效应需要区间时用`{estimate,lower,upper}`三个选择。文件必须属于登记的真实运行/分析输出或参考资料，不能随手造一张表自证正确。新增分析注明探索性质；运行后增加的检查使用`timing: exploratory_after_run`，保留原定义，不改容差制造通过。

完整结果行含`id,status,reason,support_scope,evidence_refs,disposition`。有变差、数值敏感或条件性假设时，补`next_action,report_excerpt`，并在`decision.scientific_check_ids`逐项交代采用、继续或停止的依据；`report_excerpt`必须实际进入报告和发送正文。`reference_change`的处置为`accepted/tradeoff/unresolved`，`numerical_effect`为`accepted/resolved/unresolved`，`method_assumption`为`adopted/conditional/unresolved`。数值问题称已解决时，`confirmation`引用新的实际比较并仍按原精度核对；尚未完成的必需比较对应问题不能标为已回答。合理的条件性结论或阴性结果可交付，缺数据和未完成工作如实保留，不自动要求扩大模拟。

**运行前与续接。** 首先登记原目标；方案尚未确定时检查可返回`incomplete`，继续调研讨论。进入计算前补齐模型、适用比较和接受依据，再检查当前阶段。`begin_run`为新约定保存当时的要求引用与比较定义，不能在运行后补一份记录就声称完成过事前检查。`review.previous_analysis_ref`指向保留的上轮分析，预算记录`previous_consumed,round_consumed,consumed,limit,unit`，累计量为前两项之和；历史成本不全时保留已知下界并写`history_incomplete/history_reason`，不重置成零。更换计划不能删除原开源复用决定，复用或调整理由写回原`reuse`。

旧运行可在`review.reused_runs`中记录`run_ref,run_sha256,preparation_status: retrospective_review,assessor,reason,evidence_refs`，核对原输出、配置及适用性后复用。它必须早于本轮要求记录，不能让新运行借历史名义跳过准备。回顾复核既不补造事前判据，也不因升级规则重跑所有计算。真实运行、各项检查及是否能支持科学结论仍分开判断。

**独立比较与图件。** 已经进行描述性评价、但可比性或判据不足时，独立评价用`inconclusive`，记录`evaluation_completed:true`及实际`comparison_ids/result_ids`；显示“已评价，尚不能判断是否支持”，不打勾。没有计算仍用`not_evaluated`，有明确不支持依据才用`not_supported`。混合方法图用`depiction: mixed`和`panels[{id,depiction,label}]`；逐面板区分`schematic/actual_model/data_result`，完整标签在所属图注或正文可见。程序检查声明及文本，不能自动鉴定图片是否来自所称数据，实际看图仍是必要工作。

**最后发送。** 先完成原交付复核，把当前状态表放入第5项；用`--response-output`导出正文时会再检查该文件。已有或修改后的文件用以下入口重新检查，不能只复用上一次成功记录：

```text
python <skill_dir>/scripts/review_project.py --project <project> --checkpoint delivery --response-file docs/response.md
```

发送完整模型的最后正文看本次检查的 `ready_to_send_final_model`。中途进展看 `stage_report_ready_to_send`，然后按原任务的下一项工作继续。若需核对宿主实际发出的文字，以 `--sent-response-file` 复核宿主读取或用户提供的文本。`--historical` 用于只读历史检查。旧工程缺少科研复核约定时，`--phase implemented` 的 0 只反映适用的软件结构检查，科研状态为 `legacy_not_reviewed`，完整交付还需核对原始资料。

要检查首次失配能否触发实际计算，可在技能目录运行下面的程序，指定一个尚不存在的工程目录。它保留首轮阶段报告、两轮配置和原始时序、第二轮交付检查，以及各项不满足时的判定。校准范围和模拟规模均来自演示自己的方案。

```text
python -B -X utf8 evals/test_optimization_round_case.py --workspace <新目录>
```

[两轮网络算例](../evals/optimization_round_case.py) 与[对应检验](../evals/test_optimization_round_case.py)通过常规建模入口运行。另见[逐项采用判断](../evals/test_final_model.py)、[跨轮复算](../evals/test_round_followup.py)、[分项科学判断](../evals/test_scientific_review.py)与[发送正文](../evals/test_delivery_response.py)。

## 清单更新与固定编号

`element-catalog.json` 保存事项的固定 ID、原文、类别和适用规则；`01.01` 等 ID 现在是永久标识，不由出现位置重新生成。新增事项使用未占用编号，已有事项移动位置不改 ID；拆分或废弃时保留明确迁移关系，不能把旧 ID 分配给不同含义。清单版本更新后同步副本、目录、模板及引用，人工核对事项变化和适用规则。

目录记录所对应原文文件的 SHA256。原文变化而目录未更新时检查失败；仅更新原文摘要并不足以证明事项语义已正确迁移。原文件可访问时继续对照原文件，保留全部通用定义与按需机制的原始含义。
