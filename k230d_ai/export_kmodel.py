#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
将 ONNX 模型编译为正点原子 DNK230D (K230) 可运行的 INT8 .kmodel
并在 nncase Simulator 上对全部留出验证集做 INT8 精度与余弦相似度实测。
---------------------------------------------------------------------
推荐在 WSL2 Ubuntu (Python 3.10 + DOTNET_SYSTEM_GLOBALIZATION_INVARIANT=1) 中运行:
  pip install nncase==2.9.0 nncase-kpu==2.9.0 onnxruntime "numpy<2"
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


def cosine_sim(a: np.ndarray, b: np.ndarray) -> float:
    a = a.flatten().astype(np.float32)
    b = b.flatten().astype(np.float32)
    denom = float(np.linalg.norm(a) * np.linalg.norm(b))
    return float(np.dot(a, b) / denom) if denom > 1e-8 else 0.0


def softmax_ng_prob(logits: np.ndarray) -> float:
    flat = logits.flatten().astype(np.float32)
    if flat.size >= 2:
        m = float(max(flat[0], flat[1]))
        e0 = float(np.exp(flat[0] - m))
        e1 = float(np.exp(flat[1] - m))
        return e1 / max(1e-8, e0 + e1)
    v = float(np.clip(flat[0], -20.0, 20.0))
    return float(1.0 / (1.0 + np.exp(-v)))


def compute_metrics(labels: list[int], probs_ng: list[float], subtypes: list[str], thresh: float) -> dict:
    tp = fp = tn = fn = 0
    sub_tot = defaultdict(int)
    sub_ok = defaultdict(int)
    for t, p_ng, sub in zip(labels, probs_ng, subtypes):
        pred = 1 if p_ng >= thresh else 0
        sub_tot[sub] += 1
        if pred == t:
            sub_ok[sub] += 1
        if t == 1 and pred == 1:
            tp += 1
        elif t == 0 and pred == 1:
            fp += 1
        elif t == 0 and pred == 0:
            tn += 1
        else:
            fn += 1

    total = max(1, tp + fp + tn + fn)
    acc = (tp + tn) / total
    prec = tp / max(1, tp + fp)
    rec = tp / max(1, tp + fn)
    f1 = (2.0 * prec * rec / (prec + rec)) if (prec + rec) > 1e-8 else 0.0

    specificity = tn / max(1, tn + fp)
    balanced_acc = 0.5 * (rec + specificity)
    ok_prec = tn / max(1, tn + fn)
    ok_f1 = (2.0 * ok_prec * specificity / (ok_prec + specificity)) if (ok_prec + specificity) > 1e-8 else 0.0
    macro_f1 = 0.5 * (f1 + ok_f1)

    per_subtype = {}
    for sub in sorted(sub_tot.keys()):
        cnt = sub_tot[sub]
        cor = sub_ok[sub]
        per_subtype[sub] = {
            "total": cnt,
            "correct": cor,
            "accuracy": round(cor / max(1, cnt) * 100.0, 2),
        }
    min_sub_acc = min((v["accuracy"] for v in per_subtype.values()), default=0.0)

    return {
        "threshold": thresh,
        "total": tp + fp + tn + fn,
        "accuracy": round(acc * 100.0, 2),
        "balanced_accuracy": round(balanced_acc * 100.0, 2),
        "specificity": round(specificity * 100.0, 2),
        "precision": round(prec * 100.0, 2),
        "recall": round(rec * 100.0, 2),
        "f1": round(f1 * 100.0, 2),
        "macro_f1": round(macro_f1 * 100.0, 2),
        "min_subtype_acc": round(min_sub_acc, 2),
        "tp": tp,
        "tn": tn,
        "fp": fp,
        "fn": fn,
        "per_subtype": per_subtype,
    }


