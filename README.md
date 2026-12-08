# 正点原子 DNK230D · 零件几何特征与 AI 综合质检仪 (v5.0 全栈 3D 量测 & 数字孪生版)

![Hardware](https://img.shields.io/badge/Hardware-ATK--DNK230D%20(128MB%20DDR3L)-1d4ed8?style=flat-square)
![Firmware](https://img.shields.io/badge/Firmware-CanMV%200295137e6-0ea5e9?style=flat-square)
![Model](https://img.shields.io/badge/KPU%20TriTask%20%2F%20Uni16-776~779KB%20INT8-16a34a?style=flat-square)
![3D](https://img.shields.io/badge/3D%20Viz-Three.js%20WebGL%20%2B%20TikZ%2FMpl-0284c7?style=flat-square)
![Dataset](https://img.shields.io/badge/16%20Domains-8%2C689%20Imgs%20%2B%201%2C614%20Masks-1d4ed8?style=flat-square)
![WebBench](https://img.shields.io/badge/Web%2020--Sample-100.0%25-16a34a?style=flat-square)

面向 **正点原子 DNK230D（K230D BOX · CanMV MicroPython）** 的嵌入式机器视觉质检系统与 **Three.js WebGL 全栈 3D 工业工作台**，融合 **传统可解释几何视觉（Canny / Blob / 模板差分 / LSD / 位姿配准）**、**K230 KPU INT8 四模式端侧深度学习引擎**（`TriTask` 5 细类热图蒸馏 + **`Uni16` 全 16 工业域联合预训练** + **`PatchCore v4` 工业原型对比微调** + **真机图库回流增量微调 `CustomFT`**）以及 **P0～P3 全栈三维科学可视化**（3D 异常能量地形、2.5D 立体形貌、物理工位 3D 数字孪生、16 域特征流形、3D 公差包络体与 XeLaTeX/Matplotlib 3D 图表），支持 **`CMD:MODEL:<tritask|uni16|custom|pcore>`** 在线热切换、`Sensor.CHN1` 双通道零拷贝、`921600 bps / 180 ms` 高速投屏与 `GPIO42/43/44` 工控 PLC 剔除联动。

> **配套工程文档 (v5.0)**
> - 📖 [完整工程使用手册 v5.0 (XeLaTeX 编译版 PDF，19 页)](docs/manual/k230d_user_manual.pdf) ｜ [LaTeX 源码](docs/manual/k230d_user_manual.tex)
> - 🧠 [端侧全 16 域 AI 套件、3D 潜空间导出、`nncase 2.9.0` 编译与真机微调指南](k230d_ai/README.md)
> - 📋 [案例 2 测试报告与验收记录](案例2_测试文档.md)

---

## 系统端-边协同与 3D 数字孪生架构

![正点原子 DNK230D 与 PC 上位机端-边协同系统架构](docs/manual/figures/fig_system_arch.png)

![v5.0 物理光学工位至 WebGL 3D 数字孪生工作台映射架构](docs/manual/figures/fig_rig_3d.png)

---

## 核心功能

### 1. DNK230D 端侧实时质检与 3D 热图流（[`case2_part_inspector.py`](case2_part_inspector.py)）
- **零偏移全帧池化（防 VB 爆栈）**：针对 `RGB565` 非零 $x$ 偏移 `copy(roi)` 坐标右偏与 128 MB 内存限制，采用全帧 `mean_pooled(2, 2)` 生成 `320×240` 灰度缓冲（约 76 KB），连续运行 `MEM_FREE ≈ 3.90 MB`。
- **传统几何量化 + 位姿无关配准**：实时叠加 Canny 边缘；基于 `find_blobs` 计算面积、周长、圆度 $C=4\pi A/P^2$ 与长宽比联合判废（F2-1）；基于一阶质心平移与二阶中心矩主轴旋转配准（配合 `0.85×` 最小差分门控防止缺角零件误转抵消缺陷）；基于模板差分 + 腐蚀去抖标定缺料红框；基于 LSD 提取直线棱边完整性。
- **自适应光照补偿（F2-2）**：结合 ROI 背景中位数与暗部极值动态调整分割阈值，在强弱光变化下保持尺寸稳定。
- **KPU INT8 四模型热切换与 784 B 热图流**：内置 `KPUHybridClassifier`（`nncase_runtime` + `ai2d`），支持经 `CMD:MODEL:<tritask|uni16|custom|pcore>` 免重启在线切换 5 细类热图模型、`Uni16` 全 16 域通用模型、真机增量微调模型与 **PatchCore v4 零样本特征器**；v5.0 新增 `_encode_heatmap_b64()` 将 $28\times28$（或 $14\times14$）热图量化打包为仅 `~1.05 KB` Base64 字符串回传上位机生成 `_3d.json` 侧车文件。
- **零板载存盘串口回传（F2-3）**：不在开发板 SD 卡反复写图防止 `EIO`，经 `921600 bps`（自适应回退 `115200 bps`）串口以 Base64 实时回传本机生成连续编号（`P00001`…）台账与现场截图。

### 2. PC 端蓝白工业全栈 3D 可视化工作台（[`web_showcase/`](web_showcase/)）
- **检测台（`LiveBenchView` · 四视图模式）**：顶部工具条支持 **`2D 光学 | 3D 地形 | 2.5D 形貌 | 3D 孪生`** 无缝切换。`Surface3DViewer`（P0）支持 `nncase INT8` 五类实测热图、可调红框报警截平面与 Y 向切片波形；`DigitalTwin3D`（P1）按真实物理尺寸搭建传送带、`GC2093` 视锥、`ST7701` 实时纹理屏、主轴配准虚影与 `GPIO42` 气阀粒子流并支持点击零件查看硬件遥测（无 WebGL 时自动降级 Canvas 2D 等轴测回退）。
- **产线统计（`AnalyticsView` · `ToleranceHull3D`）**：在 ECharts 良率与节拍图基础上，新增 **`3D 联合公差包络体`**（Area Dev % × Circularity Dev × AI Score），直观分离箱内良品、几何越界件与纹理破顶件并支持点击样本球溯源预览。
- **留证画廊（`GalleryView`）**：预览弹窗支持 **`2D 原图 | 3D 缺陷地形 | 2.5D 立体形貌`** 切换（优先加载板端 `_3d.json` 侧车或动态图像反演表面场），并保留 `标OK / 标NG / 排除` 与「导出真机训练集」闭环工具。
- **精度评测（`EvalView`）**：`visionEngine.js` 严格将 3D 网格计算隔离在 `if (outCtx)` 分支内，保证 **20 样本异步无头基准评测** 零开销稳固维持 **`100.0%`**（`TP=12, TN=8, FP=0, FN=0`）。
- **工程架构（`SystemView` · `Manifold3DExplorer`）**：展示流水线、验收矩阵、源码浏览器与 3 页签模型档案，新增 **`3D 高维特征空间与决策超球`**，交互探索 `Uni16` 全 16 域 371 点 PCA 流形及 `PatchCore v4 vs v3` 决策超球。

---

## 全 16 工业域模型与三维热图 / 流形实测表现

![nncase 2.9.0 INT8 Simulator TriTask 五类 3D 异常能量地形与阈值截面](docs/manual/figures/fig_3d_heatmaps.png)

![Uni16 全 16 域 3D 特征流形与 PatchCore v4 决策超球](docs/manual/figures/fig_3d_manifold.png)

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
├── docs/manual/                          # XeLaTeX v5.0 使用手册与可复现数据图表
│   ├── k230d_user_manual.pdf             # 编译完成的正式使用手册（v5.0，19 页）
│   ├── k230d_user_manual.tex             # XeLaTeX 源码（含 3 张原生 TikZ 与 2 张 Matplotlib 3D 图）
│   ├── generate_figures.py               # 基于 eval_report.json / _3d.json 生成全套 9 张图表
│   └── figures/                          # 实测数据、3D 热图/流形、TikZ 立体架构图
├── dataset_samples/                      # 离线与网页批量评测样本集
├── web_showcase/                         # 本机可视化展示平台与串口/WebSocket 服务
│   ├── server.py                         # HTTP (:8090) + WS + 串口网关 + _3d.json 侧车热图落盘
│   ├── 启动展示网站.bat                   # Windows 一键启动脚本
│   ├── frontend/                         # Vue 3 + Vite + Three.js + Naive UI + ECharts 源码
│   └── dist/                             # 前端生产构建静态产物 (含 three 异步分包)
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
