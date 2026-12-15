---
name: zm_neuron_network
description: 用于计算神经科学中的神经元与神经网络建模。从科学问题、实验方案、论文或生物记录选择和复现模型，核对文献及数据，运行仿真，联合拟合参数，检验预测，复查或续接已有工程。适用于单细胞、回路和群体模型。
---

# 神经元与神经网络建模

先确定研究者要解释的现象、可测量的差异和本次委托的范围。用同一问题编号连接候选解释、区分它们的预测、模型、实际输入、对照、原始读数与结论。结论只覆盖实际比较过的对象、条件和尺度。

## 从本次请求进入

| 当前请求 | 先做什么 | 何时结束这部分工作 |
|---|---|---|
| 只有现象、方向未定 | 读[方向选择](references/research-direction.md)和[科学问题](references/scientific-questions.md)，提出能产生不同预测的解释，指出哪项观测能区分它们。 | 方向明确后，按[三档建模与讨论](references/interview.md#方向明确后推荐建模档位)推荐探索、中等规范或精确构建。仅咨询时交付有依据的建议。 |
| 依据方案、草稿、论文或数据选模 | 按[材料选模](references/material-intake.md)区分已测、拟测和待解释内容，核对原始记录、协议、统计单位、可用资源及缺口。 | 说明当前资料能约束的模型与仍不可识别的参数。研究者已指定的目标直接沿用。 |
| 新建、复现或实质改模 | 按下方六步推进。指定复现先还原原模型、版本和协议，改进另做对照。 | 完成本轮适用比较并核实交付。先解决原问题尚缺的比较，再讨论[新的优化方向](references/interview.md#完成模型后继续优化)。 |
| 已有工程、续跑或重分析 | 先查当前计划、最近有效运行、累计预算和未决项。旧工程缺少计划时按[旧记录续接](references/versioning.md#缺少当前计划时怎样恢复)核对原委托与实际运行。 | 能从原始输出重算的先重算。输入、动力学、代码或已执行配置改变时重跑受影响部分，复查此前达标项。 |
| 只读审查、局部修改、进度查询或技能维护 | 核对用户指定材料及受影响环节，指出具体文件、实际偏差和影响。 | 遵守读写和执行范围。用户要求不操作电脑时，不使用桌面或浏览器控制。只读时不写计划、不启动仿真、不迁移资料。维护技能时样本工程只读，用隔离副本做[行为与软件测试](references/workflow-checks.md#检查技能本身是否有效)。 |

每次进入先恢复原委托、适用标准、实际模型版本与已用资源。按[更新与冲突检查](references/skill-update-review.md)核对随附来源及本次使用的工具，记录采用的版本。离线或上游不可达时写明核实范围，继续不依赖网络的工作。涉及[外部技能](references/skill-integrations.md)、[科研写作流程](references/external-skills/academic-research.md)、[宿主能力](references/host-integration.md)或[独立复核](references/delegation.md)时按需阅读。只加载当前动作相关章节，读到判据与例外为止。

面向用户的提问、进度、图表和报告按[中文科研表达](references/external-skills/clear-writing.md)写清对象、条件、单位、结果与必要局限。能从材料或公开资料查清的问题自行核实。只问会改变主结论、判别实验或资源安排的取舍，互不依赖的选择同批提出，已答事项沿用。等待必要答复时推进独立工作。

## 六步研究流程

### 1. 明确问题和范围

写清主要问题、原始要求出处、目标读数、候选解释、接受依据、资源上限和交付范围。疾病研究区分实测变化、可能机制和模型假设，说明读数与症状之间尚缺的联系。涉及生物学修改，按[场景修改](references/scenario-adaptation.md)把观察、原因依据、实际改动与运行后果对应起来。

未指定任务或干预时，以有依据的背景输入和基础发放率建立[静息态网络](references/workflow-checks.md#默认静息态与基础发放率)。目标依赖行为、刺激、闭环或其他状态时，从选模起落实这些条件。指定单细胞、静态、群体或解析问题按原范围处理。

### 2. 查资料并提出判别预测

先用对象、状态、协议、读数查[共享文献与数据索引](references/index/README.md)，缺什么再补查原文、原图、模型代码及实测记录。完整新建通常从 3–5 篇直接相关的构建论文起步。核实样本是否重叠、版本是否同源、数据适合用于哪种比较。记录[公开资料](references/public-evidence.md)的实际条件、出处、关联和缺项，保留本轮核实但未采用的适用条目。只在获准的范围内回填或公开提交，未发布的改动交付为待提交资料。

每题说明不同解释在哪个条件下给出可分辨的预测。先查[成熟开源方法](references/open-source-reuse.md)及其适用范围，再决定自编部分。资料不足以区分时，给出最能改变判断的对照或测量。提出[补充实验](references/scientific-questions.md#判断补充实验是否必要)前说明它影响的具体主张，查近三年可比原始研究，核对能否用已有记录作答。

### 3. 定方法、参数与数据用途

按[构建方法](references/construction-methods.md)、[科学约束](references/scientific-constraints.md)和[方法选型](references/method-discovery.md)比较候选模型。新建逐神经元网络优先采用足以表达必要机制与观测的点模型。形态相关效应不可省时按需用多区室。三维位置不代表细胞形态，有效参数不能解释为未实现的离子通道。扩展时核对[机制来源](references/mechanism-sources.md)、[耦合接口](references/mechanism-extension.md)与[跨尺度收支](references/multiscale-examples.md)。

每条拟作出的主结论在[方法表](assets/construction_plan.md#文献与实测比较方案)占一行。登记对象和纳入条件、事件对齐、时窗、单位、分子分母、独立统计单位、重复合并方法、对照、取数位置和推翻解释的条件。将方程、符号、参数、单位换算与具体代码对应。**首次查看响应或选参前**划分[数据用途](references/workflow-checks.md#数据用途在第一次使用时确定)。参与选模的数值、方向和差异都属于筛选依据。

按[工程组织](references/project-layout.md)维护一份当前方法和[任务计划](assets/task_plan.json)。新工程用第 2 版计划，启用 `zm-neuron-review/2` 与 `zm-neuron-run/1`。按[实施条件](references/interview.md#何时结束提问并进入实施)，事先列明的本阶段必要决定至少 95% 有依据，且关键决定全部明确后，保存设计并实施。这个比例衡量设计的完整程度。生物预测精度另用预留实测和原单位误差评价。

### 4. 从实际输入检查到输出

正式网络对照[十四类、86 项要素](references/element-coverage.md)和[要素导航](references/model-elements.md)，保留固定编号。解释简化和不适用项，为启用模块落实七项定义。按[构建与运行检查](references/workflow-checks.md)先接通小系统，再按原规模复核[实际网络](references/network-accuracy.md)。从来源、[单位与推导](references/physical-units.md)到后端实例逐项对应，分别核对不同伙伴、实际接触、未连接细胞和空间延迟。

按主要预测选择[数值检查](references/automatic-checks.md)。从[接收记录](references/stimulus-accuracy.md)重算输入时刻、对象、幅度和电荷。用单事件与无输入对照查[突触响应和膜电流](references/synaptic-response.md)。固定实际网络、初态和外源事件，[细化步长](references/solver-accuracy.md)并以采用档判断。分别报告计数、尖峰时序与膜电位的误差，区分计算实现、数值精度和生物预测。条件不适用时按实际方程单独核实。

保存合并后的实际配置、代码、输入、随机来源、上游运行、原始输出和失败记录。新调用前先扣除历史消耗与在途任务，已完成的同一批次直接核验。评估构建、运行、保存的总成本，按[执行管理](references/execution-management.md)跟进到取得结果。恢复前核实任务是否在运行、保存状态能否接续、累计资源是否足够。发现输入、单位、时序或求解错误，先修正和复跑，再拟合。

### 5. 正式比较、优化和独立检验

按[比较设计](references/comparative-experiments.md)和[校准](references/calibration.md)完成预定条件及重复，逐项报告误差、不确定性和变差项。逐条件列出预测减实测的有符号差，核对时窗、分布、零发放比例和其他必需指标。均值达标仍可能遗漏特定刺激或阶段的系统偏差。先确认统计单位、数据列和单位换算，再按事前方法复算。解释条件效应时，另核实是否同时变更了网络实例或初始状态。**硬性条件逐项判断，总分只用于合格候选间排序。**

- **与实测不符。** 按[联合拟合七步](references/fit-recordings.md#多参数联合拟合的可用提示词)核对原始记录、输入、单位与取数。保留原模型，首轮联合搜索影响主预测的待估独立参数，预算足够时覆盖全部可行组合，否则预先说明采样覆盖。在同一配置上复查全部必需指标，保留所有相容组合。仍有系统偏差时按[失配诊断](references/run-compare-optimize.md#区分参数与模型表示造成的失配)实算能给出不同预测的替代机制。
- **包含完整调控实施。** 从开始登记 `review.regulation.mode: implementation`，按[调控设计](references/regulation-design.md)固定基础模型 B、同时间同背景的未调控损害模型 D0 和作用映射。实际搜索多组 D(u)，核对送达、零作用对照、功能代价和负担限制，冻结候选后独立确认。区分指标接近参考、功能改善和机制恢复。仅设计、局部核查和指定单一协议按所托范围作答。
- **判断能否采用。** [同一模型](references/final-model.md)须同时满足全部必需校准及冻结后预定的独立实测检验，才能宣称符合实测。新随机种子只能检验模拟稳定性。依据留出结果改模后，另留未参与选择的可比生物记录。阴性检验能回答预定的检验问题，不能满足要求正向改善的目标。仿真失败、资料不足或检验能力不足时保留未决结论。

### 6. 复算主张并交付

从原目标顺查至采用运行，再从每条主结论反查原始读数，按预定对照、窗口和估计方法独立复算。用[输出记录](references/output-manifest.md)核对图表和条件。按[文献图](references/literature-figures.md)与[图件计划](assets/figure_plan.md)实际查看相关原始论文图及图注，记录来源、图号和借鉴理由，用本项目数据绘制中文图。检查最终导出图、可编辑来源和渲染后的页面。从空目录分别验证主结果重算与离线阅读版重建。

完整研究的报告与答复按[六项交付](references/result-delivery.md#最终科研文字怎样组织)排列。**摘要式首段 → 模型与方法图 → 主要公式 → 逐题图文结果 → 真实生物数据对比、验证与迭代说明 → 一句话局限。** 模型全貌图单列，写明创新或复现贡献。另有至少 6 幅独立实算结果图，通常 6–8 幅，各登记条件及主问题都有对应图。完整调控分别展示基础、损害和调控。重复文件、格式或面板不重复计数。报告用相对路径，答复直接嵌图，附加问题放在完整正文之后。

## 工程检查与续接

以下入口均在技能目录的 `scripts/` 下运行，传入 `--project <工程>`。字段与用例见[项目检查](references/project-checks.md)。只读审查、早期讨论和阶段性结果按实际范围报告，无需创建完整工程或补写不存在的历史记录。

| 时机 | 操作与判断 |
|---|---|
| 建立工程与计划后 | 登记 `review.model_components` 和 `review.display_progress: true`。默认按[查看页](references/execution-management.md#在-codex-内查看)在当前对话打开该工程的进度页，阶段结束更新同一页面。恢复或优化先核对工程身份。尊重关闭偏好，无法打开时如实说明。 |
| 正式运行前 | 用 `check_project.py --phase plan` 查设计和结构。设计具备条件时用 `review_project.py --capture` 保存原要求，随后 `--checkpoint start` 复核。已有登记先读取，不重复创建。 |
| 阶段转换或恢复 | 用 `review_project.py --checkpoint transition` 或 `--checkpoint resume`，构建后运行 `check_project.py --phase implemented`。核实运行、校准、独立评价、科学问题和交付五项状态，按[续接和修正](references/round-followup.md)处理尚可解决的问题。 |
| 完整交付前 | 运行 `check_project.py --phase delivery`。确认 `final_model_ready` 后用 `review_project.py --response-output <工程内新文件>` 导出正文，核对 `ready_to_send_final_model`。已有或修改后的正文用 `--response-file` 复核。只有拿到实际消息才用 `--sent-response-file` 对照。 |

阶段通报后继续已委托工作。能从现有数据复算就先复算，尚有可行比较就直接完成。遇到[确实无法继续的部分](references/project-checks.md#结束前如何处理已发现的不足)，说明受影响的主张、已做尝试和恢复条件，继续其他独立工作。遵守用户暂停与范围变更，保留原始结果及未完成项。[长期约定](references/project-conventions.md) · [机制模板](assets/mechanism_plan.md) · [结果模板](assets/results_report.md)
