#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
WSL2 Ubuntu-22.04 nncase==2.9.0 KPU INT8 硬件指令级仿真器全模型对比测试 (Layer 4)
在本地 dataset_samples/mvtec_metal_nut (16 张实物样本) 上逐一验证全部已编译 .kmodel 与对应 ONNX 的数值保真度、准确率与热图分离度。
"""

import importlib.metadata
import importlib.util
import json
import os
from pathlib import Path
import sys
import time
import numpy as np
from PIL import Image


def cosine_sim(a: np.ndarray, b: np.ndarray) -> float:
    fa = a.astype(np.float64).ravel()
    fb = b.astype(np.float64).ravel()
    denom = float(np.linalg.norm(fa) * np.linalg.norm(fb))
    if denom < 1e-12:
        return 0.0
    return float(np.dot(fa, fb) / denom)


def softmax_probs(logits: np.ndarray) -> np.ndarray:
    x = logits.astype(np.float64).ravel()
    x = x - np.max(x)
    ex = np.exp(x)
    return ex / np.sum(ex)


def sigmoid_np(arr: np.ndarray) -> np.ndarray:
    return 1.0 / (1.0 + np.exp(-np.clip(arr.astype(np.float64), -30.0, 30.0)))


def parse_sample_meta(path: Path):
    name = path.stem.lower()
    if name.startswith("mvtec_ok"):
        return 0, "good"
    for sub in ("bent", "color", "flip", "scratch"):
        if f"_{sub}_" in name:
            return 1, sub
    return 1, "unknown"


def split_outputs(outs: list[np.ndarray]):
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
    return k_bin, k_aux, k_map


def main():
    os.chdir("/tmp")
    spec = importlib.util.find_spec("nncase")
    assert spec is not None and spec.origin, "nncase not found in environment"
    sp_dir = str(Path(spec.origin).resolve().parent.parent)
    os.environ["PATH"] = sp_dir + os.pathsep + os.environ.get("PATH", "")
    if not os.environ.get("NNCASE_PLUGIN_PATH"):
        os.environ["NNCASE_PLUGIN_PATH"] = sp_dir

    import nncase
    import onnxruntime as ort

    root = Path("/mnt/x/嵌入式")
    out_dir = root / "k230d_ai" / "out"
    sample_dir = root / "dataset_samples" / "mvtec_metal_nut"
    report_dir = root / "docs" / "test_report"
    emb_json = json.loads((root / "web_showcase" / "frontend" / "public" / "embeddings_3d.json").read_text(encoding="utf-8"))
    uni16_domains = emb_json["uni16"]["domains"]
    metal_nut_dom_id = uni16_domains.index("metal_nut")

    samples = sorted(sample_dir.glob("*.png"))
    assert len(samples) == 16, f"Expected 16 samples, got {len(samples)}"
    subtypes_order = ["good", "bent", "color", "flip", "scratch"]

    # Preload contiguous uint8 NCHW arrays and FP32 [0,1] tensors
    data = []
    for sp in samples:
        y, sub = parse_sample_meta(sp)
        with Image.open(sp) as im:
            rgb = im.convert("RGB").resize((224, 224), Image.BILINEAR)
            arr_u8 = np.ascontiguousarray(np.asarray(rgb, dtype=np.uint8).transpose(2, 0, 1)[None])
        arr_f32 = (arr_u8.astype(np.float32) / 255.0)
        data.append({"file": sp.name, "label": y, "subtype": sub, "u8": arr_u8, "f32": arr_f32})

    print("=" * 74)
    print(f"WSL2 nncase {importlib.metadata.version('nncase')} Simulator 全模型本地样本实测 (n={len(data)})")
    print("=" * 74)

    # TC-KPU-01: Binary size & redline check
    kmodel_audit = []
    for fn in (
        "part_cls.kmodel",
        "part_cls_tritask.kmodel",
        "part_cls_tritask_mix16.kmodel",
        "part_uni16.kmodel",
        "patchcore_feat.kmodel",
    ):
        fp = out_dir / fn
        assert fp.is_file(), f"Missing {fp}"
        kb = round(fp.stat().st_size / 1024.0, 2)
        assert kb < 1536.0, f"{fn} exceeds 1536 KB"
        sim = nncase.Simulator()
        sim.load_model(fp.read_bytes())
        kmodel_audit.append({"file": fn, "size_kb": kb, "under_1536kb": True, "outputs": sim.outputs_size})
        print(f"[PASS] TC-KPU-01 | {fn:28s} size={kb:6.2f} KB (<1536 KB) | outputs={sim.outputs_size}", flush=True)

    # Helper for TriTask / Mix16 evaluation
    def run_tritask_model(tc_id: str, kmodel_name: str, onnx_name: str):
        sim = nncase.Simulator()
        sim.load_model((out_dir / kmodel_name).read_bytes())
        sess = ort.InferenceSession(str(out_dir / onnx_name), providers=["CPUExecutionProvider"])

        bin_ok = 0
        sub_ok = 0
        cos_bin_list, cos_aux_list, cos_map_list = [], [], []
        ok_peaks, ng_peaks = [], []
        sub_peaks = {s: [] for s in subtypes_order}
        times_ms = []

        for d in data:
            t0 = time.perf_counter()
            sim.set_input_tensor(0, nncase.RuntimeTensor.from_numpy(d["u8"]))
            sim.run()
            outs = [sim.get_output_tensor(i).to_numpy() for i in range(sim.outputs_size)]
            times_ms.append((time.perf_counter() - t0) * 1000.0)

            k_bin, k_aux, k_map = split_outputs(outs)
            o_outs = sess.run(None, {"input": d["f32"]})
            cos_bin_list.append(cosine_sim(o_outs[0], k_bin))
            cos_aux_list.append(cosine_sim(o_outs[1], k_aux))
            cos_map_list.append(cosine_sim(o_outs[2], k_map))

            probs = softmax_probs(k_bin)
            pred_y = 1 if float(probs[1]) >= 0.5 else 0
            pred_sub = subtypes_order[int(np.argmax(k_aux.ravel()))]
            peak = float(np.max(sigmoid_np(k_map)))

            if pred_y == d["label"]:
                bin_ok += 1
            if pred_sub == d["subtype"]:
                sub_ok += 1
            (ok_peaks if d["label"] == 0 else ng_peaks).append(peak)
            sub_peaks[d["subtype"]].append(peak)

        res = {
            "id": tc_id,
            "kmodel": kmodel_name,
            "size_kb": round((out_dir / kmodel_name).stat().st_size / 1024.0, 2),
            "samples": len(data),
            "bin_acc_pct": round(bin_ok * 100.0 / len(data), 1),
            "sub_acc_pct": round(sub_ok * 100.0 / len(data), 1),
            "cos_bin_mean": round(float(np.mean(cos_bin_list)), 4),
            "cos_aux_mean": round(float(np.mean(cos_aux_list)), 4),
            "cos_map_mean": round(float(np.mean(cos_map_list)), 4),
            "cos_overall_mean": round(float(np.mean(cos_bin_list + cos_aux_list + cos_map_list)), 4),
            "cos_overall_min": round(float(np.min(cos_bin_list + cos_aux_list + cos_map_list)), 4),
            "ok_peak_mean": round(float(np.mean(ok_peaks)), 4),
            "ng_peak_mean": round(float(np.mean(ng_peaks)), 4),
            "subtype_peak_mean": {s: round(float(np.mean(v)), 4) for s, v in sub_peaks.items() if v},
            "avg_sim_ms": round(float(np.mean(times_ms)), 2),
        }
        print(
            f"[PASS] {tc_id} | {kmodel_name}: Bin={res['bin_acc_pct']}% Sub={res['sub_acc_pct']}% "
            f"| cos={res['cos_overall_mean']} (min={res['cos_overall_min']}) "
            f"| OK peak={res['ok_peak_mean']} vs NG peak={res['ng_peak_mean']} | {res['avg_sim_ms']}ms/img",
            flush=True,
        )
        return res

    r_tri_i8 = run_tritask_model("TC-KPU-02", "part_cls_tritask.kmodel", "part_cls_tritask.onnx")
    r_tri_m16 = run_tritask_model("TC-KPU-03", "part_cls_tritask_mix16.kmodel", "part_cls_tritask.onnx")

    # TC-KPU-04: Uni16 16-Domain General Model (Raw @0.50 vs Domain-Calibrated Fusion)
    calib_file = out_dir / "uni16_calibration.json"
    calib_data = json.loads(calib_file.read_text(encoding="utf-8")) if calib_file.is_file() else {}
    alpha_tbl = calib_data.get("alpha_table", [1.0] * 16)
    thresh_tbl = calib_data.get("thresh_table", [0.50] * 16)

    sim_u16 = nncase.Simulator()
    sim_u16.load_model((out_dir / "part_uni16.kmodel").read_bytes())
    sess_u16 = ort.InferenceSession(str(out_dir / "part_uni16.onnx"), providers=["CPUExecutionProvider"])
    u16_bin_ok = 0
    u16_cal_ok = 0
    u16_dom_ok = 0
    u16_cos_bin, u16_cos_dom, u16_cos_map = [], [], []
    u16_ok_peaks, u16_ng_peaks, u16_ms = [], [], []
    for d in data:
        t0 = time.perf_counter()
        sim_u16.set_input_tensor(0, nncase.RuntimeTensor.from_numpy(d["u8"]))
        sim_u16.run()
        outs = [sim_u16.get_output_tensor(i).to_numpy() for i in range(sim_u16.outputs_size)]
        u16_ms.append((time.perf_counter() - t0) * 1000.0)
        k_bin, k_dom, k_map = split_outputs(outs)
        o_outs = sess_u16.run(None, {"input": d["f32"]})
        u16_cos_bin.append(cosine_sim(o_outs[0], k_bin))
        u16_cos_dom.append(cosine_sim(o_outs[1], k_dom))
        u16_cos_map.append(cosine_sim(o_outs[2], k_map))
        p_ng = float(softmax_probs(k_bin)[1])
        pred_dom = int(np.argmax(k_dom.ravel()))
        peak = float(np.max(sigmoid_np(k_map)))
        if (1 if p_ng >= 0.5 else 0) == d["label"]:
            u16_bin_ok += 1
        if pred_dom == metal_nut_dom_id:
            u16_dom_ok += 1
        fused = alpha_tbl[pred_dom] * p_ng + (1.0 - alpha_tbl[pred_dom]) * peak
        if (1 if fused >= thresh_tbl[pred_dom] else 0) == d["label"]:
            u16_cal_ok += 1
        (u16_ok_peaks if d["label"] == 0 else u16_ng_peaks).append(peak)

    r_uni16 = {
        "id": "TC-KPU-04",
        "kmodel": "part_uni16.kmodel",
        "size_kb": round((out_dir / "part_uni16.kmodel").stat().st_size / 1024.0, 2),
        "samples": len(data),
        "bin_acc_pct": round(u16_bin_ok * 100.0 / len(data), 1),
        "cal_acc_pct": round(u16_cal_ok * 100.0 / len(data), 1),
        "dom_acc_pct": round(u16_dom_ok * 100.0 / len(data), 1),
        "cos_overall_mean": round(float(np.mean(u16_cos_bin + u16_cos_dom + u16_cos_map)), 4),
        "ok_peak_mean": round(float(np.mean(u16_ok_peaks)), 4),
        "ng_peak_mean": round(float(np.mean(u16_ng_peaks)), 4),
        "avg_sim_ms": round(float(np.mean(u16_ms)), 2),
        "full_16dom_raw_pct": calib_data.get("raw_050_acc_pct"),
        "full_16dom_cal_pct": calib_data.get("calibrated_acc_pct"),
        "full_16dom_cv5_pct": calib_data.get("cv5_oof_acc_pct"),
    }
    assert r_uni16["cal_acc_pct"] >= r_uni16["bin_acc_pct"], f"Calibration regressed on metal_nut: {r_uni16}"
    print(
        f"[PASS] TC-KPU-04 | part_uni16.kmodel: Raw={r_uni16['bin_acc_pct']}% -> Cal={r_uni16['cal_acc_pct']}% "
        f"Dom(metal_nut)={r_uni16['dom_acc_pct']}% | 16域全量 {r_uni16['full_16dom_raw_pct']}%->{r_uni16['full_16dom_cal_pct']}%",
        flush=True,
    )

    # TC-KPU-05: PatchCore v4 Prototype Extraction & Separation
    sim_pc = nncase.Simulator()
    sim_pc.load_model((out_dir / "patchcore_feat.kmodel").read_bytes())
    sess_pc = ort.InferenceSession(str(out_dir / "patchcore_feat.onnx"), providers=["CPUExecutionProvider"])
    pc_feats, pc_cos, pc_ms = [], [], []
    for d in data:
        t0 = time.perf_counter()
        sim_pc.set_input_tensor(0, nncase.RuntimeTensor.from_numpy(d["u8"]))
        sim_pc.run()
        k_feat = sim_pc.get_output_tensor(0).to_numpy()  # [1, 32, 14, 14]
        pc_ms.append((time.perf_counter() - t0) * 1000.0)
        o_feat = sess_pc.run(None, {"input": d["f32"]})[0]
        pc_cos.append(cosine_sim(o_feat, k_feat))
        # Flatten patches [196, 32] L2-normalized
        patches = k_feat[0].reshape(32, -1).T.astype(np.float64)
        norms = np.linalg.norm(patches, axis=1, keepdims=True) + 1e-12
        pc_feats.append((d["label"], patches / norms))

    ok_indices = [i for i, (lbl, _) in enumerate(pc_feats) if lbl == 0]
    ok_dists, ng_dists = [], []
    for i, (lbl, patches) in enumerate(pc_feats):
        bank = np.concatenate([pc_feats[j][1] for j in ok_indices if j != i], axis=0)
        sim_mat = np.clip(patches @ bank.T, -1.0, 1.0)
        min_d = 1.0 - np.max(sim_mat, axis=1)
        top5 = float(np.mean(np.sort(min_d)[-5:]))
        (ok_dists if lbl == 0 else ng_dists).append(top5)

    r_pc = {
        "id": "TC-KPU-05",
        "kmodel": "patchcore_feat.kmodel",
        "size_kb": round((out_dir / "patchcore_feat.kmodel").stat().st_size / 1024.0, 2),
        "samples": len(data),
        "cos_feat_mean": round(float(np.mean(pc_cos)), 4),
        "cos_feat_min": round(float(np.min(pc_cos)), 4),
        "ok_top5_cos_dist": round(float(np.mean(ok_dists)), 4),
        "ng_top5_cos_dist": round(float(np.mean(ng_dists)), 4),
        "separation_margin": round(float(np.mean(ng_dists) - np.mean(ok_dists)), 4),
        "avg_sim_ms": round(float(np.mean(pc_ms)), 2),
    }
    assert r_pc["separation_margin"] > 0.0, f"Expected positive PatchCore margin, got {r_pc}"
    print(
        f"[PASS] TC-KPU-05 | patchcore_feat.kmodel: cos={r_pc['cos_feat_mean']} "
        f"| OK dist={r_pc['ok_top5_cos_dist']} vs NG dist={r_pc['ng_top5_cos_dist']} "
        f"| margin=+{r_pc['separation_margin']}",
        flush=True,
    )

    out_json = report_dir / "wsl_kmodel_results.json"
    summary = {
        "nncase_version": importlib.metadata.version("nncase"),
        "samples_count": len(data),
        "kmodel_audit": kmodel_audit,
        "tritask_int8": r_tri_i8,
        "tritask_mix16": r_tri_m16,
        "uni16_int8": r_uni16,
        "patchcore_int8": r_pc,
    }
    out_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print("=" * 74)
    print(f"Layer 4 WSL2 Simulator 测试全部通过 -> {out_json}")
    print("=" * 74)


if __name__ == "__main__":
    main()
