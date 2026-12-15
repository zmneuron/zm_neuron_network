# 突触电导与单室膜电流

先确认量的含义。事件权重可能代表电压跳变、电流、电导增量或后端定义的尺度。峰值、积分和状态增量也应分开。下面只复算已明确定义的量。用小系统确定求解器在一步内读写状态和递送事件的顺序，再在正式网络的[检查说明](network-accuracy.md)中按需加入相应字段。导出单位和列名按下文固定。

## 从源事件重建电导

`synapse_replay` 支持固定步长、零初始电导、线性加和、非负电导增量的单指数衰减模型。每条连接从实际连接表取权重和延迟。每个通道可合并同一衰减时间常数的多条投射，所有投射各出现一次。

```json
{
  "mode": "exponential_conductance",
  "run_id": "r1",
  "dt_path": "/dt_ms",
  "duration_path": "/duration_ms",
  "sample_phase": "before_arrivals",
  "spikes": "runs/r1/spikes.csv",
  "traces": "runs/r1/g.csv",
  "channels": {
    "E": {"projections":["E_E","E_I"],"tau_path":"/synapses/E/tau_ms","mode":"response"},
    "I": {"projections":["I_E","I_I"],"tau_path":"/synapses/I/tau_ms","mode":"response"}
  },
  "atol_nS": 1e-9
}
```

- `spikes` 列为 `run_id,cell_id,time_ms`，同一来源的事件按时刻严格递增。使用真正发送给连接的尖峰记录，静默对照可只有表头。另从细胞名册确认记录覆盖范围。
- `traces` 列为 `run_id,channel,cell_id,time_ms,g_nS`。每个通道和每个细胞占一个连续组，从 0 到终点每步一行。包括没有到达的细胞，通道名按配置填写。
- 在每个时刻 t，把所有恰好到达的权重相加为 Δg。到达前的电导记作 g⁻，到达后 g⁺ = g⁻ + Δg。下一步到达前 g⁻(t + h) = g⁺(t) exp(−h/τ)。`before_arrivals` 比较 g⁻，`after_arrivals` 比较 g⁺。前者不把恰在终点发生、尚未进入记录的增量计为已观察响应。事件和延迟必须落在网格上，只容许百万分之一步以内的时钟误差。
- `response` 要求有非零增量，且每个收到该增量的目标有超过容差的响应。`no_input` 用于零输入对照，要求无有效增量且记录全零。预期信号低于记录分辨率时应提高精度或保留未决。容差按记录精度与问题预定，文中取值仅为示例。

[电导复算](../scripts/synaptic_response.py)不能核实未记录的释放失败、短时可塑性、双指数动力学、饱和或电压依赖受体。遇到这些机制时按实际状态方程另做单事件、双事件、稳态和恢复过程的检验。不要把单指数的 τ 或权重直接当成另一受体模型的参数。

## 逐步检查电流平衡

`membrane_balance` 用于单室、各群内电容一致、步长固定的电流更新。下例以每群的电容或比电容与实际膜面积计算 C。它假定突触电导采用步首到达后的值，电流的驱动力用指定时刻的膜电位。适用性要先从后端和更新方程确认。

```json
{
  "mode":"single_compartment", "run_id":"r1",
  "dt_path":"/dt_ms", "duration_path":"/duration_ms",
  "records":"runs/r1/steps.csv", "voltage_phase":"end", "atol_pA":1e-5,
  "cell_parameters":{
    "E":{"initial_path":"/initial_mV","capacitance_path":"/C_pF"},
    "I":{"initial_path":"/initial_mV","specific_capacitance_path":"/soma/cm","area_path":"/soma/area"}
  },
  "reversals":{"E":"/synapses/E/reversal_mV","I":"/synapses/I/reversal_mV"},
  "threshold_path":"/threshold_mV"
}
```

`records` 按细胞连续分组。每个积分区间一行，最后一行的步首为终点减 h。表头如下。

```csv
run_id,cell_id,time_ms,before_mV,after_mV,ionic_pA,injected_pA
```

记录起止电压和本步实际参与更新的离子总电流及注入电流。离子总电流含漏电流，向外为正。注入电流向内为正。**从离子通道状态与方程独立算出电流，或直接导出与离散更新一致的电流。** 若用电压差和其余电流倒推出离子项，平衡式会恒成立。说明记录是在求解前还是求解后取得，尤其要检查离子电流与电容电流是否错开半步。

[复算程序](../scripts/membrane_balance.py)逐步检查下式的残差，单位为 pA。

```text
C_pF × (V_after − V_before) / h_ms + I_ionic + Σ g⁺_nS × (V_use − E_rev) − I_injected
```

`start` 取步首电压，`end` 取步末电压。电导为正仍可能产生不同方向的电流，需检查当时的驱动力。若 `threshold_path` 存在，按 V_before < 阈值 ≤ V_after 重算所有上穿事件，与各细胞的突触前记录比较。不同检测器、重置、迟滞或不应期须另核对。若同时检查求解器导出的 `Vm`，所选细胞的电压也应逐步一致。

有连接时配套提供上述突触回放。孤立单室省略连接与突触回放，`reversals` 写空对象并省略 `threshold_path`。有电极时配套提供覆盖全程的[矩形电流记录](stimulus-accuracy.md)，无电极时注入电流须为零。多区室轴向电流、电突触、动态电容、重置跳变及采用其他积分规则的模型需另按实际方程核对电荷收支。

可运行[三细胞测试](../evals/test_membrane_balance.py)查看正例和故意更改的电流符号、膜面积、反转电位及采样顺序。电流守恒只支持所查离散方程的实现。仍要评价[时间离散误差](solver-accuracy.md)及独立生物记录。
