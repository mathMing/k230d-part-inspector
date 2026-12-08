# DNK230D 端侧全栈 AI 模型套件与部署指南（MVTec AD v3.0）

本目录提供与 [case2_part_inspector.py](../case2_part_inspector.py) 完全匹配的 **MVTec AD 六品类扩展数据集与掩码下载 → ResNet50 蒸馏 / 6 品类通用 / PatchCore-Lite 训练 → `nncase 2.9.0` INT8 / Mix16 编译 → DNK230D SD 卡部署** 全链路工具链。

## 端侧 `.kmodel` 三套件实测总览（均 $< 1536\,\text{KB}$ 内存安全线）

| 模型文件 | 架构与任务 | 训练规模 / 硬件 | 体积 | 留出验证 (`nncase 2.9.0` Simulator) |
| :--- | :--- | :--- | :---: | :--- |
| **`part_cls_tritask.kmodel`**<br>*(默认复制为 `part_cls.kmodel`)* | `MobileNetV2TriTask` (556,336 参数)<br>单次前向输出：`logits [1,2]` + `subtype [1,5]` + `anomaly_map [1,1,28,28]` | `metal_nut` 335 图 + 93 掩码<br>+ Perlin/划痕合成；ResNet50 蒸馏 (L4) | **`776.13 KB`**<br>*(INT8)* | 二分类 **`100.0%`** · 5 细类 **`100.0%`**<br>Pix-AUC **`0.9988`** · IoU **`0.7388`** · cos **`0.9992`** |
| `part_cls_tritask_mix16.kmodel` | 同上 TriTask 架构（INT16 激活 + UINT8 权重） | 同上 | `867.86 KB`<br>*(Mix16)* | 二分类 `100.0%` · 5 细类 `100.0%`<br>Pix-AUC `0.9988` · cos **`0.9994`** |
| `part_multicat.kmodel` | `MultiCatDefectNet` (556,593 参数)<br>6 工业品类通用质检与品类识别头 `[1,6]` | 6 品类 **2,266 原图 + 617 掩码**<br>(L4 训练 2,021 / 留出 245) | **`776.41 KB`**<br>*(INT8)* | FP32 (6 类): **`95.1%`** (`cat=100%`)<br>INT8 (本地 3 类 `n=109`): **`95.41%`** · Pix-AUC **`0.9965`** |
| `patchcore_feat.kmodel` | `PatchCoreLiteExtractor` (546,624 参数)<br>零缺陷训练特征提取 `[1,32,14,14]` | ImageNet 预训练截断投影<br>板端 `KEY0` 16 张良品建 `32 KB` 库 | **`761.83 KB`**<br>*(INT8)* | `bottle`: Img **`0.9913`** / Pix **`0.9665`**<br>`metal_nut`: Img **`0.8900`** / Pix **`0.8304`** (`cos=0.9001`) |

---

## 复现流程

### 1. 下载 MVTec AD 六大品类（含像素级掩码）
```powershell
# 本地生成校准与测试集 (metal_nut, bottle, screw, 1107 张原图 + 275 掩码 + 16 张 Web 样本)
python -u k230d_ai/download_mvtec.py --categories metal_nut,bottle,screw --workers 16

# 如需完整 6 品类 (2266 原图 + 617 掩码)
python -u k230d_ai/download_mvtec.py --categories all6 --workers 16
```

### 2. Colab L4 GPU 全栈蒸馏、6 品类训练与 ONNX 导出
自动化执行脚本见 [colab_goal_runner.py](colab_goal_runner.py)（训练完成后务必即时停止 GPU 会话）：
```powershell
colab new -s k230d-goal-gpu --gpu L4
colab upload -s k230d-goal-gpu k230d_ai/download_mvtec.py /content/download_mvtec.py
colab upload -s k230d-goal-gpu k230d_ai/train_advanced_suite.py /content/train_advanced_suite.py
colab exec -s k230d-goal-gpu --timeout 900 -f k230d_ai/colab_goal_runner.py
colab download -s k230d-goal-gpu /content/out/part_cls_tritask.onnx k230d_ai/out/part_cls_tritask.onnx
colab download -s k230d-goal-gpu /content/out/part_multicat.onnx k230d_ai/out/part_multicat.onnx
colab download -s k230d-goal-gpu /content/out/patchcore_feat.onnx k230d_ai/out/patchcore_feat.onnx
colab download -s k230d-goal-gpu /content/out/suite_fp32_report.json k230d_ai/out/suite_fp32_report.json
colab stop -s k230d-goal-gpu
```

### 3. 在 WSL2 中编译全部 `.kmodel` 并执行 Simulator 评测
先生成本地无泄露 PTQ 校准与验证张量，再于 WSL2（Python 3.10 + `.NET 7` + `nncase==2.9.0`）一键编译全套件：
```powershell
python k230d_ai/train_advanced_suite.py --mvtec-root datasets/mvtec_ad --prep-npy-only
wsl -d Ubuntu-22.04 -- env DOTNET_ROOT=/home/cld/.dotnet DOTNET_SYSTEM_GLOBALIZATION_INVARIANT=1 `
  /home/cld/.local/bin/uv run --python 3.10 --with nncase==2.9.0 --with nncase-kpu==2.9.0 `
  --with onnxruntime --with numpy==1.26.4 python3 /mnt/x/嵌入式/k230d_ai/compile_suite_kmodels.py
```
全量指标报告写入 [eval_report.json](out/eval_report.json) 并自动同步至 [model_report.json](../web_showcase/frontend/public/model_report.json)，代表样本仿真热图导出至 `k230d_ai/out/sim_heatmaps/`。

---

## 4. 部署至正点原子 DNK230D
1. 将 `part_cls.kmodel`（即 `part_cls_tritask.kmodel`）与 `patchcore_feat.kmodel` 拷贝至开发板 SD 卡 `/sdcard/models/`（如需 6 品类通用检测，可将 `part_multicat.kmodel` 命名为 `part_cls.kmodel`）；
2. 连接串口启动 Web 工作台，开启 **`KPU: 开`** 即可同步输出缺陷分类、5 细类标签与 $28\times28$ 橙色热图位置框；
3. 点击 **`模式: PatchCore`** 后对新零件良品连续按 **`KEY0`**（或 **`注册原型`**），仅需 $8\sim16$ 帧（约 $32\,\text{KB}$ RAM 原型库）即可零训练上线检验。
