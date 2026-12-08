#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
WSL2 nncase 2.9.0 全栈模型编译与 Simulator 全量评测工具
------------------------------------------------------------------
编译与验证 4 个端侧 .kmodel 产物:
  1. part_cls_tritask.kmodel (INT8, 同时同步为 part_cls.kmodel 与 part_cls_nncase2.9.0.kmodel)
  2. part_cls_tritask_mix16.kmodel (INT16 激活 + INT8 权重混合精度对比)
  3. part_multicat.kmodel (6 品类工业通用三合一模型 INT8)
  4. patchcore_feat.kmodel (PatchCore-Lite 无监督现场自学习特征器 INT8)
"""

import argparse
from collections import defaultdict
import importlib.metadata
import importlib.util
import json
import os
from pathlib import Path
import shutil
import sys
import time
import numpy as np

METAL_NUT_SUBTYPES = ["good", "bent", "color", "flip", "scratch"]
ALL6_CATEGORIES = ["metal_nut", "bottle", "cable", "capsule", "pill", "screw"]


def roc_auc_numpy(y_true: np.ndarray, y_score: np.ndarray) -> float:
    y_true = np.asarray(y_true, dtype=np.int32).ravel()
    y_score = np.asarray(y_score, dtype=np.float64).ravel()
    if int((y_true == 1).sum()) == 0 or int((y_true == 0).sum()) == 0:
        return 0.0
    order = np.argsort(-y_score, kind="mergesort")
    y_sorted = y_true[order]
    s_sorted = y_score[order]
    distinct = np.where(np.diff(s_sorted) != 0)[0]
    thr = np.r_[distinct, y_sorted.size - 1]
    tps = np.r_[0, np.cumsum(y_sorted)[thr]]
    fps = np.r_[0, (1 + thr) - np.cumsum(y_sorted)[thr]]
    trapz_fn = getattr(np, "trapezoid", None) or getattr(np, "trapz")
    return float(trapz_fn(tps / max(1, tps[-1]), fps / max(1, fps[-1])))


def cosine_sim(a: np.ndarray, b: np.ndarray) -> float:
    a = a.flatten().astype(np.float32)
    b = b.flatten().astype(np.float32)
    denom = float(np.linalg.norm(a) * np.linalg.norm(b))
    return float(np.dot(a, b) / denom) if denom > 1e-8 else 0.0


def sigmoid_np(x: np.ndarray) -> np.ndarray:
    x = np.clip(x.astype(np.float32), -20.0, 20.0)
    return 1.0 / (1.0 + np.exp(-x))


def softmax_probs(logits: np.ndarray) -> np.ndarray:
    z = logits.flatten().astype(np.float32)
    z = z - np.max(z)
    e = np.exp(z)
    return e / max(1e-8, float(np.sum(e)))


def compile_onnx_to_kmodel(nncase, onnx_path: Path, calib_dir: Path, out_kmodel: Path,
                           quant_mode: str = "int8") -> tuple[bytes, float, str]:
    calib_files = sorted(calib_dir.glob("*.npy"))
    if not calib_files:
        raise FileNotFoundError(f"找不到校准集: {calib_dir}")
    calib_data = [np.load(p).astype(np.uint8) for p in calib_files]
    _, in_c, in_h, in_w = calib_data[0].shape

    co = nncase.CompileOptions()
    co.target = "k230"
    co.preprocess = True
    co.input_type = "uint8"
    co.input_shape = [1, int(in_c), int(in_h), int(in_w)]
    co.input_layout = "NCHW"
    co.mean = [0.0] * int(in_c)
    co.std = [255.0] * int(in_c)
    co.input_range = [0.0, 255.0]

    ptq = nncase.PTQTensorOptions()
    ptq.samples_count = len(calib_data)
    ptq.set_tensor_data([calib_data])
    if quant_mode == "mix_int16":
        try:
            ptq.quant_type = "int16"
            ptq.w_quant_type = "uint8"
            ptq.use_mse_quant_w = True
        except Exception as exc:
            print(f"[提示] mix_int16 部分 PTQ 选项回退默认值: {exc}", flush=True)

    compiler = nncase.Compiler(co)
    compiler.import_onnx(onnx_path.read_bytes(), nncase.ImportOptions())
    compiler.use_ptq(ptq)
    compiler.compile()

    kbytes = compiler.gencode_tobytes()
    out_kmodel.parent.mkdir(parents=True, exist_ok=True)
    out_kmodel.write_bytes(kbytes)
    size_kb = round(len(kbytes) / 1024.0, 2)
    print(f"编译完成 [{quant_mode}]: {out_kmodel.name} ({size_kb:.2f} KB)", flush=True)
    return kbytes, size_kb, quant_mode


def eval_tritask_simulator(nncase, ort, kbytes: bytes, onnx_path: Path, val_dir: Path,
                           manifest_path: Path, save_heatmap_dir: Path | None = None) -> dict:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    sim = nncase.Simulator()
    sim.load_model(kbytes)
    sess = ort.InferenceSession(str(onnx_path), providers=["CPUExecutionProvider"])

    cos_bin, cos_aux, cos_map = [], [], []
    ys, p_ngs, a_ts, a_ps, m_ts, m_ps, tags = [], [], [], [], [], [], []
    heatmap_meta = []
    saved_subtypes = set()

    if save_heatmap_dir is not None:
        save_heatmap_dir.mkdir(parents=True, exist_ok=True)

    for idx, item in enumerate(manifest):
        x_u8 = np.load(val_dir / item["file"]).astype(np.uint8)
        gt_mask = np.load(val_dir / item["mask_file"]).astype(np.uint8)

        sim.set_input_tensor(0, nncase.RuntimeTensor.from_numpy(x_u8))
        sim.run()
        outs = [sim.get_output_tensor(i).to_numpy() for i in range(sim.outputs_size)]
        if idx == 0:
            print(f"[Simulator 输出张量序] {onnx_path.name}: {[list(o.shape) for o in outs]}", flush=True)
        k_bin = k_aux = k_map = None
        for arr in outs:
            if arr.size == 2 and k_bin is None:
                k_bin = arr
            elif arr.size == 784 and k_map is None:
                k_map = arr
            elif k_aux is None:
                k_aux = arr
        if k_bin is None or k_aux is None or k_map is None:
            k_bin, k_aux, k_map = outs[0], outs[1], outs[2]

        o_outs = sess.run(None, {"input": x_u8.astype(np.float32) / 255.0})
        cos_bin.append(cosine_sim(o_outs[0], k_bin))
        cos_aux.append(cosine_sim(o_outs[1], k_aux))
        cos_map.append(cosine_sim(o_outs[2], k_map))

        probs = softmax_probs(k_bin)
        p_ng = float(probs[1]) if probs.size >= 2 else float(probs[0])
        aux_pred = int(np.argmax(k_aux.flatten()))
        amap_prob = sigmoid_np(k_map.reshape(28, 28))

        ys.append(int(item["label"]))
        p_ngs.append(p_ng)
        a_ts.append(int(item["aux_id"]))
        a_ps.append(aux_pred)
        m_ts.append(gt_mask)
        m_ps.append(amap_prob)
        sub = str(item["subtype"])
        tags.append(sub)

        if save_heatmap_dir is not None and sub not in saved_subtypes and sub in METAL_NUT_SUBTYPES:
            # 优先挑有前景 GT 掩码且预测准确的代表样本用于手册插图
            if sub == "good" or int(gt_mask.sum()) > 0:
                saved_subtypes.add(sub)
                h_file = f"heatmap_{sub}.npy"
                g_file = f"gtmask_{sub}.npy"
                np.save(save_heatmap_dir / h_file, amap_prob.astype(np.float32))
                np.save(save_heatmap_dir / g_file, gt_mask.astype(np.uint8))
                heatmap_meta.append({
                    "subtype": sub,
                    "src": item["src"],
                    "heatmap_file": h_file,
                    "gt_file": g_file,
                    "pred_label": "NG" if p_ng >= 0.50 else "OK",
                    "pred_conf": round(max(p_ng, 1.0 - p_ng), 4),
                    "pred_subtype": METAL_NUT_SUBTYPES[aux_pred] if aux_pred < len(METAL_NUT_SUBTYPES) else str(aux_pred),
                })

    if save_heatmap_dir is not None and heatmap_meta:
        (save_heatmap_dir / "meta.json").write_text(json.dumps(heatmap_meta, ensure_ascii=False, indent=2), encoding="utf-8")

    tp = fp = tn = fn = 0
    aux_ok = 0
    sub_tot = defaultdict(int)
    sub_ok = defaultdict(int)
    for y, p, at, ap, tag in zip(ys, p_ngs, a_ts, a_ps, tags):
        pred = 1 if p >= 0.50 else 0
        sub_tot[tag] += 1
        if pred == y:
            sub_ok[tag] += 1
        if at == ap:
            aux_ok += 1
        if y == 1 and pred == 1:
            tp += 1
        elif y == 0 and pred == 1:
            fp += 1
        elif y == 0 and pred == 0:
            tn += 1
        else:
            fn += 1

    total = max(1, tp + fp + tn + fn)
    acc = (tp + tn) / total
    prec = tp / max(1, tp + fp)
    rec = tp / max(1, tp + fn)
    spec = tn / max(1, tn + fp)
    bal_acc = 0.5 * (rec + spec)
    f1 = (2.0 * prec * rec / (prec + rec)) if (prec + rec) > 1e-8 else 0.0
    ok_prec = tn / max(1, tn + fn)
    ok_f1 = (2.0 * ok_prec * spec / (ok_prec + spec)) if (ok_prec + spec) > 1e-8 else 0.0
    macro_f1 = 0.5 * (f1 + ok_f1)

    pix_auroc = roc_auc_numpy(np.concatenate([m.ravel() for m in m_ts]), np.concatenate([m.ravel() for m in m_ps]))
    ious = []
    for y, mt, mp in zip(ys, m_ts, m_ps):
        if y == 1 and mt.sum() > 0:
            mp_b = mp >= 0.45
            mt_b = mt > 0
            u = int((mp_b | mt_b).sum())
            if u > 0:
                ious.append(int((mp_b & mt_b).sum()) / u)

    per_sub = {
        k: {"total": sub_tot[k], "correct": sub_ok[k], "accuracy": round(sub_ok[k] / max(1, sub_tot[k]) * 100.0, 2)}
        for k in sorted(sub_tot.keys())
    }
    return {
        "total": total,
        "accuracy": round(acc * 100.0, 2),
        "balanced_accuracy": round(bal_acc * 100.0, 2),
        "precision": round(prec * 100.0, 2),
        "recall": round(rec * 100.0, 2),
        "f1": round(f1 * 100.0, 2),
        "macro_f1": round(macro_f1 * 100.0, 2),
        "aux_accuracy": round(aux_ok / total * 100.0, 2),
        "pixel_auroc": round(pix_auroc, 4),
        "ng_mask_iou": round(float(np.mean(ious)) if ious else 0.0, 4),
        "tp": tp, "tn": tn, "fp": fp, "fn": fn,
        "per_subtype": per_sub,
        "mean_cosine_sim": round(float(np.mean(cos_bin)), 4),
        "min_cosine_sim": round(float(np.min(cos_bin)), 4),
        "aux_cosine_sim": round(float(np.mean(cos_aux)), 4),
        "map_cosine_sim": round(float(np.mean(cos_map)), 4),
    }


def eval_patchcore_simulator(nncase, ort, kbytes: bytes, onnx_path: Path, pc_dir: Path,
                             manifest_path: Path, max_protos: int = 256) -> dict:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    sim = nncase.Simulator()
    sim.load_model(kbytes)
    sess = ort.InferenceSession(str(onnx_path), providers=["CPUExecutionProvider"])

    feat_cos = []
    per_cat = {}
    for cat, info in manifest.items():
        protos = []
        for fn in info["bank"]:
            x_u8 = np.load(pc_dir / fn).astype(np.uint8)
            sim.set_input_tensor(0, nncase.RuntimeTensor.from_numpy(x_u8))
            sim.run()
            k_f = sim.get_output_tensor(0).to_numpy()[0]  # (32, 14, 14)
            if len(feat_cos) < 10:
                o_f = sess.run(None, {"input": x_u8.astype(np.float32) / 255.0})[0][0]
                feat_cos.append(cosine_sim(o_f, k_f))
            vecs = k_f.reshape(k_f.shape[0], -1).T
            vecs = vecs / (np.linalg.norm(vecs, axis=1, keepdims=True) + 1e-8)
            protos.append(vecs)
        bank = np.concatenate(protos, axis=0)
        if len(bank) > max_protos:
            idx = np.linspace(0, len(bank) - 1, max_protos, dtype=int)
            bank = bank[idx]

        ys, scores, m_trues, m_scores = [], [], [], []
        for item in info["tests"]:
            x_u8 = np.load(pc_dir / item["file"]).astype(np.uint8)
            gt14 = np.load(pc_dir / item["mask_file"]).astype(np.uint8)
            sim.set_input_tensor(0, nncase.RuntimeTensor.from_numpy(x_u8))
            sim.run()
            k_f = sim.get_output_tensor(0).to_numpy()[0]
            vecs = k_f.reshape(k_f.shape[0], -1).T
            vecs = vecs / (np.linalg.norm(vecs, axis=1, keepdims=True) + 1e-8)
            dists = 1.0 - np.max(vecs @ bank.T, axis=1)
            ys.append(int(item["label"]))
            scores.append(float(np.mean(np.sort(dists)[-5:])))
            m_trues.append(gt14.ravel())
            m_scores.append(dists)

        per_cat[cat] = {
            "bank_images": len(info["bank"]),
            "bank_protos": int(len(bank)),
            "bank_ram_kb": round(bank.nbytes / 1024.0, 2),
            "test_total": len(ys),
            "image_auroc": round(roc_auc_numpy(np.array(ys), np.array(scores)), 4),
            "pixel_auroc": round(roc_auc_numpy(np.concatenate(m_trues), np.concatenate(m_scores)), 4),
        }

    avg_img = float(np.mean([v["image_auroc"] for v in per_cat.values()])) if per_cat else 0.0
    avg_pix = float(np.mean([v["pixel_auroc"] for v in per_cat.values()])) if per_cat else 0.0
    return {
        "mean_cosine_sim": round(float(np.mean(feat_cos)) if feat_cos else 0.0, 4),
        "avg_image_auroc": round(avg_img, 4),
        "avg_pixel_auroc": round(avg_pix, 4),
        "per_category": per_cat,
    }


def main():
    out_dir = Path(__file__).resolve().parent / "out"
    spec = importlib.util.find_spec("nncase")
    if spec is None or not spec.origin:
        print("未检测到 nncase，请在 WSL2 Linux (Python 3.10) 中安装 nncase==2.9.0", file=sys.stderr)
        sys.exit(1)
    sp_dir = str(Path(spec.origin).resolve().parent.parent)
    os.environ["PATH"] = sp_dir + os.pathsep + os.environ.get("PATH", "")
    if not os.environ.get("NNCASE_PLUGIN_PATH"):
        os.environ["NNCASE_PLUGIN_PATH"] = sp_dir

    import nncase
    import onnxruntime as ort

    nncase_ver = importlib.metadata.version("nncase")
    suite_fp32 = {}
    fp32_path = out_dir / "suite_fp32_report.json"
    if fp32_path.exists():
        suite_fp32 = json.loads(fp32_path.read_text(encoding="utf-8"))

    # 1) TriTask INT8 + 同步默认 part_cls.kmodel
    tri_onnx = out_dir / "part_cls_tritask.onnx"
    kb_tri_i8, sz_tri_i8, _ = compile_onnx_to_kmodel(
        nncase, tri_onnx, out_dir / "calib_tritask_npy", out_dir / "part_cls_tritask.kmodel", "int8"
    )
    shutil.copy2(out_dir / "part_cls_tritask.kmodel", out_dir / "part_cls.kmodel")
    shutil.copy2(out_dir / "part_cls_tritask.kmodel", out_dir / f"part_cls_nncase{nncase_ver}.kmodel")
    m_tri_i8 = eval_tritask_simulator(
        nncase, ort, kb_tri_i8, tri_onnx, out_dir / "val_tritask_npy",
        out_dir / "val_tritask_manifest.json", save_heatmap_dir=out_dir / "sim_heatmaps",
    )
    print(f"[TriTask INT8] acc={m_tri_i8['accuracy']}% bal={m_tri_i8['balanced_accuracy']}% "
          f"sub={m_tri_i8['aux_accuracy']}% pix_auroc={m_tri_i8['pixel_auroc']} cos={m_tri_i8['mean_cosine_sim']}", flush=True)

    # 2) TriTask Mixed INT16 对比
    kb_tri_m16, sz_tri_m16, _ = compile_onnx_to_kmodel(
        nncase, tri_onnx, out_dir / "calib_tritask_npy", out_dir / "part_cls_tritask_mix16.kmodel", "mix_int16"
    )
    m_tri_m16 = eval_tritask_simulator(
        nncase, ort, kb_tri_m16, tri_onnx, out_dir / "val_tritask_npy",
        out_dir / "val_tritask_manifest.json", save_heatmap_dir=None,
    )
    print(f"[TriTask Mix16] size={sz_tri_m16}KB acc={m_tri_m16['accuracy']}% "
          f"sub={m_tri_m16['aux_accuracy']}% pix_auroc={m_tri_m16['pixel_auroc']} cos={m_tri_m16['mean_cosine_sim']}", flush=True)

    # 3) MultiCat 6品类通用模型 INT8
    mc_onnx = out_dir / "part_multicat.onnx"
    kb_mc, sz_mc, _ = compile_onnx_to_kmodel(
        nncase, mc_onnx, out_dir / "calib_multicat_npy", out_dir / "part_multicat.kmodel", "int8"
    )
    m_mc = eval_tritask_simulator(
        nncase, ort, kb_mc, mc_onnx, out_dir / "val_multicat_npy",
        out_dir / "val_multicat_manifest.json", save_heatmap_dir=None,
    )
    print(f"[MultiCat INT8 (本地3品类留出)] size={sz_mc}KB acc={m_mc['accuracy']}% bal={m_mc['balanced_accuracy']}% "
          f"cat_acc={m_mc['aux_accuracy']}% pix_auroc={m_mc['pixel_auroc']} cos={m_mc['mean_cosine_sim']}", flush=True)

    # 4) PatchCore-Lite 免训练特征器 INT8
    pc_onnx = out_dir / "patchcore_feat.onnx"
    kb_pc, sz_pc, _ = compile_onnx_to_kmodel(
        nncase, pc_onnx, out_dir / "calib_multicat_npy", out_dir / "patchcore_feat.kmodel", "int8"
    )
    m_pc = eval_patchcore_simulator(
        nncase, ort, kb_pc, pc_onnx, out_dir / "patchcore_npy", out_dir / "patchcore_manifest.json"
    )
    print(f"[PatchCore INT8] size={sz_pc}KB avg_img_auroc={m_pc['avg_image_auroc']} "
          f"avg_pix_auroc={m_pc['avg_pixel_auroc']} cos={m_pc['mean_cosine_sim']}", flush=True)

    # 汇总报告（保持前端兼容易读字段 + suite 详表）
    tri_fp32 = suite_fp32.get("tritask", {})
    mc_fp32 = suite_fp32.get("multicat", {})
    pc_fp32 = suite_fp32.get("patchcore", {})

    merged = {
        "dataset": tri_fp32.get("dataset", "MVTec AD · metal_nut"),
        "arch": "MobileNetV2TriTask",
        "input_shape": [1, 3, 224, 224],
        "outputs": ["logits [1,2]", "subtype_logits [1,5]", "anomaly_map [1,1,28,28]"],
        "param_count": tri_fp32.get("param_count", 556792),
        "device": suite_fp32.get("device", "NVIDIA L4"),
        "epochs": 60,
        "train_pool_size": 299,
        "val_size": m_tri_i8["total"],
        "teacher_arch": tri_fp32.get("teacher_arch", "ResNet50TriTaskTeacher"),
        "teacher_metrics": tri_fp32.get("teacher_metrics"),
        "fp32_metrics": tri_fp32.get("fp32_metrics"),
        "kmodel": {
            "file": "part_cls.kmodel",
            "versioned_file": f"part_cls_nncase{nncase_ver}.kmodel",
            "size_kb": sz_tri_i8,
            "input_shape": [1, 3, 224, 224],
            "nncase_version": nncase_ver,
            "target": "k230",
            "quant_type": "int8_ptq",
            "built_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "mean_cosine_sim": m_tri_i8["mean_cosine_sim"],
            "min_cosine_sim": m_tri_i8["min_cosine_sim"],
            "int8_metrics": m_tri_i8,
        },
        "suite": {
            "tritask_int8": {"file": "part_cls_tritask.kmodel", "size_kb": sz_tri_i8, "metrics": m_tri_i8},
            "tritask_mix16": {"file": "part_cls_tritask_mix16.kmodel", "size_kb": sz_tri_m16, "metrics": m_tri_m16},
            "multicat": {
                "file": "part_multicat.kmodel",
                "size_kb": sz_mc,
                "categories": ALL6_CATEGORIES,
                "train_real_size": mc_fp32.get("train_real_size", 0),
                "fp32_val_size": mc_fp32.get("val_size", 0),
                "fp32_metrics": mc_fp32.get("fp32_metrics"),
                "cat_stats": mc_fp32.get("cat_stats"),
                "int8_metrics": m_mc,
            },
            "patchcore": {
                "file": "patchcore_feat.kmodel",
                "size_kb": sz_pc,
                "param_count": pc_fp32.get("param_count", 0),
                "out_dim": 32,
                "fp32_eval": pc_fp32.get("fp32_eval"),
                "int8_eval": m_pc,
            },
        },
    }

    report_json = json.dumps(merged, ensure_ascii=False, indent=2)
    (out_dir / "eval_report.json").write_text(report_json, encoding="utf-8")

    project_root = Path(__file__).resolve().parent.parent
    pub_report = project_root / "web_showcase" / "frontend" / "public" / "model_report.json"
    pub_report.parent.mkdir(parents=True, exist_ok=True)
    pub_report.write_text(report_json, encoding="utf-8")
    dist_dir = project_root / "web_showcase" / "dist"
    if dist_dir.exists():
        shutil.copy2(pub_report, dist_dir / "model_report.json")
    print("全部模型编译与 Simulator 全量评测完成，报告已同步！", flush=True)


if __name__ == "__main__":
    main()
