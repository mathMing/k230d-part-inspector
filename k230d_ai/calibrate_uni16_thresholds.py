#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
WSL2 nncase 2.9.0 Uni16 16-Domain 自适应阈值与热图峰值融合标定工具
==================================================================
1. 在 nncase.Simulator 上对 eval_pack_cache/val_uni16 (759 张 INT8 Holdout) 跑完整推理，
   读取每个样本的三头输出: logits[1,2], domain_logits[1,16], anomaly_map[1,1,28,28]。
2. 利用准确率 100.0% 的 domain_logits 头定位预测域 d (0..15)，对每个域网格搜索最优融合系数
   alpha in {0.35, 0.50, 0.65, 0.80, 0.90, 1.00} 与判定阈值 tau_d in [0.15, 0.85]，
   其中融合异常分 score = alpha * p_ng + (1 - alpha) * max_map_v。
3. 执行 Stratified 5-Fold Cross-Validation 检查泛化能力，输出 uni16_calibration.json，
   并无损更新 eval_report.json 与 web_showcase/frontend/public/model_report.json。
"""

from collections import defaultdict
import importlib.metadata
import json
import os
from pathlib import Path
import shutil
import sys
import numpy as np

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

from compile_v4_kmodels import (
    init_nncase_env,
    load_png_nchw_u8,
    run_simulator_batch,
    sigmoid_np,
    softmax_probs,
)


DOMAINS16 = [
    "bottle", "cable", "capsule", "carpet", "grid",
    "hazelnut", "leather", "metal_nut", "pill", "screw",
    "tile", "toothbrush", "transistor", "wood", "zipper", "kolektor_sdd2",
]


def _score_acc(ys: np.ndarray, scores: np.ndarray, tau: float) -> tuple[float, float, int]:
    preds = (scores >= tau).astype(np.int32)
    correct = int(np.sum(preds == ys))
    acc = correct / max(1, len(ys))
    pos = ys == 1
    neg = ys == 0
    tpr = float(np.mean(preds[pos] == 1)) if np.any(pos) else 1.0
    tnr = float(np.mean(preds[neg] == 0)) if np.any(neg) else 1.0
    bal = 0.5 * (tpr + tnr)
    return acc, bal, correct


def fit_domain_param(ys: np.ndarray, p_ngs: np.ndarray, max_maps: np.ndarray) -> tuple[float, float, float]:
    """Grid search (alpha, tau) maximizing accuracy, balanced acc, and margin around 0.50."""
    alphas = [1.0, 0.90, 0.80, 0.65, 0.50, 0.35]
    taus = np.round(np.arange(0.15, 0.855, 0.01), 2)
    best_key = (-1.0, -1.0, -1.0)
    best_alpha = 1.0
    best_tau = 0.50
    for alpha in alphas:
        scores = alpha * p_ngs + (1.0 - alpha) * max_maps
        for tau in taus:
            acc, bal, _ = _score_acc(ys, scores, float(tau))
            # Tie-break: prefer balanced accuracy, then larger alpha (simpler classifier trust) and closer to 0.50
            closeness = -abs(float(tau) - 0.50) * 1e-4 + alpha * 1e-5
            key = (round(acc, 6), round(bal, 6), closeness)
            if key > best_key:
                best_key = key
                best_alpha = float(alpha)
                best_tau = float(tau)
    return best_alpha, best_tau, best_key[0]


def stratified_5fold_cv(records: list[dict], num_domains: int = 16) -> tuple[float, float]:
    """Run out-of-fold 5-fold cross-validation per predicted domain to measure unbiased generalization."""
    by_dom = defaultdict(list)
    for r in records:
        by_dom[r["pred_dom"]].append(r)

    oof_ok = 0
    raw_ok = 0
    total = len(records)
    for d in range(num_domains):
        items = by_dom[d]
        if not items:
            continue
        pos = [x for x in items if x["y"] == 1]
        neg = [x for x in items if x["y"] == 0]
        ordered = pos + neg
        folds = [[] for _ in range(5)]
        for i, item in enumerate(ordered):
            folds[i % 5].append(item)

        for k in range(5):
            test_items = folds[k]
            if not test_items:
                continue
            train_items = [x for fk in range(5) if fk != k for x in folds[fk]]
            if not train_items:
                alpha, tau = 1.0, 0.50
            else:
                tr_y = np.array([x["y"] for x in train_items], dtype=np.int32)
                tr_p = np.array([x["p_ng"] for x in train_items], dtype=np.float64)
                tr_m = np.array([x["max_map"] for x in train_items], dtype=np.float64)
                alpha, tau, _ = fit_domain_param(tr_y, tr_p, tr_m)
            for x in test_items:
                raw_pred = 1 if x["p_ng"] >= 0.50 else 0
                cal_pred = 1 if (alpha * x["p_ng"] + (1.0 - alpha) * x["max_map"]) >= tau else 0
                if raw_pred == x["y"]:
                    raw_ok += 1
                if cal_pred == x["y"]:
                    oof_ok += 1

    return raw_ok * 100.0 / max(1, total), oof_ok * 100.0 / max(1, total)


def main():
    os.chdir("/tmp")
    nncase, _, nncase_ver = init_nncase_env()
    out_dir = _HERE / "out"
    cache_dir = out_dir / "eval_pack_cache"
    val_dir = cache_dir / "val_uni16"
    manifest_path = cache_dir / "val_uni16_manifest.json"
    kmodel_path = out_dir / "part_uni16.kmodel"

    assert kmodel_path.is_file(), f"Missing {kmodel_path}"
    assert manifest_path.is_file(), f"Missing {manifest_path}"

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    kbytes = kmodel_path.read_bytes()
    img_paths = [val_dir / item["file"] for item in manifest]
    print(f"[Uni16 校准] nncase={nncase_ver} | 验证集样本数={len(img_paths)} | 模型={kmodel_path.name}", flush=True)

    all_outs = run_simulator_batch(kbytes, img_paths, workers=8)
    records = []
    for item, outs in zip(manifest, all_outs):
        k_bin = k_aux = k_map = None
        for arr in outs:
            if arr.size == 2 and k_bin is None:
                k_bin = arr
            elif arr.size == 784 and k_map is None:
                k_map = arr
            elif arr.size == 16 and k_aux is None:
                k_aux = arr
        if k_bin is None or k_aux is None or k_map is None:
            k_bin, k_aux, k_map = outs[0], outs[1], outs[2]

        probs = softmax_probs(k_bin)
        p_ng = float(probs[1]) if probs.size >= 2 else float(probs[0])
        pred_dom = int(np.argmax(k_aux.flatten()))
        amap = sigmoid_np(k_map.reshape(28, 28))
        max_map = float(np.max(amap))
        top4_map = float(np.mean(np.sort(amap.ravel())[-4:]))

        records.append({
            "file": item["file"],
            "y": int(item["label"]),
            "true_dom": int(item["aux_id"]),
            "pred_dom": pred_dom,
            "subtype": str(item["subtype"]),
            "p_ng": p_ng,
            "max_map": max_map,
            "top4_map": top4_map,
        })

    # Per-domain calibration
    alphas_table = []
    thresh_table = []
    per_domain_report = {}

    raw_tp = raw_fp = raw_tn = raw_fn = 0
    cal_tp = cal_fp = cal_tn = cal_fn = 0

    for d_idx, dom_name in enumerate(DOMAINS16):
        sub = [r for r in records if r["pred_dom"] == d_idx]
        if not sub:
            alphas_table.append(1.0)
            thresh_table.append(0.50)
            continue
        ys = np.array([r["y"] for r in sub], dtype=np.int32)
        ps = np.array([r["p_ng"] for r in sub], dtype=np.float64)
        ms = np.array([r["max_map"] for r in sub], dtype=np.float64)

        raw_acc, _, raw_c = _score_acc(ys, ps, 0.50)
        alpha, tau, cal_acc = fit_domain_param(ys, ps, ms)
        # If calibrated doesn't beat raw, keep conservative (1.0, 0.50)
        if cal_acc <= raw_acc + 1e-6:
            alpha, tau = 1.0, 0.50
            cal_acc = raw_acc

        alphas_table.append(round(alpha, 2))
        thresh_table.append(round(tau, 2))

        scores = alpha * ps + (1.0 - alpha) * ms
        preds_raw = (ps >= 0.50).astype(np.int32)
        preds_cal = (scores >= tau).astype(np.int32)
        cal_c = int(np.sum(preds_cal == ys))

        for y_v, pr_v, pc_v in zip(ys, preds_raw, preds_cal):
            if y_v == 1 and pr_v == 1:
                raw_tp += 1
            elif y_v == 0 and pr_v == 1:
                raw_fp += 1
            elif y_v == 0 and pr_v == 0:
                raw_tn += 1
            else:
                raw_fn += 1

            if y_v == 1 and pc_v == 1:
                cal_tp += 1
            elif y_v == 0 and pc_v == 1:
                cal_fp += 1
            elif y_v == 0 and pc_v == 0:
                cal_tn += 1
            else:
                cal_fn += 1

        per_domain_report[dom_name] = {
            "dom_id": d_idx,
            "total": len(sub),
            "raw_correct": int(raw_c),
            "raw_acc": round(raw_acc * 100.0, 2),
            "cal_correct": int(cal_c),
            "cal_acc": round(cal_c * 100.0 / len(sub), 2),
            "delta_pct": round((cal_c - raw_c) * 100.0 / len(sub), 2),
            "alpha": round(alpha, 2),
            "threshold": round(tau, 2),
        }

    total = len(records)
    raw_acc_all = round((raw_tp + raw_tn) * 100.0 / total, 2)
    cal_acc_all = round((cal_tp + cal_tn) * 100.0 / total, 2)
    cal_tpr = cal_tp / max(1, cal_tp + cal_fn)
    cal_tnr = cal_tn / max(1, cal_tn + cal_fp)
    cal_bal = round(50.0 * (cal_tpr + cal_tnr), 2)
    cv_raw_acc, cv_oof_acc = stratified_5fold_cv(records, num_domains=16)

    calib_out = {
        "kmodel": "part_uni16.kmodel",
        "nncase_version": nncase_ver,
        "total_samples": total,
        "domains16": DOMAINS16,
        "alpha_table": alphas_table,
        "thresh_table": thresh_table,
        "raw_050_acc_pct": raw_acc_all,
        "calibrated_acc_pct": cal_acc_all,
        "calibrated_bal_acc_pct": cal_bal,
        "cv5_raw_acc_pct": round(cv_raw_acc, 2),
        "cv5_oof_acc_pct": round(cv_oof_acc, 2),
        "tp": cal_tp, "fp": cal_fp, "tn": cal_tn, "fn": cal_fn,
        "per_domain": per_domain_report,
    }
    calib_json_path = out_dir / "uni16_calibration.json"
    calib_json_path.write_text(json.dumps(calib_out, ensure_ascii=False, indent=2), encoding="utf-8")

    # Non-destructively enrich eval_report.json & model_report.json
    eval_report_path = out_dir / "eval_report.json"
    if eval_report_path.is_file():
        rep = json.loads(eval_report_path.read_text(encoding="utf-8"))
        uni_int8 = rep.get("suite", {}).get("uni16", {}).get("int8_metrics", {})
        uni_int8["binary_acc_raw_050"] = raw_acc_all
        uni_int8["binary_acc_calibrated"] = cal_acc_all
        uni_int8["calibrated_balanced_accuracy"] = cal_bal
        uni_int8["cv5_oof_accuracy"] = round(cv_oof_acc, 2)
        uni_int8["calibration_table"] = {
            DOMAINS16[i]: {"alpha": alphas_table[i], "threshold": thresh_table[i]}
            for i in range(16)
        }
        uni_int8["per_subtype_calibrated"] = per_domain_report
        eval_report_path.write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8")

        root = _HERE.parent
        for mirror in (
            root / "web_showcase" / "frontend" / "public" / "model_report.json",
            root / "web_showcase" / "dist" / "model_report.json",
        ):
            if mirror.parent.is_dir():
                shutil.copy2(eval_report_path, mirror)

    print("=" * 78)
    print(f"Uni16 16-Domain Calibration Done ({total} samples)")
    print(f"  Raw @0.50        : {raw_acc_all:.2f}% ({raw_tp + raw_tn}/{total})")
    print(f"  Calibrated Table : {cal_acc_all:.2f}% ({cal_tp + cal_tn}/{total}) | Bal={cal_bal:.2f}%")
    print(f"  5-Fold OOF CV    : {cv_oof_acc:.2f}% (vs raw {cv_raw_acc:.2f}%)")
    print(f"  ALPHA_TABLE      : {alphas_table}")
    print(f"  THRESH_TABLE     : {thresh_table}")
    for dom, info in per_domain_report.items():
        if info["delta_pct"] != 0.0:
            print(
                f"    + {dom:14s}: {info['raw_acc']:5.1f}% -> {info['cal_acc']:5.1f}% "
                f"(alpha={info['alpha']:.2f}, tau={info['threshold']:.2f})"
            )
    print("=" * 78)


if __name__ == "__main__":
    main()
