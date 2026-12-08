#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Google Colab T4 GPU 全栈训练执行器（通过 `colab exec -s k230d-goal-gpu -f k230d_ai/colab_goal_runner.py` 运行）。
步骤:
  1. 下载 MVTec AD all6 品类 (metal_nut, bottle, cable, capsule, pill, screw) + 像素级掩码
  2. 执行 ResNet50 蒸馏 -> MobileNetV2TriTask、6 品类 MultiCatDefectNet 与 PatchCoreLiteExtractor 导出
  3. 用 onnxruntime 校验 3 个导出 ONNX 模型的基础维度与推理可用性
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
        "--categories", "all6",
        "--root-dir", "/content/datasets/mvtec_ad",
        "--sample-dir", "/content/tmp_samples",
        "--workers", "16",
    ])

    run_cmd([
        sys.executable, "-u", "/content/train_advanced_suite.py",
        "--mvtec-root", "/content/datasets/mvtec_ad",
        "--out-dir", "/content/out",
        "--task", "all",
        "--resume",
    ])

    import numpy as np
    import onnxruntime as ort

    dummy = np.zeros((1, 3, 224, 224), dtype=np.float32)
    for fn in ("part_cls_tritask.onnx", "part_multicat.onnx", "patchcore_feat.onnx"):
        p = Path("/content/out") / fn
        sess = ort.InferenceSession(str(p), providers=["CPUExecutionProvider"])
        outs = sess.run(None, {"input": dummy})
        shapes = [list(o.shape) for o in outs]
        print(f"[ONNXRuntime OK] {fn} ({p.stat().st_size/1024.0:.1f} KB) -> outputs={shapes}", flush=True)


if __name__ == "__main__":
    main()
