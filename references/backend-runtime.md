# 后端与实测数据的实际运行检查

结构契约和软件回归不能替代后端实例化。进入正式网络前，至少在目标环境中运行与实际采用后端相同的最小完整对象，并读取后端返回的时间、状态、事件和配置。输出应保留后端版本、源码、配置、输入、随机设置和结果文件。

## 当前技能中的可运行检查

以下两个算例只检查后端调用与读回，不提供生物学参数或机制结论。输出目录应使用新建的临时目录。

```text
python -B -X utf8 -m unittest evals.test_brian2_backend_case -v
python -B -X utf8 -m unittest evals.test_neuron_backend_case -v
```

`test_brian2_backend_case.py` 会用实际 `NeuronGroup`、`SpikeMonitor` 和 `StateMonitor` 完成四细胞 LIF 运行。`test_neuron_backend_case.py` 会创建带 `pas` 的实际 section，施加 `IClamp`，记录膜电位并检查时间轴。后端缺失或二进制接口不兼容时只能标记为未运行，不能改用手工尖峰或预设曲线冒充通过。

## 真实记录的验证

有原始记录时，先核对文件 SHA-256、标本或实验编号、采样时钟、输入协议、训练与留出划分，再运行相应读取器。Allen 示例使用 `evals/fit_allen_voltage.py` 和 `evals/fit_allen_joint_grid.py`，输入必须是文件 491200821 的原始 NWB。拟合误差表示该记录与该模型在给定窗口内的一致程度，不能直接外推到其他细胞、动物或网络。

## 结果状态

`passed` 只表示实际后端运行和输出核对通过。`blocked` 表示环境或输入阻止了运行，必须保留具体原因。`not_evaluated` 表示尚未提供适用数据或协议。不同后端的通过结果不能合并成一个“全后端通过”，真实记录的留出结果也不能改写为生物机制已经成立。
