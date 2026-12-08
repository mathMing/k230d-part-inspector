# 正点原子 DNK230D · 零件几何特征与 AI 综合质检仪 (v4.0 全 16 域预训练 & 真机闭环版)

![Hardware](https://img.shields.io/badge/Hardware-ATK--DNK230D%20(128MB%20DDR3L)-1d4ed8?style=flat-square)
![Firmware](https://img.shields.io/badge/Firmware-CanMV%200295137e6-0ea5e9?style=flat-square)
![Model](https://img.shields.io/badge/KPU%20TriTask%20%2F%20Uni16-776~779KB%20INT8-16a34a?style=flat-square)
![Dataset](https://img.shields.io/badge/16%20Domains-8%2C689%20Imgs%20%2B%201%2C614%20Masks-1d4ed8?style=flat-square)
![WebBench](https://img.shields.io/badge/Web%2020--Sample-100.0%25-16a34a?style=flat-square)

面向 **正点原子 DNK230D（K230D BOX · CanMV MicroPython）** 的嵌入式机器视觉质检系统与本机可视化工作台，融合 **传统可解释几何视觉（Canny / Blob / 模板差分 / LSD / 位姿配准）** 与 **K230 KPU INT8 四模式端侧深度学习引擎**（`TriTask` 5 细类热图蒸馏 + **`Uni16` 全 16 工业域联合预训练** + **`PatchCore v4` 工业原型对比微调** + **真机图库回流增量微调 `CustomFT`**），支持 **`CMD:MODEL:<tritask|uni16|custom|pcore>`** 在线热切换、`Sensor.CHN1` 双通道零拷贝、`921600 bps / 180 ms` 高速投屏与 `GPIO42/43/44` 工控 PLC 剔除联动。

> **配套工程文档 (v4.0)**
> - 📖 [完整工程使用手册 v4.0 (XeLaTeX 编译版 PDF，18 页)](docs/manual/k230d_user_manual.pdf) ｜ [LaTeX 源码](docs/manual/k230d_user_manual.tex)
> - 🧠 [端侧全 16 域 AI 套件训练、`nncase 2.9.0` 编译与真机微调指南](k230d_ai/README.md)
> - 📋 [案例 2 测试报告与验收记录](案例2_测试文档.md)

---

## 系统端-边协同架构

![正点原子 DNK230D 与 PC 上位机端-边协同系统架构](docs/manual/figures/fig_system_arch.png)

---

## 核心功能

### 1. DNK230D 端侧实时质检（[`case2_part_inspector.py`](case2_part_inspector.py)）
- **零偏移全帧池化（防 VB 爆栈）**：针对 `RGB565` 非零 $x$ 偏移 `copy(roi)` 坐标右偏与 128 MB 内存限制，采用全帧 `mean_pooled(2, 2)` 生成 `320×240` 灰度缓冲（约 76 KB），连续运行 `MEM_FREE ≈ 3.90 MB`。
- **传统几何量化 + 位姿无关配准**：实时叠加 Canny 边缘；基于 `find_blobs` 计算面积、周长、圆度 $C=4\pi A/P^2$ 与长宽比联合判废（F2-1）；基于一阶质心平移与二阶中心矩主轴旋转配准（配合 `0.85×` 最小差分门控防止缺角零件误转抵消缺陷）；基于模板差分 + 腐蚀去抖标定缺料红框；基于 LSD 提取直线棱边完整性。
- **自适应光照补偿（F2-2）**：结合 ROI 背景中位数与暗部极值动态调整分割阈值，在强弱光变化下保持尺寸稳定。
- **KPU INT8 四模型热切换与硬件压榨**：内置 `KPUHybridClassifier`（`nncase_runtime` + `ai2d`），支持经 `CMD:MODEL:<tritask|uni16|custom|pcore>` 免重启在线切换 5 细类热图模型、`Uni16` 全 16 域通用模型、真机增量微调模型与 **PatchCore v4 零样本特征器**（按 `KEY0` 采集 16 张良品建 `16~32 KB` 原型库）；支持可选 `Sensor.CHN1 (224×224 RGBP888)` 双通道、`180 ms` 高速投屏与 `PLCTrigger`（`GPIO42/43/44` 非阻塞脉冲）。
- **零板载存盘串口回传（F2-3）**：不在开发板 SD 卡反复写图防止 `EIO`，经 `921600 bps`（自适应回退 `115200 bps`）串口以 Base64 实时回传本机生成连续编号（`P00001`…）台账与现场截图。

### 2. PC 端蓝白工业可视化工作台（[`web_showcase/`](web_showcase/)）
- **检测台（LiveBench）**：内置 Canvas 像素级仿真管线（6 种预设 + 本地图片导入 + 电脑摄像头 + 物理 `mm/px` 比例尺 + ROI 拖拽 + RGB/灰度拾取器 + 中文语音告警），右侧集成投屏、基础遥控与**硬件压榨 · 进阶遥控**（一键切换 `TriTask / Uni16 (16域) / 真机微调 / PatchCore`、注册原型、`180 ms` 高速投屏、双通道、`PLC` 测试）。
- **产线统计（Analytics）**：ECharts 实时良率与节拍趋势折线图、缺陷原因环形图、点击异常点回溯原图、导出带 UTF-8 BOM 的 `k230d_qc_log.csv`（含 `ai_subtype` / `anomaly_score` / `ai_mode` / `human_label`）。
- **留证画廊（Gallery）**：支持逐张点击 **`标OK` / `标NG` / `排除`** 人工复核（持久化写入 `qc_log.csv`）并点击 **「导出真机训练集」** 一键导出标准 `datasets/custom_board/{good,ng}/`，配合 [`k230d_ai/finetune_custom.py`](k230d_ai/finetune_custom.py) 完成真机产线数据闭环增量微调。
- **精度评测（Eval）**：一键运行 **20 样本异步基准评测**（实测准确度 **`100.0%`**，`TP=12, TN=8, FP=0, FN=0`）或批量导入带 `ok`/`ng` 文件名的图片（支持仓库自带 [`dataset_samples/mvtec_metal_nut/`](dataset_samples/mvtec_metal_nut/)）。
- **工程架构（System）**：展示流水线、验收矩阵、板端源码只读浏览，以及 **3 页签切换的端侧 KPU 模型实测档案**（`TriTask 三合一` / **`Uni16 16域全集`** / **`PatchCore v4`**）。

---

## 全 16 工业域模型套件实测表现 (Colab L4 + WSL2 `nncase 2.9.0`)

数据集全面扩展至 **16 个工业域**（**MVTec AD 全 15 类 + `KeenForgeAI/KolektorSDD2-corrected`**，共计 **`8,689` 张原图 + `1,614` 张像素级掩码**），并叠加 GC2093 退化模拟与 Perlin/划痕/色斑掩码合成。全部 `.kmodel` 均低于 DNK230D `1536 KB` 内存红线：

![nncase 2.9.0 INT8 Simulator TriTask 五类异常热图与定位实测](docs/manual/figures/fig_tritask_heatmaps.png)

| 模型 / 实验版本 | 架构与输入 | 体积 / 参数量 | 二分类准确率 | 细类 / 域 Acc | Pixel-AUROC | 关键工程特性与 Simulator 验证 |
| :--- | :--- | :---: | :---: | :---: | :---: | :--- |
| **`part_cls_tritask.kmodel` (INT8)** | `MobileNetV2TriTask` (默认部署为 `part_cls.kmodel`) | **`776.13 KB`** (556K) | **100.0%** | **100.0%** (5类) | **0.9988** | **36/36 全中**，`NG Mask IoU=0.7388`，`cos=0.9992` |
| `part_cls_tritask_mix16.kmodel` | 同上 TriTask (INT16 激活对比) | `867.86 KB` (556K) | 100.0% | 100.0% (5类) | 0.9988 | 余弦微升至 `0.9994` (`min=0.9944`) |
| **`part_uni16.kmodel` (INT8)** | `MobileNetV2Uni16` (**16 域联合训练** + 沉淀基座) | **`779.12 KB`** (559K) | **92.49%** (`n=759`)<br>94.35% (FP32 `n=1523`) | **100.0%** (16域) | **0.9761** (`cos=0.9954`) | 平衡 `92.60%` (`Img-AUC 0.9792`)；`kolektor_sdd2 97.1%`、5 类达 `100%` |
| **`patchcore_feat.kmodel` (v4 INT8)** | `PatchCoreLiteExtractorV4` (`[1,32,14,14]`) | **`761.83 KB`** (547K) | `bottle` **1.0000**<br>`metal_nut` **0.9980** | 免缺陷 (`16 KB` 库)<br>`kol_sdd2` **0.9359** | 均 **0.9251**<br>(`kol_sdd2` **0.9957**) | `cos=0.9945` (vs v3 `0.9001`)；`screw` FP32 对齐 `0.573→0.774` |
| `part_cls_custom.kmodel` | `MobileNetV2CustomFT` (`industrial_backbone.pt` 微调) | $< 800\,\text{KB}$ | 随产线自采集更新 | 二分类 + 定位热图 | 本地即训即推 | 由 `finetune_custom.py --compile-kmodel` 编译后热切换上线 |

---

## 目录结构

```text
k230d-part-inspector/
├── case2_part_inspector.py               # DNK230D 板端 CanMV 主程序（几何 + 4 模型热切换 + CHN1 + PLC）
├── k230d_ai/                             # 全 16 域训练、Colab L4 预训练、WSL2 编译与真机微调工具链
│   ├── download_mvtec.py                 # 16 域全集 (MVTec 15 类 + KolektorSDD2) 容灾并发下载器
│   ├── train_advanced_suite.py           # ResNet50 蒸馏 TriTask 与共享算子模块
│   ├── train_v4_industrial.py            # v4.0 16 域预训练 (Uni16)、PatchCore v4 微调与 eval_pack 打包
│   ├── colab_v4_runner.py                # Colab L4 GPU 全 16 域训练与 ONNX 导出执行器
│   ├── compile_v4_kmodels.py             # WSL2 nncase 2.9.0 全 16 域 INT8 编译与多进程隔离验证脚本
│   ├── finetune_custom.py                # 基于 16 域基座 industrial_backbone.pt 的真机画廊增量微调 CLI
│   ├── README.md                         # 端侧 16 域 AI 套件构建、微调与部署指南
│   └── out/
│       ├── part_cls.kmodel               # 默认部署模型 (同 part_cls_tritask.kmodel，776.13 KB)
│       ├── part_uni16.kmodel             # 全 16 域工业通用模型 (779.12 KB INT8)
│       ├── patchcore_feat.kmodel         # PatchCore v4 工业对比特征器 (761.83 KB INT8)
│       ├── part_cls_tritask_mix16.kmodel # Mixed-INT16 对照版本 (867.86 KB)
│       ├── industrial_backbone.pt        # 16 域沉淀视觉特征基座权重 (用于真机微调初始化)
│       ├── *.onnx / *.pt                 # 对齐 PyTorch 与静态 opset 13 ONNX 权重
│       └── eval_report.json              # v3 + v4 全套件 FP32 / INT8 / Mix16 指标报告
├── docs/manual/                          # XeLaTeX v4.0 使用手册与可复现数据图表
│   ├── k230d_user_manual.pdf             # 编译完成的正式使用手册（v4.0，18 页）
│   ├── k230d_user_manual.tex             # XeLaTeX 源码（含 2 张原生 TikZ 架构/网络图）
│   ├── generate_figures.py               # 基于 eval_report.json 与仿真热图生成全套图表
│   └── figures/                          # 实测数据、16 域表现、PatchCore v4 消融与矢量架构图
├── dataset_samples/                      # 离线与网页批量评测样本集
├── web_showcase/                         # 本机可视化展示平台与串口/WebSocket 服务
│   ├── server.py                         # HTTP (:8090) + WS + 串口网关 + /api/review-record & export-dataset
│   ├── 启动展示网站.bat                   # Windows 一键启动脚本
│   ├── frontend/                         # Vue 3 + Vite + Naive UI + ECharts 源码
│   └── dist/                             # 前端生产构建静态产物
└── 案例2_测试文档.md                      # 系统综合测试与验收报告
```

---

## 快速开始

### 1. 启动本机可视化工作台
确保本机已安装 Python 3.10+ 与 `uv`（或 `pyserial`），双击 `web_showcase/启动展示网站.bat`，或在仓库根目录运行：

```powershell
uv run --with pyserial python web_showcase/server.py
```

浏览器访问 `http://127.0.0.1:8090/` 即可体验离线 Canvas 检测仿真、20 样本基准评测，以及「工程」页签中的 `TriTask` / `Uni16 16域全集` / `PatchCore v4` 实测档案。

### 2. 部署至正点原子 DNK230D 开发板
1. 将 [`k230d_ai/out/part_cls.kmodel`](k230d_ai/out/part_cls.kmodel)、[`part_uni16.kmodel`](k230d_ai/out/part_uni16.kmodel) 与 [`patchcore_feat.kmodel`](k230d_ai/out/patchcore_feat.kmodel) 复制到开发板 MicroSD 卡 `/sdcard/models/`；
2. 用 Type-C 线连接 DNK230D **侧边 USB-CDC 口**（确认 CanMV IDE 已断开串口占用）；产线需联动剔除时连接 `GPIO42` (NG) / `GPIO43` (OK)；
3. 在网页右上角选择端口并点击 **`连接`**，上位机优先尝试 `921600 bps` 建链（自动回退 `115200 bps`）并自动拉起板端脚本；
4. 按 **`KEY0`** 标定模板后打开 **`KPU: 开`**，可在右侧点击 **`TriTask` / `Uni16 (16域)` / `真机微调` / `PatchCore`**（发送 `CMD:MODEL:*`）在线热切换推理引擎。

### 3. 复现全 16 域训练与真机闭环微调
完整指南见 [`k230d_ai/README.md`](k230d_ai/README.md)：

```powershell
# 1) Colab CLI L4 GPU 执行 16 域预训练、PatchCore v4 与评估包打包
colab new -s k230d-v4-gpu --gpu L4
colab exec -s k230d-v4-gpu --timeout 1800 -f k230d_ai/colab_v4_runner.py

# 2) WSL2 (Ubuntu 22.04 + .NET 7 + nncase==2.9.0) 全 16 域 INT8 编译与多进程 Simulator 验证
wsl -d Ubuntu-22.04 -- env DOTNET_ROOT=/home/cld/.dotnet DOTNET_SYSTEM_GLOBALIZATION_INVARIANT=1 `
  /home/cld/.local/bin/uv run --python 3.10 --with nncase==2.9.0 --with nncase-kpu==2.9.0 `
  --with onnxruntime --with numpy==1.26.4 --with pillow python3 /mnt/x/嵌入式/k230d_ai/compile_v4_kmodels.py --workers 8

# 3) 画廊复核并点击「导出真机训练集」后，一键增量微调并重编 part_cls_custom.kmodel
python k230d_ai/finetune_custom.py --compile-kmodel
```
