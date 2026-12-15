# 逐细胞核对外源刺激

在调整模型参数前，先确认刺激是否按计划到达受刺激细胞，以及对照细胞是否确实没有收到该输入。[check_model.py](../scripts/check_model.py) 的 `--network` 可选用 `stimulus`，比较实际配置中的逐次指令和接收端原始记录。该检查适用于具有确定送达规则的矩形电流和离散电导增量。

## 先分清指令和接收记录

- **指令**取自当次解析配置。随机协议应保留本次抽到的序列。逐次保存来源、靶细胞、发出时刻、应有延迟、幅度、开关，矩形电流还需时长。若后端将时刻对齐到求解网格，先按已核实的规则计算应有时刻并保存原指令和转换依据。不能用已观察到的响应反推预期时刻。
- **电流**从靶细胞状态更新实际使用的外源电流分量读取，保留每段生效区间和有符号电流。只有相邻数值相同且确认记录连续时才可合并。没有施加该电流的时间也要有零值记录。
- **事件**在靶端处理事件时记录实际生效的电导增量和到达时刻。同时读取该接收端逐窗计数器的增量，独立核对日志有无漏记。计数为零的时窗也要保留。不能用事后统计日志行数填充计数器，也不能用源端发放、排队时刻或靶细胞发放替代送达。

每个已声明输入源均须覆盖细胞表内的所有细胞和整个观察窗，包括开关关闭的细胞和未列为靶点的细胞。背景活动和其他来源分开记录。若后端只能导出合计电流、下采样的膜电位或源端事件，送达情况仍待核实。

## 三细胞例子

例中 `raw/cells.csv` 含 `cell_id,population` 两列，细胞 `a`、`b`、`c` 的群体均为 `E`。以下数值用于演示检查过程。

`network.json` 将网络和记录文件对应到配置路径。

```json
{
  "cells": {"path": "raw/cells.csv", "populations": {"E": "/n"}},
  "stimulus": {
    "run_id": "r1",
    "start_path": "/start",
    "stop_path": "/stop",
    "commands_path": "/commands",
    "records": "raw/delivery.csv"
  }
}
```

`config.json` 中包含观察窗和逐次指令。

```json
{
  "n": 3, "start": 0, "stop": 10,
  "commands": [
    {"source_id":"pulse", "target_id":"a", "kind":"step", "at":1, "delay":1, "duration":3, "value":-80, "enabled":true},
    {"source_id":"pulse", "target_id":"b", "kind":"step", "at":1, "delay":1, "duration":3, "value":-80, "enabled":false},
    {"source_id":"drive", "target_id":"a", "kind":"event", "at":4, "delay":2, "value":0.5, "enabled":true}
  ]
}
```

所有数值在[参数表](automatic-checks.md#参数表与实际配置)中逐项登记。此例 `/n` 用 `count`，起止时刻、`at`、`delay` 和 `duration` 用 ms，`/commands/0/value` 与 `/commands/1/value` 用 pA，`/commands/2/value` 用 nS。单位从参数表读取。开关 `enabled` 必须为布尔值。已启用的刺激幅度不能为零。若只检查关闭条件，保留关闭的指令并提供零输入记录，空指令表无法确定应检查哪些来源。

`raw/delivery.csv` 按来源分组，每个来源下按靶细胞分组，同组内按实际时间排列。

```csv
run_id,source_id,target_id,kind,start,stop,time_unit,value,unit
r1,pulse,a,step,0,2,ms,0,pA
r1,pulse,a,step,2,3,ms,-80,pA
r1,pulse,a,step,3,5,ms,-0.08,nA
r1,pulse,a,step,5,10,ms,0,pA
r1,pulse,b,step,0,10,ms,0,pA
r1,pulse,c,step,0,10,ms,0,pA
r1,drive,a,count,0,10,ms,1,count
r1,drive,a,event,0.006,,s,500,pS
r1,drive,b,count,0,10,ms,0,count
r1,drive,c,count,0,10,ms,0,count
```

时间区间均含起点、不含终点。各组的 `step` 行或 `count` 行须连续覆盖观察窗。每个 `count` 的 `value` 是非负整数，其后紧跟相应数量的 `event` 行。瞬时事件以 `start` 记录到达时刻，`stop` 留空。各行显式注明单位。同一来源只允许一种信号。

```text
python <skill_dir>/scripts/check_model.py --project <project> --config config.json --parameters parameters.csv --network network.json
```

## 怎样判断结果

检查器由 `at + delay` 计算应到时刻。对电流逐段核对起止时刻、幅值和持续时间，并按每次刺激计算实得电荷 \(Q=\sum_i I_i(t_{i+1}-t_i)\)。对事件逐次核对到达时刻和电导增量。先核对每一条记录，再按来源汇总到 `summary.stimulus.sources`。

- 细胞 `a` 在 2 至 5 ms 接收 −80 pA。两段电流的电荷合计 −240 fC，故 `pulse.charge_fC` 为 −240，`absolute_charge_fC` 为 240。后者对各次电荷取绝对值再求和。正负相抵时仍可观察到总输入量。
- 细胞 `a` 在 6 ms 接收一次 0.5 nS 增量。故 `drive.delivered` 为 1，`event_sum_nS` 为 0.5。电导增量之和不能解释为电荷或突触电流积分。细胞 `b` 关闭了阶跃，`c` 未指定刺激，两个来源各有 2 个未受该源刺激的细胞。
- 若把事件改到 7 ms、转送给 `b`，或将 −80 pA 持续 3 ms 改为 −160 pA 持续 1.5 ms，均会失败。缺测、重复、未覆盖的对照、信号单位不符也会失败。见[可运行算例](../evals/test_stimulus_accuracy.py)。

`stimulus_checked` 只表示完成所列送达核对。未提供 `stimulus` 时不检查送达。使用正式运行结果时，在网络说明顶层提供 `run_ref` 或关联的 `--runtime`，并检查总结果和 `network_origin_checked`，确认配置、细胞表与送达表属于同一次运行。仅凭上述示例文件只能验证数值一致性。还须核实记录代码在何时、从哪个接收对象取值。

## 与实际积分的关系

同时登记[步长比较](solver-accuracy.md)时，核对记录间的实际运行编号，以及各档原始求解输入的启停、幅度、单位和靶细胞。输入来源与求解通道名不同，在 `solver_accuracy.input_channels` 逐一列明。动态触发不能套用这项静态指令核对。膜上的传递过程另见[电导与电流复算](synaptic-response.md)。

## 适用范围

通用检查逐行读取记录，按已声明的指令和细胞分组，不建立细胞数乘以时间点数的矩阵。数值换算到 ms、pA、nS 和 fC 后，仅允许浮点表示误差。比较时相对误差上限为 \(10^{-12}\)，绝对误差上限为 \(10^{-9}\)，取较严者。相邻区间的衔接、长时钟下短脉冲的时长与电荷另考虑端点的浮点分辨率。观测值为零时不得以统一绝对容差掩盖微弱信号。

本方法要求同一来源对同一细胞的各次刺激可区分。同刻多事件、重叠阶跃、首尾相接的等幅阶跃或窗外到达需要更细的记录和专门检查。输入开关只核对已确定的启用与禁用条件。动态阈值触发须另从触发信号、阈值和控制器状态复算。连续波形、随机释放、受体动力学、区室定位、发放响应及生物学有效性也需要各自的检验。
