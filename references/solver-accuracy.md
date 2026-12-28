# 固定步长的求解误差

## 按求解方式选择检查 profile

在选择固定步长轨迹检查前，先查看[模型检查 profile](model-profiles.md)或运行 `scripts/model_profiles.py`。解析/精确事件、确定性固定步长、刚性或自适应、多时间尺度和随机网络采用不同参照。没有适用的参考或运行记录时标为 `not_evaluated`，不能用固定步长相邻比较代替随机或混沌模型的统计检查。

同一个确定性模型在相同输入下至少用 `h`、`h/2`、`h/4` 实算，比较同一细胞、同一变量在共同物理时刻的读数。先根据要解释的差异确定观察窗、采样间隔和可接受的最大绝对误差。结论只覆盖所查变量、时段和采样点。另查两次采样之间的尖峰、事件顺序、跨模块时钟或空间离散误差。

长时混沌动力学、随机网络、变步长算法及不能逐点配对的发放序列不适用此方法。可按问题预定事件时间误差、发放率分布或群体统计量，按独立重复评估步长效应及其不确定性。外源随机驱动可以先生成再按物理时刻重放。只使用相同种子仍可能在不同步长下产生不同的实际输入。

## 直接运行双细胞示例

在技能目录执行以下命令。使用空闲的新目录，已有结果不会被覆盖。

```text
python -I -B -X utf8 evals/circuit_accuracy_case.py --workspace two_cells
python -I -B -X utf8 scripts/check_model.py --project two_cells --config config.json --parameters parameters.csv --network network.json
```

[示例程序](../evals/circuit_accuracy_case.py)在两个被动膜之间接入 1 nS 双向电耦合，仅向 a 在 4–30 ms 注入 100 pA。两个细胞均从 −65 mV 起步，电阻 100 MΩ，时间常数 10 ms。独立求和模态与差模态的解析解，在 0–40 ms 每 1 ms 核对 a 的膜电位。1、0.5、0.25 ms 积分的最大误差约为 0.1921、0.0937、0.0463 mV。示例预定容差 0.12 mV，采用 0.5 ms。工程内的 `planned.json` 保存判据，`construction.json` 保存复算结果。示例同时演示[输入和接收记录](stimulus-accuracy.md)及运行归属，不评价任何真实细胞。

## 调用

在[网络检查说明](automatic-checks.md)中加入 `solver_accuracy` 对象。以下示例使用相对静息电位的电压，单位为 mV。

```json
{
  "mode": "deterministic_trace",
  "dt_path": "/dt_ms",
  "duration_path": "/duration_ms",
  "production_dt_ms": 0.5,
  "target": "a",
  "quantity": "Vm",
  "unit": "mV",
  "window_ms": [0, 40],
  "sample_ms": 1,
  "atol": 0.12,
  "runs": ["h.json", "half.json", "quarter.json"],
  "reference": "exact.json"
}
```

[检查函数](../scripts/solver_accuracy.py)也可以单独调用 `check_solver_accuracy(project, spec, *, config=None, network=None, units=None)`。`spec` 为上述对象。提供当前解析配置 `config` 时，以其步长为待评价步长，并核对其余配置。独立调用时可用 `production_dt_ms` 指定实际计算的一档，未指定也未传配置时默认查最粗档。两处给出的步长必须一致。

`dt_path` 和 `duration_path` 指向配置对象内的标量，可嵌套，后者默认为 `/duration_ms`。两者均用 ms，传入参数表的路径到单位映射 `units` 时还会核实这两个单位。传入当前网络说明 `network` 时，核对当前细胞、连接及其单位。若网络或刺激登记了 `run_id`，采用步长的输出也应带同一编号。

## 每档原始输出

每档提供一份工程内的 JSON 文件。可用 `run_ref` 和 `run_id` 关联本次正式运行，程序复核配置、代码、模型版本、计算环境、原始轨迹和细胞连接表。数值计算各档的运行记录需同样完整。缺少运行记录时，`verified_simulation_runs` 为零，只能复核所给文件。请从实际构建和积分过程导出，保留来源代码和运行记录。下表列出同一文件中应包含的字段。

| 字段 | 内容及核对方式 |
|---|---|
| `mode, target, quantity, unit, window_ms, sample_ms` | 与预定检查一致。观察窗两端均取值，至少两个共同采样点。 |
| `config, solver, dt_ms, duration_ms, time_unit` | 本次完整解析配置、积分算法、实际积分步长、终止时间和 `"ms"`。各次积分只改变步长。 |
| `equations, parameters, code_sha256` | 方程文本、实际参数名到有限数值的映射、模型及求解代码相对路径到 SHA-256 的映射。参数名注明单位。各档逐项一致，且代码内容与记录相符。 |
| `network` | 该档实际导出的 `cells` 和 `connections`，沿用网络说明的 `path` 及单位字段。各档 CSV 内容须逐字节一致，另核对细胞编号和连接端点。多细胞无连接时也保留完整表头。 |
| `initial_state` | 每个细胞的全部初始变量及有限数值，例如 `{"a":{"Vm":0},"b":{"Vm":0}}`。所查变量须与首个读数相同。 |
| `inputs` | 接收端按实际送达顺序导出的全部外源变化。逐项核对时刻、目标、通道、机制、值和单位。确实没有外源输入时写 `[]`。 |
| `time_ms, values` | 从 0 到终点每个积分步的时间和原始读数。两列等长，时间连续，数值有限。另报的误差摘要不参与计算。 |

