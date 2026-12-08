#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
WSL2 nncase 2.9.0 v4.0 全 16 域编译器与 Simulator 全量评测工具
------------------------------------------------------------------
功能：
  1. 解压 Colab 导出的 eval_pack_v4.zip 至 k230d_ai/out/eval_pack_cache/
  2. 编译 part_uni16.onnx -> part_uni16.kmodel (INT8, < 1536 KB)
     并在 nncase 2.9.0 Simulator 上实测全 16 域 (MVTec 15 类 + KolektorSDD2)
  3. 编译 patchcore_feat.onnx -> patchcore_feat.kmodel (INT8, < 1536 KB)
     并在 6 个零样本目标域 (含 screw_raw vs screw_aligned 消融) 上实测
  4. 无损合并进 k230d_ai/out/eval_report.json（完整保留 v3.0 tritask_int8 / tritask_mix16 / v3_baseline），
     并同步至 web_showcase/frontend/public/model_report.json 与 web_showcase/dist/model_report.json
  5. 支持 --custom-only 编译真机微调产物 part_cls_custom.onnx -> part_cls_custom.kmodel
"""

import argparse
import atexit
from collections import defaultdict
import importlib.metadata
import importlib.util
import json
import multiprocessing as mp
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time
import zipfile
import numpy as np
from PIL import Image

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

from compile_suite_kmodels import (
    compile_onnx_to_kmodel,
    cosine_sim,
    roc_auc_numpy,
    sigmoid_np,
    softmax_probs,
)


def init_nncase_env():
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
    return nncase, ort, importlib.metadata.version("nncase")


def load_png_nchw_u8(img_path: Path) -> np.ndarray:
    with Image.open(img_path) as im:
        arr = np.asarray(im.convert("RGB"), dtype=np.uint8)
    # 必须保证 C 连续内存，避免 nncase.RuntimeTensor.from_numpy 按 HWC 交错读取步长
    return np.ascontiguousarray(arr.transpose(2, 0, 1)[None])


def load_mask_bin(mask_path: Path) -> np.ndarray:
    with Image.open(mask_path) as im:
        arr = np.asarray(im.convert("L"), dtype=np.uint8)
    return (arr >= 64).astype(np.int32)


def compile_onnx_from_png_or_npy(nncase, onnx_path: Path, calib_dir: Path, out_kmodel: Path) -> tuple[bytes, float]:
    npy_files = sorted(calib_dir.glob("*.npy"))
    png_files = sorted(calib_dir.glob("*.png"))
    if npy_files:
        calib_data = [np.load(p).astype(np.uint8) for p in npy_files]
    elif png_files:
        calib_data = [load_png_nchw_u8(p) for p in png_files]
    else:
        raise FileNotFoundError(f"校准目录为空: {calib_dir}")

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

    compiler = nncase.Compiler(co)
    compiler.import_onnx(onnx_path.read_bytes(), nncase.ImportOptions())
    compiler.use_ptq(ptq)
    compiler.compile()

    kbytes = compiler.gencode_tobytes()
    out_kmodel.parent.mkdir(parents=True, exist_ok=True)
    out_kmodel.write_bytes(kbytes)
    size_kb = round(len(kbytes) / 1024.0, 2)
    print(f"编译完成 [int8]: {out_kmodel.name} ({size_kb:.2f} KB, calib={len(calib_data)})", flush=True)
    if size_kb >= 1536.0:
        raise RuntimeError(f"{out_kmodel.name} 体积 {size_kb:.2f} KB 超出 1536 KB 安全上限!")
    return kbytes, size_kb


_SIM_GLOBAL = {}


def _sim_worker_init(kbytes: bytes):
    # nncase.Simulator 会在 cwd 下读写 gmodel_dump_dir/<id>/；隔离至独立 /tmp 目录彻底消除多进程竞争
    td = tempfile.mkdtemp(prefix=f"nncase_sim_{os.getpid()}_")
    os.chdir(td)
    atexit.register(shutil.rmtree, td, True)
    nncase, _, _ = init_nncase_env()
    sim = nncase.Simulator()
    sim.load_model(kbytes)
    _SIM_GLOBAL["nncase"] = nncase
    _SIM_GLOBAL["sim"] = sim


def _sim_worker_infer(img_path_str: str):
    nncase = _SIM_GLOBAL["nncase"]
    sim = _SIM_GLOBAL["sim"]
    x_u8 = load_png_nchw_u8(Path(img_path_str))
    sim.set_input_tensor(0, nncase.RuntimeTensor.from_numpy(x_u8))
    sim.run()
    return [sim.get_output_tensor(i).to_numpy() for i in range(sim.outputs_size)]


def run_simulator_batch(kbytes: bytes, img_paths: list[Path], workers: int = 8) -> list[list[np.ndarray]]:
    if workers <= 1 or len(img_paths) <= 4:
        nncase, _, _ = init_nncase_env()
        sim = nncase.Simulator()
        sim.load_model(kbytes)
        res = []
        for p in img_paths:
            x_u8 = load_png_nchw_u8(p)
            sim.set_input_tensor(0, nncase.RuntimeTensor.from_numpy(x_u8))
            sim.run()
            res.append([sim.get_output_tensor(i).to_numpy() for i in range(sim.outputs_size)])
        return res

    ctx = mp.get_context("spawn")
    path_strs = [str(p) for p in img_paths]
    results = []
    with ctx.Pool(processes=min(workers, len(path_strs)), initializer=_sim_worker_init, initargs=(kbytes,)) as pool:
        for idx, outs in enumerate(pool.imap(_sim_worker_infer, path_strs, chunksize=8), 1):
            results.append(outs)
            if idx % 100 == 0 or idx == len(path_strs):
                print(f"  [Simulator 进度] {idx}/{len(path_strs)}", flush=True)
    return results


def eval_uni16_simulator(nncase, ort, kbytes: bytes, onnx_path: Path,
                         val_dir: Path, manifest_path: Path, num_domains: int = 16, workers: int = 8) -> dict:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    sess = ort.InferenceSession(str(onnx_path), providers=["CPUExecutionProvider"])
    img_paths = [val_dir / item["file"] for item in manifest]
    all_outs = run_simulator_batch(kbytes, img_paths, workers=workers)

    cos_bin, cos_aux, cos_map = [], [], []
    ys, p_ngs, a_ts, a_ps, m_ts, m_ps, tags = [], [], [], [], [], [], []

    for idx, (item, outs) in enumerate(zip(manifest, all_outs)):
        x_u8 = load_png_nchw_u8(val_dir / item["file"])
        gt_mask = load_mask_bin(val_dir / item["mask_file"])
        if idx == 0:
            print(f"[Uni16 Simulator 输出张量序] {[list(o.shape) for o in outs]}", flush=True)

        # 按张量大小稳定匹配输出头 (避免 nncase 图优化重排 0/1/2 索引)
        k_bin = k_aux = k_map = None
        for arr in outs:
            if arr.size == 2 and k_bin is None:
                k_bin = arr
            elif arr.size == 784 and k_map is None:
                k_map = arr
            elif arr.size == num_domains and k_aux is None:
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
        tags.append(str(item["subtype"]))

    tp = fp = tn = fn = 0
    aux_ok = 0
    sub_tot = defaultdict(int)
    sub_ok = defaultdict(int)
    sub_ys = defaultdict(list)
    sub_ps = defaultdict(list)
    for y, p, at, ap, tag in zip(ys, p_ngs, a_ts, a_ps, tags):
        pred = 1 if p >= 0.50 else 0
        sub_tot[tag] += 1
        sub_ys[tag].append(y)
        sub_ps[tag].append(p)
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

    total = len(ys)
    acc = (tp + tn) / max(1, total)
    tpr = tp / max(1, tp + fn)
    tnr = tn / max(1, tn + fp)
    bal_acc = 0.5 * (tpr + tnr)
    img_auroc = roc_auc_numpy(np.array(ys), np.array(p_ngs))

    fg_trues, fg_preds = [], []
    for y, mt, mp in zip(ys, m_ts, m_ps):
        if y == 1 or int(mt.sum()) > 0:
            fg_trues.append(mt.ravel())
            fg_preds.append(mp.ravel())
    pix_auroc = roc_auc_numpy(np.concatenate(fg_trues), np.concatenate(fg_preds)) if fg_trues else 0.0

    per_sub = {}
    for s in sorted(sub_tot):
        c, t = sub_ok[s], sub_tot[s]
        s_auc = roc_auc_numpy(np.array(sub_ys[s]), np.array(sub_ps[s]))
        per_sub[s] = {
            "correct": c,
            "total": t,
            "accuracy": round(c * 100.0 / max(1, t), 1),
            "image_auroc": round(s_auc, 4),
        }

    all_cos = cos_bin + cos_aux + cos_map
    return {
        "total": total,
        "accuracy": round(acc * 100.0, 2),
        "balanced_accuracy": round(bal_acc * 100.0, 2),
        "aux_accuracy": round(aux_ok * 100.0 / max(1, total), 2),
        "image_auroc": round(img_auroc, 4),
        "pixel_auroc": round(pix_auroc, 4),
        "tp": tp, "fp": fp, "tn": tn, "fn": fn,
        "mean_cosine_sim": round(float(np.mean(all_cos)) if all_cos else 0.0, 4),
        "min_cosine_sim": round(float(np.min(all_cos)) if all_cos else 0.0, 4),
        "per_subtype": per_sub,
    }


def eval_patchcore_v4_simulator(nncase, ort, kbytes: bytes, onnx_path: Path,
                                pc_dir: Path, manifest_path: Path, max_protos: int = 128, workers: int = 8) -> dict:
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    sess = ort.InferenceSession(str(onnx_path), providers=["CPUExecutionProvider"])

    all_jobs = []
    for info in manifest.values():
        for fn in info["bank"]:
            all_jobs.append(pc_dir / fn)
        for item in info["tests"]:
            all_jobs.append(pc_dir / item["file"])
    print(f"[PatchCore v4 Simulator] 并发推理总帧数: {len(all_jobs)} (workers={workers})", flush=True)
    all_outs = run_simulator_batch(kbytes, all_jobs, workers=workers)
    out_iter = iter(all_outs)

    feat_cos = []
    per_cat = {}
    for key, info in manifest.items():
        protos = []
        for fn in info["bank"]:
            k_f = next(out_iter)[0][0]
            if len(feat_cos) < 12:
                x_u8 = load_png_nchw_u8(pc_dir / fn)
                o_f = sess.run(None, {"input": x_u8.astype(np.float32) / 255.0})[0][0]
                feat_cos.append(cosine_sim(o_f, k_f))
            vecs = k_f.reshape(k_f.shape[0], -1).T
            vecs = vecs / (np.linalg.norm(vecs, axis=1, keepdims=True) + 1e-8)
            protos.append(vecs)
        bank = np.concatenate(protos, axis=0)
        if len(bank) > max_protos:
            bank = bank[np.linspace(0, len(bank) - 1, max_protos, dtype=int)]

        ys, scores, m_trues, m_scores = [], [], [], []
        for item in info["tests"]:
            gt14 = load_mask_bin(pc_dir / item["mask_file"])
            k_f = next(out_iter)[0][0]
            vecs = k_f.reshape(k_f.shape[0], -1).T
            vecs = vecs / (np.linalg.norm(vecs, axis=1, keepdims=True) + 1e-8)
            dists = 1.0 - np.max(vecs @ bank.T, axis=1)
            ys.append(int(item["label"]))
            scores.append(float(np.mean(np.sort(dists)[-5:])))
            m_trues.append(gt14.ravel())
            m_scores.append(dists)

        per_cat[key] = {
            "category": info.get("category", key),
            "aligned": bool(info.get("aligned", False)),
            "bank_images": len(info["bank"]),
            "bank_protos": int(len(bank)),
            "bank_ram_kb": round(bank.nbytes / 1024.0, 2),
            "test_total": len(ys),
            "image_auroc": round(roc_auc_numpy(np.array(ys), np.array(scores)), 4),
            "pixel_auroc": round(roc_auc_numpy(np.concatenate(m_trues), np.concatenate(m_scores)), 4),
        }

    # 平均 AUROC 统计时只计 5 个主域（排除 screw_aligned 消融对照项以免重复计算 screw）
    main_vals = [v for k, v in per_cat.items() if k != "screw_aligned"]
    avg_img = float(np.mean([v["image_auroc"] for v in main_vals])) if main_vals else 0.0
    avg_pix = float(np.mean([v["pixel_auroc"] for v in main_vals])) if main_vals else 0.0
    return {
        "mean_cosine_sim": round(float(np.mean(feat_cos)) if feat_cos else 0.0, 4),
        "avg_image_auroc": round(avg_img, 4),
        "avg_pixel_auroc": round(avg_pix, 4),
        "per_category": per_cat,
    }


def sync_report_files(report_dict: dict, out_dir: Path):
    txt = json.dumps(report_dict, ensure_ascii=False, indent=2)
    (out_dir / "eval_report.json").write_text(txt, encoding="utf-8")
    project_root = _HERE.parent
    pub = project_root / "web_showcase" / "frontend" / "public" / "model_report.json"
    pub.parent.mkdir(parents=True, exist_ok=True)
    pub.write_text(txt, encoding="utf-8")
    dist_dir = project_root / "web_showcase" / "dist"
    if dist_dir.exists():
        shutil.copy2(pub, dist_dir / "model_report.json")


def main():
    parser = argparse.ArgumentParser(description="WSL2 nncase 2.9.0 v4.0 全 16 域编译与 Simulator 验证")
    parser.add_argument("--out-dir", type=Path, default=_HERE / "out")
    parser.add_argument("--custom-only", action="store_true", help="仅编译真机微调产物 part_cls_custom.onnx")
    parser.add_argument("--workers", type=int, default=min(8, os.cpu_count() or 4), help="Simulator 并发进程数")
    args = parser.parse_args()

    out_dir = args.out_dir.resolve()
    main_td = tempfile.mkdtemp(prefix="nncase_main_")
    os.chdir(main_td)
    atexit.register(shutil.rmtree, main_td, True)
    nncase, ort, nncase_ver = init_nncase_env()

    if args.custom_only:
        custom_onnx = out_dir / "part_cls_custom.onnx"
        custom_calib = out_dir / "calib_custom_npy"
        custom_kmodel = out_dir / "part_cls_custom.kmodel"
        _, sz_custom, _ = compile_onnx_to_kmodel(nncase, custom_onnx, custom_calib, custom_kmodel, "int8")
        if sz_custom >= 1536.0:
            raise RuntimeError(f"part_cls_custom.kmodel 体积 {sz_custom:.2f} KB 超出 1536 KB!")
        print(f"[真机微调编译完成] {custom_kmodel} ({sz_custom:.2f} KB)", flush=True)
        return

    zip_path = out_dir / "eval_pack_v4.zip"
    if not zip_path.exists():
        raise FileNotFoundError(f"缺少全 16 域评估包: {zip_path}")
    cache_dir = out_dir / "eval_pack_cache"
    if not ((cache_dir / "val_uni16_manifest.json").exists() and (cache_dir / "patchcore_v4_manifest.json").exists()):
        if cache_dir.exists():
            shutil.rmtree(cache_dir)
        with zipfile.ZipFile(zip_path, "r") as zf:
            zf.extractall(cache_dir)
        print(f"[解压完成] {zip_path.name} -> {cache_dir}", flush=True)
    else:
        print(f"[复用已解压评估包] {cache_dir}", flush=True)

    v4_fp32_path = out_dir / "v4_fp32_report.json"
    v4_fp32 = json.loads(v4_fp32_path.read_text(encoding="utf-8")) if v4_fp32_path.exists() else {}
    uni_fp32 = v4_fp32.get("uni16", {})
    pc4_fp32 = v4_fp32.get("patchcore_v4", {})

    # 1) Uni16 全 16 域模型编译 + 全 16 域 Simulator 实测
    uni_onnx = out_dir / "part_uni16.onnx"
    kb_uni, sz_uni = compile_onnx_from_png_or_npy(
        nncase, uni_onnx, cache_dir / "calib_uni16", out_dir / "part_uni16.kmodel"
    )
    m_uni = eval_uni16_simulator(
        nncase, ort, kb_uni, uni_onnx,
        cache_dir / "val_uni16", cache_dir / "val_uni16_manifest.json", num_domains=16, workers=args.workers,
    )
    print(
        f"[Uni16 INT8 全 16 域] size={sz_uni}KB | acc={m_uni['accuracy']}% | bal={m_uni['balanced_accuracy']}% "
        f"| dom={m_uni['aux_accuracy']}% | pix_auc={m_uni['pixel_auroc']} | cos={m_uni['mean_cosine_sim']}",
        flush=True,
    )

    # 2) PatchCore v4 编译 + 6 测试集 (含 screw_raw vs screw_aligned) Simulator 实测
    pc_onnx = out_dir / "patchcore_feat.onnx"
    kb_pc, sz_pc = compile_onnx_from_png_or_npy(
        nncase, pc_onnx, cache_dir / "calib_uni16", out_dir / "patchcore_feat.kmodel"
    )
    m_pc = eval_patchcore_v4_simulator(
        nncase, ort, kb_pc, pc_onnx,
        cache_dir / "patchcore_v4", cache_dir / "patchcore_v4_manifest.json", workers=args.workers,
    )
    print(
        f"[PatchCore v4 INT8] size={sz_pc}KB | avg_img={m_pc['avg_image_auroc']} "
        f"| avg_pix={m_pc['avg_pixel_auroc']} | cos={m_pc['mean_cosine_sim']}",
        flush=True,
    )

    # 3) 无损合并进 eval_report.json，完整保留 v3.0 tritask_int8 / tritask_mix16 与 v3_baseline
    rep_path = out_dir / "eval_report.json"
    merged = json.loads(rep_path.read_text(encoding="utf-8")) if rep_path.exists() else {}
    suite = merged.setdefault("suite", {})
    prev_pc = suite.get("patchcore", {})
    v3_baseline = prev_pc.get("v3_baseline") or {
        "fp32_eval": prev_pc.get("fp32_eval"),
        "int8_eval": prev_pc.get("int8_eval"),
        "size_kb": prev_pc.get("size_kb"),
    }

    suite["uni16"] = {
        "file": "part_uni16.kmodel",
        "size_kb": sz_uni,
        "nncase_version": nncase_ver,
        "domains": uni_fp32.get("domains", []),
        "domain_stats": uni_fp32.get("domain_stats", {}),
        "train_real_size": uni_fp32.get("train_real_size", 0),
        "fp32_val_size": uni_fp32.get("val_size", 0),
        "param_count": uni_fp32.get("param_count", 0),
        "fp32_metrics": uni_fp32.get("fp32_metrics"),
        "int8_metrics": m_uni,
    }
    suite["patchcore"] = {
        "file": "patchcore_feat.kmodel",
        "version": "v4_metric_learning",
        "size_kb": sz_pc,
        "param_count": pc4_fp32.get("param_count", prev_pc.get("param_count", 0)),
        "out_dim": 32,
        "fp32_eval": pc4_fp32.get("fp32_eval"),
        "int8_eval": m_pc,
        "v3_baseline": v3_baseline,
    }

    sync_report_files(merged, out_dir)
    print("v4.0 全 16 域编译与 Simulator 验证完成，已无损合并写入 eval_report.json 与前端报告！", flush=True)


if __name__ == "__main__":
    main()
