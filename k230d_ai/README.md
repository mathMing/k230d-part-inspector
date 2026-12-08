# DNK230D 端侧轻量 AI 复检模型构建与部署指南（MVTec AD · `metal_nut`）

本目录提供与 [case2_part_inspector.py](../case2_part_inspector.py) 完全匹配的 **MVTec AD 开源数据拉取 → 多尺度轻量化微调 → `nncase 2.9.0` INT8 量化编译 → DNK230D SD 卡部署** 全链路工具链。

## 模型规格（适配正点原子 DNK230D 128 MB 内存红线）

- **数据集**：MVTec AD `metal_nut`（335 张工业螺母图像：220 张 `train/good` + 115 张 `test/{good, bent, color, flip, scratch}`；零泄漏 70/30 分层切分出 **299 张训练池 + 36 张留出验证集**，并辅助 72 份无泄露合成划痕/色斑训练增强）
- **网络结构**：`MobileNetV2MultiScale`（ImageNet 预训练截断 `features[:7]` + `features[7:14]` 双分支分解池化，参数量 **`544,327`**）
- **输入张量**：`[1, 3, 224, 224]`，`uint8` RGB（`nncase` 编译期自动内嵌 `[0, 255] -> [0, 1]` 缩放；端侧仅在 ROI 裁剪临时转 RGB888 并于推理后立即释放，内存紧张时自动回退灰度三通道）
- **输出张量**：`[1, 2]`（`[OK, NG]` logits；训练期 5 类辅助监督头已剥离不进 ONNX）
- **INT8 `.kmodel` 体积**：**`759.52 KB`**（`nncase==2.9.0`，远低于 DNK230D `1.5 MB` 内存安全红线）

---

## 本次实测指标（36 张零泄漏留出验证集）

| 评估阶段 | 准确率 | 平衡准确率 | Macro-F1 | TP / TN / FP / FN | 余弦相似度 |
| :--- | :---: | :---: | :---: | :---: | :---: |
| FP32 (PyTorch / ONNXRuntime) | **97.22%** | **98.28%** | **95.79%** | `28 / 7 / 0 / 1` | 基准 `1.0000` |
| INT8 PTQ (`nncase 2.9.0` Simulator, th=0.50) | **97.22%** | **98.28%** | **95.79%** | `28 / 7 / 0 / 1` | 平均 **`0.9985`** (最低 `0.9897`) |
| INT8 PTQ (板端默认阈值 `ai_ng_thresh=0.65`) | **97.22%** | **98.28%** | **95.79%** | `28 / 7 / 0 / 1` | — |

**分缺陷子类 INT8 实测明细**：
- `good`（合格件）：`7/7` (**100.0%**) — 零误报
- `bent`（弯折件）：`8/8` (**100.0%**)
- `color`（色斑件）：`7/7` (**100.0%**)
- `flip`（翻转件）：`7/7` (**100.0%**)
- `scratch`（划痕件）：`6/7` (**85.71%**)

---

## 复现命令流程

### 1. 下载 MVTec AD `metal_nut` 并生成 16 张 Web 演示样本
```powershell
python k230d_ai/download_mvtec.py
```
数据保存至 `datasets/mvtec_ad/metal_nut/`，精选 16 张评测样本保存至 `dataset_samples/mvtec_metal_nut/`（可直接拖入网页端 `检测台` / `精度评测` 测试）。

### 2. 训练与导出 ONNX（推荐 Colab CLI GPU 或本地 CUDA GPU）
Colab GPU 一站式执行（脚本见 [colab_train_runner.py](colab_train_runner.py)）：
```powershell
colab new -s k230d-mvtec-gpu --gpu T4
colab upload -s k230d-mvtec-gpu k230d_ai/download_mvtec.py /content/download_mvtec.py
colab upload -s k230d-mvtec-gpu k230d_ai/train_part_cls.py /content/train_part_cls.py
colab exec -s k230d-mvtec-gpu --timeout 600 -f k230d_ai/colab_train_runner.py
colab download -s k230d-mvtec-gpu /content/out/part_cls.pt k230d_ai/out/part_cls.pt
colab download -s k230d-mvtec-gpu /content/out/part_cls.onnx k230d_ai/out/part_cls.onnx
colab download -s k230d-mvtec-gpu /content/out/eval_report.json k230d_ai/out/eval_report.json
colab stop -s k230d-mvtec-gpu
```

### 3. 在 WSL2 中编译 K230 INT8 `.kmodel` 并执行 Simulator 全量验证
先在本地生成同种子的 32 份 PTQ 校准样本与 36 份留出测试张量：
```powershell
python k230d_ai/train_part_cls.py --mvtec-dir datasets/mvtec_ad/metal_nut --img-size 224 --channels 3 --prep-npy-only
```
随后在安装好 `.NET 7` 运行时与 `uv` 的 WSL2 `Ubuntu-22.04` 中执行编译与 Simulator 验证：
```powershell
wsl -d Ubuntu-22.04 -- env DOTNET_ROOT=/home/cld/.dotnet DOTNET_SYSTEM_GLOBALIZATION_INVARIANT=1 /home/cld/.local/bin/uv run --python 3.10 --with nncase==2.9.0 --with nncase-kpu==2.9.0 --with onnxruntime --with numpy==1.26.4 python3 /mnt/x/嵌入式/k230d_ai/export_kmodel.py
```
产物位于 `k230d_ai/out/part_cls.kmodel`（及归档副本 `part_cls_nncase2.9.0.kmodel`），实测报告同步更新至 [eval_report.json](out/eval_report.json) 与 [model_report.json](../web_showcase/frontend/public/model_report.json)。

---

## 4. 部署至正点原子 DNK230D
1. 将 `k230d_ai/out/part_cls.kmodel` 复制到开发板 SD 卡 `/sdcard/models/part_cls.kmodel`；
2. 连接串口启动检测，板端启动时自动只读加载该模型并自适配 `[1, 3, 224, 224]` RGB 输入；
3. 在网页端右侧 `K230D 投屏与遥控` 点击 **`KPU: 开`**，即可对几何通过的零件执行 AI 二次复检，并将 `ai_label` 与 `ai_conf` 回传台账。
