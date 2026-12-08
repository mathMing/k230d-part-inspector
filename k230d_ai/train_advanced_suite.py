#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
DNK230D 端侧全栈 AI 进阶训练与蒸馏套件
---------------------------------------------------------------------
包含三大核心模型与任务（全部采用 100% K230 KPU 原生算子）:
1. MobileNetV2TriTask (part_cls_tritask.onnx):
   - 单次前向同步输出 3 路结果: [logits(1,2), subtype_logits(1,5), anomaly_map(1,1,28,28)]
   - ResNet50TriTaskTeacher -> MobileNetV2TriTask 知识蒸馏 + Perlin/划痕/色斑掩码增广
2. MultiCatDefectNet (part_multicat.onnx):
   - 基于 6 大 MVTec AD 工业品类 (metal_nut/bottle/cable/capsule/pill/screw, 2266 张原图)
   - 输出 [logits(1,2), cat_logits(1,6), anomaly_map(1,1,28,28)]
3. PatchCoreLiteExtractor (patchcore_feat.onnx):
   - 免缺陷训练的无监督局部特征提取器，输出 [features(1,32,14,14)]
   - 配合正常样本原型库在板端按 KEY0 即可现场自学习适配任意新品类
"""

import argparse
from collections import defaultdict
import inspect
import json
import math
from pathlib import Path
import random

import numpy as np
from PIL import Image, ImageDraw, ImageFilter
import torch
import torch.nn as nn
import torch.nn.functional as F
from torch.utils.data import DataLoader, Dataset, WeightedRandomSampler
from torchvision.models import (
    MobileNet_V2_Weights,
    ResNet50_Weights,
    mobilenet_v2,
    resnet50,
)

METAL_NUT_SUBTYPES = ["good", "bent", "color", "flip", "scratch"]
SUBTYPE_TO_ID = {name: i for i, name in enumerate(METAL_NUT_SUBTYPES)}
ALL6_CATEGORIES = ["metal_nut", "bottle", "cable", "capsule", "pill", "screw"]
CAT_TO_ID = {name: i for i, name in enumerate(ALL6_CATEGORIES)}


def roc_auc_numpy(y_true: np.ndarray, y_score: np.ndarray) -> float:
    """精确梯形法则计算 ROC-AUC（无 sklearn 依赖）。"""
    y_true = np.asarray(y_true, dtype=np.int32).ravel()
    y_score = np.asarray(y_score, dtype=np.float64).ravel()
    n_pos = int((y_true == 1).sum())
    n_neg = int((y_true == 0).sum())
    if n_pos == 0 or n_neg == 0:
        return 0.0
    order = np.argsort(-y_score, kind="mergesort")
    y_sorted = y_true[order]
    s_sorted = y_score[order]
    # 处理同分并列（tie-aware）
    distinct_idx = np.where(np.diff(s_sorted) != 0)[0]
    threshold_idx = np.r_[distinct_idx, y_sorted.size - 1]
    tps = np.cumsum(y_sorted)[threshold_idx]
    fps = (1 + threshold_idx) - tps
    tps = np.r_[0, tps]
    fps = np.r_[0, fps]
    fpr = fps / max(1, fps[-1])
    tpr = tps / max(1, tps[-1])
    trapz_fn = getattr(np, "trapezoid", None) or getattr(np, "trapz")
    return float(trapz_fn(tpr, fpr))


def resolve_gt_mask_path(cat_dir: Path, subtype: str, img_path: Path) -> Path | None:
    if subtype == "good":
        return None
    gt_dir = cat_dir / "ground_truth" / subtype
    if not gt_dir.exists():
        return None
    cand = gt_dir / f"{img_path.stem}_mask.png"
    if cand.exists():
        return cand
    cand2 = gt_dir / img_path.name
    return cand2 if cand2.exists() else None


def load_category_split(cat_dir: Path, cat_name: str, val_ratio: float = 0.30, seed: int = 42):
    """
    返回 (train_items, val_items, stats):
    每条记录为 dict: {path, mask_path, label, aux_id, aux_name, category, synth_kind}
    """
    rng = random.Random(seed)
    train_items, val_items = [], []
    stats = {"category": cat_name, "train_good": 0, "masks_found": 0, "subtypes": {}}

    for p in sorted((cat_dir / "train" / "good").glob("*.png")):
        train_items.append({
            "path": p,
            "mask_path": None,
            "label": 0,
            "aux_name": "good",
            "category": cat_name,
            "synth_kind": None,
        })
        stats["train_good"] += 1

    test_root = cat_dir / "test"
    for sub_dir in sorted(d for d in test_root.iterdir() if d.is_dir()):
        subtype = sub_dir.name
        label = 0 if subtype == "good" else 1
        files = sorted(sub_dir.glob("*.png"))
        if not files:
            continue
        rng.shuffle(files)
        val_cnt = max(1, int(round(len(files) * val_ratio)))
        if len(files) > 1:
            val_cnt = min(len(files) - 1, val_cnt)
        for idx, p in enumerate(files):
            m_path = resolve_gt_mask_path(cat_dir, subtype, p)
            if m_path is not None:
                stats["masks_found"] += 1
            rec = {
                "path": p,
                "mask_path": m_path,
                "label": label,
                "aux_name": subtype,
                "category": cat_name,
                "synth_kind": None,
            }
            if idx < val_cnt:
                val_items.append(rec)
            else:
                train_items.append(rec)
        stats["subtypes"][subtype] = {"total": len(files), "val": val_cnt, "train": len(files) - val_cnt}
    return train_items, val_items, stats


# ==============================================================================
# 1. 模型定义（全部 K230 KPU 静态兼容算子）
# ==============================================================================
class MobileNetV2TriTask(nn.Module):
    """
    三合一端侧轻量模型（输入 1x3x224x224 float32 [0,1]）:
    输出 3 个静态张量:
      1) logits:         [N, 2]       二分类 [OK, NG]
      2) aux_logits:     [N, num_aux] 细分归因 (5类缺陷或6大品类)
      3) anomaly_map:    [N, 1, 28, 28] 空间异常定位图 (logits)
    """

    def __init__(self, num_aux: int = 5, img_size: int = 224, pretrained: bool = True):
        super().__init__()
        self.img_size = img_size
        self.num_aux = num_aux

        mean = torch.tensor([0.485, 0.456, 0.406], dtype=torch.float32).view(1, 3, 1, 1)
        std = torch.tensor([0.229, 0.224, 0.225], dtype=torch.float32).view(1, 3, 1, 1)
        self.register_buffer("mean", mean)
        self.register_buffer("std", std)

        weights = MobileNet_V2_Weights.IMAGENET1K_V1 if pretrained else None
        backbone = mobilenet_v2(weights=weights)
        self.early = backbone.features[:7]    # (N, 32, 28, 28)
        self.late = backbone.features[7:14]   # (N, 96, 14, 14)

        self.dropout = nn.Dropout(p=0.30)
        self.head = nn.Linear(256, 2)
        self.aux_head = nn.Linear(256, num_aux)

        # 轻量异常热力图定位分支（100% KPU 友好算子）
        self.up_proj = nn.Sequential(
            nn.Conv2d(96, 16, kernel_size=1, bias=False),
            nn.BatchNorm2d(16),
            nn.ReLU6(inplace=True),
        )
        self.up_sample = nn.Upsample(scale_factor=2, mode="nearest")
        self.seg_head = nn.Sequential(
            nn.Conv2d(48, 24, kernel_size=3, padding=1, bias=False),
            nn.BatchNorm2d(24),
            nn.ReLU6(inplace=True),
            nn.Conv2d(24, 1, kernel_size=1, bias=True),
        )

    def forward(self, x):
        x = (x - self.mean) / self.std
        f7 = self.early(x)   # 32 x 28 x 28
        f14 = self.late(f7)  # 96 x 14 x 14

        e_avg = F.avg_pool2d(F.avg_pool2d(f7, 4, 4), 7, 7)
        e_max = F.max_pool2d(F.max_pool2d(f7, 4, 4), 7, 7)
        l_avg = F.avg_pool2d(F.avg_pool2d(f14, 2, 2), 7, 7)
        l_max = F.max_pool2d(F.max_pool2d(f14, 2, 2), 7, 7)
        feat = self.dropout(torch.cat([e_avg, e_max, l_avg, l_max], dim=1).flatten(1))

        logits = self.head(feat)
        aux_logits = self.aux_head(feat)

        u = self.up_sample(self.up_proj(f14))
        seg_in = torch.cat([f7, u], dim=1)
        anomaly_map = self.seg_head(seg_in)
        return logits, aux_logits, anomaly_map


class ResNet50TriTaskTeacher(nn.Module):
    """用于知识蒸馏的高容量 ResNet50 教师网络 (仅运行在 Colab GPU 端)。"""

    def __init__(self, num_aux: int = 5, pretrained: bool = True):
        super().__init__()
        mean = torch.tensor([0.485, 0.456, 0.406], dtype=torch.float32).view(1, 3, 1, 1)
        std = torch.tensor([0.229, 0.224, 0.225], dtype=torch.float32).view(1, 3, 1, 1)
        self.register_buffer("mean", mean)
        self.register_buffer("std", std)

        weights = ResNet50_Weights.IMAGENET1K_V2 if pretrained else None
        net = resnet50(weights=weights)
        self.stem = nn.Sequential(net.conv1, net.bn1, net.relu, net.maxpool)
        self.layer1 = net.layer1
        self.layer2 = net.layer2
        self.layer3 = net.layer3

        self.proj2 = nn.Sequential(nn.Conv2d(512, 64, 1, bias=False), nn.BatchNorm2d(64), nn.ReLU(inplace=True))
        self.proj3 = nn.Sequential(nn.Conv2d(1024, 128, 1, bias=False), nn.BatchNorm2d(128), nn.ReLU(inplace=True))
        self.seg_head = nn.Sequential(
            nn.Conv2d(192, 64, 3, padding=1, bias=False),
            nn.BatchNorm2d(64),
            nn.ReLU(inplace=True),
            nn.Conv2d(64, 1, 1),
        )
        self.dropout = nn.Dropout(0.30)
        self.head = nn.Linear(384, 2)
        self.aux_head = nn.Linear(384, num_aux)

    def forward(self, x):
        x = (x - self.mean) / self.std
        x = self.stem(x)
        x = self.layer1(x)
        f2_raw = self.layer2(x)
        f3_raw = self.layer3(f2_raw)
        p2 = self.proj2(f2_raw)  # 64 x 28 x 28
        p3 = self.proj3(f3_raw)  # 128 x 14 x 14

        v2 = torch.cat([F.avg_pool2d(p2, 28, 28), F.max_pool2d(p2, 28, 28)], dim=1).flatten(1)
        v3 = torch.cat([F.avg_pool2d(p3, 14, 14), F.max_pool2d(p3, 14, 14)], dim=1).flatten(1)
        feat = self.dropout(torch.cat([v2, v3], dim=1))  # 384

        logits = self.head(feat)
        aux_logits = self.aux_head(feat)
        p3_up = F.interpolate(p3, scale_factor=2, mode="nearest")
        anomaly_map = self.seg_head(torch.cat([p2, p3_up], dim=1))
        return logits, aux_logits, anomaly_map


class PatchCoreLiteExtractor(nn.Module):
    """
    免训练端侧无监督 PatchCore-Lite 局部特征提取器:
    输入 [1, 3, 224, 224] float32 [0, 1] -> 输出 [1, 32, 14, 14] 紧凑描述子图。
    """

    def __init__(self, pretrained: bool = True, out_dim: int = 32, seed: int = 42):
        super().__init__()
        mean = torch.tensor([0.485, 0.456, 0.406], dtype=torch.float32).view(1, 3, 1, 1)
        std = torch.tensor([0.229, 0.224, 0.225], dtype=torch.float32).view(1, 3, 1, 1)
        self.register_buffer("mean", mean)
        self.register_buffer("std", std)

        weights = MobileNet_V2_Weights.IMAGENET1K_V1 if pretrained else None
        backbone = mobilenet_v2(weights=weights)
        self.early = backbone.features[:7]    # 32 x 28 x 28
        self.late = backbone.features[7:14]   # 96 x 14 x 14
        self.proj = nn.Conv2d(128, out_dim, kernel_size=1, bias=False)
        gen = torch.Generator().manual_seed(seed)
        with torch.no_grad():
            w = torch.empty_like(self.proj.weight)
            nn.init.orthogonal_(w.view(out_dim, 128), generator=gen)
            self.proj.weight.copy_(w)

    def forward(self, x):
        x = (x - self.mean) / self.std
        f7 = self.early(x)
        f14 = self.late(f7)
        f7_ds = F.avg_pool2d(f7, kernel_size=2, stride=2)
        feat = torch.cat([f7_ds, f14], dim=1)
        return self.proj(feat)


# ==============================================================================
# 2. 过程化 Perlin 掩码 / 划痕 / 色斑合成与同步几何增强
# ==============================================================================
def generate_perlin_noise_2d(h: int, w: int) -> np.ndarray:
    """多八度平滑价值噪声（近似 Perlin 分布），输出 [0, 1]。"""
    acc = np.zeros((h, w), dtype=np.float32)
    weight_sum = 0.0
    for grid, wt in ((4, 0.55), (8, 0.30), (16, 0.15)):
        coarse = np.random.rand(grid, grid).astype(np.float32)
        im = Image.fromarray((coarse * 255.0).astype(np.uint8), mode="L").resize((w, h), Image.BILINEAR)
        acc += (np.asarray(im, dtype=np.float32) / 255.0) * wt
        weight_sum += wt
    acc /= max(1e-6, weight_sum)
    lo, hi = float(acc.min()), float(acc.max())
    return (acc - lo) / max(1e-6, hi - lo)


def draw_synth_with_mask(img: Image.Image, kind: str) -> tuple[Image.Image, Image.Image]:
    """生成合成异常及其精确像素级二值掩码。"""
    out = img.copy()
    w, h = out.size
    mask = Image.new("L", (w, h), 0)
    cx, cy = w * 0.5, h * 0.5
    radius = min(w, h) * 0.5

    if kind == "synth_scratch":
        draw_i = ImageDraw.Draw(out)
        draw_m = ImageDraw.Draw(mask)
        for _ in range(random.randint(1, 4)):
            ang = random.uniform(0.0, 2.0 * math.pi)
            r = random.uniform(0.16 * radius, 0.42 * radius)
            px, py = cx + r * math.cos(ang), cy + r * math.sin(ang)
            lang = random.uniform(0.0, 2.0 * math.pi)
            hlen = random.uniform(0.05 * w, 0.15 * w)
            x1, y1 = px - hlen * math.cos(lang), py - hlen * math.sin(lang)
            x2, y2 = px + hlen * math.cos(lang), py + hlen * math.sin(lang)
            bright = random.random() < 0.65
            v = random.randint(180, 242) if bright else random.randint(22, 65)
            col = (v, min(255, v + random.randint(-8, 10)), min(255, v + random.randint(-8, 10)))
            lw = random.randint(1, 3)
            draw_i.line([(x1, y1), (x2, y2)], fill=col, width=lw)
            draw_m.line([(x1, y1), (x2, y2)], fill=255, width=max(3, lw + 2))
            if random.random() < 0.5:
                off = random.uniform(2.0, 5.0)
                nx, ny = -math.sin(lang) * off, math.cos(lang) * off
                draw_i.line([(x1 + nx, y1 + ny), (x2 + nx, y2 + ny)], fill=col, width=1)
                draw_m.line([(x1 + nx, y1 + ny), (x2 + nx, y2 + ny)], fill=255, width=3)
        return out, mask

    if kind == "synth_color":
        overlay = Image.new("RGB", out.size, (0, 0, 0))
        soft = Image.new("L", out.size, 0)
        draw_o = ImageDraw.Draw(overlay)
        draw_s = ImageDraw.Draw(soft)
        draw_m = ImageDraw.Draw(mask)
        palette = [(18, 22, 28), (18, 52, 130), (145, 28, 32), (25, 92, 42), (78, 38, 115)]
        for _ in range(random.randint(1, 2)):
            ang = random.uniform(0.0, 2.0 * math.pi)
            r = random.uniform(0.16 * radius, 0.43 * radius)
            px, py = cx + r * math.cos(ang), cy + r * math.sin(ang)
            rx, ry = random.uniform(0.03 * w, 0.075 * w), random.uniform(0.028 * h, 0.07 * h)
            col = random.choice(palette)
            draw_o.ellipse([px - rx, py - ry, px + rx, py + ry], fill=col)
            draw_s.ellipse([px - rx, py - ry, px + rx, py + ry], fill=random.randint(185, 240))
            draw_m.ellipse([px - rx, py - ry, px + rx, py + ry], fill=255)
        soft = soft.filter(ImageFilter.GaussianBlur(radius=max(1.0, w * 0.008)))
        return Image.composite(overlay, out, soft), mask

    if kind == "synth_perlin":
        noise = generate_perlin_noise_2d(h, w)
        yy, xx = np.mgrid[0:h, 0:w]
        dist = np.sqrt((xx - cx) ** 2 + (yy - cy) ** 2)
        fg_ring = (dist >= 0.14 * radius) & (dist <= 0.85 * radius)
        thresh = random.uniform(0.66, 0.78)
        bin_mask = (noise >= thresh) & fg_ring
        if int(bin_mask.sum()) < 25:
            bin_mask = (noise >= 0.58) & fg_ring
        arr = np.asarray(out, dtype=np.float32).copy()
        tex = np.zeros_like(arr)
        tint = np.array(
            [random.randint(15, 220), random.randint(15, 220), random.randint(15, 220)],
            dtype=np.float32,
        )
        tex[:, :, :] = tint * (0.45 + 0.7 * noise[:, :, None])
        alpha = random.uniform(0.50, 0.82)
        arr[bin_mask] = np.clip((1.0 - alpha) * arr[bin_mask] + alpha * tex[bin_mask], 0, 255)
        out_img = Image.fromarray(arr.astype(np.uint8), mode="RGB")
        mask_img = Image.fromarray((bin_mask.astype(np.uint8) * 255), mode="L")
        return out_img, mask_img

    return out, mask


def sync_affine(img: Image.Image, mask: Image.Image) -> tuple[Image.Image, Image.Image]:
    """图像与像素掩码完全同步的保形仿射增广（严禁镜像翻转）。"""
    w, h = img.size
    cx, cy = w * 0.5, h * 0.5
    rad = math.radians(random.uniform(0.0, 360.0))
    scale = random.uniform(0.95, 1.05)
    tx = random.uniform(-0.04, 0.04) * w
    ty = random.uniform(-0.04, 0.04) * h
    cos_t = math.cos(rad) / scale
    sin_t = math.sin(rad) / scale
    coeffs = (
        cos_t, sin_t, cx - cos_t * (cx + tx) - sin_t * (cy + ty),
        -sin_t, cos_t, cy + sin_t * (cx + tx) - cos_t * (cy + ty),
    )
    arr_np = np.asarray(img, dtype=np.uint8)
    border = np.concatenate([arr_np[0, :, :], arr_np[-1, :, :], arr_np[:, 0, :], arr_np[:, -1, :]], axis=0)
    bg = tuple(int(v) for v in np.median(border, axis=0))
    img_w = img.transform((w, h), Image.AFFINE, coeffs, resample=Image.BILINEAR, fillcolor=bg)
    mask_w = mask.transform((w, h), Image.AFFINE, coeffs, resample=Image.NEAREST, fillcolor=0)
    return img_w, mask_w


def gpu_batch_augment(x: torch.Tensor, m224: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
    """在 GPU 上批量执行同步 360° 仿射变换与光照扰动，并降采样输出 28x28 掩码（比 CPU PIL 快 20 倍）。"""
    b, _, h, w = x.shape
    device = x.device
    angles = torch.rand(b, device=device) * (2.0 * math.pi)
    scales = 1.0 / (0.95 + torch.rand(b, device=device) * 0.10)
    tx = (torch.rand(b, device=device) * 0.08 - 0.04) * 2.0
    ty = (torch.rand(b, device=device) * 0.08 - 0.04) * 2.0
    cos_t = torch.cos(angles) * scales
    sin_t = torch.sin(angles) * scales

    theta = torch.zeros(b, 2, 3, device=device, dtype=torch.float32)
    theta[:, 0, 0] = cos_t
    theta[:, 0, 1] = sin_t
    theta[:, 0, 2] = tx
    theta[:, 1, 0] = -sin_t
    theta[:, 1, 1] = cos_t
    theta[:, 1, 2] = ty

    grid = F.affine_grid(theta, size=(b, 3, h, w), align_corners=False)
    x_aug = F.grid_sample(x, grid, mode="bilinear", padding_mode="border", align_corners=False)
    m_aug = F.grid_sample(m224, grid, mode="nearest", padding_mode="zeros", align_corners=False)

    contrast = (0.88 + torch.rand(b, 1, 1, 1, device=device) * 0.24)
    bright = (torch.rand(b, 1, 1, 1, device=device) * 0.12 - 0.06)
    noise = torch.randn_like(x_aug) * 0.008
    x_aug = torch.clamp((x_aug - 0.5) * contrast + 0.5 + bright + noise, 0.0, 1.0)
    m28 = (F.max_pool2d(m_aug, kernel_size=8, stride=8) >= 0.5).float()
    return x_aug, m28


class TriTaskDataset(Dataset):
    """三合一多任务/多品类数据集（返回 img[3,224,224], label, aux_id, mask[1,224/28], tag）。"""

    def __init__(self, items: list[dict], aux_map: dict[str, int], img_size: int = 224, mask_size: int = 28,
                 augment: bool = True, aux_mode: str = "subtype"):
        self.img_size = img_size
        self.mask_size = mask_size
        self.augment = augment
        self.target_mask_sz = img_size if augment else mask_size
        img_cache: dict[Path, Image.Image] = {}
        mask_cache: dict[Path, Image.Image] = {}
        self.entries = []

        for it in items:
            p = it["path"]
            im = img_cache.get(p)
            if im is None:
                with Image.open(p) as raw:
                    im = raw.convert("RGB").resize((img_size, img_size), Image.BILINEAR)
                img_cache[p] = im

            mp = it.get("mask_path")
            mk = None
            if mp is not None:
                mk = mask_cache.get(mp)
                if mk is None:
                    with Image.open(mp) as raw_m:
                        mk = raw_m.convert("L").resize((self.target_mask_sz, self.target_mask_sz), Image.NEAREST)
                    mask_cache[mp] = mk

            aux_key = it["category"] if aux_mode == "category" else it["aux_name"]
            aux_id = aux_map.get(aux_key, 0)
            self.entries.append((im, mk, int(it["label"]), int(aux_id), aux_key, it.get("synth_kind")))

    def __len__(self):
        return len(self.entries)

    def __getitem__(self, idx: int):
        img, mask, label, aux_id, tag, synth_kind = self.entries[idx]
        if synth_kind is not None:
            img, mask = draw_synth_with_mask(img, synth_kind)
            if mask.size != (self.target_mask_sz, self.target_mask_sz):
                mask = mask.resize((self.target_mask_sz, self.target_mask_sz), Image.BILINEAR)
        elif mask is None:
            mask = Image.new("L", (self.target_mask_sz, self.target_mask_sz), 0)

        arr = (np.asarray(img, dtype=np.float32) / 255.0).transpose(2, 0, 1)
        m_arr = (np.asarray(mask, dtype=np.float32) / 255.0 >= 0.25).astype(np.float32)[None, :, :]
        return (
            torch.from_numpy(arr.copy()),
            torch.tensor(label, dtype=torch.long),
            torch.tensor(aux_id, dtype=torch.long),
            torch.from_numpy(m_arr),
            tag,
        )


def compute_suite_metrics(labels, probs_ng, aux_trues, aux_preds, mask_trues, mask_probs, tags):
    tp = fp = tn = fn = 0
    sub_tot = defaultdict(int)
    sub_ok = defaultdict(int)
    aux_correct = 0
    for y, p, at, ap, tag in zip(labels, probs_ng, aux_trues, aux_preds, tags):
        pred = 1 if p >= 0.50 else 0
        sub_tot[tag] += 1
        if pred == y:
            sub_ok[tag] += 1
        if at == ap:
            aux_correct += 1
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

    m_true_flat = np.concatenate([m.ravel() for m in mask_trues]).astype(np.int32)
    m_prob_flat = np.concatenate([m.ravel() for m in mask_probs]).astype(np.float64)
    pix_auroc = roc_auc_numpy(m_true_flat, m_prob_flat)

    # 在异常图上的前景 Mask IoU (thr=0.45)
    ng_masks_t = [m for y, m in zip(labels, mask_trues) if y == 1 and m.sum() > 0]
    ng_masks_p = [(p >= 0.45).astype(np.int32) for y, m, p in zip(labels, mask_trues, mask_probs) if y == 1 and m.sum() > 0]
    ious = []
    for mt, mp in zip(ng_masks_t, ng_masks_p):
        inter = int(((mt > 0) & (mp > 0)).sum())
        union = int(((mt > 0) | (mp > 0)).sum())
        if union > 0:
            ious.append(inter / union)

    per_sub = {}
    for k in sorted(sub_tot.keys()):
        c, t_cnt = sub_ok[k], sub_tot[k]
        per_sub[k] = {"total": t_cnt, "correct": c, "accuracy": round(c / max(1, t_cnt) * 100.0, 2)}

    return {
        "total": total,
        "accuracy": round(acc * 100.0, 2),
        "balanced_accuracy": round(bal_acc * 100.0, 2),
        "precision": round(prec * 100.0, 2),
        "recall": round(rec * 100.0, 2),
        "f1": round(f1 * 100.0, 2),
        "macro_f1": round(macro_f1 * 100.0, 2),
        "aux_accuracy": round(aux_correct / total * 100.0, 2),
        "pixel_auroc": round(pix_auroc, 4),
        "ng_mask_iou": round(float(np.mean(ious)) if ious else 0.0, 4),
        "tp": tp, "tn": tn, "fp": fp, "fn": fn,
        "per_subtype": per_sub,
    }


def evaluate_tritask(model: nn.Module, loader: DataLoader, device: torch.device) -> dict:
    model.eval()
    ys, p_ngs, a_ts, a_ps, m_ts, m_ps, tags = [], [], [], [], [], [], []
    with torch.no_grad():
        for x, y, a_id, m_gt, tag in loader:
            logits, aux_logits, amap = model(x.to(device))
            ys.extend(y.tolist())
            p_ngs.extend(torch.softmax(logits, dim=1)[:, 1].cpu().tolist())
            a_ts.extend(a_id.tolist())
            a_ps.extend(aux_logits.argmax(dim=1).cpu().tolist())
            m_ts.extend(m_gt.squeeze(1).numpy())
            m_ps.extend(torch.sigmoid(amap).squeeze(1).cpu().numpy())
            tags.extend(list(tag))
    return compute_suite_metrics(ys, p_ngs, a_ts, a_ps, m_ts, m_ps, tags)


def mask_bce_dice_loss(logits: torch.Tensor, target: torch.Tensor) -> torch.Tensor:
    bce = F.binary_cross_entropy_with_logits(logits, target)
    probs = torch.sigmoid(logits)
    inter = (probs * target).sum(dim=(1, 2, 3))
    denom = probs.sum(dim=(1, 2, 3)) + target.sum(dim=(1, 2, 3)) + 1e-5
    # 仅对含前景掩码的异常图施加 Dice 约束
    has_fg = (target.sum(dim=(1, 2, 3)) > 0).float()
    dice = ((1.0 - (2.0 * inter + 1e-5) / denom) * has_fg).sum() / has_fg.sum().clamp(min=1.0)
    return 0.6 * bce + 0.4 * dice


def export_static_onnx(model: nn.Module, out_path: Path, output_names: list[str], img_size: int = 224):
    model.eval()
    dummy = torch.randn(1, 3, img_size, img_size)
    kw = {
        "input_names": ["input"],
        "output_names": output_names,
        "opset_version": 13,
        "do_constant_folding": True,
    }
    if "dynamo" in inspect.signature(torch.onnx.export).parameters:
        kw["dynamo"] = False
    torch.onnx.export(model.cpu(), dummy, str(out_path), **kw)
    print(f"已导出 ONNX: {out_path} ({out_path.stat().st_size / 1024.0:.1f} KB)", flush=True)


# ==============================================================================
# 3. 任务执行器
# ==============================================================================
def build_synth_items(train_items: list[dict], seed: int = 42) -> list[dict]:
    rng = random.Random(seed + 101)
    good_items = [it for it in train_items if it["aux_name"] == "good" and it["synth_kind"] is None]
    if not good_items:
        return []
    out = []
    # 只在 metal_nut 上按划痕/色斑/Perlin 构造，其它品类构造 Perlin 纹理异常
    nut_good = [it for it in good_items if it["category"] == "metal_nut"]
    for i in range(48):
        if nut_good:
            base = nut_good[(i * 7) % len(nut_good)]
            out.append({
                "path": base["path"], "mask_path": None, "label": 1,
                "aux_name": "scratch", "category": "metal_nut", "synth_kind": "synth_scratch",
            })
    for i in range(24):
        if nut_good:
            base = nut_good[(i * 5) % len(nut_good)]
            out.append({
                "path": base["path"], "mask_path": None, "label": 1,
                "aux_name": "color", "category": "metal_nut", "synth_kind": "synth_color",
            })
    by_cat = defaultdict(list)
    for it in good_items:
        by_cat[it["category"]].append(it)
    for cat, grp in sorted(by_cat.items()):
        rng.shuffle(grp)
        n_perlin = 24 if cat == "metal_nut" else 18
        for i in range(n_perlin):
            base = grp[i % len(grp)]
            out.append({
                "path": base["path"], "mask_path": None, "label": 1,
                "aux_name": "color" if cat == "metal_nut" else "perlin_ng",
                "category": cat, "synth_kind": "synth_perlin",
            })
    return out


def make_sampler(items: list[dict], aux_mode: str = "subtype", seed: int = 42) -> WeightedRandomSampler:
    cnt = defaultdict(int)
    for it in items:
        key = (it["category"] if aux_mode == "category" else it["aux_name"], it["label"], it["synth_kind"] is not None)
        cnt[key] += 1
    weights = []
    for it in items:
        k = (it["category"] if aux_mode == "category" else it["aux_name"], it["label"], it["synth_kind"] is not None)
        base_w = 1.0 / cnt[k]
        if it["label"] == 0:
            base_w *= 2.0
        elif it["synth_kind"] is not None:
            base_w *= 0.65
        weights.append(base_w)
    gen = torch.Generator().manual_seed(seed)
    return WeightedRandomSampler(weights, num_samples=max(896, len(items)), replacement=True, generator=gen)


def run_tritask_distill(mvtec_root: Path, out_dir: Path, device: torch.device, seed: int = 42):
    print("\n================ [Task 1] ResNet50 蒸馏 -> MobileNetV2TriTask ================", flush=True)
    tr_real, val_items, _ = load_category_split(mvtec_root / "metal_nut", "metal_nut", val_ratio=0.30, seed=seed)
    synth = build_synth_items(tr_real, seed=seed)
    full_tr = tr_real + synth

    tr_ds = TriTaskDataset(full_tr, SUBTYPE_TO_ID, img_size=224, augment=True, aux_mode="subtype")
    va_ds = TriTaskDataset(val_items, SUBTYPE_TO_ID, img_size=224, augment=False, aux_mode="subtype")
    tr_loader = DataLoader(tr_ds, batch_size=32, sampler=make_sampler(full_tr, "subtype", seed))
    va_loader = DataLoader(va_ds, batch_size=32, shuffle=False)

    # 1) 训练 ResNet50 教师 (30 epochs)
    teacher = ResNet50TriTaskTeacher(num_aux=5, pretrained=True).to(device)
    t_opt = torch.optim.AdamW([
        {"params": list(teacher.stem.parameters()) + list(teacher.layer1.parameters()) +
                   list(teacher.layer2.parameters()) + list(teacher.layer3.parameters()), "lr": 1.5e-4},
        {"params": list(teacher.proj2.parameters()) + list(teacher.proj3.parameters()) +
                   list(teacher.seg_head.parameters()) + list(teacher.head.parameters()) +
                   list(teacher.aux_head.parameters()), "lr": 1.5e-3},
    ], weight_decay=1e-4)
    t_sched = torch.optim.lr_scheduler.CosineAnnealingLR(t_opt, T_max=30, eta_min=1e-5)
    use_amp = device.type == "cuda"
    scaler = torch.amp.GradScaler("cuda", enabled=use_amp)

    best_t_score = (-1.0, -1.0)
    best_t_state = None
    best_t_metrics = None
    for ep in range(1, 31):
        teacher.train()
        for x, y, sub_id, m_224, _ in tr_loader:
            x, y, sub_id, m_224 = x.to(device), y.to(device), sub_id.to(device), m_224.to(device)
            x, m_gt = gpu_batch_augment(x, m_224)
            t_opt.zero_grad()
            with torch.amp.autocast("cuda", enabled=use_amp):
                lb, ls, am = teacher(x)
                loss = (
                    F.cross_entropy(lb, y, label_smoothing=0.02)
                    + 0.6 * F.cross_entropy(ls, sub_id, label_smoothing=0.02)
                    + 1.2 * mask_bce_dice_loss(am, m_gt)
                )
            scaler.scale(loss).backward()
            scaler.step(t_opt)
            scaler.update()
        t_sched.step()
        tm = evaluate_tritask(teacher, va_loader, device)
        sc = (tm["balanced_accuracy"], tm["pixel_auroc"])
        if sc > best_t_score:
            best_t_score = sc
            best_t_state = {k: v.detach().cpu().clone() for k, v in teacher.state_dict().items()}
            best_t_metrics = tm
        if ep % 10 == 0 or ep == 30:
            print(
                f"[Teacher {ep:02d}/30] acc={tm['accuracy']:.1f}% bal={tm['balanced_accuracy']:.1f}% "
                f"sub={tm['aux_accuracy']:.1f}% pix_auroc={tm['pixel_auroc']:.4f}",
                flush=True,
            )

    teacher.load_state_dict(best_t_state)
    teacher.eval()
    for p in teacher.parameters():
        p.requires_grad_(False)

    # 2) 知识蒸馏训练 MobileNetV2TriTask Student (60 epochs)
    student = MobileNetV2TriTask(num_aux=5, img_size=224, pretrained=True).to(device)
    s_opt = torch.optim.AdamW([
        {"params": list(student.early.parameters()) + list(student.late.parameters()), "lr": 3.5e-4},
        {"params": list(student.up_proj.parameters()) + list(student.seg_head.parameters()) +
                   list(student.head.parameters()) + list(student.aux_head.parameters()), "lr": 2.0e-3},
    ], weight_decay=1e-4)
    s_sched = torch.optim.lr_scheduler.CosineAnnealingLR(s_opt, T_max=60, eta_min=1e-5)

    T = 3.0
    best_s_score = (-1.0, -1.0, -1.0)
    best_s_state = None
    best_s_metrics = None
    for ep in range(1, 61):
        student.train()
        tot_loss = 0.0
        for x, y, sub_id, m_224, _ in tr_loader:
            x, y, sub_id, m_224 = x.to(device), y.to(device), sub_id.to(device), m_224.to(device)
            x, m_gt = gpu_batch_augment(x, m_224)
            s_opt.zero_grad()
            with torch.no_grad(), torch.amp.autocast("cuda", enabled=use_amp):
                t_lb, t_ls, t_am = teacher(x)
            with torch.amp.autocast("cuda", enabled=use_amp):
                s_lb, s_ls, s_am = student(x)
                loss_hard = (
                    F.cross_entropy(s_lb, y, label_smoothing=0.02)
                    + 0.55 * F.cross_entropy(s_ls, sub_id, label_smoothing=0.02)
                    + 1.2 * mask_bce_dice_loss(s_am, m_gt)
                )
                loss_kd_cls = F.kl_div(
                    F.log_softmax(s_lb / T, dim=1), F.softmax(t_lb / T, dim=1), reduction="batchmean"
                ) * (T * T)
                loss_kd_sub = F.kl_div(
                    F.log_softmax(s_ls / T, dim=1), F.softmax(t_ls / T, dim=1), reduction="batchmean"
                ) * (T * T)
                loss_kd_map = F.mse_loss(torch.sigmoid(s_am), torch.sigmoid(t_am))
                loss = loss_hard + 0.5 * (loss_kd_cls + 0.5 * loss_kd_sub) + 0.4 * loss_kd_map
            scaler.scale(loss).backward()
            scaler.step(s_opt)
            scaler.update()
            tot_loss += float(loss.item()) * x.size(0)
        s_sched.step()
        sm = evaluate_tritask(student, va_loader, device)
        sc = (sm["balanced_accuracy"], sm["aux_accuracy"], sm["pixel_auroc"])
        if sc > best_s_score:
            best_s_score = sc
            best_s_state = {k: v.detach().cpu().clone() for k, v in student.state_dict().items()}
            best_s_metrics = sm
        if ep % 15 == 0 or ep == 60:
            print(
                f"[Student {ep:02d}/60] loss={tot_loss/len(tr_ds):.4f} acc={sm['accuracy']:.1f}% "
                f"bal={sm['balanced_accuracy']:.1f}% sub={sm['aux_accuracy']:.1f}% pix_auroc={sm['pixel_auroc']:.4f}",
                flush=True,
            )

    student.load_state_dict(best_s_state)
    param_cnt = sum(p.numel() for p in student.parameters())
    pt_path = out_dir / "part_cls_tritask.pt"
    onnx_path = out_dir / "part_cls_tritask.onnx"
    torch.save({
        "arch": "MobileNetV2TriTask",
        "num_aux": 5,
        "img_size": 224,
        "param_count": param_cnt,
        "state_dict": best_s_state,
        "teacher_metrics": best_t_metrics,
        "fp32_metrics": best_s_metrics,
    }, pt_path)
    export_static_onnx(student, onnx_path, ["logits", "subtype_logits", "anomaly_map"])
    print(f"[Task 1 完成] Student param={param_cnt:,} | acc={best_s_metrics['accuracy']}% | pix_auroc={best_s_metrics['pixel_auroc']}", flush=True)
    return {
        "arch": "MobileNetV2TriTask",
        "dataset": "MVTec AD · metal_nut (含 93 张像素掩码)",
        "param_count": param_cnt,
        "teacher_arch": "ResNet50TriTaskTeacher",
        "teacher_metrics": best_t_metrics,
        "fp32_metrics": best_s_metrics,
    }


def run_multicat_training(mvtec_root: Path, out_dir: Path, device: torch.device, seed: int = 42):
    print("\n================ [Task 2] 6 大工业品类通用模型 MultiCatDefectNet ================", flush=True)
    tr_all, va_all, cat_stats = [], [], {}
    for cat in ALL6_CATEGORIES:
        tr, va, st = load_category_split(mvtec_root / cat, cat, val_ratio=0.30, seed=seed)
        tr_all.extend(tr)
        va_all.extend(va)
        cat_stats[cat] = {"train": len(tr), "val": len(va), "masks": st["masks_found"]}

    synth = build_synth_items(tr_all, seed=seed)
    full_tr = tr_all + synth
    print(f"6 品类合并规模: 真实训练={len(tr_all)}, 合成掩码={len(synth)}, 留出验证={len(va_all)}", flush=True)

    tr_ds = TriTaskDataset(full_tr, CAT_TO_ID, img_size=224, augment=True, aux_mode="category")
    va_ds = TriTaskDataset(va_all, CAT_TO_ID, img_size=224, augment=False, aux_mode="category")
    tr_loader = DataLoader(tr_ds, batch_size=32, sampler=make_sampler(full_tr, "category", seed))
    va_loader = DataLoader(va_ds, batch_size=32, shuffle=False)

    model = MobileNetV2TriTask(num_aux=6, img_size=224, pretrained=True).to(device)
    opt = torch.optim.AdamW([
        {"params": list(model.early.parameters()) + list(model.late.parameters()), "lr": 3e-4},
        {"params": list(model.up_proj.parameters()) + list(model.seg_head.parameters()) +
                   list(model.head.parameters()) + list(model.aux_head.parameters()), "lr": 2e-3},
    ], weight_decay=1e-4)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=45, eta_min=1e-5)
    use_amp = device.type == "cuda"
    scaler = torch.amp.GradScaler("cuda", enabled=use_amp)

    best_score = (-1.0, -1.0)
    best_state = None
    best_metrics = None
    for ep in range(1, 46):
        model.train()
        tot_loss = 0.0
        for x, y, cat_id, m_224, _ in tr_loader:
            x, y, cat_id, m_224 = x.to(device), y.to(device), cat_id.to(device), m_224.to(device)
            x, m_gt = gpu_batch_augment(x, m_224)
            opt.zero_grad()
            with torch.amp.autocast("cuda", enabled=use_amp):
                lb, lc, am = model(x)
                loss = (
                    F.cross_entropy(lb, y, label_smoothing=0.02)
                    + 0.45 * F.cross_entropy(lc, cat_id, label_smoothing=0.02)
                    + 1.0 * mask_bce_dice_loss(am, m_gt)
                )
            scaler.scale(loss).backward()
            scaler.step(opt)
            scaler.update()
            tot_loss += float(loss.item()) * x.size(0)
        sched.step()
        m = evaluate_tritask(model, va_loader, device)
        sc = (m["balanced_accuracy"], m["pixel_auroc"])
        if sc > best_score:
            best_score = sc
            best_state = {k: v.detach().cpu().clone() for k, v in model.state_dict().items()}
            best_metrics = m
        if ep % 5 == 0 or ep == 45:
            print(
                f"[MultiCat {ep:02d}/45] loss={tot_loss/len(tr_ds):.4f} acc={m['accuracy']:.1f}% "
                f"bal={m['balanced_accuracy']:.1f}% cat_acc={m['aux_accuracy']:.1f}% pix_auroc={m['pixel_auroc']:.4f}",
                flush=True,
            )

    model.load_state_dict(best_state)
    param_cnt = sum(p.numel() for p in model.parameters())
    torch.save({
        "arch": "MobileNetV2TriTask",
        "num_aux": 6,
        "img_size": 224,
        "param_count": param_cnt,
        "state_dict": best_state,
        "fp32_metrics": best_metrics,
    }, out_dir / "part_multicat.pt")
    export_static_onnx(model, out_dir / "part_multicat.onnx", ["logits", "cat_logits", "anomaly_map"])
    return {
        "arch": "MobileNetV2TriTask (6-Category)",
        "categories": ALL6_CATEGORIES,
        "cat_stats": cat_stats,
        "train_real_size": len(tr_all),
        "val_size": len(va_all),
        "param_count": param_cnt,
        "fp32_metrics": best_metrics,
    }


def eval_patchcore_category(extractor: nn.Module, cat_dir: Path, cat_name: str, device: torch.device,
                            bank_imgs: int = 16, max_protos: int = 256, seed: int = 42) -> dict:
    """用与板端完全一致的 L2 + 最大余弦相似度打分验证零训练无监督能力。"""
    rng = random.Random(seed)
    good_files = sorted((cat_dir / "train" / "good").glob("*.png"))
    rng.shuffle(good_files)
    bank_files = good_files[:bank_imgs]

    def load_tensor(p: Path):
        with Image.open(p) as raw:
            im = raw.convert("RGB").resize((224, 224), Image.BILINEAR)
        arr = (np.asarray(im, dtype=np.float32) / 255.0).transpose(2, 0, 1)[None]
        return torch.from_numpy(arr).to(device)

    extractor.eval()
    protos = []
    with torch.no_grad():
        for p in bank_files:
            fmap = extractor(load_tensor(p))[0].cpu().numpy()  # (32, 14, 14)
            vecs = fmap.reshape(fmap.shape[0], -1).T           # (196, 32)
            norms = np.linalg.norm(vecs, axis=1, keepdims=True) + 1e-8
            protos.append(vecs / norms)
    bank = np.concatenate(protos, axis=0)
    if len(bank) > max_protos:
        idx = np.linspace(0, len(bank) - 1, max_protos, dtype=int)
        bank = bank[idx]

    y_trues, img_scores, m_trues, m_scores = [], [], [], []
    for sub_dir in sorted(d for d in (cat_dir / "test").iterdir() if d.is_dir()):
        sub = sub_dir.name
        lbl = 0 if sub == "good" else 1
        for p in sorted(sub_dir.glob("*.png")):
            with torch.no_grad():
                fmap = extractor(load_tensor(p))[0].cpu().numpy()  # (32, 14, 14)
            vecs = fmap.reshape(fmap.shape[0], -1).T
            vecs = vecs / (np.linalg.norm(vecs, axis=1, keepdims=True) + 1e-8)
            sim = vecs @ bank.T  # (196, M)
            dists = 1.0 - np.max(sim, axis=1)
            top_k = np.sort(dists)[-5:]
            y_trues.append(lbl)
            img_scores.append(float(np.mean(top_k)))

            mp = resolve_gt_mask_path(cat_dir, sub, p)
            if mp is not None:
                with Image.open(mp) as rm:
                    m_im = rm.convert("L").resize((14, 14), Image.BILINEAR)
                m_bin = (np.asarray(m_im, dtype=np.float32) / 255.0 >= 0.25).astype(np.int32)
            else:
                m_bin = np.zeros((14, 14), dtype=np.int32)
            m_trues.append(m_bin.ravel())
            m_scores.append(dists)

    img_auroc = roc_auc_numpy(np.array(y_trues), np.array(img_scores))
    pix_auroc = roc_auc_numpy(np.concatenate(m_trues), np.concatenate(m_scores))
    return {
        "category": cat_name,
        "bank_images": len(bank_files),
        "bank_protos": int(len(bank)),
        "bank_ram_kb": round(bank.nbytes / 1024.0, 2),
        "test_total": len(y_trues),
        "image_auroc": round(img_auroc, 4),
        "pixel_auroc": round(pix_auroc, 4),
    }


def run_patchcore_export(mvtec_root: Path, out_dir: Path, device: torch.device, seed: int = 42):
    print("\n================ [Task 3] PatchCore-Lite 免训练端侧特征器 ================", flush=True)
    extractor = PatchCoreLiteExtractor(pretrained=True, out_dim=32, seed=seed).to(device)
    param_cnt = sum(p.numel() for p in extractor.parameters())
    export_static_onnx(extractor, out_dir / "patchcore_feat.onnx", ["features"])
    extractor = extractor.to(device)

    cats = [c for c in ("metal_nut", "bottle", "screw") if (mvtec_root / c / "test").exists()]
    results = {}
    for c in cats:
        r = eval_patchcore_category(extractor, mvtec_root / c, c, device, seed=seed)
        results[c] = r
        print(
            f"[PatchCore FP32] {c:10s} | Image-AUROC={r['image_auroc']:.4f} | "
            f"Pixel-AUROC={r['pixel_auroc']:.4f} | 原型库={r['bank_ram_kb']} KB",
            flush=True,
        )
    return {"arch": "PatchCoreLiteExtractor", "param_count": param_cnt, "out_dim": 32, "fp32_eval": results}


# ==============================================================================
# 4. 本地导出匹配 calib_npy / val_npy + GT 28x28 掩码（供 WSL2 Simulator 实测）
# ==============================================================================
def img_to_nchw_u8(path: Path, img_size: int = 224) -> np.ndarray:
    with Image.open(path) as raw:
        im = raw.convert("RGB").resize((img_size, img_size), Image.BILINEAR)
    return np.asarray(im, dtype=np.uint8).transpose(2, 0, 1)[None]


def mask_to_u8_map(mask_path: Path | None, size: int = 28) -> np.ndarray:
    if mask_path is None or not mask_path.exists():
        return np.zeros((size, size), dtype=np.uint8)
    with Image.open(mask_path) as raw:
        im = raw.convert("L").resize((size, size), Image.BILINEAR)
    return (np.asarray(im, dtype=np.float32) / 255.0 >= 0.25).astype(np.uint8)


def save_calib_and_val(items_tr, items_va, calib_dir: Path, val_dir: Path, manifest_path: Path,
                       aux_mode: str = "subtype", seed: int = 42):
    calib_dir.mkdir(parents=True, exist_ok=True)
    val_dir.mkdir(parents=True, exist_ok=True)
    for d in (calib_dir, val_dir):
        for old in d.glob("*.npy"):
            old.unlink()

    rng = random.Random(seed)
    tr_copy = list(items_tr)
    rng.shuffle(tr_copy)
    # 分层挑选 32 张仅来自训练集的校准样本
    by_grp = defaultdict(list)
    for it in tr_copy:
        k = it["category"] if aux_mode == "category" else it["aux_name"]
        by_grp[k].append(it)
    picked = []
    per_k = max(2, 32 // max(1, len(by_grp)))
    for k in sorted(by_grp.keys()):
        picked.extend(by_grp[k][:per_k])
    if len(picked) < 32:
        used = {it["path"] for it in picked}
        picked.extend([it for it in tr_copy if it["path"] not in used][: 32 - len(picked)])
    picked = picked[:32]
    for i, it in enumerate(picked):
        np.save(calib_dir / f"calib_{i:02d}.npy", img_to_nchw_u8(it["path"]))

    manifest = []
    for i, it in enumerate(items_va):
        fn = f"val_{i:03d}_{it['category']}_{it['aux_name']}.npy"
        np.save(val_dir / fn, img_to_nchw_u8(it["path"]))
        m_fn = f"mask_{i:03d}.npy"
        np.save(val_dir / m_fn, mask_to_u8_map(it.get("mask_path"), 28))
        aux_key = it["category"] if aux_mode == "category" else it["aux_name"]
        aux_map = CAT_TO_ID if aux_mode == "category" else SUBTYPE_TO_ID
        manifest.append({
            "file": fn,
            "mask_file": m_fn,
            "src": str(it["path"]),
            "label": int(it["label"]),
            "aux_id": int(aux_map.get(aux_key, 0)),
            "subtype": aux_key,
            "category": it["category"],
        })
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return len(picked), len(manifest)


def prep_local_npy(mvtec_root: Path, out_dir: Path, seed: int = 42):
    # 1) TriTask (metal_nut)
    tr_mn, va_mn, _ = load_category_split(mvtec_root / "metal_nut", "metal_nut", val_ratio=0.30, seed=seed)
    c1, v1 = save_calib_and_val(
        tr_mn, va_mn, out_dir / "calib_tritask_npy", out_dir / "val_tritask_npy",
        out_dir / "val_tritask_manifest.json", aux_mode="subtype", seed=seed,
    )
    print(f"TriTask NPY 就绪: calib={c1}, val={v1}")

    # 2) MultiCat (使用本地已下载的可用工业品类校准与验证)
    avail = [c for c in ALL6_CATEGORIES if (mvtec_root / c / "test").exists()]
    tr_mc, va_mc = [], []
    for c in avail:
        tr, va, _ = load_category_split(mvtec_root / c, c, val_ratio=0.30, seed=seed)
        tr_mc.extend(tr)
        va_mc.extend(va)
    c2, v2 = save_calib_and_val(
        tr_mc, va_mc, out_dir / "calib_multicat_npy", out_dir / "val_multicat_npy",
        out_dir / "val_multicat_manifest.json", aux_mode="category", seed=seed,
    )
    print(f"MultiCat NPY 就绪 ({avail}): calib={c2}, val={v2}")

    # 3) PatchCore-Lite (为本地可用类别保存 16 张 train/good 原型张量 + 全量 test 评估张量)
    pc_dir = out_dir / "patchcore_npy"
    pc_dir.mkdir(parents=True, exist_ok=True)
    for old in pc_dir.glob("*.npy"):
        old.unlink()
    pc_manifest = {}
    rng = random.Random(seed)
    for c in avail:
        c_dir = mvtec_root / c
        goods = sorted((c_dir / "train" / "good").glob("*.png"))
        rng.shuffle(goods)
        bank_files = []
        for i, gp in enumerate(goods[:16]):
            fn = f"{c}_bank_{i:02d}.npy"
            np.save(pc_dir / fn, img_to_nchw_u8(gp))
            bank_files.append(fn)
        test_entries = []
        idx = 0
        for sub_dir in sorted(d for d in (c_dir / "test").iterdir() if d.is_dir()):
            sub = sub_dir.name
            lbl = 0 if sub == "good" else 1
            for tp in sorted(sub_dir.glob("*.png")):
                fn = f"{c}_test_{idx:03d}.npy"
                mfn = f"{c}_mask14_{idx:03d}.npy"
                np.save(pc_dir / fn, img_to_nchw_u8(tp))
                np.save(pc_dir / mfn, mask_to_u8_map(resolve_gt_mask_path(c_dir, sub, tp), 14))
                test_entries.append({"file": fn, "mask_file": mfn, "label": lbl, "subtype": sub})
                idx += 1
        pc_manifest[c] = {"bank": bank_files, "tests": test_entries}
    (out_dir / "patchcore_manifest.json").write_text(json.dumps(pc_manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"PatchCore NPY 就绪 ({avail}): 保存至 {pc_dir}")


def main():
    project_root = Path(__file__).resolve().parent.parent
    parser = argparse.ArgumentParser(description="DNK230D 进阶全栈训练与知识蒸馏套件")
    parser.add_argument("--mvtec-root", type=Path, default=project_root / "datasets" / "mvtec_ad")
    parser.add_argument("--out-dir", type=Path, default=Path(__file__).resolve().parent / "out")
    parser.add_argument("--task", type=str, default="all", choices=["tritask", "multicat", "patchcore", "all"])
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--prep-npy-only", action="store_true")
    parser.add_argument("--resume", action="store_true")
    args = parser.parse_args()

    args.out_dir.mkdir(parents=True, exist_ok=True)
    if args.prep_npy_only:
        prep_local_npy(args.mvtec_root, args.out_dir, seed=args.seed)
        return

    random.seed(args.seed)
    np.random.seed(args.seed)
    torch.manual_seed(args.seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(args.seed)

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    print(f"运行设备: {torch.cuda.get_device_name(0) if device.type == 'cuda' else 'CPU'}", flush=True)

    rep_path = args.out_dir / "suite_fp32_report.json"
    summary = json.loads(rep_path.read_text(encoding="utf-8")) if rep_path.exists() else {}
    summary["device"] = torch.cuda.get_device_name(0) if device.type == "cuda" else "CPU"

    tri_pt = args.out_dir / "part_cls_tritask.pt"
    if args.task in ("tritask", "all"):
        if args.resume and tri_pt.exists() and (args.out_dir / "part_cls_tritask.onnx").exists():
            ckpt = torch.load(tri_pt, map_location="cpu", weights_only=False)
            summary["tritask"] = {
                "arch": ckpt.get("arch", "MobileNetV2TriTask"),
                "dataset": "MVTec AD · metal_nut (含 93 张像素掩码)",
                "param_count": ckpt.get("param_count", 556336),
                "teacher_arch": "ResNet50TriTaskTeacher",
                "teacher_metrics": ckpt.get("teacher_metrics"),
                "fp32_metrics": ckpt.get("fp32_metrics"),
            }
            print("[Task 1 复用] 已加载现有 part_cls_tritask.pt 指标", flush=True)
        else:
            summary["tritask"] = run_tritask_distill(args.mvtec_root, args.out_dir, device, seed=args.seed)
        rep_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

    if args.task in ("multicat", "all"):
        mc_pt = args.out_dir / "part_multicat.pt"
        if args.resume and mc_pt.exists() and (args.out_dir / "part_multicat.onnx").exists() and "multicat" in summary:
            print("[Task 2 复用] 已有 MultiCat 结果", flush=True)
        else:
            summary["multicat"] = run_multicat_training(args.mvtec_root, args.out_dir, device, seed=args.seed)
        rep_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

    if args.task in ("patchcore", "all"):
        summary["patchcore"] = run_patchcore_export(args.mvtec_root, args.out_dir, device, seed=args.seed)
        rep_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"\n全栈 FP32 训练与蒸馏报告已保存: {rep_path}", flush=True)


if __name__ == "__main__":
    main()
