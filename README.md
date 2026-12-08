# 正点原子 DNK230D · 零件几何特征与 AI 综合质检仪 (v3.0 硬件压榨全栈版)

![Hardware](https://img.shields.io/badge/Hardware-ATK--DNK230D%20(128MB%20DDR3L)-1d4ed8?style=flat-square)
![Firmware](https://img.shields.io/badge/Firmware-CanMV%200295137e6-0ea5e9?style=flat-square)
![Model](https://img.shields.io/badge/KPU%20TriTask-776.1KB%20INT8-16a34a?style=flat-square)
![Benchmark](https://img.shields.io/badge/MVTec%20AD%20INT8-100.0%25%20(Pix--AUC%200.9988)-16a34a?style=flat-square)
![WebBench](https://img.shields.io/badge/Web%2020--Sample-100.0%25-1d4ed8?style=flat-square)

面向 **正点原子 DNK230D（K230D BOX · CanMV MicroPython）** 的嵌入式机器视觉质检系统与本机可视化工作台，融合 **传统可解释几何视觉（Canny / Blob / 模板差分 / LSD / 位姿配准）** 与 **K230 KPU INT8 三套件深度学习引擎**（ResNet50 蒸馏三输出热图模型 `TriTask` + 6 品类通用模型 `MultiCat` + 零缺陷无监督特征器 `PatchCore-Lite`），并加入 `Sensor.CHN1` 双通道零拷贝、`921600 bps / 180 ms` 高速投屏与 `GPIO42/43/44` 工控 PLC 剔除联动，充分压榨 DNK230D 极限算力与接口能力。

> **配套工程文档 (v3.0)**
> - 📖 [完整工程使用手册 v3.0 (XeLaTeX 编译版 PDF，17 页)](docs/manual/k230d_user_manual.pdf) ｜ [LaTeX 源码](docs/manual/k230d_user_manual.tex)
> - 🧠 [端侧全栈 AI 模型训练与 `nncase 2.9.0` 编译指南](k230d_ai/README.md)
> - 📋 [案例 2 测试报告与验收记录](案例2_测试文档.md)

---

## 系统端-边协同架构

```mermaid
flowchart LR
    subgraph Board["正点原子 DNK230D 端侧 (MEM_FREE ≈ 3.90 MB)"]
        CAM["GC2093 双通道采集<br/>CHN0 RGB565 / 可选 CHN1 RGBP888"] --> POOL["全帧 2×2 均值池化<br/>320×240 灰度 + 双峰光照补偿"]
        POOL --> GEO["位姿配准与几何引擎<br/>质心主轴配准 · Canny · Blob · LSD"]
        GEO --> KPU["KPUHybridClassifier (INT8)<br/>TriTask 三输出热图 / MultiCat / PatchCore"]
        KPU --> OUT["ST7701 热图橙框叠加<br/>LED · PWM0 · PLC IO42/43/44"]
    end

    USB["USB Type-C 串口<br/>921600 bps (自适应回退 115200)<br/>(__PC_PREVIEW__ 180ms / __PC_ARCHIVE__ / CMD:*)"]

    subgraph Host["PC 宿主机上位机平台 (:8090)"]
        SRV["server.py 后端<br/>串口接收线程 + /api/* REST"] --> STORE["本机持久化归档<br/>qc_log.csv (含细类/热图分) + JPEG"]
        SRV --> WS["RFC 6455 WebSocket Hub<br/>实时推送状态与高速预览帧"]
        WS --> UI["Vue 3 蓝白工业工作台<br/>5 大视图 + 进阶遥控 + 3 模型档案页签"]
    end

    GEO <-->|双向串口帧与遥控指令| USB
    USB <--> SRV
    UI -.->|CMD:K0 / PCORE / FAST / FPS / PLC| USB
```

---

## 核心功能

### 1. DNK230D 端侧实时质检（[`case2_part_inspector.py`](case2_part_inspector.py)）
- **零偏移全帧池化（防 VB 爆栈）**：针对 `RGB565` 非零 $x$ 偏移 `copy(roi)` 坐标右偏与 128 MB 内存限制，采用全帧 `mean_pooled(2, 2)` 生成 `320×240` 灰度缓冲（约 76 KB），连续运行 `MEM_FREE ≈ 3.90 MB`。
- **传统几何量化 + 位姿无关配准**：实时叠加 Canny 边缘；基于 `find_blobs` 计算面积、周长、圆度 $C=4\pi A/P^2$ 与长宽比联合判废（F2-1）；基于一阶质心平移与二阶中心矩主轴旋转配准（配合 `0.85×` 最小差分门控防止缺角零件误转抵消缺陷）；基于模板差分 + 腐蚀去抖标定缺料红框；基于 LSD 提取直线棱边完整性。
- **自适应光照补偿（F2-2）**：结合 ROI 背景中位数与暗部极值动态调整分割阈值，在强弱光变化下保持尺寸稳定。
- **KPU INT8 多引擎复检与硬件压榨**：内置 `KPUHybridClassifier`（`nncase_runtime` + `ai2d`），默认加载 **TriTask 三合一模型**单次推理输出二分类、5 细类诊断（`good/bent/color/flip/scratch`）与 `28×28` 异常热图橙色高亮框；支持在线切换 **PatchCore-Lite 零样本引擎**（按 `KEY0` 收集 16 张良品建 `32 KB` 原型库）；支持可选 `Sensor.CHN1 (224×224 RGBP888)` 双通道、`180 ms` 高速投屏与 `PLCTrigger`（`GPIO42/43/44` 非阻塞脉冲）。
- **零板载存盘串口回传（F2-3）**：不在开发板 SD 卡反复写图防止 `EIO`，经 `921600 bps`（自适应回退 `115200 bps`）串口以 Base64 实时回传本机生成连续编号（`P00001`…）台账与现场截图。

### 2. PC 端蓝白工业可视化工作台（[`web_showcase/`](web_showcase/)）
- **检测台（LiveBench）**：内置 Canvas 像素级仿真管线（6 种预设 + 本地图片导入 + 电脑摄像头 + 物理 `mm/px` 比例尺 + ROI 拖拽 + RGB/灰度拾取器 + 中文语音告警），右侧集成投屏、基础遥控与**硬件压榨 · 进阶遥控**（切换 TriTask/PatchCore、注册原型、`180 ms` 高速投屏、双通道、`PLC` 测试）。
- **产线统计（Analytics）**：ECharts 实时良率与节拍趋势折线图、缺陷原因环形图、点击异常点回溯原图、导出带 UTF-8 BOM 的 `k230d_qc_log.csv`（自动兼容旧表头并迁移 `ai_subtype` / `anomaly_score` / `ai_mode`）。
- **留证画廊（Gallery）**：按状态、来源与流水号检索缺陷原图、几何参数、位姿偏移（$\Delta x, \Delta y, \Delta\theta$）与 AI 置信度。
- **精度评测（Eval）**：一键运行 **20 样本异步基准评测**（实测准确度 **`100.0%`**，`TP=12, TN=8, FP=0, FN=0`）或批量导入带 `ok`/`ng` 文件名的图片（支持仓库自带 [`dataset_samples/mvtec_metal_nut/`](dataset_samples/mvtec_metal_nut/)）。
- **工程架构（System）**：展示流水线、验收矩阵、板端源码只读浏览，以及升级为 **3 页签切换的 MVTec AD 端侧模型实测档案**（`TriTask` / `MultiCat` / `PatchCore`）。

---

## MVTec AD 全栈端侧模型套件实测表现 (Colab L4 + WSL2 `nncase 2.9.0`)

基于扩展后的 **MVTec AD 六大工业品类（`2,266` 张原图 + `617` 张像素级掩码）** 与 Perlin/划痕/色斑同步掩码增广，完成全套件训练与 `nncase 2.9.0` Simulator 实测（全部 `.kmodel` 均低于 DNK230D `1536 KB` 内存红线）：

![nncase 2.9.0 INT8 Simulator TriTask 五类异常热图与定位实测](docs/manual/figures/fig_tritask_heatmaps.png)

| 模型 / 实验版本 | 架构与输入 | 体积 / 参数量 | 二分类准确率 | 细类 / 品类 Acc | Pixel-AUROC | 关键工程特性与 Simulator 验证 |
| :--- | :--- | :---: | :---: | :---: | :---: | :--- |
| `ResNet50 教师 (FP32)` | Colab L4 云端蒸馏教师 ($224^2$ RGB) | $\approx 97.8\,\text{MB}$ | 100.0% | 100.0% | 0.9970 | 为端侧学生提供 logits 与 `28×28` 空间热图蒸馏 |
| **`part_cls_tritask.kmodel` (INT8)** | `MobileNetV2TriTask` (默认部署为 `part_cls.kmodel`) | **`776.13 KB`** (556K) | **100.0%** | **100.0%** (5类) | **0.9988** | **36/36 全中**，`NG Mask IoU=0.7388`，`cos=0.9992` |
| `part_cls_tritask_mix16.kmodel` | 同上 TriTask (INT16 激活对比) | `867.86 KB` (556K) | 100.0% | 100.0% (5类) | 0.9988 | 余弦微升至 `0.9994` (`min=0.9944`) |
| `part_multicat.kmodel` (INT8) | `MultiCatDefectNet` (6 大工业品类联合) | **`776.41 KB`** (557K) | **95.41%** (本地3类) / 95.1% (6类FP32) | **100.0%** (6类识别) | **0.9965** | 平衡 `97.02%`，`FP=0` (`bottle 100%, metal_nut 97.2%`) |
| `patchcore_feat.kmodel` (INT8) | `PatchCoreLiteExtractor` (`[1,32,14,14]`) | **`761.83 KB`** (547K) | `bottle` Img **0.9913**<br>`metal_nut` **0.8900** | 免缺陷训练 (`32 KB` 库) | 均 **0.8621**<br>(`bottle` **0.9665**) | 仅需 16 张正常件板端按 `KEY0` 建库即可上线 |

---

## 目录结构

```text
k230d-part-inspector/
├── case2_part_inspector.py               # DNK230D 板端 CanMV 主程序（几何 + TriTask/PatchCore + CHN1 + PLC）
├── k230d_ai/                             # MVTec AD 全栈训练、Colab L4 蒸馏与 WSL2 编译工具链
│   ├── download_mvtec.py                 # MVTec AD 6 品类 (+ground_truth 掩码) 并发下载与 Web 样本导出
│   ├── train_advanced_suite.py           # ResNet50 蒸馏 TriTask / MultiCat 6品类 / PatchCore 导出脚本
│   ├── colab_goal_runner.py              # Colab L4 GPU 全栈断点续训一站式执行器
│   ├── compile_suite_kmodels.py          # nncase 2.9.0 全套件 INT8/Mix16 编译与 Simulator 全量评测脚本
│   ├── README.md                         # 端侧 AI 套件构建与部署详细指南
│   └── out/
│       ├── part_cls.kmodel               # 默认部署模型 (同 part_cls_tritask.kmodel，776.13 KB)
│       ├── part_cls_tritask_mix16.kmodel # Mixed-INT16 对照版本 (867.86 KB)
│       ├── part_multicat.kmodel          # 6 品类工业通用模型 (776.41 KB)
│       ├── patchcore_feat.kmodel         # 无监督现场自学习特征器 (761.83 KB)
│       ├── *.onnx / *.pt                 # 对齐 PyTorch 与静态 opset 13 ONNX 权重
│       └── eval_report.json              # 全套件 FP32 / INT8 / Mix16 留出指标报告
├── docs/manual/                          # XeLaTeX v3.0 使用手册与可复现数据图表
│   ├── k230d_user_manual.pdf             # 编译完成的正式使用手册（v3.0，17 页）
│   ├── k230d_user_manual.tex             # XeLaTeX 源码（含 2 张原生 TikZ 架构/网络图）
│   ├── generate_figures.py               # 基于 eval_report.json 与仿真热图生成全套 7 张图表
│   └── figures/                          # 7 张实测数据/样本/热图文件
├── dataset_samples/                      # 离线与网页批量评测样本集
│   ├── labels.csv & 01~30_*.png          # 30 张标准与缺陷合成零件样本
│   └── mvtec_metal_nut/                  # 16 张 MVTec AD metal_nut 精选测试样本 + labels.csv
├── web_showcase/                         # 本机可视化展示平台与串口/WebSocket 服务
│   ├── server.py                         # HTTP (:8090) + WS + 921600 bps 串口网关 + 多模型扫描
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

浏览器访问 `http://127.0.0.1:8090/` 即可体验离线 Canvas 检测仿真、20 样本基准评测，以及「工程」页签中的 3 套件 MVTec AD 模型实测档案。

### 2. 部署至正点原子 DNK230D 开发板
1. 将 [`k230d_ai/out/part_cls.kmodel`](k230d_ai/out/part_cls.kmodel)（以及 [`patchcore_feat.kmodel`](k230d_ai/out/patchcore_feat.kmodel) / 按需替换的 [`part_multicat.kmodel`](k230d_ai/out/part_multicat.kmodel)）复制到开发板 MicroSD 卡 `/sdcard/models/`；
2. 用 Type-C 线连接 DNK230D **侧边 USB-CDC 口**（确认 CanMV IDE 已断开串口占用）；产线需联动剔除时连接 `GPIO42` (NG) / `GPIO43` (OK)；
3. 在网页右上角选择端口（默认 `COM9`）并点击 **`连接 (COM9)`**，上位机优先尝试 `921600 bps` 建链（自动回退 `115200 bps`）并自动拉起板端脚本；
4. 按 **`KEY0`** 标定模板后打开 **`KPU: 开`**，即可显示橙色热图位置框与 5 细类标签；切换到 **`模式: PatchCore`** 后按 `KEY0` 采集 16 张良品即可完成新品类现场冷启动。

### 3. 复现 MVTec AD 全套件训练与 `.kmodel` 编译
若需扩充品类或自行重新训练编译（完整说明见 [`k230d_ai/README.md`](k230d_ai/README.md)）：

```powershell
# 1) 拉取 MVTec AD 数据集 (+ground_truth 像素级掩码)
python -u k230d_ai/download_mvtec.py --categories metal_nut,bottle,screw --workers 16

# 2) 使用 Colab CLI L4 GPU 执行蒸馏、6品类与 PatchCore 全栈训练 (脚本见 k230d_ai/colab_goal_runner.py)
# colab new -s k230d-goal-gpu --gpu L4 && colab exec -s k230d-goal-gpu -f k230d_ai/colab_goal_runner.py

# 3) 生成同种子无泄露 NPY 张量，并在 WSL2 (Ubuntu 22.04 + .NET 7 + nncase==2.9.0) 编译全部 4 个 .kmodel
python k230d_ai/train_advanced_suite.py --mvtec-root datasets/mvtec_ad --prep-npy-only
wsl -d Ubuntu-22.04 -- env DOTNET_ROOT=/home/cld/.dotnet DOTNET_SYSTEM_GLOBALIZATION_INVARIANT=1 `
  /home/cld/.local/bin/uv run --python 3.10 --with nncase==2.9.0 --with nncase-kpu==2.9.0 `
  --with onnxruntime --with numpy==1.26.4 python3 /mnt/x/嵌入式/k230d_ai/compile_suite_kmodels.py
```
