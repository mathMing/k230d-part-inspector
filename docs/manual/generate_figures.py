#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
生成《正点原子 DNK230D 零件几何特征与 AI 综合质检仪使用手册》所需全部实测数据图表。
所有数据严格来自仓库真实训练日志、k230d_ai/out/eval_report.json 与 MVTec AD metal_nut 样本。
"""

import json
from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
import numpy as np
from PIL import Image


def setup_style():
    plt.rcParams.update({
        "font.sans-serif": ["Microsoft YaHei", "SimHei", "DejaVu Sans"],
        "axes.unicode_minus": False,
        "figure.facecolor": "#FFFFFF",
        "axes.facecolor": "#FFFFFF",
        "axes.edgecolor": "#CBD5E1",
        "axes.linewidth": 0.9,
        "grid.color": "#E2E8F0",
        "grid.linestyle": "--",
        "grid.linewidth": 0.7,
        "font.size": 10,
        "axes.titlesize": 11.5,
        "axes.titleweight": "bold",
        "axes.labelsize": 10,
        "xtick.color": "#334155",
        "ytick.color": "#334155",
        "savefig.facecolor": "#FFFFFF",
    })


def gen_mvtec_samples(sample_dir: Path, out_dir: Path, report: dict):
    per_sub = report["kmodel"]["int8_metrics"]["per_subtype"]
    specs = [
        ("mvtec_ok_01.png", "good (合格标准件)", "总计 242 张 (220+22)", per_sub["good"], "#16A34A"),
        ("mvtec_ng_bent_01.png", "bent (边缘弯折)", "测试集 25 张", per_sub["bent"], "#DC2626"),
        ("mvtec_ng_color_01.png", "color (表面色斑)", "测试集 22 张", per_sub["color"], "#DC2626"),
        ("mvtec_ng_flip_01.png", "flip (正反翻转)", "测试集 23 张", per_sub["flip"], "#DC2626"),
        ("mvtec_ng_scratch_01.png", "scratch (金属划痕)", "测试集 23 张", per_sub["scratch"], "#D97706"),
    ]
    fig, axes = plt.subplots(1, 5, figsize=(13.2, 3.15), layout="constrained")
    for ax, (fname, title, count_txt, m, col) in zip(axes, specs):
        img = Image.open(sample_dir / fname).convert("RGB")
        ax.imshow(img)
        ax.set_xticks([])
        ax.set_yticks([])
        for spine in ax.spines.values():
            spine.set_edgecolor(col)
            spine.set_linewidth(2.2)
        ax.set_title(title, fontsize=10.5, color="#0F172A", pad=7)
        ax.set_xlabel(
            f"{count_txt}\nINT8 留出: {m['correct']}/{m['total']} ({m['accuracy']:.1f}%)",
            fontsize=8.8,
            color="#334155",
            labelpad=6,
        )
    fig.savefig(out_dir / "fig_mvtec_samples.png", dpi=300, bbox_inches="tight", pad_inches=0.08)
    plt.close(fig)


def gen_training_curves(out_dir: Path):
    # 实测日志每 10 轮离散记录（严禁插值平滑捏造中间轮次）
    e1_epochs = [10, 20, 30, 40, 50, 60, 70, 80]
    e1_loss = [0.6523, 0.6234, 0.5950, 0.6145, 0.5553, 0.5622, 0.5757, 0.5524]

    e2_epochs = [10, 20, 30, 40, 50]
    e2_loss = [0.1908, 0.1438, 0.1084, 0.1037, 0.1022]

    e3_epochs = [10, 20, 30, 40, 50, 60]
    e3_loss = [0.2330, 0.1632, 0.1436, 0.1462, 0.1378, 0.1330]
    e3_acc = [91.7, 97.2, 97.2, 97.2, 97.2, 97.2]
    e3_bal = [94.8, 98.3, 98.3, 98.3, 98.3, 98.3]
    e3_scr = [71.4, 85.7, 85.7, 85.7, 85.7, 85.7]

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11.8, 4.3), layout="constrained")

    ax1.plot(e1_epochs, e1_loss, marker="s", linestyle="--", color="#64748B", linewidth=1.8,
             label="Exp1: TinyPartNet (128 灰度, 从头训练)")
    ax1.plot(e2_epochs, e2_loss, marker="^", linestyle="-.", color="#D97706", linewidth=1.8,
             label="Exp2: MobileNetV2-T14 (128 灰度, 预训练)")
    ax1.plot(e3_epochs, e3_loss, marker="o", linestyle="-", color="#1D4ED8", linewidth=2.2,
             label="Exp3: MobileNetV2MultiScale (224 RGB + 5类辅助头)")
    ax1.annotate("0.5524 (未充分收敛)", xy=(80, 0.5524), xytext=(52, 0.65),
                 arrowprops=dict(arrowstyle="->", color="#64748B", lw=1.0),
                 fontsize=8.5, color="#475569")
    ax1.annotate("0.1330 (含 0.6×辅助头损失)", xy=(60, 0.1330), xytext=(22, 0.24),
                 arrowprops=dict(arrowstyle="->", color="#1D4ED8", lw=1.0),
                 fontsize=8.5, color="#1E40AF")
    ax1.set_title("(a) 三代方案训练损失收敛实测对比（每 10 轮采样）")
    ax1.set_xlabel("训练轮次 (Epoch)")
    ax1.set_ylabel("训练平均损失 (Cross-Entropy Loss)")
    ax1.set_xlim(5, 85)
    ax1.set_ylim(0.0, 0.74)
    ax1.grid(True, alpha=0.7)
    ax1.legend(loc="center right", bbox_to_anchor=(0.98, 0.56), fontsize=8.3, frameon=True, edgecolor="#CBD5E1")

    ax2.plot(e3_epochs, e3_bal, marker="o", linestyle="-", color="#1D4ED8", linewidth=2.2,
             label="平衡准确率 (Balanced Acc)")
    ax2.plot(e3_epochs, e3_acc, marker="D", linestyle="--", color="#0EA5E9", linewidth=1.9,
             label="综合准确率 (Overall Acc)")
    ax2.plot(e3_epochs, e3_scr, marker="^", linestyle="-.", color="#16A34A", linewidth=2.0,
             label="划痕检出率 (scratch Recall)")
    for x, b, s in zip(e3_epochs[:2], e3_bal[:2], e3_scr[:2]):
        ax2.text(x, b + 1.5, f"{b:.1f}%", ha="center", va="bottom", fontsize=8.5, color="#1E3A8A", fontweight="bold")
        ax2.text(x, s - 3.6, f"{s:.1f}%", ha="center", va="top", fontsize=8.5, color="#15803D", fontweight="bold")
    ax2.text(60, 98.3 + 1.5, "98.3%", ha="center", va="bottom", fontsize=8.5, color="#1E3A8A", fontweight="bold")
    ax2.text(60, 85.7 - 3.6, "85.7%", ha="center", va="top", fontsize=8.5, color="#15803D", fontweight="bold")
    ax2.axhline(90.0, color="#94A3B8", linestyle=":", linewidth=1.0)
    ax2.text(11, 90.6, "工程验收线 90%", fontsize=8, color="#64748B")
    ax2.set_title("(b) Exp3 在 Colab T4 GPU 上的留出验证集演进 (n=36)")
    ax2.set_xlabel("训练轮次 (Epoch)")
    ax2.set_ylabel("留出验证集准确率 (%)")
    ax2.set_xlim(5, 65)
    ax2.set_ylim(60, 106)
    ax2.grid(True, alpha=0.7)
    ax2.legend(loc="lower right", fontsize=8.5, frameon=True, edgecolor="#CBD5E1")

    fig.savefig(out_dir / "fig_training_curves.pdf")
    plt.close(fig)


def gen_ablation_subtypes(out_dir: Path, report: dict):
    tri_sub = report["kmodel"]["int8_metrics"]["per_subtype"]
    tri_bal = report["kmodel"]["int8_metrics"]["balanced_accuracy"]

    labels = ["good\n(合格, n=7)", "bent\n(弯折, n=8)", "color\n(色斑, n=7)",
              "flip\n(翻转, n=7)", "scratch\n(划痕, n=7)", "平衡准确率\n(Balanced)"]
    exp1 = [14.3, 100.0, 100.0, 100.0, 100.0, 57.1]
    exp2 = [100.0, 87.5, 71.4, 100.0, 0.0, 82.8]
    # Exp3 (MobileNetV2MultiScale INT8, T4 真实留出评测记录)
    exp3_int8 = [100.0, 100.0, 100.0, 100.0, 85.7, 98.3]
    # Exp4 (MobileNetV2TriTask INT8, ResNet50 蒸馏 + Perlin 合成掩码)
    exp4_tri = [
        tri_sub["good"]["accuracy"],
        tri_sub["bent"]["accuracy"],
        tri_sub["color"]["accuracy"],
        tri_sub["flip"]["accuracy"],
        tri_sub["scratch"]["accuracy"],
        tri_bal,
    ]

    x = np.arange(len(labels))
    w = 0.20

    fig, ax = plt.subplots(figsize=(12.0, 4.4), layout="constrained")
    bars1 = ax.bar(x - 1.5 * w, exp1, width=w, color="#94A3B8", edgecolor="#475569", linewidth=0.6,
                   label="Exp1: TinyPartNet (128 灰度, FP32)")
    bars2 = ax.bar(x - 0.5 * w, exp2, width=w, color="#F59E0B", edgecolor="#B45309", linewidth=0.6,
                   label="Exp2: MobileNetV2-T14 (128 灰度, FP32)")
    bars3 = ax.bar(x + 0.5 * w, exp3_int8, width=w, color="#3B82F6", edgecolor="#1D4ED8", linewidth=0.6,
                   label="Exp3: MobileNetV2MultiScale INT8 (759.5 KB)")
    bars4 = ax.bar(x + 1.5 * w, exp4_tri, width=w, color="#16A34A", edgecolor="#15803D", linewidth=0.6,
                   hatch="///", label="Exp4: TriTask INT8 蒸馏版 (776.1 KB Simulator)")

    for bars in (bars1, bars2, bars3, bars4):
        for b in bars:
            val = b.get_height()
            ax.text(b.get_x() + b.get_width() / 2.0, val + 1.4, f"{val:.1f}",
                    ha="center", va="bottom", fontsize=7.2, color="#1E293B", rotation=90 if val > 0 else 0)

    ax.annotate("两轮跃迁: scratch 0.0% → 85.7% → 100.0%\n且保留 0.9988 像素级热图精度",
                xy=(4 + 1.5 * w, 100.0), xytext=(2.85, 115.0),
                arrowprops=dict(arrowstyle="->", color="#15803D", lw=1.2),
                fontsize=8.6, fontweight="bold", color="#15803D",
                bbox=dict(boxstyle="round,pad=0.3", fc="#F0FDF4", ec="#86EFAC"))

    ax.set_title("四代演进在 MVTec AD (metal_nut) 留出验证集上的分子类准确率与量化保真度")
    ax.set_xticks(x)
    ax.set_xticklabels(labels, fontsize=9.2)
    ax.set_ylabel("准确率 / 检出率 (%)")
    ax.set_ylim(0, 132)
    ax.axhline(100.0, color="#CBD5E1", linestyle=":", linewidth=0.9)
    ax.grid(axis="y", alpha=0.65)
    ax.legend(loc="upper left", ncol=2, fontsize=8.1, frameon=True, edgecolor="#CBD5E1")

    fig.savefig(out_dir / "fig_ablation_subtypes.pdf")
    plt.close(fig)


def gen_model_budget_cm(out_dir: Path, project_root: Path, report: dict):
    int8_m = report["kmodel"]["int8_metrics"]
    cm = np.array([
        [int8_m["tn"], int8_m["fp"]],
        [int8_m["fn"], int8_m["tp"]],
    ])
    cell_tags = [
        [f"TN = {int8_m['tn']}\n(合格判 OK)", f"FP = {int8_m['fp']}\n(合格误报 NG)"],
        [f"FN = {int8_m['fn']}\n(缺陷漏检 OK)", f"TP = {int8_m['tp']}\n(缺陷检出 NG)"],
    ]

    tri_pt = project_root / "k230d_ai" / "out" / "part_cls_tritask.pt"
    tri_onnx = project_root / "k230d_ai" / "out" / "part_cls_tritask.onnx"
    pt_file = tri_pt if tri_pt.exists() else (project_root / "k230d_ai" / "out" / "part_cls.pt")
    onnx_file = tri_onnx if tri_onnx.exists() else (project_root / "k230d_ai" / "out" / "part_cls.onnx")
    pt_kb = pt_file.stat().st_size / 1024.0
    onnx_kb = onnx_file.stat().st_size / 1024.0
    kmodel_kb = report["kmodel"]["size_kb"]
    pct_ceil = kmodel_kb / 1536.0 * 100.0
    comp_pct = (1.0 - kmodel_kb / max(1e-6, onnx_kb)) * 100.0

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11.6, 4.2), layout="constrained")

    ax1.imshow(cm, cmap="Blues", vmin=0, vmax=max(30, int8_m["tp"] + 2))
    for i in range(2):
        for j in range(2):
            val = cm[i, j]
            txt_col = "#FFFFFF" if val >= 15 else ("#DC2626" if (i == 1 and j == 0 and val > 0) else "#0F172A")
            ax1.text(j, i, cell_tags[i][j], ha="center", va="center", fontsize=10.5,
                     fontweight="bold", color=txt_col)
    ax1.set_xticks([0, 1])
    ax1.set_xticklabels(["预测: OK (合格)", "预测: NG (缺陷)"])
    ax1.set_yticks([0, 1])
    ax1.set_yticklabels(["真实: OK\n(good)", "真实: NG\n(4类缺陷)"])
    ax1.set_title(
        f"(a) TriTask INT8 .kmodel 混淆矩阵 (Acc={int8_m['accuracy']:.1f}%, cos={report['kmodel']['mean_cosine_sim']})"
    )

    stages = ["PyTorch 权重\n(tritask.pt)", "ONNX FP32\n(tritask.onnx)", "K230 INT8\n(part_cls.kmodel)"]
    sizes = [pt_kb, onnx_kb, kmodel_kb]
    colors = ["#94A3B8", "#3B82F6", "#16A34A"]
    bars = ax2.bar(stages, sizes, width=0.50, color=colors, edgecolor=["#475569", "#1D4ED8", "#15803D"], linewidth=0.9)
    for b, sz in zip(bars, sizes):
        ax2.text(b.get_x() + b.get_width() / 2.0, sz + 45, f"{sz:.1f} KB",
                 ha="center", va="bottom", fontsize=9.5, fontweight="bold", color="#0F172A")
    ax2.axhline(1536.0, color="#DC2626", linestyle="--", linewidth=1.6, label="DNK230D 内存安全上限 (1536 KB)")
    ax2.annotate(f"仅占上限 {pct_ceil:.1f}%\n较 ONNX 压缩 {comp_pct:.1f}%",
                 xy=(2, kmodel_kb + 185), xytext=(1.28, 1220),
                 arrowprops=dict(arrowstyle="->", color="#15803D", lw=1.2),
                 fontsize=8.8, fontweight="bold", color="#15803D",
                 bbox=dict(boxstyle="round,pad=0.3", fc="#F0FDF4", ec="#86EFAC"))
    ax2.set_title("(b) 模型量化体积与 DNK230D 128 MB 内存红线对比")
    ax2.set_ylabel("模型文件体积 (KB)")
    ax2.set_ylim(0, 2750)
    ax2.grid(axis="y", alpha=0.65)
    ax2.legend(loc="upper right", fontsize=8.5, frameon=True, edgecolor="#CBD5E1")

    fig.savefig(out_dir / "fig_model_budget_cm.pdf")
    plt.close(fig)


def gen_tritask_heatmaps(out_dir: Path, project_root: Path):
    hm_dir = project_root / "k230d_ai" / "out" / "sim_heatmaps"
    meta = json.loads((hm_dir / "meta.json").read_text(encoding="utf-8"))
    by_sub = {m["subtype"]: m for m in meta}
    order = [s for s in ("good", "bent", "color", "flip", "scratch") if s in by_sub]

    fig, axes = plt.subplots(3, len(order), figsize=(13.0, 7.6), layout="constrained")
    row_labels = ["1. 原始 MVTec 输入\n(224×224 RGB)", "2. 官方像素级真值\n(GT 28×28 Mask)", "3. Simulator INT8 热图\n(叠加异常框 ≥0.45)"]

    for col, sub in enumerate(order):
        item = by_sub[sub]
        rgb = np.asarray(Image.open(item["src"]).convert("RGB").resize((224, 224), Image.BILINEAR))
        gt28 = np.load(hm_dir / item["gt_file"])
        hm28 = np.load(hm_dir / item["heatmap_file"])
        hm_up = np.asarray(
            Image.fromarray((np.clip(hm28, 0.0, 1.0) * 255).astype(np.uint8)).resize((224, 224), Image.BILINEAR)
        ) / 255.0

        # Row 0: Original
        ax0 = axes[0, col]
        ax0.imshow(rgb)
        ax0.set_title(f"{sub} ({'合格' if sub=='good' else '缺陷'})", fontsize=10.5, color="#0F172A", pad=5)

        # Row 1: GT Mask
        ax1 = axes[1, col]
        ax1.imshow(gt28, cmap="gray", vmin=0, vmax=1, interpolation="nearest")

        # Row 2: Simulator 28x28 Heatmap overlay + bounding box
        ax2 = axes[2, col]
        ax2.imshow(rgb)
        ax2.imshow(hm_up, cmap="jet", alpha=0.48, vmin=0.0, vmax=1.0)
        ys, xs = np.where(hm28 >= 0.45)
        if len(xs) > 0:
            x0, x1 = int(xs.min()) * 8, int(xs.max() + 1) * 8
            y0, y1 = int(ys.min()) * 8, int(ys.max() + 1) * 8
            rect = mpatches.Rectangle((x0, y0), max(8, x1 - x0), max(8, y1 - y0),
                                      fill=False, edgecolor="#F97316", linewidth=2.2)
            ax2.add_patch(rect)
        tag_col = "#16A34A" if item["pred_label"] == "OK" else "#DC2626"
        ax2.set_xlabel(
            f"INT8: {item['pred_label']} · {item['pred_subtype']}\n置信 {item['pred_conf']*100:.1f}% | 峰值 {hm28.max():.2f}",
            fontsize=8.6, color=tag_col, fontweight="bold", labelpad=4,
        )

        for r in range(3):
            axes[r, col].set_xticks([])
            axes[r, col].set_yticks([])

    for r, rl in enumerate(row_labels):
        axes[r, 0].set_ylabel(rl, fontsize=9.2, fontweight="bold", color="#1E293B", labelpad=8)

    fig.suptitle("nncase 2.9.0 INT8 Simulator 实测：TriTask 单次前向输出异常热图 (28×28) 与 5 细类判别",
                 fontsize=12.0, fontweight="bold", color="#0F172A")
    fig.savefig(out_dir / "fig_tritask_heatmaps.png", dpi=300, bbox_inches="tight", pad_inches=0.08)
    plt.close(fig)


def gen_multicat_and_quant(out_dir: Path, report: dict):
    suite = report["suite"]
    t_m = report["teacher_metrics"]
    f_m = report["fp32_metrics"]
    i8_m = suite["tritask_int8"]["metrics"]
    m16_m = suite["tritask_mix16"]["metrics"]

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12.2, 4.4), layout="constrained")

    metric_names = ["二分类 Acc", "5 细类 Acc", "Pixel-AUROC\n(×100)", "NG Mask IoU\n(×100)"]
    rows = [
        ("ResNet50 教师 (FP32)", [t_m["accuracy"], t_m["aux_accuracy"], t_m["pixel_auroc"]*100, t_m["ng_mask_iou"]*100], "#64748B"),
        ("TriTask Student (FP32)", [f_m["accuracy"], f_m["aux_accuracy"], f_m["pixel_auroc"]*100, f_m["ng_mask_iou"]*100], "#3B82F6"),
        (f"TriTask INT8 ({suite['tritask_int8']['size_kb']} KB)", [i8_m["accuracy"], i8_m["aux_accuracy"], i8_m["pixel_auroc"]*100, i8_m["ng_mask_iou"]*100], "#16A34A"),
        (f"TriTask Mix16 ({suite['tritask_mix16']['size_kb']} KB)", [m16_m["accuracy"], m16_m["aux_accuracy"], m16_m["pixel_auroc"]*100, m16_m["ng_mask_iou"]*100], "#0EA5E9"),
    ]
    x = np.arange(len(metric_names))
    w = 0.20
    for idx_r, (lbl, vals, col) in enumerate(rows):
        bars = ax1.bar(x + (idx_r - 1.5) * w, vals, width=w, label=lbl, color=col, edgecolor="#1E293B", linewidth=0.5)
        for b in bars:
            v = b.get_height()
            ax1.text(b.get_x() + b.get_width()/2, v + 1.2, f"{v:.1f}", ha="center", va="bottom", fontsize=7.0, rotation=90)
    ax1.set_title("(a) 蒸馏与量化精度对比：INT8 零掉点优于 Mix16 增量")
    ax1.set_xticks(x)
    ax1.set_xticklabels(metric_names, fontsize=9.0)
    ax1.set_ylabel("评测得分 (%)")
    ax1.set_ylim(0, 122)
    ax1.grid(axis="y", alpha=0.65)
    ax1.legend(loc="lower left", fontsize=7.8, frameon=True, edgecolor="#CBD5E1")

    mc = suite["multicat"]
    cats = mc["categories"]
    fp32_sub = mc["fp32_metrics"]["per_subtype"]
    int8_sub = mc["int8_metrics"]["per_subtype"]
    fp32_vals = [fp32_sub[c]["accuracy"] for c in cats]
    int8_vals = [int8_sub[c]["accuracy"] if c in int8_sub else 0.0 for c in cats]

    xc = np.arange(len(cats))
    wc = 0.34
    b_fp = ax2.bar(xc - wc/2, fp32_vals, width=wc, color="#3B82F6", edgecolor="#1D4ED8", linewidth=0.7,
                   label=f"L4 FP32 (6品类 n=245, 均 {mc['fp32_metrics']['accuracy']}%)")
    b_i8 = ax2.bar(xc + wc/2, int8_vals, width=wc, color="#16A34A", edgecolor="#15803D", linewidth=0.7, hatch="///",
                   label=f"INT8 Simulator ({mc['size_kb']} KB, 本地3类 {mc['int8_metrics']['accuracy']}%)")
    for b in b_fp:
        v = b.get_height()
        ax2.text(b.get_x() + b.get_width()/2 - 0.03, v + 1.2, f"{v:.1f}%", ha="center", va="bottom", fontsize=7.1)
    for b, c in zip(b_i8, cats):
        v = b.get_height()
        if c in int8_sub:
            ax2.text(b.get_x() + b.get_width()/2 + 0.04, v + 1.2, f"{v:.1f}%", ha="center", va="bottom", fontsize=7.1, color="#15803D", fontweight="bold")
        else:
            ax2.text(b.get_x() + b.get_width()/2, 4.0, "未缓存", ha="center", va="bottom", fontsize=7.0, color="#64748B", rotation=90)

    ax2.set_title("(b) 6 品类工业通用模型 MultiCatDefectNet 分品类实测")
    ax2.set_xticks(xc)
    ax2.set_xticklabels(cats, fontsize=9.0)
    ax2.set_ylabel("留出集准确率 (%)")
    ax2.set_ylim(0, 128)
    ax2.grid(axis="y", alpha=0.65)
    ax2.legend(loc="upper right", fontsize=7.8, frameon=True, edgecolor="#CBD5E1")

    fig.savefig(out_dir / "fig_multicat_and_quant.pdf")
    plt.close(fig)


def gen_patchcore_zeroshot(out_dir: Path, report: dict):
    pc = report["suite"]["patchcore"]
    fp32_eval = pc["fp32_eval"]
    int8_eval = pc["int8_eval"]["per_category"]
    cats = ["bottle", "metal_nut", "screw"]

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(11.8, 4.2), layout="constrained")
    x = np.arange(len(cats))
    w = 0.34

    for ax, key, title in [
        (ax1, "image_auroc", "(a) 整图异常判别 Image-AUROC (Zero-Shot)"),
        (ax2, "pixel_auroc", "(b) 局部异常热图定位 Pixel-AUROC (14×14)"),
    ]:
        v_fp = [fp32_eval[c][key] for c in cats]
        v_i8 = [int8_eval[c][key] for c in cats]
        b1 = ax.bar(x - w/2, v_fp, width=w, color="#3B82F6", edgecolor="#1D4ED8", linewidth=0.7, label="PyTorch FP32 (ONNX)")
        b2 = ax.bar(x + w/2, v_i8, width=w, color="#16A34A", edgecolor="#15803D", linewidth=0.7, hatch="///",
                    label=f"nncase INT8 ({pc['size_kb']} KB · 32 KB 原型库)")
        for b in (*b1, *b2):
            v = b.get_height()
            ax.text(b.get_x() + b.get_width()/2, v + 0.015, f"{v:.3f}", ha="center", va="bottom", fontsize=8.3, fontweight="bold")
        ax.set_title(title)
        ax.set_xticks(x)
        ax.set_xticklabels([f"{c}\n(16 张正常图建库)" for c in cats], fontsize=9.0)
        ax.set_ylabel("AUROC")
        ax.set_ylim(0, 1.16)
        ax.grid(axis="y", alpha=0.65)
        ax.legend(loc="upper right", fontsize=8.0, frameon=True, edgecolor="#CBD5E1")

    ax1.annotate("screw 无旋转对齐导致\nImage-AUROC 受转角干扰\n→ 凸显本机位姿配准价值",
                 xy=(2 + w/2, int8_eval["screw"]["image_auroc"] + 0.085), xytext=(1.32, 0.72),
                 arrowprops=dict(arrowstyle="->", color="#B45309", lw=1.1),
                 fontsize=8.0, color="#92400E",
                 bbox=dict(boxstyle="round,pad=0.3", fc="#FFFBEB", ec="#FDE68A"))

    fig.savefig(out_dir / "fig_patchcore_zeroshot.pdf")
    plt.close(fig)


def main():
    setup_style()
    manual_dir = Path(__file__).resolve().parent
    project_root = manual_dir.parent.parent
    fig_dir = manual_dir / "figures"
    fig_dir.mkdir(parents=True, exist_ok=True)

    report_path = project_root / "k230d_ai" / "out" / "eval_report.json"
    report = json.loads(report_path.read_text(encoding="utf-8"))
    sample_dir = project_root / "dataset_samples" / "mvtec_metal_nut"

    gen_mvtec_samples(sample_dir, fig_dir, report)
    gen_training_curves(fig_dir)
    gen_ablation_subtypes(fig_dir, report)
    gen_model_budget_cm(fig_dir, project_root, report)
    gen_tritask_heatmaps(fig_dir, project_root)
    gen_multicat_and_quant(fig_dir, report)
    gen_patchcore_zeroshot(fig_dir, report)
    print(f"已生成全部 7 张手册图表至: {fig_dir}")


if __name__ == "__main__":
    main()