例如从 4 ms 起注入 200 pA 的恒定电流，可记录为 `{"time_ms":4,"target":"a","channel":"Iext","kind":"set","value":200,"unit":"pA"}`。`set` 持续到下一次改值，结束时记录归零。`impulse` 表示一次瞬时增量。每个时刻先记录状态，再处理该时刻的外源作用。输入时刻必须落在每档的积分网格上，且早于终点。内源发放和反馈由各次求解产生，不能固定成外部重放事件。

可选的 `reference` 指向单独计算的解析轨迹。使用相同方程、参数、初始状态、网络、输入与观察方案，配置中删去步长项，顶层省略 `dt_ms`，`solver` 填 `analytic`。`code_sha256` 指向解析计算代码，`time_ms, values` 从 0 到终点按 `sample_ms` 导出。检查函数读取原始数组复算误差，不执行用户代码。公式是否适用、输入是否完整、导出是否确实来自实际求解，仍须核实运行记录与实现。

同时提供 `stimulus` 时，采用档须对应相同运行。核对全程接收记录与各档实际送达的输入。通道与刺激源同名时直接对应，异名时用 `input_channels` 逐一声明，例如 `{"pulse":"Iext","drive":"g"}`。阶跃开始、改值、恢复零和电导到达的时刻、目标及物理值都需一致。恰好在终点结束的阶跃不额外记零。独立调用求解函数仅与已声明的指令匹配，需用完整的 `check_model.py` 另核对接收记录。

## 逐细胞比较尖峰

若主要读数是发放次数或时序，改用下列 `solver_accuracy`。比较确定性模型，所有细胞均保留，包括静默细胞。选用逐步阈值检测时，各档统一使用半开窗，包含起点，不包含终点。动态反馈必须重新生成。

```json
{
  "mode":"deterministic_spikes",
  "criterion":"timing",
  "atol_ms":0.1,
  "dt_path":"/dt_ms",
  "duration_path":"/duration_ms",
  "window_ms":[50,150],
  "runs":["h.json","half.json","quarter.json","eighth.json"]
}
```

各档沿用上表的运行、模型、初值和输入字段。保留 `mode,window_ms`，用 `event_definition` 记录实际检测方式，用 `spikes_ms` 取代单个变量的时间与读数数组。例如 `{"a":[51.5,72.25],"b":[]}`。逐细胞导出全程事件，严格递增，记录时刻应落在各自的积分网格上。导出时钟的表示误差最多允许百万分之一步。联合[突触复算](synaptic-response.md)时，采用档与突触表须共享全程尖峰序列。

`count` 要求观察窗内每个细胞的计数一致，省略 `atol_ms`。`timing` 另逐细胞按顺序配对尖峰，要求两两比较的最大时差均不超过事前指定的 `atol_ms`。计数有变时报告哪些细胞发生变化，不从配对成功的子集推断全网时序。全窗沉默无法检验时序。最细档没有更细实算时保留未决。示例中的 0.1 ms 只说明格式，不能直接用于其他网络。

只有事件次序可以逐一对应时才使用该时序标准。对噪声驱动、强混沌、发生插入或漏发的序列，需另定可解释的统计读数、事件匹配规则、重复设计及容差。

## 如何解释结果

1. 对连续变量，在共同时间点计算各档两两之间的最大绝对差。相邻档之差应随细化减小，已为零时允许保持为零。所有档完全相同仅说明采样点未见变化。若提供解析轨迹，还逐档计算最大绝对误差。细化后解析误差增大时，不能据相邻轨迹接近判定通过。
2. 待采用档及其更细各档之间的最大差均须在 `atol` 内。提供解析参照时，这些档与解析轨迹的误差也须逐档在容差内。中档满足要求不能证明粗档可用。最细档若缺少解析参照，需另算更细一档再判断。
3. 报告中的 `production_run` 和 `production_dt_ms` 标明本次采用的文件和步长，`runs` 保留逐档结果。超差或细化趋势不符记为 `failed`。缺项、无法配对、时间或单位不一致等记为 `inconclusive`。未给解析参照时，`passed` 仅限于 `sampled_trace_step_sensitivity` 所指的步长敏感性。即使各档相同，也可能共同偏离真解。尖峰模式分别标明计数和时序范围。

[实算测试](../evals/test_solver_accuracy.py)使用一个可解析的被动膜算例。细胞 b 保持静息并以 10 nS 单向耦合到 a。膜时间常数为 20 ms，膜电阻为 100 MΩ。4 ms 起向 a 注入 200 pA，电压变化为 10[1 − exp(−(t − 4)/10)] mV，t 以 ms 计。此前两细胞电压变化均为零。在 0–40 ms 每 1 ms 比较，显式欧拉法步长为 1、0.5、0.25 ms 时，最大误差分别约为 0.1920、0.0939、0.0465 mV。示例容差为 0.12 mV，故后两档满足要求。此数值仅用于检查程序。
# 按求解方式选择检查 profile

在选择固定步长轨迹检查前，先查看 `references/model-profiles.md` 或运行 `scripts/model_profiles.py`。解析/精确事件、确定性固定步长、刚性或自适应、多时间尺度和随机网络采用不同参照。没有适用的参考或运行记录时标为 `not_evaluated`，不能用固定步长相邻比较代替随机或混沌模型的统计检查。
