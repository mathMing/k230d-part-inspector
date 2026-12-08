# 正点原子 DNK230D · 零件几何特征与 AI 综合质检仪

![Hardware](https://img.shields.io/badge/Hardware-ATK--DNK230D%20(128MB%20DDR3L)-1d4ed8?style=flat-square)
![Firmware](https://img.shields.io/badge/Firmware-CanMV%200295137e6-0ea5e9?style=flat-square)
![Model](https://img.shields.io/badge/KPU%20Model-MobileNetV2MultiScale%20759.5KB%20INT8-16a34a?style=flat-square)
![Benchmark](https://img.shields.io/badge/MVTec%20AD%20INT8-97.22%25%20(cos%200.9985)-16a34a?style=flat-square)
![WebBench](https://img.shields.io/badge/Web%2020--Sample-100.0%25-1d4ed8?style=flat-square)

面向 **正点原子 DNK230D（K230D BOX · CanMV MicroPython）** 的嵌入式机器视觉质检系统与本机可视化工作台，融合 **传统可解释几何视觉（Canny / Blob / 模板差分 / LSD / 位姿配准）** 与 **K230 KPU INT8 轻量深度学习复检（MVTec AD `metal_nut`）**，覆盖工业零件轮廓测量、缺料定位、断边判废、细微划痕/色斑/翻转识别、自适应光照补偿与无重号流水追溯。

> **配套工程文档**
> - 📖 [完整工程使用手册 (LaTeX 编译版 PDF，14 页)](docs/manual/k230d_user_manual.pdf) ｜ [LaTeX 源码](docs/manual/k230d_user_manual.tex)
> - 🧠 [端侧 AI 训练与 `nncase 2.9.0` 编译指南](k230d_ai/README.md)
> - 📋 [案例 2 测试报告与验收记录](案例2_测试文档.md)

---

## 系统端-边协同架构

```mermaid
flowchart LR
    subgraph Board["正点原子 DNK230D 端侧 (MEM_FREE ≈ 3.90 MB)"]
        CAM["GC2093 采集<br/>640×480 RGB565"] --> POOL["全帧 2×2 均值池化<br/>320×240 灰度 + 双峰光照补偿"]
        POOL --> GEO["位姿配准与几何引擎<br/>质心主轴配准 · Canny · Blob · LSD"]
        GEO --> KPU["KPUHybridClassifier (INT8)<br/>ROI RGB888 → ai2d → part_cls.kmodel"]
        KPU --> OUT["ST7701 LCD HUD<br/>LED 双色指示 · PWM0 蜂鸣器"]
    end

    USB["USB Type-C 串口<br/>COM9 @ 115200<br/>(__PC_PREVIEW__ / __PC_ARCHIVE__ / CMD:*)"]

    subgraph Host["PC 宿主机上位机平台 (:8090)"]
        SRV["server.py 后端<br/>串口接收线程 + /api/* REST"] --> STORE["本机持久化归档<br/>qc_log.csv + JPEG 原图"]
        SRV --> WS["RFC 6455 WebSocket Hub<br/>实时推送状态与 160×120 预览帧"]
        WS --> UI["Vue 3 蓝白工业工作台<br/>5 大视图 + Canvas 离线仿真引擎"]
    end

    GEO <-->|双向串口帧与遥控指令| USB
    USB <--> SRV
    UI -.->|CMD:K0 / AI / ALIGN / TOL / ROI / SLOT| USB
```

---

## 核心功能

### 1. DNK230D 端侧实时质检（[`case2_part_inspector.py`](case2_part_inspector.py)）
- **零偏移全帧池化（防 VB 爆栈）**：针对 `RGB565` 非零 $x$ 偏移 `copy(roi)` 坐标右偏与 128 MB 内存限制，采用全帧 `mean_pooled(2, 2)` 生成 `320×240` 灰度缓冲（约 76 KB），连续运行 `MEM_FREE ≈ 3.90 MB`。
- **传统几何量化 + 位姿无关配准**：实时叠加 Canny 边缘；基于 `find_blobs` 计算面积、周长、圆度 $C=4\pi A/P^2$ 与长宽比联合判废（F2-1）；基于一阶质心平移与二阶中心矩主轴旋转配准（配合 `0.85×` 最小差分门控防止缺角零件误转抵消缺陷）；基于模板差分 + 腐蚀去抖标定缺料红框；基于 LSD 提取直线棱边完整性。
- **自适应光照补偿（F2-2）**：结合 ROI 背景中位数与暗部极值动态调整分割阈值，在强弱光变化下保持尺寸稳定。
- **KPU INT8 AI 二次复检**：内置 `KPUHybridClassifier`（`nncase_runtime` + `ai2d`），对 3 通道模型按需临时裁剪 ROI RGB888 并在 `finally` 块即时释放张量池（内存紧张时自动回退灰度三通道），检出几何算法难以覆盖的划痕（`scratch`）、色斑（`color`）与正反翻转（`flip`）。
- **零板载存盘串口回传（F2-3）**：不在开发板 SD 卡反复写图防止 `EIO`，直接经串口以 Base64 实时回传本机生成连续编号（`P00001`…）台账与现场截图。

### 2. PC 端蓝白工业可视化工作台（[`web_showcase/`](web_showcase/)）
- **检测台（LiveBench）**：内置 Canvas 像素级仿真管线（6 种预设 + 本地图片导入 + 电脑摄像头 + 物理 `mm/px` 比例尺 + ROI 拖拽 + RGB/灰度拾取器 + 异常中文语音播报），集成右侧 K230D 实时投屏与全功能遥控。
- **产线统计（Analytics）**：ECharts 实时良率与节拍趋势折线图、缺陷原因环形图、点击异常点回溯原图、导出带 UTF-8 BOM 的 `k230d_qc_log.csv`。
- **留证画廊（Gallery）**：按状态、来源与流水号检索缺陷原图、几何参数、位姿偏移（$\Delta x, \Delta y, \Delta\theta$）与 AI 置信度。
- **精度评测（Eval）**：一键运行 **20 样本异步基准评测**（实测准确度 **`100.0%`**，`TP=12, TN=8, FP=0, FN=0`）或批量导入带 `ok`/`ng` 文件名的图片（支持仓库自带 [`dataset_samples/mvtec_metal_nut/`](dataset_samples/mvtec_metal_nut/)）。
- **工程架构（System）**：展示流水线、工程验收矩阵、板端源码只读浏览，以及自动同步的 **MVTec AD 端侧模型实测档案卡片**。

---

## MVTec AD (`metal_nut`) 端侧模型实测表现

针对工业螺母多类细微缺陷（尤其 1~3 px 表面细划痕与异色斑块），在严格零泄漏分层切分（299 张训练池 + 36 张留出验证集，`calib_npy=32` 仅采自真实训练集）基础上，完成了三代方案对比与 `nncase 2.9.0` INT8 量化验证：

![MVTec AD metal_nut 样本与 INT8 检出率](docs/manual/figures/fig_mvtec_samples.png)

| 实验方案 | 输入与环境 | 参数量 / 体积 | 综合准确率 | 平衡准确率 | `scratch` 检出 | 结论说明 |
| :--- | :--- | :---: | :---: | :---: | :---: | :--- |
| Exp1: `TinyPartNet` | $1\times128^2$ 灰度 (RTX 3050 从头) | 76,562 (FP32) | 83.33% | 57.14% | 100.0% (`good=14.3%`) | 偏斜严重几乎全判 NG |
| Exp2: `MobileNetV2-T14` | $1\times128^2$ 灰度 (RTX 3050 微调) | 542,338 (FP32) | 72.22% | 82.76% | 0.00% (`color=71.4%`) | 分辨率过低抹平细划痕 |
| Exp3: `MobileNetV2MultiScale` | $3\times224^2$ RGB (Colab T4 辅助头) | 544,327 (`2118.6 KB` ONNX) | **97.22%** | **98.28%** | **85.71%** (6/7) | 浅层分支+合成划痕突破短板 |
| **Exp3: `nncase 2.9.0 INT8`** | **$3\times224^2$ `uint8` (WSL2 实测)** | **`759.52 KB` (`.kmodel`)** | **97.22%** | **98.28%** | **85.71%** (35/36) | 平均余弦相似度 **`0.9985`**，较 FP32 **零掉点** |

- **INT8 留出集 5 类明细**：`good 7/7 (100.0%)` · `bent 8/8 (100.0%)` · `color 7/7 (100.0%)` · `flip 7/7 (100.0%)` · `scratch 6/7 (85.71%)`（板端默认阈值 `0.55` 与测试阈值 `0.50 / 0.65` 下均无误报 `FP=0`）。

---

## 目录结构

```text
k230d-part-inspector/
├── case2_part_inspector.py            # DNK230D 板端 CanMV MicroPython 主程序（几何 + 位姿配准 + KPU）
├── k230d_ai/                          # MVTec AD 训练、Colab GPU 执行与 K230 INT8 编译工具链
│   ├── download_mvtec.py              # MVTec AD (metal_nut) 多线程并发下载与样本抽取脚本
│   ├── train_part_cls.py              # MobileNetV2MultiScale 训练、合成缺陷增广与 ONNX 导出
│   ├── colab_train_runner.py          # Colab CLI T4 GPU 一站式训练执行脚本
│   ├── export_kmodel.py               # nncase 2.9.0 INT8 PTQ 编译与 Simulator 全量评测脚本
│   ├── README.md                      # 端侧模型构建详细指南
│   └── out/
│       ├── part_cls.kmodel            # 已编译 K230 INT8 模型（759.52 KB，可直接部署至 SD 卡）
│       ├── part_cls_nncase2.9.0.kmodel# 同版本归档模型
│       ├── part_cls.onnx              # 静态 opset 13 ONNX 模型（2118.6 KB）
│       ├── part_cls.pt                # PyTorch 最优权重
│       └── eval_report.json           # FP32 与 INT8 全量留出验证指标报告
├── docs/manual/                       # LaTeX 工程使用手册与可复现数据图表
│   ├── k230d_user_manual.pdf          # 编译完成的正式使用手册（14 页）
│   ├── k230d_user_manual.tex          # XeLaTeX 源码（含 2 张原生 TikZ 架构/网络图）
│   ├── generate_figures.py            # 基于 eval_report.json 与样本生成手册图表的脚本
│   └── figures/                       # 4 张实测数据/样本图表
├── dataset_samples/                   # 离线与网页批量评测样本集
│   ├── labels.csv & 01~30_*.png       # 30 张标准与缺陷合成零件样本
│   └── mvtec_metal_nut/               # 16 张 MVTec AD metal_nut 精选测试样本 + labels.csv
├── web_showcase/                      # 本机可视化展示平台与串口/WebSocket 服务
│   ├── server.py                      # HTTP (:8090) + RFC 6455 WebSocket + 串口接收与遥控网关
│   ├── 启动展示网站.bat                # Windows 一键启动脚本
│   ├── frontend/                      # Vue 3 + Vite + Naive UI + ECharts 源码
│   └── dist/                          # 前端生产构建静态产物
└── 案例2_测试文档.md                   # 系统综合测试与验收报告
```

---

## 快速开始

### 1. 启动本机可视化工作台
确保本机已安装 Python 3.10+ 与 `uv`（或 `pyserial`），双击 `web_showcase/启动展示网站.bat`，或在仓库根目录运行：

```powershell
uv run --with pyserial python web_showcase/server.py
```

浏览器访问 `http://127.0.0.1:8090/` 即可体验离线 Canvas 检测仿真、20 样本基准评测，以及「工程」页签中的 MVTec AD 模型实测档案。

### 2. 部署至正点原子 DNK230D 开发板
1. 将 [`k230d_ai/out/part_cls.kmodel`](k230d_ai/out/part_cls.kmodel) 复制到开发板 MicroSD 卡目录 `/sdcard/models/part_cls.kmodel`；
2. 用 Type-C 线连接 DNK230D **侧边 USB-CDC 口**（确认 CanMV IDE 已断开串口占用）；
3. 在网页右上角选择端口（默认 `COM9`）并点击 **`连接 (COM9)`**，上位机将自动拉起板端脚本；
4. 按板载 **`KEY0`**（或网页端 **`K0 标定模板`**）锁存标准件模板后，在右侧遥控区打开 **`KPU: 开`** 与 **`位姿配准`** 即可开始融合质检。

### 3. 复现 MVTec AD 模型训练与 `.kmodel` 编译
若需扩充品类或自行重新训练编译（完整说明见 [`k230d_ai/README.md`](k230d_ai/README.md)）：

```powershell
# 1) 拉取 MVTec AD metal_nut（335 张）
python k230d_ai/download_mvtec.py

# 2) 使用本地 GPU 训练，或按 k230d_ai/README.md 通过 Colab CLI 在 T4 GPU 上执行 colab_train_runner.py
python k230d_ai/train_part_cls.py --mvtec-dir datasets/mvtec_ad/metal_nut --img-size 224 --channels 3 --epochs 60

# 3) 生成同种子校准/验证张量，并在 WSL2 (Ubuntu 22.04 + .NET 7 + nncase==2.9.0) 编译 INT8 .kmodel
python k230d_ai/train_part_cls.py --mvtec-dir datasets/mvtec_ad/metal_nut --img-size 224 --channels 3 --prep-npy-only
wsl -d Ubuntu-22.04 -- env DOTNET_ROOT=/home/cld/.dotnet DOTNET_SYSTEM_GLOBALIZATION_INVARIANT=1 `
  /home/cld/.local/bin/uv run --python 3.10 --with nncase==2.9.0 --with nncase-kpu==2.9.0 `
  --with onnxruntime --with numpy==1.26.4 python3 /mnt/x/嵌入式/k230d_ai/export_kmodel.py
```
