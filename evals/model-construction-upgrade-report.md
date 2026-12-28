# 模型构建能力升级实施记录

日期：2026-12-28。目标工作树为 `.github-sync/repository`，基线 HEAD 为 `ca989ecb47a81abc376cc6a26d5dd8de0aec346e`，开始时工作树干净。后附方案将 v2 修复列为发布前置，v3 和跨后端专项保持按需，因此本次没有把所有历史工程强制迁移到 v3。

## 已完成

| 工作包 | 实际修改 | 结果 |
|---|---|---|
| P0-01/02 | `scripts/check_elements.py`、`evals/test_check_elements.py` | 公开阶段检查按 v2 结构字段读取，合法 v2 在 plan/implemented/delivery 通过；v1/旧工程保持兼容；未知、字符串和布尔 schema 版本拒绝并写入 `structural_status`/`issues`。 |
| P0-03 | `scripts/check_elements.py`、`evals/test_module_contract_v2.py` | 内部 module 端点的源、目的和双端声明一致性、非法 module 地址、必需输入漏接和重复端口有反例检查。 |
| P0-04 | `scripts/check_elements.py` | v2/v3 复用 `physical_units.py`。同量纲换算需结构化比例并独立重算，异量纲转换需方程、实现入口和参数 ID，任意字符串不能通过。 |
| P0-05 | `scripts/check_elements.py`、`evals/test_module_contract_v2.py`、`evals/test_module_contract_v3.py` | v2 明确快照/延迟/联立求解语义后不再仅按物理闭环判错；v3 可选路径分离物理连接和同一步执行图，未定义即时环会失败。 |
| P1-B | `scripts/model_profiles.py`、`references/model-profiles.md` | 按 LIF、HH、多区室、随机网络、多时钟和外部刺激选择适用检查。未知模型保持 `not_evaluated`。 |
| P1-B/C | `scripts/scale_audit.py`、`scripts/lineage_audit.py`、相关 reference | 网络缩放须给出实际保真指标。数据独立性可按 protocol/cell/animal/donor 层级审查，缺父级 ID 保持未评估。 |

## 实际测试

- 环境检查：Python 3.13.5，NumPy 2.1.3，SciPy 1.15.3，Pillow 11.1.0，依赖可用。
- 基线全量回归：`python -B -X utf8 evals/test_workflow.py`，1074/1074 通过，0 failures、0 errors、0 skipped。
- 最终全量回归：`python -B -X utf8 evals/test_workflow.py --report C:\Temp\zm_neuron_network_skill_final_workflow_backend2_20261228.json`，1095/1095 通过，0 failures、0 errors、0 skipped，`changed_during_tests=[]`。其中包含 Brian2 实际运行和 NEURON 环境诊断用例。
- 专项：v2 模块契约 7/7，通过；v3 可选契约 7/7，通过；公开元素检查 39/39，通过；profile 4/4，通过；缩放与血缘 4/4，通过；skill package 8/8，通过。
- `git diff --check` 通过。

## 后端和真实记录的补充运行

- **Brian2 实际后端。** 在隔离目录 `C:\Temp\zm_neuron_network_brian2_full_system_numpy_20261228` 中按 `--init`、两次 `--trials 12`、`--finalize`、`--replot` 完成 28 次实际计算。环境为 Python 3.13.5、Brian2 2.10.1、Optuna 5.1.0、NumPy 2.1.3、Matplotlib 3.8.4。24 个候选中 5 个满足事前条件，选中 trial 9，冻结后的独立条件 `joint_pass=true`。所有步骤在新目录完成，没有写入科研工程。
- **Brian2 最小后端用例。** `evals/test_brian2_backend_case.py` 通过，实际读回 4 个细胞的电压和尖峰记录。
- **NEURON。** `evals/test_neuron_backend_case.py` 保留了真实 section、`pas`、`IClamp` 和 Vector 读回路径，但当前 `D:\nrn` 是旧版二进制，只提供 `hoc` 的 Python 3.6–3.9 扩展；当前 Python 3.13 导入失败，错误为 `No module named 'neuron.hoc313'`。因此 NEURON 状态是 `blocked`，没有用 Brian2 结果代替它。
- **NEST。** 当前 Windows 环境没有 `nest` 模块。PyPI 上的 `nest-simulator` 没有可用的 Windows 二进制，未进行未经验证的源码编译，因此状态是 `blocked`。
- **真实生物记录。** 下载并核对 Allen Institute 原始 NWB 文件 491200821，SHA-256 为 `8d2b6353dedc3e092fdd5ad20ca7140d8d99b91e11d0c5bb5c5b87ed024daed8`，标本 313861794。`evals/fit_allen_voltage.py` 的 RC 模型在四条训练记录上的 RMSE 为 0.7544 mV，在预留 −50 pA 记录上的加权 RMSE 为 1.0946 mV。`evals/fit_allen_joint_grid.py` 还完成了 −110 pA 条件的留出评估，冻结 RC 组合的加权 RMSE 为 2.1348 mV。该结果验证的是同一细胞的亚阈值电压拟合路径，不是 HH、多区室或网络生物学验证。

## 未覆盖范围

Brian2 已完成实际后端运行，Allen NWB 也完成了指定单细胞亚阈值记录的拟合和留出检查。NEURON 与 NEST 仍因本机后端不可用而未运行，尚未进行真实 HH、多区室或网络级生物实验验证。新增 profile、缩放和血缘用例仍是软件/合成记录检查，不能升级为机制成立。连续恢复、跨模拟器一致性和大型网络生产规模仍需在相应后端可用且有明确协议时再做。
