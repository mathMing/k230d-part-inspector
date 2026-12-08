#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Google Colab GPU 训练执行器（通过 `colab exec -s k230d-mvtec-gpu -f k230d_ai/colab_train_runner.py` 运行）。
流程: 检查 GPU 与依赖 -> 下载 MVTec AD metal_nut -> GPU 微调 MobileNetV2MultiScale (1x3x224x224)
      -> 导出静态 ONNX -> 用 onnxruntime 对留出验证集做最终校对。
"""

import json
from pathlib import Path
import subprocess
import sys


def run_cmd(cmd: list[str], check: bool = True):
    print(f"\n$ {' '.join(cmd)}", flush=True)
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        bufsize=1,
    )
    assert proc.stdout is not None
    for line in proc.stdout:
        print(line, end="", flush=True)
    rc = proc.wait()
    if check and rc != 0:
        raise subprocess.CalledProcessError(rc, cmd)
    return rc


def main():
    run_cmd(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader"], check=False)

    need_pkgs = []
    for mod, pkg in [("onnx", "onnx"), ("onnxscript", "onnxscript"), ("onnxruntime", "onnxruntime")]:
        try:
            __import__(mod)
        except ImportError:
            need_pkgs.append(pkg)
    if need_pkgs:
        run_cmd([sys.executable, "-m", "pip", "install", "-q", *need_pkgs])

    run_cmd([
        sys.executable,
        "/content/download_mvtec.py",
        "--out-dir", "/content/datasets/mvtec_ad/metal_nut",
        "--sample-dir", "/content/tmp_samples",
        "--workers", "16",
    ])

    run_cmd([
        sys.executable,
        "-u",
        "/content/train_part_cls.py",
        "--mvtec-dir", "/content/datasets/mvtec_ad/metal_nut",
        "--out-dir", "/content/out",
        "--ckpt", "/content/out/part_cls.pt",
        "--arch", "MobileNetV2MultiScale",
        "--img-size", "224",
        "--channels", "3",
        "--epochs", "60",
        "--batch-size", "32",
    ])

    import numpy as np
    import onnxruntime as ort

    onnx_path = Path("/content/out/part_cls.onnx")
    manifest_path = Path("/content/out/val_manifest.json")
    val_dir = Path("/content/out/val_npy")
    sess = ort.InferenceSession(str(onnx_path), providers=["CPUExecutionProvider"])
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    correct = 0
    for item in manifest:
        x = np.load(val_dir / item["file"]).astype(np.float32) / 255.0
        out = sess.run(None, {"input": x})[0]
        assert list(out.shape) == [1, 2], f"意外 ONNX 输出维度: {out.shape}"
        pred = int(np.argmax(out[0]))
        if pred == int(item["label"]):
            correct += 1
    acc = correct / max(1, len(manifest)) * 100.0
    print(f"\n[ONNXRuntime 核验] {onnx_path} ({onnx_path.stat().st_size / 1024.0:.1f} KB) | 留出集准确率: {correct}/{len(manifest)} ({acc:.1f}%)")


if __name__ == "__main__":
    main()
