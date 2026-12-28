# zm_neuron_network

用于计算神经科学中的神经元与神经网络建模。从科学问题、实验方案、论文或生物记录选择和复现模型，核对文献及数据，运行仿真，联合拟合参数，检验预测，复查或续接已有工程。适用于单细胞、回路和群体模型。

在自己的研究工程中使用。先确定要解释的现象和关键对照，再运行模型。报告用全貌图说明模型怎样建成，用各条件的结果图回答科学问题。

从具体科学问题寻找论文、原始图表、实验记录和模型代码，可进入[共享文献与数据链接索引](references/index/README.md)。索引可按脑区、模型、记录方式或主题浏览，并说明样本和数据复用情况。[两个实际试查](references/index/examples.md) · [本轮检索范围](references/index/batches/README.md)

![从明确问题、设计比较，到构建模型和解释结果](assets/workflow/overview.png)

**一个例子。** 十个模拟神经元的平均放电率经校准从 37.5 Hz 升至 49.75 Hz。固定参数后，一个细胞的膜电位为 −55.657 mV，落在预留区间内。两项参照均为合成数据。[查看结果与复算方法](evals/optimization-round-example.md)

## 快速开始

在模型工程根目录运行以下命令，将技能安装到当前工程的 Codex 环境。此方式需要 Git 和带 npm 的 Node.js 22.20 或更高版本。

```sh
npx skills add zmneuron/zm_neuron_network -a codex -y
```

新开 Codex 对话，说出你想解释的现象。已有模型时也可以直接提供工程路径，请助手复核结果。

> $zm_neuron_network 刺激后放电减少。怎样区分传入减弱和局部抑制增强？请先查文献，再和我确定模型需要哪些对照。

<a name="安装和更新"></a>
<details>
<summary>手动安装和更新</summary>

Windows 用户也可用 Git 安装到个人技能目录。以下两条 PowerShell 命令分别用于首次安装和之后更新。

```powershell
git clone https://github.com/zmneuron/zm_neuron_network.git "$env:USERPROFILE\.agents\skills\zm_neuron_network"
git -C "$env:USERPROFILE\.agents\skills\zm_neuron_network" pull --ff-only
```

使用 ZIP 安装时，将包含 `SKILL.md` 的目录放入当前工程的 `.agents/skills/zm_neuron_network/`。若技能未显示，可重启 Codex。[安装位置说明](https://learn.chatgpt.com/docs/build-skills)

</details>

## 目录与自检

模型检查按实际表示选择。可用 `python scripts/model_profiles.py --input model_profile.json` 查看适用的数值检查，未知模型会保持 `not_evaluated`，不会伪造通过。改变网络规模时，用 `scripts/scale_audit.py` 记录参考规模、实际规模、缩放因子和要保留的统计量；验证数据的协议/细胞/动物/供体独立层级可用 `scripts/lineage_audit.py` 审查。以上工具只整理声明与实际记录，不替代后端仿真、实验数据或机制复核。

检查[模型构建准确性](references/network-accuracy.md)时，先核对参数与实际网络，再沿接收端刺激、突触响应和膜电流复算。分别评估放电数、尖峰时刻和膜电位的数值误差。要直接比较数值积分与解析解，可在技能根目录运行下面的[双细胞示例](references/solver-accuracy.md)，输出到一个新目录，只需 Python 标准库。

```text
python -I -B -X utf8 evals/circuit_accuracy_case.py --workspace ../two-cells
```

示例预先设定的电压容差为 0.12 mV。三个步长中，1 ms 超出容差，0.5 和 0.25 ms 达标。结果只说明这次算例的数值误差。

需要确认目标后端时，先运行[后端与实测数据检查](references/backend-runtime.md)中的最小实际对象。该检查会区分后端执行、真实记录拟合和生物学解释，不会把合成算例当作实测验证。

[建模方法](SKILL.md) · [报告模板](assets/results_report.md) · [运行环境与参数](references/host-integration.md) · [更新记录](CHANGELOG.md)

[本轮模型构建升级记录](evals/model-construction-upgrade-report.md)

索引和一般结构检查可只用 Python 标准库。完整软件测试需要 Python 3.11 或更高版本及 [NumPy、SciPy 和 Pillow](evals/requirements.txt)，无需下载实验数据。配对置信区间用 SciPy，完整 PNG 阅读版核对用 Pillow。在技能根目录先检查依赖。环境就绪后运行整套测试。

```sh
python -B -X utf8 evals/test_workflow.py --check-environment
python -B -X utf8 evals/test_workflow.py
```

缺少依赖时，可在独立环境中运行 `python -m pip install -r evals/requirements.txt`，再重新检查。[本版软件测试](evals/latest-workflow-results.json) · [适用范围与独立试用](evals/overall-review.md)

[行为评测题](evals/evals.json)与自动化测试分开。用 `python -B -X utf8 evals/check_cases.py` 查看题目所需材料是否齐备。加 `--case 0` 可只取得第 0 题首轮问题及输入清单，不显示追问和评分答案。检查材料不会执行模型或给出评测分数。[使用说明](references/workflow-checks.md#检查技能本身是否有效)

读取 [Allen 原始电压记录](references/fit-recordings.md)还需 h5py，绘制校准或拟合图还需 Matplotlib。要重现两轮合成网络的校准，依次在同一技能根目录运行以下命令。将 `../example-run` 换成一个尚不存在的目录。已有图件需要重画时，在第二条命令后加 `--output analysis/replot` 另存。

```sh
python -B -X utf8 evals/calibration_case.py --workspace ../example-run
python -B -X utf8 evals/calibration_figures.py --workspace ../example-run
```

示例保留单次运行、参数组合、复核结果和全部实算图件。其参考为合成数据，不能用来说明模型已符合生物实测。
