# 模块设计与逻辑契约

本页用于新建或实质修改模型时定义模块边界。模块不是按文件名拆开的代码片段，而是对一组状态、方程、输入、输出和更新时间的完整责任声明。`model/module_contracts.json` 保存机器可检查的契约，本文解释如何填写。

## 设计原则

每个模块只拥有一类清楚的科学职责。它必须说明自己读取什么、产生什么、维护哪些状态、何时更新以及如何被检查。模块之间通过命名端口连接，不能通过未登记的全局变量、隐式单例、共享可变对象或读取另一个模块的内部状态耦合。

以下关系必须成立。

- 每个状态变量只有一个模块负责初始化、更新和重置。
- v2 工程沿用 `depends_on` 的无环执行图语义。v3 工程把它保留为初始化、构建或历史依赖，不能再把所有生物耦合边直接当作同一步执行图。
- 端口名称在模块内唯一，端口单位必须填写。不同单位之间必须登记显式换算和来源。
- 每个输入端口都写出来源。来源可以是 `config:<path>`、`experiment:<id>`、`solver:<id>`、`external:<id>` 或 `module:<module_id>.<port>`。端口还必须登记形状和是否必需。
- 每个输出端口都写出目的。目的可以是 `recording:<name>`、`analysis:<name>`、`external:<id>` 或 `module:<module_id>.<port>`，并登记输出形状和作用。不同形状必须有显式转换。
- v2 模块连接引用另一个模块时，目标模块必须在 `depends_on` 中声明来源模块。v3 使用规范化 `connections` 列表核对真实连线和执行阶段。
- 有状态模块必须写出初始化、更新、重置、记录策略和更新顺序。无状态模块也要写出输入到输出的计算顺序。
- 每个模块至少登记一条不变量和一种失败情形。不变量应能由配置、输出或运行记录检查，失败情形应说明触发条件和处理方式。

## 模块契约字段

`contract_schema_version` 为 2 时启用历史严格检查。v3 是按需的兼容扩展，不是所有模型的迁移要求。v1/v2 只读兼容时报告 `legacy_unverified`，不把旧检查升级为 v3 结果。未知版本会被拒绝，不能静默跳过。

| 字段 | 内容 |
|---|---|
| `module_id` | 稳定且唯一的模块标识 |
| `kind` | `cell_dynamics`、`connectivity`、`synapse`、`input`、`solver`、`recording`、`analysis` 或明确的其他职责 |
| `depends_on` | 直接依赖的模块标识，不写传递依赖 |
| `parameter_ids` | 实际使用的参数标识，不能在代码中另造同义参数 |
| `step_ids` | 任务计划中的步骤标识 |
| `function_object` | 模块负责的科学对象和作用范围 |
| `input_ports` | 输入端口数组，每项包含 `name`、`unit`、`source`、`shape` 和 `required` |
| `equations_implementation` | 对象，包含 `representation`、`equation_ref`、`implementation_ref` 和 `discretization` |
| `parameters` | 参数含义、来源、范围和转换位置 |
| `state_variables` | 状态数组，每项包含 `state_id`、`unit`、`initialization`、`update`、`reset` 和 `record` |
| `states_initialization` | 初始化时机、平衡过程、随机来源和重置规则 |
| `output_ports` | 输出端口数组，每项包含 `name`、`unit`、`destination`、`shape` 和 `role` |
| `outputs_connections` | 输出如何接入下游、记录或观测映射 |
| `timing` | 对象，包含 `clock`、`update_rule`、`event_order`、`boundary` 和 `sampling` |
| `update_order` | 模块内实际执行的顺序，必须覆盖所有状态变量 |
| `invariants` | 可检查的不变量数组，每项包含 `id` 和 `expression` |
| `failure_modes` | 失败情形数组，每项包含 `id`、`trigger` 和 `response` |
| `code_refs`、`result_refs`、`check_refs` | 源码、实际输出和检查记录的相对路径 |
| `status` | `planned`、`implemented` 或 `checked` |

v3 另外要求注册表中的 `connections` 列表作为唯一连线来源。每条连接包含稳定的 `connection_id`、源和目标模块端口、`data_kind` 以及 `read_semantics`。`state_snapshot` 读取已确定的阶段状态，`delayed` 必须有可读取的历史或事件缓存和可换算的非负延迟，`instantaneous` 参加同一步执行图，`solver_group` 必须引用包含方程、求解器、同步、收敛或残差和失败处理的完整联立求解组。物理反馈可成环，未定义的同一步即时环会被拒绝。

