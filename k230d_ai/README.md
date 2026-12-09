# DNK230D 端侧全栈 AI 模型套件、Uni16 校准与 3D 潜空间指南（v6.0）

本目录提供与 [case2_part_inspector.py](../case2_part_inspector.py) 及浏览器端 `onnxruntime-web` 完全匹配的 **16 域工业数据集全集下载 → 16 域统一预训练 (`Uni16`) + 基座沉淀 (`industrial_backbone.pt`) → PatchCore v4 对比微调与对齐消融 → `nncase 2.9.0` INT8/Mix16 编译 → `Uni16` 16 域融合校准 (`96.05%`, [`calibrate_uni16_thresholds.py`](calibrate_uni16_thresholds.py)) → 三维潜空间导出 ([`export_3d_viz_data.py`](export_3d_viz_data.py)) → 真机画廊回流微调 (`finetune_custom.py`)** 全链路工具链。

## 端侧 `.kmodel` 套件实测总览（全部 $< 1536\,\text{KB}$ 内存安全线）

| 模型文件 | 架构与任务 | 训练规模 / 硬件 | 体积 | 留出验证 (`nncase 2.9.0` Simulator) |
| :--- | :--- | :--- | :---: | :--- |
| **`part_cls_tritask.kmodel`**<br>*(默认激活 `part_cls.kmodel`)* | `MobileNetV2TriTask` (556,336 参数)<br>单次前向：`logits [1,2]` + `subtype [1,5]` + `anomaly_map [1,1,28,28]` | `metal_nut` 335 图 + 93 掩码<br>+ Perlin/划痕合成；ResNet50 蒸馏 | **`776.13 KB`**<br>*(INT8)* | 二分类 **`100.0%`** · 5 细类 **`100.0%`**<br>Pix-AUC **`0.9988`** · IoU **`0.7388`** · cos **`0.9992`** |
| `part_cls_tritask_mix16.kmodel` | 同上 TriTask（INT16 激活 + UINT8 权重对照） | 同上 | `867.86 KB`<br>*(Mix16)* | 二分类 `100.0%` · 5 细类 `100.0%`<br>Pix-AUC `0.9988` · cos **`0.9994`** |
| **`part_uni16.kmodel`**<br>*(v6.0 全 16 域分域校准)* | `MobileNetV2Uni16` (559,163 参数)<br>16 工业域联合识别 `[1,16]` + 热图融合查表校准 | **16 域 `8,689` 原图 + `1,614` 掩码**<br>(L4 训练 7,166 / FP32 留出 1,523) | **`779.12 KB`**<br>*(INT8)* | FP32 (`n=1523`): `94.35%` · INT8 原生 (`n=759`): `92.49%`<br>**v6 校准: `96.05%` (`729/759`, OOF `93.68%`)** · `cos=0.9954` |
| **`patchcore_feat.kmodel`**<br>*(v4.0 工业对比微调)* | `PatchCoreLiteExtractorV4` (546,624 参数)<br>基于 16 域基座对比微调 `[1,32,14,14]` | 仅微调 `late[3:]+proj`<br>板端 `KEY0` 16 张良品建 `16~32 KB` 库 | **`761.83 KB`**<br>*(INT8)* | `bottle` Img **`1.0000`** / `metal_nut` **`0.9980`**<br>`kolektor_sdd2` **`0.9359`** / Pix **`0.9957`** (`cos=0.9945`) |
| `part_cls_custom.kmodel`<br>*(真机回流产物)* | `MobileNetV2CustomFT`<br>挂载 `industrial_backbone.pt` 快速增量微调 | 画廊复核导出 `datasets/custom_board/` | $< 800\,\text{KB}$<br>*(本地 WSL2 重编)* | 经 **`CMD:MODEL:custom`** 在线免重启推送切换 |

---

## 复现与闭环流程

### 1. 下载全 16 域数据集（含像素级掩码）
```powershell
# 全 16 域 (MVTec AD 全 15 类 + KeenForgeAI/KolektorSDD2-corrected，带 HTTP 429 自动退避与镜像切换)
python -u k230d_ai/download_mvtec.py --categories all16 --workers 4
```