def main():
    out_default = Path(__file__).resolve().parent / "out"
    parser = argparse.ArgumentParser(description="编译 ONNX 为 K230D INT8 .kmodel")
    parser.add_argument("--onnx", type=Path, default=out_default / "part_cls.onnx")
    parser.add_argument("--calib-dir", type=Path, default=out_default / "calib_npy")
    parser.add_argument("--val-dir", type=Path, default=out_default / "val_npy")
    parser.add_argument("--val-manifest", type=Path, default=out_default / "val_manifest.json")
    parser.add_argument("--report", type=Path, default=out_default / "eval_report.json")
    parser.add_argument("--kmodel", type=Path, default=out_default / "part_cls.kmodel")
    args = parser.parse_args()

    spec = importlib.util.find_spec("nncase")
    if spec is None or not spec.origin:
        print("未检测到 nncase，请在 WSL2 Linux (Python 3.10) 中安装：")
        print("  pip install nncase==2.9.0 nncase-kpu==2.9.0 onnxruntime 'numpy<2'")
        sys.exit(1)

    sp_dir = str(Path(spec.origin).resolve().parent.parent)
    os.environ["PATH"] = sp_dir + os.pathsep + os.environ.get("PATH", "")
    if not os.environ.get("NNCASE_PLUGIN_PATH"):
        os.environ["NNCASE_PLUGIN_PATH"] = sp_dir
    import nncase

    if not args.onnx.exists():
        raise FileNotFoundError(f"找不到 ONNX 模型: {args.onnx}，请先导出 ONNX")

    calib_files = sorted(args.calib_dir.glob("*.npy"))
    if not calib_files:
        raise FileNotFoundError(f"找不到校准样本: {args.calib_dir}")

    calib_data = [np.load(p).astype(np.uint8) for p in calib_files]
    _, in_c, in_h, in_w = calib_data[0].shape
    try:
        nncase_ver = importlib.metadata.version("nncase")
    except Exception:
        nncase_ver = getattr(nncase, "__version__", "unknown")

    compile_options = nncase.CompileOptions()
    compile_options.target = "k230"
    compile_options.preprocess = True
    compile_options.input_type = "uint8"
    compile_options.input_shape = [1, int(in_c), int(in_h), int(in_w)]
    compile_options.input_layout = "NCHW"
    compile_options.mean = [0.0] * int(in_c)
    compile_options.std = [255.0] * int(in_c)
    compile_options.input_range = [0.0, 255.0]

    ptq_options = nncase.PTQTensorOptions()
    ptq_options.samples_count = len(calib_data)
    ptq_options.set_tensor_data([calib_data])

    compiler = nncase.Compiler(compile_options)
    with args.onnx.open("rb") as f:
        compiler.import_onnx(f.read(), nncase.ImportOptions())
    compiler.use_ptq(ptq_options)
    compiler.compile()

    kmodel_bytes = compiler.gencode_tobytes()
    args.kmodel.parent.mkdir(parents=True, exist_ok=True)
    args.kmodel.write_bytes(kmodel_bytes)

    versioned_path = args.kmodel.parent / f"{args.kmodel.stem}_nncase{nncase_ver}{args.kmodel.suffix}"
    versioned_path.write_bytes(kmodel_bytes)

    size_kb = len(kmodel_bytes) / 1024.0
    print(f"编译成功 (nncase {nncase_ver}): {args.kmodel} ({size_kb:.1f} KB)")
    print(f"版本归档副本: {versioned_path}")
    if size_kb > 1536:
        print("[警告] 模型超过 1.5 MB，请留意 DNK230D 128MB 内存限制！")

    kmodel_info = {
        "file": str(args.kmodel.name),
        "versioned_file": str(versioned_path.name),
        "size_kb": round(size_kb, 2),
        "input_shape": [1, int(in_c), int(in_h), int(in_w)],
        "nncase_version": nncase_ver,
        "target": "k230",
        "quant_type": "int8_ptq",
        "calib_samples": len(calib_data),
        "built_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    }

    # 使用 nncase Simulator 与 onnxruntime 对留出验证集执行全量 INT8 实测
    try:
        import onnxruntime as ort

        sim = nncase.Simulator()
        sim.load_model(kmodel_bytes)
        sess = ort.InferenceSession(str(args.onnx), providers=["CPUExecutionProvider"])

        if args.val_manifest.exists() and args.val_dir.exists():
            manifest = json.loads(args.val_manifest.read_text(encoding="utf-8"))
            cos_list = []
            labels = []
            probs_ng = []
            subtypes = []
            for item in manifest:
                sample = np.load(args.val_dir / item["file"]).astype(np.uint8)
                sim.set_input_tensor(0, nncase.RuntimeTensor.from_numpy(sample))
                sim.run()
                k_out = sim.get_output_tensor(0).to_numpy()
                o_out = sess.run(None, {"input": sample.astype(np.float32) / 255.0})[0]
                cos_list.append(cosine_sim(o_out, k_out))
                labels.append(int(item["label"]))
                probs_ng.append(softmax_ng_prob(k_out))
                subtypes.append(str(item["subtype"]))

            mean_cos = float(np.mean(cos_list)) if cos_list else 0.0
            min_cos = float(np.min(cos_list)) if cos_list else 0.0
            m50 = compute_metrics(labels, probs_ng, subtypes, thresh=0.50)
            m65 = compute_metrics(labels, probs_ng, subtypes, thresh=0.65)
            kmodel_info["mean_cosine_sim"] = round(mean_cos, 4)
            kmodel_info["min_cosine_sim"] = round(min_cos, 4)
            kmodel_info["int8_metrics"] = m50
            kmodel_info["int8_metrics_at_065"] = m65
            print(
                f"Simulator 全量验证 ({len(labels)} 张) | 平均余弦相似度: {mean_cos:.4f} (最小: {min_cos:.4f})"
            )
            print(
                f"INT8 准确率 (th=0.50): {m50['accuracy']:.1f}% F1={m50['f1']:.1f}% "
                f"(TP={m50['tp']} TN={m50['tn']} FP={m50['fp']} FN={m50['fn']})"
            )
            print(
                f"INT8 准确率 (th=0.65 板端默认): {m65['accuracy']:.1f}% F1={m65['f1']:.1f}% "
                f"(TP={m65['tp']} TN={m65['tn']} FP={m65['fp']} FN={m65['fn']})"
            )
            for sub, info in m50["per_subtype"].items():
                print(f"  - {sub:8s}: {info['correct']}/{info['total']} ({info['accuracy']:.1f}%)")
        else:
            sample = calib_data[0]
            sim.set_input_tensor(0, nncase.RuntimeTensor.from_numpy(sample))
            sim.run()
            k_out = sim.get_output_tensor(0).to_numpy()
            o_out = sess.run(None, {"input": sample.astype(np.float32) / 255.0})[0]
            cos = cosine_sim(o_out, k_out)
            kmodel_info["mean_cosine_sim"] = round(cos, 4)
            kmodel_info["min_cosine_sim"] = round(cos, 4)
            print(f"Simulator 量化余弦相似度: {cos:.4f}")
    except Exception as exc:
        print(f"跳过 Simulator 对比 ({exc})")

    report_data = {}
    if args.report.exists():
        try:
            report_data = json.loads(args.report.read_text(encoding="utf-8"))
        except Exception:
            report_data = {}
    report_data["kmodel"] = kmodel_info
    report_json = json.dumps(report_data, ensure_ascii=False, indent=2)
    args.report.write_text(report_json, encoding="utf-8")
    print(f"已更新评测报告: {args.report}")

    project_root = Path(__file__).resolve().parent.parent
    public_report = project_root / "web_showcase" / "frontend" / "public" / "model_report.json"
    public_report.parent.mkdir(parents=True, exist_ok=True)
    public_report.write_text(report_json, encoding="utf-8")
    dist_dir = project_root / "web_showcase" / "dist"
    if dist_dir.exists():
        shutil.copy2(public_report, dist_dir / "model_report.json")
    print(f"已同步前端静态模型报告: {public_report}")


if __name__ == "__main__":
    main()
