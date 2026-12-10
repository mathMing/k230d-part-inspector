# 正点原子 DNK230D · 零件几何特征与 AI 综合质检仪 (v6.0 Web ONNX WASM & 全栈优化版)

![Hardware](https://img.shields.io/badge/Hardware-ATK--DNK230D%20(128MB%20DDR3L)-1d4ed8?style=flat-square)
![Firmware](https://img.shields.io/badge/Firmware-CanMV%200295137e6-0ea5e9?style=flat-square)
![Model](https://img.shields.io/badge/KPU%20TriTask%20%2F%20Uni16-776~779KB%20INT8-16a34a?style=flat-square)
![Uni16Cal](https://img.shields.io/badge/Uni16%2016--Domain%20INT8-96.05%25%20(OOF%2093.68%25)-16a34a?style=flat-square)
![WebAI](https://img.shields.io/badge/Web%20AI-ONNX%20WASM%20%2B%20Three.js%203D-0284c7?style=flat-square)
![WebBench](https://img.shields.io/badge/Web%20Bench-100.0%25%20%40%2051~62ms-16a34a?style=flat-square)

面向 **正点原子 DNK230D（K230D BOX · CanMV MicroPython）** 的嵌入式机器视觉质检系统与 **Web ONNX WASM + Three.js 3D 工业工作台**，融合 **传统可解释几何视觉（Canny / Blob / 模板差分 / LSD + 直线度 / 位姿配准）**、**K230 KPU INT8 四模式端侧深度学习引擎**（`TriTask` 5 细类热图蒸馏 + **`Uni16` 16 域分域校准 (`96.05%`)** + **`PatchCore v4`** + **真机增量微调 `CustomFT`**）、**端侧 `HybridSafeArchive` 双模容灾留证**、以及 **浏览器真实 ONNX WASM 神经推理 / 3D 地形与数字孪生 / SPC $C_p, C_{pk}$ 与 Nelson 告警 / 局域网移动扫码**，支持 `CMD:MODEL:<tritask|uni16|custom|pcore>`、`CMD:SD_SAVE_ON/OFF`、`921600 bps` 串口与 `GPIO42/43/44` PLC 剔除。

> **配套工程文档 (v6.0)**
> - 📖 [完整工程使用手册 v6.0 (XeLaTeX 编译版 PDF)](docs/manual/k230d_user_manual.pdf) ｜ [LaTeX 源码](docs/manual/k230d_user_manual.tex)
> - 🧪 [全栈五层测试与验收报告 v6.0 (XeLaTeX 编译版 PDF · 26/26 PASS)](docs/test_report/k230d_test_report.pdf) ｜ [LaTeX 源码](docs/test_report/k230d_test_report.tex)
> - 🎬 [16:9 答辩演示讲义 (XeLaTeX Beamer 18 页 PDF)](docs/defense/k230d_defense_slides.pdf) ｜ [LaTeX 源码](docs/defense/k230d_defense_slides.tex) ｜ [答辩口播讲稿与硬核 Q&A 手册](docs/defense/k230d_defense_script.md) ｜ [1080p 有声全链路仿真视频](docs/defense/k230d_defense_demo.mp4) ｜ [全屏演示页面](web_showcase/frontend/public/demo/index.html)
> - 🧠 [端侧全 16 域 AI 套件、分域校准 (`96.05%`)、`nncase 2.9.0` 编译与真机微调指南](k230d_ai/README.md)
> - 📋 [案例 2 测试摘要（Markdown 版）](案例2_测试文档.md)

---

## 系统端-边协同与 3D 数字孪生架构

![正点原子 DNK230D 与 PC 上位机端-边协同系统架构](docs/manual/figures/fig_system_arch.png)

![v5.0 物理光学工位至 WebGL 3D 数字孪生工作台映射架构](docs/manual/figures/fig_rig_3d.png)

---

## 核心功能

### 1. DNK230D 端侧实时质检、物理直线度与双模留证（[`case2_part_inspector.py`](case2_part_inspector.py)）
- **零偏移全帧池化（防 VB 爆栈）**：针对 `RGB565` 非零 $x$ 偏移 `copy(roi)` 坐标右偏与 128 MB 内存限制，采用全帧 `mean_pooled(2, 2)` 生成 `320×240` 灰度缓冲（约 76 KB），连续运行 `MEM_FREE ≈ 3.90 MB`。
- **传统几何量化 + 位姿配准 + 物理边缘直线度（v6.0）**：实时叠加 Canny 边缘；基于 `find_blobs` 计算面积、周长、圆度 $C=4\pi A/P^2$ 与长宽比联合判废（F2-1）；基于一阶质心平移与二阶中心矩主轴旋转配准（配合 `0.85×` 最小差分门控）；基于 LSD 提取直线棱边完整性（`EDGE_NG`）；v6.0 新增 `compute_edge_straightness()`，基于 `find_lines` 主轴与 `find_line_segments` 正交残差检出折弯/啃边（`STRAIGHT_NG`），并通过 `(d_mid, -llen)` 排序与重叠过滤抑制双倒角良品误报（平直双倒角 `0.0 px PASS`，折弯 `11.0 px STRAIGHT_NG`）。
- **自适应光照补偿（F2-2）**：结合 ROI 背景中位数与暗部极值动态调整分割阈值，在强弱光变化下保持尺寸稳定。
- **KPU INT8 四模型热切换、`ulab` 矢量化编码与 Uni16 分域校准**：内置 `KPUHybridClassifier`，支持 `CMD:MODEL:<tritask|uni16|custom|pcore>` 在线切换；v6.0 使用 `ulab.numpy` 矢量化加速 `_encode_heatmap_b64()`（`784 B -> ~1.05 KB` Base64），并内置 `UNI16_DOMAIN_ALPHA / THRESH` 查表将 16 域 `Uni16 INT8` 准确率从 `92.49%` 提升至 **`96.05%`**（OOF `93.68%`）。
- **`HybridSafeArchive` 双模容灾留证（v6.0）**：**联机时**零落盘经 `921600 bps` 串口实时回传生成 `_3d.json` 与流水台账；**脱机时**（或 `CMD:SD_SAVE_ON`）自动落盘 `/data/qc_archive` → `/sdcard/qc_archive`，支持 `seq_counter.txt` 断电续号、`statvfs` 容量保护、**20 张环形覆盖**与 **`EIO` 硬件熔断器**，联机恢复后上位机可一键同步回传。

### 2. PC 端蓝白工业全栈 3D、Web ONNX WASM 与局域网协同工作台（[`web_showcase/`](web_showcase/)）
- **检测台（`LiveBenchView` · 四视图模式 + Web AI）**：支持 **`2D 光学 | 3D 地形 | 2.5D 形貌 | 3D 孪生`** 与 **「Web AI 实时推理」（`onnxruntime-web/wasm` + `part_cls_tritask.onnx`）**；浏览器无硬件本地实测 `mvtec_ok_01.png` 稳定判 `AI_PASS · good` / `OK · PASS`，`mvtec_ng_scratch_01.png` 在 `44.3 ms` 内判 `AI_NG · scratch (90.9%)` 并同步驱动 `3D 地形` 峰值 `1.000`；`DigitalTwin3D` 展示传送带、双光学虚影与 `GPIO42` 剔除粒子流。
- **产线统计（`AnalyticsView` · SPC + `ToleranceHull3D`）**：集成过程能力指数 **$C_p / C_{pk}$**（典型分布 `Cp=1.03 / Cpk=0.83`）与 **Nelson Rules**（如 `R1超限`）异常监控、直线度列及 **`3D 联合公差包络体`**。
- **留证画廊与局域网扫码（`GalleryView` / 顶栏 QR）**：`GET /api/lan-info` 自动排除代理/虚拟网卡并生成移动端二维码（实测 `http://10.120.57.225:8090`），支持手机浏览器响应式查看看板与画廊复核导库闭环。
- **精度评测（`EvalView` · `DIV=2` 3× 加速）**：`visionEngine.js` 对齐端侧 `DIV=2 (420×324)` 网格并将 20 样本无头基准加速至 **`62.2 ms`**（v5 `176.3 ms`）、外部 8 张实物 PNG 批测加速至 **`51.5 ms`**（纯 JS **`40.6 ms`**，v5 `162.0 ms`），双基准均维持 **`100.0%`**（零误报/零漏检）。
- **工程架构（`SystemView` · `Manifold3DExplorer`）**：展示 3 页签模型档案、板端源码浏览器与 `Uni16` 16 域 3D PCA 流形 / `PatchCore v4` 决策超球。

---

## 全 16 工业域模型与三维热图 / 流形实测表现

![nncase 2.9.0 INT8 Simulator TriTask 五类 3D 异常能量地形与阈值截面](docs/manual/figures/fig_3d_heatmaps.png)

![Uni16 全 16 域 3D 特征流形与 PatchCore v4 决策超球](docs/manual/figures/fig_3d_manifold.png)

| 模型 / 实验版本 | 架构与输入 | 体积 / 参数量 | 二分类准确率 | 细类 / 域 Acc | Pixel-AUROC | 关键工程特性与 Simulator 验证 |
| :--- | :--- | :---: | :---: | :---: | :---: | :--- |
| **`part_cls_tritask.kmodel` (INT8)** | `MobileNetV2TriTask` (默认部署为 `part_cls.kmodel`) | **`776.13 KB`** (556K) | **100.0%** | **100.0%** (5类) | **0.9988** | **36/36 全中**，`NG Mask IoU=0.7388`，`cos=0.9992` |
| `part_cls_tritask_mix16.kmodel` | 同上 TriTask (INT16 激活对比) | `867.86 KB` (556K) | 100.0% | 100.0% (5类) | 0.9988 | 余弦微升至 `0.9994` (`min=0.9944`) |
| **`part_uni16.kmodel` (INT8)** | `MobileNetV2Uni16` (**16 域联合** + v6.0 得分校准) | **`779.12 KB`** (559K) | **96.05%** 校准 (`729/759`)<br>92.49% 原生 (`OOF 93.68%`) | **100.0%** (16域) | **0.9761** (`cos=0.9954`) | 8 个工业域达 **100%**；`capsule 67.5→82.5%`、`screw 79.2→89.6%` |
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
│   ├── export_3d_viz_data.py             # 导出 Uni16 3D 流形 / PatchCore 决策超球 / INT8 热图 JSON
│   ├── finetune_custom.py                # 基于 16 域基座 industrial_backbone.pt 的真机画廊增量微调 CLI
│   ├── README.md                         # 端侧 16 域 AI 套件构建、3D 导出、微调与部署指南
│   └── out/
│       ├── part_cls.kmodel               # 默认部署模型 (同 part_cls_tritask.kmodel，776.13 KB)
│       ├── part_uni16.kmodel             # 全 16 域工业通用模型 (779.12 KB INT8)
│       ├── patchcore_feat.kmodel         # PatchCore v4 工业对比特征器 (761.83 KB INT8)
│       ├── part_cls_tritask_mix16.kmodel # Mixed-INT16 对照版本 (867.86 KB)
│       ├── industrial_backbone.pt        # 16 域沉淀视觉特征基座权重 (用于真机微调初始化)
│       ├── *.onnx / *.pt                 # 对齐 PyTorch 与静态 opset 13 ONNX 权重
│       └── eval_report.json              # v3 + v4 全套件 FP32 / INT8 / Mix16 指标报告
├── docs/manual/                          # XeLaTeX v6.0 使用手册与可复现数据图表
│   ├── k230d_user_manual.pdf             # 编译完成的正式使用手册（v6.0）
│   ├── k230d_user_manual.tex             # XeLaTeX 源码（含 3 张原生 TikZ 与 2 张 Matplotlib 3D 图）
│   ├── generate_figures.py               # 基于 eval_report.json / uni16_calibration.json 生成全套图表
│   └── figures/                          # 实测数据、3D 热图/流形、TikZ 立体架构图
├── docs/test_report/                     # v6.0 五层自动化与浏览器全栈测试报告（26/26 PASS）
│   ├── k230d_test_report.pdf             # XeLaTeX 编译版验收测试报告（v6.0）
│   ├── run_local_tests.py                # Layers 1~3 本机自动化测试 (15/15 PASS)
│   └── run_wsl_kmodel_tests.py           # Layer 4 WSL2 nncase 2.9.0 KPU 仿真测试 (5/5 PASS)
├── docs/defense/                         # 16:9 XeLaTeX Beamer 答辩演示套装与 1080p 有声仿真视频
│   ├── k230d_defense_slides.pdf          # 18 页 16:9 答辩讲义
│   ├── k230d_defense_script.md           # 7-8 分钟口播讲稿与 10 大源码级硬核 Q&A 手册
│   ├── k230d_defense_demo.mp4            # 1920x1080 @ 30fps 8 工况有声全链路仿真视频
│   └── demo_storyboard.png               # 8 工况演示分镜总览图
├── dataset_samples/                      # 离线与网页批量评测样本集
├── web_showcase/                         # 本机可视化展示平台与串口/WebSocket 服务
│   ├── server.py                         # HTTP (:8090) + WS + /api/lan-info + _3d.json 侧车落盘
│   ├── 启动展示网站.bat                   # Windows 一键启动脚本
│   ├── frontend/                         # Vue 3 + Vite + Three.js + onnxruntime-web + Naive UI
│   └── dist/                             # 前端生产构建静态产物 (含 three 与 ONNX WASM 分包)
└── 案例2_测试文档.md                      # 系统综合测试与验收摘要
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