### 2. Colab L4 GPU 16 域预训练、PatchCore v4 微调与打包
执行脚本 [colab_v4_runner.py](colab_v4_runner.py)（完成后立即停止 GPU 会话）：
```powershell
colab new -s k230d-v4-gpu --gpu L4
colab upload -s k230d-v4-gpu k230d_ai/download_mvtec.py /content/download_mvtec.py
colab upload -s k230d-v4-gpu k230d_ai/train_advanced_suite.py /content/train_advanced_suite.py
colab upload -s k230d-v4-gpu k230d_ai/train_v4_industrial.py /content/train_v4_industrial.py
colab exec -s k230d-v4-gpu --timeout 1800 -f k230d_ai/colab_v4_runner.py
colab download -s k230d-v4-gpu /content/out/industrial_backbone.pt k230d_ai/out/industrial_backbone.pt
colab download -s k230d-v4-gpu /content/out/part_uni16.onnx k230d_ai/out/part_uni16.onnx
colab download -s k230d-v4-gpu /content/out/patchcore_feat.onnx k230d_ai/out/patchcore_feat.onnx
colab download -s k230d-v4-gpu /content/out/v4_fp32_report.json k230d_ai/out/v4_fp32_report.json
colab download -s k230d-v4-gpu /content/out/eval_pack_v4.zip k230d_ai/out/eval_pack_v4.zip
colab stop -s k230d-v4-gpu
```

### 3. WSL2 `nncase 2.9.0` 全 16 域编译与多进程 Simulator 验证
运行 [compile_v4_kmodels.py](compile_v4_kmodels.py)（内含 `np.ascontiguousarray` 连续内存布局修正与每进程 `/tmp` 隔离）：
```powershell
wsl -d Ubuntu-22.04 -- env DOTNET_ROOT=/home/cld/.dotnet DOTNET_SYSTEM_GLOBALIZATION_INVARIANT=1 `
  /home/cld/.local/bin/uv run --python 3.10 --with nncase==2.9.0 --with nncase-kpu==2.9.0 `
  --with onnxruntime --with numpy==1.26.4 --with pillow python3 /mnt/x/嵌入式/k230d_ai/compile_v4_kmodels.py --workers 8
```
结果无损合并至 [eval_report.json](out/eval_report.json) 并自动同步至前端 [model_report.json](../web_showcase/frontend/public/model_report.json)。

### 3.5 v6.0 Uni16 全 16 域融合校准 (`92.49% → 96.05%`)
基于 759 帧 `val_uni16` INT8 仿真输出离线校准分类头与 $28\times28$ 热图峰值融合权重及分域阈值，生成 [uni16_calibration.json](out/uni16_calibration.json) 并自动合并至 `eval_report.json` 与前端报告（实测 **`96.05%` (`729/759`, 5-Fold OOF `93.68%`)**）：
```powershell
wsl -d Ubuntu-22.04 -- env DOTNET_ROOT=/home/cld/.dotnet DOTNET_SYSTEM_GLOBALIZATION_INVARIANT=1 `
  /home/cld/.local/bin/uv run --offline --python 3.10 --with nncase==2.9.0 --with nncase-kpu==2.9.0 `
  --with onnxruntime --with numpy==1.26.4 --with pillow python3 /mnt/x/嵌入式/k230d_ai/calibrate_uni16_thresholds.py
```

### 4. 导出三维高维流形、决策超球与 INT8 热图可视化数据 (v6.0)
基于 `eval_pack_v4.zip`、`industrial_backbone.pt` 与 `out/sim_heatmaps/` 生成 WebGL 与手册 3D 图表所需的真实特征投影与 `top-5` PatchCore 超球分离坐标：
```powershell
uv run --python 3.10 --with torch --with torchvision --with onnxruntime --with numpy==1.26.4 --with pillow python k230d_ai/export_3d_viz_data.py
```
实测导出产物 `web_showcase/frontend/public/embeddings_3d.json` (`263.8 KB`) 与 `sim_heatmaps_3d.json` (`58.7 KB`)，其中 `Uni16` `371` 样本保持 **`100.0%`** 域识别率，PatchCore v4 正向分离裕度：`metal_nut` **`+1.607`**、`bottle` **`+1.463`**、`kolektor_sdd2` **`+0.200`**、`screw` **`+0.003 → +0.005`**（对比 v3 基线 **`-0.021`**）。

### 5. 真机画廊回流 $\rightarrow$ 产线样本微调闭环
1. 在上位机「图库」逐张点击 `标OK / 标NG / 排除` 并点击 **「导出真机训练集」** 生成 `datasets/custom_board/{good,ng}/`；
2. 一键完成基于 16 域基座的增量微调与 `.kmodel` 编译：
```powershell
python k230d_ai/finetune_custom.py --compile-kmodel
```
3. 将生成的 `part_cls_custom.kmodel` 拷贝至开发板 `/sdcard/models/`，在 Web 控制台点击 **`真机微调`**（发送 `CMD:MODEL:custom`）免重启切换。
