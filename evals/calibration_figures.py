"""Render a completed calibration_case.py example using its measured outputs.

python -B -X utf8 evals/calibration_figures.py --workspace EXISTING_DIRECTORY
Use --output analysis/replot for a fresh copy. No new simulations are run.
Only rendering needs Matplotlib and NumPy.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
from decimal import Decimal
import math
from pathlib import Path
import warnings


# This file is copied to analysis/plot.py and must also work outside the skill.
def numeric(token):
    result = float(token)
    if not math.isfinite(result) or result == 0 and Decimal(token) != 0:
        raise ValueError("图件来源的数值非有限或过小")
    return result


def decode(raw):
    def unique(pairs):
        data = dict(pairs)
        if len(data) != len(pairs):
            raise ValueError("图件来源存在重复字段")
        return data
    return json.loads(raw, object_pairs_hook=unique, parse_float=numeric, parse_constant=numeric)


def checked_bytes(root, ref, expected=None):
    path = (root / ref).resolve()
    if not path.is_relative_to(root) or not path.is_file():
        raise ValueError(f"图件来源缺失或不在算例内 {ref}")
    raw = path.read_bytes()
    if expected is not None and hashlib.sha256(raw).hexdigest() != expected:
        raise ValueError(f"计算后图件来源已变动 {ref}")
    return raw


class Inputs:
    def __init__(self, root):
        self.root = root.resolve()
        self.summary = decode(checked_bytes(self.root, "results/summary.json"))
        if self.summary["status"] != "completed" or self.summary["reference_type"] != "synthetic":
            raise ValueError("只接受已完成的合成校准算例")
        self.index = None
        if "figure_inputs" in self.summary or "figure_inputs_sha256" in self.summary:
            if self.summary.get("figure_inputs") != "results/figure_inputs.json" or not self.summary.get("figure_inputs_sha256"):
                raise ValueError("图件来源登记不完整")
            self.index = decode(checked_bytes(self.root, self.summary["figure_inputs"],
                                                  self.summary["figure_inputs_sha256"]))
            if not isinstance(self.index, dict) or not self.index:
                raise ValueError("图件来源登记为空")
        elif (self.root / "results/figure_inputs.json").exists():
            raise ValueError("汇总中缺少已保存的图件来源登记")
        else:
            warnings.warn("旧算例未保存图件来源校验值，无法确认文件是否在完成后改动", stacklevel=2)

    def raw(self, ref):
        if self.index is not None and not self.index.get(ref):
            raise ValueError(f"图件来源未登记 {ref}")
        return checked_bytes(self.root, ref, self.index[ref] if self.index is not None else None)

    def read(self, ref):
        return decode(self.raw(ref))

    def table(self, ref):
        reader = csv.DictReader(io.StringIO(self.raw(ref).decode("utf-8-sig")), strict=True)
        names = reader.fieldnames or []
        if not names or len(names) != len(set(names)) or not all(k.strip() for k in names):
            raise ValueError(f"图件来源列名重复或为空 {ref}")
        rows = list(reader)
        if any(None in row or None in row.values() for row in rows):
            raise ValueError(f"图件来源列数不一致 {ref}")
        return rows


def load_inputs(root):
    src = Inputs(root)
    summary = src.summary
    freeze = src.read("results/selection_frozen.json")
    for field in ("candidate_count", "accepted_count", "evaluated_count", "evaluation_passed"):
        if type(summary.get(field)) is not int or summary[field] < 0:
            raise ValueError(f"图件汇总计数无效 {field}")
    selected = freeze["representative"]
    ids = [r["candidate_id"] for r in freeze["members"]]
    if (selected != summary["representative"] or selected not in ids or len(ids) != len(set(ids))
            or len(ids) != summary["evaluated_count"]):
        raise ValueError("预选模型与实际评价集合不一致")
    candidates = src.table("analysis/output/candidates.csv")
    phases = {c["id"]: c["phase"] for c in candidates}
    accepted = {c["id"] for c in candidates if c["status"] == "passed"}
    if (len(phases) != len(candidates) or len(phases) != summary["candidate_count"]
            or len(accepted) != summary["accepted_count"] or not set(ids) <= accepted):
        raise ValueError("候选表与实际比较范围不一致")
    ledger = src.read("results/ledger.json")
    plan = src.read("docs/calibration_plan.json")
    targets = src.read("docs/calibration_targets.json")

    def run_folder(identity, phase, seed):
        rows = [r for r in ledger if r["candidate"] == identity and r["phase"] == phase
                and r["condition"] == "rest" and r["seed"] == seed]
        if len(rows) != 1 or rows[0]["status"] != "completed":
            raise ValueError(f"缺少唯一完整的运行 {identity} {phase} {seed}")
        return Path(rows[0]["record"]).parent.as_posix()

    def result(identity, phase):
        data = src.read(f"results/candidates/{identity}_{phase}.json")
        if data["id"] != identity or data["phase"] != phase:
            raise ValueError("图件取用了其他候选或阶段的结果")
        return data

    first_seed = plan["train_seeds"][0]
    folders = [run_folder("B0", "initial", first_seed), run_folder(selected, phases[selected], first_seed)]
    spikes = [src.table(path + "/spikes.csv") for path in folders]
    if src.raw(folders[0]+"/connections.csv") != src.raw(folders[1]+"/connections.csv"):
        raise ValueError("脉冲比较的两次运行使用了不同连接")
    confirmation = run_folder(selected, "confirmation", plan["confirmation_seeds"][0])
    edges = src.table(confirmation + "/connections.csv")
    cells = src.table(confirmation + "/cells.csv")
    evaluations = [result(identity, "evaluation") for identity in ids]
    evaluated_ok = sum(c["report"]["status"] == "passed" for c in evaluations)
    if evaluated_ok != summary["evaluation_passed"]:
        raise ValueError("评价结果与汇总不一致")
    return dict(summary=summary, candidates=candidates, ids=ids, targets=targets, plan=plan,
                before=result("B0", "initial"), after=result(selected, "confirmation"),
                evaluations=evaluations, spikes=spikes, cells=cells, edges=edges)


def output_paths(root, output=None):
    root = root.resolve()
    base = root / "analysis" if output is None else root / output
    folder = (base / "figures").resolve()
    script = base / "plot.py"
    if (not base.resolve().is_relative_to(root) or not folder.is_relative_to(root)
            or base.is_symlink() or (base/"figures").is_symlink() or script.is_symlink()):
        raise ValueError("图件和绘图程序须保存在算例内的普通目录中")
    if output is not None and base.exists():
        raise FileExistsError("请用 --output 指定尚不存在的目录")
    if script.exists() and script.read_bytes() != Path(__file__).read_bytes():
        raise FileExistsError(f"保留已有绘图程序 {script}。请改用 --output 指定新目录")
    paths = {f"{name}.{suffix}": folder / f"{name}.{suffix}"
             for name in ("method", "q1_calibration", "q2_ensemble") for suffix in ("png", "svg")}
    if any(p.exists() or p.is_symlink() for p in paths.values()):
        raise FileExistsError("保留已有图件。请用 --output 指定新目录")
    return paths, script


def build(root, output=None, language="auto"):
    paths, script = output_paths(root, output)
    data = load_inputs(root)
    import matplotlib
    matplotlib.use("Agg")
    from matplotlib import font_manager, pyplot as plt
    names = {font.name for font in font_manager.fontManager.ttflist}
    font = next((name for name in ("Microsoft YaHei", "Noto Sans CJK SC", "Noto Sans SC", "PingFang SC",
                                    "Source Han Sans SC", "SimHei") if name in names), None)
    if language == "zh" and not font:
        raise ValueError("未发现中文字体。请安装中文字体，或指定 --language en")
    chinese = bool(font and language != "en")
    style = {"font.family": [font, "DejaVu Sans"] if chinese else ["DejaVu Sans"], "font.size": 10,
             "axes.spines.top": False, "axes.spines.right": False, "svg.fonttype": "none",
             "figure.facecolor": "white", "savefig.facecolor": "white", "axes.titlepad": 12}
    images = {}

    def save(fig, name):
        try:
            for suffix in ("png", "svg"):
                stream = io.BytesIO()
                fig.savefig(stream, format=suffix, dpi=170, bbox_inches="tight", pad_inches=.15)
                images[name+"."+suffix] = stream.getvalue()
        finally:
            plt.close(fig)

    with plt.rc_context(style):
        draw(plt, save, chinese, **data)
    if images.keys() != paths.keys():
        raise ValueError("图件不完整，未保存")
    script.parent.mkdir(parents=True, exist_ok=True)
    if not script.exists():
        with script.open("xb") as f:
            f.write(Path(__file__).read_bytes())
    for key, path in paths.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as f:
            f.write(images[key])
    return data["summary"]


def draw(plt, save, chinese, *, summary, candidates, ids, targets, plan, before, after,
         evaluations, spikes, cells, edges):
    import numpy as np

    def tr(zh, en):
        return zh if chinese else en

    def legend(ax, columns=2, y=-.22):
        ax.legend(loc="upper center", bbox_to_anchor=(.5, y), ncol=columns, frameon=False,
                  fontsize=8.5, handlelength=1.6, columnspacing=1.2, handletextpad=.55, borderaxespad=0)

    def title(ax, text):
        ax.set_title(text, loc="left", fontsize=11, fontweight="bold", color=ink)

    def header(fig, text):
        fig.suptitle(text, fontsize=14, fontweight="bold", color=ink, x=.05, ha="left", y=.98)

    teal, red, purple, ink = "#087E83", "#C05942", "#805598", "#20344A"
    grey, band = "#B3BFCA", "#DFEAF3"
    selected = summary["representative"]
    cfg = after["config"]
    seed = plan["confirmation_seeds"][0]
    fig = plt.figure(figsize=(14, 4.9))
    grid = fig.add_gridspec(1, 3, width_ratios=[1, .92, 1.27], wspace=.36, top=.8, bottom=.2, left=.045, right=.99)
    header(fig, tr("合成网络的结构与校准方案", "Synthetic network and calibration design"))
    xyz = np.array([[numeric(c[k]) for k in ("x", "y", "z")] for c in cells])
    ax = fig.add_subplot(grid[0], projection="3d")
    title(ax, tr(f"A   复核网络 · 种子 {seed}", f"A   Confirmation network · seed {seed}"))
    for edge in edges:
        a, b = int(edge["source_id"]), int(edge["target_id"])
        ax.plot(*xyz[[a,b]].T, color=teal if cells[a]["population"] == "E" else red, alpha=.33, lw=.8)
    for pop, color, marker in [("E",teal,"o"),("I",red,"^")]:
        mask = [c["population"] == pop for c in cells]
        ax.scatter(*xyz[mask].T, color=color, s=50, marker=marker, label=f"{pop}  (n = {sum(mask)})", depthshade=False)
    ax.view_init(elev=22, azim=-35)
    ax.set(xlabel="x", ylabel="y", zlabel="z")
    ax.tick_params(labelsize=8)
    legend(ax, y=-.2)

    ax = fig.add_subplot(grid[1])
    title(ax, tr(f"B   {len(edges)} 条有向连接", f"B   {len(edges)} directed connections"))
    for pop, color, marker in [("E",teal,"o"),("I",red,"^")]:
        subset = [e for e in edges if cells[int(e["source_id"])]["population"] == pop]
        ax.scatter([int(e["target_id"]) for e in subset], [int(e["source_id"]) for e in subset],
                   color=color, s=38, marker=marker, label=f"{pop}  {cfg['weight_'+pop]:+g} mV")
    ticks = range(len(cells))
    ax.set(xticks=ticks, yticks=ticks, xlim=(-.6,len(cells)-.4), ylim=(len(cells)-.4,-.6),
           xlabel=tr("突触后细胞", "Postsynaptic cell"), ylabel=tr("突触前细胞", "Presynaptic cell"))
    ax.set_aspect("equal")
    ax.set_axisbelow(True)
    ax.grid(lw=.45, color="#E3E8EE")
    legend(ax, y=-.24)

    ax = fig.add_subplot(grid[2])
    ax.axis("off")
    title(ax, tr("C   动力学与比较条件", "C   Dynamics and comparisons"))
    ax.text(.0, .95, r"$\tau_m \dot{V}_i=E_L - V_i + D + u + s_i$"+"\n"+
            r"$\tau_s \dot{s}_i=-s_i,\quad \Delta s_i=w_{ji}$", va="top", fontsize=13, color=ink)
    ax.text(0, .64, tr("阈值 −50 mV，复位至 −65 mV，突触延迟 0.1 ms\n记录 500 ms，在 (100, 500] ms 内计数",
                       "Threshold −50 mV, reset −65 mV, delay 0.1 ms\nCount spikes in (100, 500] ms of each run"),
            va="top", linespacing=1.5)
    ax.text(0, .4, tr("校准与复核采用 0 和 +4 mV 附加输入\n校准用种子 7、8，复核用 9、10\n固定候选后，用种子 11、12 检验 +8 mV 输入",
                      "Calibrate at 0 and +4 mV with seeds 7 and 8\nConfirm at the same inputs with seeds 9 and 10\nFreeze selection, then test +8 mV with seeds 11 and 12"),
            va="top", linespacing=1.5)
    ax.text(0, .02, tr("发放率容差 ±3 Hz，静默比例上限 20%\n位置与参考值均为合成数据，仅用于软件验证。",
                       "Tolerance ±3 Hz and at most 20% silent cells\nSynthetic coordinates and reference for software tests"),
            va="top", color="#496177", fontsize=9, linespacing=1.5)
    save(fig, "method")

    fig, axes = plt.subplots(1, 3, figsize=(14.5, 5.1), gridspec_kw={"width_ratios":[1.1, 1, 1]})
    fig.subplots_adjust(wspace=.34, top=.78, bottom=.26, left=.06, right=.98)
    header(fig, tr("两轮搜索中，哪些参数组合同时满足校准要求？", "Which parameter combinations met all calibration criteria?"))
    ax = axes[0]
    title(ax, tr("A   两种输入下的发放率", "A   Rates at two input levels"))
    rate_targets = [t for t in targets if t["data_role"] == "calibration" and t["metric"].endswith("rate")]
    x = np.arange(len(rate_targets))
    for i, t in enumerate(rate_targets):
        ax.fill_between([i-.35,i+.35], *t["criterion"]["bounds"], color=band,
                        label=tr("容许区间","Tolerance") if i==0 else None)
    ax.plot(x, [t["reference_value"] for t in rate_targets], "_", ms=14, color=ink, label=tr("合成参考", "Reference"))
    for label, values, offset, col, marker in [
            ("B0", before, -.16, red, "s"), (selected + tr(" 复核", " confirmed"), after, .16, teal, "o")]:
        y = [values["observations"][t["id"]]["value"] for t in rate_targets]
        ax.plot(x+offset, y, marker, label=label, color=col, ms=6)
    ax.set(xticks=x, xticklabels=["0 E","0 I","+4 E","+4 I"], ylabel=tr("发放率 (Hz)", "Rate (Hz)"),
           xlabel=tr("附加输入 (mV) 与群体", "Additional input (mV) and population"))
    legend(ax, y=-.27)
    ax = axes[1]
    title(ax, tr("B   各候选与容许区间的距离", "B   Maximum excess over limits"))
    vals = np.array([numeric(c["max_violation"]) for c in candidates])
    feasible = np.array([c["status"] == "passed" for c in candidates])
    n_first = sum(c["phase"] == "round1" for c in candidates)
    indexes = np.arange(1, len(vals)+1)
    ax.plot(indexes[~feasible], vals[~feasible], "o", color=grey, ms=4)
    ax.plot(indexes, np.minimum.accumulate(vals), color=teal, label=tr("截至该组的最小偏差", "Running minimum"))
    ax.plot(indexes[feasible], vals[feasible], "o", color=purple, label=tr("全部达标", "All criteria met"))
    ax.axvline(n_first+.5, color="#516173", ls="--", lw=1)
    ax.set(xlabel=tr(f"候选次序（前 {n_first} 组为首轮）", f"Candidate (first {n_first} in round 1)"),
           ylabel=tr("最大超限量 / 预定尺度", "Max. excess / scale"))
    ax.set_yscale("symlog", linthresh=.2)
    ax.set_ylim(-.035, max(vals)*1.35)
    legend(ax, y=-.27)
    ax = axes[2]
    title(ax, tr("C   相同连接下的脉冲序列", "C   Spikes with matched connectivity"))
    gap = len(cells)+2
    for i, rows in enumerate(spikes):
        ax.scatter([numeric(row["time_ms"]) for row in rows], [int(row["cell_id"])+i*gap for row in rows],
                   s=4, color=[red,teal][i], linewidths=0)
    ax.axvspan(0, cfg["burn_in_ms"], color="#E9EFF4", zorder=0)
    ax.set(xlabel=tr("时间 (ms)", "Time (ms)"), ylabel=tr("各网络内的细胞编号", "Cell ID within each network"),
           xlim=(0, cfg["duration_ms"]+2), yticks=[0,gap-3,gap,2*gap-3],
           yticklabels=["B0 · 0",str(gap-3),selected+" · 0",str(gap-3)])
    ax.text(.5, -.31, tr(f"无附加输入，种子 {plan['train_seeds'][0]}。灰色为预热期。",
                         f"No added input, seed {plan['train_seeds'][0]}. Grey marks burn-in."),
            transform=ax.transAxes, ha="center", fontsize=8.5, color=ink)
    save(fig, "q1_calibration")

    fig, (ax, right) = plt.subplots(1, 2, figsize=(11.5, 5.4))
    fig.subplots_adjust(wspace=.27, top=.78, bottom=.3, left=.09, right=.98)
    header(fig, tr("固定候选后，新输入下的发放率是否符合预设范围？", "Do frozen models reproduce rates at the new input?"))
    title(ax, tr("A   逐组复核参数组合", "A   Parameter combinations"))
    # Keep every caption outside the data rectangle, even for nearby points.
    inactive = [c for c in candidates if c["status"] != "passed"]
    ax.scatter([numeric(c["drive_mV"]) for c in inactive], [numeric(c["tau_ms"]) for c in inactive],
               color=grey, s=24, label=tr("校准未达标", "Outside limits"))
    for c in candidates:
        if c["status"] != "passed":
            continue
        name = c["id"]
        confirmed = name in ids
        label = name + (tr(" 进入评价"," tested") if confirmed else tr(" 复核未通过"," unconfirmed"))
        ax.scatter(numeric(c["drive_mV"]), numeric(c["tau_ms"]), s=80, marker="o" if confirmed else "x",
                   color=teal if name == selected else purple, label=label)
    ax.set(xlabel=tr("背景驱动 D (mV)", "Background drive D (mV)"),
           ylabel=tr("膜时间常数 (ms)", "Membrane time constant (ms)"))
    legend(ax, y=-.25)
    title(right, tr("B   附加输入 +8 mV 的预测", "B   Predictions at +8 mV"))
    eval_targets = [t for t in targets if t["data_role"] == "evaluation" and t["metric"].endswith("rate")]
    for j, t in enumerate(eval_targets):
        right.fill_between([j-.35,j+.35], *t["criterion"]["bounds"], color=band,
                           label=tr("容许区间","Tolerance") if j==0 else None)
        right.plot(j, t["reference_value"], "_", color=ink, ms=18, label=tr("合成参考","Reference") if j==0 else None)
    for i, c in enumerate(evaluations):
        offset = (i-(len(evaluations)-1)/2)*.22
        col = teal if c["id"] == selected else purple
        right.plot(np.arange(len(eval_targets))+offset, [c["observations"][t["id"]]["value"] for t in eval_targets],
                   "o", color=col, label=c["id"]+(tr(" 预选", " preselected") if c["id"]==selected else ""))
        for j, t in enumerate(eval_targets):
            values = c["observations"][t["id"]]["replicates"]
            positions = j + offset + np.linspace(-.042, .042, len(values))
            right.scatter(positions, values, marker="_", color=col, s=42)
    right.set(xticks=[0,1], xticklabels=[tr("兴奋性群体","E population"), tr("抑制性群体","I population")],
              ylabel=tr("发放率 (Hz)", "Rate (Hz)"))
    legend(right, y=-.25)
    fig.text(.5, .025, tr("图 B 中圆点表示两个网络实例的均值，彩色短线表示各次读数。参考数据为合成值。",
                          "In B, dots show two-network means and coloured ticks show each run. The reference is synthetic."),
             ha="center", fontsize=9, color=ink)
    save(fig, "q2_ensemble")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--workspace", type=Path, required=True)
    parser.add_argument("--output", type=Path, help="New subdirectory of this example for a separate rendering")
    parser.add_argument("--language", choices=("auto","zh","en"), default="auto")
    args = parser.parse_args()
    build(args.workspace.resolve(), args.output, args.language)
