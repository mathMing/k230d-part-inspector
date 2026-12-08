#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
DNK230D v4.0 真机相机样本增量微调流水线
------------------------------------------------------------------
从图库复核导出的 datasets/custom_board/{good,ng}/ 真实产线画面出发：
  1. 加载 16 域预训练通用基座 k230d_ai/out/industrial_backbone.pt
  2. 冻结浅层 early，联合微调高层 late + 分类/异常热图头 MobileNetV2TriTask(num_aux=2)
  3. 导出静态 ONNX (part_cls_custom.onnx) 与 uint8 校准集 (calib_custom_npy/)
  4. 可选 --compile-kmodel 自动通过 WSL2 nncase 2.9.0 编译为 part_cls_custom.kmodel
"""

import argparse
import json
from pathlib import Path
import random
import shutil
import subprocess
import sys

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

import numpy as np
from PIL import Image
import torch
import torch.nn.functional as F
from torch.utils.data import DataLoader, Dataset

from train_advanced_suite import (
    MobileNetV2TriTask,
    draw_synth_with_mask,
    evaluate_tritask,
    export_static_onnx,
    gpu_batch_augment,
    mask_bce_dice_loss,
)

IMG_EXTS = {".png", ".jpg", ".jpeg", ".bmp"}


class CustomBoardDataset(Dataset):
    """真机采集样本数据集（含轻量 GC2093 色温/噪声扰动与伪异常合成支持）"""

    def __init__(self, items: list[dict], img_size: int = 224, augment: bool = False):
        self.items = items
        self.img_size = img_size
        self.augment = augment

    def __len__(self) -> int:
        return len(self.items)

    def __getitem__(self, idx: int):
        it = self.items[idx]
        with Image.open(it["path"]) as raw:
            im = raw.convert("RGB").resize((self.img_size, self.img_size), Image.BILINEAR)
        m_im = Image.new("L", (self.img_size, self.img_size), 0)
        if it.get("synth_kind"):
            im, m_im = draw_synth_with_mask(im, it["synth_kind"])
        elif it["label"] == 1:
            # 真机 NG 无像素标注时，给中心有效区域弱先验热图以引导空间定位头收敛
            m_arr = np.zeros((self.img_size, self.img_size), dtype=np.uint8)
            pad = self.img_size // 6
            m_arr[pad:-pad, pad:-pad] = 180
            m_im = Image.fromarray(m_arr, mode="L")

        arr = np.asarray(im, dtype=np.float32) / 255.0
        if self.augment:
            gain = np.array([
                random.uniform(0.92, 1.08),
                random.uniform(0.95, 1.05),
                random.uniform(0.90, 1.10),
            ], dtype=np.float32)
            arr = np.clip(arr * gain + random.uniform(-0.03, 0.03), 0.0, 1.0)
        x = torch.from_numpy(arr.transpose(2, 0, 1))
        mask_target = m_im if self.augment else m_im.resize((28, 28), Image.NEAREST)
        m_t = torch.from_numpy((np.asarray(mask_target, dtype=np.float32) / 255.0)[None, ...])
        y = int(it["label"])
        return x, y, y, m_t, it["aux_name"]


def collect_custom_items(data_dir: Path, seed: int = 42):
    good_dir = data_dir / "good"
    ng_dir = data_dir / "ng"
    goods = sorted([p for p in good_dir.glob("*") if p.is_file() and p.suffix.lower() in IMG_EXTS]) if good_dir.exists() else []
    ngs = sorted([p for p in ng_dir.glob("*") if p.is_file() and p.suffix.lower() in IMG_EXTS]) if ng_dir.exists() else []
    if not goods and not ngs:
        raise FileNotFoundError(f"真机微调目录为空，请先在画廊复核并导出样本至: {data_dir}")

    items_good = [{"path": p, "label": 0, "aux_name": "good", "synth_kind": None} for p in goods]
    items_ng = [{"path": p, "label": 1, "aux_name": "ng", "synth_kind": None} for p in ngs]

    rng = random.Random(seed)
    rng.shuffle(items_good)
    rng.shuffle(items_ng)

    # 样本较多 (>=6/类) 时按 70/30 留出真实测试集；极小样本 (<6/类) 时留出至多 2 张或全量评估
    def split_list(lst):
        if len(lst) >= 6:
            nv = max(1, int(round(len(lst) * 0.30)))
            return lst[nv:], lst[:nv]
        if len(lst) >= 3:
            return lst[1:], lst[:1]
        return lst, lst

    tr_g, va_g = split_list(items_good)
    tr_n, va_n = split_list(items_ng)
    tr_real = tr_g + tr_n
    va_all = va_g + va_n

    # 若真实 NG 稀少，基于训练集良品自动生成 GC2093 贴合伪缺陷增强泛化边界
    synth_items = []
    if tr_g and len(tr_n) < max(6, len(tr_g)):
        need = max(6, len(tr_g)) - len(tr_n)
        kinds = ["synth_scratch", "synth_color", "synth_perlin"]
        for i in range(need):
            base = tr_g[i % len(tr_g)]
            synth_items.append({
                "path": base["path"],
                "label": 1,
                "aux_name": "ng",
                "synth_kind": kinds[i % len(kinds)],
            })
    return tr_real, synth_items, va_all, {"good": len(goods), "ng": len(ngs)}


def build_calib_npy(items: list[dict], calib_dir: Path, max_samples: int = 32, img_size: int = 224):
    if calib_dir.exists():
        shutil.rmtree(calib_dir)
    calib_dir.mkdir(parents=True, exist_ok=True)
    picked = items[:max_samples]
    for idx, it in enumerate(picked):
        with Image.open(it["path"]) as raw:
            im = raw.convert("RGB").resize((img_size, img_size), Image.BILINEAR)
        arr = np.asarray(im, dtype=np.uint8).transpose(2, 0, 1)[None]
        np.save(calib_dir / f"calib_{idx:03d}.npy", arr)
    return len(picked)


def compile_via_wsl(compile_script: Path):
    win_script = str(compile_script.resolve())
    wsl_script = subprocess.check_output(["wsl", "wslpath", "-u", win_script], text=True).strip()
    cmd = (
        "export PATH=$HOME/.local/bin:$PATH; "
        "uv run --python 3.10 "
        "--with nncase==2.9.0 --with nncase-kpu==2.9.0 "
        "--with onnxruntime --with numpy==1.26.4 --with pillow "
        f"python3 '{wsl_script}' --custom-only"
    )
    print(f"[WSL2 nncase 2.9.0] 开始编译 part_cls_custom.kmodel ...", flush=True)
    subprocess.run(["wsl", "-e", "bash", "-lc", cmd], check=True)


def main():
    project_root = Path(__file__).resolve().parent.parent
    parser = argparse.ArgumentParser(description="DNK230D v4.0 真机图库样本微调 CLI")
    parser.add_argument("--data-dir", type=Path, default=project_root / "datasets" / "custom_board")
    parser.add_argument("--out-dir", type=Path, default=_HERE / "out")
    parser.add_argument("--backbone", type=Path, default=_HERE / "out" / "industrial_backbone.pt")
    parser.add_argument("--epochs", type=int, default=20)
    parser.add_argument("--batch-size", type=int, default=8)
    parser.add_argument("--lr", type=float, default=6e-4)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--compile-kmodel", action="store_true", help="自动调用 WSL2 nncase 2.9.0 编译 .kmodel")
    args = parser.parse_args()

    random.seed(args.seed)
    np.random.seed(args.seed)
    torch.manual_seed(args.seed)

    tr_real, synth_items, va_all, counts = collect_custom_items(args.data_dir, seed=args.seed)
    full_tr = tr_real + synth_items
    print(
        f"[真机微调数据集] good={counts['good']} ng={counts['ng']} | "
        f"train_real={len(tr_real)} synth={len(synth_items)} val={len(va_all)}",
        flush=True,
    )

    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    model = MobileNetV2TriTask(num_aux=2, img_size=224, pretrained=not args.backbone.exists()).to(device)
    backbone_used = "ImageNet_fallback"
    if args.backbone.exists():
        bb = torch.load(args.backbone, map_location="cpu", weights_only=False)
        model.early.load_state_dict(bb["early"])
        model.late.load_state_dict(bb["late"])
        model.up_proj.load_state_dict(bb["up_proj"])
        model.seg_head.load_state_dict(bb["seg_head"])
        backbone_used = str(args.backbone.name)
        print(f"[工业基座初始化] 已加载 16 域预训练权重: {args.backbone}", flush=True)

    # 冻结底层 early，放开 late + up_proj + 分类/热图头适配当前相机与打光工况
    for p in model.early.parameters():
        p.requires_grad_(False)

    tr_loader = DataLoader(
        CustomBoardDataset(full_tr, img_size=224, augment=True),
        batch_size=min(args.batch_size, max(1, len(full_tr))),
        shuffle=True,
    )
    va_loader = DataLoader(
        CustomBoardDataset(va_all, img_size=224, augment=False),
        batch_size=min(16, max(1, len(va_all))),
        shuffle=False,
    )

    trainable = [p for p in model.parameters() if p.requires_grad]
    opt = torch.optim.AdamW(trainable, lr=args.lr, weight_decay=2e-4)
    sched = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=max(1, args.epochs), eta_min=1e-5)

    best_score = (-1.0, -1.0)
    best_state = {k: v.detach().cpu().clone() for k, v in model.state_dict().items()}
    best_metrics = None

    for ep in range(1, args.epochs + 1):
        model.train()
        tot_loss = 0.0
        n_seen = 0
        for x, y, ay, m_224, _ in tr_loader:
            x, y, ay, m_224 = x.to(device), y.to(device), ay.to(device), m_224.to(device)
            x, m_gt = gpu_batch_augment(x, m_224)
            lb, la, am = model(x)
            loss = (
                F.cross_entropy(lb, y, label_smoothing=0.03)
                + 0.40 * F.cross_entropy(la, ay, label_smoothing=0.03)
                + 0.50 * mask_bce_dice_loss(am, m_gt)
            )
            opt.zero_grad()
            loss.backward()
            opt.step()
            bs = x.size(0)
            tot_loss += float(loss.item()) * bs
            n_seen += bs
        sched.step()
        m = evaluate_tritask(model, va_loader, device)
        sc = (m["balanced_accuracy"], m["accuracy"])
        if sc >= best_score:
            best_score = sc
            best_state = {k: v.detach().cpu().clone() for k, v in model.state_dict().items()}
            best_metrics = m
        if ep % 5 == 0 or ep == args.epochs:
            print(
                f"[CustomFT {ep:02d}/{args.epochs}] loss={tot_loss/max(1,n_seen):.4f} "
                f"acc={m['accuracy']:.1f}% bal={m['balanced_accuracy']:.1f}%",
                flush=True,
            )

    model.load_state_dict(best_state)
    args.out_dir.mkdir(parents=True, exist_ok=True)
    onnx_path = args.out_dir / "part_cls_custom.onnx"
    export_static_onnx(model, onnx_path, ["logits", "aux_logits", "anomaly_map"], img_size=224)
    calib_cnt = build_calib_npy(tr_real, args.out_dir / "calib_custom_npy", max_samples=32, img_size=224)

    rep = {
        "arch": "MobileNetV2CustomFT",
        "backbone": backbone_used,
        "counts": counts,
        "train_real": len(tr_real),
        "synth": len(synth_items),
        "val": len(va_all),
        "calib_samples": calib_cnt,
        "onnx_file": onnx_path.name,
        "fp32_metrics": best_metrics,
    }
    rep_path = args.out_dir / "custom_finetune_report.json"
    rep_path.write_text(json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[真机微调完成] ONNX={onnx_path} | 校准={calib_cnt} | 报告={rep_path}", flush=True)

    if args.compile_kmodel:
        compile_via_wsl(_HERE / "compile_v4_kmodels.py")


if __name__ == "__main__":
    main()
