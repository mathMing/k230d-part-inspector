#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
DNK230D (K230D BOX) 轻量零件缺陷分类训练与 ONNX 导出脚本 (适配 MVTec AD)
--------------------------------------------------------------------------
默认架构: MobileNetV2MultiScale (1 x 3 x 224 x 224 RGB -> 2 类 logits [OK, NG])
融合早期高分辨率边缘分支 (features[:7], 28x28) 与深层语义分支 (features[7:14], 14x14)，
配合训练期 5 类辅助监督头与合成划痕/色斑增广，在保留 K230 KPU 原生算子 (< 800 KB INT8)
的前提下精准检出细微金属划痕 (scratch) 与局部色斑 (color)。
"""

import argparse
from collections import defaultdict
import csv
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
from torchvision.models import MobileNet_V2_Weights, mobilenet_v2

SUBTYPE_TO_ID = {"good": 0, "bent": 1, "color": 2, "flip": 3, "scratch": 4}


class DepthwiseSepBlock(nn.Module):
    """K230 KPU 原生友好的 Depthwise-Separable 卷积块。"""

    def __init__(self, in_ch: int, out_ch: int, stride: int = 1):
        super().__init__()
        self.dw = nn.Conv2d(in_ch, in_ch, kernel_size=3, stride=stride, padding=1, groups=in_ch, bias=False)
        self.bn1 = nn.BatchNorm2d(in_ch)
        self.pw = nn.Conv2d(in_ch, out_ch, kernel_size=1, stride=1, padding=0, bias=False)
        self.bn2 = nn.BatchNorm2d(out_ch)
        self.act = nn.ReLU6(inplace=True)

    def forward(self, x):
        x = self.act(self.bn1(self.dw(x)))
        x = self.act(self.bn2(self.pw(x)))
        return x


class TinyPartNet(nn.Module):
    """兼容旧版超轻量从头训练网络。"""

    def __init__(self, num_classes: int = 2, img_size: int = 128, in_ch: int = 1):
        super().__init__()
        if img_size % 32 != 0:
            raise ValueError(f"img_size 必须为 32 的倍数，当前为 {img_size}")
        self.img_size = img_size
        self.in_ch = in_ch
        self.pool_k = img_size // 32

        self.stem = nn.Sequential(
            nn.Conv2d(in_ch, 24, kernel_size=3, stride=2, padding=1, bias=False),
            nn.BatchNorm2d(24),
            nn.ReLU6(inplace=True),
        )
        self.features = nn.Sequential(
            DepthwiseSepBlock(24, 32, stride=1),
            DepthwiseSepBlock(32, 48, stride=2),
            DepthwiseSepBlock(48, 48, stride=1),
            DepthwiseSepBlock(48, 96, stride=2),
            DepthwiseSepBlock(96, 96, stride=1),
            DepthwiseSepBlock(96, 128, stride=2),
            DepthwiseSepBlock(128, 128, stride=1),
            DepthwiseSepBlock(128, 160, stride=2),
        )
        self.dropout = nn.Dropout(p=0.2)
        self.head = nn.Linear(320, num_classes)

    def forward(self, x):
        x = self.stem(x)
        x = self.features(x)
        avg_p = F.avg_pool2d(x, kernel_size=self.pool_k, stride=self.pool_k)
        max_p = F.max_pool2d(x, kernel_size=self.pool_k, stride=self.pool_k)
        feat = torch.cat([avg_p, max_p], dim=1).flatten(1)
        return self.head(self.dropout(feat))


class MobileNetV2Trunc14(nn.Module):
    """兼容单尺度截断预训练网络 (features[:14])。"""

    def __init__(self, num_classes: int = 2, img_size: int = 128, in_ch: int = 1, pretrained: bool = True):
        super().__init__()
        if img_size % 16 != 0:
            raise ValueError(f"img_size 必须为 16 的倍数，当前为 {img_size}")
        self.img_size = img_size
        self.in_ch = in_ch
        self.pool_k = img_size // 16

        weights = MobileNet_V2_Weights.IMAGENET1K_V1 if pretrained else None
        backbone = mobilenet_v2(weights=weights)
        if in_ch == 1:
            old_conv = backbone.features[0][0]
            new_conv = nn.Conv2d(1, 32, kernel_size=3, stride=2, padding=1, bias=False)
            if pretrained:
                with torch.no_grad():
                    new_conv.weight.copy_(old_conv.weight.sum(dim=1, keepdim=True))
            backbone.features[0][0] = new_conv

        self.features = backbone.features[:14]
        self.dropout = nn.Dropout(p=0.25)
        self.head = nn.Linear(192, num_classes)

    def forward(self, x):
        x = (x - 0.449) / 0.226
        x = self.features(x)
        avg_p = F.avg_pool2d(x, kernel_size=self.pool_k, stride=self.pool_k)
        max_p = F.max_pool2d(x, kernel_size=self.pool_k, stride=self.pool_k)
        feat = torch.cat([avg_p, max_p], dim=1).flatten(1)
        return self.head(self.dropout(feat))


class MobileNetV2MultiScale(nn.Module):
    """
    面向 DNK230D 的多尺度预训练轻量化工业质检网络（参数量 ~544K，INT8 体积 < 800 KB）。
    - 分支 1: features[:7]  -> (N, 32, H/8,  W/8)   (224 -> 28x28，分解池化 4x4->7x7) 捕捉 1~2px 细划痕
    - 分支 2: features[7:14] -> (N, 96, H/16, W/16) (224 -> 14x14，分解池化 2x2->7x7) 捕捉轮廓/色斑/翻转
    - 主输出 head: Linear(256, 2) [OK, NG]；训练期辅助头 aux_head: Linear(256, 5)（导出 ONNX 时不包含）
    """

    def __init__(self, num_classes: int = 2, img_size: int = 224, in_ch: int = 3, pretrained: bool = True):
        super().__init__()
        if img_size % 16 != 0:
            raise ValueError(f"img_size 必须为 16 的倍数，当前为 {img_size}")
        self.img_size = img_size
        self.in_ch = in_ch

        early_hw = img_size // 8
        late_hw = img_size // 16
        self.e_k1, self.e_k2 = (4, early_hw // 4) if early_hw % 4 == 0 else (2, early_hw // 2)
        self.l_k1, self.l_k2 = (2, late_hw // 2) if late_hw % 2 == 0 else (1, late_hw)

        if in_ch == 3:
            mean = torch.tensor([0.485, 0.456, 0.406], dtype=torch.float32).view(1, 3, 1, 1)
            std = torch.tensor([0.229, 0.224, 0.225], dtype=torch.float32).view(1, 3, 1, 1)
        else:
            mean = torch.tensor([0.449], dtype=torch.float32).view(1, 1, 1, 1)
            std = torch.tensor([0.226], dtype=torch.float32).view(1, 1, 1, 1)
        self.register_buffer("mean", mean)
        self.register_buffer("std", std)

        weights = MobileNet_V2_Weights.IMAGENET1K_V1 if pretrained else None
        backbone = mobilenet_v2(weights=weights)
        if in_ch == 1:
            old_conv = backbone.features[0][0]
            new_conv = nn.Conv2d(1, 32, kernel_size=3, stride=2, padding=1, bias=False)
            if pretrained:
                with torch.no_grad():
                    new_conv.weight.copy_(old_conv.weight.sum(dim=1, keepdim=True))
            backbone.features[0][0] = new_conv

        self.early = backbone.features[:7]
        self.late = backbone.features[7:14]
        self.dropout = nn.Dropout(p=0.30)
        self.head = nn.Linear(256, num_classes)
        self.aux_head = nn.Linear(256, 5)

    def _extract_feat(self, x):
        x = (x - self.mean) / self.std
        f7 = self.early(x)
        f14 = self.late(f7)
        e_avg = F.avg_pool2d(F.avg_pool2d(f7, kernel_size=self.e_k1, stride=self.e_k1), kernel_size=self.e_k2, stride=self.e_k2)
        e_max = F.max_pool2d(F.max_pool2d(f7, kernel_size=self.e_k1, stride=self.e_k1), kernel_size=self.e_k2, stride=self.e_k2)
        l_avg = F.avg_pool2d(F.avg_pool2d(f14, kernel_size=self.l_k1, stride=self.l_k1), kernel_size=self.l_k2, stride=self.l_k2)
        l_max = F.max_pool2d(F.max_pool2d(f14, kernel_size=self.l_k1, stride=self.l_k1), kernel_size=self.l_k2, stride=self.l_k2)
        return torch.cat([e_avg, e_max, l_avg, l_max], dim=1).flatten(1)

    def forward(self, x):
        feat = self._extract_feat(x)
        return self.head(self.dropout(feat))

    def forward_with_aux(self, x):
        feat = self.dropout(self._extract_feat(x))
        return self.head(feat), self.aux_head(feat)


def build_model(arch: str, num_classes: int = 2, img_size: int = 224, in_ch: int = 3, pretrained: bool = True) -> nn.Module:
    if arch == "MobileNetV2MultiScale":
        return MobileNetV2MultiScale(num_classes=num_classes, img_size=img_size, in_ch=in_ch, pretrained=pretrained)
    if arch == "MobileNetV2Trunc14":
        return MobileNetV2Trunc14(num_classes=num_classes, img_size=img_size, in_ch=in_ch, pretrained=pretrained)
    if arch == "TinyPartNet":
        return TinyPartNet(num_classes=num_classes, img_size=img_size, in_ch=in_ch)
    raise ValueError(f"未知网络结构: {arch}")


def load_mvtec_split(mvtec_dir: Path, val_ratio: float = 0.30, seed: int = 42):
    """
    无泄漏分层切分 MVTec AD (metal_nut):
    - train/good 全部入训练集 (label=0, subtype='good')
    - test/<subtype> 各自按 (1 - val_ratio) / val_ratio 切分至训练集与留出验证集
    返回的每条记录均为 (Path, label, subtype, synth_kind) 其中 real 样本 synth_kind=None
    """
    rng = random.Random(seed)
    train_items = []
    val_items = []
    stats = {}

    train_good = sorted((mvtec_dir / "train" / "good").glob("*.png"))
    for p in train_good:
        train_items.append((p, 0, "good", None))
    stats["train_good"] = len(train_good)

    test_root = mvtec_dir / "test"
    if not test_root.exists():
        raise FileNotFoundError(f"找不到 MVTec AD test 目录: {test_root}")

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
        sub_val = files[:val_cnt]
        sub_train = files[val_cnt:]
        for p in sub_train:
            train_items.append((p, label, subtype, None))
        for p in sub_val:
            val_items.append((p, label, subtype, None))
        stats[f"test_{subtype}"] = {"total": len(files), "train": len(sub_train), "val": len(sub_val)}

    return train_items, val_items, stats


def load_legacy_samples(dataset_dir: Path, extra_qc_dir: Path | None, val_ratio: float = 0.25, seed: int = 42):
    """兼容仓库原有 dataset_samples/ + qc_data/ 的加载路径。"""
    items = []
    labels_csv = dataset_dir / "labels.csv"
    if labels_csv.exists():
        with labels_csv.open("r", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                fn = (row.get("filename") or row.get("image") or row.get("file") or "").strip()
                lbl_raw = (row.get("label") or row.get("status") or "").strip().upper()
                subtype = (row.get("subtype") or row.get("kind") or ("good" if lbl_raw == "OK" else "defect")).strip()
                if not fn:
                    continue
                img_path = dataset_dir / fn
                if img_path.exists():
                    items.append((img_path, 0 if lbl_raw == "OK" else 1, subtype, None))
    else:
        for p in sorted(dataset_dir.glob("*.png")) + sorted(dataset_dir.glob("*.jpg")):
            stem = p.stem.lower()
            lbl = 0 if ("_ok_" in stem or stem.startswith("ok")) else 1
            items.append((p, lbl, "good" if lbl == 0 else "defect", None))

    if extra_qc_dir and (extra_qc_dir / "qc_log.csv").exists():
        with (extra_qc_dir / "qc_log.csv").open("r", encoding="utf-8") as f:
            for row in csv.DictReader(f):
                img_file = row.get("image_file", "").strip()
                st = row.get("status", "").strip().upper()
                if not img_file or st not in ("OK", "NG"):
                    continue
                p = extra_qc_dir / "images" / img_file
                if p.exists() and p.suffix.lower() in (".jpg", ".jpeg", ".png", ".bmp"):
                    items.append((p, 0 if st == "OK" else 1, "good" if st == "OK" else "qc_ng", None))

    rng = random.Random(seed)
    by_sub = defaultdict(list)
    for it in items:
        by_sub[it[2]].append(it)
    train_items, val_items = [], []
    for _, group in sorted(by_sub.items()):
        rng.shuffle(group)
        val_cnt = max(1, int(round(len(group) * val_ratio))) if len(group) > 1 else 0
        val_items.extend(group[:val_cnt])
        train_items.extend(group[val_cnt:])
    if not val_items:
        val_items = list(train_items)
    return train_items, val_items, {"legacy_total": len(items)}


def build_synthetic_defect_items(train_items: list[tuple], seed: int = 42) -> list[tuple]:
    """基于训练集 good 样本构造虚拟划痕 (48 条) 与虚拟色斑 (24 条) 训练条目。"""
    real_good = [it[0] for it in train_items if it[2] == "good" and it[3] is None]
    if not real_good:
        return []
    rng = random.Random(seed + 101)
    synth = []
    for i in range(48):
        p = real_good[(i * 7) % len(real_good)]
        synth.append((p, 1, "scratch", "synth_scratch"))
    rng.shuffle(real_good)
    for i in range(24):
        p = real_good[(i * 5) % len(real_good)]
        synth.append((p, 1, "color", "synth_color"))
    return synth


def draw_synthetic_defect(img: Image.Image, kind: str) -> Image.Image:
    """在居中螺母表面叠加逼真划痕或彩色/深色斑块（严禁破坏全局外轮廓与手性）。"""
    out = img.copy()
    w, h = out.size
    cx, cy = w * 0.5, h * 0.5
    radius = min(w, h) * 0.5
    is_rgb = out.mode == "RGB"

    if kind == "synth_scratch":
        draw = ImageDraw.Draw(out)
        n_lines = random.randint(1, 4)
        for _ in range(n_lines):
            ang = random.uniform(0.0, 2.0 * math.pi)
            r = random.uniform(0.16 * radius, 0.42 * radius)
            px = cx + r * math.cos(ang)
            py = cy + r * math.sin(ang)
            line_ang = random.uniform(0.0, 2.0 * math.pi)
            half_len = random.uniform(0.05 * w, 0.14 * w)
            x1, y1 = px - half_len * math.cos(line_ang), py - half_len * math.sin(line_ang)
            x2, y2 = px + half_len * math.cos(line_ang), py + half_len * math.sin(line_ang)
            bright = random.random() < 0.65
            v = random.randint(175, 240) if bright else random.randint(25, 65)
            col = (v, min(255, v + random.randint(-8, 12)), min(255, v + random.randint(-8, 12))) if is_rgb else v
            lw = random.randint(1, 3)
            draw.line([(x1, y1), (x2, y2)], fill=col, width=lw)
            if random.random() < 0.5:
                off = random.uniform(2.0, 5.0)
                nx, ny = -math.sin(line_ang) * off, math.cos(line_ang) * off
                draw.line([(x1 + nx, y1 + ny), (x2 + nx, y2 + ny)], fill=col, width=1)
        return out

    if kind == "synth_color":
        overlay = Image.new(out.mode, out.size, (0, 0, 0) if is_rgb else 0)
        mask = Image.new("L", out.size, 0)
        draw_o = ImageDraw.Draw(overlay)
        draw_m = ImageDraw.Draw(mask)
        palette_rgb = [(20, 22, 26), (18, 52, 130), (145, 28, 32), (25, 92, 42), (78, 38, 115)]
        n_blobs = random.randint(1, 2)
        for _ in range(n_blobs):
            ang = random.uniform(0.0, 2.0 * math.pi)
            r = random.uniform(0.18 * radius, 0.44 * radius)
            px = cx + r * math.cos(ang)
            py = cy + r * math.sin(ang)
            rx = random.uniform(0.028 * w, 0.072 * w)
            ry = random.uniform(0.025 * h, 0.068 * h)
            col = random.choice(palette_rgb) if is_rgb else random.randint(18, 58)
            draw_o.ellipse([px - rx, py - ry, px + rx, py + ry], fill=col)
            draw_m.ellipse([px - rx, py - ry, px + rx, py + ry], fill=random.randint(180, 240))
        mask = mask.filter(ImageFilter.GaussianBlur(radius=max(1.0, w * 0.008)))
        return Image.composite(overlay, out, mask)

    return out


def affine_augment(img: Image.Image) -> Image.Image:
    """
    保形仿射增强（支持 RGB / 灰度）：
    360° 随机旋转 + 轻度缩放(0.95~1.05) + 平移(±4%)，严禁镜像翻转或局部擦除。
    """
    w, h = img.size
    cx, cy = w * 0.5, h * 0.5
    angle_rad = math.radians(random.uniform(0.0, 360.0))
    scale = random.uniform(0.95, 1.05)
    tx = random.uniform(-0.04, 0.04) * w
    ty = random.uniform(-0.04, 0.04) * h

    cos_t = math.cos(angle_rad) / scale
    sin_t = math.sin(angle_rad) / scale
    a = cos_t
    b = sin_t
    c = cx - cos_t * (cx + tx) - sin_t * (cy + ty)
    d = -sin_t
    e = cos_t
    f = cy + sin_t * (cx + tx) - cos_t * (cy + ty)

    arr_np = np.asarray(img, dtype=np.uint8)
    if arr_np.ndim == 3:
        border = np.concatenate([arr_np[0, :, :], arr_np[-1, :, :], arr_np[:, 0, :], arr_np[:, -1, :]], axis=0)
        bg = tuple(int(v) for v in np.median(border, axis=0))
    else:
        bg = int(np.median(np.concatenate([arr_np[0, :], arr_np[-1, :], arr_np[:, 0], arr_np[:, -1]])))
    return img.transform((w, h), Image.AFFINE, (a, b, c, d, e, f), resample=Image.BILINEAR, fillcolor=bg)


class PartDataset(Dataset):
    """零件缺陷数据集（支持 RGB 3 通道 / 灰度 1 通道，启动时预解码至内存）。"""

    def __init__(self, items, img_size: int = 224, in_ch: int = 3, augment: bool = True):
        self.img_size = img_size
        self.in_ch = in_ch
        self.augment = augment
        mode = "RGB" if in_ch == 3 else "L"
        cache_size = max(img_size, int(round(img_size * 1.25))) if augment else img_size
        disk_cache: dict[Path, Image.Image] = {}
        self.samples = []
        for path, label, subtype, synth_kind in items:
            im = disk_cache.get(path)
            if im is None:
                with Image.open(path) as raw:
                    im = raw.convert(mode).resize((cache_size, cache_size), Image.BILINEAR)
                disk_cache[path] = im
            self.samples.append((im, int(label), subtype, SUBTYPE_TO_ID.get(subtype, 1), synth_kind))

    def __len__(self):
        return len(self.samples)

    def __getitem__(self, idx: int):
        img, label, subtype, sub_id, synth_kind = self.samples[idx]
        if synth_kind is not None:
            img = draw_synthetic_defect(img, synth_kind)
        if self.augment:
            img = affine_augment(img)
        if img.size != (self.img_size, self.img_size):
            img = img.resize((self.img_size, self.img_size), Image.BILINEAR)
        arr = np.asarray(img, dtype=np.float32) / 255.0
        if arr.ndim == 2:
            arr = arr[None, :, :]
        else:
            arr = arr.transpose(2, 0, 1)
        if self.augment:
            contrast = random.uniform(0.88, 1.12)
            bright = random.uniform(-0.06, 0.06)
            noise = np.random.normal(0.0, 0.008, size=arr.shape).astype(np.float32)
            arr = np.clip((arr - 0.5) * contrast + 0.5 + bright + noise, 0.0, 1.0)
        tensor = torch.from_numpy(arr.copy())
        return tensor, torch.tensor(label, dtype=torch.long), torch.tensor(sub_id, dtype=torch.long), subtype


def compute_binary_metrics(labels: list[int], probs_ng: list[float], subtypes: list[str], thresh: float = 0.50) -> dict:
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


def evaluate_model(model: nn.Module, loader: DataLoader, device: torch.device) -> tuple[float, dict]:
    model.eval()
    total_loss = 0.0
    all_labels, all_probs, all_subs = [], [], []
    with torch.no_grad():
        for x, y, _, subs in loader:
            x = x.to(device)
            y_dev = y.to(device)
            logits = model(x)
            loss = F.cross_entropy(logits, y_dev)
            total_loss += float(loss.item()) * x.size(0)
            probs = torch.softmax(logits, dim=1)[:, 1].cpu().tolist()
            all_labels.extend(y.tolist())
            all_probs.extend(probs)
            all_subs.extend(list(subs))
    val_loss = total_loss / max(1, len(all_labels))
    metrics = compute_binary_metrics(all_labels, all_probs, all_subs, thresh=0.50)
    return val_loss, metrics


def build_balanced_sampler(train_items: list[tuple], seed: int = 42) -> WeightedRandomSampler:
    """
    类别与合成比例均衡采样:
    - good 占 50%
    - 4 类缺陷各占 12.5%，其中含合成样本的子类内部按 65% 真实 + 35% 合成加权。
    """
    counts = defaultdict(int)
    for _, _, sub, synth_kind in train_items:
        counts[(sub, synth_kind is not None)] += 1

    defect_subs = sorted({sub for _, _, sub, _ in train_items if sub != "good"})
    defect_share = (0.50 / len(defect_subs)) if defect_subs else 0.0

    weights = []
    for _, _, sub, synth_kind in train_items:
        is_syn = synth_kind is not None
        if sub == "good":
            weights.append(0.50 / counts[("good", False)])
        else:
            has_real = counts[(sub, False)] > 0
            has_syn = counts[(sub, True)] > 0
            if has_real and has_syn:
                part = 0.35 if is_syn else 0.65
                weights.append((defect_share * part) / counts[(sub, is_syn)])
            else:
                weights.append(defect_share / counts[(sub, is_syn)])

    gen = torch.Generator()
    gen.manual_seed(seed)
    num_samples = max(768, len(train_items) * 2)
    return WeightedRandomSampler(weights, num_samples=num_samples, replacement=True, generator=gen)


def image_to_nchw_uint8(path: Path, img_size: int, in_ch: int) -> np.ndarray:
    mode = "RGB" if in_ch == 3 else "L"
    with Image.open(path) as raw:
        im = raw.convert(mode).resize((img_size, img_size), Image.BILINEAR)
    arr = np.asarray(im, dtype=np.uint8)
    if arr.ndim == 2:
        return arr[None, None, :, :]
    return arr.transpose(2, 0, 1)[None, :, :, :]


def save_npy_sets(train_items, val_items, out_dir: Path, img_size: int, in_ch: int = 3, seed: int = 42):
    """导出严格零泄漏的 calib_npy (仅来自真实训练集) 与 val_npy + val_manifest.json。"""
    real_train = [it for it in train_items if it[3] is None]

    calib_dir = out_dir / "calib_npy"
    calib_dir.mkdir(parents=True, exist_ok=True)
    for old in calib_dir.glob("*.npy"):
        old.unlink()

    rng = random.Random(seed)
    by_sub = defaultdict(list)
    for it in real_train:
        by_sub[it[2]].append(it)
    for grp in by_sub.values():
        rng.shuffle(grp)

    calib_picked = []
    if "good" in by_sub and len(by_sub) >= 2:
        calib_picked.extend(by_sub["good"][:16])
        defect_subs = sorted(s for s in by_sub if s != "good")
        per_def = max(1, 16 // max(1, len(defect_subs)))
        for sub in defect_subs:
            calib_picked.extend(by_sub[sub][:per_def])
    if len(calib_picked) < 32:
        chosen = {it[0] for it in calib_picked}
        rest = [it for it in real_train if it[0] not in chosen]
        rng.shuffle(rest)
        calib_picked.extend(rest[: max(0, 32 - len(calib_picked))])
    calib_picked = calib_picked[:32]

    for i, item in enumerate(calib_picked):
        arr = image_to_nchw_uint8(item[0], img_size, in_ch)
        np.save(calib_dir / f"calib_{i:02d}.npy", arr)

    val_dir = out_dir / "val_npy"
    val_dir.mkdir(parents=True, exist_ok=True)
    for old in val_dir.glob("*.npy"):
        old.unlink()

    manifest = []
    for i, item in enumerate(val_items):
        img_p, label, subtype = item[0], item[1], item[2]
        arr = image_to_nchw_uint8(img_p, img_size, in_ch)
        fn = f"val_{i:03d}_{subtype}.npy"
        np.save(val_dir / fn, arr)
        manifest.append({
            "file": fn,
            "src": str(img_p),
            "label": int(label),
            "subtype": subtype,
        })

    manifest_path = out_dir / "val_manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return len(calib_picked), len(manifest)


def export_onnx_from_checkpoint(ckpt_path: Path, onnx_path: Path) -> bool:
    ckpt = torch.load(ckpt_path, map_location="cpu", weights_only=True)
    img_size = int(ckpt.get("img_size", 224))
    in_ch = int(ckpt.get("in_ch", 3))
    arch = ckpt.get("arch", "MobileNetV2MultiScale")
    model = build_model(arch=arch, num_classes=2, img_size=img_size, in_ch=in_ch, pretrained=False)
    model.load_state_dict(ckpt["state_dict"])
    model.eval()
    dummy = torch.randn(1, in_ch, img_size, img_size)
    try:
        export_kwargs = {
            "input_names": ["input"],
            "output_names": ["logits"],
            "opset_version": 13,
            "do_constant_folding": True,
        }
        if "dynamo" in inspect.signature(torch.onnx.export).parameters:
            export_kwargs["dynamo"] = False
        torch.onnx.export(model, dummy, str(onnx_path), **export_kwargs)
        print(f"已导出 ONNX ({arch}, 1x{in_ch}x{img_size}x{img_size}): {onnx_path} ({onnx_path.stat().st_size / 1024.0:.1f} KB)")
        return True
    except Exception as exc:
        cause = getattr(exc, "__cause__", None)
        if isinstance(exc, ModuleNotFoundError) or isinstance(cause, ModuleNotFoundError) or "onnx" in str(exc).lower():
            print(f"[提示] 当前环境缺少 ONNX 依赖 ({exc})，PyTorch 权重已保存至 {ckpt_path}。")
            return False
        raise


def main():
    project_root = Path(__file__).resolve().parent.parent
    default_mvtec = project_root / "datasets" / "mvtec_ad" / "metal_nut"

    parser = argparse.ArgumentParser(description="训练 K230D 轻量零件缺陷分类模型并导出 ONNX")
    parser.add_argument("--mvtec-dir", type=Path, default=None, help="MVTec AD metal_nut 根目录")
    parser.add_argument("--dataset-dir", type=Path, default=project_root / "dataset_samples")
    parser.add_argument("--extra-qc-dir", type=Path, default=project_root / "web_showcase" / "qc_data")
    parser.add_argument("--out-dir", type=Path, default=Path(__file__).resolve().parent / "out")
    parser.add_argument("--ckpt", type=Path, default=Path(__file__).resolve().parent / "out" / "part_cls.pt")
    parser.add_argument(
        "--arch",
        type=str,
        default="MobileNetV2MultiScale",
        choices=["MobileNetV2MultiScale", "MobileNetV2Trunc14", "TinyPartNet"],
    )
    parser.add_argument("--channels", type=int, default=3, choices=[1, 3])
    parser.add_argument("--val-ratio", type=float, default=0.30)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--epochs", type=int, default=60)
    parser.add_argument("--batch-size", type=int, default=32)
    parser.add_argument("--img-size", type=int, default=224)
    parser.add_argument("--lr", type=float, default=2e-3)
    parser.add_argument("--no-synth", action="store_true", help="关闭合成划痕/色斑增广")
    parser.add_argument("--export-only", action="store_true", help="仅加载已有 part_cls.pt 并导出 ONNX")
    parser.add_argument("--prep-npy-only", action="store_true", help="仅导出与切分同种子的 calib_npy 和 val_npy")
    args = parser.parse_args()

    args.out_dir.mkdir(parents=True, exist_ok=True)
    onnx_path = args.out_dir / "part_cls.onnx"

    if args.export_only:
        if not args.ckpt.exists():
            raise FileNotFoundError(f"找不到权重文件: {args.ckpt}")
        if not export_onnx_from_checkpoint(args.ckpt, onnx_path):
            raise SystemExit(1)
        return

    random.seed(args.seed)
    np.random.seed(args.seed)
    torch.manual_seed(args.seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(args.seed)

    mvtec_dir = args.mvtec_dir if args.mvtec_dir is not None else (default_mvtec if default_mvtec.exists() else None)
    if mvtec_dir is not None and (mvtec_dir / "train" / "good").exists():
        dataset_name = f"MVTec AD · {mvtec_dir.name}"
        train_items, val_items, data_stats = load_mvtec_split(mvtec_dir, val_ratio=args.val_ratio, seed=args.seed)
    else:
        dataset_name = "Local Samples"
        train_items, val_items, data_stats = load_legacy_samples(
            args.dataset_dir, args.extra_qc_dir, val_ratio=args.val_ratio, seed=args.seed
        )

    if args.prep_npy_only:
        calib_cnt, val_cnt = save_npy_sets(
            train_items, val_items, args.out_dir, args.img_size, in_ch=args.channels, seed=args.seed
        )
        print(
            f"已准备 1x{args.channels}x{args.img_size}x{args.img_size} 量化与验证张量: "
            f"calib_npy={calib_cnt}, val_npy={val_cnt}"
        )
        return

    synth_items = [] if args.no_synth else build_synthetic_defect_items(train_items, seed=args.seed)
    full_train_items = train_items + synth_items
    print(
        f"数据集: {dataset_name} | 真实训练池={len(train_items)} | 合成缺陷={len(synth_items)} | 留出验证集={len(val_items)}"
    )

    sampler = build_balanced_sampler(full_train_items, seed=args.seed)
    train_loader = DataLoader(
        PartDataset(full_train_items, args.img_size, in_ch=args.channels, augment=True),
        batch_size=args.batch_size,
        sampler=sampler,
    )
    val_loader = DataLoader(
        PartDataset(val_items, args.img_size, in_ch=args.channels, augment=False),
        batch_size=args.batch_size,
        shuffle=False,
    )

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    device_name = torch.cuda.get_device_name(0) if device.type == "cuda" else "CPU"
    model = build_model(args.arch, num_classes=2, img_size=args.img_size, in_ch=args.channels, pretrained=True).to(device)
    param_count = sum(p.numel() for p in model.parameters())
    print(
        f"设备: {device_name} | 网络: {args.arch} ({param_count:,} params) | "
        f"输入: 1x{args.channels}x{args.img_size}x{args.img_size}"
    )

    if args.arch == "MobileNetV2MultiScale":
        optimizer = torch.optim.AdamW(
            [
                {"params": list(model.early.parameters()) + list(model.late.parameters()), "lr": 3e-4},
                {"params": list(model.head.parameters()) + list(model.aux_head.parameters()), "lr": args.lr},
            ],
            weight_decay=1e-4,
        )
    elif args.arch == "MobileNetV2Trunc14":
        optimizer = torch.optim.AdamW(
            [
                {"params": model.features.parameters(), "lr": 3e-4},
                {"params": model.head.parameters(), "lr": args.lr},
            ],
            weight_decay=1e-4,
        )
    else:
        optimizer = torch.optim.AdamW(model.parameters(), lr=args.lr, weight_decay=2e-4)

    scheduler = torch.optim.lr_scheduler.CosineAnnealingLR(optimizer, T_max=args.epochs, eta_min=1e-5)
    use_amp = device.type == "cuda"
    scaler = torch.amp.GradScaler("cuda", enabled=use_amp)

    best_score = (-1.0, -1.0, -1.0, -1e9)
    best_state = None
    best_metrics = None

    for epoch in range(1, args.epochs + 1):
        model.train()
        total_loss = 0.0
        total_n = 0
        for x, y_bin, y_sub, _ in train_loader:
            x = x.to(device)
            y_bin = y_bin.to(device)
            y_sub = y_sub.to(device)
            optimizer.zero_grad()
            with torch.amp.autocast("cuda", enabled=use_amp):
                if hasattr(model, "forward_with_aux"):
                    logits_bin, logits_sub = model.forward_with_aux(x)
                    loss = F.cross_entropy(logits_bin, y_bin, label_smoothing=0.02) + 0.6 * F.cross_entropy(
                        logits_sub, y_sub, label_smoothing=0.02
                    )
                else:
                    logits_bin = model(x)
                    loss = F.cross_entropy(logits_bin, y_bin, label_smoothing=0.02)
            scaler.scale(loss).backward()
            scaler.step(optimizer)
            scaler.update()
            total_loss += float(loss.item()) * x.size(0)
            total_n += x.size(0)
        scheduler.step()

        val_loss, val_m = evaluate_model(model, val_loader, device)
        score = (val_m["balanced_accuracy"], val_m["min_subtype_acc"], val_m["macro_f1"], -val_loss)
        if score > best_score:
            best_score = score
            best_state = {k: v.detach().cpu().clone() for k, v in model.state_dict().items()}
            best_metrics = val_m

        if epoch % 10 == 0 or epoch == args.epochs:
            good_acc = val_m["per_subtype"].get("good", {}).get("accuracy", 0.0)
            scr_acc = val_m["per_subtype"].get("scratch", {}).get("accuracy", 0.0)
            print(
                f"[Epoch {epoch:02d}/{args.epochs}] loss={total_loss / max(1, total_n):.4f} "
                f"| acc={val_m['accuracy']:.1f}% bal_acc={val_m['balanced_accuracy']:.1f}% "
                f"good={good_acc:.1f}% scratch={scr_acc:.1f}% (TP={val_m['tp']} TN={val_m['tn']} FP={val_m['fp']} FN={val_m['fn']})"
            )

    assert best_state is not None and best_metrics is not None
    torch.save(
        {
            "arch": args.arch,
            "dataset": dataset_name,
            "img_size": args.img_size,
            "in_ch": args.channels,
            "param_count": param_count,
            "state_dict": best_state,
            "fp32_metrics": best_metrics,
        },
        args.ckpt,
    )
    print(
        f"最优权重已保存至 {args.ckpt} | 留出验证集 FP32 准确率: {best_metrics['accuracy']:.1f}% "
        f"| 平衡准确率: {best_metrics['balanced_accuracy']:.1f}% | Macro-F1: {best_metrics['macro_f1']:.1f}%"
    )
    for sub, info in best_metrics["per_subtype"].items():
        print(f"  - {sub:8s}: {info['correct']}/{info['total']} ({info['accuracy']:.1f}%)")

    calib_cnt, val_cnt = save_npy_sets(
        train_items, val_items, args.out_dir, args.img_size, in_ch=args.channels, seed=args.seed
    )
    print(f"已生成 {calib_cnt} 份 PTQ 校准样本 (calib_npy) 与 {val_cnt} 份留出测试样本 (val_npy)")

    report = {
        "dataset": dataset_name,
        "arch": args.arch,
        "input_shape": [1, args.channels, args.img_size, args.img_size],
        "param_count": param_count,
        "device": device_name,
        "epochs": args.epochs,
        "train_pool_size": len(train_items),
        "synth_count": len(synth_items),
        "val_size": len(val_items),
        "data_stats": data_stats,
        "fp32_metrics": best_metrics,
    }
    report_path = args.out_dir / "eval_report.json"
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"训练报告已写入: {report_path}")

    export_onnx_from_checkpoint(args.ckpt, onnx_path)


if __name__ == "__main__":
    main()
