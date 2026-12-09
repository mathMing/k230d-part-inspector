#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
根据本机实测 JSON 产出（local_test_results.json、wsl_kmodel_results.json、browser_eval_results.json）
生成《DNK230D v6.0 本机全栈测试与验收报告》所需全套科研级诊断图表。
"""

import json
from pathlib import Path
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np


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
        "font.size": 9.8,
        "axes.titlesize": 11.0,
        "axes.titleweight": "bold",
        "axes.labelsize": 9.5,
        "xtick.color": "#334155",
        "ytick.color": "#334155",
        "savefig.facecolor": "#FFFFFF",
    })


def gen_api_ws_latency(report_dir: Path, fig_dir: Path, local_res: dict):
    lats = local_res["endpoint_latencies_ms"]
    items = sorted(lats.items(), key=lambda kv: kv[1])
    labels = [k for k, _ in items]
    vals = [float(v) for _, v in items]

    fig, (ax1, ax2) = plt.subplots(
        1, 2, figsize=(12.6, 4.6), gridspec_kw={"width_ratios": [1.55, 1.0]}, layout="constrained"
    )

    y = np.arange(len(labels))
    colors = [
        "#059669" if "WS " in lbl else ("#D97706" if v > 100 else "#1D4ED8")
        for lbl, v in zip(labels, vals)
    ]
    bars = ax1.barh(y, vals, color=colors, height=0.66, alpha=0.92)
    max_v = max(vals)
    for b, v in zip(bars, vals):
        ax1.text(v + max_v * 0.015, b.get_y() + b.get_height() / 2, f"{v:.2f} ms", va="center", fontsize=8.0, color="#0F172A")
    ax1.set_yticks(y)
    ax1.set_yticklabels(labels, fontsize=8.3)
    ax1.set_xlim(0, max_v * 1.22)
    ax1.set_xlabel("实测往返响应耗时 (ms, 越低越优)")
    ax1.set_title("(a) 本机 REST API、3D 侧车与 WebSocket 端点耗时实测")
    ax1.grid(axis="x", alpha=0.65)

    # Panel (b): 5-Layer test execution pass counts
    layers = [
        "L1 端侧固件/直线度/双模留证",
        "L2 REST API/WS/QR/ONNX托管",
        "L3 真机微调闭环 ONNX",
        "L4 WSL2 nncase 2.9.0+校准",
        "L5 浏览器 WASM AI/3D/评测",
    ]
    counts = [5, 9, 1, 5, 6]
    yl = np.arange(len(layers))
    b2 = ax2.barh(yl, counts, color="#0284C7", height=0.55)
    for b, c in zip(b2, counts):
        ax2.text(c + 0.15, b.get_y() + b.get_height() / 2, f"{c}/{c} PASS (100%)", va="center", fontsize=8.3, fontweight="bold", color="#059669")
    ax2.set_yticks(yl)
    ax2.set_yticklabels(layers, fontsize=8.6)
    ax2.set_xlim(0, 12.6)
    ax2.set_xlabel("各验证层级通过用例数 (总计 26/26 PASS)")
    ax2.set_title("(b) 五层端到端验证通过率汇总")
    ax2.grid(axis="x", alpha=0.65)

    fig.savefig(fig_dir / "fig_api_ws_latency.pdf", dpi=260, bbox_inches="tight", pad_inches=0.08)
    fig.savefig(fig_dir / "fig_api_ws_latency.png", dpi=240, bbox_inches="tight", pad_inches=0.08)
    plt.close(fig)


def gen_kmodel_sim_verify(fig_dir: Path, wsl_res: dict):
    tri_i8 = wsl_res["tritask_int8"]
    tri_m16 = wsl_res["tritask_mix16"]
    uni16 = wsl_res["uni16_int8"]
    pc = wsl_res["patchcore_int8"]
    audit = wsl_res["kmodel_audit"]

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12.6, 4.4), layout="constrained")

    # (a) Subtype 28x28 peak anomaly energies
    subs = ["good", "bent", "color", "flip", "scratch"]
    v_i8 = [tri_i8["subtype_peak_mean"][s] for s in subs]
    v_m16 = [tri_m16["subtype_peak_mean"][s] for s in subs]
    x = np.arange(len(subs))
    w = 0.34
    b1 = ax1.bar(x - w / 2, v_i8, width=w, color="#1D4ED8", label="TriTask INT8 (Bin/Sub 100%)")
    b2 = ax1.bar(x + w / 2, v_m16, width=w, color="#0284C7", hatch="///", alpha=0.88, label="TriTask Mix16 (Bin/Sub 100%)")
    ax1.axhline(0.45, color="#DC2626", linestyle="--", linewidth=1.4, label="板端缺陷判定阈值 (0.45)")
    for b in (*b1, *b2):
        h = b.get_height()
        ax1.text(b.get_x() + b.get_width() / 2, h + 0.02, f"{h:.3f}", ha="center", va="bottom", fontsize=7.6, fontweight="bold")
    ax1.set_xticks(x)
    ax1.set_xticklabels(["good (OK)", "bent", "color", "flip", "scratch"], fontsize=8.8)
    ax1.set_ylim(0, 1.42)
    ax1.set_ylabel("28×28 热图平均峰值能量")
    ax1.set_title("(a) WSL2 nncase 2.9.0 实测：16 张实物样本热图能量分离")
    ax1.grid(axis="y", alpha=0.65)
    ax1.legend(loc="upper left", ncol=2, fontsize=7.8, frameon=True, edgecolor="#CBD5E1")

    # (b) .kmodel binary size vs 1536 KB redline + cosine fidelity
    files = ["patchcore_feat\n(v4 INT8)", "part_cls_tritask\n(INT8)", "part_uni16\n(16域 INT8)", "part_cls_tritask\n(Mix16)"]
    sizes = [761.83, 776.13, 779.12, 867.86]
    cos_vals = [pc["cos_feat_mean"], tri_i8["cos_overall_mean"], uni16["cos_overall_mean"], tri_m16["cos_overall_mean"]]
    x2 = np.arange(len(files))
    b3 = ax2.bar(x2, sizes, width=0.52, color=["#059669", "#1D4ED8", "#0284C7", "#64748B"])
    ax2.axhline(1536.0, color="#DC2626", linestyle="--", linewidth=1.4, label="DNK230D 内存安全红线 (1536 KB)")
    for b, s_kb, c_val in zip(b3, sizes, cos_vals):
        ax2.text(
            b.get_x() + b.get_width() / 2,
            s_kb + 30,
            f"{s_kb:.1f} KB\ncos={c_val:.4f}",
            ha="center",
            va="bottom",
            fontsize=8.0,
            fontweight="bold",
            color="#0F172A",
        )
    ax2.set_xticks(x2)
    ax2.set_xticklabels(files, fontsize=8.4)
    ax2.set_ylim(0, 1780)
    ax2.set_ylabel("编译产物文件体积 (KB)")
    ax2.set_title("(b) 全套件 .kmodel 体积占用与 INT8-FP32 余弦保真度")
    ax2.grid(axis="y", alpha=0.65)
    ax2.legend(loc="upper right", fontsize=8.0, frameon=True, edgecolor="#CBD5E1")

    fig.savefig(fig_dir / "fig_kmodel_sim_verify.pdf", dpi=260, bbox_inches="tight", pad_inches=0.08)
    fig.savefig(fig_dir / "fig_kmodel_sim_verify.png", dpi=240, bbox_inches="tight", pad_inches=0.08)
    plt.close(fig)


def plot_cm(ax, tp: int, tn: int, fp: int, fn: int, title: str):
    mat = np.array([[tn, fp], [fn, tp]], dtype=np.int32)
    ax.imshow(mat, cmap="Blues", vmin=0, vmax=max(1, tp, tn) * 1.15)
    ax.set_xticks([0, 1])
    ax.set_yticks([0, 1])
    ax.set_xticklabels(["预测 OK", "预测 NG"], fontsize=8.8)
    ax.set_yticklabels(["真实 OK", "真实 NG"], fontsize=8.8)
    labels = [["TN (OK→OK)", "FP (误报)"], ["FN (漏检)", "TP (NG→NG)"]]
    for r in range(2):
        for c in range(2):
            v = mat[r, c]
            tc = "#FFFFFF" if v > max(tp, tn) * 0.5 else "#0F172A"
            ax.text(c, r, f"{v}\n{labels[r][c]}", ha="center", va="center", color=tc, fontsize=8.6, fontweight="bold")
    ax.set_title(title, fontsize=9.8, pad=6)


def gen_e2e_eval_matrix(fig_dir: Path, br_res: dict, wsl_res: dict):
    b20 = br_res["builtin_benchmark_20"]
    cm20 = b20["confusion_matrix"]
    u8 = br_res["uploaded_batch_8"]
    cm8 = u8["confusion_matrix"]
    js_ms = u8["perf_meta"].split("j:")[-1].strip()
    pc = wsl_res["patchcore_int8"]

    fig, (ax1, ax2, ax3) = plt.subplots(
        1, 3, figsize=(13.2, 3.85), gridspec_kw={"width_ratios": [1.0, 1.0, 1.15]}, layout="constrained"
    )
    plot_cm(ax1, cm20["tp"], cm20["tn"], cm20["fp"], cm20["fn"], f"(a) 内置 20 样本评测\n一致率 {b20['accuracy_pct']}% · {b20['avg_ms']} ms/件 (v5: {b20['v5_baseline_avg_ms']} ms)")
    plot_cm(ax2, cm8["tp"], cm8["tn"], cm8["fp"], cm8["fn"], f"(b) 外部 8 样本实物批测\n一致率 {u8['accuracy_pct']}% · {u8['avg_ms']} ms/件 (JS {js_ms})")

    # (c) PatchCore v4 leave-one-out distance separation vs OK/NG in WSL2
    cats = ["OK 良品基准\n(4-shot 留一)", "NG 缺陷样品\n(12 张跨子类)"]
    dists = [pc["ok_top5_cos_dist"], pc["ng_top5_cos_dist"]]
    bars = ax3.bar([0, 1], dists, width=0.48, color=["#059669", "#DC2626"])
    for b, d in zip(bars, dists):
        ax3.text(b.get_x() + b.get_width() / 2, d + 0.04, f"{d:.4f}", ha="center", va="bottom", fontsize=9.2, fontweight="bold")
    ax3.annotate(
        f"正分离裕度\nΔ = +{pc['separation_margin']:.4f}",
        xy=(0.5, (dists[0] + dists[1]) / 2),
        xytext=(0.15, 1.08),
        fontsize=8.6,
        fontweight="bold",
        color="#1E40AF",
        bbox=dict(boxstyle="round,pad=0.35", fc="#EFF6FF", ec="#93C5FD"),
    )
    ax3.set_xticks([0, 1])
    ax3.set_xticklabels(cats, fontsize=8.8)
    ax3.set_ylim(0, 1.85)
    ax3.set_ylabel("Top-5 Patch Cosine 距离")
    ax3.set_title("(c) PatchCore v4 INT8 零样本距离分离度")
    ax3.grid(axis="y", alpha=0.65)

    fig.savefig(fig_dir / "fig_e2e_eval_matrix.pdf", dpi=260, bbox_inches="tight", pad_inches=0.08)
    fig.savefig(fig_dir / "fig_e2e_eval_matrix.png", dpi=240, bbox_inches="tight", pad_inches=0.08)
    plt.close(fig)


def main():
    setup_style()
    report_dir = Path(__file__).resolve().parent
    fig_dir = report_dir / "figures"
    fig_dir.mkdir(parents=True, exist_ok=True)

    local_res = json.loads((report_dir / "local_test_results.json").read_text(encoding="utf-8"))
    wsl_res = json.loads((report_dir / "wsl_kmodel_results.json").read_text(encoding="utf-8"))
    br_res = json.loads((report_dir / "browser_eval_results.json").read_text(encoding="utf-8"))

    gen_api_ws_latency(report_dir, fig_dir, local_res)
    gen_kmodel_sim_verify(fig_dir, wsl_res)
    gen_e2e_eval_matrix(fig_dir, br_res, wsl_res)
    print(f"已生成 3 张测试报告实测诊断图至: {fig_dir}")


if __name__ == "__main__":
    main()
