# 按模型与求解方式选择数值检查

本页用于维护者和有明确数值主张的项目选择检查。它不要求所有模型使用同一个积分步长，也不把未运行的检查标为通过。选择器 `scripts/model_profiles.py` 只根据已声明的模型表示和求解方式返回适用项，具体检查仍复用 `solver_accuracy.py`、`network_accuracy.py`、`stimulus_accuracy.py`、`membrane_balance.py` 和 `synaptic_response.py`。

| profile | 触发示例 | 最小检查 |
|---|---|---|
| `lif_fixed_deterministic` | LIF、GLIF、固定步长点模型 | 解析或高精度膜轨迹、阈值事件和事件送达 |
| `conductance_hh` | HH 或明确使用门控电导的模型 | 门控合法域、反转电位/电流方向、参考求解和无输入稳态 |
| `multicompartment` | 电缆、多区室、形态模型 | 实际几何读回、空间/时间细化、局部电压和传播时间 |
| `stochastic_network` | 随机网络、SDE、Poisson 输入 | 随机源记录、配对分布、多个独立重复及变异 |
| `multiscale_coupling` | 多时钟、慢变量和通量交换 | 交换时序、细化交换间隔、库存和独立通量积分 |
| `external_stimulus_mapping` | 外部场或物理刺激参与动力学 | 零作用、极性、单位映射和实际接收波形 |

未知模型类型返回 `custom/not_evaluated`，需要项目按主张登记检查。`passed` 只能用于实际运行并保存 `run_refs` 的检查。相同随机种子不代表不同后端或并行顺序获得相同随机流。长时间任务是否需要 checkpoint/resume 由任务规模和恢复需求决定。

## 一个最小记录

```json
{
  "profile_id": "stochastic_network",
  "status": "selected",
  "checks": [
    {"check_id": "paired_distribution", "status": "not_evaluated", "run_refs": []}
  ],
  "seed_policy": "connectivity and external drive are recorded separately",
  "scope": "synthetic software check"
}
```

这类合成结果只说明实现和数值检查已执行，不能替代生物数据验证。
