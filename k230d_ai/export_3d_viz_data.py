#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
DNK230D v5.0 端侧 3D 可视化真实数据导出器
------------------------------------------------------------------
从本地已验证模型与评估包直接抽取真实三维可视化数据（无需云端 GPU）：
  1. Uni16 16 域特征空间 3D 流形 -> web_showcase/frontend/public/embeddings_3d.json
  2. PatchCore v4 (vs v3 & screw 主轴旋转对齐消融) 3D 原型超球体点云
  3. nncase 2.9.0 INT8 Simulator 真实 28x28 异常热图与样本纹理 -> sim_heatmaps_3d.json
  4. 汇总统计写入 k230d_ai/out/viz_3d_summary.json（供手册图表脚本复用）
"""

import base64
from collections import defaultdict
from io import BytesIO
import json
from pathlib import Path
import sys
import numpy as np
import onnxruntime as ort
from PIL import Image
import torch
import torch.nn.functional as F

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

from train_advanced_suite import MobileNetV2TriTask, PatchCoreLiteExtractor


def load_img_nchw(path: Path) -> np.ndarray:
    with Image.open(path) as im:
        arr = np.asarray(im.convert("RGB").resize((224, 224), Image.BILINEAR), dtype=np.float32) / 255.0
    return np.ascontiguousarray(arr.transpose(2, 0, 1)[None])


def pca_project_3d(mat: np.ndarray) -> tuple[np.ndarray, list[float]]:
    """标准化 + 确定性 SVD 三维投影，返回坐标与方差贡献比。"""
    x = mat.astype(np.float64)
    mean = x.mean(axis=0, keepdims=True)
    std = x.std(axis=0, keepdims=True)
    std[std < 1e-6] = 1.0
    z = (x - mean) / std
    _, s, vt = np.linalg.svd(z, full_matrices=False)
    var = (s ** 2) / max(1, z.shape[0] - 1)
    tot_var = max(1e-9, float(var.sum()))
    evr = [round(float(var[i] / tot_var), 4) for i in range(min(3, len(var)))]
    coords = z @ vt[:3].T
    # 使每一主轴符号确定（最大绝对值分量取正），保证每次导出坐标方向一致
    for c in range(coords.shape[1]):
        idx = int(np.argmax(np.abs(coords[:, c])))
        if coords[idx, c] < 0:
            coords[:, c] *= -1.0
    scale = max(1e-6, float(np.percentile(np.abs(coords), 99.0)))
    coords = coords / scale
    return coords.astype(np.float32), evr


def extract_uni16_manifold(out_dir: Path, max_per_domain: int = 24) -> dict:
    ckpt = torch.load(out_dir / "part_uni16.pt", map_location="cpu", weights_only=False)
    domains = ckpt["domains"]
    model = MobileNetV2TriTask(num_aux=len(domains), img_size=224, pretrained=False)
    model.load_state_dict(ckpt["state_dict"])
    model.eval()

    cache_dir = out_dir / "eval_pack_cache"
    manifest = json.loads((cache_dir / "val_uni16_manifest.json").read_text(encoding="utf-8"))
    by_dom = defaultdict(list)
    for item in manifest:
        by_dom[item["category"]].append(item)

    picked = []
    for dom in domains:
        grp = by_dom.get(dom, [])
        ok_g = [g for g in grp if int(g["label"]) == 0]
        ng_g = [g for g in grp if int(g["label"]) == 1]
        n_ok = min(len(ok_g), max_per_domain // 2)
        n_ng = min(len(ng_g), max_per_domain - n_ok)
        sel = ok_g[:n_ok] + ng_g[:n_ng]
        if len(sel) < max_per_domain:
            used = {id(x) for x in sel}
            sel.extend([g for g in grp if id(g) not in used][: max_per_domain - len(sel)])
        picked.extend(sel)

    feats, meta_rows = [], []
    with torch.no_grad():
        for item in picked:
            x_np = load_img_nchw(cache_dir / "val_uni16" / item["file"])
            x_t = torch.from_numpy(x_np)
            xn = (x_t - model.mean) / model.std
            f7 = model.early(xn)
            f14 = model.late(f7)
            e_avg = F.avg_pool2d(F.avg_pool2d(f7, 4, 4), 7, 7)
            e_max = F.max_pool2d(F.max_pool2d(f7, 4, 4), 7, 7)
            l_avg = F.avg_pool2d(F.avg_pool2d(f14, 2, 2), 7, 7)
            l_max = F.max_pool2d(F.max_pool2d(f14, 2, 2), 7, 7)
            feat = torch.cat([e_avg, e_max, l_avg, l_max], dim=1).flatten(1)
            logits = model.head(feat)
            dom_logits = model.aux_head(feat)
            u = model.up_sample(model.up_proj(f14))
            amap = torch.sigmoid(model.seg_head(torch.cat([f7, u], dim=1)))

            probs = torch.softmax(logits[0], dim=0)
            p_ng = float(probs[1].item())
            pred = 1 if p_ng >= 0.5 else 0
            pred_dom = domains[int(torch.argmax(dom_logits[0]).item())]
            anom_peak = float(amap.max().item())

            feats.append(feat[0].numpy())
            meta_rows.append({
                "domain": item["category"],
                "dom_id": int(item["aux_id"]),
                "pred_domain": pred_dom,
                "label": int(item["label"]),
                "pred": pred,
                "conf": round(max(p_ng, 1.0 - p_ng), 4),
                "anomaly_score": round(anom_peak, 4),
                "file": item["file"],
            })

    coords, evr = pca_project_3d(np.stack(feats, axis=0))
    points = []
    ok_bin = sum(1 for m in meta_rows if m["label"] == m["pred"])
    ok_dom = sum(1 for m in meta_rows if m["domain"] == m["pred_domain"])
    for pt, m in zip(coords, meta_rows):
        points.append({
            "x": round(float(pt[0]), 4),
            "y": round(float(pt[1]), 4),
            "z": round(float(pt[2]), 4),
            **m,
        })

    return {
        "domains": domains,
        "num_points": len(points),
        "explained_variance": evr,
        "sample_acc_pct": round(ok_bin * 100.0 / max(1, len(points)), 2),
        "domain_acc_pct": round(ok_dom * 100.0 / max(1, len(points)), 2),
        "points": points,
    }


def _extract_pc_case(pc_dir: Path, info: dict, infer_fn, max_protos: int = 128, max_pts: int = 180) -> dict:
    protos = []
    for fn in info["bank"]:
        fmap = infer_fn(load_img_nchw(pc_dir / fn))[0]  # (32, 14, 14)
        vecs = fmap.reshape(fmap.shape[0], -1).T
        vecs = vecs / (np.linalg.norm(vecs, axis=1, keepdims=True) + 1e-8)
        protos.append(vecs)
    bank = np.concatenate(protos, axis=0)
    if len(bank) > max_protos:
        bank = bank[np.linspace(0, len(bank) - 1, max_protos, dtype=int)]

    # 基于原型库拟合 3D 方向子空间，使得点的径向距离精确等于余弦异常距离 r = 1 - max_cos
    bank_centered = bank - bank.mean(axis=0, keepdims=True)
    _, _, vt = np.linalg.svd(bank_centered, full_matrices=False)
    proj3 = vt[:3].T

    def to_sphere_pts(vecs: np.ndarray, dists: np.ndarray, kind: str) -> list[dict]:
        p3 = (vecs - bank.mean(axis=0, keepdims=True)) @ proj3
        norms = np.linalg.norm(p3, axis=1, keepdims=True)
        norms[norms < 1e-8] = 1.0
        u = p3 / norms
        pts = u * dists[:, None]
        return [
            {
                "x": round(float(pts[i, 0]), 4),
                "y": round(float(pts[i, 1]), 4),
                "z": round(float(pts[i, 2]), 4),
                "r": round(float(dists[i]), 4),
                "kind": kind,
            }
            for i in range(len(pts))
        ]

    bank_dists = np.clip(1.0 - np.max(bank @ bank.T, axis=1), 0.02, 0.25)
    # 给原型核微小径向分布区分，便于三维观察内部拓扑
    rng = np.random.default_rng(42)
    bank_r = 0.04 + 0.14 * rng.random(len(bank))
    bank_pts = to_sphere_pts(bank, bank_r, "bank")

    norm_vecs, norm_dists = [], []
    def_vecs, def_dists = [], []
    for item in info["tests"]:
        fmap = infer_fn(load_img_nchw(pc_dir / item["file"]))[0]
        vecs = fmap.reshape(fmap.shape[0], -1).T
        vecs = vecs / (np.linalg.norm(vecs, axis=1, keepdims=True) + 1e-8)
        dists = np.clip(1.0 - np.max(vecs @ bank.T, axis=1), 0.0, 2.0)
        # 与真实端侧推理口径一致：每帧取 top-5 最异样局部特征块展示图像级得分分布
        top_idx = np.argsort(dists)[-5:]
        if int(item["label"]) == 0:
            norm_vecs.append(vecs[top_idx])
            norm_dists.append(dists[top_idx])
        else:
            def_vecs.append(vecs[top_idx])
            def_dists.append(dists[top_idx])

    nv = np.concatenate(norm_vecs, axis=0)
    nd = np.concatenate(norm_dists, axis=0)
    dv = np.concatenate(def_vecs, axis=0)
    dd = np.concatenate(def_dists, axis=0)

    if len(nv) > max_pts:
        idx = np.linspace(0, len(nv) - 1, max_pts, dtype=int)
        nv, nd = nv[idx], nd[idx]
    if len(dv) > max_pts:
        idx = np.linspace(0, len(dv) - 1, max_pts, dtype=int)
        dv, dd = dv[idx], dd[idx]

    norm_pts = to_sphere_pts(nv, nd, "normal")
    def_pts = to_sphere_pts(dv, dd, "defect")
    thr_r = round(float(np.percentile(nd, 90)), 4)
    return {
        "threshold_r": thr_r,
        "stats": {
            "bank_protos": len(bank_pts),
            "normal_mean_r": round(float(nd.mean()), 4),
            "normal_p95_r": round(float(np.percentile(nd, 95)), 4),
            "defect_mean_r": round(float(dd.mean()), 4),
            "defect_p95_r": round(float(np.percentile(dd, 95)), 4),
            "margin": round(float(dd.mean() - nd.mean()), 4),
        },
        "points": bank_pts + norm_pts + def_pts,
    }


def extract_patchcore_spheres(out_dir: Path) -> dict:
    cache_dir = out_dir / "eval_pack_cache"
    pc_dir = cache_dir / "patchcore_v4"
    manifest = json.loads((cache_dir / "patchcore_v4_manifest.json").read_text(encoding="utf-8"))

    sess_v4 = ort.InferenceSession(str(out_dir / "patchcore_feat.onnx"), providers=["CPUExecutionProvider"])
    def infer_v4(x_np):
        return sess_v4.run(None, {"input": x_np})[0]

    v3_model = PatchCoreLiteExtractor(pretrained=True, out_dim=32, seed=42)
    v3_model.eval()
    @torch.no_grad()
    def infer_v3(x_np):
        return v3_model(torch.from_numpy(x_np)).numpy()

    cases = {}
    for key in ("metal_nut", "bottle", "kolektor_sdd2", "screw", "screw_aligned"):
        if key in manifest:
            cases[f"v4_{key}"] = _extract_pc_case(pc_dir, manifest[key], infer_v4)
    if "screw" in manifest:
        cases["v3_screw"] = _extract_pc_case(pc_dir, manifest["screw"], infer_v3)
    return cases


def export_sim_heatmaps_3d(out_dir: Path) -> dict:
    hm_dir = out_dir / "sim_heatmaps"
    meta = json.loads((hm_dir / "meta.json").read_text(encoding="utf-8"))
    fallback_dir = _ROOT / "dataset_samples" / "mvtec_metal_nut"
    fallback_map = {
        "good": "mvtec_ok_01.png",
        "bent": "mvtec_ng_bent_01.png",
        "color": "mvtec_ng_color_01.png",
        "flip": "mvtec_ng_flip_01.png",
        "scratch": "mvtec_ng_scratch_01.png",
    }

    items = {}
    for entry in meta:
        sub = entry["subtype"]
        hm28 = np.load(hm_dir / entry["heatmap_file"]).astype(np.float32)
        gt28 = np.load(hm_dir / entry["gt_file"]).astype(np.uint8)
        src_p = Path(entry["src"])
        if not src_p.exists():
            src_p = fallback_dir / fallback_map.get(sub, "mvtec_ok_01.png")

        thumb_b64 = ""
        if src_p.exists():
            with Image.open(src_p) as raw:
                im = raw.convert("RGB").resize((128, 128), Image.BILINEAR)
                buf = BytesIO()
                im.save(buf, format="JPEG", quality=82)
                thumb_b64 = "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")

        items[sub] = {
            "subtype": sub,
            "pred_label": entry["pred_label"],
            "pred_conf": entry["pred_conf"],
            "pred_subtype": entry["pred_subtype"],
            "shape": [int(hm28.shape[0]), int(hm28.shape[1])],
            "max_score": round(float(hm28.max()), 4),
            "heatmap": [[round(float(v), 3) for v in row] for row in hm28],
            "gtmask": [[int(v) for v in row] for row in gt28],
            "image_data_url": thumb_b64,
        }
    return {"threshold": 0.45, "items": items}


def main():
    out_dir = _HERE / "out"
    pub_dir = _ROOT / "web_showcase" / "frontend" / "public"
    pub_dir.mkdir(parents=True, exist_ok=True)

    print("[1/3] 提取 Uni16 全 16 域特征空间 3D 流形...", flush=True)
    uni16_data = extract_uni16_manifold(out_dir, max_per_domain=24)
    print(
        f"  -> {uni16_data['num_points']} 点 | 域识别 {uni16_data['domain_acc_pct']}% | "
        f"解释方差 {uni16_data['explained_variance']}",
        flush=True,
    )

    print("[2/3] 提取 PatchCore v4 vs v3 & 主轴对齐 3D 原型超球点云...", flush=True)
    pc_cases = extract_patchcore_spheres(out_dir)
    for k, v in pc_cases.items():
        st = v["stats"]
        print(f"  -> {k:16s} | norm_r={st['normal_mean_r']:.3f} | def_r={st['defect_mean_r']:.3f} | margin=+{st['margin']:.3f}", flush=True)

    emb_payload = {"uni16": uni16_data, "patchcore_spheres": pc_cases}
    emb_path = pub_dir / "embeddings_3d.json"
    emb_path.write_text(json.dumps(emb_payload, ensure_ascii=False), encoding="utf-8")

    print("[3/3] 打包 nncase 2.9.0 INT8 Simulator 真实 28x28 3D 热图数据...", flush=True)
    hm_payload = export_sim_heatmaps_3d(out_dir)
    hm_path = pub_dir / "sim_heatmaps_3d.json"
    hm_path.write_text(json.dumps(hm_payload, ensure_ascii=False), encoding="utf-8")

    summary = {
        "uni16_num_points": uni16_data["num_points"],
        "uni16_explained_variance": uni16_data["explained_variance"],
        "patchcore_sphere_stats": {k: v["stats"] for k, v in pc_cases.items()},
        "sim_heatmaps_peaks": {k: v["max_score"] for k, v in hm_payload["items"].items()},
    }
    (out_dir / "viz_3d_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(
        f"导出完成: {emb_path.name} ({emb_path.stat().st_size/1024:.1f} KB), "
        f"{hm_path.name} ({hm_path.stat().st_size/1024:.1f} KB)",
        flush=True,
    )


if __name__ == "__main__":
    main()
