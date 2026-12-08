#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Google Colab L4 GPU v4.0 全 16 域训练与打包执行器:
  1. 下载 MVTec 全 15 类 + KolektorSDD2 (共计 16 域约 8,689 张图像 + 1,614 张像素掩码)
  2. 执行 16 域统一预训练 (MobileNetV2Uni16 + industrial_backbone.pt)、
     Metric-Learning PatchCore v4 强化与对齐消融、以及 eval_pack_v4.zip 打包
  3. 使用 onnxruntime 校验 part_uni16.onnx 与 patchcore_feat.onnx 输入输出张量形状
"""

from pathlib import Path
import subprocess
import sys


def run_cmd(cmd: list[str], check: bool = True):
    print(f"\n$ {' '.join(cmd)}", flush=True)
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
    assert proc.stdout is not None
    for line in proc.stdout:
        print(line, end="", flush=True)
    rc = proc.wait()
    if check and rc != 0:
        raise subprocess.CalledProcessError(rc, cmd)
    return rc


def main():
    run_cmd(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader"], check=False)

    need = []
    for mod, pkg in [("onnx", "onnx"), ("onnxscript", "onnxscript"), ("onnxruntime", "onnxruntime")]:
        try:
            __import__(mod)
        except ImportError:
            need.append(pkg)
    if need:
        run_cmd([sys.executable, "-m", "pip", "install", "-q", *need])

    run_cmd([
        sys.executable, "-u", "/content/download_mvtec.py",
        "--categories", "all16",
        "--root-dir", "/content/datasets/mvtec_ad",
        "--sample-dir", "/content/tmp_samples",
        "--workers", "4",
    ])

    run_cmd([
        sys.executable, "-u", "/content/train_v4_industrial.py",
        "--data-root", "/content/datasets/mvtec_ad",
        "--out-dir", "/content/out",
        "--resume",
    ])

    import numpy as np
    import onnxruntime as ort

    dummy = np.zeros((1, 3, 224, 224), dtype=np.float32)
    for fn in ("part_uni16.onnx", "patchcore_feat.onnx"):
        p = Path("/content/out") / fn
        sess = ort.InferenceSession(str(p), providers=["CPUExecutionProvider"])
        outs = sess.run(None, {"input": dummy})
        print(f"[ONNXRuntime OK] {fn} ({p.stat().st_size/1024.0:.1f} KB) -> {[list(o.shape) for o in outs]}", flush=True)


if __name__ == "__main__":
    main()
