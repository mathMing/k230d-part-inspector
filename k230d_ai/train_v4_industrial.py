#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
DNK230D v4.0 16 域工业视觉预训练、Metric-Learning PatchCore 强化与全量化评估包构建器
--------------------------------------------------------------------------------
覆盖 16 个工业域 (MVTec AD 全 15 类 + KolektorSDD2 金属微裂纹/划痕):
  1. MobileNetV2Uni16 (part_uni16.onnx): 100% K230 KPU 原生算子三输出通用模型
     同时沉淀可复用工业预训练基座权重 industrial_backbone.pt
  2. PatchCore-Lite v4 (patchcore_feat.onnx): 基于工业基座 + 域内原型对比微调
     并验证“未经对齐 screw vs 主轴旋转对齐 screw”消融实验
  3. 导出轻量无损验证/校准包 eval_pack_v4.zip，供 WSL2 nncase 2.9.0 Simulator 全 16 域实测
"""

import argparse
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import random
import shutil
import sys
import zipfile

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

import numpy as np
from PIL import Image
import torch
import torch.nn as nn
import torch.nn.functional as F
from torch.utils.data import DataLoader, Dataset, WeightedRandomSampler

from download_mvtec import ALL15_CATEGORIES, ALL16_DOMAINS
from train_advanced_suite import (
    MobileNetV2TriTask,
    PatchCoreLiteExtractor,
    build_synth_items,
    compute_suite_metrics,
    draw_synth_with_mask,
    evaluate_tritask,
    export_static_onnx,
    gpu_batch_augment,
    load_category_split,
    mask_bce_dice_loss,
    resolve_gt_mask_path,
    roc_auc_numpy,
)

DOMAIN_TO_ID = {name: i for i, name in enumerate(ALL16_DOMAINS)}


# ==============================================================================
# 1. 全 16 域数据集加载（MVTec 15 类 70/30 + KolektorSDD2 官方 train/test）
# ==============================================================================
def load_kolektor_official_split(kdir: Path) -> tuple[list[dict], list[dict], dict]:
    train_items, val_items = [], []
    stats = {"category": "kolektor_sdd2", "train_good": 0, "masks_found": 0, "subtypes": {}}
    for split_name, dst in (("train", train_items), ("test", val_items)):
        split_dir = kdir / split_name
        if not split_dir.exists():
            continue
        for sub_dir in sorted(d for d in split_dir.iterdir() if d.is_dir()):
            subtype = sub_dir.name
            label = 0 if subtype == "good" else 1
            files = sorted(sub_dir.glob("*.png"))
            for p in files:
                mp = resolve_gt_mask_path(kdir, subtype, p)
                if mp is not None:
                    stats["masks_found"] += 1
                if split_name == "train" and label == 0:
                    stats["train_good"] += 1
                dst.append({
                    "path": p,
                    "mask_path": mp,
                    "label": label,
                    "aux_name": subtype,
                    "category": "kolektor_sdd2",
                    "synth_kind": None,
                })
            stats["subtypes"][f"{split_name}/{subtype}"] = len(files)
    return train_items, val_items, stats


def load_all16_splits(data_root: Path, seed: int = 42):
    tr_all, va_all, stats = [], [], {}
    for cat in ALL16_DOMAINS:
        cdir = data_root / cat
        if not cdir.exists():
            raise FileNotFoundError(f"缺少域目录: {cdir}")
        if cat == "kolektor_sdd2":
            tr, va, st = load_kolektor_official_split(cdir)
        else:
            tr, va, st = load_category_split(cdir, cat, val_ratio=0.30, seed=seed)
        tr_all.extend(tr)
        va_all.extend(va)
        stats[cat] = {
            "train": len(tr),
            "val": len(va),
            "masks": int(st.get("masks_found", 0)),
        }
    return tr_all, va_all, stats


class FastIndustrialDataset(Dataset):
    """多线程预解码 224x224 RGB 与掩码张量，加速 8,600+ 工业图 GPU 训练。"""

    def __init__(self, items: list[dict], dom_map: dict[str, int], img_size: int = 224,
                 mask_size: int = 28, augment: bool = True, workers: int = 12):
        self.items = items
        self.img_size = img_size
        self.target_mask_sz = img_size if augment else mask_size
        self.augment = augment

        unique_imgs = list({it["path"] for it in items})
        unique_masks = list({it["mask_path"] for it in items if it.get("mask_path") is not None})

        def _load_img(p: Path):
            with Image.open(p) as raw:
                return p, raw.convert("RGB").resize((img_size, img_size), Image.BILINEAR)

        def _load_mask(mp: Path):
            with Image.open(mp) as rm:
                arr = np.asarray(
                    rm.convert("L").resize((self.target_mask_sz, self.target_mask_sz), Image.NEAREST),
                    dtype=np.uint8,
                )
            return mp, (arr >= 64).astype(np.uint8)

        img_cache = {}
        mask_cache = {}
        with ThreadPoolExecutor(max_workers=workers) as pool:
            for p, im in pool.map(_load_img, unique_imgs):
                img_cache[p] = im
            for mp, ma in pool.map(_load_mask, unique_masks):
                mask_cache[mp] = ma

        self.entries = []
        zero_m = np.zeros((self.target_mask_sz, self.target_mask_sz), dtype=np.uint8)
        for it in items:
            im = img_cache[it["path"]]
            mp = it.get("mask_path")
            ma = mask_cache[mp] if mp is not None else zero_m
            cat = it["category"]
            self.entries.append((im, ma, int(it["label"]), int(dom_map[cat]), cat, it.get("synth_kind")))

    def __len__(self):
        return len(self.entries)

    def __getitem__(self, idx: int):
        im, ma, label, dom_id, cat, synth_kind = self.entries[idx]
        if synth_kind is not None:
            im_s, m_pil = draw_synth_with_mask(im, synth_kind)
            if m_pil.size != (self.target_mask_sz, self.target_mask_sz):
                m_pil = m_pil.resize((self.target_mask_sz, self.target_mask_sz), Image.NEAREST)
            arr = (np.asarray(im_s, dtype=np.float32) / 255.0).transpose(2, 0, 1)
            m_arr = (np.asarray(m_pil, dtype=np.float32) >= 64.0).astype(np.float32)[None, :, :]
        else:
            arr = (np.asarray(im, dtype=np.float32) / 255.0).transpose(2, 0, 1)
            m_arr = ma.astype(np.float32)[None, :, :]
        return (
            torch.from_numpy(arr.copy()),
            torch.tensor(label, dtype=torch.long),
            torch.tensor(dom_id, dtype=torch.long),
            torch.from_numpy(m_arr),
            cat,
        )


def make_16domain_sampler(items: list[dict], seed: int = 42, num_samples: int = 4096) -> WeightedRandomSampler:
    cnt = defaultdict(int)
    for it in items:
        cnt[(it["category"], it["label"], it["synth_kind"] is not None)] += 1
    weights = []
    for it in items:
        k = (it["category"], it["label"], it["synth_kind"] is not None)
        w = 1.0 / cnt[k]
        if it["label"] == 0:
            w *= 1.5
        elif it["synth_kind"] is not None:
            w *= 0.55
        weights.append(w)
    gen = torch.Generator().manual_seed(seed)
    return WeightedRandomSampler(weights, num_samples=num_samples, replacement=True, generator=gen)


def apply_gc2093_degradation(x: torch.Tensor) -> torch.Tensor:
    """模拟 DNK230D GC2093 产线高光、轻微噪声与传感器反光抖动（GPU Tensor 向量化）。"""
    B = x.size(0)
    mask_glare = (torch.rand(B, 1, 1, 1, device=x.device) < 0.25).float()
    gamma = torch.empty(B, 1, 1, 1, device=x.device).uniform_(0.86, 1.15)
    x_g = torch.clamp(x.clamp(1e-4, 1.0) ** gamma, 0.0, 1.0)
    x = x * (1.0 - mask_glare) + x_g * mask_glare
    return x


# ==============================================================================
# 2. Task 1: 16 域统一工业预训练模型 (MobileNetV2Uni16)
# ==============================================================================
def run_uni16_training(data_root: Path, out_dir: Path, device: torch.device, seed: int = 42):
    print("\n================ [Task 1] 16 域工业预训练 -> MobileNetV2Uni16 ================", flush=True)
    tr_real, va_all, domain_stats = load_all16_splits(data_root, seed=seed)
    synth = build_synth_items(tr_real, seed=seed)
    full_tr = tr_real + synth
    print(f"16 域规模: 真实训练={len(tr_real)}, 合成掩码={len(synth)}, 留出验证={len(va_all)}", flush=True)

    tr_ds = FastIndustrialDataset(full_tr, DOMAIN_TO_ID, img_size=224, augment=True, workers=12)
    va_ds = FastIndustrialDataset(va_all, DOMAIN_TO_ID, img_size=224, augment=False, workers=12)
    tr_loader = DataLoader(tr_ds, batch_size=64, sampler=make_16domain_sampler(full_tr, seed=seed, num_samples=4096))
    va_loader = DataLoader(va_ds, batch_size=64, shuffle=False)

    model = MobileNetV2TriTask(num_aux=16, img_size=224, pretrained=True).to(device)
    opt = torch.optim.AdamW([
        {"params": list(model.early.parameters()) + list(model.late.parameters()), "lr": 3.0e-4},
        {"params": list(model.up_proj.parameters()) + list(model.seg_head.parameters()) +
                   list(model.head.parameters()) + list(model.aux_head.parameters()), "lr": 1.8e-3},
    ], weight_decay=1e-4)
    epochs = 35
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=epochs, eta_min=1e-5)
    use_amp = device.type == "cuda"
    scaler = torch.amp.GradScaler("cuda", enabled=use_amp)

    best_score = (-1.0, -1.0)
    best_state = None
    best_metrics = None
    for ep in range(1, epochs + 1):
        model.train()
        tot_loss = 0.0
        n_seen = 0
        for x, y, dom_id, m_224, _ in tr_loader:
            x, y, dom_id, m_224 = x.to(device), y.to(device), dom_id.to(device), m_224.to(device)
            x, m_gt = gpu_batch_augment(x, m_224)
            x = apply_gc2093_degradation(x)
            opt.zero_grad()
            with torch.amp.autocast("cuda", enabled=use_amp):
                lb, ld, am = model(x)
                loss = (
                    F.cross_entropy(lb, y, label_smoothing=0.02)
                    + 0.45 * F.cross_entropy(ld, dom_id, label_smoothing=0.02)
                    + 1.0 * mask_bce_dice_loss(am, m_gt)
                )
            scaler.scale(loss).backward()
            scaler.step(opt)
            scaler.update()
            bs = x.size(0)
            tot_loss += float(loss.item()) * bs
            n_seen += bs
        sched.step()
        m = evaluate_tritask(model, va_loader, device)
        sc = (m["balanced_accuracy"], m["pixel_auroc"])
        if sc > best_score:
            best_score = sc
            best_state = {k: v.detach().cpu().clone() for k, v in model.state_dict().items()}
            best_metrics = m
        if ep % 5 == 0 or ep == epochs:
            print(
                f"[Uni16 {ep:02d}/{epochs}] loss={tot_loss/max(1,n_seen):.4f} acc={m['accuracy']:.1f}% "
                f"bal={m['balanced_accuracy']:.1f}% dom_acc={m['aux_accuracy']:.1f}% pix_auroc={m['pixel_auroc']:.4f}",
                flush=True,
            )

    model.load_state_dict(best_state)
    param_cnt = sum(p.numel() for p in model.parameters())
    torch.save({
        "arch": "MobileNetV2TriTask",
        "num_aux": 16,
        "domains": ALL16_DOMAINS,
        "img_size": 224,
        "param_count": param_cnt,
        "state_dict": best_state,
        "fp32_metrics": best_metrics,
        "domain_stats": domain_stats,
        "train_real_size": len(tr_real),
        "val_size": len(va_all),
    }, out_dir / "part_uni16.pt")

    # 保存通用工业域预训练基座权重（供真机微调与 PatchCore v4 迁移初始化）
    torch.save({
        "arch": "MobileNetV2TriTaskBackbone",
        "domains": ALL16_DOMAINS,
        "train_real_size": len(tr_real),
        "early": model.early.state_dict(),
        "late": model.late.state_dict(),
        "up_proj": model.up_proj.state_dict(),
        "seg_head": model.seg_head.state_dict(),
        "fp32_summary": {
            "accuracy": best_metrics["accuracy"],
            "balanced_accuracy": best_metrics["balanced_accuracy"],
            "pixel_auroc": best_metrics["pixel_auroc"],
        },
    }, out_dir / "industrial_backbone.pt")

    export_static_onnx(model, out_dir / "part_uni16.onnx", ["logits", "domain_logits", "anomaly_map"])
    print(
        f"[Task 1 完成] Uni16 param={param_cnt:,} | acc={best_metrics['accuracy']}% "
        f"| dom={best_metrics['aux_accuracy']}% | pix_auc={best_metrics['pixel_auroc']}",
        flush=True,
    )
    return {
        "arch": "MobileNetV2Uni16",
        "domains": ALL16_DOMAINS,
        "domain_stats": domain_stats,
        "train_real_size": len(tr_real),
        "val_size": len(va_all),
        "param_count": param_cnt,
        "fp32_metrics": best_metrics,
    }


# ==============================================================================
# 3. Task 2: PatchCore v4 (工业域原型对比微调 + 主轴旋转对齐消融)
# ==============================================================================
def align_principal_axis_pil(img: Image.Image, mask: Image.Image | None = None):
    """与板端一致的二阶中心矩主轴方向估计，将零件旋转对齐至水平 0°。"""
    rgb = img.convert("RGB")
    w, h = rgb.size
    g = np.asarray(rgb.convert("L"), dtype=np.float32)
    b = max(4, min(w, h) // 16)
    border = np.concatenate([g[:b, :].ravel(), g[-b:, :].ravel(), g[:, :b].ravel(), g[:, -b:].ravel()])
    bg_med = float(np.median(border))
    diff = np.abs(g - bg_med)
    thr = max(16.0, float(np.percentile(diff, 75)) * 0.45)
    fg = diff >= thr
    if int(fg.sum()) < max(40, int(0.01 * w * h)):
        return rgb, mask
    ys, xs = np.where(fg)
    cx = float(xs.mean())
    cy = float(ys.mean())
    dx = xs - cx
    dy = ys - cy
    mu20 = float((dx * dx).mean())
    mu02 = float((dy * dy).mean())
    mu11 = float((dx * dy).mean())
    if abs(mu20 - mu02) < 1e-4 and abs(mu11) < 1e-4:
        return rgb, mask
    angle_deg = float(np.degrees(0.5 * np.arctan2(2.0 * mu11, mu20 - mu02)))
    fill_rgb = tuple(int(v) for v in np.median(np.asarray(rgb)[:b, :, :], axis=(0, 1)))
    rot_img = rgb.rotate(angle_deg, resample=Image.BILINEAR, expand=False, fillcolor=fill_rgb)
    rot_mask = mask.rotate(angle_deg, resample=Image.NEAREST, expand=False, fillcolor=0) if mask is not None else None
    return rot_img, rot_mask


def eval_patchcore_v4_domain(extractor: nn.Module, cat_dir: Path, cat_name: str, device: torch.device,
                             align_rot: bool = False, bank_imgs: int = 16, max_protos: int = 256,
                             max_test: int = 200, seed: int = 42) -> dict:
    rng = random.Random(seed)
    goods = sorted((cat_dir / "train" / "good").glob("*.png"))
    rng.shuffle(goods)
    bank_files = goods[:bank_imgs]

    def load_tensor(p: Path):
        with Image.open(p) as raw:
            im = raw.convert("RGB")
            if align_rot:
                im, _ = align_principal_axis_pil(im)
            im = im.resize((224, 224), Image.BILINEAR)
        arr = (np.asarray(im, dtype=np.float32) / 255.0).transpose(2, 0, 1)[None]
        return torch.from_numpy(arr).to(device)

    extractor.eval()
    protos = []
    with torch.no_grad():
        for p in bank_files:
            fmap = extractor(load_tensor(p))[0].cpu().numpy()
            vecs = fmap.reshape(fmap.shape[0], -1).T
            vecs = vecs / (np.linalg.norm(vecs, axis=1, keepdims=True) + 1e-8)
            protos.append(vecs)
    bank = np.concatenate(protos, axis=0)
    if len(bank) > max_protos:
        bank = bank[np.linspace(0, len(bank) - 1, max_protos, dtype=int)]

    entries = []
    for sub_dir in sorted(d for d in (cat_dir / "test").iterdir() if d.is_dir()):
        sub = sub_dir.name
        lbl = 0 if sub == "good" else 1
        for p in sorted(sub_dir.glob("*.png")):
            entries.append((p, sub, lbl, resolve_gt_mask_path(cat_dir, sub, p)))
    if len(entries) > max_test:
        ng_e = [e for e in entries if e[2] == 1]
        ok_e = [e for e in entries if e[2] == 0]
        rng.shuffle(ng_e)
        rng.shuffle(ok_e)
        n_ng = max(1, int(round(max_test * len(ng_e) / len(entries))))
        entries = ng_e[:n_ng] + ok_e[: max_test - n_ng]

    y_trues, img_scores, m_trues, m_scores = [], [], [], []
    for p, sub, lbl, mp in entries:
        with torch.no_grad():
            fmap = extractor(load_tensor(p))[0].cpu().numpy()
        vecs = fmap.reshape(fmap.shape[0], -1).T
        vecs = vecs / (np.linalg.norm(vecs, axis=1, keepdims=True) + 1e-8)
        dists = 1.0 - np.max(vecs @ bank.T, axis=1)
        y_trues.append(lbl)
        img_scores.append(float(np.mean(np.sort(dists)[-5:])))
        if mp is not None:
            with Image.open(mp) as rm:
                m_im = rm.convert("L")
                if align_rot:
                    with Image.open(p) as raw_im:
                        _, m_im = align_principal_axis_pil(raw_im, m_im)
                m_im = m_im.resize((14, 14), Image.NEAREST)
            m_bin = (np.asarray(m_im, dtype=np.float32) / 255.0 >= 0.25).astype(np.int32)
        else:
            m_bin = np.zeros((14, 14), dtype=np.int32)
        m_trues.append(m_bin.ravel())
        m_scores.append(dists)

    return {
        "key": f"{cat_name}_aligned" if align_rot else cat_name,
        "category": cat_name,
        "aligned": align_rot,
        "bank_images": len(bank_files),
        "bank_protos": int(len(bank)),
        "bank_ram_kb": round(bank.nbytes / 1024.0, 2),
        "test_total": len(y_trues),
        "image_auroc": round(roc_auc_numpy(np.array(y_trues), np.array(img_scores)), 4),
        "pixel_auroc": round(roc_auc_numpy(np.concatenate(m_trues), np.concatenate(m_scores)), 4),
    }


def run_patchcore_v4(data_root: Path, out_dir: Path, device: torch.device, seed: int = 42):
    print("\n================ [Task 2] PatchCore v4 工业原型对比微调与消融 ================", flush=True)
    extractor = PatchCoreLiteExtractor(pretrained=True, out_dim=32, seed=seed).to(device)
    bb_path = out_dir / "industrial_backbone.pt"
    if bb_path.exists():
        bb = torch.load(bb_path, map_location="cpu", weights_only=False)
        extractor.early.load_state_dict(bb["early"])
        extractor.late.load_state_dict(bb["late"])
        print("已从 16 域 industrial_backbone.pt 加载预训练视觉特征骨架", flush=True)

    tr_real, _, _ = load_all16_splits(data_root, seed=seed)
    synth = build_synth_items(tr_real, seed=seed)
    full_tr = tr_real + synth
    ds = FastIndustrialDataset(full_tr, DOMAIN_TO_ID, img_size=224, augment=True, workers=12)
    loader = DataLoader(ds, batch_size=64, sampler=make_16domain_sampler(full_tr, seed=seed + 7, num_samples=2048))

    # 冻结底层，仅微调高层 late[3:] + 1x1 投影头，兼顾局部细节留存与工业对比分离度
    for p in extractor.early.parameters():
        p.requires_grad_(False)
    for idx, layer in enumerate(extractor.late):
        req = idx >= 3
        for p in layer.parameters():
            p.requires_grad_(req)

    opt = torch.optim.AdamW([
        {"params": [p for i, l in enumerate(extractor.late) if i >= 3 for p in l.parameters()], "lr": 1.8e-4},
        {"params": extractor.proj.parameters(), "lr": 1.2e-3},
    ], weight_decay=1e-4)
    epochs = 12
    for ep in range(1, epochs + 1):
        extractor.train()
        tot_loss = 0.0
        steps = 0
        for x, y, dom_id, m_224, _ in loader:
            x, y, dom_id, m_224 = x.to(device), y.to(device), dom_id.to(device), m_224.to(device)
            x, m28 = gpu_batch_augment(x, m_224)
            m14 = (F.max_pool2d(m28, kernel_size=2, stride=2) >= 0.4).squeeze(1)  # (B, 14, 14)

            fmap = F.normalize(extractor(x), p=2, dim=1)  # (B, 32, 14, 14)
            loss_terms = []
            for d in torch.unique(dom_id):
                mask_norm = (dom_id == d) & (y == 0)
                mask_def = (dom_id == d) & (y == 1)
                if int(mask_norm.sum()) < 2:
                    continue
                # 每个域正常样本的中心原型向量
                norm_vecs = fmap[mask_norm].permute(0, 2, 3, 1).reshape(-1, 32)
                proto = F.normalize(norm_vecs.mean(dim=0, keepdim=True), p=2, dim=1)  # (1, 32)
                dist_norm = 1.0 - (norm_vecs @ proto.t()).squeeze(1)
                loss_terms.append(dist_norm.mean())
                if int(mask_def.sum()) >= 1:
                    def_fg = m14[mask_def]  # (Bd, 14, 14)
                    def_feats = fmap[mask_def].permute(0, 2, 3, 1)  # (Bd, 14, 14, 32)
                    if int(def_fg.sum()) > 0:
                        d_vecs = def_feats[def_fg]
                        dist_def = 1.0 - (d_vecs @ proto.t()).squeeze(1)
                        loss_terms.append(F.relu(0.55 - dist_def).mean())
                    else:
                        # 无像素掩码的异常图取局部最异样 top-4 patch 推远
                        flat = def_feats.reshape(def_feats.size(0), -1, 32)
                        sims = torch.matmul(flat, proto.t()).squeeze(-1)  # (Bd, 196)
                        hardest = torch.topk(1.0 - sims, k=4, dim=1).values
                        loss_terms.append(F.relu(0.55 - hardest).mean())
            if not loss_terms:
                continue
            loss = torch.stack(loss_terms).mean()
            opt.zero_grad()
            loss.backward()
            opt.step()
            tot_loss += float(loss.item())
            steps += 1
        if ep % 4 == 0 or ep == epochs:
            print(f"[PatchCore v4 {ep:02d}/{epochs}] metric_loss={tot_loss/max(1,steps):.4f}", flush=True)

    param_cnt = sum(p.numel() for p in extractor.parameters())
    export_static_onnx(extractor, out_dir / "patchcore_feat.onnx", ["features"])
    extractor = extractor.to(device)

    eval_specs = [
        ("bottle", False),
        ("metal_nut", False),
        ("transistor", False),
        ("kolektor_sdd2", False),
        ("screw", False),
        ("screw", True),
    ]
    results = {}
    for cat, do_align in eval_specs:
        r = eval_patchcore_v4_domain(extractor, data_root / cat, cat, device, align_rot=do_align, seed=seed)
        results[r["key"]] = r
        print(
            f"[PatchCore v4 FP32] {r['key']:16s} | Img-AUC={r['image_auroc']:.4f} | Pix-AUC={r['pixel_auroc']:.4f}",
            flush=True,
        )
    return {"arch": "PatchCoreLiteExtractorV4", "param_count": param_cnt, "out_dim": 32, "fp32_eval": results}


# ==============================================================================
# 4. Task 3: 打包轻量 224x224 无损评估包 eval_pack_v4.zip (全 16 域 INT8 Simulator)
# ==============================================================================
def save_rgb_png(src: Path, dst: Path, align_rot: bool = False):
    with Image.open(src) as raw:
        im = raw.convert("RGB")
        if align_rot:
            im, _ = align_principal_axis_pil(im)
        im = im.resize((224, 224), Image.BILINEAR)
        im.save(dst, format="PNG")


def save_mask_png(mask_path: Path | None, dst: Path, size: int, raw_img_for_align: Path | None = None):
    if mask_path is None or not mask_path.exists():
        Image.new("L", (size, size), 0).save(dst, format="PNG")
        return
    with Image.open(mask_path) as rm:
        m = rm.convert("L")
        if raw_img_for_align is not None:
            with Image.open(raw_img_for_align) as rim:
                _, m = align_principal_axis_pil(rim, m)
        m = m.resize((size, size), Image.NEAREST)
        bin_arr = (np.asarray(m, dtype=np.uint8) >= 64).astype(np.uint8) * 255
        Image.fromarray(bin_arr, mode="L").save(dst, format="PNG")


def export_eval_pack_zip(data_root: Path, out_dir: Path, seed: int = 42):
    print("\n================ [Task 3] 打包轻量全 16 域验证校准包 eval_pack_v4.zip ================", flush=True)
    stage = out_dir / "eval_pack_stage"
    if stage.exists():
        shutil.rmtree(stage)
    calib_dir = stage / "calib_uni16"
    val_dir = stage / "val_uni16"
    pc_dir = stage / "patchcore_v4"
    for d in (calib_dir, val_dir, pc_dir):
        d.mkdir(parents=True, exist_ok=True)

    tr_real, va_all, _ = load_all16_splits(data_root, seed=seed)
    rng = random.Random(seed)

    # 1) calib_uni16: 每域分层抽取 4 张共 64 张（全部来自训练集，零泄漏）
    by_dom = defaultdict(list)
    for it in tr_real:
        by_dom[it["category"]].append(it)
    calib_items = []
    for dom in ALL16_DOMAINS:
        grp = list(by_dom[dom])
        rng.shuffle(grp)
        ok_g = [x for x in grp if x["label"] == 0][:2]
        ng_g = [x for x in grp if x["label"] == 1][:2]
        picked = ok_g + ng_g
        if len(picked) < 4:
            used = {x["path"] for x in picked}
            picked.extend([x for x in grp if x["path"] not in used][: 4 - len(picked)])
        calib_items.extend(picked[:4])

    for i, it in enumerate(calib_items):
        save_rgb_png(it["path"], calib_dir / f"calib_{i:02d}_{it['category']}.png")

    # 2) val_uni16: MVTec 全 15 类 100% 留出验证 + KolektorSDD2 测试集分层抽样 240 张 (共覆盖 16 域)
    va_by_dom = defaultdict(list)
    for it in va_all:
        va_by_dom[it["category"]].append(it)
    val_selected = []
    for dom in ALL16_DOMAINS:
        grp = list(va_by_dom[dom])
        if dom == "kolektor_sdd2" and len(grp) > 240:
            ok_g = [x for x in grp if x["label"] == 0]
            ng_g = [x for x in grp if x["label"] == 1]
            rng.shuffle(ok_g)
            rng.shuffle(ng_g)
            n_ng = max(1, int(round(240 * len(ng_g) / len(grp))))
            grp = ng_g[:n_ng] + ok_g[: 240 - n_ng]
        val_selected.extend(grp)

    val_manifest = []
    jobs = []
    for i, it in enumerate(val_selected):
        fn = f"val_{i:04d}_{it['category']}.png"
        mfn = f"mask_{i:04d}.png"
        jobs.append((it["path"], val_dir / fn, False, it.get("mask_path"), val_dir / mfn, 28, None))
        val_manifest.append({
            "file": fn,
            "mask_file": mfn,
            "label": int(it["label"]),
            "aux_id": int(DOMAIN_TO_ID[it["category"]]),
            "subtype": it["category"],
            "category": it["category"],
        })

    # 3) patchcore_v4: 6 个评估域 (含 screw_raw 与 screw_aligned)
    pc_manifest = {}
    pc_specs = [
        ("bottle", False, 200),
        ("metal_nut", False, 200),
        ("transistor", False, 200),
        ("kolektor_sdd2", False, 200),
        ("screw", False, 200),
        ("screw", True, 200),
    ]
    for cat, do_align, max_test in pc_specs:
        key = f"{cat}_aligned" if do_align else cat
        cdir = data_root / cat
        goods = sorted((cdir / "train" / "good").glob("*.png"))
        rng.shuffle(goods)
        bank_names = []
        for bi, gp in enumerate(goods[:16]):
            bfn = f"{key}_bank_{bi:02d}.png"
            jobs.append((gp, pc_dir / bfn, do_align, None, None, 14, None))
            bank_names.append(bfn)

        t_entries = []
        for sub_dir in sorted(d for d in (cdir / "test").iterdir() if d.is_dir()):
            sub = sub_dir.name
            lbl = 0 if sub == "good" else 1
            for tp in sorted(sub_dir.glob("*.png")):
                t_entries.append((tp, sub, lbl, resolve_gt_mask_path(cdir, sub, tp)))
        if len(t_entries) > max_test:
            ng_e = [e for e in t_entries if e[2] == 1]
            ok_e = [e for e in t_entries if e[2] == 0]
            rng.shuffle(ng_e)
            rng.shuffle(ok_e)
            n_ng = max(1, int(round(max_test * len(ng_e) / len(t_entries))))
            t_entries = ng_e[:n_ng] + ok_e[: max_test - n_ng]

        test_list = []
        for ti, (tp, sub, lbl, mp) in enumerate(t_entries):
            tfn = f"{key}_test_{ti:03d}.png"
            mfn = f"{key}_mask14_{ti:03d}.png"
            jobs.append((tp, pc_dir / tfn, do_align, mp, pc_dir / mfn, 14, tp if do_align else None))
            test_list.append({"file": tfn, "mask_file": mfn, "label": lbl, "subtype": sub})
        pc_manifest[key] = {"category": cat, "aligned": do_align, "bank": bank_names, "tests": test_list}

    def _run_job(args):
        src, dst_img, al, mp, dst_mask, msz, align_src = args
        save_rgb_png(src, dst_img, align_rot=al)
        if dst_mask is not None:
            save_mask_png(mp, dst_mask, size=msz, raw_img_for_align=align_src)

    with ThreadPoolExecutor(max_workers=12) as pool:
        list(pool.map(_run_job, jobs))

    (stage / "val_uni16_manifest.json").write_text(json.dumps(val_manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    (stage / "patchcore_v4_manifest.json").write_text(json.dumps(pc_manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    zip_path = out_dir / "eval_pack_v4.zip"
    if zip_path.exists():
        zip_path.unlink()
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for p in sorted(stage.rglob("*")):
            if p.is_file():
                zf.write(p, p.relative_to(stage).as_posix())
    shutil.rmtree(stage)
    print(f"已生成全 16 域验证打包: {zip_path} ({zip_path.stat().st_size / (1024*1024):.2f} MB, calib={len(calib_items)}, val={len(val_manifest)})", flush=True)
    return {"zip_file": zip_path.name, "calib_count": len(calib_items), "val_count": len(val_manifest)}


def main():
    project_root = Path(__file__).resolve().parent.parent
    parser = argparse.ArgumentParser(description="DNK230D v4.0 16 域预训练与工业特征强化")
    parser.add_argument("--data-root", type=Path, default=project_root / "datasets" / "mvtec_ad")
    parser.add_argument("--out-dir", type=Path, default=Path(__file__).resolve().parent / "out")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()

    args.out_dir.mkdir(parents=True, exist_ok=True)
    random.seed(args.seed)
    np.random.seed(args.seed)
    torch.manual_seed(args.seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(args.seed)

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    print(f"v4.0 运行设备: {torch.cuda.get_device_name(0) if device.type == 'cuda' else 'CPU'}", flush=True)

    rep_path = args.out_dir / "v4_fp32_report.json"
    summary = json.loads(rep_path.read_text(encoding="utf-8")) if rep_path.exists() else {}
    summary["device"] = torch.cuda.get_device_name(0) if device.type == "cuda" else "CPU"

    if args.resume and (args.out_dir / "part_uni16.onnx").exists() and (args.out_dir / "industrial_backbone.pt").exists() and "uni16" in summary:
        print("[Task 1 复用] 已有 part_uni16 与 industrial_backbone 结果", flush=True)
    else:
        summary["uni16"] = run_uni16_training(args.data_root, args.out_dir, device, seed=args.seed)
        rep_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

    if args.resume and (args.out_dir / "patchcore_feat.onnx").exists() and "patchcore_v4" in summary:
        print("[Task 2 复用] 已有 patchcore_v4 结果", flush=True)
    else:
        summary["patchcore_v4"] = run_patchcore_v4(args.data_root, args.out_dir, device, seed=args.seed)
        rep_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

    if args.resume and (args.out_dir / "eval_pack_v4.zip").exists() and "eval_pack" in summary:
        print("[Task 3 复用] 已有 eval_pack_v4.zip", flush=True)
    else:
        summary["eval_pack"] = export_eval_pack_zip(args.data_root, args.out_dir, seed=args.seed)
        rep_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"\nv4.0 全栈训练报告已保存: {rep_path}", flush=True)


if __name__ == "__main__":
    main()