同一物理量的单位变化使用 `unit_mapping: {"kind": "unit_scale", "source_unit": ..., "target_unit": ..., "factor": ...}`，检查器会用单位词表独立重算比例。电流到电压等不同物理量必须登记 `physical_mapping`，包括方程、实现入口和参数 ID，不能用自由文字 `conversion` 冒充单位换算。数组、事件或符号轴的形状变化使用带有 `operation` 和轴定义的 `shape_mapping`。

模块契约报告分别给出 `structural_status`、`runtime_status`、`issues`、`legacy` 和 `missing_evidence`。结构检查通过不等于实际不变量已经在运行记录中验证。进入 `implemented` 或 `delivery` 前，须提供与当前源码、配置和输出相符的 `check_refs`。

## 端口连接示例

下面的例子只表示接口形式，不规定具体神经元方程。

```json
{
  "module_id": "synapse.exc",
  "kind": "synapse",
  "depends_on": ["cell.pre", "cell.post"],
  "input_ports": [
    {"name": "pre_spike", "unit": "ms", "source": "module:cell.pre.spike", "shape": "event", "required": true},
    {"name": "post_voltage", "unit": "mV", "source": "module:cell.post.voltage", "shape": "scalar", "required": true}
  ],
  "output_ports": [
    {"name": "current", "unit": "nA", "destination": "module:cell.post.synaptic_current", "shape": "scalar", "role": "dynamics"}
  ],
  "state_variables": [
    {"state_id": "synapse.exc.conductance", "unit": "uS", "initialization": "zero at run start", "update": "event and decay equation", "reset": "zero on new run", "record": true}
  ],
  "update_order": ["receive pre_spike", "update conductance", "read post_voltage", "compute current"],
  "invariants": [{"id": "nonnegative_conductance", "expression": "conductance >= 0"}],
  "failure_modes": [{"id": "unknown_reversal", "trigger": "reversal potential missing", "response": "stop construction"}]
}
```

## 建模逻辑的逐模块检查

在进入大规模运行前，按以下顺序检查。任何一步失败都先修复契约或实现，再继续后续步骤。

1. **边界检查**。确认每个科学量只有一个定义和一个状态拥有者，参数来自主参数表，模块没有通过全局变量绕过端口。
2. **单位检查**。逐端口核对单位和换算。密度、总量、电导、电流、时间、概率和计数不能仅靠变量名推断。
3. **依赖检查**。v2 核对 `depends_on` 的无环执行图。v3 先核对规范化连接，再按读写语义构造同一步执行图，合并合法 `solver_group` 后只拒绝未声明的即时环。
4. **状态检查**。对每个状态变量核对初值、更新方程、重置条件、随机来源、记录位置和所有者。把“沿用上一次运行状态”作为显式选择。
5. **时间检查**。区分事件到达时刻、状态更新时间、记录采样时刻和刺激边界。说明同一步发生多个事件时的顺序。
6. **守恒和范围检查**。为可检查的量登记不变量，例如概率范围、非负量、总电荷、连接数、膜电流收支或质量平衡。
7. **局部对照**。为每个关键模块准备最小输入、零输入、关闭模块和解析或人工可计算的对照。局部通过不等于整网通过，但局部失败足以阻止整网运行。
8. **跨模块对照**。用同一输入检查端口前后单位、时间和对象是否一致。记录实际送达量，不用发送端配置代替接收端记录。
9. **原规模复核**。在局部检查通过后再检查实际细胞、连接、突触、刺激、求解器和输出记录。保存采用版本对应的原始结果。

## 常见逻辑漏洞

- 用同一个配置字段同时表示密度和总数，靠面积或体积的补偿得到看似合理的结果。
- 连接数和群体数正确，但来源对象、目标对象、方向或伙伴集合发生变化。
- 刺激总电荷正确，实际目标、时间窗或波形却不同。
- 突触权重正确，反转电位、延迟、更新顺序或电流符号错误。
- 模块名称拆分了文件，状态仍由多个模块写入，导致重复更新或顺序依赖。
- 记录的输出由同一条公式反算，随后又用它证明该公式正确。
- 拟合模块读取了评价数据，或分析模块使用了运行时未保存的默认参数。
- 只比较总发放次数，没有比较尖峰时刻、连续轨迹、事件到达和实际输入。
- 只比较相邻步长，未说明采用步长相对独立参照或解析解的误差。

## 交付要求

最终交付必须能从模块契约追到参数、源码、配置、原始输出和检查记录。报告分别说明模块实现正确性、数值精度和生物预测范围。任何未完成的端口、未检验的不变量、未解决的时序关系或共享状态都列为未决项，不能用“测试通过”覆盖。
